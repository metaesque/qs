"""Zero-CWD CLI subcommands (ingest, stats, search) for Emacs dwell logs."""

import argparse
from typing import Any, List, Mapping

from .EmacsStream import EmacsStream
from .TimelineStore import TimelineStore
from mxy import qs  # Stream
from mxy.core import log  # TextTable
from mxy.qs import streams, takeout  # BaseStreamCli, ProgressReporter


class EmacsCli(streams.BaseStreamCli):
    """Implements qs_takeout.py emacs {ingest,stats,search} with TextTable output."""

    SCOPE_KIND = qs.Stream.SCOPE_HOST

    @classmethod
    def formatIngest(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable Emacs ingest summary and Output receipts."""
        tag = "[EMACS-INGEST DRY-RUN]" if res.get("dry_run") else "[EMACS-INGEST]"
        raw = res.get("raw") or {}
        inter = res.get("intermediary") or {}
        t1 = raw.get("tier1_stats") or {}
        scope_lbl = cls.formatHostScope(res.get("hosts") or inter.get("hosts") or ())
        per_host = inter.get("per_host") or {}
        total_dwell = sum(
            float((h.get("index") or {}).get("total_dwell_sec") or 0.0)
            for h in per_host.values()
        )
        rows = [
            {
                "metric": "Sources",
                "value": (
                    f"found={raw.get('files_discovered', 0)} "
                    f"scan={raw.get('files_scanned', 0)} "
                    f"skip={raw.get('files_skipped', 0)} "
                    f"resume={raw.get('resumed_files', 0)} "
                    f"rot={raw.get('rotated_files', 0)}"
                ),
            },
            {
                "metric": "Tier-1 Shards",
                "value": (
                    f"parsed={raw.get('records_parsed', 0)} "
                    f"novel={raw.get('novel', 0)} "
                    f"dedup={raw.get('deduplicated', 0)} "
                    f"shards={t1.get('shard_count', 0)}"
                ),
            },
            {
                "metric": "Scrubbing",
                "value": (
                    f"entries_scrubbed={raw.get('redacted_entries', 0)} "
                    f"items_scrubbed={raw.get('redacted_items', 0)}"
                ),
            },
            {
                "metric": "Tier-2 Focus",
                "value": (
                    f"days_upd={inter.get('days_updated', 0)} "
                    f"iv+={inter.get('intervals_added', 0)} "
                    f"pt+={inter.get('points_added', 0)} "
                    f"dwell={cls.formatDuration(total_dwell)}"
                ),
            },
        ]
        return cls.renderKvTable(
            f"{tag} {scope_lbl}",
            rows,
            receipts=res.get("output_rel_paths") or (),
        )

    @classmethod
    def formatStats(cls, audit: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable status for Emacs Tier-1 and Tier-2."""
        t1 = audit.get("tier1") or {}
        t2 = audit.get("tier2") or {}
        fmts = t2.get("day_formats") or {}
        scope_lbl = cls.formatHostScope(
            audit.get("hosts") or (),
            str(audit.get("host_filter") or ""),
        )
        projs = ", ".join(
            f"{p.get('project')}({cls.formatDuration(p.get('dwell_sec', 0.0)).split()[0]})"
            for p in (t2.get("top_projects") or ())[:4]
        ) or "none"
        modes = ", ".join(
            f"{m.get('major_mode')}({cls.formatDuration(m.get('dwell_sec', 0.0)).split()[0]})"
            for m in (t2.get("top_modes") or ())[:3]
        ) or "none"
        rows = [
            {
                "metric": "Tier-1 Store",
                "value": (
                    f"records={t1.get('record_count', 0)} "
                    f"shards={t1.get('shard_count', 0)} "
                    f"bytes={t1.get('compressed_bytes', 0)} "
                    f"sources={t1.get('tracked_sources', 0)}"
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
                "metric": "Focus Events",
                "value": (
                    f"total={t2.get('event_count', 0)} "
                    f"iv={t2.get('interval_count', 0)} "
                    f"pt={t2.get('point_count', 0)} "
                    f"capped={t2.get('capped_count', 0)}"
                ),
            },
            {
                "metric": "Total Dwell",
                "value": (
                    f"{cls.formatDuration(t2.get('total_dwell_sec', 0.0))} "
                    f"cmds={t2.get('command_count', 0)} "
                    f"scrubbed={t2.get('redacted_events', 0)}"
                ),
            },
            {"metric": "Top Projects", "value": projs[:61]},
            {"metric": "Top Modes", "value": modes[:61]},
        ]
        return cls.renderKvTable(f"QS Emacs Dwell Stats ({scope_lbl})", rows)

    @classmethod
    def formatSearch(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable for Emacs focus timeline search hits."""
        matches = list(res.get("matches") or ())
        scope_lbl = cls.formatHostScope(res.get("hosts") or ())
        if not matches:
            return (
                f"QS Emacs Search ({scope_lbl}): "
                f"0 matches across {res.get('scanned_days', 0)} day(s)."
            )
        tbl = log.TextTable(
            [
                {"key": "date", "label": "DATE", "width": 10, "align": "left"},
                {"key": "proj", "label": "PROJ", "width": 10, "align": "left"},
                {"key": "mode", "label": "MODE", "width": 14, "align": "left"},
                {"key": "dur", "label": "DUR", "width": 7, "align": "right"},
                {"key": "target", "label": "BUFFER/CMD", "width": 31, "align": "left"},
            ],
            title=(
                f"QS Emacs Search ({res.get('returned', len(matches))}/"
                f"{res.get('total_matched', len(matches))} {scope_lbl})"
            ),
            max_width=80,
        )
        rows: List[Mapping[str, Any]] = []
        for m in matches:
            dur_s = f"{float(m.get('duration_sec') or 0.0):.0f}s"
            tgt = str(m.get("buffer") or m.get("command") or m.get("title") or "")
            rows.append(
                {
                    "date": str(m.get("date_ymd") or "")[:10],
                    "proj": str(m.get("project") or "")[:10],
                    "mode": str(m.get("major_mode") or "")[:14],
                    "dur": dur_s[:7],
                    "target": tgt[:31],
                }
            )
        return tbl.render(rows)

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register zero-CWD emacs subcommand (ingest, stats, search) on CLI."""
        p_em = sub.add_parser(
            "emacs",
            help="Ingest, audit, and search per-host MetaQS Emacs dwell logs.",
        )
        e_sub = p_em.add_subparsers(dest="emacs_cmd")

        p_ing = e_sub.add_parser(
            "ingest",
            help="Scrub and ingest Emacs logs into Tier-1 shards and Tier-2 days.",
        )
        cls.addHostIngestArgs(
            p_ing,
            default_format=TimelineStore.DEFAULT_DAY_FORMAT,
            valid_formats=TimelineStore.VALID_FORMATS,
        )
        p_ing.add_argument("--session", default="", dest="session_id", metavar="ID")
        p_ing.add_argument(
            "--idle-cap",
            type=float,
            default=TimelineStore.DEFAULT_IDLE_CAP_SEC,
            dest="idle_cap_sec",
        )

        p_st = e_sub.add_parser("stats", help="Show Emacs Tier-1 and Tier-2 metrics.")
        cls.addHostStatsArgs(p_st)

        p_srch = e_sub.add_parser(
            "search", help="Regex and metadata search across Emacs dwell timelines."
        )
        cls.addHostSearchArgs(p_srch)
        p_srch.add_argument("-p", "--project", default=None, metavar="PROJ")
        p_srch.add_argument("-m", "--mode", default=None, dest="major_mode", metavar="MODE")
        p_srch.add_argument("--category", default=None, metavar="CAT")
        p_srch.add_argument("--intervals", action="store_true")
        return p_em

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute qs_takeout.py emacs {ingest,stats,search} subcommands."""
        cmd = getattr(args, "emacs_cmd", None)
        if not cmd:
            print("Usage: qs_takeout.py emacs {ingest,stats,search}")
            return 0
        as_json = bool(getattr(args, "as_json", False))
        tz = cls.resolveTz(args)

        if cmd == "ingest":
            rep = takeout.ProgressReporter.forStderr(stage="emacs", enabled=not as_json)
            stream = EmacsStream(
                paths=paths,
                idle_cap_sec=getattr(
                    args, "idle_cap_sec", TimelineStore.DEFAULT_IDLE_CAP_SEC
                ),
                day_format=getattr(args, "day_format", TimelineStore.DEFAULT_DAY_FORMAT),
                tz=tz,
            )
            res = stream.ingest(
                sources=getattr(args, "sources", None),
                host=str(getattr(args, "host", "") or ""),
                session_id=str(getattr(args, "session_id", "") or ""),
                tz=tz,
                idle_cap_sec=getattr(args, "idle_cap_sec", None),
                day_format=getattr(args, "day_format", None),
                force_rescan=bool(getattr(args, "force_rescan", False)),
                from_scratch=bool(getattr(args, "from_scratch", False)),
                dry_run=bool(getattr(args, "dry_run", False)),
                progress=rep,
            )
            cls.emitOutput(res, cls.formatIngest, as_json=as_json)
            return 0

        stream = EmacsStream(paths=paths, tz=tz)
        if cmd == "stats":
            audit = stream.cleanRaw(host=getattr(args, "host", ""))
            cls.emitOutput(audit, cls.formatStats, as_json=as_json)
            return 0

        if cmd == "search":
            res = stream.search(
                pattern=getattr(args, "pattern", None),
                project=getattr(args, "project", None),
                major_mode=getattr(args, "major_mode", None),
                host=getattr(args, "host", None),
                category=getattr(args, "category", None),
                intervals_only=bool(getattr(args, "intervals", False)),
                since_ymd=getattr(args, "since", None),
                until_ymd=getattr(args, "until", None),
                ignore_case=not bool(getattr(args, "case_sensitive", False)),
                limit=int(getattr(args, "limit", 50)),
            )
            cls.emitOutput(res, cls.formatSearch, as_json=as_json)
            return 0
        return 1
