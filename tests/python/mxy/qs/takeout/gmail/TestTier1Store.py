#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gmail.Tier1Store."""

import base64
import email
import email.encoders
import email.mime.base
import email.mime.multipart
import email.mime.text
import email.policy
import importlib
from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.core import archive  # noqa: E402  # CasArchiveStore
from mxy.qs.takeout import gmail  # noqa: E402  # MboxStreamer, Tier1Store


class TestTier1Store(unittest.TestCase):
    """Verify Tier-1 Gmail pack-shard compaction, parity gates, and rebuilds."""

    @staticmethod
    def _sampleMboxBytes(pdf_bytes: bytes = b"PDF-SPEC-" * 600) -> bytes:
        """Build a 2-message + 1-spam mboxrd fixture with a >=4 KB attachment."""
        m1 = email.mime.multipart.MIMEMultipart(
            "mixed", boundary="==WMC_TEST_BOUNDARY_001=="
        )
        m1["X-GM-THRID"] = "10001"
        m1["X-GM-LABELS"] = "Inbox,Work"
        m1["Date"] = "Fri, 18 Dec 2026 12:00:00 +0000"
        m1["From"] = "alice@example.com"
        m1["To"] = "operator@example.com"
        m1["Subject"] = "Site spec"
        m1["Message-ID"] = "<m1@example.com>"
        m1.attach(
            email.mime.text.MIMEText(
                "Please review.\n\nOn Thu Bob wrote:\n> Old footer.\n",
                "plain",
                "utf-8",
            )
        )
        att = email.mime.base.MIMEBase("application", "pdf")
        att.set_payload(pdf_bytes)
        email.encoders.encode_base64(att)
        att.add_header("Content-Disposition", "attachment", filename="spec.pdf")
        m1.attach(att)

        spam = (
            b"X-GM-THRID: 10002\n"
            b"X-GM-LABELS: \"[Gmail]/Spam\"\n"
            b"Date: Fri, 18 Dec 2026 12:05:00 +0000\n"
            b"From: spam@bad.example\n"
            b"Subject: Junk\n"
            b"Message-ID: <spam1@bad.example>\n\n"
            b"Spam text.\n"
        )
        m2 = (
            b"X-GM-THRID: 10001\n"
            b"X-GM-LABELS: \"[Gmail]/Sent Mail\"\n"
            b"Date: Fri, 18 Dec 2026 13:00:00 +0000\n"
            b"From: operator@example.com\n"
            b"To: alice@example.com\n"
            b"Subject: Re: Site spec\n"
            b"Message-ID: <m2@example.com>\n"
            b"In-Reply-To: <m1@example.com>\n\n"
            b"Looks solid.\n"
        )
        return (
            gmail.MboxStreamer.formatRecord(
                m1.as_bytes(), "From 1@xxx Fri Dec 18 12:00:00 +0000 2026"
            )
            + gmail.MboxStreamer.formatRecord(
                spam, "From 2@xxx Fri Dec 18 12:05:00 +0000 2026"
            )
            + gmail.MboxStreamer.formatRecord(
                m2, "From 3@xxx Fri Dec 18 13:00:00 +0000 2026"
            )
        )

    def test_manifestPathFor(self) -> None:
        """Verify manifestPathFor places {stem}.manifest.json.gz beside mbox."""
        p = Path("/tmp/Takeout/Mail/All mail Including Spam and Trash.mbox")
        got = gmail.Tier1Store.manifestPathFor(p)
        self.assertEqual(
            got.name, "All mail Including Spam and Trash.manifest.json.gz"
        )

    def test_unitSha256(self) -> None:
        """Verify unitSha256 recomputes SHA-256 over stripped_rfc822_b64."""
        raw = b"From: a@b.com\n\nBody\n"
        unit = {"stripped_rfc822_b64": base64.b64encode(raw).decode("ascii")}
        self.assertEqual(len(gmail.Tier1Store.unitSha256(unit)), 64)
        self.assertEqual(gmail.Tier1Store.unitSha256({}), "")

    def test_compactMbox(self) -> None:
        """Verify compactMbox packs units, extracts CAS, verifies, and unlinks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cas_store = archive.CasArchiveStore(root / "cas")
            t1 = gmail.Tier1Store(root / "stream_cas", cas_store=cas_store)
            mbox_p = root / "Takeout" / "Mail" / "AllMail.mbox"
            mbox_p.parent.mkdir(parents=True, exist_ok=True)
            mbox_p.write_bytes(self._sampleMboxBytes())

            res = t1.compactMbox(
                mbox_p,
                account="operator@example.com",
                snapshot_id="20261218-120000",
                remove_original=True,
            )
            self.assertEqual(res["scanned_count"], 3)
            self.assertEqual(res["skipped_labels_count"], 1)
            self.assertEqual(res["stored_count"], 2)
            self.assertEqual(res["novel_count"], 2)
            self.assertEqual(res["dedup_count"], 0)
            self.assertEqual(res["attachments_extracted"], 1)
            self.assertGreater(res["footer_stripped_bytes"], 10)
            self.assertTrue(res["parity_ok"])
            self.assertTrue(res["deleted_raw_monolith"])
            self.assertFalse(mbox_p.exists())
            self.assertTrue(Path(res["manifest_path"]).is_file())

            # Second snapshot deduplicates 100% into existing pack shards.
            mbox2 = root / "Takeout2" / "Mail" / "AllMail.mbox"
            mbox2.parent.mkdir(parents=True, exist_ok=True)
            mbox2.write_bytes(self._sampleMboxBytes())
            res2 = t1.compactMbox(
                mbox2,
                account="operator@example.com",
                snapshot_id="20261219-120000",
                remove_original=False,
            )
            self.assertEqual(res2["novel_count"], 0)
            self.assertEqual(res2["dedup_count"], 2)
            self.assertFalse(res2["deleted_raw_monolith"])
            self.assertTrue(mbox2.is_file())

    def test_compactMbox_dryrun(self) -> None:
        """Verify dry_run leaves raw .mbox untouched and writes zero shards."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = gmail.Tier1Store(root / "stream_cas")
            mbox_p = root / "AllMail.mbox"
            mbox_p.write_bytes(self._sampleMboxBytes())

            res = t1.compactMbox(mbox_p, dry_run=True, remove_original=True)
            self.assertEqual(res["stored_count"], 2)
            self.assertEqual(res["novel_count"], 2)
            self.assertFalse(res["deleted_raw_monolith"])
            self.assertTrue(mbox_p.is_file())
            self.assertFalse(Path(res["manifest_path"]).exists())
            self.assertEqual(t1.stats()["pack_records"], 0)

    def test_verifyParity(self) -> None:
        """Verify verifyParity succeeds on intact units and fails on tamper."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = gmail.Tier1Store(root / "stream_cas")
            mbox_p = root / "AllMail.mbox"
            mbox_p.write_bytes(self._sampleMboxBytes())
            res = t1.compactMbox(mbox_p, remove_original=False)
            m_path = Path(res["manifest_path"])

            ok = t1.verifyParity(m_path, expected_count=2)
            self.assertTrue(ok["ok"])
            self.assertEqual(ok["verified_count"], 2)

            units = list(t1.iterManifest(m_path))
            tampered_dir = root / "tampered_cas"
            t1_bad = gmail.Tier1Store(tampered_dir)
            bad_unit = dict(units[0])
            bad_unit["stripped_rfc822_b64"] = base64.b64encode(
                b"tampered"
            ).decode("ascii")
            t1_bad.unit_store.putUnit(bad_unit["content_sha256"], bad_unit)
            t1_bad.unit_store.putUnit(units[1]["content_sha256"], units[1])
            fail = t1_bad.verifyParity(m_path, expected_count=2)
            self.assertFalse(fail["ok"])
            self.assertEqual(len(fail["digest_mismatches"]), 1)

    def test_iterManifest(self) -> None:
        """Verify iterManifest yields per-email units in exact mbox order."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = gmail.Tier1Store(root / "stream_cas")
            mbox_p = root / "AllMail.mbox"
            mbox_p.write_bytes(self._sampleMboxBytes())
            res = t1.compactMbox(mbox_p, remove_original=False)
            units = list(t1.iterManifest(res["manifest_path"]))
            self.assertEqual(
                [u["message_id"] for u in units],
                ["<m1@example.com>", "<m2@example.com>"],
            )
            self.assertEqual(units[0]["stripped_body"], "Please review.")

    def test_reconstructMbox(self) -> None:
        """Verify reconstructMbox rebuilds mboxrd and rehydrates CAS blobs."""
        pdf_bytes = b"PDF-REBUILD-CHECK-" * 300
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cas_store = archive.CasArchiveStore(root / "cas")
            t1 = gmail.Tier1Store(root / "stream_cas", cas_store=cas_store)
            mbox_p = root / "AllMail.mbox"
            mbox_p.write_bytes(self._sampleMboxBytes(pdf_bytes=pdf_bytes))
            comp = t1.compactMbox(mbox_p, remove_original=True)
            m_path = Path(comp["manifest_path"])

            ver = t1.reconstructMbox(m_path, verify_only=True)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["message_count"], 2)

            out_p = root / "rebuilt.mbox"
            reb = t1.reconstructMbox(
                m_path,
                output_path=out_p,
                rehydrate_cas=True,
                strict_cas=True,
            )
            self.assertTrue(reb["ok"])
            self.assertEqual(reb["cas_restored_count"], 1)
            re_parsed = list(gmail.MboxStreamer.iterFile(out_p))
            self.assertEqual(len(re_parsed), 2)
            msg0 = email.message_from_bytes(
                re_parsed[0]["raw_bytes"], policy=email.policy.compat32
            )
            pdfs = [
                p
                for p in msg0.walk()
                if p.get_content_type() == "application/pdf"
            ]
            self.assertEqual(len(pdfs), 1)
            self.assertEqual(pdfs[0].get_payload(decode=True), pdf_bytes)

    def test_stats(self) -> None:
        """Verify stats reports pack-shard counts and UTC-Month shards."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = gmail.Tier1Store(root / "stream_cas")
            mbox_p = root / "AllMail.mbox"
            mbox_p.write_bytes(self._sampleMboxBytes())
            t1.compactMbox(mbox_p, remove_original=False)
            st = t1.stats()
            self.assertEqual(st["pack_records"], 2)
            self.assertEqual(st["pack_shards"], 1)

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps Tier1Store cleanly."""
        importlib.import_module("mxy.qs.takeout.gmail.Tier1Store")
        self.assertTrue(isinstance(gmail.Tier1Store, type))


if __name__ == "__main__":
    unittest.main()
