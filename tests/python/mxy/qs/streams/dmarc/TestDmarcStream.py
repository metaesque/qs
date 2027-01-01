#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.dmarc.DmarcStream."""

import gzip
import importlib
from pathlib import Path
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths
from mxy.qs.streams import dmarc  # noqa: E402  # DmarcStream


class TestDmarcStream(unittest.TestCase):
    """Verify DmarcStream getRaw, splitRaw Tier-2 events, and cleanRaw rollups."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside a resolved temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _buildXml(
        report_id: str,
        begin_ep: int,
        end_ep: int,
        *,
        spoof: bool = False,
        domain: str = "holst.ca",
    ) -> bytes:
        """Build an RFC 7489 XML report with optional spoofed record row."""
        root = ET.Element("feedback")
        meta = ET.SubElement(root, "report_metadata")
        ET.SubElement(meta, "org_name").text = "google.com"
        ET.SubElement(meta, "email").text = "dmarc@google.com"
        ET.SubElement(meta, "report_id").text = report_id
        dr = ET.SubElement(meta, "date_range")
        ET.SubElement(dr, "begin").text = str(begin_ep)
        ET.SubElement(dr, "end").text = str(end_ep)

        pol = ET.SubElement(root, "policy_published")
        ET.SubElement(pol, "domain").text = domain
        ET.SubElement(pol, "p").text = "none"
        ET.SubElement(pol, "pct").text = "100"

        rec1 = ET.SubElement(root, "record")
        r1 = ET.SubElement(rec1, "row")
        ET.SubElement(r1, "source_ip").text = "209.85.220.41"
        ET.SubElement(r1, "count").text = "8"
        pe1 = ET.SubElement(r1, "policy_evaluated")
        ET.SubElement(pe1, "disposition").text = "none"
        ET.SubElement(pe1, "dkim").text = "pass"
        ET.SubElement(pe1, "spf").text = "pass"
        ids1 = ET.SubElement(rec1, "identifiers")
        ET.SubElement(ids1, "header_from").text = domain

        if spoof:
            rec2 = ET.SubElement(root, "record")
            r2 = ET.SubElement(rec2, "row")
            ET.SubElement(r2, "source_ip").text = "198.51.100.99"
            ET.SubElement(r2, "count").text = "2"
            pe2 = ET.SubElement(r2, "policy_evaluated")
            ET.SubElement(pe2, "disposition").text = "none"
            ET.SubElement(pe2, "dkim").text = "fail"
            ET.SubElement(pe2, "spf").text = "fail"
            ids2 = ET.SubElement(rec2, "identifiers")
            ET.SubElement(ids2, "header_from").text = f"billing@{domain}"
        return ET.tostring(root, encoding="utf-8", xml_declaration=True)

    def test_getRaw(self) -> None:
        """Ingest local .xml.gz fixtures into CAS and Tier-1 shards via getRaw."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            raw_dir = paths.rawDir("dmarc")
            raw_dir.mkdir(parents=True)
            gz = gzip.compress(self._buildXml("r-1", 1798502400, 1798588800))
            (raw_dir / "g1.xml.gz").write_bytes(gz)

            st = dmarc.DmarcStream(paths=paths, account="wade@holst.ca")
            res = st.getRaw()
            self.assertEqual(res["novel"], 1)
            self.assertEqual(res["cas_created"], 1)
            self.assertEqual(res["tier1_stats"]["record_count"], 1)

    def test_splitRaw(self) -> None:
        """Emit dmarc_report and dmarc_spoof_alert QsEvents into .pbl.gz days."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            raw_dir = paths.rawDir("dmarc")
            raw_dir.mkdir(parents=True)
            xml_b = self._buildXml("r-spoof", 1798502400, 1798588800, spoof=True)
            (raw_dir / "spoof.xml").write_bytes(xml_b)

            st = dmarc.DmarcStream(paths=paths, account="wade@holst.ca")
            st.getRaw()
            split_res = st.splitRaw()
            self.assertEqual(split_res["reports_processed"], 1)
            self.assertEqual(split_res["events_written"], 2)
            self.assertEqual(split_res["spoof_alerts"], 1)

            ledger = st.dayLedger("wade@holst.ca")
            dates = ledger.listDates()
            self.assertEqual(len(dates), 1)
            evs = ledger.loadDay(dates[0], as_day_record=False)
            kinds = [e["event_kind"] for e in evs]
            self.assertIn("dmarc_report", kinds)
            self.assertIn("dmarc_spoof_alert", kinds)

    def test_cleanRaw(self) -> None:
        """Return multi-domain readiness rollups via runPipeline includeClean."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            raw_dir = paths.rawDir("dmarc")
            raw_dir.mkdir(parents=True)
            (raw_dir / "r1.xml").write_bytes(
                self._buildXml("r-clean", 1798502400, 1798588800, spoof=True)
            )
            st = dmarc.DmarcStream(paths=paths, account="wade@holst.ca")
            pipe = st.runPipeline(includeClean=True)
            self.assertEqual(pipe["stream"], "dmarc")
            canon = pipe["canonical"]
            self.assertEqual(canon["domains_audited"], 1)
            self.assertEqual(canon["total_alerts"], 1)
            self.assertEqual(canon["domains"]["holst.ca"]["verdict"], "HOLD_COLLECT")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps DmarcStream cleanly."""
        importlib.import_module("mxy.qs.streams.dmarc.DmarcStream")
        self.assertTrue(isinstance(dmarc.DmarcStream, type))


if __name__ == "__main__":
    unittest.main()
