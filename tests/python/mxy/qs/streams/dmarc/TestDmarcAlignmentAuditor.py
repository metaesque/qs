#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.dmarc.DmarcAlignmentAuditor."""

import importlib
from pathlib import Path
import sys
from typing import Any, Dict, List
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs.streams import dmarc  # noqa: E402  # DmarcAlignmentAuditor


class TestDmarcAlignmentAuditor(unittest.TestCase):
    """Verify spoof alerts, unauthorized header_from, and staged verdicts."""

    BASE_EPOCH: int = 1798070400  # 2026-12-24T00:00:00Z

    @classmethod
    def _mkReport(
        cls,
        day_offset: int,
        *,
        domain: str = "holst.ca",
        policy_p: str = "none",
        count: int = 10,
        dkim_eval: str = "pass",
        spf_eval: str = "pass",
        header_from: str = "",
        source_ip: str = "209.85.220.41",
    ) -> Dict[str, Any]:
        """Construct one normalized parsed DMARC report dict for day_offset."""
        begin_ep = cls.BASE_EPOCH + (day_offset * 86400)
        end_ep = begin_ep + 86400
        aligned = (dkim_eval == "pass") or (spf_eval == "pass")
        return {
            "report_metadata": {
                "org_name": "google.com",
                "report_id": f"rep-d{day_offset}",
                "begin_epoch": begin_ep,
                "end_epoch": end_ep,
            },
            "policy_published": {
                "domain": domain,
                "p": policy_p,
                "pct": 100,
            },
            "records": [
                {
                    "source_ip": source_ip,
                    "count": count,
                    "disposition": "none",
                    "dkim_eval": dkim_eval,
                    "spf_eval": spf_eval,
                    "aligned": aligned,
                    "header_from": header_from or domain,
                    "envelope_from": domain,
                }
            ],
        }

    def test_auditDomain_collect(self) -> None:
        """Hold in HOLD_COLLECT when fewer than 7 days of reports exist."""
        reps = [self._mkReport(d) for d in range(3)]
        aud = dmarc.DmarcAlignmentAuditor(window_days=14)
        res = aud.auditDomain("holst.ca", reps)
        self.assertEqual(res["observed_days"], 3)
        self.assertEqual(res["verdict"], "HOLD_COLLECT")

    def test_auditDomain_quarantine(self) -> None:
        """Advance to READY_QUARANTINE after 7 clean days on p=none."""
        reps = [self._mkReport(d, policy_p="none") for d in range(8)]
        aud = dmarc.DmarcAlignmentAuditor(window_days=14)
        res = aud.auditDomain("holst.ca", reps)
        self.assertEqual(res["observed_days"], 8)
        self.assertEqual(res["pass_rate"], 1.0)
        self.assertEqual(res["verdict"], "READY_QUARANTINE")

    def test_auditDomain_reject(self) -> None:
        """Advance to READY_REJECT after 7 clean days on p=quarantine."""
        reps = [self._mkReport(d, policy_p="quarantine") for d in range(8)]
        aud = dmarc.DmarcAlignmentAuditor(window_days=14)
        res = aud.auditDomain("holst.ca", reps)
        self.assertEqual(res["verdict"], "READY_REJECT")

    def test_auditDomain_enforced(self) -> None:
        """Report ENFORCED_REJECT when p=reject holds clean alignment."""
        reps = [self._mkReport(d, policy_p="reject") for d in range(8)]
        aud = dmarc.DmarcAlignmentAuditor(window_days=14)
        res = aud.auditDomain("holst.ca", reps)
        self.assertEqual(res["verdict"], "ENFORCED_REJECT")

    def test_auditDomain_spoof(self) -> None:
        """Block transition with HOLD_FIX_ALIGNMENT on unaligned spoof rows."""
        reps = [self._mkReport(d, policy_p="none") for d in range(7)]
        reps.append(
            self._mkReport(
                7,
                dkim_eval="fail",
                spf_eval="fail",
                header_from="billing@holst.ca",
                source_ip="198.51.100.77",
                count=3,
            )
        )
        aud = dmarc.DmarcAlignmentAuditor(window_days=14)
        res = aud.auditDomain("holst.ca", reps)
        self.assertEqual(res["verdict"], "HOLD_FIX_ALIGNMENT")
        self.assertEqual(res["alert_count"], 1)
        self.assertEqual(res["alerts"][0]["reason"], "unaligned_spoof")
        self.assertEqual(res["alerts"][0]["source_ip"], "198.51.100.77")

    def test_auditDomain_sender(self) -> None:
        """Flag unauthorized header_from addresses such as admin@holst.ca."""
        reps = [self._mkReport(d, header_from="wade@holst.ca") for d in range(7)]
        reps.append(self._mkReport(7, header_from="admin@holst.ca"))
        aud = dmarc.DmarcAlignmentAuditor(
            window_days=14, allowed_senders=("wade@holst.ca",)
        )
        res = aud.auditDomain("holst.ca", reps)
        self.assertEqual(res["verdict"], "HOLD_FIX_ALIGNMENT")
        self.assertEqual(res["alerts"][0]["reason"], "unauthorized_header_from")

    def test_dnsChecklist(self) -> None:
        """Emit Squarespace DNS, GoDaddy CNAME, and notify subdomain steps."""
        steps = dmarc.DmarcAlignmentAuditor.dnsChecklist(
            "holst.ca", "READY_QUARANTINE", "none"
        )
        joined = "\n".join(steps)
        self.assertTrue("Squarespace DNS" in joined, joined)
        self.assertTrue("secureserver.net" in joined, joined)
        self.assertTrue("notify.holst.ca" in joined, joined)

    def test_auditReports(self) -> None:
        """Group and audit multiple configured domains in one call."""
        reps: List[Dict[str, Any]] = [
            self._mkReport(0, domain="holst.ca"),
            self._mkReport(0, domain="metaxy.org"),
        ]
        aud = dmarc.DmarcAlignmentAuditor(window_days=14)
        out = aud.auditReports(reps, domains=("holst.ca", "metaxy.org"))
        self.assertEqual(out["domains_audited"], 2)
        self.assertIn("holst.ca", out["domains"])
        self.assertIn("metaxy.org", out["domains"])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps DmarcAlignmentAuditor cleanly."""
        importlib.import_module("mxy.qs.streams.dmarc.DmarcAlignmentAuditor")
        self.assertTrue(isinstance(dmarc.DmarcAlignmentAuditor, type))


if __name__ == "__main__":
    unittest.main()
