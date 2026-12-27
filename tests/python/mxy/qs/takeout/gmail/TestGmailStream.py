#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gmail.GmailStream."""

import email.encoders
import email.mime.base
import email.mime.multipart
import email.mime.text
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

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import proto  # noqa: E402  # EventFrameStore
from mxy.qs.takeout import gmail  # noqa: E402  # GmailStream, MboxStreamer


class TestGmailStream(unittest.TestCase):
    """Verify end-to-end GmailStream discovery, Tier-1, Tier-2, and audit."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths and CAS root inside a temp directory."""
        base = Path(tmp).resolve()
        root = (base / "projects").resolve()
        cas_root = (base / "cas_store").resolve()
        cas_root.mkdir(parents=True, exist_ok=True)
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, archiveRoot=cas_root, environ={})

    @staticmethod
    def _sampleMbox() -> bytes:
        """Build a 3-message + 1-spam mbox fixture with a >=4 KB attachment."""
        m1 = email.mime.multipart.MIMEMultipart(
            "mixed", boundary="==WMC_GMAIL_STREAM_001=="
        )
        m1["X-GM-THRID"] = "555001"
        m1["X-GM-LABELS"] = "Inbox,Work"
        m1["Date"] = "Fri, 18 Dec 2026 10:00:00 +0000"
        m1["From"] = "Alice <alice@example.com>"
        m1["To"] = "operator@example.com"
        m1["Subject"] = "Heat recovery quote"
        m1["Message-ID"] = "<g1@example.com>"
        m1.attach(
            email.mime.text.MIMEText(
                "Attached is the exchanger quote. Does $42k fit?",
                "plain",
                "utf-8",
            )
        )
        att = email.mime.base.MIMEBase("application", "pdf")
        att.set_payload(b"EXCHANGER-QUOTE-" * 350)
        email.encoders.encode_base64(att)
        att.add_header("Content-Disposition", "attachment", filename="quote.pdf")
        m1.attach(att)

        m2 = (
            b"X-GM-THRID: 555001\n"
            b"X-GM-LABELS: \"[Gmail]/Sent Mail\"\n"
            b"Date: Fri, 18 Dec 2026 11:00:00 +0000\n"
            b"From: Wade Holst <operator@example.com>\n"
            b"To: alice@example.com\n"
            b"Subject: Re: Heat recovery quote\n"
            b"Message-ID: <g2@example.com>\n"
            b"In-Reply-To: <g1@example.com>\n\n"
            b"Yes, $42k fits our Phase-1 cap.\n\n"
            b"On Fri Alice wrote:\n"
            b"> Attached is the exchanger quote. Does $42k fit?\n"
        )
        m3 = (
            b"X-GM-THRID: 555002\n"
            b"X-GM-LABELS: Inbox\n"
            b"Date: Fri, 18 Dec 2026 12:00:00 +0000\n"
            b"From: news@digest.example\n"
            b"Subject: Weekly AI Roundup\n"
            b"List-Unsubscribe: <https://digest.example/unsub>\n"
            b"Message-ID: <g3@digest.example>\n\n"
            b"Top stories this week.\n"
        )
        spam = (
            b"X-GM-THRID: 555003\n"
            b"X-GM-LABELS: \"[Gmail]/Spam\"\n"
            b"Date: Fri, 18 Dec 2026 12:30:00 +0000\n"
            b"From: promo@bad.example\n"
            b"Subject: Free boat\n"
            b"Message-ID: <g4@bad.example>\n\n"
            b"Spam.\n"
        )
        return (
            gmail.MboxStreamer.formatRecord(
                m1.as_bytes(), "From 1@xxx Fri Dec 18 10:00:00 +0000 2026"
            )
            + gmail.MboxStreamer.formatRecord(
                m2, "From 2@xxx Fri Dec 18 11:00:00 +0000 2026"
            )
            + gmail.MboxStreamer.formatRecord(
                m3, "From 3@xxx Fri Dec 18 12:00:00 +0000 2026"
            )
            + gmail.MboxStreamer.formatRecord(
                spam, "From 4@xxx Fri Dec 18 12:30:00 +0000 2026"
            )
        )

    def _seedSnapshot(self, paths: qs.Paths, account: str, snap: str) -> Path:
        """Write sample mbox into Takeout/Mail for account and snapshot."""
        mail_dir = paths.takeoutDir(account, snap) / "Mail"
        mail_dir.mkdir(parents=True, exist_ok=True)
        mbox_p = mail_dir / "AllMail.mbox"
        mbox_p.write_bytes(self._sampleMbox())
        return mbox_p

    def test_mailDir(self) -> None:
        """Verify mailDir resolves {snapshot_dir}/Takeout/Mail."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            stream = gmail.GmailStream(paths=paths, account="wade@ex.com")
            got = stream.mailDir("wade@ex.com", "20261218-100000")
            self.assertTrue(
                got.as_posix().endswith("20261218-100000/Takeout/Mail")
            )

    def test_discoverTargets(self) -> None:
        """Verify discoverTargets finds snapshot .mbox files and explicit paths."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            mbox_p = self._seedSnapshot(paths, "operator@example.com", "20261218-100000")
            stream = gmail.GmailStream(paths=paths, account="operator@example.com")

            snaps = stream.discoverTargets()
            self.assertEqual(len(snaps), 1)
            self.assertEqual(snaps[0]["mbox_path"], mbox_p)

            explicit = stream.discoverTargets(mbox_paths=[mbox_p])
            self.assertEqual(len(explicit), 1)
            self.assertEqual(explicit[0]["mbox_path"], mbox_p)

    def test_getRaw(self) -> None:
        """Verify getRaw compacts mbox to Tier-1 pack shards and unlinks raw."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            mbox_p = self._seedSnapshot(paths, "operator@example.com", "20261218-100000")
            stream = gmail.GmailStream(paths=paths, account="operator@example.com")
            res = stream.getRaw(remove_original=True)
            self.assertEqual(res["scanned"], 4)
            self.assertEqual(res["skipped_labels"], 1)
            self.assertEqual(res["stored"], 3)
            self.assertEqual(res["attachments_extracted"], 1)
            self.assertEqual(res["deleted_monoliths"], 1)
            self.assertFalse(mbox_p.exists())

    def test_splitRaw(self) -> None:
        """Verify splitRaw builds Tier-2 threads and .pbl.gz daily ledgers."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths, "operator@example.com", "20261218-100000")
            stream = gmail.GmailStream(paths=paths, account="operator@example.com")
            stream.getRaw(remove_original=True)
            split = stream.splitRaw()
            idx = split["index"]
            self.assertEqual(idx["thread_count"], 2)
            self.assertEqual(idx["message_count"], 3)
            self.assertEqual(idx["tier_counts"], {"S": 1, "A": 1, "B": 0, "C": 1})
            self.assertEqual(idx["exchange_units_total"], 1)

            day_p = stream.dayLedger().dayPath("2026-12-18", "pbl.gz")
            self.assertTrue(day_p.is_file())
            ver = proto.EventFrameStore.verifyFile(day_p)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["frame_count"], 3)

    def test_cleanRaw(self) -> None:
        """Verify cleanRaw audits Tier-1 and Tier-2 readiness."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths, "operator@example.com", "20261218-100000")
            stream = gmail.GmailStream(paths=paths, account="operator@example.com")
            self.assertFalse(stream.cleanRaw()["ready"])
            stream.ingest()
            audit = stream.cleanRaw()
            self.assertTrue(audit["ready"])
            self.assertEqual(audit["day_ledger_count"], 1)
            self.assertEqual(audit["tier1"]["pack_records"], 3)

    def test_ingest(self) -> None:
        """Verify ingest runs full Tier-1 + Tier-2 pipeline in one pass."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            mbox_p = self._seedSnapshot(paths, "operator@example.com", "20261218-100000")
            stream = gmail.GmailStream(paths=paths, account="operator@example.com")
            res = stream.ingest()
            self.assertEqual(res["targets_found"], 1)
            self.assertEqual(res["raw"]["deleted_monoliths"], 1)
            self.assertFalse(mbox_p.exists())
            self.assertEqual(res["intermediary"]["index"]["message_count"], 3)

    def test_ingest_dryrun(self) -> None:
        """Verify dry_run previews 4-tier and exchange metrics without writes."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            mbox_p = self._seedSnapshot(paths, "operator@example.com", "20261218-100000")
            stream = gmail.GmailStream(paths=paths, account="operator@example.com")
            res = stream.ingest(dry_run=True)
            self.assertTrue(mbox_p.is_file())
            self.assertEqual(res["raw"]["deleted_monoliths"], 0)
            self.assertEqual(res["intermediary"]["message_count"], 3)
            self.assertEqual(res["intermediary"]["exchange_units_total"], 1)
            self.assertIsNone(stream.threadStore().loadIndex())

    def test_ingest_skip(self) -> None:
        """Verify skip_ingested skips already-ingested snapshots cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths, "operator@example.com", "20261218-100000")
            stream = gmail.GmailStream(paths=paths, account="operator@example.com")
            stream.ingest()
            res2 = stream.ingest(skip_ingested=True)
            self.assertEqual(res2["targets_found"], 0)

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps GmailStream cleanly."""
        importlib.import_module("mxy.qs.takeout.gmail.GmailStream")
        self.assertTrue(isinstance(gmail.GmailStream, type))


if __name__ == "__main__":
    unittest.main()
