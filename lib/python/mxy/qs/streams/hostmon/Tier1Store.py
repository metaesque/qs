"""Tier-1 SeekablePackShard and cursor-watermark store for hostmon episodes."""

from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .EpisodeReader import EpisodeReader
from mxy.qs import streams  # BaseTier1Store


class Tier1Store(streams.BaseTier1Store):
    """Stores deduplicated hostmon episode JSONL rows in UTC-Month shards."""

    STREAM_NAME: str = "hostmon"
    DEFAULT_TZ: str = EpisodeReader.DEFAULT_TZ
    EXTRA_SUM_KEYS = (
        "malformed_lines",
        "filtered_out",
    )

    def _discoverTargets(
        self, sources: Sequence[str | Path], **kwargs: Any
    ) -> List[Dict[str, Any]]:
        """Discover sorted unique *.jsonl and *.jsonl.gz episode files."""
        host_filter = str(kwargs.get("host") or "").strip()
        files = EpisodeReader.discoverFiles(sources, host_filter=host_filter)
        return [
            {
                "path": fp,
                "rel_key": fp.as_posix(),
                "host": EpisodeReader.inferHost(fp),
                "label": fp.name,
            }
            for fp in files
        ]

    @staticmethod
    def _watermarkKey(rel_key: str, host_filter: str) -> str:
        """Build collision-free watermark key isolating host-filtered scans."""
        clean = (
            EpisodeReader.normHost(host_filter, fallback="")
            if str(host_filter or "").strip()
            else ""
        )
        return f"{rel_key}#host={clean}" if clean else rel_key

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
        """Incrementally parse one episode file, persist shards, and mark cursor."""
        _ = progress
        fp = Path(target["path"]).expanduser().resolve()
        rel_key = str(target.get("rel_key") or fp.as_posix())
        tz = str(kwargs.get("tz") or self.DEFAULT_TZ).strip() or self.DEFAULT_TZ
        host_filter = str(kwargs.get("host") or "").strip()
        wm_key = self._watermarkKey(rel_key, host_filter)
        plan = self._planCursor(
            fp, watermarks.get(wm_key), force_rescan=force_rescan
        )
        if plan["action"] == "skip":
            return {
                "file": rel_key,
                "action": "skip",
                "rotated": False,
                "records_parsed": 0,
                "novel": 0,
                "deduplicated": 0,
                "malformed_lines": 0,
                "filtered_out": 0,
                "novel_records": [] if collect_records else None,
            }

        read_res = EpisodeReader.readFromOffset(
            fp,
            start_offset=int(plan["start_offset"]),
            start_line=int(plan["start_line"]),
            tz=tz,
            host_filter=host_filter,
        )
        recs = read_res["records"]
        novel_n, dedup_n, novel_recs = self._storeBatch(
            recs, dry_run=dry_run, id_key="logical_id"
        )
        if not dry_run:
            inferred_host = str(target.get("host") or EpisodeReader.inferHost(fp))
            watermarks[wm_key] = self._buildWatermark(
                fp,
                plan,
                int(read_res["end_offset"]),
                int(read_res["line_number"]),
                extra={
                    "host": inferred_host,
                    "host_filter": host_filter,
                    "tz": tz,
                },
            )
        return {
            "file": rel_key,
            "action": plan["action"],
            "rotated": bool(plan["rotated"]),
            "records_parsed": len(recs),
            "novel": novel_n,
            "deduplicated": dedup_n,
            "malformed_lines": int(read_res["malformed_lines"]),
            "filtered_out": int(read_res["filtered_out"]),
            "novel_records": novel_recs if collect_records else None,
        }

    def recordsByHost(
        self, host: Optional[str] = None
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Group stored Tier-1 hostmon episodes chronologically by host."""
        filt = (
            EpisodeReader.normHost(host, fallback="")
            if str(host or "").strip()
            else ""
        )
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for rec in self.iterRecords():
            rec_host = EpisodeReader.normHost(str(rec.get("host") or ""))
            if filt and rec_host != filt:
                continue
            grouped.setdefault(rec_host, []).append(rec)
        for items in grouped.values():
            items.sort(
                key=lambda r: (
                    int(r.get("start_epoch_ms") or 0),
                    str(r.get("kind") or ""),
                    str(r.get("episode_id") or ""),
                )
            )
        return {k: grouped[k] for k in sorted(grouped.keys())}

    def discoveredHosts(self) -> List[str]:
        """Return sorted unique host slugs present in Tier-1 shards."""
        return list(self.recordsByHost().keys())

    def stats(self, host: Optional[str] = None) -> Dict[str, Any]:
        """Return pack-shard, host, episode-kind, and date-span telemetry."""
        base = super().stats(host=host)
        grouped = self.recordsByHost(host=host)
        all_recs = [r for items in grouped.values() for r in items]
        by_kind: Dict[str, int] = {}
        dates: List[str] = []
        for rec in all_recs:
            kind = str(rec.get("kind") or "unknown").strip().lower() or "unknown"
            by_kind[kind] = by_kind.get(kind, 0) + 1
            ymd = str(rec.get("date_ymd") or "").strip()
            if ymd:
                dates.append(ymd)
        uniq_dates = sorted(set(dates))
        base["record_count"] = len(all_recs)
        base["hosts"] = sorted(grouped.keys())
        base["by_kind"] = {k: by_kind[k] for k in sorted(by_kind.keys())}
        base["date_min"] = uniq_dates[0] if uniq_dates else None
        base["date_max"] = uniq_dates[-1] if uniq_dates else None
        if host and str(host).strip():
            base["host_filter"] = EpisodeReader.normHost(host)
        return base
