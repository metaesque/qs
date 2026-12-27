"""Zero-CWD CLI for Google Takeout Chrome streaming ingest and inspection."""

import argparse
import json
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .ChromeTakeoutStream import ChromeTakeoutStream
from mxy import qs  # Paths


class ChromeTakeoutCli:
    """Implements ingest, stats, search, bookmarks, and reconstruct commands."""

    MAX_WIDTH = 80

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register the chrome_takeout subcommand family on a parent parser."""
        p = sub.add_parser(
            "chrome_takeout",
            aliases=["tko-chrome"],
            help="Ingest, search, and verify Google Takeout Chrome archives.",
        )
        acts = p.add_subparsers(dest="chrome_tko_action", required=True)

        p_in = acts.add_parser("ingest", help="Stream Takeout/Chrome to Tier-1/2.")
        p_in.add_argument("--account", default="", help="Filter to one account.")
        p_in.add_argument("--snapshot", default="", help="Filter to one snapshot.")
        p_in.add_argument("--prune-raw", action="store_true", help="Prune verified monoliths.")
        p_in.add_argument("--dry-run", action="store_true", help="Preview without writes.")
        p_in.add_argument("--from-scratch", action="store_true", help="Rebuild Tier-2 days.")
        p_in.add_argument(
            "--local-history",
            action="append",
            default=[],
            help="Optional local Chrome History SQLite DB path for unification.",
        )
        p_in.add_argument(
            "--drop-duplicates",
            action="store_true",
            help="Omit Takeout visits already present in local Chrome.",
        )
        p_in.add_argument("--json", action="store_true", help="Emit JSON output.")

        p_st = acts.add_parser("stats", help="Show Tier-1 and Tier-2 rollup stats.")
        p_st.add_argument("--account", default="", help="Filter to one account.")
        p_st.add_argument("--json", action="store_true", help="Emit JSON output.")

        p_sr = acts.add_parser("search", help="Search Tier-2 web_visit/bookmark ledgers.")
        p_sr.add_argument("pattern", nargs="?", default="", help="Regex pattern.")
        p_sr.add_argument("--account", default="", help="Filter to one account.")
        p_sr.add_argument("--domain", default="", help="Filter by domain substring.")
        p_sr.add_argument("--query", default="", help="Filter by search query.")
        p_sr.add_argument("--folder", default="", help="Filter by bookmark folder.")
        p_sr.add_argument("--kind", default="", help="Filter by web_visit or bookmark.")
        p_sr.add_argument("--since", default="", help="Start YYYY-MM-DD.")
        p_sr.add_argument("--until", default="", help="End YYYY-MM-DD.")
        p_sr.add_argument("--limit", type=int, default=50, help="Max hits.")
        p_sr.add_argument("--json", action="store_true", help="Emit JSON output.")

        p_bm = acts.add_parser("bookmarks", help="Query structured bookmarks.json.")
        p_bm.add_argument("--account", default="", help="Filter to one account.")
        p_bm.add_argument("--folder", default="", help="Filter by folder substring.")
        p_bm.add_argument("--search", default="", help="Regex search over title/url.")
        p_bm.add_argument("--domain", default="", help="Filter by domain substring.")
        p_bm.add_argument("--limit", type=int, default=100, help="Max bookmarks.")
        p_bm.add_argument("--json", action="store_true", help="Emit JSON output.")

        p_rc = acts.add_parser("reconstruct", help="Verify or rebuild Takeout/Chrome.")
        p_rc.add_argument("--account", default="", help="Filter to one account.")
        p_rc.add_argument("--snapshot", default="latest", help="Snapshot ID or latest.")
        p_rc.add_argument("--output-dir", default="", help="Output directory path.")
        p_rc.add_argument("--verify-only", action="store_true", help="Verify shards only.")
        p_rc.add_argument("--json", action="store_true", help="Emit JSON output.")
        return p

    @classmethod
    def buildParser(cls) -> argparse.ArgumentParser:
        """Build a standalone zero-CWD parser for ChromeTakeoutCli."""
        root = argparse.ArgumentParser(
            prog="qs-tko-chrome",
            description="Google Takeout Chrome streaming ingestion CLI.",
        )
        sub = root.add_subparsers(dest="cmd", required=True)
        cls.configureParser(sub)
        return root

    @staticmethod
    def _clip(text: Any, width: int) -> str:
        """Clip text cleanly to at most width characters."""
        s = str(text or "")
        if len(s) <= width:
            return s
        return (s[: max(1, width - 3)] + "...") if width >= 4 else s[:width]

    @classmethod
    def formatIngest(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column ingest summary and workspace-relative receipts."""
        raw = res.get("raw") or {}
        lines = [
            f"Chrome Takeout Ingest ({'DRY-RUN' if res.get('dry_run') else 'APPLIED'})",
            "-" * 72,
            f"Snapshots : {raw.get('snapshots_scanned', 0)} | "
            f"Records: {raw.get('total_records', 0)} "
            f"(novel={raw.get('novel_records', 0)}, dedup={raw.get('dedup_records', 0)})",
            f"Tier-2    : days={res.get('days_updated', 0)} | "
            f"events={res.get('events_added', 0)} | "
            f"overlap={res.get('local_overlaps', 0)} | "
            f"tko_only={res.get('takeout_only', 0)}",
            f"Monoliths : pruned={len(raw.get('pruned_files') or ())} | "
            f"reclaimed={raw.get('reclaimed_bytes', 0)}B | "
            f"reclaimable={raw.get('reclaimable_bytes', 0)}B",
        ]
        for rel in (res.get("output_rel_paths") or ())[:10]:
            lines.append(f"Output: {cls._clip(rel, 70)}")
        return "\n".join(lines)

    @classmethod
    def formatStats(cls, audit: Mapping[str, Any]) -> str:
        """Render <=80-column Tier-1 and Tier-2 Chrome Takeout statistics."""
        t1 = audit.get("tier1") or {}
        t2 = audit.get("tier2") or {}
        lines = [
            "Chrome Takeout Stats",
            "-" * 72,
            f"Tier-1 CAS: records={t1.get('record_count', 0)} | "
            f"shards={t1.get('shard_count', 0)} | "
            f"bytes={t1.get('compressed_bytes', 0)}",
            f"{'Account':<22} {'Days':>5} {'Visits':>8} {'Ovrlp':>7} {'Bmks':>6} {'Exts':>5}",
            "-" * 72,
        ]
        per = t2.get("per_account") or {}
        for acct, st in sorted(per.items()):
            lines.append(
                f"{cls._clip(acct, 22):<22} "
                f"{int(st.get('day_count') or 0):>5} "
                f"{int(st.get('visit_count') or 0):>8} "
                f"{int(st.get('local_overlap_count') or 0):>7} "
                f"{int(st.get('bookmark_count') or 0):>6} "
                f"{int(st.get('extension_count') or 0):>5}"
            )
        return "\n".join(lines)

    @classmethod
    def formatSearch(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column search hits across web_visit and bookmark events."""
        hits = res.get("matches") or ()
        lines = [
            f"Chrome Takeout Search (matched={res.get('total_matched', len(hits))})",
            "-" * 72,
        ]
        for hit in hits:
            ymd = str(hit.get("date_ymd") or "")
            kind = "BMK" if hit.get("event_kind") == "bookmark" else "VIS"
            dom = cls._clip(hit.get("domain") or "", 18)
            title = cls._clip(hit.get("title") or hit.get("url") or "", 42)
            lines.append(f"{ymd} [{kind}] {dom:<18} {title}")
        return "\n".join(lines)

    @classmethod
    def formatBookmarks(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column bookmark query table."""
        hits = res.get("matches") or ()
        lines = [
            f"Chrome Takeout Bookmarks (matched={res.get('total_matched', len(hits))})",
            "-" * 72,
        ]
        for bmk in hits:
            fol = cls._clip(bmk.get("folder") or "(root)", 22)
            dom = cls._clip(bmk.get("domain") or "", 18)
            title = cls._clip(bmk.get("title") or bmk.get("url") or "", 34)
            lines.append(f"{fol:<22} {dom:<18} {title}")
        return "\n".join(lines)

    @classmethod
    def _runSearch(
        cls, stream: ChromeTakeoutStream, args: argparse.Namespace
    ) -> Dict[str, Any]:
        """Aggregate Tier-2 search matches across selected accounts."""
        accts = stream._targetAccounts(args.account or None)
        all_hits: List[Dict[str, Any]] = []
        total = 0
        for acct in accts:
            res = stream.timelineStore(account=acct).search(
                pattern=args.pattern,
                domain=args.domain,
                query=args.query,
                folder=args.folder,
                kind=args.kind,
                since=args.since,
                until=args.until,
                limit=args.limit,
            )
            total += int(res["total_matched"])
            for hit in res["matches"]:
                all_hits.append({"account": acct, **hit})
        return {"total_matched": total, "matches": all_hits[: max(1, int(args.limit))]}

    @classmethod
    def _runBookmarks(
        cls, stream: ChromeTakeoutStream, args: argparse.Namespace
    ) -> Dict[str, Any]:
        """Aggregate bookmarks.json matches across selected accounts."""
        accts = stream._targetAccounts(args.account or None)
        all_hits: List[Dict[str, Any]] = []
        total = 0
        for acct in accts:
            res = stream.timelineStore(account=acct).searchBookmarks(
                folder=args.folder,
                pattern=args.search,
                domain=args.domain,
                limit=args.limit,
            )
            total += int(res["total_matched"])
            all_hits.extend(res["matches"])
        return {"total_matched": total, "matches": all_hits[: max(1, int(args.limit))]}

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute a parsed ChromeTakeoutCli action and print text or JSON."""
        action = str(getattr(args, "chrome_tko_action", "") or "")
        as_json = bool(getattr(args, "json", False))
        stream = ChromeTakeoutStream(
            paths=paths, account=str(getattr(args, "account", "") or "")
        )
        if action == "ingest":
            res = stream.ingest(
                account=args.account or None,
                snapshot=args.snapshot or None,
                prune_raw=bool(args.prune_raw),
                dry_run=bool(args.dry_run),
                from_scratch=bool(args.from_scratch),
                local_history=list(args.local_history or ()),
                drop_duplicates=bool(args.drop_duplicates),
            )
            print(json.dumps(res, indent=2) if as_json else cls.formatIngest(res))
            return 0
        if action == "stats":
            audit = stream.cleanRaw(account=args.account or None)
            print(json.dumps(audit, indent=2) if as_json else cls.formatStats(audit))
            return 0
        if action == "search":
            res = cls._runSearch(stream, args)
            print(json.dumps(res, indent=2) if as_json else cls.formatSearch(res))
            return 0
        if action == "bookmarks":
            res = cls._runBookmarks(stream, args)
            print(json.dumps(res, indent=2) if as_json else cls.formatBookmarks(res))
            return 0
        if action == "reconstruct":
            res = stream.reconstruct(
                account=args.account or None,
                snapshot=str(args.snapshot or "latest"),
                output_dir=args.output_dir or None,
                verify_only=bool(args.verify_only),
            )
            if as_json:
                print(json.dumps(res, indent=2))
            else:
                state = "OK" if res.get("ok") else "FAIL"
                print(
                    f"Chrome Takeout Reconstruct [{state}] "
                    f"snap={res.get('snapshot_id')} records={res.get('total_records', 0)}"
                )
            return 0 if res.get("ok") else 1
        raise ValueError(f"Unsupported ChromeTakeoutCli action: {action!r}")

    @classmethod
    def main(cls, argv: Optional[Sequence[str]] = None) -> int:
        """Parse CLI arguments and dispatch ChromeTakeoutCli against qs.Paths."""
        parser = cls.buildParser()
        args = parser.parse_args(list(argv) if argv is not None else None)
        return cls.runCli(qs.Paths(), args)
