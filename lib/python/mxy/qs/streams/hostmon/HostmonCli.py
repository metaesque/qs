"""Companion QS CLI for the host-scoped hostmon episode stream."""

import argparse
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .EpisodeReader import EpisodeReader
from .HostmonStream import HostmonStream
from .TimelineStore import TimelineStore
from mxy import qs  # Paths, Stream
from mxy.core import log  # TextTable
from mxy.qs import streams  # BaseStreamCli, BaseTimelineStore


class HostmonCli(streams.BaseStreamCli):
    """CLI handler for hostmon episode ingest, Tier-1/2 stats, and search."""

    SCOPE_KIND: str = qs.Stream.SCOPE_HOST
    DEFAULT_TZ: str = EpisodeReader.DEFAULT_TZ

    @classmethod
    def _attachActions(cls, parser: argparse.ArgumentParser) -> None:
        """Attach host-scoped ingest, stats, and search subcommands."""
        act = parser.add_subparsers(dest="hostmon_action", required=True)

        p_ing = act.add_parser(
            "ingest",
            help="Ingest distilled hostmon episode JSONL files into Tier-1/2.",
        )
        cls.addHostIngestArgs(
            p_ing,
            default_format=TimelineStore.DEFAULT_DAY_FORMAT,
            valid_formats=streams.BaseTimelineStore.VALID_FORMATS,
            default_tz=cls.DEFAULT_TZ,
        )

        p_st = act.add_parser(
            "stats",
            help="Print Tier-1 shard and Tier-2 hostmon ledger stats.",
        )
        cls.addHostStatsArgs(p_st, default_tz=cls.DEFAULT_TZ)

        p_srch = act.add_parser(
            "search",
            help="Search Tier-2 hostmon timelines by regex, kind, and dates.",
        )
        cls.addHostSearchArgs(p_srch, default_tz=cls.DEFAULT_TZ)
        p_srch.add_argument("--kind", default=None, metavar="KIND")
        p_srch.add_argument(
            "--min-duration", type=float, default=None, metavar="SEC"
        )

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register the hostmon subcommand family on a parent QS CLI parser."""
        parser = sub.add_parser(
            "hostmon",
            help="Ingest, inspect, and search hostmon episode QS streams.",
        )
        cls._attachActions(parser)
        return parser

    @classmethod
    def buildParser(cls) -> argparse.ArgumentParser:
        """Build standalone parser for qs/bin/qs_hostmon.py."""
        parser = argparse.ArgumentParser(
            prog="qs_hostmon",
            description="Hostmon QS stream ingest, stats, and regex search.",
        )
        cls._attachActions(parser)
        return parser

    @classmethod
    def formatIngest(cls, payload: Mapping[str, Any]) -> str:
        """Render <=80-column summary table and receipts for hostmon ingest."""
        raw = payload.get("raw") or {}
        inter = payload.get("intermediary") or {}
        hosts = list(payload.get("hosts") or inter.get("hosts") or ())
        scope_lbl = cls.formatHostScope(hosts)
        rows = [
            {
                "metric": "Sources",
                "value": (
                    f"found={raw.get('files_discovered', 0)} "
                    f"scan={raw.get('files_scanned', 0)} "
                    f"skip={raw.get('files_skipped', 0)}"
                ),
            },
            {
                "metric": "Tier-1 CAS",
                "value": (
                    f"parsed={raw.get('records_parsed', 0)} "
                    f"novel={raw.get('novel', 0)} "
                    f"dedup={raw.get('deduplicated', 0)}"
                ),
            },
            {
                "metric": "Tier-2 Days",
                "value": (
                    f"days={inter.get('days_updated', 0)} "
                    f"added={inter.get('events_added', 0)} "
                    f"upd={inter.get('events_updated', 0)}"
                ),
            },
        ]
        if payload.get("dry_run"):
            rows.append({"metric": "Mode", "value": "dry-run (no files written)"})
        receipts = list(payload.get("output_rel_paths") or ())
        return cls.renderKvTable(
            f"[QS HOSTMON INGEST] {scope_lbl}",
            rows,
            receipts=receipts,
            max_width=80,
        )

    @classmethod
    def formatStats(cls, payload: Mapping[str, Any]) -> str:
        """Render <=80-column Tier-1/Tier-2 telemetry table for hostmon."""
        t1 = payload.get("tier1") or {}
        t2 = payload.get("tier2") or {}
        hosts = list(payload.get("hosts") or t2.get("hosts") or ())
        scope_lbl = cls.formatHostScope(
            hosts, str(payload.get("host_filter") or "")
        )
        span = (
            f"{t2.get('first_day_ymd') or '-'}..{t2.get('last_day_ymd') or '-'}"
            if t2.get("first_day_ymd")
            else "none"
        )
        by_kind = t2.get("by_kind") or {}
        kind_str = (
            ", ".join(f"{k}={v}" for k, v in sorted(by_kind.items()))
            if by_kind
            else "none"
        )
        top_apps = list(t2.get("top_apps") or ())[:3]
        apps_str = (
            ", ".join(
                f"{r.get('app', '?')}({cls.formatDuration(float(r.get('duration_sec') or 0.0))})"
                for r in top_apps
            )
            if top_apps
            else "none"
        )
        rows = [
            {
                "metric": "Tier-1 CAS",
                "value": (
                    f"recs={t1.get('record_count', 0)} "
                    f"sources={t1.get('tracked_sources', 0)}"
                ),
            },
            {
                "metric": "Tier-2 Days",
                "value": (
                    f"days={t2.get('day_count', 0)} "
                    f"events={t2.get('event_count', 0)} "
                    f"span={span}"
                ),
            },
            {
                "metric": "Dwell/Sec",
                "value": (
                    f"dur={cls.formatDuration(float(t2.get('total_duration_sec') or 0.0))} "
                    f"security={t2.get('security_events', 0)}"
                ),
            },
            {"metric": "By Kind", "value": kind_str},
            {"metric": "Top Apps", "value": apps_str},
        ]
        return cls.renderKvTable(
            f"[QS HOSTMON STATS] {scope_lbl}", rows, max_width=80
        )

    @classmethod
    def formatSearch(cls, payload: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable of matching hostmon episodes."""
        matches = list(payload.get("matches") or ())
        total = int(payload.get("total_matched") or len(matches))
        title = f"[QS HOSTMON SEARCH] {len(matches)}/{total} matches"
        if not matches:
            return f"{title}\nNo matching hostmon episodes."
        tbl = log.TextTable(
            [
                {"key": "date", "label": "DATE", "width": 10, "align": "left"},
                {"key": "host", "label": "HOST", "width": 10, "align": "left"},
                {"key": "kind", "label": "KIND", "width": 14, "align": "left"},
                {"key": "dur", "label": "DUR", "width": 9, "align": "right"},
                {"key": "title", "label": "TITLE", "width": 25, "align": "left"},
            ],
            title=title,
            max_width=80,
        )
        rows = [
            {
                "date": str(m.get("date_ymd") or ""),
                "host": str(m.get("host") or ""),
                "kind": str(m.get("event_kind") or ""),
                "dur": cls.formatDuration(float(m.get("duration_sec") or 0.0)),
                "title": str(m.get("title") or ""),
            }
            for m in matches
        ]
        return tbl.render(rows)

    @classmethod
    def runCli(cls, paths: Any, args: Any) -> int:
        """Execute parsed hostmon ingest, stats, or search command."""
        action = str(
            getattr(args, "hostmon_action", "") or getattr(args, "action", "")
        ).strip()
        as_json = bool(getattr(args, "as_json", False))
        tz = cls.resolveTz(args, default_tz=cls.DEFAULT_TZ)
        host = str(getattr(args, "host", "") or "").strip()
        stream = HostmonStream(paths=paths, host=host, tz=tz)

        if action == "ingest":
            res = stream.ingest(
                sources=getattr(args, "sources", None),
                host=host,
                tz=tz,
                day_format=getattr(args, "day_format", None),
                force_rescan=bool(getattr(args, "force_rescan", False)),
                from_scratch=bool(getattr(args, "from_scratch", False)),
                dry_run=bool(getattr(args, "dry_run", False)),
            )
            cls.emitOutput(res, cls.formatIngest, as_json=as_json)
            return 0

        if action == "stats":
            res = stream.cleanRaw(host=host)
            cls.emitOutput(res, cls.formatStats, as_json=as_json)
            return 0

        if action == "search":
            res = stream.search(
                pattern=getattr(args, "pattern", None),
                kind=getattr(args, "kind", None),
                host=host or None,
                min_duration=getattr(args, "min_duration", None),
                since_ymd=getattr(args, "since", None),
                until_ymd=getattr(args, "until", None),
                ignore_case=not bool(getattr(args, "case_sensitive", False)),
                limit=int(getattr(args, "limit", 50) or 50),
            )
            cls.emitOutput(res, cls.formatSearch, as_json=as_json)
            return 0

        raise ValueError(f"Unsupported hostmon action: {action!r}")

    @classmethod
    def main(
        cls,
        argv: Optional[Sequence[str]] = None,
        paths: Optional[qs.Paths] = None,
    ) -> int:
        """Parse CLI arguments and run hostmon subcommand returning exit code."""
        parser = cls.buildParser()
        args = parser.parse_args(list(argv) if argv is not None else None)
        eff_paths = paths if paths is not None else qs.Paths()
        return cls.runCli(eff_paths, args)
