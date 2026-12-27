#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gmail.MimeExtractor."""

import email
import email.encoders
import email.mime.base
import email.mime.multipart
import email.mime.text
import email.policy
import hashlib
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
from mxy.qs.takeout import gmail  # noqa: E402  # MimeExtractor


class TestMimeExtractor(unittest.TestCase):
    """Verify MIME walking, >=4 KB CAS extraction, stubs, and restoration."""

    @staticmethod
    def _buildMultipart(
        plain: str = "Hello team,\nSee attached blueprint.",
        html: str = "<p>Hello <b>team</b></p>",
        big_bytes: bytes = b"PDF-DATA-" * 600,
        small_bytes: bytes = b"TINY-ICON",
    ) -> bytes:
        """Construct a multipart email with text, HTML, >=4KB, and <4KB parts."""
        msg = email.mime.multipart.MIMEMultipart("mixed")
        msg["From"] = "wade@example.com"
        msg["To"] = "alice@example.com"
        msg["Subject"] = "Blueprint review"
        msg["Message-ID"] = "<bp1@example.com>"

        alt = email.mime.multipart.MIMEMultipart("alternative")
        if plain:
            alt.attach(email.mime.text.MIMEText(plain, "plain", "utf-8"))
        if html:
            alt.attach(email.mime.text.MIMEText(html, "html", "utf-8"))
        msg.attach(alt)

        big = email.mime.base.MIMEBase("application", "pdf")
        big.set_payload(big_bytes)
        email.encoders.encode_base64(big)
        big.add_header(
            "Content-Disposition", "attachment", filename="blueprint.pdf"
        )
        msg.attach(big)

        small = email.mime.base.MIMEBase("image", "png")
        small.set_payload(small_bytes)
        email.encoders.encode_base64(small)
        small.add_header(
            "Content-Disposition", "inline", filename="dot.png"
        )
        msg.attach(small)
        return msg.as_bytes()

    def test_isExtractable(self) -> None:
        """Verify isExtractable enforces >=4 KB threshold and text exemption."""
        cls = gmail.MimeExtractor
        inline_txt = email.mime.text.MIMEText("x" * 5000, "plain", "utf-8")
        self.assertFalse(cls.isExtractable(inline_txt, b"x" * 5000))

        att_txt = email.mime.text.MIMEText("x" * 5000, "plain", "utf-8")
        att_txt.add_header("Content-Disposition", "attachment", filename="a.txt")
        self.assertTrue(cls.isExtractable(att_txt, b"x" * 5000))

        bin_part = email.mime.base.MIMEBase("application", "pdf")
        self.assertFalse(cls.isExtractable(bin_part, b"1" * 4095))
        self.assertTrue(cls.isExtractable(bin_part, b"1" * 4096))

    def test_hasCasStub(self) -> None:
        """Verify hasCasStub detects X-WMC-CAS-SHA256 header presence."""
        cls = gmail.MimeExtractor
        part = email.mime.text.MIMEText("stub", "plain", "utf-8")
        self.assertFalse(cls.hasCasStub(part))
        part[cls.HDR_SHA256] = "a" * 64
        self.assertTrue(cls.hasCasStub(part))

    def test_collectParts(self) -> None:
        """Verify collectParts reads inline text and lists attachments read-only."""
        raw = self._buildMultipart()
        res = gmail.MimeExtractor.collectParts(raw)
        self.assertEqual(res["body_source"], "text/plain")
        self.assertTrue("See attached blueprint." in res["text_body"])
        self.assertEqual(len(res["attachments"]), 2)
        self.assertEqual(res["attachments"][0]["filename"], "blueprint.pdf")
        self.assertFalse(res["attachments"][0]["stored_in_cas"])

    def test_extractText(self) -> None:
        """Verify extractText falls back to HtmlConverter when plain is absent."""
        raw = self._buildMultipart(
            plain="",
            html="<h2>Update</h2><p>Visit <b>Hays</b> now.</p>",
        )
        res = gmail.MimeExtractor.extractText(raw)
        self.assertEqual(res["body_source"], "text/html")
        self.assertTrue(res["html_fallback"])
        self.assertTrue("Update" in res["text_body"])
        self.assertTrue("Hays" in res["text_body"])

    def test_extractMessage(self) -> None:
        """Verify extractMessage stubs >=4 KB parts into CasArchiveStore."""
        big_data = b"PDF-DATA-" * 600
        expected_sha = hashlib.sha256(big_data).hexdigest()
        raw = self._buildMultipart(big_bytes=big_data)

        with tempfile.TemporaryDirectory() as tmp:
            cas_root = Path(tmp).resolve() / "cas"
            cas_store = archive.CasArchiveStore(cas_root)
            res = gmail.MimeExtractor.extractMessage(
                raw,
                cas_store=cas_store,
                account="operator@example.com",
                snapshot_id="20261218-120000",
                message_id="<bp1@example.com>",
            )
            self.assertEqual(res["extracted_count"], 1)
            self.assertEqual(res["extracted_bytes"], len(big_data))
            self.assertEqual(res["inline_attachment_count"], 1)
            self.assertLess(len(res["stripped_bytes"]), len(raw))

            blob_p = cas_store.findExistingBlob(expected_sha)
            self.assertIsNotNone(blob_p)
            assert blob_p is not None
            self.assertEqual(blob_p.read_bytes(), big_data)

            parsed = email.message_from_bytes(
                res["stripped_bytes"], policy=email.policy.compat32
            )
            stubs = [
                p for p in parsed.walk() if gmail.MimeExtractor.hasCasStub(p)
            ]
            self.assertEqual(len(stubs), 1)
            self.assertEqual(
                stubs[0][gmail.MimeExtractor.HDR_SHA256], expected_sha
            )
            self.assertEqual(
                stubs[0][gmail.MimeExtractor.HDR_FILENAME], "blueprint.pdf"
            )
            self.assertTrue(
                "application/pdf" in stubs[0][gmail.MimeExtractor.HDR_ORIG_CT]
            )

    def test_extractMessage_dryrun(self) -> None:
        """Verify dry_run computes stubs without writing blobs to CAS."""
        big_data = b"DRY-RUN-BLOB-" * 400
        expected_sha = hashlib.sha256(big_data).hexdigest()
        raw = self._buildMultipart(big_bytes=big_data)

        with tempfile.TemporaryDirectory() as tmp:
            cas_root = Path(tmp).resolve() / "cas"
            cas_store = archive.CasArchiveStore(cas_root)
            res = gmail.MimeExtractor.extractMessage(
                raw, cas_store=cas_store, dry_run=True
            )
            self.assertEqual(res["extracted_count"], 1)
            self.assertIsNone(cas_store.findExistingBlob(expected_sha))

    def test_restoreMessage(self) -> None:
        """Verify restoreMessage rehydrates CAS stubs back to original bytes."""
        big_data = b"REHYDRATE-PAYLOAD-" * 300
        raw = self._buildMultipart(big_bytes=big_data)

        with tempfile.TemporaryDirectory() as tmp:
            cas_root = Path(tmp).resolve() / "cas"
            cas_store = archive.CasArchiveStore(cas_root)
            ext = gmail.MimeExtractor.extractMessage(raw, cas_store=cas_store)
            restored = gmail.MimeExtractor.restoreMessage(
                ext["stripped_bytes"], cas_store=cas_store, strict=True
            )
            self.assertEqual(restored["restored_count"], 1)
            self.assertEqual(restored["restored_bytes_total"], len(big_data))
            self.assertEqual(restored["missing_count"], 0)

            msg = email.message_from_bytes(
                restored["restored_bytes"], policy=email.policy.compat32
            )
            pdfs = [
                p
                for p in msg.walk()
                if p.get_content_type() == "application/pdf"
            ]
            self.assertEqual(len(pdfs), 1)
            self.assertEqual(pdfs[0].get_payload(decode=True), big_data)
            self.assertFalse(gmail.MimeExtractor.hasCasStub(pdfs[0]))

    def test_restoreMessage_missing(self) -> None:
        """Verify restoreMessage reports missing blobs or raises in strict mode."""
        raw = self._buildMultipart(big_bytes=b"MISSING-DATA-" * 400)
        ext = gmail.MimeExtractor.extractMessage(raw, cas_store=None)

        with tempfile.TemporaryDirectory() as tmp:
            empty_cas = archive.CasArchiveStore(Path(tmp).resolve() / "empty")
            res = gmail.MimeExtractor.restoreMessage(
                ext["stripped_bytes"], cas_store=empty_cas, strict=False
            )
            self.assertEqual(res["restored_count"], 0)
            self.assertEqual(res["missing_count"], 1)

            with self.assertRaises(FileNotFoundError):
                gmail.MimeExtractor.restoreMessage(
                    ext["stripped_bytes"], cas_store=empty_cas, strict=True
                )

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps MimeExtractor cleanly."""
        importlib.import_module("mxy.qs.takeout.gmail.MimeExtractor")
        self.assertTrue(isinstance(gmail.MimeExtractor, type))


if __name__ == "__main__":
    unittest.main()
