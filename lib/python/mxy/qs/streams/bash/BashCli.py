"""Zero-CWD CLI subcommands (ingest, stats, search) for Bash command history."""

import argparse
from typing import Any, Dict, List, Mapping

from .BashStream import BashStream
from .TimelineStore import TimelineStore
from mxy import qs  # Stream
from mxy.core import log  # TextTable
from mxy.qs import streams, takeout  # BaseStreamCli, ProgressReporter


class BashCli(streams.BaseStreamCli):
    """Implements qs_takeout.py bash {ingest,stats,search} with TextTable output."""

    SCOPE_KIND = qs.Stream.SCOPE_HOST

    @classmethod
    def formatIngest(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable Bash ingest summary and Output receipts."""
        tag = "[BASH-INGEST DRY-RUN]" if res.get("dry_run") else "[BASH-INGEST]"
        raw = res.get("raw") or {}
        inter = res.get("intermediary") or {}
        t1 = raw.get("tier1_stats") or {}
        scope_lbl = cls.formatHostScope(res.get("hosts") or inter.get("hosts") or ())
        per_host = inter.get("per_host") or {}
        total_cmds = sum(
            int((h.get("index") or {}).get("command_count") or 0)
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
                "metric": "Redaction",
                "value": (
                    f"cmds_scrubbed={raw.get('redacted_commands', 0)} "
                    f"secrets_scrubbed={raw.get('redacted_secrets', 0)}"
                ),
            },
            {
                "metric": "Tier-2 Days",
                "value": (
                    f"days_upd={inter.get('days_updated', 0)} "
                    f"cmds+={inter.get('commands_added', inter.get('records_added', 0))} "
                    f"sess={inter.get('sessions_written', 0)} "
                    f"total={total_cmds}"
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
        """Render <=80-column TextTable status for Bash Tier-1 and Tier-2."""
        t1 = audit.get("tier1") or {}
        t2 = audit.get("tier2") or {}
        fmts = t2.get("day_formats") or {}
        scope_parts = [
            cls.formatHostScope(
                audit.get("hosts") or (),
                str(audit.get("host_filter") or ""),
            )
        ]
        if str(audit.get("shell_filter") or "").strip():
            scope_parts.append(f"shell={audit['shell_filter']}")
        verbs = ", ".join(
            f"{v.get('verb')}({v.get('count')})"
            for v in (t2.get("top_verbs") or ())[:5]
        ) or "none"
        raw_shells = t2.get("top_shells") or t2.get("top_terminals") or ()
        shells = ", ".join(
            f"{s.get('shell') or s.get('terminal')}({s.get('count')})"
            for s in raw_shells[:4]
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
                "metric": "Commands",
                "value": (
                    f"total={t2.get('command_count', 0)} "
                    f"sessions={t2.get('session_count', 0)} "
                    f"failed={t2.get('failed_count', 0)} "
                    f"redacted={t2.get('redacted_commands', 0)}"
                ),
            },
            {"metric": "Top Verbs", "value": verbs[:61]},
            {"metric": "Top Shells", "value": shells[:61]},
        ]
        return cls.renderKvTable(f"QS Bash Stats ({' '.join(scope_parts)})", rows)

    @classmethod
    def formatSearch(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable for Bash timeline search hits."""
        hits = list(res.get("matches") or ())
        scope_lbl = cls.formatHostScope(res.get("hosts") or ())
        if not hits:
            return (
                f"Bash Search ({scope_lbl}): 0 matches "
                f"(scanned {res.get('scanned_days', 0)} day(s))"
            )
        tbl = log.TextTable(
            [
                {"key": "date", "label": "DATE", "width": 10, "align": "left"},
                {"key": "shell", "label": "SHELL", "width": 14, "align": "left"},
                {"key": "verb", "label": "VERB", "width": 10, "align": "left"},
                {"key": "rc", "label": "RC", "width": 3, "align": "right"},
                {"key": "cmd", "label": "COMMAND", "width": 35, "align": "left"},
            ],
            title=(
                f"Bash Search ({res.get('returned', len(hits))}/"
                f"{res.get('total_matched', len(hits))} {scope_lbl})"
            ),
            max_width=80,
        )
        rows: List[Dict[str, Any]] = []
        for m in hits:
            sh = m.get("shell") or m.get("terminal") or "default"
            sh_lbl = f"{m.get('host', 'local')}:{sh}"
            one_line = " ".join(str(m.get("command") or "").split())
            rc_val = m.get("exit_code")
            rows.append(
                {
                    "date": str(m.get("date_ymd") or "")[:10],
                    "shell": sh_lbl[:14],
                    "verb": str(m.get("primary_verb") or "")[:10],
                    "rc": "-" if rc_val is None else str(rc_val),
                    "cmd": one_line[:35],
                }
            )
        return tbl.render(rows)

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register zero-CWD bash subcommand (ingest, stats, search) on CLI."""
        p_bash = sub.add_parser(
            "bash",
            help="Ingest, audit, and search per-host MetaQS Bash shell logs.",
        )
        b_sub = p_bash.add_subparsers(dest="bash_cmd")

        p_ing = b_sub.add_parser(
            "ingest",
            help="Redact and ingest Bash logs into Tier-1 shards and Tier-2 days.",
        )
        cls.addHostIngestArgs(
            p_ing,
            default_format=TimelineStore.DEFAULT_DAY_FORMAT,
            valid_formats=TimelineStore.VALID_FORMATS,
        )
        p_ing.add_argument("--shell", "--terminal", dest="shell", default="", metavar="SHELL")
        p_ing.add_argument(
            "--gap-minutes",
            type=float,
            default=TimelineStore.DEFAULT_GAP_MINUTES,
        )

        p_st = b_sub.add_parser("stats", help="Show Bash Tier-1 and Tier-2 metrics.")
        cls.addHostStatsArgs(p_st)
        p_st.add_argument("--shell", "--terminal", dest="shell", default="", metavar="SHELL")

        p_srch = b_sub.add_parser(
            "search", help="Regex and metadata search across Bash daily timelines."
        )
        cls.addHostSearchArgs(p_srch)
        p_srch.add_argument(
            "-t", "--shell", "--terminal", dest="shell", default=None, metavar="SHELL"
        )
        p_srch.add_argument("--verb", default=None, metavar="VERB")
        p_srch.add_argument("--category", default=None, metavar="CAT")
        p_srch.add_argument("--failed", action="store_true")
        return p_bash

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute qs_takeout.py bash {ingest,stats,search} subcommands."""
        cmd = getattr(args, "bash_cmd", None)
        if not cmd:
            print("Usage: qs_takeout.py bash {ingest,stats,search}")
            return 0
        as_json = bool(getattr(args, "as_json", False))
        tz = cls.resolveTz(args)

        if cmd == "ingest":
            rep = takeout.ProgressReporter.forStderr(stage="bash", enabled=not as_json)
            stream = BashStream(
                paths=paths,
                gap_minutes=getattr(args, "gap_minutes", TimelineStore.DEFAULT_GAP_MINUTES),
                day_format=getattr(args, "day_format", TimelineStore.DEFAULT_DAY_FORMAT),
                tz=tz,
            )
            res = stream.ingest(
                sources=getattr(args, "sources", None),
                host=str(getattr(args, "host", "") or ""),
                shell=str(getattr(args, "shell", "") or ""),
                tz=tz,
                gap_minutes=getattr(args, "gap_minutes", None),
                day_format=getattr(args, "day_format", None),
                force_rescan=bool(getattr(args, "force_rescan", False)),
                from_scratch=bool(getattr(args, "from_scratch", False)),
                dry_run=bool(getattr(args, "dry_run", False)),
                progress=rep,
            )
            cls.emitOutput(res, cls.formatIngest, as_json=as_json)
            return 0

        stream = BashStream(paths=paths, tz=tz)
        if cmd == "stats":
            audit = stream.cleanRaw(
                host=getattr(args, "host", ""),
                shell=getattr(args, "shell", ""),
            )
            cls.emitOutput(audit, cls.formatStats, as_json=as_json)
            return 0

        if cmd == "search":
            res = stream.search(
                pattern=getattr(args, "pattern", None),
                shell=getattr(args, "shell", None),
                host=getattr(args, "host", None),
                verb=getattr(args, "verb", None),
                category=getattr(args, "category", None),
                failed_only=bool(getattr(args, "failed", False)),
                since_ymd=getattr(args, "since", None),
                until_ymd=getattr(args, "until", None),
                ignore_case=not bool(getattr(args, "case_sensitive", False)),
                limit=int(getattr(args, "limit", 50)),
            )
            cls.emitOutput(res, cls.formatSearch, as_json=as_json)
            return 0
        return 1
