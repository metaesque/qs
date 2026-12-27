"""Tier-1 UTC-Month SeekablePackShard store and cursor watermarks for Emacs."""

from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set

from .EmacsLogReader import EmacsLogReader
from mxy.qs import streams, takeout  # BaseTier1Store, HostLayout, ProgressReporter


class Tier1Store(streams.BaseTier1Store):
    """Persists deduplicated scrubbed v1/v2 Emacs records into UTC-Month shards."""

    STREAM_NAME = "emacs"
    EXTRA_SUM_KEYS = ("redacted_entries", "redacted_items")

    def _discoverTargets(
        self, sources: Sequence[str | Path], **kwargs: Any
    ) -> List[Dict[str, Any]]:
        """Discover v1 <host>/emacs.log[.gz] and v2 <host>/emacs/YYYY-MM.jsonl[.gz]."""
        host = str(kwargs.get("host") or "")
        out: List[Dict[str, Any]] = []
        seen: Set[Path] = set()
        for item in streams.HostLayout.discoverEmacs(sources, host_filter=host):
            resolved = Path(item["path"]).resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            out.append(item)
        return out

    @staticmethod
    def _skipResult(wm_key: str, host: str, collect: bool) -> Dict[str, Any]:
        """Build standardized skip summary dict for an unchanged Emacs log file."""
        return {
            "file": wm_key,
            "host": host,
            "action": "skip",
            "rotated": False,
            "records_parsed": 0,
            "novel": 0,
            "deduplicated": 0,
            "redacted_entries": 0,
            "redacted_items": 0,
            "novel_records": [] if collect else None,
        }

    def ingestFile(
        self,
        file_path: str | Path,
        host: str = "",
        session_id: str = "",
        tz: str = streams.HostLayout.DEFAULT_TZ,
        rel_key: str = "",
        force_rescan: bool = False,
        dry_run: bool = False,
        collect_records: bool = False,
        watermarks: Optional[Dict[str, Dict[str, Any]]] = None,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Ingest one v1 or v2 Emacs log with per-file cursor watermarks."""
        fp = Path(file_path).expanduser().resolve()
        inferred = EmacsLogReader.inferMeta(
            fp, default_host=host, default_session=session_id
        )
        eff_host = inferred["host"]
        wm_key = str(rel_key or "").strip()
        if not wm_key:
            is_v2 = fp.name.endswith((".jsonl", ".jsonl.gz"))
            if is_v2:
                wm_key = streams.HostLayout.emacsWatermarkKey(
                    eff_host, fp.name, subdir=streams.HostLayout.EMACS_SUBDIR
                )
            else:
                fname = (
                    streams.HostLayout.EMACS_LOG_NAME
                    if fp.name.lower() in ("emacs.log", "emacs.log.gz")
                    else fp.name
                )
                wm_key = streams.HostLayout.emacsWatermarkKey(eff_host, fname)

        own_wm = watermarks is None
        wm_map = self.loadWatermarks() if own_wm else watermarks
        plan = self._planCursor(fp, wm_map.get(wm_key), force_rescan=force_rescan)
        if plan["action"] == "skip":
            return self._skipResult(wm_key, eff_host, collect_records)

        io_stats: Dict[str, Any] = {}
        parsed = list(
            EmacsLogReader.iterFile(
                fp,
                host=eff_host,
                session_id=inferred["session_id"],
                start_offset=int(plan["start_offset"]),
                start_line=int(plan["start_line"]),
                tz=tz,
                source_file=wm_key,
                stats_out=io_stats,
            )
        )
        novel_n, dedup_n, novel_recs = self._storeBatch(
            parsed, dry_run=dry_run, id_key="event_id"
        )
        rep = takeout.ProgressReporter.coerce(progress)
        if rep is not None and parsed:
            if novel_n > 0:
                rep.recordEntry(count=novel_n, is_novel=True, stage=self.STREAM_NAME)
            if dedup_n > 0:
                rep.recordEntry(count=dedup_n, is_novel=False, stage=self.STREAM_NAME)
        red_entries = sum(1 for r in parsed if int(r.get("redacted_count") or 0) > 0)
        red_items = sum(int(r.get("redacted_count") or 0) for r in parsed)

        if not dry_run:
            end_off = int(io_stats.get("end_offset", plan["size_bytes"]))
            wm_map[wm_key] = self._buildWatermark(
                fp,
                plan,
                end_off,
                int(io_stats.get("last_line") or 0),
                extra={"host": eff_host},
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
            "redacted_entries": red_entries,
            "redacted_items": red_items,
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
        """Ingest one discovered HostLayout target via ingestFile."""
        return self.ingestFile(
            Path(target["path"]),
            host=str(target.get("host") or kwargs.get("host") or ""),
            session_id=str(kwargs.get("session_id") or ""),
            tz=str(kwargs.get("tz") or self.DEFAULT_TZ),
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
        session_id: str = "",
        tz: str = streams.HostLayout.DEFAULT_TZ,
        force_rescan: bool = False,
        dry_run: bool = False,
        collect_records: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Discover and incrementally ingest per-host v1/v2 Emacs logs."""
        return super().ingestSources(
            sources,
            force_rescan=force_rescan,
            dry_run=dry_run,
            collect_records=collect_records,
            progress=progress,
            host=host,
            session_id=session_id,
            tz=tz,
        )
