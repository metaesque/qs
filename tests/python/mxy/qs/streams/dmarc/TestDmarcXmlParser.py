#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.dmarc.DmarcXmlParser."""

import gzip
import importlib
import io
from pathlib import Path
import sys
import tempfile
from typing import Any, Dict, List, Sequence
import unittest
import xml.etree.ElementTree as ET
import zipfile

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs.streams import dmarc  # noqa: E402  # DmarcXmlParser


class TestDmarcXmlParser(unittest.TestCase):
    """Verify RFC 7489 parsing, gz/zip unpacking, bomb caps, and XXE blocks."""

    @staticmethod
    def _sub(parent: ET.Element, tag: str, text: str = "") -> ET.Element:
        """Create a child XML element with optional text content."""
        el = ET.SubElement(parent, tag)
        if text:
            el.text = text
        return el

    @classmethod
    def _buildXml(
        cls,
        *,
        org_name: str = "google.com",
        email: str = "noreply-dmarc-support@google.com",
        report_id: str = "1735600001",
        begin_ep: int = 1798502400,
        end_ep: int = 1798588800,
        domain: str = "holst.ca",
        policy_p: str = "none",
        records: Sequence[Dict[str, Any]] = (),
    ) -> bytes:
        """Synthesize an RFC 7489 DMARC XML payload via ElementTree."""
        root = ET.Element("feedback")
        meta = cls._sub(root, "report_metadata")
        cls._sub(meta, "org_name", org_name)
        cls._sub(meta, "email", email)
        cls._sub(meta, "report_id", report_id)
        dr = cls._sub(meta, "date_range")
        cls._sub(dr, "begin", str(begin_ep))
        cls._sub(dr, "end", str(end_ep))

        pol = cls._sub(root, "policy_published")
        cls._sub(pol, "domain", domain)
        cls._sub(pol, "adkim", "r")
        cls._sub(pol, "aspf", "r")
        cls._sub(pol, "p", policy_p)
        cls._sub(pol, "sp", policy_p)
        cls._sub(pol, "pct", "100")

        for item in records:
            rec = cls._sub(root, "record")
            row = cls._sub(rec, "row")
            cls._sub(row, "source_ip", str(item["source_ip"]))
            cls._sub(row, "count", str(item["count"]))
            pe = cls._sub(row, "policy_evaluated")
            cls._sub(pe, "disposition", str(item.get("disposition", "none")))
            cls._sub(pe, "dkim", str(item.get("dkim", "pass")))
            cls._sub(pe, "spf", str(item.get("spf", "pass")))
            ids = cls._sub(rec, "identifiers")
            cls._sub(ids, "header_from", str(item.get("header_from", domain)))
            if item.get("envelope_from"):
                cls._sub(ids, "envelope_from", str(item["envelope_from"]))
            auth = cls._sub(rec, "auth_results")
            if item.get("dkim_domain"):
                dk = cls._sub(auth, "dkim")
                cls._sub(dk, "domain", str(item["dkim_domain"]))
                cls._sub(dk, "selector", str(item.get("selector", "google")))
                cls._sub(dk, "result", str(item.get("dkim_result", "pass")))
            if item.get("spf_domain"):
                sp = cls._sub(auth, "spf")
                cls._sub(sp, "domain", str(item["spf_domain"]))
                cls._sub(sp, "result", str(item.get("spf_result", "pass")))
        return ET.tostring(root, encoding="utf-8", xml_declaration=True)

    def test_parseXml_google(self) -> None:
        """Parse an aligned Google Workspace RFC 7489 feedback report."""
        xml_bytes = self._buildXml(
            org_name="google.com",
            report_id="goog-2026-12-30",
            domain="holst.ca",
            records=[
                {
                    "source_ip": "209.85.220.41",
                    "count": 14,
                    "dkim": "pass",
                    "spf": "pass",
                    "header_from": "holst.ca",
                    "envelope_from": "holst.ca",
                    "dkim_domain": "holst.ca",
                    "spf_domain": "holst.ca",
                }
            ],
        )
        parser = dmarc.DmarcXmlParser()
        rep = parser.parseXml(xml_bytes, source_name="google!holst.ca.xml")
        self.assertEqual(rep["dedup_key"], "google.com|goog-2026-12-30|holst.ca")
        self.assertEqual(rep["policy_published"]["p"], "none")
        self.assertEqual(rep["summary"]["total_messages"], 14)
        self.assertEqual(rep["summary"]["aligned_messages"], 14)
        self.assertEqual(rep["summary"]["unaligned_records"], 0)
        self.assertEqual(rep["records"][0]["dkim_results"][0]["selector"], "google")

    def test_parseXml_spoof(self) -> None:
        """Detect unaligned spoofed source IP and unauthorized header_from."""
        xml_bytes = self._buildXml(
            org_name="enterprise.protection.outlook.com",
            report_id="m365-spoof-01",
            domain="holst.ca",
            records=[
                {
                    "source_ip": "198.51.100.77",
                    "count": 5,
                    "disposition": "none",
                    "dkim": "fail",
                    "spf": "fail",
                    "header_from": "billing@holst.ca",
                    "envelope_from": "evil.example",
                    "spf_domain": "evil.example",
                    "spf_result": "softfail",
                }
            ],
        )
        rep = dmarc.DmarcXmlParser().parseXml(xml_bytes)
        self.assertEqual(rep["summary"]["unaligned_messages"], 5)
        self.assertEqual(rep["summary"]["unaligned_records"], 1)
        self.assertFalse(rep["records"][0]["aligned"])
        self.assertEqual(rep["records"][0]["header_from"], "billing@holst.ca")

    def test_parseXml_xxe(self) -> None:
        """Reject XML containing DOCTYPE or ENTITY declarations."""
        unsafe = (
            b'<?xml version="1.0"?>'
            b'<!DOCTYPE feedback [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            b"<feedback/>"
        )
        with self.assertRaises(ValueError):
            dmarc.DmarcXmlParser().parseXml(unsafe, source_name="xxe.xml")

    def test_parseXml_oversize(self) -> None:
        """Reject uncompressed XML exceeding configured max_bytes limit."""
        xml_bytes = self._buildXml(records=[{"source_ip": "203.0.113.1", "count": 1}])
        parser = dmarc.DmarcXmlParser(max_bytes=128)
        with self.assertRaises(ValueError):
            parser.parseXml(xml_bytes, source_name="big.xml")

    def test_parseBytes_gzip(self) -> None:
        """Decompress and parse a .xml.gz report from Google."""
        xml_bytes = self._buildXml(
            org_name="google.com",
            report_id="gz-01",
            records=[{"source_ip": "209.85.220.69", "count": 3}],
        )
        gz_bytes = gzip.compress(xml_bytes)
        reps = dmarc.DmarcXmlParser().parseBytes(gz_bytes, filename="g!holst.ca.xml.gz")
        self.assertEqual(len(reps), 1)
        self.assertEqual(reps[0]["report_metadata"]["report_id"], "gz-01")
        self.assertEqual(reps[0]["summary"]["total_messages"], 3)

    def test_parseBytes_zip(self) -> None:
        """Extract and parse a Microsoft 365 .zip DMARC aggregate archive."""
        xml_bytes = self._buildXml(
            org_name="enterprise.protection.outlook.com",
            report_id="m365-zip-01",
            domain="metaxy.org",
            records=[{"source_ip": "40.107.1.10", "count": 7}],
        )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("outlook!metaxy.org.xml", xml_bytes)
        reps = dmarc.DmarcXmlParser().parseBytes(buf.getvalue(), filename="m365.zip")
        self.assertEqual(len(reps), 1)
        self.assertEqual(reps[0]["policy_published"]["domain"], "metaxy.org")
        self.assertEqual(reps[0]["summary"]["total_messages"], 7)

    def test_parseBytes_gzbomb(self) -> None:
        """Reject a high-ratio gzip payload exceeding max_bytes cap."""
        gz_bomb = gzip.compress(b"A" * 4096)
        parser = dmarc.DmarcXmlParser(max_bytes=512)
        with self.assertRaises(ValueError):
            parser.parseBytes(gz_bomb, filename="bomb.xml.gz")

    def test_parseBytes_zipbomb(self) -> None:
        """Reject a zip archive whose entry exceeds max_bytes cap."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("huge.xml", b"B" * 4096)
        parser = dmarc.DmarcXmlParser(max_bytes=512)
        with self.assertRaises(ValueError):
            parser.parseBytes(buf.getvalue(), filename="bomb.zip")

    def test_parseFile_yahoo(self) -> None:
        """Parse an offline Yahoo .xml file from a resolved temp directory."""
        xml_bytes = self._buildXml(
            org_name="Yahoo",
            report_id="yahoo-2026-12-31",
            domain="holst.ca",
            records=[{"source_ip": "209.85.220.41", "count": 4}],
        )
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp).resolve() / "yahoo!holst.ca.xml"
            fp.write_bytes(xml_bytes)
            reps = dmarc.DmarcXmlParser().parseFile(fp)
            self.assertEqual(len(reps), 1)
            self.assertEqual(reps[0]["report_metadata"]["org_name"], "Yahoo")
            self.assertEqual(reps[0]["summary"]["aligned_messages"], 4)

    def test_dedupKey(self) -> None:
        """Normalize org_name and domain case while preserving report_id."""
        key = dmarc.DmarcXmlParser.dedupKey(" Google.COM ", "R-123", " HOLST.CA ")
        self.assertEqual(key, "google.com|R-123|holst.ca")
        with self.assertRaises(ValueError):
            dmarc.DmarcXmlParser.dedupKey("", "R-123", "holst.ca")

    def test_isSupportedName(self) -> None:
        """Match .xml, .xml.gz, .gz, and .zip case-insensitively."""
        check = dmarc.DmarcXmlParser.isSupportedName
        self.assertTrue(check("google!holst.ca.XML.GZ"))
        self.assertTrue(check("outlook.zip"))
        self.assertTrue(check("yahoo.xml"))
        self.assertFalse(check("notes.txt"))

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps DmarcXmlParser cleanly."""
        importlib.import_module("mxy.qs.streams.dmarc.DmarcXmlParser")
        self.assertTrue(isinstance(dmarc.DmarcXmlParser, type))


if __name__ == "__main__":
    unittest.main()
