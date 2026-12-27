"""Tier-1 UTC-month SeekablePackShard store and profile watermarks for Chrome."""

import datetime
import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Set, Tuple

from .HistoryReader import HistoryReader
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import takeout  # ProgressReporter
from mxy.qs.takeout import tier1  # SeekablePackShard


class Tier1Store:
    """Persists deduplicated scrubbed Chrome visits into UTC-month pack shards."""

    WATERMARKS_FILENAME = "watermarks.json"
    DEFAULT_GRANULARITY = "month"
    HASH_CHUNK_BYTES = 65536

    def __init__(
        self,
        stream_cas_dir: str | Path,
        granularity: str = DEFAULT_GRANULARITY,
        max_shard_bytes: int = tier1.SeekablePackShard.DEFAULT_MAX_SHARD_BYTES,
        compress_level: int = 6,
        clock_fn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind stream_cas root, UTC-month SeekablePackShard, and UTC clock."""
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

    @classmethod
    def fileSha256(cls, file_path: str | Path) -> str:
        """Compute streaming SHA-256 hex digest of an immutable log file."""
        h = hashlib.sha256()
        with Path(file_path).open("rb") as fh:
            while True:
                buf = fh.read(cls.HASH_CHUNK_BYTES)
                if not buf:
                    break
                h.update(buf)
        return h.hexdigest()

    def _loadRawWatermarks(self) -> Dict[str, Any]:
        """Load raw watermarks.json root object preserving profiles and files."""
        wm_path = self.watermarksPath()
        if not wm_path.is_file():
            return {"schema_version": 2, "profiles": {}, "files": {}}
        try:
            raw = json.loads(wm_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"schema_version": 2, "profiles": {}, "files": {}}
        if not isinstance(raw, Mapping):
            return {"schema_version": 2, "profiles": {}, "files": {}}
        return {
            "schema_version": int(raw.get("schema_version") or 2),
            "profiles": {
                str(k): dict(v)
                for k, v in (raw.get("profiles") or {}).items()
                if isinstance(v, Mapping)
            },
            "files": {
                str(k): dict(v)
                for k, v in (raw.get("files") or {}).items()
                if isinstance(v, Mapping)
            },
        }

    def _writeRawWatermarks(
        self,
        profiles: Mapping[str, Mapping[str, Any]],
        files: Mapping[str, Mapping[str, Any]],
    ) -> Path:
        """Atomically persist both profile and file watermarks to watermarks.json."""
        wm_path = self.watermarksPath()
        payload = {
            "schema_version": 2,
            "updated_at": self._clock_fn(),
            "profiles": {
                str(k): dict(v)
                for k, v in sorted(profiles.items(), key=lambda p: str(p[0]))
            },
            "files": {
                str(k): dict(v)
                for k, v in sorted(files.items(), key=lambda p: str(p[0]))
            },
        }
        body = json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
        workspace.AtomicFileWriter.write_text_atomic(wm_path, body)
        return wm_path

    def loadWatermarks(self) -> Dict[str, Dict[str, Any]]:
        """Load legacy per-profile SQLite watermarks from watermarks.json."""
        return dict(self._loadRawWatermarks()["profiles"])

    def saveWatermarks(self, watermarks: Mapping[str, Mapping[str, Any]]) -> Path:
        """Persist per-profile watermarks atomically while keeping file watermarks."""
        raw = self._loadRawWatermarks()
        return self._writeRawWatermarks(watermarks, raw["files"])

    def loadFileWatermarks(self) -> Dict[str, Dict[str, Any]]:
        """Load immutable log-*.txt file watermarks keyed by rel_path."""
        return dict(self._loadRawWatermarks()["files"])

    def saveFileWatermarks(self, file_wm: Mapping[str, Mapping[str, Any]]) -> Path:
        """Persist immutable log-*.txt file watermarks atomically."""
        raw = self._loadRawWatermarks()
        return self._writeRawWatermarks(raw["profiles"], file_wm)

    def _planLogFile(
        self,
        item: Mapping[str, Any],
        prev: Optional[Mapping[str, Any]],
        force_rescan: bool,
    ) -> Dict[str, Any]:
        """Decide O(1) stat skip, sha256 skip, or scan for one log-*.txt file."""
        size_b = int(item["size_bytes"])
        mtime_ns = int(item["mtime_ns"])
        if not force_rescan and prev:
            p_size = int(prev.get("size_bytes") or -1)
            p_mtime = int(prev.get("mtime_ns") or -1)
            p_sha = str(prev.get("sha256") or "")
            if size_b == p_size and mtime_ns == p_mtime and p_sha:
                return {"action": "skip", "sha256": p_sha, "mtime_changed": False}
            cur_sha = self.fileSha256(item["path"])
            if p_sha and cur_sha == p_sha and size_b == p_size:
                return {"action": "skip", "sha256": cur_sha, "mtime_changed": True}
            return {"action": "scan", "sha256": cur_sha, "mtime_changed": False}
        return {"action": "scan", "sha256": self.fileSha256(item["path"]), "mtime_changed": False}

    def _ingestOneLog(
        self,
        item: Mapping[str, Any],
        file_wm: Dict[str, Dict[str, Any]],
        seen_keys: Set[Tuple[str, int, str]],
        force_rescan: bool,
        dry_run: bool,
        collect_records: bool,
        rep: Any,
    ) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        """Ingest one immutable log-*.txt file with overlap dedup and watermarking."""
        rel_path = str(item["rel_path"])
        prof = str(item["profile"])
        plan = self._planLogFile(item, file_wm.get(rel_path), force_rescan=force_rescan)
        if plan["action"] == "skip":
            if plan["mtime_changed"] and not dry_run and rel_path in file_wm:
                file_wm[rel_path]["mtime_ns"] = int(item["mtime_ns"])
                file_wm[rel_path]["updated_at"] = self._clock_fn()
            return (
                {
                    "rel_path": rel_path,
                    "profile": prof,
                    "action": "skip",
                    "sha256": plan["sha256"],
                    "lines_read": 0,
                    "records_emitted": 0,
                    "novel": 0,
                    "deduplicated": 0,
                    "redacted_entries": 0,
                    "redacted_params": 0,
                    "auth_redirects": 0,
                },
                [],
            )

        io_stats: Dict[str, Any] = {}
        novel = dedup = red_e = red_p = auth_r = 0
        novel_recs: List[Dict[str, Any]] = []
        for rec in HistoryReader.iterLogFile(
            item["path"], profile=prof, stats_out=io_stats, seen_keys=seen_keys
        ):
            sha = str(rec["content_sha256"])
            rc = int(rec.get("redacted_count") or 0)
            if rc > 0:
                red_e += 1
                red_p += rc
            if rec.get("is_auth_redirect"):
                auth_r += 1
            is_dup = self._shard.hasSha(sha)
            if is_dup:
                dedup += 1
            else:
                novel += 1
                if collect_records:
                    novel_recs.append(rec)
                if not dry_run:
                    self._shard.putRecord(
                        sha,
                        rec,
                        utc_ts=str(rec.get("timestamp_utc") or ""),
                        logical_id=str(rec.get("event_id") or ""),
                    )
            if rep is not None:
                rep.recordEntry(is_novel=not is_dup, stage="chrome")

        dedup += int(io_stats.get("deduplicated") or 0)
        if not dry_run:
            file_wm[rel_path] = {
                "rel_path": rel_path,
                "profile": prof,
                "size_bytes": int(item["size_bytes"]),
                "mtime_ns": int(item["mtime_ns"]),
                "sha256": str(plan["sha256"]),
                "lines_read": int(io_stats.get("lines_read") or 0),
                "records_emitted": int(io_stats.get("records_emitted") or 0),
                "novel": novel,
                "deduplicated": dedup,
                "updated_at": self._clock_fn(),
            }
        return (
            {
                "rel_path": rel_path,
                "profile": prof,
                "action": "scan",
                "sha256": str(plan["sha256"]),
                "lines_read": int(io_stats.get("lines_read") or 0),
                "records_emitted": int(io_stats.get("records_emitted") or 0),
                "novel": novel,
                "deduplicated": dedup,
                "redacted_entries": red_e,
                "redacted_params": red_p,
                "auth_redirects": auth_r,
            },
            novel_recs,
        )

    def ingestLogs(
        self,
        chrome_root: str | Path,
        profile: Optional[str] = None,
        force_rescan: bool = False,
        dry_run: bool = False,
        collect_records: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Discover and incrementally ingest qchrome log-*.txt files into Tier-1."""
        root = Path(chrome_root).expanduser()
        if root.is_file():
            eff_p = HistoryReader.validateProfile(profile or root.parent.name)
            st = root.stat()
            targets = (
                [
                    {
                        "profile": eff_p,
                        "path": root,
                        "rel_path": f"{eff_p}/{root.name}",
                        "filename": root.name,
                        "size_bytes": int(st.st_size),
                        "mtime_ns": int(st.st_mtime_ns),
                    }
                ]
                if st.st_size > 0
                else []
            )
        else:
            direct = (
                HistoryReader._collectProfileLogs(
                    root, HistoryReader.validateProfile(profile or root.name)
                )
                if root.is_dir()
                else []
            )
            targets = direct if direct else HistoryReader.discoverLogs(root, profile=profile)

        rep = takeout.ProgressReporter.coerce(progress)
        file_wm = self.loadFileWatermarks()
        seen_keys: Set[Tuple[str, int, str]] = set()
        per_file: List[Dict[str, Any]] = []
        all_novel: List[Dict[str, Any]] = []
        totals: Dict[str, Any] = {
            "chrome_root": str(root),
            "files_discovered": len(targets),
            "files_scanned": 0,
            "files_skipped": 0,
            "lines_read": 0,
            "records_emitted": 0,
            "novel": 0,
            "deduplicated": 0,
            "redacted_entries": 0,
            "redacted_params": 0,
            "auth_redirects": 0,
            "dry_run": bool(dry_run),
        }

        for idx, item in enumerate(targets, start=1):
            if rep is not None:
                rep.emitStep("chrome", str(item["rel_path"]), current=idx, total=len(targets), every=1)
            f_res, f_novel = self._ingestOneLog(
                item, file_wm, seen_keys, force_rescan, dry_run, collect_records, rep
            )
            if f_res["action"] == "skip":
                totals["files_skipped"] += 1
            else:
                totals["files_scanned"] += 1
            for k in (
                "lines_read",
                "records_emitted",
                "novel",
                "deduplicated",
                "redacted_entries",
                "redacted_params",
                "auth_redirects",
            ):
                totals[k] += int(f_res[k])
            per_file.append(f_res)
            if collect_records and f_novel:
                all_novel.extend(f_novel)

        if rep is not None:
            rep.finish(stage="chrome")
        if not dry_run and targets:
            self.saveFileWatermarks(file_wm)

        totals["profiles"] = sorted({str(t["profile"]) for t in targets})
        totals["action"] = (
            "missing"
            if not targets
            else ("skip" if totals["files_scanned"] == 0 else "scan")
        )
        totals["per_file"] = per_file
        totals["tier1_stats"] = self.stats(profile=profile)
        if collect_records:
            totals["novel_records"] = all_novel
        return totals

    def hasSha(self, content_sha256: str) -> bool:
        """Return True when content_sha256 is already stored in Tier-1 shards."""
        return self._shard.hasSha(content_sha256)

    def readBySha(self, content_sha256: str) -> Optional[Dict[str, Any]]:
        """Read one scrubbed Chrome visit by content_sha256 in O(1) seek time."""
        return self._shard.readBySha(content_sha256)

    def iterRecords(
        self,
        wanted_shas: Optional[Set[str]] = None,
        profile: Optional[str] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield stored Tier-1 Chrome visits optionally filtered by profile."""
        p_filt = str(profile or "").strip().lower()
        for rec in self._shard.iterRecords(wanted_shas=wanted_shas):
            if p_filt and str(rec.get("profile") or "").strip().lower() != p_filt:
                continue
            yield rec

    @staticmethod
    def _planScan(
        probe: Mapping[str, Any],
        prev: Optional[Mapping[str, Any]],
        force_rescan: bool,
    ) -> Dict[str, Any]:
        """Decide missing, skip, incremental, or full scan for one profile DB."""
        if not probe.get("exists"):
            return {
                "action": "missing",
                "min_visit_id": 0,
                "min_visit_time_us": 0,
                "rotated": False,
            }
        if force_rescan or not prev:
            return {
                "action": "full",
                "min_visit_id": 0,
                "min_visit_time_us": 0,
                "rotated": False,
            }

        prev_id = int(prev.get("max_visit_id") or 0)
        prev_ts = int(prev.get("last_visit_time_us") or 0)
        prev_cnt = int(prev.get("visit_count") or 0)
        cur_id = int(probe.get("max_visit_id") or 0)
        cur_ts = int(probe.get("last_visit_time_us") or 0)
        cur_cnt = int(probe.get("visit_count") or 0)

        if (prev_id > 0 and cur_id < prev_id) or (prev_ts > 0 and cur_ts < prev_ts):
            return {
                "action": "full",
                "min_visit_id": 0,
                "min_visit_time_us": 0,
                "rotated": True,
            }
        if cur_id == prev_id and cur_ts == prev_ts and cur_cnt == prev_cnt:
            return {
                "action": "skip",
                "min_visit_id": prev_id,
                "min_visit_time_us": prev_ts,
                "rotated": False,
            }
        return {
            "action": "incremental",
            "min_visit_id": prev_id,
            "min_visit_time_us": prev_ts,
            "rotated": False,
        }

    def _buildWatermark(
        self,
        profile: str,
        probe: Mapping[str, Any],
        io_stats: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """Construct updated profile watermark entry after scanning History."""
        max_vid = max(
            int(probe.get("max_visit_id") or 0),
            int(io_stats.get("max_visit_id") or 0),
        )
        last_ts = max(
            int(probe.get("last_visit_time_us") or 0),
            int(io_stats.get("last_visit_time_us") or 0),
        )
        return {
            "profile": profile,
            "max_visit_id": max_vid,
            "last_visit_time_us": last_ts,
            "visit_count": int(probe.get("visit_count") or 0),
            "history_path": str(probe.get("history_path") or ""),
            "updated_at": self._clock_fn(),
        }

    def _storeVisits(
        self,
        history_path: Path,
        profile: str,
        plan: Mapping[str, Any],
        dry_run: bool,
        collect_records: bool,
        rep: Any,
    ) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, Any]]:
        """Stream visits from snapshot DB and write novel SHAs to pack shards."""
        io_stats: Dict[str, Any] = {}
        novel = dedup = red_entries = red_params = 0
        novel_recs: List[Dict[str, Any]] = []
        seen_batch: Set[str] = set()

        for rec in HistoryReader.iterVisits(
            history_path,
            profile=profile,
            min_visit_id=int(plan["min_visit_id"]),
            min_visit_time_us=int(plan["min_visit_time_us"]),
            stats_out=io_stats,
        ):
            sha = str(rec["content_sha256"])
            rc = int(rec.get("redacted_count") or 0)
            if rc > 0:
                red_entries += 1
                red_params += rc
            is_dup = sha in seen_batch or self._shard.hasSha(sha)
            if is_dup:
                dedup += 1
            else:
                seen_batch.add(sha)
                novel += 1
                if collect_records:
                    novel_recs.append(rec)
                if not dry_run:
                    self._shard.putRecord(
                        sha,
                        rec,
                        utc_ts=str(rec.get("timestamp_utc") or ""),
                        logical_id=str(rec.get("event_id") or ""),
                    )
            if rep is not None:
                rep.recordEntry(is_novel=not is_dup, stage="chrome")

        counts = {
            "rows_read": int(io_stats.get("rows_read") or (novel + dedup)),
            "records_emitted": int(io_stats.get("records_emitted") or (novel + dedup)),
            "skipped_corrupt_ts": int(io_stats.get("skipped_corrupt_ts") or 0),
            "novel": novel,
            "deduplicated": dedup,
            "redacted_entries": red_entries,
            "redacted_params": red_params,
        }
        return counts, novel_recs, io_stats

    def ingestProfile(
        self,
        history_path: str | Path,
        profile: Optional[str] = None,
        force_rescan: bool = False,
        dry_run: bool = False,
        collect_records: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Incrementally ingest one Chrome profile History DB into Tier-1 CAS."""
        eff_prof = HistoryReader.validateProfile(profile)
        hp = Path(history_path).expanduser()
        probe = HistoryReader.probeHistory(hp)
        wm_map = self.loadWatermarks()
        plan = self._planScan(probe, wm_map.get(eff_prof), force_rescan=force_rescan)
        rep = takeout.ProgressReporter.coerce(progress)

        if plan["action"] in ("missing", "skip"):
            out_idle: Dict[str, Any] = {
                "profile": eff_prof,
                "history_path": str(probe.get("history_path") or hp),
                "action": str(plan["action"]),
                "rotated": False,
                "rows_read": 0,
                "records_emitted": 0,
                "skipped_corrupt_ts": 0,
                "novel": 0,
                "deduplicated": 0,
                "redacted_entries": 0,
                "redacted_params": 0,
                "watermark": dict(wm_map.get(eff_prof) or {}),
                "tier1_stats": self.stats(profile=eff_prof),
            }
            if collect_records:
                out_idle["novel_records"] = []
            return out_idle

        if rep is not None:
            rep.emitStep("chrome", f"{eff_prof}/History", current=1, total=1, every=1)
        counts, novel_recs, io_stats = self._storeVisits(
            hp, eff_prof, plan, dry_run=dry_run, collect_records=collect_records, rep=rep
        )
        if rep is not None:
            rep.finish(stage="chrome")

        new_wm = self._buildWatermark(eff_prof, probe, io_stats)
        if not dry_run:
            wm_map[eff_prof] = new_wm
            self.saveWatermarks(wm_map)

        result: Dict[str, Any] = {
            "profile": eff_prof,
            "history_path": str(probe.get("history_path") or hp),
            "action": str(plan["action"]),
            "rotated": bool(plan["rotated"]),
            **counts,
            "watermark": new_wm,
            "tier1_stats": self.stats(profile=eff_prof),
        }
        if collect_records:
            result["novel_records"] = novel_recs
        return result

    def stats(self, profile: Optional[str] = None) -> Dict[str, Any]:
        """Return UTC-month pack-shard and file/profile watermark stats."""
        base = dict(self._shard.stats())
        raw = self._loadRawWatermarks()
        prof_wm = raw["profiles"]
        file_wm = raw["files"]
        p_filt = str(profile or "").strip().lower()
        all_profs = {k.strip().lower() for k in prof_wm}
        all_profs.update(
            str(v.get("profile") or "").strip().lower()
            for v in file_wm.values()
            if str(v.get("profile") or "").strip()
        )
        if p_filt:
            matched_files = sum(
                1
                for v in file_wm.values()
                if str(v.get("profile") or "").strip().lower() == p_filt
            )
            matched_recs = sum(1 for _ in self.iterRecords(profile=p_filt))
            base["record_count"] = matched_recs
            base["tracked_profiles"] = 1 if p_filt in all_profs else 0
            base["tracked_files"] = matched_files
            base["profile_filter"] = p_filt
        else:
            base["tracked_profiles"] = len(all_profs)
            base["tracked_files"] = len(file_wm)
        base["granularity"] = self.granularity
        return base
