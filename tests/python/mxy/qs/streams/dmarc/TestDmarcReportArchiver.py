#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.dmarc.DmarcReportArchiver."""

from email.message import EmailMessage
import gzip
import importlib
import io
import mailbox
from pathlib import Path
import sys
import tempfile
from typing import Any, List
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

from mxy.core import archive  # noqa: E402  # CasArchiveStore
from mxy.qs.streams import dmarc  # noqa: E402  # DmarcReportArchiver


class _FakeImapClient:
    """Offline IMAP client stub yielding raw RFC 822 DMARC messages."""

    def __init__(self, raw_messages: List[bytes]) -> None:
        """Store synthetic raw RFC 822 message byte payloads."""
        self._msgs = list(raw_messages)

    def fetchDmarcMessages(self) -> List[bytes]:
        """Return stored synthetic RFC 822 message bytes."""
        return list(self._msgs)

class _FakeRawImapConn:
    """In-memory IMAP4_SSL connection stub verifying readonly BODY.PEEK[]."""

    def __init__(self, messages_by_uid: dict) -> None:
        """Store raw RFC 822 bytes keyed by UID string."""
        self.messages = dict(messages_by_uid)
        self.selects: List[tuple] = []
        self.queries: List[str] = []
        self.fetch_specs: List[str] = []
        self.logged_out: bool = False

    def select(self, mailbox: str, readonly: bool = True) -> tuple:
        """Record mailbox selection and readonly flag."""
        self.selects.append((mailbox, readonly))
        return "OK", [b"1"]

    def uid(self, command: str, *args: Any) -> tuple:
        """Serve X-GM-RAW SEARCH and BODY.PEEK[] FETCH strictly read-only."""
        cmd = command.upper()
        if cmd == "SEARCH":
            self.queries.append(str(args[-1]))
            joined = " ".join(sorted(self.messages.keys())).encode("ascii")
            return "OK", [joined]
        if cmd == "FETCH":
            self.fetch_specs.append(str(args[1]))
            raw_u = args[0]
            uid_csv = (
                raw_u.decode("ascii")
                if isinstance(raw_u, (bytes, bytearray))
                else str(raw_u)
            )
            rows = []
            for uid_s in uid_csv.split(","):
                body = self.messages.get(uid_s)
                if body is None:
                    continue
                meta = f"1 (UID {uid_s} BODY[] {{{len(body)}}})".encode("ascii")
                rows.append((meta, body))
            return "OK", rows
        return "NO", []

    def logout(self) -> tuple:
        """Record IMAP logout."""
        self.logged_out = True
        return "BYE", [b"ok"]


