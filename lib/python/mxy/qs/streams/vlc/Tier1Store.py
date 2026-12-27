"""Tier-1 UTC-Month SeekablePackShard store and cursor watermarks for VLC."""

import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set

from .VlcLogReader import VlcLogReader
from mxy.qs import streams, takeout  # BaseTier1Store, ProgressReporter


class Tier1Store(streams.BaseTier1Store):
    """Persists deduplicated vlc.log records into UTC-Month pack shards."""

    STREAM_NAME = "vlc"
    DEFAULT_TZ = VlcLogReader.DEFAULT_LEGACY_TZ
    DEFAULT_HOST = VlcLogReader.DEFAULT_HOST
    LOG_NAMES = ("vlc.log", "vlc.log.gz")
    EXTRA_SUM_KEYS = ("legacy_ts_count", "utc_ts_count", "skipped_lines")

    @classmethod
    def watermarkKey(cls, host: str, filename: str = "vlc.log") -> str:
        """Return canonical <host>/<filename> Tier-1 watermark key."""
        eff_host = str(host or cls.DEFAULT_HOST).strip() or cls.DEFAULT_HOST
        eff_name = str(filename or "vlc.log").strip() or "vlc.log"
        return f"{eff_host}/{eff_name}"

    @classmethod
    def _appendTarget(
        cls,
        cand: Path,
        host: str,
        seen: Set[Path],
        out: List[Dict[str, Any]],
    ) -> None:
        """Append one symlink-resolved VLC log target if not yet seen."""
        if not cand.is_file():
            return
        try:
            real_fp = cand.resolve()
        except OSError:
            real_fp = cand
        if real_fp in seen:
            return
        seen.add(real_fp)
        eff_host = str(host or cls.DEFAULT_HOST).strip() or cls.DEFAULT_HOST
        out.append(
            {
                "host": eff_host,
                "path": real_fp,
                "rel_key": cls.watermarkKey(eff_host, cand.name),
            }
        )

    @classmethod
    def _scanDir(
        cls,
        src: Path,
        host_arg: str,
        seen: Set[Path],
        out: List[Dict[str, Any]],
    ) -> None:
        """Scan a directory (following symlinks) for vlc.log and vlc.log.gz."""
        direct_hits = [src / name for name in cls.LOG_NAMES if (src / name).is_file()]
        if direct_hits:
            for cand in direct_hits:
                h_name = VlcLogReader.inferHost(cand, default_host=host_arg)
                cls._appendTarget(cand, h_name, seen, out)
            return

        h_filt = str(host_arg or "").strip().lower()
        try:
            entries = sorted(os.scandir(src), key=lambda e: e.name)
        except OSError:
            return
        for ent in entries:
            if ent.name.startswith(".") or not ent.is_dir(follow_symlinks=True):
                continue
            if h_filt and ent.name.lower() != h_filt:
                continue
            sub_dir = Path(ent.path)
            for rel_sub in (sub_dir, sub_dir / "vlc"):
                for fname in cls.LOG_NAMES:
                    cand = rel_sub / fname
                    if cand.is_file():
                        cls._appendTarget(cand, ent.name, seen, out)

    def _discoverTargets(
        self, sources: Sequence[str | Path], **kwargs: Any
    ) -> List[Dict[str, Any]]:
        """Discover vlc.log[.gz] targets symlink-safely across sources."""
        host_arg = str(kwargs.get("host") or "").strip()
        out: List[Dict[str, Any]] = []
        seen: Set[Path] = set()
        for raw_src in sources:
            src = Path(raw_src).expanduser()
            if src.is_file():
                h_name = VlcLogReader.inferHost(src, default_host=host_arg)
                self._appendTarget(src, h_name, seen, out)
            elif src.is_dir():
                self._scanDir(src, host_arg, seen, out)
        out.sort(key=lambda item: (item["host"].lower(), item["rel_key"]))
        return out

    @staticmethod
    def _skipResult(wm_key: str, host: str, collect: bool) -> Dict[str, Any]:
        """Build standardized skip summary dict for an unchanged VLC log."""
        return {
            "file": wm_key,
            "host": host,
            "action": "skip",
            "rotated": False,
            "records_parsed": 0,
            "novel": 0,
            "deduplicated": 0,
            "legacy_ts_count": 0,
            "utc_ts_count": 0,
            "skipped_lines": 0,
            "novel_records": [] if collect else None,
        }

    def _reportProgress(
        self, progress: Any, novel_n: int, dedup_n: int
    ) -> None:
        """Emit parsed novel and deduplicated counts to ProgressReporter."""
        rep = takeout.ProgressReporter.coerce(progress)
        if rep is None:
            return
        if novel_n > 0:
            rep.recordEntry(count=novel_n, is_novel=True, stage=self.STREAM_NAME)
        if dedup_n > 0:
            rep.recordEntry(count=dedup_n, is_novel=False, stage=self.STREAM_NAME)

    def ingestFile(
        self,
        file_path: str | Path,
        host: str = "",
        legacy_tz: str = DEFAULT_TZ,
        tz_overrides: Optional[Mapping[str, str]] = None,
        rel_key: str = "",
        force_rescan: bool = False,
        dry_run: bool = False,
        collect_records: bool = False,
        watermarks: Optional[Dict[str, Dict[str, Any]]] = None,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Ingest one vlc.log[.gz] file with EOF-safe byte-offset watermarks."""
        fp = Path(file_path).expanduser().resolve()
        eff_host = VlcLogReader.inferHost(fp, default_host=host)
        wm_key = str(rel_key or "").strip() or self.watermarkKey(eff_host, fp.name)
        eff_tz = str(legacy_tz or self.DEFAULT_TZ).strip() or self.DEFAULT_TZ

        own_wm = watermarks is None
        wm_map = self.loadWatermarks() if own_wm else watermarks
        plan = self._planCursor(fp, wm_map.get(wm_key), force_rescan=force_rescan)
        if plan["action"] == "skip":
            return self._skipResult(wm_key, eff_host, collect_records)

        io_stats: Dict[str, Any] = {}
        parsed = list(
            VlcLogReader.iterFile(
                fp,
                host=eff_host,
                start_offset=int(plan["start_offset"]),
                start_line=int(plan["start_line"]),
                legacy_tz=eff_tz,
                tz_overrides=tz_overrides,
                source_file=wm_key,
                stats_out=io_stats,
            )
        )
        novel_n, dedup_n, novel_recs = self._storeBatch(
            parsed, dry_run=dry_run, id_key="event_id"
        )
        if parsed:
            self._reportProgress(progress, novel_n, dedup_n)

        if not dry_run:
            end_off = int(io_stats.get("end_offset", plan["size_bytes"]))
            wm_map[wm_key] = self._buildWatermark(
                fp,
                plan,
                end_off,
                int(io_stats.get("last_line") or 0),
                extra={"host": eff_host, "legacy_tz": eff_tz},
            )
            if own_wm:
                self.saveWatermarks(wm_map)

        return {
            "file": wm_key,
            "host": eff_host,
            "action": str(plan["action"]),
            "rotated": bool(plan["rotated"]),
            "records_parsed": int(io_stats.get("records_parsed") or len(parsed)),
            "novel": novel_n,
            "deduplicated": dedup_n,
            "legacy_ts_count": int(io_stats.get("legacy_ts_count") or 0),
            "utc_ts_count": int(io_stats.get("utc_ts_count") or 0),
            "skipped_lines": int(io_stats.get("skipped_lines") or 0),
            "novel_records": novel_recs if collect_records else None,
        }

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
        """Ingest one discovered VLC target via ingestFile."""
        eff_tz = str(
            kwargs.get("legacy_tz") or kwargs.get("tz") or self.DEFAULT_TZ
        ).strip()
        return self.ingestFile(
            Path(target["path"]),
            host=str(target.get("host") or kwargs.get("host") or ""),
            legacy_tz=eff_tz or self.DEFAULT_TZ,
            tz_overrides=kwargs.get("tz_overrides"),
            rel_key=str(target.get("rel_key") or ""),
            force_rescan=force_rescan,
            dry_run=dry_run,
            collect_records=collect_records,
            watermarks=watermarks,
            progress=progress,
        )

    def ingestSources(
        self,
        sources: Sequence[str | Path],
        host: str = "",
        tz: str = "",
        legacy_tz: str = "",
        tz_overrides: Optional[Mapping[str, str]] = None,
        force_rescan: bool = False,
        dry_run: bool = False,
        collect_records: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Discover and incrementally ingest vlc.log[.gz] source paths."""
        eff_tz = str(legacy_tz or tz or self.DEFAULT_TZ).strip() or self.DEFAULT_TZ
        return super().ingestSources(
            sources,
            force_rescan=force_rescan,
            dry_run=dry_run,
            collect_records=collect_records,
            progress=progress,
            host=host,
            tz=eff_tz,
            legacy_tz=eff_tz,
            tz_overrides=tz_overrides,
        )
