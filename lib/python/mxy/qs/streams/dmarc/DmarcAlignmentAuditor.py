"""DMARC SPF/DKIM spoof detector, readiness scorer, and DNS transition runbook."""

from collections import defaultdict
import datetime
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set


class DmarcAlignmentAuditor:
    """Scores 7-to-14-day DMARC alignment health and staged DNS readiness."""

    VERDICT_COLLECT = "HOLD_COLLECT"
    VERDICT_FIX = "HOLD_FIX_ALIGNMENT"
    VERDICT_QUARANTINE = "READY_QUARANTINE"
    VERDICT_REJECT = "READY_REJECT"
    VERDICT_ENFORCED = "ENFORCED_REJECT"

    MIN_QUARANTINE_DAYS: int = 7
    MIN_REJECT_DAYS: int = 14
    PASS_RATE_THRESHOLD: float = 0.995
    SUSPECT_LOCAL_PARTS: Set[str] = {
        "admin",
        "billing",
        "finance",
        "invoice",
        "payroll",
        "postmaster",
        "security",
        "support",
    }

    def __init__(
        self,
        window_days: int = 14,
        min_quarantine_days: int = MIN_QUARANTINE_DAYS,
        min_reject_days: int = MIN_REJECT_DAYS,
        pass_threshold: float = PASS_RATE_THRESHOLD,
        allowed_senders: Optional[Sequence[str]] = None,
    ) -> None:
        """Configure audit window, readiness day floors, and allowed senders."""
        self.window_days: int = max(1, int(window_days))
        self.min_quarantine_days: int = max(1, int(min_quarantine_days))
        self.min_reject_days: int = max(
            self.min_quarantine_days, int(min_reject_days)
        )
        self.pass_threshold: float = float(pass_threshold)
        self.allowed_senders: Set[str] = {
            str(s).strip().lower()
            for s in (allowed_senders or ())
            if str(s or "").strip()
        }

    @staticmethod
    def _epochYmd(epoch: int) -> str:
        """Convert Unix epoch seconds into YYYY-MM-DD UTC date string."""
        dt = datetime.datetime.fromtimestamp(
            max(0, int(epoch)), tz=datetime.timezone.utc
        )
        return dt.strftime("%Y-%m-%d")

    def _isUnauthorizedSender(self, header_from: str) -> bool:
        """Flag header_from addresses outside allowed_senders or suspect aliases."""
        hf = str(header_from or "").strip().lower()
        if "@" not in hf:
            return False
        if self.allowed_senders:
            return hf not in self.allowed_senders
        local_part = hf.split("@", 1)[0]
        return local_part in self.SUSPECT_LOCAL_PARTS

    def _windowReports(
        self,
        reports: Sequence[Mapping[str, Any]],
        now_epoch: Optional[int],
    ) -> List[Mapping[str, Any]]:
        """Filter reports to the trailing window_days span."""
        if not reports:
            return []
        if now_epoch is None:
            ref_epoch = max(
                int((r.get("report_metadata") or {}).get("end_epoch") or 0)
                for r in reports
            )
        else:
            ref_epoch = int(now_epoch)
        if ref_epoch <= 0:
            return list(reports)
        cutoff = ref_epoch - (self.window_days * 86400)
        return [
            r
            for r in reports
            if int((r.get("report_metadata") or {}).get("end_epoch") or 0) >= cutoff
        ]

    def _classifyVerdict(
        self,
        *,
        observed_days: int,
        total_messages: int,
        pass_rate: float,
        unaligned_messages: int,
        alert_count: int,
        current_policy: str,
    ) -> str:
        """Compute deterministic staged DNS policy transition verdict."""
        pol = str(current_policy or "none").strip().lower()
        if total_messages <= 0 or observed_days < self.min_quarantine_days:
            return self.VERDICT_COLLECT
        if (
            unaligned_messages > 0
            or alert_count > 0
            or pass_rate < self.pass_threshold
        ):
            return self.VERDICT_FIX
        if pol == "reject":
            return self.VERDICT_ENFORCED
        if pol == "quarantine" or observed_days >= self.min_reject_days:
            return self.VERDICT_REJECT
        return self.VERDICT_QUARANTINE

    @classmethod
    def dnsChecklist(
        cls,
        domain: str,
        verdict: str,
        current_policy: str = "none",
    ) -> List[str]:
        """Build human-gated Squarespace DNS and subdomain isolation checklist."""
        dom = str(domain or "holst.ca").strip().lower()
        pol = str(current_policy or "none").strip().lower()
        steps = [
            f"Verify TXT _dmarc.{dom} (current p={pol}, verdict={verdict}).",
            f"Stage 1: Keep p=none for >= 7d until 0 unexplained alignment failures.",
            f"Stage 2: Advance to p=quarantine; pct=100 in Squarespace DNS for 1-2w.",
            f"Stage 3: Advance to p=reject; pct=100 after clean quarantine window.",
            f"Audit and prune legacy GoDaddy imap/mail/pop/smtp secureserver.net CNAMEs on {dom}.",
            f"Isolate future Cloud Run transactional mail on dedicated subdomain notify.{dom}.",
        ]
        return steps

    def auditDomain(
        self,
        domain: str,
        reports: Sequence[Mapping[str, Any]],
        now_epoch: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Audit one domain's DMARC reports for spoofs and policy readiness."""
        dom = str(domain or "").strip().lower()
        scoped = self._windowReports(reports, now_epoch=now_epoch)
        days_seen: Set[str] = set()
        orgs_seen: Set[str] = set()
        total_msgs = 0
        aligned_msgs = 0
        dual_aligned_msgs = 0
        alerts: List[Dict[str, Any]] = []
        latest_policy = "none"
        latest_end = -1

        for rep in scoped:
            meta = rep.get("report_metadata") or {}
            pol = rep.get("policy_published") or {}
            end_ep = int(meta.get("end_epoch") or meta.get("begin_epoch") or 0)
            if end_ep > 0:
                days_seen.add(self._epochYmd(end_ep))
            if end_ep >= latest_end:
                latest_end = end_ep
                latest_policy = str(pol.get("p") or "none").lower()
            org = str(meta.get("org_name") or "").strip()
            if org:
                orgs_seen.add(org)

            for row in rep.get("records") or ():
                cnt = int(row.get("count") or 0)
                total_msgs += cnt
                dkim_ok = str(row.get("dkim_eval") or "").lower() == "pass"
                spf_ok = str(row.get("spf_eval") or "").lower() == "pass"
                is_aligned = bool(row.get("aligned", dkim_ok or spf_ok))
                if is_aligned:
                    aligned_msgs += cnt
                if dkim_ok and spf_ok:
                    dual_aligned_msgs += cnt
                hf = str(row.get("header_from") or "").lower()
                unauth_sender = self._isUnauthorizedSender(hf)
                if not is_aligned or unauth_sender:
                    alerts.append(
                        {
                            "domain": dom,
                            "org_name": org,
                            "report_id": str(meta.get("report_id") or ""),
                            "date_ymd": self._epochYmd(end_ep) if end_ep > 0 else "",
                            "source_ip": str(row.get("source_ip") or ""),
                            "header_from": hf,
                            "envelope_from": str(row.get("envelope_from") or ""),
                            "count": cnt,
                            "dkim_eval": str(row.get("dkim_eval") or "fail"),
                            "spf_eval": str(row.get("spf_eval") or "fail"),
                            "disposition": str(row.get("disposition") or "none"),
                            "reason": (
                                "unaligned_spoof"
                                if not is_aligned
                                else "unauthorized_header_from"
                            ),
                        }
                    )

        unaligned_msgs = total_msgs - aligned_msgs
        pass_rate = (aligned_msgs / total_msgs) if total_msgs > 0 else 0.0
        dual_rate = (dual_aligned_msgs / total_msgs) if total_msgs > 0 else 0.0
        verdict = self._classifyVerdict(
            observed_days=len(days_seen),
            total_messages=total_msgs,
            pass_rate=pass_rate,
            unaligned_messages=unaligned_msgs,
            alert_count=len(alerts),
            current_policy=latest_policy,
        )
        return {
            "domain": dom,
            "window_days": self.window_days,
            "reports_count": len(scoped),
            "observed_days": len(days_seen),
            "reporting_orgs": sorted(orgs_seen),
            "current_policy": latest_policy,
            "total_messages": total_msgs,
            "aligned_messages": aligned_msgs,
            "unaligned_messages": unaligned_msgs,
            "pass_rate": round(pass_rate, 6),
            "dual_align_rate": round(dual_rate, 6),
            "alert_count": len(alerts),
            "alerts": alerts,
            "verdict": verdict,
            "checklist": self.dnsChecklist(dom, verdict, latest_policy),
        }

    def auditReports(
        self,
        reports: Sequence[Mapping[str, Any]],
        domains: Optional[Sequence[str]] = None,
        now_epoch: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Group reports by domain and return multi-domain audit summary."""
        grouped: Dict[str, List[Mapping[str, Any]]] = defaultdict(list)
        for rep in reports:
            dom = str((rep.get("policy_published") or {}).get("domain") or "").lower()
            if dom:
                grouped[dom].append(rep)

        target_domains: List[str] = (
            sorted({str(d).strip().lower() for d in domains if str(d or "").strip()})
            if domains
            else sorted(grouped.keys())
        )
        domain_results = {
            dom: self.auditDomain(dom, grouped.get(dom, ()), now_epoch=now_epoch)
            for dom in target_domains
        }
        total_alerts = sum(r["alert_count"] for r in domain_results.values())
        return {
            "window_days": self.window_days,
            "domains_audited": len(domain_results),
            "total_alerts": total_alerts,
            "domains": domain_results,
        }