class TestDmarcReportArchiver(unittest.TestCase):
    """Verify CAS dedup, Tier-1 sharding, .eml/.mbox extraction, and IMAP seam."""

    @staticmethod
    def _buildXml(
        org_name: str = "google.com",
        report_id: str = "rep-001",
        domain: str = "holst.ca",
        count: int = 10,
    ) -> bytes:
        """Build a minimal RFC 7489 XML report payload."""
        root = ET.Element("feedback")
        meta = ET.SubElement(root, "report_metadata")
        ET.SubElement(meta, "org_name").text = org_name
        ET.SubElement(meta, "email").text = "dmarc@example.org"
        ET.SubElement(meta, "report_id").text = report_id
        dr = ET.SubElement(meta, "date_range")
        ET.SubElement(dr, "begin").text = "1798502400"
        ET.SubElement(dr, "end").text = "1798588800"
        pol = ET.SubElement(root, "policy_published")
        ET.SubElement(pol, "domain").text = domain
        ET.SubElement(pol, "p").text = "none"
        ET.SubElement(pol, "pct").text = "100"
        rec = ET.SubElement(root, "record")
        row = ET.SubElement(rec, "row")
        ET.SubElement(row, "source_ip").text = "209.85.220.41"
        ET.SubElement(row, "count").text = str(count)
        pe = ET.SubElement(row, "policy_evaluated")
        ET.SubElement(pe, "disposition").text = "none"
        ET.SubElement(pe, "dkim").text = "pass"
        ET.SubElement(pe, "spf").text = "pass"
        ids = ET.SubElement(rec, "identifiers")
        ET.SubElement(ids, "header_from").text = domain
        return ET.tostring(root, encoding="utf-8", xml_declaration=True)

    @staticmethod
    def _buildEml(filename: str, payload: bytes, maintype: str, subtype: str) -> bytes:
        """Build an RFC 822 email carrying one DMARC report attachment."""
        msg = EmailMessage()
        msg["From"] = "noreply-dmarc@google.com"
        msg["To"] = "wade@holst.ca"
        msg["Subject"] = "Report domain: holst.ca"
        msg.set_content("DMARC aggregate report attached.")
        msg.add_attachment(
            payload, maintype=maintype, subtype=subtype, filename=filename
        )
        return msg.as_bytes()

    @staticmethod
    def _makeArchiver(root: Path, domains: Any = None) -> dmarc.DmarcReportArchiver:
        """Construct an isolated DmarcReportArchiver backed by temp CAS dirs."""
        cas = archive.CasArchiveStore(archive_root=root / "cas", projects_root=root)
        return dmarc.DmarcReportArchiver(
            root / "stream_cas" / "dmarc",
            cas_store=cas,
            domains=domains,
            account="wade@holst.ca",
            clock_fn=lambda: "2027-01-01T00:00:00Z",
        )

    def test_ingestSources_dedup(self) -> None:
        """Ingest .xml.gz and .zip once and deduplicate 0 new CAS blobs on repeat."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            raw_dir = root / "raw"
            raw_dir.mkdir()
            gz_bytes = gzip.compress(self._buildXml("google.com", "r1", "holst.ca"))
            (raw_dir / "g1.xml.gz").write_bytes(gz_bytes)
            (raw_dir / "g1_copy.xml.gz").write_bytes(gz_bytes)

            zbuf = io.BytesIO()
            with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("m365.xml", self._buildXml("outlook.com", "r2", "metaxy.org"))
            (raw_dir / "m365.zip").write_bytes(zbuf.getvalue())

            arch = self._makeArchiver(root)
            r1 = arch.ingestSources([raw_dir])
            self.assertEqual(r1["novel"], 2)
            self.assertEqual(r1["deduplicated"], 1)
            self.assertEqual(r1["cas_created"], 2)
            self.assertEqual(r1["cas_deduplicated"], 1)

            r2 = arch.ingestSources([raw_dir])
            self.assertEqual(r2["files_skipped"], 3)
            self.assertEqual(r2["novel"], 0)
            self.assertEqual(r2["cas_created"], 0)

            r3 = arch.ingestSources([raw_dir], force_rescan=True)
            self.assertEqual(r3["novel"], 0)
            self.assertEqual(r3["cas_created"], 0)
            self.assertEqual(len(arch.loadReports()), 2)

    def test_ingestSources_eml(self) -> None:
        """Extract DMARC attachments from .eml and .mbox files cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            raw_dir = root / "mail_raw"
            raw_dir.mkdir()
            gz1 = gzip.compress(self._buildXml("google.com", "eml-1", "holst.ca"))
            eml_bytes = self._buildEml("g.xml.gz", gz1, "application", "gzip")
            (raw_dir / "report.eml").write_bytes(eml_bytes)

            gz2 = gzip.compress(self._buildXml("yahoo.com", "mbox-1", "holst.ca"))
            mbox_path = raw_dir / "dmarc.mbox"
            mb = mailbox.mbox(str(mbox_path))
            mb.add(self._buildEml("y.xml.gz", gz2, "application", "gzip"))
            mb.flush()
            mb.close()

            arch = self._makeArchiver(root)
            res = arch.ingestSources([raw_dir])
            self.assertEqual(res["novel"], 2)
            self.assertEqual(res["cas_created"], 2)
            self.assertEqual(len(arch.loadReports(domain="holst.ca")), 2)

    def test_ingestPayloads_domain(self) -> None:
        """Filter out reports whose policy_published.domain is not monitored."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            arch = self._makeArchiver(root, domains=("holst.ca",))
            p1 = ("a.xml", self._buildXml("google.com", "d1", "holst.ca"))
            p2 = ("b.xml", self._buildXml("google.com", "d2", "other.example"))
            res = arch.ingestPayloads([p1, p2])
            self.assertEqual(res["novel"], 1)
            self.assertEqual(res["filtered_domain"], 1)
            self.assertEqual(len(arch.loadReports()), 1)

    def test_ingestPayloads_dryrun(self) -> None:
        """Preview novel and CAS counts on dry_run without persisting blobs."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            arch = self._makeArchiver(root)
            xml_b = self._buildXml("google.com", "dry-1", "holst.ca")
            res = arch.ingestPayloads([("dry.xml", xml_b)], dry_run=True)
            self.assertEqual(res["novel"], 1)
            self.assertEqual(res["cas_created"], 1)
            self.assertEqual(arch.loadReports(), [])

    def test_ingestImap(self) -> None:
        """Ingest DMARC attachments through an injected offline IMAP client."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            arch = self._makeArchiver(root)
            gz_b = gzip.compress(self._buildXml("google.com", "imap-1", "holst.ca"))
            eml_b = self._buildEml("imap.xml.gz", gz_b, "application", "gzip")
            stub = _FakeImapClient([eml_b])
            res = arch.ingestImap(imap_client=stub, imap_account="wade@holst.ca")
            self.assertEqual(res["novel"], 1)
            self.assertEqual(res["cas_created"], 1)

            res_again = arch.ingestImap(imap_client=stub, imap_account="wade@holst.ca")
            self.assertEqual(res_again["novel"], 0)
            self.assertEqual(res_again["cas_created"], 0)

    def test_ingestImap_live(self) -> None:
        """Fetch DMARC reports read-only via 0600 AccountConfig and ImapClient."""
        import json
        import os

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cred_p = root / ".config" / "mxy" / "mail_credentials.json"
            cred_p.parent.mkdir(parents=True)
            cred_p.write_text(
                json.dumps(
                    {
                        "default_account": "holst",
                        "accounts": {
                            "holst": {
                                "email": "wade@holst.ca",
                                "password": "app-pw-test",
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            os.chmod(cred_p, 0o600)

            gz_b = gzip.compress(self._buildXml("google.com", "live-1", "holst.ca"))
            eml_b = self._buildEml("live.xml.gz", gz_b, "application", "gzip")
            conn = _FakeRawImapConn({"201": eml_b})
            arch = self._makeArchiver(root, domains=("holst.ca",))
            res = arch.ingestImap(
                imap_account="wade@holst.ca",
                imap_days=14,
                imap_factory=lambda: conn,
                home_dir=root,
                environ={},
            )
            self.assertEqual(res["novel"], 1)
            self.assertEqual(res["cas_created"], 1)
            self.assertEqual(res["imap_messages_fetched"], 1)
            self.assertEqual(res["imap_mailbox"], "[Gmail]/All Mail")
            self.assertEqual(conn.selects, [('"[Gmail]/All Mail"', True)])
            self.assertTrue(all("BODY.PEEK[]" in s for s in conn.fetch_specs))
            self.assertTrue(conn.logged_out)

            conn2 = _FakeRawImapConn({"201": eml_b})
            res2 = arch.ingestImap(
                imap_account="holst",
                imap_factory=lambda: conn2,
                home_dir=root,
                environ={},
            )
            self.assertEqual(res2["novel"], 0)
            self.assertEqual(res2["cas_created"], 0)
            self.assertTrue(conn2.logged_out)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps DmarcReportArchiver cleanly."""
        importlib.import_module("mxy.qs.streams.dmarc.DmarcReportArchiver")
        self.assertTrue(isinstance(dmarc.DmarcReportArchiver, type))


if __name__ == "__main__":
    unittest.main()
