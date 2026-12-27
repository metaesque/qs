"""Zero-CWD CLI (ingest, stats, search) for local Chrome History streams."""

import argparse
import json
from typing import Any, List, Mapping, Optional, Sequence

from .ChromeStream import ChromeStream
from .HistoryReader import HistoryReader
from .TimelineStore import TimelineStore
from mxy import qs  # Paths
from mxy.core import log  # TextTable
from mxy.qs import takeout  # ProgressReporter


class ChromeCli:
    """Implements qs_chrome.py {ingest,stats,search} with TextTable output."""

    DEFAULT_PROFILE = ""

    @staticmethod
    def _fmtDur(seconds: float) -> str:
        """Format duration seconds compactly as seconds, minutes, or hours."""
        sec = max(0.0, float(seconds or 0.0))
        if sec >= 3600.0:
            return f"{sec / 3600.0:.2f}h ({int(round(sec))}s)"
        if sec >= 60.0:
            return f"{sec / 60.0:.1f}m ({int(round(sec))}s)"
        return f"{sec:.1f}s"

    @classmethod
    def formatIngest(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable Chrome ingest summary and receipts."""
        tag = "[CHROME-INGEST DRY-RUN]" if res.get("dry_run") else "[CHROME-INGEST]"
        raw = res.get("raw") or {}
        inter = res.get("intermediary") or {}
        idx = inter.get("index") if isinstance(inter.get("index"), Mapping) else {}
        t1 = raw.get("tier1_stats") or {}
        profs = list(res.get("profiles") or ())
        prof_lbl = str(res.get("profile") or (",".join(profs) if len(profs) <= 2 else f"{len(profs)} profiles") or "all")
        tbl = log.TextTable(
            [
                {"key": "metric", "label": "METRIC", "width": 15, "align": "left"},
                {"key": "value", "label": "VALUE", "width": 61, "align": "left"},
            ],
            title=f"{tag} Profile={prof_lbl}",
            max_width=80,
        )
        scan_val = (
            f"action={raw.get('action', 'unknown')} "
            f"files={raw.get('files_scanned', 0)}/{raw.get('files_discovered', 0)} "
            f"skip={raw.get('files_skipped', 0)} "
            f"lines={raw.get('lines_read', raw.get('rows_read', 0))}"
        )
        rows = [
            {"metric": "Source Logs", "value": scan_val},
            {
                "metric": "Tier-1 Shards",
                "value": (
                    f"novel={raw.get('novel', 0)} "
                    f"dedup={raw.get('deduplicated', 0)} "
                    f"shards={t1.get('shard_count', 0)} "
                    f"total={t1.get('record_count', 0)}"
                ),
            },
            {
                "metric": "Scrub & Auth",
                "value": (
                    f"scrubbed={raw.get('redacted_entries', 0)} "
                    f"params={raw.get('redacted_params', 0)} "
                    f"auth_chains={idx.get('auth_chains_collapsed', 0)} "
                    f"hops={idx.get('auth_hops_collapsed', 0)}"
                ),
            },
            {
                "metric": "Tier-2 Stream",
                "value": (
                    f"profs={len(profs)} "
                    f"days={inter.get('days_updated', 0)} "
                    f"v+={inter.get('visits_added', 0)} "
                    f"s+={inter.get('searches_added', 0)} "
                    f"ses={inter.get('sessions_written', 0)} "
                    f"dwell={cls._fmtDur(idx.get('total_dwell_sec', 0.0))}"
                ),
            },
        ]
        lines = [tbl.render(rows)]
        for rel in (res.get("output_rel_paths") or ())[:20]:
            lines.append(f"  Output: {rel}")
        return "\n".join(lines)

    @classmethod
    def formatStats(cls, audit: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable status for Chrome Tier-1 and Tier-2."""
        t1 = audit.get("tier1") or {}
        t2 = audit.get("tier2") or {}
        fmts = t2.get("day_formats") or {}
        doms = ", ".join(
            f"{d.get('domain')}({d.get('visits', 0)})"
            for d in (t2.get("top_domains") or ())[:4]
        ) or "none"
        queries = ", ".join(
            f"{q.get('query')}({q.get('count', 0)})"
            for q in (t2.get("top_queries") or ())[:3]
        ) or "none"
        tbl = log.TextTable(
            [
                {"key": "metric", "label": "METRIC", "width": 15, "align": "left"},
                {"key": "value", "label": "VALUE", "width": 61, "align": "left"},
            ],
            title=f"QS Chrome Stats (profile={audit.get('profile', 'all')})",
            max_width=80,
        )
        rows = [
            {
                "metric": "Tier-1 Store",
                "value": (
                    f"records={t1.get('record_count', 0)} "
                    f"files={t1.get('tracked_files', 0)} "
                    f"shards={t1.get('shard_count', 0)} "
                    f"profiles={t1.get('tracked_profiles', 0)}"
                ),
            },
            {
                "metric": "Tier-2 Span",
                "value": (
                    f"{t2.get('first_day_ymd') or 'none'} .. "
                    f"{t2.get('last_day_ymd') or 'none'} "
                    f"(days={t2.get('day_count', 0)} "
                    f"pbl.gz={fmts.get('pbl.gz', 0)} jsonl={fmts.get('jsonl', 0)})"
                ),
            },
            {
                "metric": "Counts",
                "value": (
                    f"visits={t2.get('visit_count', 0)} "
                    f"searches={t2.get('search_count', 0)} "
                    f"sessions={t2.get('session_count', 0)} "
                    f"domains={t2.get('unique_domains', 0)}"
                ),
            },
            {
                "metric": "Dwell & Auth",
                "value": (
                    f"{cls._fmtDur(t2.get('total_dwell_sec', 0.0))} "
                    f"red={t2.get('redacted_visits', 0)} "
                    f"auth_chains={t2.get('auth_chains_collapsed', 0)} "
                    f"hops={t2.get('auth_hops_collapsed', 0)}"
                ),
            },
            {"metric": "Top Domains", "value": doms[:61]},
            {"metric": "Top Queries", "value": queries[:61]},
        ]
        return tbl.render(rows)

    @classmethod
    def formatSearch(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable for Chrome timeline search matches."""
        matches = list(res.get("matches") or ())
        if not matches:
            return (
                f"QS Chrome Search (profile={res.get('profile')}): "
                f"0 matches across {res.get('scanned_days', 0)} day(s)."
            )
        tbl = log.TextTable(
            [
                {"key": "date", "label": "DATE", "width": 10, "align": "left"},
                {"key": "kind", "label": "KIND", "width": 7, "align": "left"},
                {"key": "dur", "label": "DUR", "width": 6, "align": "right"},
                {"key": "dom", "label": "DOMAIN", "width": 18, "align": "left"},
                {"key": "detail", "label": "TITLE/QUERY", "width": 31, "align": "left"},
            ],
            title=(
                f"QS Chrome Search ({res.get('returned')}/"
                f"{res.get('total_matched')} matches)"
            ),
            max_width=80,
        )
        rows: List[Mapping[str, Any]] = []
        for m in matches:
            kind = str(m.get("event_kind") or "").replace("chrome_", "")
            dur_s = f"{float(m.get('duration_sec') or 0.0):.0f}s"
            detail = str(
                m.get("query") or m.get("title") or m.get("url") or m.get("text_body") or ""
            )
            rows.append(
                {
                    "date": str(m.get("date_ymd") or "")[:10],
                    "kind": kind[:7],
                    "dur": dur_s[:6],
                    "dom": str(m.get("domain") or "")[:18],
                    "detail": detail[:31],
                }
            )
        return tbl.render(rows)

    @classmethod
    def _registerSubcommands(cls, sub: Any) -> None:
        """Register ingest, stats, and search parsers on a subparsers group."""
        p_ing = sub.add_parser(
            "ingest",
            help="Ingest qchrome form-feed log-*.txt dumps into Tier-1 and Tier-2.",
        )
        p_ing.add_argument(
            "-p", "--profile", default="", metavar="PROFILE",
            help="Optional single Chrome profile (default: all profiles).",
        )
        p_ing.add_argument(
            "--chrome-root", "--history", default=None, dest="history_path", metavar="PATH",
            help="Override qs/data/raw/chrome root or single log path.",
        )
        p_ing.add_argument(
            "--idle-cap",
            type=float,
            default=TimelineStore.DEFAULT_IDLE_CAP_SEC,
            dest="idle_cap_sec",
        )
        p_ing.add_argument(
            "--gap-minutes",
            type=float,
            default=TimelineStore.DEFAULT_GAP_MINUTES,
            dest="gap_minutes",
        )
        p_ing.add_argument(
            "--day-format",
            choices=TimelineStore.VALID_FORMATS,
            default=TimelineStore.FMT_BOTH,
        )
        p_ing.add_argument("--force-rescan", action="store_true")
        p_ing.add_argument("--from-scratch", action="store_true")
        p_ing.add_argument("--dry-run", action="store_true")
        p_ing.add_argument("--json", action="store_true", dest="as_json")

        p_st = sub.add_parser("stats", help="Show Chrome Tier-1 and Tier-2 metrics.")
        p_st.add_argument("-p", "--profile", default="", metavar="PROFILE")
        p_st.add_argument("--json", action="store_true", dest="as_json")

        p_srch = sub.add_parser(
            "search", help="Search Chrome visits, searches, and sessions."
        )
        p_srch.add_argument("pattern", nargs="?", default=None, metavar="REGEX")
        p_srch.add_argument("-p", "--profile", default="", metavar="PROFILE")
        p_srch.add_argument("--domain", default=None, metavar="DOMAIN")
        p_srch.add_argument("--query", default=None, metavar="REGEX")
        p_srch.add_argument("--kind", default=None, metavar="KIND")
        p_srch.add_argument("--transition", default=None, metavar="TRANS")
        p_srch.add_argument("--since", default=None, metavar="YYYY-MM-DD")
        p_srch.add_argument("--until", default=None, metavar="YYYY-MM-DD")
        p_srch.add_argument("-s", "--case-sensitive", action="store_true")
        p_srch.add_argument("-n", "--limit", type=int, default=50, metavar="N")
        p_srch.add_argument("--json", action="store_true", dest="as_json")

    @classmethod
    def buildParser(cls) -> argparse.ArgumentParser:
        """Build standalone ArgumentParser for qs/bin/qs_chrome.py."""
        parser = argparse.ArgumentParser(
            prog="qs_chrome.py",
            description="Ingest, audit, and search local Chrome profile History streams.",
        )
        sub = parser.add_subparsers(dest="chrome_cmd")
        cls._registerSubcommands(sub)
        return parser

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register a nested chrome subcommand on a parent CLI parser."""
        p_ch = sub.add_parser(
            "chrome",
            help="Ingest, audit, and search local Chrome profile History streams.",
        )
        c_sub = p_ch.add_subparsers(dest="chrome_cmd")
        cls._registerSubcommands(c_sub)
        return p_ch

    @classmethod
    def _searchProfiles(
        cls, stream: ChromeStream, paths: Any, args: argparse.Namespace, profile: str
    ) -> dict:
        """Search one profile or merge matches newest-first across all profiles."""
        scopes = [profile] if profile else paths.streamScopes(stream.streamName())
        limit = max(1, int(getattr(args, "limit", 50)))
        if len(scopes) == 1:
            return stream.timelineStore(profile=scopes[0]).search(
                pattern=getattr(args, "pattern", None),
                domain=getattr(args, "domain", None),
                query=getattr(args, "query", None),
                kind=getattr(args, "kind", None),
                transition=getattr(args, "transition", None),
                since_ymd=getattr(args, "since", None),
                until_ymd=getattr(args, "until", None),
                ignore_case=not bool(getattr(args, "case_sensitive", False)),
                limit=limit,
            )
        all_hits: List[dict] = []
        scanned = total_m = 0
        for sc in scopes:
            part = stream.timelineStore(profile=sc).search(
                pattern=getattr(args, "pattern", None),
                domain=getattr(args, "domain", None),
                query=getattr(args, "query", None),
                kind=getattr(args, "kind", None),
                transition=getattr(args, "transition", None),
                since_ymd=getattr(args, "since", None),
                until_ymd=getattr(args, "until", None),
                ignore_case=not bool(getattr(args, "case_sensitive", False)),
                limit=limit,
            )
            scanned += int(part.get("scanned_days") or 0)
            total_m += int(part.get("total_matched") or 0)
            all_hits.extend(part.get("matches") or ())
        all_hits.sort(
            key=lambda m: (int(m.get("start_epoch_ms") or 0), str(m.get("profile") or "")),
            reverse=True,
        )
        sliced = all_hits[:limit]
        return {
            "profile": profile or "all",
            "pattern": getattr(args, "pattern", None) or "",
            "domain": getattr(args, "domain", None) or "",
            "query": getattr(args, "query", None) or "",
            "scanned_days": scanned,
            "total_matched": total_m,
            "returned": len(sliced),
            "matches": sliced,
        }

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute ChromeCli ingest, stats, or search subcommand."""
        cmd = getattr(args, "chrome_cmd", None)
        if not cmd:
            print("Usage: qs_chrome.py {ingest,stats,search}")
            return 0
        raw_prof = str(getattr(args, "profile", "") or "").strip()
        profile = HistoryReader.validateProfile(raw_prof) if raw_prof else ""
        as_json = bool(getattr(args, "as_json", False))

        if cmd == "ingest":
            rep = takeout.ProgressReporter.forStderr(stage="chrome", enabled=not as_json)
            stream = ChromeStream(
                paths=paths,
                profile=profile,
                idle_cap_sec=getattr(args, "idle_cap_sec", TimelineStore.DEFAULT_IDLE_CAP_SEC),
                gap_minutes=getattr(args, "gap_minutes", TimelineStore.DEFAULT_GAP_MINUTES),
                day_format=getattr(args, "day_format", TimelineStore.FMT_BOTH),
            )
            res = stream.ingest(
                profile=profile or None,
                history_path=getattr(args, "history_path", None),
                idle_cap_sec=getattr(args, "idle_cap_sec", None),
                gap_minutes=getattr(args, "gap_minutes", None),
                day_format=getattr(args, "day_format", None),
                force_rescan=bool(getattr(args, "force_rescan", False)),
                from_scratch=bool(getattr(args, "from_scratch", False)),
                dry_run=bool(getattr(args, "dry_run", False)),
                progress=rep,
            )
            print(json.dumps(res, indent=2, ensure_ascii=False) if as_json else cls.formatIngest(res))
            return 0

        stream = ChromeStream(paths=paths, profile=profile)
        if cmd == "stats":
            audit = stream.cleanRaw(profile=profile or None)
            print(json.dumps(audit, indent=2, ensure_ascii=False) if as_json else cls.formatStats(audit))
            return 0

        if cmd == "search":
            res = cls._searchProfiles(stream, paths, args, profile)
            print(json.dumps(res, indent=2, ensure_ascii=False) if as_json else cls.formatSearch(res))
            return 0
        return 1

    @classmethod
    def main(
        cls,
        argv: Optional[Sequence[str]] = None,
        paths: Optional[Any] = None,
    ) -> int:
        """Parse CLI arguments and dispatch ChromeCli with zero-CWD Paths."""
        parser = cls.buildParser()
        args = parser.parse_args(list(argv) if argv is not None else None)
        eff_paths = paths if paths is not None else qs.Paths()
        return cls.runCli(eff_paths, args)
