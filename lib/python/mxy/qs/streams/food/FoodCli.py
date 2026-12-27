"""Companion QS CLI for the decoupled MetaFood stream (ingest/stats/search)."""

import argparse
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .FoodExportReader import FoodExportReader
from .FoodStream import FoodStream
from .TimelineStore import TimelineStore
from mxy import qs  # Paths, Stream
from mxy.core import log  # TextTable
from mxy.qs import streams  # BaseStreamCli, BaseTimelineStore


class FoodCli(streams.BaseStreamCli):
    """CLI handler for MetaFood JSONL ingest, Tier-1/2 stats, and search."""

    SCOPE_KIND: str = qs.Stream.SCOPE_ACCOUNT
    DEFAULT_TZ: str = FoodExportReader.DEFAULT_TZ

    @classmethod
    def _attachActions(cls, parser: argparse.ArgumentParser) -> None:
        """Attach ingest, stats, and search subcommands onto parser."""
        act = parser.add_subparsers(dest="food_action", required=True)

        p_ing = act.add_parser(
            "ingest", help="Ingest MetaFood JSONL exports into Tier-1 and Tier-2."
        )
        p_ing.add_argument(
            "--source", action="append", dest="sources", metavar="PATH"
        )
        p_ing.add_argument("--scope", default="", metavar="SCOPE")
        p_ing.add_argument("--tz", default=cls.DEFAULT_TZ, metavar="TZ")
        p_ing.add_argument(
            "--day-format",
            choices=tuple(streams.BaseTimelineStore.VALID_FORMATS),
            default=TimelineStore.DEFAULT_DAY_FORMAT,
        )
        p_ing.add_argument("--force-rescan", action="store_true")
        p_ing.add_argument("--from-scratch", action="store_true")
        p_ing.add_argument("--dry-run", action="store_true")
        p_ing.add_argument("--json", action="store_true", dest="as_json")

        p_st = act.add_parser(
            "stats", help="Print Tier-1 shard and Tier-2 food ledger stats."
        )
        p_st.add_argument("--scope", default="", metavar="SCOPE")
        p_st.add_argument("--tz", default=cls.DEFAULT_TZ, metavar="TZ")
        p_st.add_argument("--json", action="store_true", dest="as_json")

        p_srch = act.add_parser(
            "search", help="Search Tier-2 food timelines by regex and dates."
        )
        p_srch.add_argument("pattern", nargs="?", default=None, metavar="REGEX")
        p_srch.add_argument("--scope", default=None, metavar="SCOPE")
        p_srch.add_argument("--since", default=None, metavar="YYYY-MM-DD")
        p_srch.add_argument("--until", default=None, metavar="YYYY-MM-DD")
        p_srch.add_argument("-s", "--case-sensitive", action="store_true")
        p_srch.add_argument("-n", "--limit", type=int, default=50, metavar="N")
        p_srch.add_argument("--json", action="store_true", dest="as_json")

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register the food subcommand family on a parent QS CLI parser."""
        parser = sub.add_parser(
            "food", help="Ingest, inspect, and search MetaFood QS streams."
        )
        cls._attachActions(parser)
        return parser

    @classmethod
    def buildParser(cls) -> argparse.ArgumentParser:
        """Build standalone parser for qs/bin/qs_food.py."""
        parser = argparse.ArgumentParser(
            prog="qs_food",
            description="MetaFood QS stream ingest, stats, and regex search.",
        )
        cls._attachActions(parser)
        return parser

    @classmethod
    def formatIngest(cls, payload: Mapping[str, Any]) -> str:
        """Render <=80-column summary table and receipts for food ingest."""
        raw = payload.get("raw") or {}
        inter = payload.get("intermediary") or {}
        scopes = list(inter.get("scopes") or ())
        scope_lbl = ",".join(scopes) if scopes else "none"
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
                    f"events={inter.get('events_upserted', 0)} "
                    f"scopes={scope_lbl}"
                ),
            },
        ]
        if raw.get("dry_run") or inter.get("dry_run"):
            rows.append({"metric": "Mode", "value": "dry-run (no files written)"})
        receipts = list(inter.get("written_paths") or ())
        return cls.renderKvTable(
            "[QS FOOD INGEST]", rows, receipts=receipts, max_width=80
        )

    @classmethod
    def formatStats(cls, payload: Mapping[str, Any]) -> str:
        """Render <=80-column Tier-1 and per-scope Tier-2 food statistics."""
        t1 = payload.get("tier1") or {}
        t2_map = payload.get("tier2") or {}
        span = (
            f"{t1['date_min']}..{t1['date_max']}"
            if t1.get("date_min") and t1.get("date_max")
            else "none"
        )
        kv = cls.renderKvTable(
            "[QS FOOD STATS]",
            [
                {
                    "metric": "Tier-1 Recs",
                    "value": (
                        f"total={t1.get('record_count', 0)} "
                        f"meals={t1.get('meal_records', 0)} "
                        f"days={t1.get('day_records', 0)}"
                    ),
                },
                {
                    "metric": "Date Span",
                    "value": f"{span} (sources={t1.get('tracked_sources', 0)})",
                },
            ],
            max_width=80,
        )
        if not t2_map:
            return kv
        tbl = log.TextTable(
            [
                {"key": "scope", "label": "SCOPE", "width": 16, "align": "left"},
                {"key": "days", "label": "DAYS", "width": 6, "align": "right"},
                {"key": "meals", "label": "MEALS", "width": 6, "align": "right"},
                {"key": "kcal", "label": "AVG KCAL", "width": 10, "align": "right"},
                {"key": "prot", "label": "AVG PRO", "width": 9, "align": "right"},
                {"key": "span", "label": "RANGE", "width": 21, "align": "left"},
            ],
            title="[TIER-2 SCOPES]",
            max_width=80,
        )
        rows = []
        for sc in sorted(t2_map.keys()):
            st = t2_map[sc] or {}
            rng = (
                f"{st['date_min']}..{st['date_max']}"
                if st.get("date_min") and st.get("date_max")
                else "-"
            )
            rows.append(
                {
                    "scope": sc,
                    "days": str(st.get("day_count", 0)),
                    "meals": str(st.get("meal_events", 0)),
                    "kcal": f"{float(st.get('mean_daily_kcal', 0.0)):.0f}",
                    "prot": f"{float(st.get('mean_daily_protein', 0.0)):.1f}g",
                    "span": rng,
                }
            )
        return kv + "\n" + tbl.render(rows)

    @classmethod
    def formatSearch(cls, payload: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable of food Tier-2 regex search hits."""
        hits = list(payload.get("hits") or ())
        pat = str(payload.get("pattern") or ".")
        tbl = log.TextTable(
            [
                {"key": "date", "label": "DATE", "width": 10, "align": "left"},
                {"key": "scope", "label": "SCOPE", "width": 12, "align": "left"},
                {"key": "kind", "label": "KIND", "width": 9, "align": "left"},
                {"key": "title", "label": "TITLE", "width": 41, "align": "left"},
            ],
            title=f"[QS FOOD SEARCH] '{pat}' ({len(hits)} hits)",
            max_width=80,
        )
        rows = [
            {
                "date": str(h.get("date_ymd") or ""),
                "scope": str(h.get("scope") or ""),
                "kind": str(h.get("event_kind") or ""),
                "title": str(h.get("title") or ""),
            }
            for h in hits
        ]
        return tbl.render(rows)

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute parsed food ingest, stats, or search CLI subcommand."""
        action = str(getattr(args, "food_action", "stats") or "stats").strip()
        as_json = bool(getattr(args, "as_json", False))
        stream = FoodStream(paths=paths)

        if action == "ingest":
            tz = cls.resolveTz(args, default_tz=cls.DEFAULT_TZ)
            res = stream.runPipeline(
                includeClean=False,
                sources=getattr(args, "sources", None),
                scope=str(getattr(args, "scope", "") or ""),
                tz=tz,
                day_format=getattr(
                    args, "day_format", TimelineStore.DEFAULT_DAY_FORMAT
                ),
                force_rescan=bool(getattr(args, "force_rescan", False)),
                from_scratch=bool(getattr(args, "from_scratch", False)),
                dry_run=bool(getattr(args, "dry_run", False)),
            )
            cls.emitOutput(res, cls.formatIngest, as_json=as_json)
            return 0

        if action == "stats":
            scope = str(getattr(args, "scope", "") or "").strip() or None
            res = stream.stats(scope=scope)
            cls.emitOutput(res, cls.formatStats, as_json=as_json)
            return 0

        if action == "search":
            pat = str(getattr(args, "pattern", None) or ".")
            hits = stream.search(
                pat,
                scope=getattr(args, "scope", None),
                since=getattr(args, "since", None),
                until=getattr(args, "until", None),
                case_sensitive=bool(getattr(args, "case_sensitive", False)),
                limit=int(getattr(args, "limit", 50)),
            )
            payload = {"stream": "food", "pattern": pat, "count": len(hits), "hits": hits}
            cls.emitOutput(payload, cls.formatSearch, as_json=as_json)
            return 0

        raise ValueError(f"Unsupported food CLI action: {action!r}")

    @classmethod
    def main(
        cls,
        argv: Optional[Sequence[str]] = None,
        paths: Optional[Any] = None,
    ) -> int:
        """Parse standalone qs_food arguments and execute the food CLI."""
        parser = cls.buildParser()
        args = parser.parse_args(list(argv) if argv is not None else None)
        eff_paths = paths if paths is not None else qs.Paths()
        return cls.runCli(eff_paths, args)
