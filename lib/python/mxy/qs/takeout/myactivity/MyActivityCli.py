"""Zero-CWD CLI subcommands (ingest, stats, products, search, reconstruct)."""

import argparse
from typing import Any, Dict, List, Mapping, Optional

from mxy.qs import streams, takeout  # BaseStreamCli, ProgressReporter

from .MyActivityStream import MyActivityStream
from .TimelineStore import TimelineStore


class MyActivityCli(streams.BaseStreamCli):
    """Implements qs gactivity {ingest,stats,products,search,reconstruct} CLI."""

    @classmethod
    def formatIngest(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable My Activity ingest summary and receipts."""
        raw = res.get("raw") or {}
        t2 = res.get("tier2") or {}
        rows = [
            {"metric": "Account", "value": str(res.get("account") or "")},
            {"metric": "Products", "value": str(int(raw.get("products_compacted") or 0))},
            {"metric": "Tier-1 Cells", "value": f"{int(raw.get('total_cells') or 0)} (new={int(raw.get('novel_cells') or 0)})"},
            {"metric": "Deleted Raw", "value": str(int(raw.get("deleted_monoliths") or 0))},
            {"metric": "Sidecars", "value": str(int(raw.get("sidecars_archived") or 0))},
            {"metric": "Tier-2 Events", "value": str(int(t2.get("total_events") or 0))},
            {"metric": "Twins Merged", "value": f"{int(t2.get('twins_collapsed') or 0)} (json+={int(t2.get('json_upgrades') or 0)})"},
            {"metric": "Days Updated", "value": str(int(t2.get("days_updated") or 0))},
        ]
        return cls.renderKvTable(
            "[MY ACTIVITY INGEST]",
            rows,
            receipts=list(t2.get("written_paths") or ()),
        )

    @classmethod
    def formatStats(cls, audit: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable status for My Activity Tier-1 and Tier-2."""
        t1 = audit.get("tier1") or {}
        t2 = audit.get("tier2") or {}
        twins = t2.get("twin_stats") or {}
        span = (
            f"{t2.get('min_date')}..{t2.get('max_date')}"
            if t2.get("min_date")
            else "-"
        )
        rows = [
            {"metric": "Account", "value": str(audit.get("account") or "")},
            {"metric": "T1 Products", "value": str(int(t1.get("product_count") or 0))},
            {"metric": "T1 Records", "value": f"{int(t1.get('total_records') or 0)} ({int(t1.get('total_shards') or 0)} shards)"},
            {"metric": "T1 Bytes", "value": str(int(t1.get("compressed_bytes") or 0))},
            {"metric": "T2 Events", "value": f"{int(t2.get('total_events') or 0)} ({int(t2.get('days') or 0)} days)"},
            {"metric": "T2 Products", "value": str(int(t2.get("product_count") or 0))},
            {"metric": "Date Span", "value": span},
            {"metric": "Twins Merged", "value": f"{int(twins.get('twins_collapsed') or 0)} (json+={int(twins.get('json_upgrades') or 0)})"},
        ]
        return cls.renderKvTable("[MY ACTIVITY STATS]", rows)

    @classmethod
    def formatProducts(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column per-product breakdown table for My Activity."""
        items = list(res.get("products") or ())
        if not items:
            return "[MY ACTIVITY PRODUCTS] (0 products ingested)"
        rows = [
            {
                "metric": str(p.get("slug") or "")[:15],
                "value": f"{int(p.get('count') or 0)} ({p.get('min_date', '')}..{p.get('max_date', '')})",
            }
            for p in items
        ]
        return cls.renderKvTable(
            f"[MY ACTIVITY PRODUCTS: {res.get('account', '')}]", rows
        )

    @classmethod
    def formatSearch(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column search hits for My Activity Tier-2 ledgers."""
        hits = list(res.get("hits") or ())
        if not hits:
            return f"[MY ACTIVITY SEARCH] 0 hits for {res.get('pattern', '')!r}"
        lines = [f"[MY ACTIVITY SEARCH] {len(hits)} hit(s) ({res.get('account', '')})"]
        for ev in hits:
            ymd = str(ev.get("date_ymd") or "")
            slug = str(ev.get("subaccount") or "")[:10]
            title = str(ev.get("title") or "").replace("\n", " ")[:54]
            lines.append(f"{ymd} [{slug}] {title}"[:80])
        return "\n".join(lines)

    @classmethod
    def formatReconstruct(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column summary for My Activity verify/reconstruct."""
        rows = [
            {"metric": "Account", "value": str(res.get("account") or "")},
            {"metric": "Snapshot", "value": str(res.get("snapshot_id") or "")},
            {"metric": "Verify Only", "value": str(bool(res.get("verify_only")))},
            {"metric": "Emitted", "value": str(int(res.get("emitted_count") or 0))},
            {"metric": "Parity OK", "value": str(bool(res.get("parity_ok", True)))},
        ]
        if res.get("product_slug"):
            rows.insert(2, {"metric": "Product", "value": str(res["product_slug"])})
        else:
            rows.insert(2, {"metric": "Products", "value": str(int(res.get("product_count") or 0))})
        receipts = [str(res["output_path"])] if res.get("output_path") else []
        return cls.renderKvTable("[MY ACTIVITY RECONSTRUCT]", rows, receipts=receipts)

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register zero-CWD gactivity subcommands on the parent CLI parser."""
        p = sub.add_parser(
            "gactivity",
            help="Ingest, inspect, search, and reconstruct Takeout My Activity.",
        )
        g_sub = p.add_subparsers(dest="gactivity_cmd")

        p_in = g_sub.add_parser("ingest", help="Compact and ingest non-Gemini My Activity.")
        p_in.add_argument("--account", default=None, help="Google account slug.")
        p_in.add_argument("--snapshot", action="append", default=None, help="Snapshot ID filter.")
        p_in.add_argument("--product", action="append", default=None, help="Product slug/name filter.")
        p_in.add_argument("--keep-raw", action="store_true", help="Preserve raw monoliths after parity.")
        p_in.add_argument("--no-sidecars", action="store_true", help="Skip loose sidecar CAS archival.")
        p_in.add_argument("--from-scratch", action="store_true", help="Rebuild Tier-2 ledgers from scratch.")
        p_in.add_argument("--format", default=TimelineStore.DEFAULT_DAY_FORMAT, choices=TimelineStore.VALID_FORMATS)
        p_in.add_argument("--dry-run", action="store_true", help="Preview without mutating disk.")
        p_in.add_argument("--json", action="store_true", help="Emit JSON output.")

        p_st = g_sub.add_parser("stats", help="Show Tier-1 and Tier-2 My Activity stats.")
        p_st.add_argument("--account", default=None, help="Google account slug.")
        p_st.add_argument("--product", default=None, help="Optional single product slug.")
        p_st.add_argument("--json", action="store_true", help="Emit JSON output.")

        p_pr = g_sub.add_parser("products", help="List ingested My Activity product counts.")
        p_pr.add_argument("--account", default=None, help="Google account slug.")
        p_pr.add_argument("--json", action="store_true", help="Emit JSON output.")

        p_sr = g_sub.add_parser("search", help="Search Tier-2 My Activity ledgers by regex.")
        p_sr.add_argument("pattern", nargs="?", default=None, help="Regex search pattern.")
        p_sr.add_argument("--account", default=None, help="Google account slug.")
        p_sr.add_argument("--product", default=None, help="Filter by product slug/name.")
        p_sr.add_argument("--verb", default=None, help="Filter by leading action verb.")
        p_sr.add_argument("--domain", default=None, help="Filter by domain substring.")
        p_sr.add_argument("--since", default=None, help="Start date YYYY-MM-DD.")
        p_sr.add_argument("--until", default=None, help="End date YYYY-MM-DD.")
        p_sr.add_argument("--case-sensitive", action="store_true")
        p_sr.add_argument("--limit", type=int, default=50)
        p_sr.add_argument("--json", action="store_true")

        p_rc = g_sub.add_parser("reconstruct", help="Verify or rebuild MyActivity from Tier-1.")
        p_rc.add_argument("--account", default=None, help="Google account slug.")
        p_rc.add_argument("--snapshot", default="latest", help="Snapshot ID or latest.")
        p_rc.add_argument("--product", default="", help="Optional product slug/name.")
        p_rc.add_argument("--output", default=None, help="Output file or directory path.")
        p_rc.add_argument("--format", default="auto", choices=("auto", "json", "html"))
        p_rc.add_argument("--verify-only", action="store_true")
        p_rc.add_argument("--json", action="store_true")
        return p

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute parsed gactivity {ingest,stats,products,search,reconstruct}."""
        cmd = str(getattr(args, "gactivity_cmd", "") or "").strip()
        if not cmd:
            print("Specify a gactivity subcommand: ingest, stats, products, search, reconstruct.")
            return 2
        account = cls.resolveAccount(paths, getattr(args, "account", None))
        stream = MyActivityStream(paths=paths, account=account)
        as_json = bool(getattr(args, "json", False))
        if cmd == "ingest":
            prog = None if as_json else takeout.ProgressReporter.forStderr(stage="gactivity")
            res = stream.ingest(
                account=account,
                snapshot_ids=getattr(args, "snapshot", None),
                products=getattr(args, "product", None),
                archive_sidecars=not bool(getattr(args, "no_sidecars", False)),
                remove_original=not bool(getattr(args, "keep_raw", False)),
                day_format=getattr(args, "format", None),
                from_scratch=bool(getattr(args, "from_scratch", False)),
                dry_run=bool(getattr(args, "dry_run", False)),
                progress=prog,
            )
            cls.emitOutput(res, cls.formatIngest, as_json=as_json)
            return 0
        if cmd == "stats":
            res = stream.cleanRaw(account=account, product=getattr(args, "product", None))
            cls.emitOutput(res, cls.formatStats, as_json=as_json)
            return 0
        if cmd == "products":
            prods = stream.timelineStore(account).listProducts()
            cls.emitOutput({"account": account, "products": prods}, cls.formatProducts, as_json=as_json)
            return 0
        if cmd == "search":
            res = stream.search(
                getattr(args, "pattern", None),
                account=account,
                product=getattr(args, "product", None),
                verb=getattr(args, "verb", None),
                domain=getattr(args, "domain", None),
                since=getattr(args, "since", None),
                until=getattr(args, "until", None),
                case_sensitive=bool(getattr(args, "case_sensitive", False)),
                limit=int(getattr(args, "limit", 50)),
            )
            cls.emitOutput(res, cls.formatSearch, as_json=as_json)
            return 0
        if cmd == "reconstruct":
            res = stream.reconstruct(
                account=account,
                snapshot_id=str(getattr(args, "snapshot", "latest") or "latest"),
                product=str(getattr(args, "product", "") or ""),
                output_path=getattr(args, "output", None),
                target_format=str(getattr(args, "format", "auto") or "auto"),
                verify_only=bool(getattr(args, "verify_only", False)),
            )
            cls.emitOutput(res, cls.formatReconstruct, as_json=as_json)
            return 0
        return 2
