"""Companion CLI for DMARC aggregate ingestion, spoof audit, and stats."""

import argparse
import textwrap
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .DmarcStream import DmarcStream
from mxy import qs  # Paths
from mxy.core import log  # TextTable
from mxy.qs import streams  # BaseStreamCli


class DmarcCli(streams.BaseStreamCli):
    """CLI handler for ingesting DMARC reports, auditing spoofs, and stats."""

    SCOPE_KIND: str = "account"
    DEFAULT_DAYS: int = 14
    MAX_WIDTH: int = 80

    @classmethod
    def _addCommonArgs(cls, parser: argparse.ArgumentParser) -> None:
        """Attach shared account, domain, and JSON flags to a subparser."""
        parser.add_argument(
            "-a",
            "--account",
            default=DmarcStream.DEFAULT_ACCOUNT,
            metavar="ACCOUNT",
        )
        parser.add_argument(
            "--domain",
            action="append",
            dest="domains",
            default=None,
            metavar="DOMAIN",
        )
        parser.add_argument("--json", action="store_true", dest="as_json")

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register the dmarc subcommand and its ingest/audit/stats actions."""
        p_dmarc = sub.add_parser(
            "dmarc",
            help="Ingest DMARC rua reports, detect spoofs, and score DNS readiness.",
        )
        act_sub = p_dmarc.add_subparsers(dest="dmarc_action", metavar="ACTION")

        p_ing = act_sub.add_parser(
            "ingest", help="Archive local/IMAP DMARC reports into CAS and Tier-2."
        )
        cls._addCommonArgs(p_ing)
        p_ing.add_argument(
            "--source",
            action="append",
            dest="sources",
            default=None,
            metavar="PATH",
        )
        p_ing.add_argument("--imap-account", default="", metavar="EMAIL_OR_SLUG")
        p_ing.add_argument("--imap-mailbox", default="", metavar="MAILBOX")
        p_ing.add_argument("--imap-query", default="", metavar="GM_QUERY")
        p_ing.add_argument("--imap-days", type=int, default=30, metavar="N")
        p_ing.add_argument(
            "--day-format",
            choices=streams.BaseTimelineStore.VALID_FORMATS,
            default=DmarcStream.DEFAULT_DAY_FORMAT,
        )
        p_ing.add_argument("--force-rescan", action="store_true")
        p_ing.add_argument("--from-scratch", action="store_true")
        p_ing.add_argument("--dry-run", action="store_true")

        p_aud = act_sub.add_parser(
            "audit", help="Audit SPF/DKIM alignment, spoof alerts, and DNS readiness."
        )
        cls._addCommonArgs(p_aud)
        p_aud.add_argument(
            "--source",
            action="append",
            dest="sources",
            default=None,
            metavar="PATH",
        )
        p_aud.add_argument("--imap-account", default="", metavar="EMAIL_OR_SLUG")
        p_aud.add_argument("--imap-mailbox", default="", metavar="MAILBOX")
        p_aud.add_argument("--imap-query", default="", metavar="GM_QUERY")
        p_aud.add_argument("--imap-days", type=int, default=30, metavar="N")
        p_aud.add_argument("--days", type=int, default=cls.DEFAULT_DAYS, metavar="N")
        p_aud.add_argument(
            "--allowed-sender",
            action="append",
            dest="allowed_senders",
            default=None,
            metavar="EMAIL",
        )
        p_aud.add_argument("--dry-run", action="store_true")

        p_st = act_sub.add_parser(
            "stats", help="Show DMARC Tier-1 shard and Tier-2 ledger telemetry."
        )
        cls._addCommonArgs(p_st)
        return p_dmarc

    @classmethod
    def formatIngest(cls, payload: Mapping[str, Any]) -> str:
        """Render <=80-column DMARC ingest summary table with Output receipts."""
        raw = payload.get("raw") or {}
        local = raw.get("local") or {}
        imap_d = raw.get("imap")
        split = payload.get("intermediary") or {}
        acct = str(raw.get("account") or split.get("account") or "default")
        tag = "[DMARC INGEST DRY-RUN]" if raw.get("dry_run") else "[DMARC INGEST]"
        rows = [
            {
                "metric": "Sources",
                "value": (
                    f"found={local.get('files_discovered', 0)} "
                    f"scan={local.get('files_scanned', 0)} "
                    f"skip={local.get('files_skipped', 0)}"
                ),
            }
        ]
        if isinstance(imap_d, Mapping):
            rows.append(
                {
                    "metric": "IMAP Read-Only",
                    "value": (
                        f"msgs={imap_d.get('imap_messages_fetched', 0)} "
                        f"box={imap_d.get('imap_mailbox') or 'default'}"
                    ),
                }
            )
        dedup_n = int(raw.get("deduplicated", local.get("deduplicated", 0)))
        err_n = int(raw.get("parse_errors", local.get("parse_errors", 0)))
        cas_dedup = int(raw.get("cas_deduplicated", local.get("cas_deduplicated", 0)))
        rows.extend(
            [
                {
                    "metric": "Tier-1 Reports",
                    "value": (
                        f"novel={raw.get('novel', 0)} "
                        f"dedup={dedup_n} "
                        f"errs={err_n}"
                    ),
                },
                {
                    "metric": "CAS Blobs",
                    "value": (
                        f"new={raw.get('cas_created', 0)} "
                        f"dedup={cas_dedup}"
                    ),
                },
                {
                    "metric": "Tier-2 Ledger",
                    "value": (
                        f"days={split.get('days_written', 0)} "
                        f"events={split.get('events_written', 0)} "
                        f"spoofs={split.get('spoof_alerts', 0)}"
                    ),
                },
            ]
        )
        receipts = list(split.get("outputs") or ())
        if split.get("index_path"):
            receipts.insert(0, str(split["index_path"]))
        return cls.renderKvTable(f"{tag} account={acct}", rows, receipts=receipts)

    @classmethod
    def _renderDomainTable(
        cls, domains_map: Mapping[str, Mapping[str, Any]]
    ) -> str:
        """Render <=80-column per-domain DMARC alignment and verdict table."""
        tbl = log.TextTable(
            [
                {"key": "domain", "label": "DOMAIN", "width": 16, "align": "left"},
                {"key": "policy", "label": "POL", "width": 10, "align": "left"},
                {"key": "days", "label": "DAYS", "width": 4, "align": "right"},
                {"key": "pass_pct", "label": "PASS%", "width": 6, "align": "right"},
                {"key": "alerts", "label": "ALRT", "width": 4, "align": "right"},
                {"key": "verdict", "label": "VERDICT", "width": 18, "align": "left"},
            ],
            title=f"[DMARC AUDIT] ({len(domains_map)} domain(s))",
            max_width=cls.MAX_WIDTH,
        )
        rows: List[Dict[str, Any]] = []
        for dom, info in sorted(domains_map.items()):
            pct = float(info.get("pass_rate") or 0.0) * 100.0
            rows.append(
                {
                    "domain": dom,
                    "policy": str(info.get("current_policy") or "none"),
                    "days": str(info.get("observed_days", 0)),
                    "pass_pct": f"{pct:5.1f}%",
                    "alerts": str(info.get("alert_count", 0)),
                    "verdict": str(info.get("verdict") or "HOLD_COLLECT"),
                }
            )
        return tbl.render(rows)

    @classmethod
    def _wrapBullet(cls, text: str, prefix: str = "  - ") -> List[str]:
        """Wrap one bullet line strictly to MAX_WIDTH characters."""
        return textwrap.wrap(
            text,
            width=cls.MAX_WIDTH,
            initial_indent=prefix,
            subsequent_indent=" " * len(prefix),
            break_long_words=False,
            break_on_hyphens=False,
        )

    @classmethod
    def formatAudit(cls, payload: Mapping[str, Any]) -> str:
        """Render <=80-column DMARC audit table, spoof alerts, and DNS checklist."""
        domains_map = payload.get("domains") or {}
        if not domains_map:
            return cls.renderKvTable(
                "[DMARC AUDIT]",
                [
                    {"metric": "Status", "value": "No DMARC reports ingested yet."},
                    {"metric": "Window", "value": f"{payload.get('window_days', 14)}d"},
                ],
            )
        lines: List[str] = [cls._renderDomainTable(domains_map)]
        all_alerts: List[Mapping[str, Any]] = []
        for info in domains_map.values():
            all_alerts.extend(info.get("alerts") or ())

        if all_alerts:
            lines.append("Spoof & Alignment Alerts:")
            for al in all_alerts[:15]:
                msg = (
                    f"{al.get('date_ymd')} {al.get('domain')} ip={al.get('source_ip')} "
                    f"from={al.get('header_from')} n={al.get('count')} "
                    f"dkim={al.get('dkim_eval')} spf={al.get('spf_eval')} "
                    f"({al.get('reason')})"
                )
                lines.extend(cls._wrapBullet(msg))

        lines.append("Human-Gated DNS Enforcement Checklist:")
        for dom, info in sorted(domains_map.items()):
            lines.append(f"  [{dom}] {info.get('verdict')}:")
            for step in info.get("checklist") or ():
                lines.extend(cls._wrapBullet(str(step), prefix="    * "))
        return "\n".join(lines)

    @classmethod
    def formatStats(cls, payload: Mapping[str, Any]) -> str:
        """Render <=80-column DMARC Tier-1 and Tier-2 telemetry summary."""
        t1 = payload.get("tier1") or {}
        t2 = payload.get("tier2") or {}
        acct = str(payload.get("account") or "default")
        rows = [
            {
                "metric": "Tier-1 Reports",
                "value": (
                    f"records={t1.get('record_count', 0)} "
                    f"sources={t1.get('tracked_sources', 0)}"
                ),
            },
            {
                "metric": "Domains",
                "value": ", ".join(payload.get("domains") or ()) or "none",
            },
            {
                "metric": "Tier-2 Days",
                "value": (
                    f"days={t2.get('days_written', 0)} "
                    f"events={t2.get('events_written', 0)} "
                    f"spoofs={t2.get('spoof_alerts', 0)}"
                ),
            },
        ]
        return cls.renderKvTable(f"[DMARC STATS] account={acct}", rows)

    @classmethod
    def _runIngest(cls, stream: DmarcStream, args: argparse.Namespace) -> int:
        """Execute DMARC getRaw and splitRaw stages and print output."""
        raw = stream.getRaw(
            sources=getattr(args, "sources", None),
            imap_account=str(getattr(args, "imap_account", "") or ""),
            imap_mailbox=str(getattr(args, "imap_mailbox", "") or ""),
            imap_query=str(getattr(args, "imap_query", "") or ""),
            imap_days=int(getattr(args, "imap_days", 30) or 0),
            domains=getattr(args, "domains", None),
            force_rescan=bool(getattr(args, "force_rescan", False)),
            dry_run=bool(getattr(args, "dry_run", False)),
        )
        split = stream.splitRaw(
            domains=getattr(args, "domains", None),
            day_format=str(getattr(args, "day_format", DmarcStream.DEFAULT_DAY_FORMAT)),
            from_scratch=bool(getattr(args, "from_scratch", False)),
            dry_run=bool(getattr(args, "dry_run", False)),
        )
        payload = {"stream": "dmarc", "raw": raw, "intermediary": split}
        cls.emitOutput(
            payload, cls.formatIngest, as_json=bool(getattr(args, "as_json", False))
        )
        return 0

    @classmethod
    def _runAudit(cls, stream: DmarcStream, args: argparse.Namespace) -> int:
        """Optionally ingest provided sources, then audit alignment readiness."""
        sources = getattr(args, "sources", None)
        imap_acct = str(getattr(args, "imap_account", "") or "")
        dry_run = bool(getattr(args, "dry_run", False))
        if sources or imap_acct:
            stream.getRaw(
                sources=sources,
                imap_account=imap_acct,
                imap_mailbox=str(getattr(args, "imap_mailbox", "") or ""),
                imap_query=str(getattr(args, "imap_query", "") or ""),
                imap_days=int(getattr(args, "imap_days", 30) or 0),
                domains=getattr(args, "domains", None),
                dry_run=dry_run,
            )
            if not dry_run:
                stream.splitRaw(domains=getattr(args, "domains", None))
        payload = stream.cleanRaw(
            days=int(getattr(args, "days", cls.DEFAULT_DAYS) or cls.DEFAULT_DAYS),
            domains=getattr(args, "domains", None),
            allowed_senders=getattr(args, "allowed_senders", None),
        )
        cls.emitOutput(
            payload, cls.formatAudit, as_json=bool(getattr(args, "as_json", False))
        )
        return 0

    @classmethod
    def _runStats(cls, stream: DmarcStream, args: argparse.Namespace) -> int:
        """Collect and emit Tier-1 shard and Tier-2 ledger telemetry."""
        arch = stream.archiver(domains=getattr(args, "domains", None))
        reports = arch.loadReports()
        doms = sorted(
            {
                str((r.get("policy_published") or {}).get("domain") or "").lower()
                for r in reports
                if (r.get("policy_published") or {}).get("domain")
            }
        )
        idx_path = stream.streamDir() / "index.json"
        t2: Dict[str, Any] = {}
        if idx_path.is_file():
            import json

            try:
                t2 = json.loads(idx_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                t2 = {}
        payload = {
            "stream": "dmarc",
            "account": stream.account,
            "domains": doms,
            "tier1": arch.stats(),
            "tier2": t2,
        }
        cls.emitOutput(
            payload, cls.formatStats, as_json=bool(getattr(args, "as_json", False))
        )
        return 0

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Dispatch dmarc ingest, audit, or stats sub-action."""
        action = str(getattr(args, "dmarc_action", "") or "audit").strip().lower()
        acct = str(
            getattr(args, "account", DmarcStream.DEFAULT_ACCOUNT)
            or DmarcStream.DEFAULT_ACCOUNT
        )
        stream = DmarcStream(
            paths=paths,
            account=acct,
            domains=getattr(args, "domains", None),
        )
        if action == "ingest":
            return cls._runIngest(stream, args)
        if action == "stats":
            return cls._runStats(stream, args)
        if action == "audit":
            return cls._runAudit(stream, args)
        raise ValueError(f"Unknown dmarc action: {action!r}")

    @classmethod
    def main(cls, argv: Optional[Sequence[str]] = None) -> int:
        """Run standalone DmarcCli parser for direct script invocation."""
        root_p = argparse.ArgumentParser(prog="qs dmarc")
        root_p.add_argument("--projects-root", default=None, metavar="PATH")
        sub = root_p.add_subparsers(dest="subcommand")
        cls.configureParser(sub)
        args = root_p.parse_args(list(argv) if argv is not None else None)
        paths = qs.Paths(projectsRoot=args.projects_root)
        return cls.runCli(paths, args)
