"""Three-tier QS stream plugin for RFC 7489 DMARC aggregate reports."""

from collections import defaultdict
import datetime
import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from .DmarcAlignmentAuditor import DmarcAlignmentAuditor
from .DmarcReportArchiver import DmarcReportArchiver
from mxy import qs  # Paths, Stream
from mxy.core import archive, workspace  # CasArchiveStore, AtomicFileWriter
from mxy.qs import proto  # EventSchema


class DmarcStream(qs.Stream):
    """Ingests DMARC rua reports into CAS, Tier-1 shards, and Tier-2 ledgers."""

    STREAM_NAME: str = "dmarc"
    SCOPE_KIND: str = qs.Stream.SCOPE_ACCOUNT
    DEFAULT_ACCOUNT: str = "default"
    DEFAULT_DAY_FORMAT: str = "pbl.gz"

    def __init__(
        self,
        paths: Optional[Any] = None,
        account: str = DEFAULT_ACCOUNT,
        default_privacy_tier: str = "private",
        *,
        defaultTier: Optional[str] = None,
        domains: Optional[Sequence[str]] = None,
        cas_store: Optional[Any] = None,
        clock_fn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind Paths, account scope, monitored domains, and optional CAS."""
        eff_acct = str(account or self.DEFAULT_ACCOUNT).strip() or self.DEFAULT_ACCOUNT
        super().__init__(
            paths=paths,
            account=eff_acct,
            default_privacy_tier=default_privacy_tier,
            defaultTier=defaultTier,
        )
        self.domains: Optional[List[str]] = (
            [str(d).strip().lower() for d in domains if str(d or "").strip()]
            if domains is not None
            else None
        )
        self._cas_store: Optional[Any] = cas_store
        self._clock_fn: Callable[[], str] = clock_fn or self._defaultClock

    @staticmethod
    def _defaultClock() -> str:
        """Return current UTC ISO-8601 timestamp string."""
        return datetime.datetime.now(tz=datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    def archiver(
        self, domains: Optional[Sequence[str]] = None
    ) -> DmarcReportArchiver:
        """Build a DmarcReportArchiver bound to this stream's CAS and shards."""
        cas = self._cas_store
        if cas is None:
            cas = archive.CasArchiveStore(
                archive_root=self.paths.casRoot(),
                link_gateway=self.paths.archiveGateway(),
                projects_root=self.paths.projects_root,
            )
        eff_domains = domains if domains is not None else self.domains
        return DmarcReportArchiver(
            self.streamCasDir(),
            cas_store=cas,
            domains=eff_domains,
            account=self.account,
            clock_fn=self._clock_fn,
        )

    def _defaultSources(self) -> List[Path]:
        """Return default Tier-0 qs/data/raw/dmarc directory when present."""
        raw_dir = self.paths.rawDir(self.STREAM_NAME)
        return [raw_dir] if raw_dir.is_dir() else []

    def getRaw(
        self,
        sources: Optional[Sequence[str | Path]] = None,
        imap_client: Optional[Any] = None,
        fetch_fn: Optional[Callable[[], Any]] = None,
        imap_account: str = "",
        imap_mailbox: str = "",
        imap_query: str = "",
        imap_days: int = DmarcReportArchiver.DEFAULT_IMAP_DAYS,
        imap_factory: Optional[Callable[[], Any]] = None,
        cred_path: Optional[str | Path] = None,
        domains: Optional[Sequence[str]] = None,
        force_rescan: bool = False,
        dry_run: bool = False,
        progress: Any = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Archive local and/or read-only IMAP DMARC attachments into CAS/T1."""
        _ = kwargs
        arch = self.archiver(domains=domains)
        has_imap = bool(
            imap_client is not None
            or fetch_fn is not None
            or imap_factory is not None
            or str(imap_account or "").strip()
        )
        eff_sources = (
            list(sources)
            if sources is not None
            else ([] if has_imap else self._defaultSources())
        )
        local_res = arch.ingestSources(
            eff_sources,
            force_rescan=force_rescan,
            dry_run=dry_run,
            progress=progress,
            domains=domains,
            account=self.account,
        )
        imap_res: Optional[Dict[str, Any]] = None
        if has_imap:
            imap_res = arch.ingestImap(
                imap_client=imap_client,
                fetch_fn=fetch_fn,
                imap_account=imap_account,
                imap_mailbox=imap_mailbox,
                imap_query=imap_query,
                imap_days=imap_days,
                imap_factory=imap_factory,
                cred_path=cred_path,
                domains=domains,
                account=self.account,
                dry_run=dry_run,
            )
        imap_d = imap_res or {}
        return {
            "stream": self.STREAM_NAME,
            "account": self.account,
            "dry_run": bool(dry_run),
            "local": local_res,
            "imap": imap_res,
            "novel": int(local_res["novel"]) + int(imap_d.get("novel", 0)),
            "deduplicated": int(local_res["deduplicated"])
            + int(imap_d.get("deduplicated", 0)),
            "parse_errors": int(local_res["parse_errors"])
            + int(imap_d.get("parse_errors", 0)),
            "cas_created": int(local_res["cas_created"])
            + int(imap_d.get("cas_created", 0)),
            "cas_deduplicated": int(local_res["cas_deduplicated"])
            + int(imap_d.get("cas_deduplicated", 0)),
            "tier1_stats": arch.stats(),
        }

    @staticmethod
    def _epochYmd(epoch: int) -> str:
        """Convert Unix epoch seconds into YYYY-MM-DD UTC date string."""
        safe = int(epoch) if int(epoch or 0) > 0 else 0
        dt = datetime.datetime.fromtimestamp(safe, tz=datetime.timezone.utc)
        return dt.strftime("%Y-%m-%d")

    def _reportToEvents(
        self, rep: Mapping[str, Any], account: str
    ) -> List[Dict[str, Any]]:
        """Convert one parsed DMARC report into Tier-2 report and spoof events."""
        meta = rep.get("report_metadata") or {}
        pol = rep.get("policy_published") or {}
        summ = rep.get("summary") or {}
        begin_ep = int(meta.get("begin_epoch") or 0)
        end_ep = int(meta.get("end_epoch") or begin_ep)
        ymd = self._epochYmd(end_ep or begin_ep)
        domain = str(pol.get("domain") or "")
        org = str(meta.get("org_name") or "")
        rid = str(meta.get("report_id") or "")
        sha = str(rep.get("content_sha256") or "")

        events: List[Dict[str, Any]] = [
            proto.EventSchema.normalizeEvent(
                {
                    "event_id": f"dmarc_rep:{sha[:16]}",
                    "stream": self.STREAM_NAME,
                    "event_kind": "dmarc_report",
                    "account": account,
                    "start_epoch_ms": begin_ep * 1000,
                    "end_epoch_ms": end_ep * 1000,
                    "date_ymd": ymd,
                    "title": f"DMARC {domain} from {org} ({summ.get('total_messages', 0)} msgs)",
                    "privacy_tier": self.default_privacy_tier,
                    "payload": {
                        "domain": domain,
                        "org_name": org,
                        "report_id": rid,
                        "policy_p": pol.get("p", "none"),
                        "total_messages": int(summ.get("total_messages") or 0),
                        "aligned_messages": int(summ.get("aligned_messages") or 0),
                        "unaligned_messages": int(summ.get("unaligned_messages") or 0),
                        "cas_sha256": str(rep.get("cas_sha256") or ""),
                    },
                }
            )
        ]

        for idx, row in enumerate(rep.get("records") or ()):
            if bool(row.get("aligned")):
                continue
            alert_seed = f"{sha}:{idx}:{row.get('source_ip')}:{row.get('header_from')}"
            alert_id = hashlib.sha256(alert_seed.encode("utf-8")).hexdigest()[:16]
            events.append(
                proto.EventSchema.normalizeEvent(
                    {
                        "event_id": f"dmarc_spoof:{alert_id}",
                        "stream": self.STREAM_NAME,
                        "event_kind": "dmarc_spoof_alert",
                        "account": account,
                        "start_epoch_ms": end_ep * 1000,
                        "end_epoch_ms": end_ep * 1000,
                        "date_ymd": ymd,
                        "title": (
                            f"DMARC spoof alert {domain}: {row.get('source_ip')} "
                            f"({row.get('header_from')})"
                        ),
                        "privacy_tier": self.default_privacy_tier,
                        "payload": {
                            "domain": domain,
                            "org_name": org,
                            "report_id": rid,
                            "source_ip": str(row.get("source_ip") or ""),
                            "count": int(row.get("count") or 0),
                            "disposition": str(row.get("disposition") or "none"),
                            "dkim_eval": str(row.get("dkim_eval") or "fail"),
                            "spf_eval": str(row.get("spf_eval") or "fail"),
                            "header_from": str(row.get("header_from") or ""),
                            "envelope_from": str(row.get("envelope_from") or ""),
                        },
                    }
                )
            )
        return events

    def splitRaw(
        self,
        account: Optional[str] = None,
        domains: Optional[Sequence[str]] = None,
        day_format: str = DEFAULT_DAY_FORMAT,
        from_scratch: bool = False,
        dry_run: bool = False,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Materialize Tier-1 DMARC reports into Tier-2 .pbl.gz daily ledgers."""
        _ = kwargs
        eff_acct = self.resolveAccount(account)
        arch = self.archiver(domains=domains)
        dom_set = {
            str(d).strip().lower()
            for d in (domains if domains is not None else (self.domains or ()))
            if str(d or "").strip()
        }
        reports = [
            r
            for r in arch.loadReports()
            if not dom_set
            or str((r.get("policy_published") or {}).get("domain") or "").lower()
            in dom_set
        ]

        by_day: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        spoof_count = 0
        for rep in reports:
            for ev in self._reportToEvents(rep, eff_acct):
                if ev["event_kind"] == "dmarc_spoof_alert":
                    spoof_count += 1
                by_day[str(ev["date_ymd"])].append(ev)

        ledger = self.dayLedger(eff_acct)
        if from_scratch and not dry_run:
            for ymd in ledger.listDates():
                ledger.pruneDay(ymd)

        written_paths: List[str] = []
        total_events = 0
        for ymd in sorted(by_day.keys()):
            day_evs = sorted(
                by_day[ymd],
                key=lambda e: (int(e["start_epoch_ms"]), str(e["event_id"])),
            )
            total_events += len(day_evs)
            if not dry_run:
                res = ledger.writeDay(ymd, day_evs, fmt=day_format)
                written_paths.append(self.paths.lexicalRel(res["path"]))

        idx_path = self.streamDir(eff_acct) / "index.json"
        summary: Dict[str, Any] = {
            "stream": self.STREAM_NAME,
            "account": eff_acct,
            "updated_at": self._clock_fn(),
            "reports_processed": len(reports),
            "days_written": len(by_day),
            "events_written": total_events,
            "spoof_alerts": spoof_count,
            "day_format": day_format,
            "dry_run": bool(dry_run),
            "index_path": self.paths.lexicalRel(idx_path),
            "outputs": written_paths,
        }
        if not dry_run:
            idx_body = json.dumps(summary, indent=2, sort_keys=True) + "\n"
            workspace.AtomicFileWriter.writeTextAtomic(idx_path, idx_body)
        return summary

    def cleanRaw(
        self,
        days: int = 14,
        domains: Optional[Sequence[str]] = None,
        allowed_senders: Optional[Sequence[str]] = None,
        now_epoch: Optional[int] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Compute Tier-3 DMARC alignment and policy readiness rollups."""
        _ = kwargs
        arch = self.archiver(domains=domains)
        auditor = DmarcAlignmentAuditor(
            window_days=days,
            allowed_senders=allowed_senders,
        )
        return auditor.auditReports(
            arch.loadReports(),
            domains=domains if domains is not None else self.domains,
            now_epoch=now_epoch,
        )
