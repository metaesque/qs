"""Tier-1 UTC-Month SeekablePackShard store and cursor watermarks for Bash."""

from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set

from .HistoryParser import HistoryParser
from mxy.qs import streams, takeout  # BaseTier1Store, HostLayout, ProgressReporter


class Tier1Store(streams.BaseTier1Store):
    """Persists deduplicated redacted v1/v2 Bash records into UTC-Month shards."""

    STREAM_NAME = "bash"
    EXTRA_SUM_KEYS = ("redacted_commands", "redacted_secrets")

    def _discoverTargets(
        self, sources: Sequence[str | Path], **kwargs: Any
    ) -> List[Dict[str, Any]]:
        """Discover v1 <shell>.log and v2 <shell>/YYYY-MM.jsonl[.gz] targets."""
        host = str(kwargs.get("host") or "")
        shell = str(kwargs.get("shell") or kwargs.get("terminal") or "")
        out: List[Dict[str, Any]] = []
        seen: Set[Path] = set()
        for raw_src in sources:
            src = Path(raw_src).expanduser()
            for item in streams.HostLayout.discoverBash(
                [src], host_filter=host, shell_filter=shell
            ):
                resolved = Path(item["path"]).resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                out.append(item)
        return out

    @staticmethod
    def _skipResult(key: str, host: str, shell: str, collect: bool) -> Dict[str, Any]:
        """Build standardized skip summary dict for an unchanged Bash log file."""
        return {
            "source_file": key,
            "host": host,
            "shell": shell,
            "action": "skip",
            "rotated": False,
            "records_parsed": 0,
            "novel": 0,
            "deduplicated": 0,
            "redacted_commands": 0,
            "redacted_secrets": 0,
            "novel_records": [] if collect else None,
        }

    def ingestFile(
        self,
        file_path: str | Path,
        host: str = "",
        terminal: str = "",
        shell: str = "",
        tz: str = streams.HostLayout.DEFAULT_TZ,
        rel_key: str = "",
        force_rescan: bool = False,
        dry_run: bool = False,
        collect_records: bool = False,
        watermarks: Optional[Dict[str, Dict[str, Any]]] = None,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Ingest one v1 or v2 Bash log with per-file cursor watermarks."""
        fp = Path(file_path).expanduser().resolve()
        if not fp.is_file():
            raise FileNotFoundError(f"Bash history file not found: {fp}")

        inferred = HistoryParser.inferMeta(
            fp, default_host=host, default_terminal=terminal, default_shell=shell
        )
        eff_host, eff_shell = inferred["host"], inferred["shell"]
        is_v2 = fp.name.endswith((".jsonl", ".jsonl.gz"))
        default_key = (
            streams.HostLayout.bashWatermarkKey(eff_host, eff_shell, filename=fp.name)
            if is_v2
            else streams.HostLayout.bashWatermarkKey(eff_host, eff_shell)
        )
        key = str(rel_key or "").strip() or default_key

        own_wm = watermarks is None
        wm_map = self.loadWatermarks() if own_wm else watermarks
        prev = wm_map.get(key)
        plan = self._planCursor(fp, prev, force_rescan=force_rescan)
        if plan["action"] == "skip":
            return self._skipResult(key, eff_host, eff_shell, collect_records)

        init_sess = (
            dict(prev.get("session_meta") or {})
            if (plan["action"] == "resume" and isinstance(prev, Mapping))
            else None
        )
        parse_stats: Dict[str, Any] = {}
        parsed = list(
            HistoryParser.iterFile(
                fp,
                host=eff_host,
                shell=eff_shell,
                tz=tz,
                source_file=key,
                start_offset=int(plan["start_offset"]),
                start_line=int(plan["start_line"]),
                initial_session=init_sess,
                stats_out=parse_stats,
            )
        )
        novel_n, dedup_n, novel_recs = self._storeBatch(parsed, dry_run=dry_run)
        rep = takeout.ProgressReporter.coerce(progress)
        if rep is not None and parsed:
            if novel_n > 0:
                rep.recordEntry(count=novel_n, is_novel=True, stage=self.STREAM_NAME)
            if dedup_n > 0:
                rep.recordEntry(count=dedup_n, is_novel=False, stage=self.STREAM_NAME)
        red_cmds = sum(1 for r in parsed if int(r.get("redacted_count") or 0) > 0)
        red_secs = sum(int(r.get("redacted_count") or 0) for r in parsed)

        if not dry_run:
            end_offset = int(parse_stats.get("end_offset", plan["size_bytes"]))
            prev_total = int(prev.get("total_ingested") or 0) if prev else 0
            wm_map[key] = self._buildWatermark(
                fp,
                plan,
                end_offset,
                int(parse_stats.get("end_line") or 0),
                extra={
                    "source_file": key,
                    "host": eff_host,
                    "shell": eff_shell,
                    "terminal": eff_shell,
                    "session_meta": dict(parse_stats.get("session_meta") or {}),
                    "total_ingested": prev_total + novel_n,
                },
            )
            if own_wm:
                self.saveWatermarks(wm_map)

        return {
            "source_file": key,
            "host": eff_host,
            "shell": eff_shell,
            "action": plan["action"],
            "rotated": bool(plan["rotated"]),
            "records_parsed": len(parsed),
            "novel": novel_n,
            "deduplicated": dedup_n,
            "redacted_commands": red_cmds,
            "redacted_secrets": red_secs,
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
            shell=str(target.get("shell") or kwargs.get("shell") or ""),
            tz=str(kwargs.get("tz") or self.DEFAULT_TZ),
            rel_key=str(target.get("rel_key") or ""),
            force_rescan=force_rescan,
            dry_run=dry_run,
            collect_records=collect_records,
            watermarks=watermarks,
            progress=progress,
        )

    def _statsForIngest(self, **kwargs: Any) -> Dict[str, Any]:
        """Compute filtered Tier-1 stats matching ingestSources host/shell."""
        return self.stats(
            host=str(kwargs.get("host") or "").strip() or None,
            shell=str(kwargs.get("shell") or "").strip() or None,
        )

    def ingestSources(
        self,
        sources: Sequence[str | Path],
        host: str = "",
        terminal: str = "",
        shell: str = "",
        tz: str = streams.HostLayout.DEFAULT_TZ,
        force_rescan: bool = False,
        dry_run: bool = False,
        collect_records: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Discover and incrementally ingest per-host v1/v2 Bash logs."""
        eff_shell = str(shell or terminal or "").strip()
        return super().ingestSources(
            sources,
            force_rescan=force_rescan,
            dry_run=dry_run,
            collect_records=collect_records,
            progress=progress,
            host=host,
            shell=eff_shell,
            tz=tz,
        )

    def stats(
        self, host: Optional[str] = None, shell: Optional[str] = None
    ) -> Dict[str, Any]:
        """Return pack-shard and watermark telemetry filtered by host/shell."""
        s_filt = str(shell or "").strip().lower()
        if not s_filt:
            return super().stats(host=host)
        base = dict(self._shard.stats())
        wm_map = self.loadWatermarks()
        h_filt = str(host or "").strip().lower()
        matched_wm = sum(
            1
            for meta in wm_map.values()
            if (not h_filt or str(meta.get("host") or "").strip().lower() == h_filt)
            and str(meta.get("shell") or meta.get("terminal") or "").strip().lower() == s_filt
        )
        matched_recs = sum(
            1
            for rec in self.iterRecords()
            if (not h_filt or str(rec.get("host") or "").strip().lower() == h_filt)
            and str(rec.get("shell") or rec.get("terminal") or "").strip().lower() == s_filt
        )
        out: Dict[str, Any] = {
            **base,
            "record_count": matched_recs,
            "tracked_sources": matched_wm,
            "granularity": self.granularity,
            "watermarks_path": str(self.watermarksPath()),
            "shell_filter": s_filt,
        }
        if h_filt:
            out["host_filter"] = h_filt
        return out
