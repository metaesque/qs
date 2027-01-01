#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.dmarc.DmarcCli and StreamRegistry wiring."""

import contextlib
import gzip
import importlib
import io
import json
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
from mxy.qs import cli  # noqa: E402  # QsCli, StreamRegistry
from mxy.qs.streams import dmarc  # noqa: E402  # DmarcCli


class TestDmarcCli(unittest.TestCase):
    """Verify DmarcCli ingest/audit/stats, <=80-col tables, and QsCli wiring."""

    BASE_EPOCH: int = 1798070400  # 2026-12-24T00:00:00Z

    @staticmethod
    def _makeRoot(tmp: str) -> Path:
        """Create isolated projects_root with standard qs subdirectories."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return root

    @classmethod
    def _writeFixture(
        cls,
        target_dir: Path,
        day_offset: int,
        *,
        domain: str = "holst.ca",
        spoof: bool = False,
    ) -> Path:
        """Write one gzipped RFC 7489 DMARC XML fixture into target_dir."""
        begin_ep = cls.BASE_EPOCH + (day_offset * 86400)
        end_ep = begin_ep + 86400
        root = ET.Element("feedback")
        meta = ET.SubElement(root, "report_metadata")
        ET.SubElement(meta, "org_name").text = "google.com"
        ET.SubElement(meta, "email").text = "dmarc@google.com"
        ET.SubElement(meta, "report_id").text = f"cli-rep-{domain}-{day_offset}"
        dr = ET.SubElement(meta, "date_range")
        ET.SubElement(dr, "begin").text = str(begin_ep)
        ET.SubElement(dr, "end").text = str(end_ep)
        pol = ET.SubElement(root, "policy_published")
        ET.SubElement(pol, "domain").text = domain
        ET.SubElement(pol, "p").text = "none"
        ET.SubElement(pol, "pct").text = "100"

        rec = ET.SubElement(root, "record")
        row = ET.SubElement(rec, "row")
        ET.SubElement(row, "source_ip").text = (
            "198.51.100.77" if spoof else "209.85.220.41"
        )
        ET.SubElement(row, "count").text = "4"
        pe = ET.SubElement(row, "policy_evaluated")
        ET.SubElement(pe, "disposition").text = "none"
        ET.SubElement(pe, "dkim").text = "fail" if spoof else "pass"
        ET.SubElement(pe, "spf").text = "fail" if spoof else "pass"
        ids = ET.SubElement(rec, "identifiers")
        ET.SubElement(ids, "header_from").text = (
            f"billing@{domain}" if spoof else domain
        )

        xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        fp = target_dir / f"g_{domain}_{day_offset}.xml.gz"
        fp.write_bytes(gzip.compress(xml_bytes))
        return fp

    def test_configureParser(self) -> None:
        """Auto-discover DmarcStream and DmarcCli inside StreamRegistry."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = qs.Paths(projectsRoot=self._makeRoot(tmp), environ={})
            reg = cli.StreamRegistry(paths=paths)
            entry = reg.require("dmarc")
            self.assertEqual(entry["class_name"], "DmarcStream")
            self.assertEqual(entry["cli_name"], "DmarcCli")
            self.assertIn("dmarc", reg.allCliMap())

    def test_runCli_ingest(self) -> None:
        """Run dmarc ingest via QsCli.main in JSON and <=80-col text modes."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            raw_dir = root / "qs" / "data" / "raw" / "dmarc"
            raw_dir.mkdir(parents=True)
            self._writeFixture(raw_dir, 0, domain="holst.ca", spoof=True)

            buf_txt = io.StringIO()
            with contextlib.redirect_stdout(buf_txt):
                rc = cli.QsCli.main(
                    ["--projects-root", str(root), "dmarc", "ingest"]
                )
            self.assertEqual(rc, 0)
            out = buf_txt.getvalue()
            self.assertTrue("[DMARC INGEST]" in out, out[:160])
            self.assertFalse("`" in out)
            for line in out.splitlines():
                self.assertLessEqual(len(line), 80, line)

            buf_json = io.StringIO()
            with contextlib.redirect_stdout(buf_json):
                rc_j = cli.QsCli.main(
                    ["--projects-root", str(root), "dmarc", "stats", "--json"]
                )
            self.assertEqual(rc_j, 0)
            stats_obj = json.loads(buf_json.getvalue())
            self.assertEqual(stats_obj["tier1"]["record_count"], 1)
            self.assertEqual(stats_obj["domains"], ["holst.ca"])

    def test_runCli_audit(self) -> None:
        """Run dmarc audit rendering spoof alerts, verdict, and DNS checklist."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            src_dir = Path(tmp).resolve() / "incoming"
            src_dir.mkdir()
            for day in range(7):
                self._writeFixture(src_dir, day, domain="holst.ca", spoof=False)
            self._writeFixture(src_dir, 7, domain="holst.ca", spoof=True)

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.QsCli.main(
                    [
                        "--projects-root",
                        str(root),
                        "dmarc",
                        "audit",
                        "--source",
                        str(src_dir),
                        "--days",
                        "14",
                    ]
                )
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertTrue("[DMARC AUDIT]" in out, out[:160])
            self.assertTrue("HOLD_FIX_ALIGNMENT" in out, out)
            self.assertTrue("198.51.100.77" in out, out)
            self.assertTrue("Squarespace DNS" in out, out)
            self.assertTrue("notify.holst.ca" in out, out)
            self.assertFalse("`" in out)
            for line in out.splitlines():
                self.assertLessEqual(len(line), 80, line)

    def test_formatAudit_empty(self) -> None:
        """Render clean empty-state table when no DMARC reports exist."""
        out = dmarc.DmarcCli.formatAudit({"window_days": 14, "domains": {}})
        self.assertTrue("No DMARC reports ingested yet" in out, out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatIngest_imap(self) -> None:
        """Render <=80-column IMAP read-only telemetry row in formatIngest."""
        out = dmarc.DmarcCli.formatIngest(
            {
                "raw": {
                    "account": "wade@holst.ca",
                    "dry_run": False,
                    "novel": 2,
                    "deduplicated": 1,
                    "parse_errors": 0,
                    "cas_created": 2,
                    "cas_deduplicated": 1,
                    "local": {
                        "files_discovered": 0,
                        "files_scanned": 0,
                        "files_skipped": 0,
                    },
                    "imap": {
                        "imap_messages_fetched": 3,
                        "imap_mailbox": "[Gmail]/All Mail",
                    },
                },
                "intermediary": {
                    "account": "wade@holst.ca",
                    "days_written": 2,
                    "events_written": 3,
                    "spoof_alerts": 1,
                    "outputs": [],
                },
            }
        )
        self.assertTrue("IMAP Read-Only" in out, out)
        self.assertTrue("msgs=3" in out, out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps DmarcCli cleanly."""
        importlib.import_module("mxy.qs.streams.dmarc.DmarcCli")
        self.assertTrue(isinstance(dmarc.DmarcCli, type))


if __name__ == "__main__":
    unittest.main()
