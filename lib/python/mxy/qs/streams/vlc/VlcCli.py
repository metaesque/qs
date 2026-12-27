"""Zero-CWD CLI subcommands (ingest, stats, search) for VLC playback logs."""

import argparse
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .TimelineStore import TimelineStore
from .VlcLogReader import VlcLogReader
from .VlcStream import VlcStream
from mxy import qs  # Stream
from mxy.core import log  # TextTable
from mxy.qs import streams, takeout  # BaseStreamCli, HostLayout, ProgressReporter


class VlcCli(streams.BaseStreamCli):
    """Implements qs_vlc.py {ingest,stats,search} with <=80-col TextTables."""

    SCOPE_KIND = qs.Stream.SCOPE_HOST
    DEFAULT_TZ = VlcLogReader.DEFAULT_LEGACY_TZ
    _YMD_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

    @classmethod
    def parseTzOverrides(
        cls, raw_items: Optional[Sequence[str]]
    ) -> Dict[str, str]:
        """Parse repeatable YYYY-MM-DD=TZ CLI flags into a validated dict."""
        out: Dict[str, str] = {}
        for item in raw_items or ():
            text = str(item or "").strip()
            if not text:
                continue
            if "=" not in text:
                raise ValueError(
                    f"Invalid --tz-override {text!r}; expected YYYY-MM-DD=TZ."
                )
            ymd, tz_name = text.split("=", 1)
            ymd = ymd.strip()
            tz_name = tz_name.strip()
            if not cls._YMD_RE.match(ymd):
                raise ValueError(
                    f"Invalid date in --tz-override {text!r}; expected YYYY-MM-DD."
                )
            streams.HostLayout.resolveZone(tz_name)
            out[ymd] = tz_name
        return out

    @classmethod
    def _resolveLegacyTz(cls, args: Any) -> str:
        """Read and validate --legacy-tz from parsed CLI arguments."""
        raw = str(getattr(args, "legacy_tz", cls.DEFAULT_TZ) or cls.DEFAULT_TZ).strip()
        tz = raw or cls.DEFAULT_TZ
        streams.HostLayout.resolveZone(tz)
        return tz

    @classmethod
    def formatIngest(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-col TextTable VLC ingest summary and Output receipts."""
        tag = "[VLC-INGEST DRY-RUN]" if res.get("dry_run") else "[VLC-INGEST]"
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
                "metric": "Timestamps",
                "value": (
                    f"legacy={raw.get('legacy_ts_count', 0)} "
                    f"utc={raw.get('utc_ts_count', 0)} "
                    f"tz={res.get('tz_assumed', cls.DEFAULT_TZ)}"
                ),
            },
            {
                "metric": "Tier-2 VLC",
                "value": (
                    f"days_upd={inter.get('days_updated', 0)} "
                    f"sess+={inter.get('sessions_added', 0)} "
                    f"act+={inter.get('actions_added', 0)} "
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
        """Render <=80-col TextTable status for VLC Tier-1 and Tier-2."""
        t1 = audit.get("tier1") or {}
        t2 = audit.get("tier2") or {}
        fmts = t2.get("day_formats") or {}
        scope_lbl = cls.formatHostScope(
            audit.get("hosts") or (),
            str(audit.get("host_filter") or ""),
        )
        media = ", ".join(
            f"{m.get('media')}({cls.formatDuration(m.get('dwell_sec', 0.0)).split()[0]})"
            for m in (t2.get("top_media") or ())[:3]
        ) or "none"
        dirs = ", ".join(
            f"{d.get('media_dir')}({cls.formatDuration(d.get('dwell_sec', 0.0)).split()[0]})"
            for d in (t2.get("top_dirs") or ())[:2]
        ) or "none"
        avg_pct = round(float(t2.get("avg_completion") or 0.0) * 100.0, 1)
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
                "metric": "Sessions",
                "value": (
                    f"sess={t2.get('session_count', 0)} "
                    f"act={t2.get('action_count', 0)} "
                    f"seeks={t2.get('total_seeks', 0)} "
                    f"capped={t2.get('capped_count', 0)}"
                ),
            },
            {
                "metric": "Watch Time",
                "value": (
                    f"dwell={cls.formatDuration(t2.get('total_dwell_sec', 0.0)).split()[0]} "
                    f"uniq={cls.formatDuration(t2.get('total_unique_sec', 0.0)).split()[0]} "
                    f"comp={avg_pct}%"
                ),
            },
            {"metric": "Top Media", "value": media[:61]},
            {"metric": "Top Dirs", "value": dirs[:61]},
        ]
        return cls.renderKvTable(f"QS VLC Playback Stats ({scope_lbl})", rows)

    @classmethod
    def formatSearch(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-col TextTable for VLC watch session and action hits."""
        matches = list(res.get("matches") or ())
        scope_lbl = cls.formatHostScope(res.get("hosts") or ())
        if not matches:
            return (
                f"QS VLC Search ({scope_lbl}): "
                f"0 matches across {res.get('scanned_days', 0)} day(s)."
            )
        tbl = log.TextTable(
            [
                {"key": "date", "label": "DATE", "width": 10, "align": "left"},
                {"key": "kind", "label": "KIND", "width": 4, "align": "left"},
                {"key": "dwell", "label": "DWELL", "width": 7, "align": "right"},
                {"key": "comp", "label": "COMP", "width": 5, "align": "right"},
                {"key": "target", "label": "MEDIA/ACTION", "width": 46, "align": "left"},
            ],
            title=(
                f"QS VLC Search ({res.get('returned', len(matches))}/"
                f"{res.get('total_matched', len(matches))} {scope_lbl})"
            ),
            max_width=80,
        )
        rows: List[Mapping[str, Any]] = []
        for m in matches:
            is_sess = m.get("event_kind") == TimelineStore.KIND_SESSION
            dwell_s = f"{float(m.get('dwell_sec') or 0.0):.0f}s" if is_sess else "-"
            comp_s = (
                f"{int(round(float(m.get('completion_ratio') or 0.0) * 100))}%"
                if is_sess and int(m.get("duration_sec") or -1) > 0
                else "-"
            )
            tgt = (
                str(m.get("media_name") or m.get("media_path") or m.get("media_url") or "")
                if is_sess
                else str(m.get("raw_action") or m.get("title") or "")
            )
            rows.append(
                {
                    "date": str(m.get("date_ymd") or "")[:10],
                    "kind": "sess" if is_sess else "act",
                    "dwell": dwell_s[:7],
                    "comp": comp_s[:5],
                    "target": tgt[:46],
                }
            )
        return tbl.render(rows)

    @classmethod
    def _attachSubcommands(cls, v_sub: Any) -> None:
        """Attach ingest, stats, and search subcommands onto v_sub."""
        p_ing = v_sub.add_parser(
            "ingest",
            help="Ingest vlc.log into Tier-1 shards and Tier-2 daily ledgers.",
        )
        p_ing.add_argument("--source", action="append", dest="sources", metavar="PATH")
        p_ing.add_argument("--host", default=VlcStream.DEFAULT_SCOPE, metavar="HOST")
        p_ing.add_argument(
            "--legacy-tz", default=cls.DEFAULT_TZ, dest="legacy_tz", metavar="TZ"
        )
        p_ing.add_argument(
            "--tz-override",
            action="append",
            dest="tz_overrides",
            metavar="YYYY-MM-DD=TZ",
        )
        p_ing.add_argument(
            "--idle-cap",
            type=float,
            default=TimelineStore.DEFAULT_IDLE_CAP_SEC,
            dest="idle_cap_sec",
        )
        p_ing.add_argument(
            "--day-format",
            choices=tuple(TimelineStore.VALID_FORMATS),
            default=TimelineStore.DEFAULT_DAY_FORMAT,
        )
        p_ing.add_argument("--force-rescan", action="store_true")
        p_ing.add_argument("--from-scratch", action="store_true")
        p_ing.add_argument("--dry-run", action="store_true")
        p_ing.add_argument("--json", action="store_true", dest="as_json")

        p_st = v_sub.add_parser("stats", help="Show VLC Tier-1 and Tier-2 metrics.")
        p_st.add_argument("--host", default="", metavar="HOST")
        p_st.add_argument(
            "--legacy-tz", default=cls.DEFAULT_TZ, dest="legacy_tz", metavar="TZ"
        )
        p_st.add_argument("--json", action="store_true", dest="as_json")

        p_srch = v_sub.add_parser(
            "search", help="Search VLC watch sessions and actions across days."
        )
        p_srch.add_argument("pattern", nargs="?", default=None, metavar="REGEX")
        p_srch.add_argument("--media", default=None, metavar="REGEX")
        p_srch.add_argument(
            "--min-dwell", type=float, default=None, dest="min_dwell", metavar="SEC"
        )
        p_srch.add_argument(
            "--kind",
            choices=("all", "session", "action"),
            default="all",
            dest="event_kind",
        )
        p_srch.add_argument("--host", default=None, metavar="HOST")
        p_srch.add_argument(
            "--legacy-tz", default=cls.DEFAULT_TZ, dest="legacy_tz", metavar="TZ"
        )
        p_srch.add_argument("--since", default=None, metavar="YYYY-MM-DD")
        p_srch.add_argument("--until", default=None, metavar="YYYY-MM-DD")
        p_srch.add_argument("-s", "--case-sensitive", action="store_true")
        p_srch.add_argument("-n", "--limit", type=int, default=50, metavar="N")
        p_srch.add_argument("--json", action="store_true", dest="as_json")

    @classmethod
    def buildParser(cls) -> argparse.ArgumentParser:
        """Build standalone ArgumentParser for qs/bin/qs_vlc.py."""
        parser = argparse.ArgumentParser(
            prog="qs_vlc.py",
            description="Ingest, audit, and search VLC media playback logs.",
        )
        v_sub = parser.add_subparsers(dest="vlc_cmd")
        cls._attachSubcommands(v_sub)
        return parser

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register nested vlc subcommand (ingest, stats, search) on a CLI."""
        p_vlc = sub.add_parser(
            "vlc",
            help="Ingest, audit, and search VLC media playback logs.",
        )
        v_sub = p_vlc.add_subparsers(dest="vlc_cmd")
        cls._attachSubcommands(v_sub)
        return p_vlc

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute VLC CLI ingest, stats, or search subcommands."""
        cmd = getattr(args, "vlc_cmd", None)
        if not cmd:
            print("Usage: qs_vlc.py {ingest,stats,search}")
            return 0
        as_json = bool(getattr(args, "as_json", False))
        legacy_tz = cls._resolveLegacyTz(args)

        if cmd == "ingest":
            tz_overrides = cls.parseTzOverrides(getattr(args, "tz_overrides", None))
            rep = takeout.ProgressReporter.forStderr(stage="vlc", enabled=not as_json)
            stream = VlcStream(
                paths=paths,
                idle_cap_sec=getattr(
                    args, "idle_cap_sec", TimelineStore.DEFAULT_IDLE_CAP_SEC
                ),
                day_format=getattr(args, "day_format", TimelineStore.DEFAULT_DAY_FORMAT),
                legacy_tz=legacy_tz,
            )
            res = stream.ingest(
                sources=getattr(args, "sources", None),
                host=str(getattr(args, "host", "") or ""),
                legacy_tz=legacy_tz,
                tz_overrides=tz_overrides or None,
                idle_cap_sec=getattr(args, "idle_cap_sec", None),
                day_format=getattr(args, "day_format", None),
                force_rescan=bool(getattr(args, "force_rescan", False)),
                from_scratch=bool(getattr(args, "from_scratch", False)),
                dry_run=bool(getattr(args, "dry_run", False)),
                progress=rep,
            )
            cls.emitOutput(res, cls.formatIngest, as_json=as_json)
            return 0

        stream = VlcStream(paths=paths, legacy_tz=legacy_tz)
        if cmd == "stats":
            audit = stream.cleanRaw(host=getattr(args, "host", ""))
            cls.emitOutput(audit, cls.formatStats, as_json=as_json)
            return 0

        if cmd == "search":
            res = stream.search(
                pattern=getattr(args, "pattern", None),
                media=getattr(args, "media", None),
                min_dwell=getattr(args, "min_dwell", None),
                event_kind=getattr(args, "event_kind", None),
                host=getattr(args, "host", None),
                since_ymd=getattr(args, "since", None),
                until_ymd=getattr(args, "until", None),
                ignore_case=not bool(getattr(args, "case_sensitive", False)),
                limit=int(getattr(args, "limit", 50)),
            )
            cls.emitOutput(res, cls.formatSearch, as_json=as_json)
            return 0
        return 1
