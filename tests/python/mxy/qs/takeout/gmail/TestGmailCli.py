#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gmail.GmailCli."""

import argparse
import contextlib
import importlib
import io
import json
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
from mxy.qs.takeout import gmail  # noqa: E402  # GmailCli, MboxStreamer


class TestGmailCli(unittest.TestCase):
    """Verify qs_takeout.py gmail subcommands and <=80-col formatting."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths and CAS root in a temp directory."""
        base = Path(tmp).resolve()
        root = (base / "projects").resolve()
        cas_root = (base / "cas_store").resolve()
        cas_root.mkdir(parents=True, exist_ok=True)
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, archiveRoot=cas_root, environ={})

    @staticmethod
    def _seedMail(paths: qs.Paths, account: str, snap: str) -> Path:
        """Write a 2-message mboxrd snapshot into Takeout/Mail."""
        mail_dir = paths.takeoutDir(account, snap) / "Mail"
        mail_dir.mkdir(parents=True, exist_ok=True)
        m1 = (
            b"X-GM-THRID: 777001\n"
            b"X-GM-LABELS: Inbox\n"
            b"Date: Fri, 18 Dec 2026 10:00:00 +0000\n"
            b"From: alice@example.com\n"
            b"To: operator@example.com\n"
            b"Subject: Council deck\n"
            b"Message-ID: <c1@example.com>\n\n"
            b"Ready for Tuesday?\n"
        )
        m2 = (
            b"X-GM-THRID: 777001\n"
            b"X-GM-LABELS: \"[Gmail]/Sent Mail\"\n"
            b"Date: Fri, 18 Dec 2026 11:00:00 +0000\n"
            b"From: operator@example.com\n"
            b"To: alice@example.com\n"
            b"Subject: Re: Council deck\n"
            b"Message-ID: <c2@example.com>\n"
            b"In-Reply-To: <c1@example.com>\n\n"
            b"Yes, deck is ready.\n"
        )
        raw = (
            gmail.MboxStreamer.formatRecord(
                m1, "From 1@xxx Fri Dec 18 10:00:00 +0000 2026"
            )
            + gmail.MboxStreamer.formatRecord(
                m2, "From 2@xxx Fri Dec 18 11:00:00 +0000 2026"
            )
        )
        mbox_p = mail_dir / "AllMail.mbox"
        mbox_p.write_bytes(raw)
        return mbox_p

    @staticmethod
    def _runCmd(paths: qs.Paths, argv: list) -> tuple:
        """Parse and execute gmail CLI argv capturing stdout and rc."""
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="subcommand")
        gmail.GmailCli.configureParser(sub)
        args = parser.parse_args(argv)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = gmail.GmailCli.runCli(paths, args)
        return rc, buf.getvalue()

    def test_resolveAccount(self) -> None:
        """Verify resolveAccount picks explicit or single local account."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            with self.assertRaises(ValueError):
                gmail.GmailCli.resolveAccount(paths)
            paths.accountDir("operator@example.com").mkdir(parents=True)
            self.assertEqual(
                gmail.GmailCli.resolveAccount(paths), "operator@example.com"
            )

    def test_formatIngest(self) -> None:
        """Verify formatIngest stays <=80 cols with zero inline backticks."""
        out = gmail.GmailCli.formatIngest({
            "account": "operator@example.com",
            "dry_run": False,
            "targets_found": 1,
            "raw": {
                "scanned": 10,
                "skipped_labels": 2,
                "stored": 8,
                "novel": 8,
                "dedup": 0,
                "attachments_extracted": 1,
                "attachments_extracted_bytes": 8192,
                "footer_stripped_bytes": 512,
                "deleted_monoliths": 1,
            },
            "intermediary": {
                "index": {
                    "thread_count": 4,
                    "message_count": 8,
                    "day_count": 3,
                    "tier_counts": {"S": 3, "A": 2, "B": 1, "C": 2},
                    "exchange_units_total": 4,
                    "inline_exchange_units": 1,
                    "parent_exchange_units": 3,
                }
            },
        })
        self.assertTrue("[GMAIL-INGEST]" in out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatStatus(self) -> None:
        """Verify formatStatus renders <=80-col status lines without backticks."""
        out = gmail.GmailCli.formatStatus({
            "account": "operator@example.com",
            "ready": True,
            "first_day_ymd": "2026-12-18",
            "last_day_ymd": "2026-12-18",
            "day_ledger_count": 1,
            "tier1": {
                "pack_records": 2,
                "pack_shards": 1,
                "pack_compressed_bytes": 400,
            },
            "tier2": {
                "thread_count": 1,
                "message_count": 2,
                "tier_counts": {"S": 1, "A": 1, "B": 0, "C": 0},
                "exchange_units_total": 1,
                "inline_exchange_units": 0,
                "parent_exchange_units": 1,
            },
        })
        self.assertTrue("QS Gmail Status" in out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatThread(self) -> None:
        """Verify formatThread renders <=80-col thread inspection table."""
        out = gmail.GmailCli.formatThread({
            "thread_id": "777001",
            "subject": "Council deck",
            "first_date_ymd": "2026-12-18",
            "last_date_ymd": "2026-12-18",
            "message_count": 1,
            "exchange_units_total": 1,
            "messages": [
                {
                    "date_ymd": "2026-12-18",
                    "tier": "S",
                    "significance": 100,
                    "exchange_units": [{"kind": "parent_reply"}],
                    "sender_email": "operator@example.com",
                }
            ],
        })
        self.assertTrue("Thread 777001" in out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_runCli(self) -> None:
        """Verify gmail ingest, status, reconstruct, and inspect-thread CLIs."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedMail(paths, "operator@example.com", "20261218-100000")

            rc1, out1 = self._runCmd(
                paths,
                ["gmail", "ingest", "-a", "operator@example.com", "--quiet", "--json"],
            )
            self.assertEqual(rc1, 0)
            ing = json.loads(out1)
            self.assertEqual(ing["intermediary"]["index"]["message_count"], 2)

            rc2, out2 = self._runCmd(
                paths, ["gmail", "status", "-a", "operator@example.com"]
            )
            self.assertEqual(rc2, 0)
            self.assertTrue("QS Gmail Status" in out2)

            rc3, out3 = self._runCmd(
                paths,
                ["gmail", "reconstruct", "-a", "operator@example.com", "--verify-only"],
            )
            self.assertEqual(rc3, 0)
            self.assertTrue("ok=True" in out3)

            rc4, out4 = self._runCmd(
                paths,
                ["gmail", "inspect-thread", "777001", "-a", "operator@example.com"],
            )
            self.assertEqual(rc4, 0)
            self.assertTrue("Council deck" in out4)

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps GmailCli cleanly."""
        importlib.import_module("mxy.qs.takeout.gmail.GmailCli")
        self.assertTrue(isinstance(gmail.GmailCli, type))


if __name__ == "__main__":
    unittest.main()
