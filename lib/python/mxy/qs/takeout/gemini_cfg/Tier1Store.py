"""Tier-1 seekable pack-shard store for Takeout/Gemini config snapshots."""

import base64
import datetime
import hashlib
import html
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterator, List, Mapping, Optional, Tuple

from mxy import qs  # Paths
from mxy.qs import takeout  # ActivityCell
from mxy.qs.takeout import tier1  # MutationDetector, SeekablePackShard, SnapshotManifestStore


class Tier1Store:
    """Compacts Takeout/Gemini files into seekable Tier-1 pack shards."""

    STREAM_NAME = "gemini_config"
    MANIFEST_FILENAME = "gemini_config.manifest.json.gz"
    SCHEMA_VERSION = 1
    _SNAP_TS_RE = re.compile(
        r"^(\d{4})(\d{2})(\d{2})(?:[-_T]?(\d{2})(\d{2})(\d{2}))?"
    )

    def __init__(self, paths: Optional[Any] = None) -> None:
        """Bind Paths, SeekablePackShard, and MutationDetector for gemini_config."""
        self.paths: Any = paths if paths is not None else qs.Paths()
        self.cas_dir: Path = self.paths.streamCasDir(self.STREAM_NAME)
        self._shard = tier1.SeekablePackShard(self.cas_dir)
        self._detector = tier1.MutationDetector(self.cas_dir)

    @staticmethod
    def _utcNowIso() -> str:
        """Return current UTC timestamp formatted as YYYY-MM-DDTHH:MM:SSZ."""
        return datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    @classmethod
    def _snapshotUtcTs(cls, snapshot_id: str) -> str:
        """Derive a UTC ISO timestamp from snapshot_id or fall back to now."""
        m = cls._SNAP_TS_RE.match(str(snapshot_id or "").strip())
        if m:
            y, mo, d = m.group(1), m.group(2), m.group(3)
            hh = m.group(4) or "00"
            mm = m.group(5) or "00"
            ss = m.group(6) or "00"
            return f"{y}-{mo}-{d}T{hh}:{mm}:{ss}Z"
        return cls._utcNowIso()

    @classmethod
    def manifestPathFor(cls, gemini_dir: str | Path) -> Path:
        """Return per-snapshot Tier-1 manifest path inside Takeout/Gemini."""
        return Path(gemini_dir) / cls.MANIFEST_FILENAME

    @classmethod
    def discoverFiles(cls, gemini_dir: str | Path) -> List[Path]:
        """Return sorted non-hidden raw files inside Takeout/Gemini."""
        root = Path(gemini_dir)
        if not root.is_dir():
            return []
        found: List[Path] = []
        for fp in sorted(root.rglob("*"), key=lambda p: p.as_posix()):
            if not fp.is_file() or fp.name.startswith("."):
                continue
            if fp.name == cls.MANIFEST_FILENAME or fp.name.endswith(".tmp"):
                continue
            found.append(fp)
        return found

    @classmethod
    def buildUnit(
        cls,
        rel_path: str,
        raw_bytes: bytes,
        *,
        account: str = "",
        snapshot_id: str = "",
    ) -> Tuple[str, bytes]:
        """Encode one Takeout/Gemini file into a deterministic Tier-1 unit."""
        raw_sha = hashlib.sha256(raw_bytes).hexdigest()
        try:
            text_val: Optional[str] = raw_bytes.decode("utf-8")
            b64_val = ""
        except UnicodeDecodeError:
            text_val = None
            b64_val = base64.b64encode(raw_bytes).decode("ascii")
        unit = {
            "schema_version": cls.SCHEMA_VERSION,
            "stream": cls.STREAM_NAME,
            "rel_path": str(rel_path).replace("\\", "/"),
            "size_bytes": len(raw_bytes),
            "raw_sha256": raw_sha,
            "text": text_val,
            "base64": b64_val,
            "account": str(account or ""),
            "snapshot_id": str(snapshot_id or ""),
        }
        payload = json.dumps(
            unit, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        unit_sha = hashlib.sha256(payload).hexdigest()
        return unit_sha, payload

    @staticmethod
    def _buildMutationCell(
        account: str, rel_path: str, unit: Mapping[str, Any]
    ) -> Any:
        """Build a deterministic ActivityCell for logical file mutation checks."""
        logical_key = f"{account}:{rel_path}"
        cid = hashlib.sha256(logical_key.encode("utf-8")).hexdigest()[:16]
        body = (
            str(unit["text"])
            if unit.get("text") is not None
            else str(unit.get("base64") or "")
        )
        safe_body = html.escape(body)
        return takeout.ActivityCell.fromJsonItem(
            {
                "header": "Gemini",
                "title": f"Prompted {logical_key}",
                "time": "2026-01-01T00:00:00.000Z",
                "safeHtmlItem": [{"html": f"<p>{safe_body}</p>"}],
                "products": ["Gemini"],
                "details": [{"url": f"https://gemini.google.com/app/{cid}"}],
            }
        )

    def readBySha(self, sha256: str) -> Optional[Dict[str, Any]]:
        """Read one Tier-1 unit dict from the seekable pack shard by SHA-256."""
        raw = self._shard.readBySha(sha256)
        if raw is None:
            return None
        if isinstance(raw, Mapping):
            return dict(raw)
        parsed = json.loads(bytes(raw).decode("utf-8"))
        return parsed if isinstance(parsed, dict) else None

    def _putUnit(
        self,
        unit_sha: str,
        unit: Mapping[str, Any],
        *,
        utc_ts: str = "",
        logical_id: str = "",
    ) -> bool:
        """Store unit dict in SeekablePackShard and return True if novel."""
        if self._shard.hasSha(unit_sha):
            return False
        res = self._shard.putRecord(
            unit_sha, unit, utc_ts=utc_ts, logical_id=logical_id
        )
        return bool(res.get("novel"))

    def verifyParity(self, gemini_dir: str | Path) -> Dict[str, Any]:
        """Verify every unit SHA listed in the snapshot manifest exists in CAS."""
        m_path = self.manifestPathFor(gemini_dir)
        if not m_path.is_file():
            return {"ok": False, "total": 0, "missing": ["manifest_missing"]}
        manifest = tier1.SnapshotManifestStore.readManifest(m_path)
        shas = list(manifest.get("ordered_cell_sha256s") or ())
        missing = [sha for sha in shas if sha and not self._shard.hasSha(sha)]
        return {"ok": len(missing) == 0, "total": len(shas), "missing": missing}

    def compactDir(
        self,
        gemini_dir: str | Path,
        account: str,
        snapshot_id: str,
        *,
        remove_original: bool = False,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Compact Takeout/Gemini files into pack shards with parity-gated prune."""
        root = Path(gemini_dir)
        files = self.discoverFiles(root)
        records: List[Dict[str, Any]] = []
        ordered_shas: List[str] = []
        utc_ts = self._snapshotUtcTs(snapshot_id)
        novel = dedup = mutations = 0
        for fp in files:
            rel = fp.relative_to(root).as_posix()
            raw_bytes = fp.read_bytes()
            unit_sha, payload = self.buildUnit(
                rel, raw_bytes, account=account, snapshot_id=snapshot_id
            )
            unit_dict = json.loads(payload.decode("utf-8"))
            if dry_run:
                dedup += 1 if self._shard.hasSha(unit_sha) else 0
                novel += 0 if self._shard.hasSha(unit_sha) else 1
            else:
                if self._putUnit(
                    unit_sha,
                    unit_dict,
                    utc_ts=utc_ts,
                    logical_id=f"{account}:{rel}",
                ):
                    novel += 1
                else:
                    dedup += 1
                cell = self._buildMutationCell(account, rel, unit_dict)
                obs = self._detector.observe(cell, snapshot_id=snapshot_id)
                if isinstance(obs, Mapping) and obs.get("mutated"):
                    mutations += 1
            ordered_shas.append(unit_sha)
            records.append(
                {
                    "sha256": unit_sha,
                    "rel_path": rel,
                    "size_bytes": len(raw_bytes),
                }
            )

        m_path = self.manifestPathFor(root)
        pruned: List[str] = []
        parity_ok = True
        if not dry_run:
            self._detector.saveIndex()
            manifest_doc = {
                "schema_version": self.SCHEMA_VERSION,
                "stream": self.STREAM_NAME,
                "account": account,
                "snapshot_id": snapshot_id,
                "recorded_at": self._utcNowIso(),
                "total_records": len(records),
                "ordered_cell_sha256s": ordered_shas,
                "cells": records,
                "raw_deleted": False,
            }
            tier1.SnapshotManifestStore.writeManifest(m_path, manifest_doc)
            parity_ok = bool(self.verifyParity(root)["ok"])
            if remove_original and parity_ok and files:
                for fp in files:
                    pruned.append(fp.relative_to(root).as_posix())
                    fp.unlink()
                manifest_doc["raw_deleted"] = True
                tier1.SnapshotManifestStore.writeManifest(m_path, manifest_doc)

        return {
            "account": account,
            "snapshot_id": snapshot_id,
            "dry_run": bool(dry_run),
            "manifest_path": str(m_path),
            "total_files": len(files),
            "novel_units": novel,
            "dedup_units": dedup,
            "mutations_detected": mutations,
            "parity_ok": parity_ok,
            "pruned_files": pruned,
        }

    def iterManifest(self, manifest_path: str | Path) -> Iterator[Dict[str, Any]]:
        """Yield decoded Tier-1 unit dicts referenced by a snapshot manifest."""
        m_path = Path(manifest_path)
        if not m_path.is_file():
            return
        manifest = tier1.SnapshotManifestStore.readManifest(m_path)
        for sha in manifest.get("ordered_cell_sha256s") or ():
            clean_sha = str(sha or "").strip()
            if not clean_sha:
                continue
            unit = self.readBySha(clean_sha)
            if unit is not None:
                yield unit

    def stats(self) -> Dict[str, Any]:
        """Return Tier-1 pack-shard and mutation statistics for gemini_config."""
        muts = self._detector.loadMutations()
        shard_stats = self._shard.stats()
        return {
            "stream": self.STREAM_NAME,
            "cas_dir": str(self.cas_dir),
            "pack_count": int(shard_stats.get("shard_count") or 0),
            "record_count": int(shard_stats.get("record_count") or 0),
            "mutation_count": len(muts),
        }
