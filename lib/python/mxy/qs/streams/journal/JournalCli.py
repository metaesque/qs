"""CLI handler for ingesting, inspecting, and searching Org journal streams."""

import argparse
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .JournalStream import JournalStream
from .OrgDayParser import OrgDayParser
from mxy import qs  # Paths, Stream
from mxy.core import log  # TextTable
from mxy.qs import streams  # BaseStreamCli, BaseTimelineStore


class JournalCli(streams.BaseStreamCli):
    """Subcommand CLI for mxy.qs.streams.journal with <=80-col output."""

    STREAM_NAME: str = "journal"
    SCOPE_KIND: str = qs.Stream.SCOPE_ACCOUNT

    @classmethod
    def _addSubcommands(cls, sub: Any) -> None:
        """Register ingest, stats, and search subcommands on subparsers."""
        p_ing = sub.add_parser("ingest", help="Ingest daily-*.org journal files")
        p_ing.add_argument("--account", default="", metavar="ACCOUNT")
        p_ing.add_argument("--source", action="append", dest="sources", metavar="PATH")
        p_ing.add_argument("--tz", default=OrgDayParser.DEFAULT_TZ, metavar="TZ")
        p_ing.add_argument(
            "--day-format",
            choices=streams.BaseTimelineStore.VALID_FORMATS,
            default=streams.BaseTimelineStore.FMT_PBL_GZ,
        )
        p_ing.add_argument("--force-rescan", action="store_true")
        p_ing.add_argument("--from-scratch", action="store_true")
        p_ing.add_argument("--dry-run", action="store_true")
        p_ing.add_argument("--json", action="store_true", dest="as_json")

        p_st = sub.add_parser("stats", help="Show Tier-1 and Tier-2 journal stats")
        p_st.add_argument("--account", default="", metavar="ACCOUNT")
        p_st.add_argument("--tz", default=OrgDayParser.DEFAULT_TZ, metavar="TZ")
        p_st.add_argument("--json", action="store_true", dest="as_json")

        p_srch = sub.add_parser("search", help="Search Tier-2 journal ledgers")
        p_srch.add_argument("pattern", nargs="?", default=None, metavar="REGEX")
        p_srch.add_argument("--account", default="", metavar="ACCOUNT")
        p_srch.add_argument("--tz", default=OrgDayParser.DEFAULT_TZ, metavar="TZ")
        p_srch.add_argument("--since", default=None, metavar="YYYY-MM-DD")
        p_srch.add_argument("--until", default=None, metavar="YYYY-MM-DD")
        p_srch.add_argument("-s", "--case-sensitive", action="store_true")
        p_srch.add_argument("-n", "--limit", type=int, default=50, metavar="N")
        p_srch.add_argument("--json", action="store_true", dest="as_json")

    @classmethod
    def configureParser(cls, subparsers: Any) -> argparse.ArgumentParser:
        """Attach journal subcommand tree onto parent QsCli subparsers."""
        parser = subparsers.add_parser(
            cls.STREAM_NAME, help="Org-mode daily journal stream"
        )
        sub = parser.add_subparsers(dest="journal_cmd", required=True)
        cls._addSubcommands(sub)
        return parser

    @classmethod
    def buildParser(cls) -> argparse.ArgumentParser:
        """Build standalone ArgumentParser for qs/bin/qs_journal.py."""
        parser = argparse.ArgumentParser(
            prog="qs_journal.py",
            description="Ingest, inspect, and search Org-mode daily journals.",
        )
        sub = parser.add_subparsers(dest="journal_cmd", required=True)
        cls._addSubcommands(sub)
        return parser

    @classmethod
    def formatIngest(cls, payload: Mapping[str, Any]) -> str:
        """Format journal ingest pipeline result as <=80-col TextTable."""
        raw = payload.get("raw") or {}
        inter = payload.get("intermediary") or {}
        scopes = inter.get("scopes") or []
        scope_lbl = ",".join(scopes) if scopes else "none"
        rows = [
            {
                "metric": "Sources",
                "value": (
                    f"found={int(raw.get('files_discovered') or 0)} "
                    f"scan={int(raw.get('files_scanned') or 0)} "
                    f"skip={int(raw.get('files_skipped') or 0)}"
                ),
            },
            {
                "metric": "Tier-1",
                "value": (
                    f"parsed={int(raw.get('records_parsed') or 0)} "
                    f"novel={int(raw.get('novel') or 0)} "
                    f"dedup={int(raw.get('deduplicated') or 0)}"
                ),
            },
            {
                "metric": "Tier-2",
                "value": (
                    f"accounts={scope_lbl} "
                    f"days={int(inter.get('days_updated') or 0)} "
                    f"events={int(inter.get('events_upserted') or 0)}"
                ),
            },
            {
                "metric": "Mode",
                "value": "dry-run" if inter.get("dry_run") else "applied",
            },
        ]
        receipts = list(inter.get("written_paths") or ())
        return cls.renderKvTable(
            "[QS JOURNAL INGEST]", rows, receipts=receipts, max_width=80
        )

    @classmethod
    def formatStats(cls, payload: Mapping[str, Any]) -> str:
        """Format journal Tier-1 and Tier-2 summary stats as <=80-col table."""
        t1 = payload.get("tier1") or {}
        t2_map = payload.get("tier2") or {}
        scopes = list(payload.get("scopes") or ())
        total_days = sum(int(v.get("days") or 0) for v in t2_map.values())
        total_ev = sum(int(v.get("total_events") or 0) for v in t2_map.values())
        mins = [str(v.get("min_date") or "") for v in t2_map.values() if v.get("min_date")]
        maxs = [str(v.get("max_date") or "") for v in t2_map.values() if v.get("max_date")]
        span = f"{min(mins)}..{max(maxs)}" if mins and maxs else "none"
        rows = [
            {
                "metric": "Accounts",
                "value": ",".join(scopes) if scopes else "none",
            },
            {
                "metric": "Tier-1 Shards",
                "value": (
                    f"records={int(t1.get('record_count') or 0)} "
                    f"sources={int(t1.get('tracked_sources') or 0)}"
                ),
            },
            {
                "metric": "Tier-2 Ledgers",
                "value": f"days={total_days} events={total_ev}",
            },
            {"metric": "Date Span", "value": span},
        ]
        return cls.renderKvTable("[QS JOURNAL STATS]", rows, max_width=80)

    @classmethod
    def formatSearch(cls, payload: Mapping[str, Any]) -> str:
        """Format journal search hits as <=80-column TextTable."""
        hits: Sequence[Mapping[str, Any]] = payload.get("hits") or ()
        pat = str(payload.get("pattern") or "*")
        tbl = log.TextTable(
            [
                {"key": "date", "label": "DATE", "width": 10, "align": "left"},
                {"key": "account", "label": "ACCOUNT", "width": 10, "align": "left"},
                {"key": "src", "label": "TOPIC", "width": 14, "align": "left"},
                {"key": "summary", "label": "SUBTOPIC", "width": 36, "align": "left"},
            ],
            title=f"[QS JOURNAL SEARCH] ({len(hits)} hits, q={pat})",
            max_width=80,
        )
        rows = [
            {
                "date": str(ev.get("date_ymd") or ""),
                "account": str(ev.get("account") or ""),
                "src": str(ev.get("src") or ""),
                "summary": str(ev.get("src2") or ev.get("text_body") or "").replace(
                    "\n", " "
                ),
            }
            for ev in hits
        ]
        return tbl.render(rows)

    @classmethod
    def runCli(cls, paths: Any, args: Any) -> int:
        """Execute parsed journal ingest, stats, or search command."""
        cmd = str(getattr(args, "journal_cmd", "") or "").strip().lower()
        as_json = bool(getattr(args, "as_json", False))
        tz = cls.resolveTz(args, default_tz=OrgDayParser.DEFAULT_TZ)
        acct = str(getattr(args, "account", "") or "").strip()
        stream = JournalStream(paths=paths, account=acct)

        if cmd == "ingest":
            payload = stream.runPipeline(
                includeClean=False,
                sources=getattr(args, "sources", None),
                account=acct,
                tz=tz,
                day_format=getattr(args, "day_format", None),
                force_rescan=bool(getattr(args, "force_rescan", False)),
                from_scratch=bool(getattr(args, "from_scratch", False)),
                dry_run=bool(getattr(args, "dry_run", False)),
            )
            cls.emitOutput(payload, cls.formatIngest, as_json=as_json)
            return 0
        if cmd == "stats":
            payload = stream.stats(scope=acct or None)
            cls.emitOutput(payload, cls.formatStats, as_json=as_json)
            return 0
        if cmd == "search":
            pat = getattr(args, "pattern", None)
            hits = stream.search(
                pat,
                scope=acct or None,
                since=getattr(args, "since", None),
                until=getattr(args, "until", None),
                case_sensitive=bool(getattr(args, "case_sensitive", False)),
                limit=int(getattr(args, "limit", 50) or 50),
            )
            payload = {
                "stream": cls.STREAM_NAME,
                "pattern": pat or "",
                "count": len(hits),
                "hits": hits,
            }
            cls.emitOutput(payload, cls.formatSearch, as_json=as_json)
            return 0
        raise ValueError(f"Unsupported journal subcommand: {cmd!r}")

    @classmethod
    def main(
        cls,
        argv: Optional[Sequence[str]] = None,
        paths: Optional[Any] = None,
    ) -> int:
        """Standalone CLI entrypoint invoked by qs/bin/qs_journal.py."""
        parser = cls.buildParser()
        args = parser.parse_args(list(argv) if argv is not None else None)
        eff_paths = paths if paths is not None else qs.Paths()
        return cls.runCli(eff_paths, args)
