"""Reusable Tier-1 SeekablePackShard and cursor-watermark store base class."""

import datetime
import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence, Set, Tuple

from .HostLayout import HostLayout
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import takeout  # ProgressReporter
from mxy.qs.takeout import tier1  # SeekablePackShard


class BaseTier1Store:
    """Shared UTC-Month SeekablePackShard and atomic watermark store base."""

    STREAM_NAME: str = "base"
    WATERMARKS_FILENAME = "watermarks.json"
    DEFAULT_GRANULARITY = "month"
    PREFIX_HASH_BYTES = 4096
    DEFAULT_TZ = HostLayout.DEFAULT_TZ
    EXTRA_SUM_KEYS: Tuple[str, ...] = ()

    def __init__(
        self,
        stream_cas_dir: str | Path,
        granularity: str = DEFAULT_GRANULARITY,
        max_shard_bytes: int = tier1.SeekablePackShard.DEFAULT_MAX_SHARD_BYTES,
        compress_level: int = 6,
        clock_fn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind stream_cas root, SeekablePackShard, and deterministic UTC clock."""
        self.root_dir: Path = Path(stream_cas_dir).expanduser().resolve()
        self.granularity: str = (
            str(granularity or self.DEFAULT_GRANULARITY).strip().lower()
        )
        self._clock_fn: Callable[[], str] = clock_fn or self._defaultClock
        self._shard = tier1.SeekablePackShard(
            self.root_dir,
            max_shard_bytes=max_shard_bytes,
            granularity=self.granularity,
            compress_level=compress_level,
        )

    @staticmethod
    def _defaultClock() -> str:
        """Return current UTC ISO-8601 timestamp string."""
        return datetime.datetime.now(tz=datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    def watermarksPath(self) -> Path:
        """Return canonical watermarks.json path under stream_cas_dir."""
        return self.root_dir / self.WATERMARKS_FILENAME

    def loadWatermarks(self) -> Dict[str, Dict[str, Any]]:
        """Load per-source ingestion watermarks from watermarks.json."""
        wm_path = self.watermarksPath()
        if not wm_path.is_file():
            return {}
        try:
            raw = json.loads(wm_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        sources = raw.get("sources") if isinstance(raw, Mapping) else None
        if not isinstance(sources, Mapping):
            return {}
        return {
            str(k): dict(v)
            for k, v in sources.items()
            if isinstance(v, Mapping)
        }

    def saveWatermarks(self, watermarks: Mapping[str, Mapping[str, Any]]) -> Path:
        """Persist per-source watermarks atomically to watermarks.json."""
        wm_path = self.watermarksPath()
        payload = {
            "schema_version": 1,
            "updated_at": self._clock_fn(),
            "sources": {
                str(k): dict(v)
                for k, v in sorted(watermarks.items(), key=lambda p: str(p[0]))
            },
        }
        body = json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
        workspace.AtomicFileWriter.write_text_atomic(wm_path, body)
        return wm_path

    @classmethod
    def _prefixDigest(cls, file_path: Path, max_bytes: int) -> Tuple[str, int]:
        """Hash up to max_bytes from the start of file_path for rotation checks."""
        if max_bytes <= 0:
            return hashlib.sha256(b"").hexdigest(), 0
        with file_path.open("rb") as fh:
            chunk = fh.read(int(max_bytes))
        return hashlib.sha256(chunk).hexdigest(), len(chunk)

    def _planCursor(
        self,
        fp: Path,
        prev: Optional[Mapping[str, Any]],
        force_rescan: bool,
    ) -> Dict[str, Any]:
        """Decide skip, cursor resume, or full rescan for one source file."""
        st = fp.stat()
        size_bytes = int(st.st_size)
        mtime_ns = int(st.st_mtime_ns)
        if force_rescan or not prev or fp.name.endswith(".gz"):
            return {
                "action": "full",
                "start_offset": 0,
                "start_line": 1,
                "size_bytes": size_bytes,
                "mtime_ns": mtime_ns,
                "rotated": False,
            }

        prev_off = int(prev.get("byte_offset") or 0)
        prev_size = int(prev.get("size_bytes") or 0)
        prev_mtime = int(prev.get("mtime_ns") or 0)
        prev_pb = int(prev.get("prefix_bytes") or 0)
        prev_psha = str(prev.get("prefix_sha256") or "")

        prefix_ok = False
        if prev_off > 0 and size_bytes >= prev_off and prev_psha:
            cur_sha, cur_pb = self._prefixDigest(fp, prev_pb)
            prefix_ok = (cur_pb == prev_pb) and (cur_sha == prev_psha)

        if (
            size_bytes == prev_size
            and size_bytes == prev_off
            and mtime_ns == prev_mtime
            and (prefix_ok or size_bytes == 0)
        ):
            return {
                "action": "skip",
                "start_offset": prev_off,
                "start_line": int(prev.get("line_number") or 0) + 1,
                "size_bytes": size_bytes,
                "mtime_ns": mtime_ns,
                "rotated": False,
            }
        if prefix_ok and size_bytes >= prev_off:
            return {
                "action": "resume",
                "start_offset": prev_off,
                "start_line": int(prev.get("line_number") or 0) + 1,
                "size_bytes": size_bytes,
                "mtime_ns": mtime_ns,
                "rotated": False,
            }
        return {
            "action": "full",
            "start_offset": 0,
            "start_line": 1,
            "size_bytes": size_bytes,
            "mtime_ns": mtime_ns,
            "rotated": bool(prev_off > 0),
        }

    def hasSha(self, content_sha256: str) -> bool:
        """Return True when content_sha256 is already stored in Tier-1 shards."""
        return self._shard.hasSha(content_sha256)

    def readBySha(self, content_sha256: str) -> Optional[Dict[str, Any]]:
        """Read one Tier-1 record by content_sha256 in O(1) seek time."""
        return self._shard.readBySha(content_sha256)

    def iterRecords(
        self, wanted_shas: Optional[Set[str]] = None
    ) -> Iterator[Dict[str, Any]]:
        """Yield stored Tier-1 records in shard index order."""
        yield from self._shard.iterRecords(wanted_shas=wanted_shas)

    def _storeBatch(
        self,
        records: Sequence[Mapping[str, Any]],
        dry_run: bool = False,
        id_key: str = "logical_id",
    ) -> Tuple[int, int, List[Dict[str, Any]]]:
        """Deduplicate and optionally persist parsed records into pack shards."""
        seen: Set[str] = set()
        novel_recs: List[Dict[str, Any]] = []
        batch_items: List[Dict[str, Any]] = []
        dedup = 0
        for rec in records:
            sha = str(rec["content_sha256"])
            is_novel = (sha not in seen) and (not self._shard.hasSha(sha))
            if is_novel:
                seen.add(sha)
                novel_recs.append(dict(rec))
            else:
                dedup += 1
            if not dry_run:
                lid = str(rec.get(id_key) or rec.get("event_id") or "")
                batch_items.append(
                    {
                        "content_sha256": sha,
                        "record": dict(rec),
                        "utc_ts": str(rec.get("timestamp_utc") or ""),
                        "logical_id": lid,
                    }
                )
        if dry_run:
            return len(novel_recs), dedup, novel_recs
        put_res = self._shard.putBatch(batch_items)
        return int(put_res["novel"]), int(put_res["deduplicated"]), novel_recs

    def _buildWatermark(
        self,
        fp: Path,
        plan: Mapping[str, Any],
        end_offset: int,
        line_number: int,
        extra: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Construct updated cursor watermark entry for one ingested file."""
        p_sha, p_len = self._prefixDigest(
            fp, min(int(end_offset), self.PREFIX_HASH_BYTES)
        )
        entry: Dict[str, Any] = {
            "byte_offset": int(end_offset),
            "size_bytes": int(plan["size_bytes"]),
            "mtime_ns": int(plan["mtime_ns"]),
            "line_number": int(line_number),
            "prefix_bytes": p_len,
            "prefix_sha256": p_sha,
            "updated_at": self._clock_fn(),
        }
        if extra:
            entry.update(extra)
        return entry

    def _discoverTargets(
        self, sources: Sequence[str | Path], **kwargs: Any
    ) -> List[Dict[str, Any]]:
        """Discover source file descriptors to ingest; overridden by subclasses."""
        _ = (sources, kwargs)
        raise NotImplementedError("Subclass must implement _discoverTargets.")

    def _ingestTarget(
        self,
        target: Mapping[str, Any],
        *,
        watermarks: Dict[str, Dict[str, Any]],
        force_rescan: bool,
        dry_run: bool,
        collect_records: bool,
        progress: Any,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Ingest one discovered target descriptor; overridden by subclasses."""
        _ = (target, watermarks, force_rescan, dry_run, collect_records, progress, kwargs)
        raise NotImplementedError("Subclass must implement _ingestTarget.")

    def _statsForIngest(self, **kwargs: Any) -> Dict[str, Any]:
        """Compute summary Tier-1 stats matching ingestSources filter kwargs."""
        return self.stats(host=str(kwargs.get("host") or "").strip() or None)

    def ingestSources(
        self,
        sources: Sequence[str | Path],
        force_rescan: bool = False,
        dry_run: bool = False,
        collect_records: bool = False,
        progress: Any = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Discover and incrementally ingest source files with shared progress."""
        targets = self._discoverTargets(sources, **kwargs)
        rep = takeout.ProgressReporter.coerce(progress)
        wm_map = self.loadWatermarks()
        per_file: List[Dict[str, Any]] = []
        all_novel: List[Dict[str, Any]] = []
        totals: Dict[str, Any] = {
            "files_discovered": len(targets),
            "files_scanned": 0,
            "files_skipped": 0,
            "resumed_files": 0,
            "rotated_files": 0,
            "records_parsed": 0,
            "novel": 0,
            "deduplicated": 0,
            "dry_run": bool(dry_run),
            "tz_assumed": str(kwargs.get("tz") or self.DEFAULT_TZ),
        }
        for key in self.EXTRA_SUM_KEYS:
            totals[key] = 0

        total_n = len(targets)
        for idx, item in enumerate(targets, start=1):
            label = str(item.get("rel_key") or Path(item["path"]).name)
            if rep is not None and total_n > 0:
                rep.emitStep(
                    self.STREAM_NAME, label, current=idx, total=total_n, every=1
                )
            res = self._ingestTarget(
                item,
                watermarks=wm_map,
                force_rescan=force_rescan,
                dry_run=dry_run,
                collect_records=collect_records,
                progress=rep,
                **kwargs,
            )
            if res["action"] == "skip":
                totals["files_skipped"] += 1
            else:
                totals["files_scanned"] += 1
            if res["action"] == "resume":
                totals["resumed_files"] += 1
            if res.get("rotated"):
                totals["rotated_files"] += 1
            for k in ("records_parsed", "novel", "deduplicated", *self.EXTRA_SUM_KEYS):
                totals[k] += int(res.get(k) or 0)
            if collect_records and res.get("novel_records"):
                all_novel.extend(res["novel_records"])
            per_file.append({k: v for k, v in res.items() if k != "novel_records"})

        if rep is not None:
            rep.finish(stage=self.STREAM_NAME)
        if not dry_run and targets and totals["files_scanned"] > 0:
            self.saveWatermarks(wm_map)

        totals["per_file"] = per_file
        totals["tier1_stats"] = self._statsForIngest(**kwargs)
        if collect_records:
            totals["novel_records"] = all_novel
        return totals

    def stats(self, host: Optional[str] = None) -> Dict[str, Any]:
        """Return pack-shard and watermark telemetry (optionally by host)."""
        base = dict(self._shard.stats())
        wm_map = self.loadWatermarks()
        h_filt = str(host or "").strip().lower()
        if h_filt:
            prefix = f"{h_filt}/"
            matched_wm = sum(
                1
                for k, meta in wm_map.items()
                if str(meta.get("host") or "").strip().lower() == h_filt
                or k.lower().startswith(prefix)
            )
            matched_recs = sum(
                1
                for rec in self.iterRecords()
                if str(rec.get("host") or "").strip().lower() == h_filt
            )
            base["record_count"] = matched_recs
            base["tracked_sources"] = matched_wm
            base["host_filter"] = h_filt
        else:
            base["tracked_sources"] = len(wm_map)
        base["granularity"] = self.granularity
        base["watermarks_path"] = str(self.watermarksPath())
        return base
