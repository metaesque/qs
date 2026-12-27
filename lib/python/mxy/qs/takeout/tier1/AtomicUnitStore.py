"""Dual-mode Tier-1 atomic unit and seekable pack-shard storage adapter."""

import gzip
import json
import os
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Set
import uuid

from .SeekablePackShard import SeekablePackShard


class AtomicUnitStore:
    """Stores deduplicated Tier-1 records in pack_shard or unit_file mode."""

    MODE_PACK_SHARD = "pack_shard"
    MODE_UNIT_FILE = "unit_file"
    MODES = frozenset({MODE_PACK_SHARD, MODE_UNIT_FILE})
    UNITS_DIRNAME = "units"
    LEGACY_CELLS_FILENAME = "cells.jsonl.gz"

    def __init__(
        self,
        root_dir: str | Path,
        mode: str = MODE_PACK_SHARD,
        max_shard_bytes: int = SeekablePackShard.DEFAULT_MAX_SHARD_BYTES,
        day_promote_bytes: int = SeekablePackShard.DEFAULT_DAY_PROMOTE_BYTES,
        day_promote_count: int = SeekablePackShard.DEFAULT_DAY_PROMOTE_COUNT,
        granularity: str = "auto",
        compress_level: int = 6,
        daily_burst_count: Optional[int] = None,
    ) -> None:
        """Bind storage root, active mode, and SeekablePackShard settings."""
        norm_mode = str(mode or self.MODE_PACK_SHARD).strip().lower()
        if norm_mode not in self.MODES:
            raise ValueError(
                f"Unsupported storage mode {mode!r}; expected {sorted(self.MODES)}."
            )
        self.root_dir: Path = Path(root_dir).expanduser().resolve()
        self.mode: str = norm_mode
        self.compress_level: int = max(1, min(9, int(compress_level)))
        self.pack_shard: SeekablePackShard = SeekablePackShard(
            root_dir=self.root_dir,
            max_shard_bytes=max_shard_bytes,
            day_promote_bytes=day_promote_bytes,
            day_promote_count=day_promote_count,
            granularity=granularity,
            compress_level=self.compress_level,
            daily_burst_count=daily_burst_count,
        )
        self._legacy_cache: Optional[Dict[str, Dict[str, Any]]] = None

    def unitsDir(self) -> Path:
        """Return canonical 1-file-per-unit directory under root_dir."""
        return self.root_dir / self.UNITS_DIRNAME

    def legacyPath(self) -> Path:
        """Return legacy monolithic cells.jsonl.gz path under root_dir."""
        return self.root_dir / self.LEGACY_CELLS_FILENAME

    @staticmethod
    def _normSha(content_sha256: str) -> str:
        """Validate and normalize a safe lowercase content_sha256 key."""
        sha = str(content_sha256 or "").strip().lower()
        if len(sha) < 4 or "/" in sha or "\\" in sha or ".." in sha:
            raise ValueError(f"Unsafe or empty content_sha256: {content_sha256!r}")
        return sha

    def unitPath(self, content_sha256: str) -> Path:
        """Return 2-hex-sharded path units/{sha[:2]}/{sha}.json.gz."""
        sha = self._normSha(content_sha256)
        return self.unitsDir() / sha[ : 2] / f"{sha}.json.gz"

    def _ensureLegacyLoaded(self) -> Dict[str, Dict[str, Any]]:
        """Lazily load legacy cells.jsonl.gz once when present on disk."""
        if self._legacy_cache is None:
            self._legacy_cache = self.loadLegacyMap()
        return self._legacy_cache

    def loadLegacyMap(
        self, wanted_shas: Optional[Set[str]] = None
    ) -> Dict[str, Dict[str, Any]]:
        """Read legacy cells.jsonl.gz records keyed by cell_sha256."""
        leg_path = self.legacyPath()
        if not leg_path.is_file():
            return {}
        norm_wanted = (
            {str(s).strip().lower() for s in wanted_shas}
            if wanted_shas is not None
            else None
        )
        found: Dict[str, Dict[str, Any]] = {}
        with gzip.open(leg_path, mode="rt", encoding="utf-8") as gzf:
            for raw_line in gzf:
                stripped = raw_line.strip()
                if not stripped:
                    continue
                rec = json.loads(stripped)
                sha = str(rec.get("cell_sha256") or "").strip().lower()
                if not sha:
                    continue
                if norm_wanted is None or sha in norm_wanted:
                    found[sha] = rec
        return found

    def _writeUnitFile(
        self, sha: str, record: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Write one gzipped JSON unit file atomically or deduplicate."""
        target = self.unitPath(sha)
        if target.is_file():
            return {
                "status": "deduplicated",
                "novel": False,
                "path": str(target),
            }
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = (
            json.dumps(
                dict(record),
                ensure_ascii=False,
                separators=(",", ":"),
            )
            + "\n"
        ).encode("utf-8")
        tmp_p = (
            target.parent
            / f".unit_tmp_{os.getpid()}_{uuid.uuid4().hex[ : 8]}.gz"
        )
        try:
            tmp_p.write_bytes(
                gzip.compress(payload, compresslevel=self.compress_level)
            )
            os.replace(tmp_p, target)
        finally:
            if tmp_p.exists():
                tmp_p.unlink()
        return {"status": "stored", "novel": True, "path": str(target)}

    def _readUnitFile(self, sha: str) -> Optional[Dict[str, Any]]:
        """Read one 1-file-per-unit gzipped JSON payload if present."""
        target = self.unitPath(sha)
        if not target.is_file():
            return None
        with gzip.open(target, mode="rt", encoding="utf-8") as gzf:
            parsed = json.load(gzf)
        return parsed if isinstance(parsed, dict) else None

    def hasUnit(self, content_sha256: str) -> bool:
        """Return True when content_sha256 exists in pack, unit, or legacy."""
        sha = str(content_sha256 or "").strip().lower()
        if not sha:
            return False
        if self.pack_shard.hasSha(sha):
            return True
        if len(sha) >= 4 and self.unitPath(sha).is_file():
            return True
        if self.legacyPath().is_file():
            return sha in self._ensureLegacyLoaded()
        return False

    def putUnit(
        self,
        content_sha256: str,
        record: Mapping[str, Any],
        utc_ts: str = "",
        logical_id: str = "",
    ) -> Dict[str, Any]:
        """Store one novel record in the active mode or deduplicate."""
        sha = self._normSha(content_sha256)
        if self.mode == self.MODE_UNIT_FILE:
            return self._writeUnitFile(sha, record)
        return self.pack_shard.putRecord(
            sha, record, utc_ts=utc_ts, logical_id=logical_id
        )

    def putBatch(self, items: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """Store a sequence of records in the active mode with dedup counts."""
        if self.mode == self.MODE_PACK_SHARD:
            return self.pack_shard.putBatch(items)
        novel = 0
        dedup = 0
        for item in items:
            sha = self._normSha(str(item.get("content_sha256") or ""))
            rec = item.get("record")
            if not isinstance(rec, Mapping):
                raise ValueError(f"Batch record for {sha} must be a mapping.")
            res = self._writeUnitFile(sha, rec)
            if res["novel"]:
                novel += 1
            else:
                dedup += 1
        return {
            "total": len(items),
            "novel": novel,
            "deduplicated": dedup,
        }

    def getUnit(self, content_sha256: str) -> Optional[Dict[str, Any]]:
        """Retrieve one record by content_sha256 across active and fallback stores."""
        sha = str(content_sha256 or "").strip().lower()
        if not sha:
            return None
        if self.mode == self.MODE_UNIT_FILE:
            rec = self._readUnitFile(sha)
            if rec is not None:
                return rec
            rec = self.pack_shard.readBySha(sha)
            if rec is not None:
                return rec
        else:
            rec = self.pack_shard.readBySha(sha)
            if rec is not None:
                return rec
            if len(sha) >= 4:
                rec = self._readUnitFile(sha)
                if rec is not None:
                    return rec
        if self.legacyPath().is_file():
            leg = self._ensureLegacyLoaded().get(sha)
            return dict(leg) if leg is not None else None
        return None

    def iterUnits(
        self, wanted_shas: Optional[Set[str]] = None
    ) -> Iterator[Dict[str, Any]]:
        """Yield stored records from pack shards, unit files, and legacy store."""
        norm_wanted = (
            {str(s).strip().lower() for s in wanted_shas}
            if wanted_shas is not None
            else None
        )
        seen: Set[str] = set()
        for rec in self.pack_shard.iterRecords(wanted_shas=norm_wanted):
            sha = str(rec.get("cell_sha256") or "").strip().lower()
            if sha:
                seen.add(sha)
            yield rec

        u_dir = self.unitsDir()
        if u_dir.is_dir():
            for unit_p in sorted(u_dir.glob("*/*.json.gz")):
                sha = unit_p.name[ : -len(".json.gz")].lower()
                if sha in seen:
                    continue
                if norm_wanted is not None and sha not in norm_wanted:
                    continue
                rec = self._readUnitFile(sha)
                if rec is not None:
                    seen.add(sha)
                    yield rec

        if self.legacyPath().is_file():
            for sha, rec in self._ensureLegacyLoaded().items():
                if sha in seen:
                    continue
                if norm_wanted is not None and sha not in norm_wanted:
                    continue
                seen.add(sha)
                yield dict(rec)

    def stats(self) -> Dict[str, Any]:
        """Return combined pack-shard, unit-file, and legacy store telemetry."""
        pack_st = self.pack_shard.stats()
        unit_files = (
            sum(1 for _ in self.unitsDir().glob("*/*.json.gz"))
            if self.unitsDir().is_dir()
            else 0
        )
        out: Dict[str, Any] = {
            "root_dir": str(self.root_dir),
            "mode": self.mode,
            "pack_records": pack_st["record_count"],
            "pack_shards": pack_st["shard_count"],
            "pack_compressed_bytes": pack_st["compressed_bytes"],
            "promoted_months": pack_st["promoted_months"],
            "unit_file_count": unit_files,
            "has_legacy_cells": self.legacyPath().is_file(),
        }
        if "daily_burst_count" in pack_st:
            out["daily_burst_count"] = pack_st["daily_burst_count"]
        return out
