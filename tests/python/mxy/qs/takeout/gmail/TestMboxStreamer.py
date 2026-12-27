#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gmail.MboxStreamer."""

import importlib
import io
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

from mxy.qs.takeout import gmail  # noqa: E402  # MboxStreamer


class TestMboxStreamer(unittest.TestCase):
    """Verify O(1)-RAM mboxrd streaming, unescaping, headers, and label skips."""

    @staticmethod
    def _sampleMbox() -> bytes:
        """Build a 3-message mboxrd fixture with mboxrd escapes and Spam."""
        return (
            b"From 1800000000000000001@xxx Fri Dec 18 12:00:00 +0000 2026\n"
            b"X-GM-THRID: 1800000000000000001\n"
            b"X-GM-LABELS: Inbox,\"[Gmail]/Sent Mail\",Work\n"
            b"Date: Fri, 18 Dec 2026 12:00:00 +0000\n"
            b"From: =?UTF-8?B?V2FkZSBIb2xzdA==?= <wade@example.com>\n"
            b"To: alice@example.com\n"
            b"Subject: =?UTF-8?Q?Caf=C3=A9_Notes?=\n"
            b"Message-ID: <m1@example.com>\n"
            b"\n"
            b"Hello Alice,\n"
            b">From the desk of Wade\n"
            b">>From earlier quote\n"
            b"\n"
            b"From 1800000000000000002@xxx Fri Dec 18 12:05:00 +0000 2026\n"
            b"X-GM-THRID: 1800000000000000002\n"
            b"X-GM-LABELS: \"[Gmail]/Spam\",Unread\n"
            b"Date: Fri, 18 Dec 2026 12:05:00 +0000\n"
            b"From: spam@bad.example\n"
            b"Subject: Win a prize\n"
            b"Message-ID: <m2@bad.example>\n"
            b"\n"
            b"Spam body.\n"
            b"\n"
            b"From 1800000000000000003@xxx Fri Dec 18 13:30:00 +0000 2026\n"
            b"X-GM-THRID: 1800000000000000001\n"
            b"X-GM-LABELS: Inbox\n"
            b"From: alice@example.com\n"
            b"To: wade@example.com\n"
            b"Subject: Re: Cafe Notes\n"
            b"Message-ID: <m3@example.com>\n"
            b"In-Reply-To: <m1@example.com>\n"
            b"References: <m0@example.com> <m1@example.com>\n"
            b"\n"
            b"Thanks Wade!\n"
            b"\n"
        )

    def test_isFromSep(self) -> None:
        """Verify isFromSep matches RFC 4155 From lines and rejects others."""
        cls = gmail.MboxStreamer
        self.assertTrue(
            cls.isFromSep(b"From 123@xxx Fri Dec 18 12:00:00 +0000 2026\n")
        )
        self.assertFalse(cls.isFromSep(b">From someone earlier\n"))
        self.assertFalse(cls.isFromSep(b"From: alice@example.com\n"))
        self.assertFalse(cls.isFromSep(b"From onlyone\n"))

    def test_unescapeMboxrd(self) -> None:
        """Verify unescapeMboxrd strips exactly one '>' from >+From lines."""
        raw = b"Line 1\n>From body\n>>From nested\n>Normal quote\n"
        out = gmail.MboxStreamer.unescapeMboxrd(raw)
        self.assertEqual(
            out, b"Line 1\nFrom body\n>From nested\n>Normal quote\n"
        )

    def test_escapeMboxrd(self) -> None:
        """Verify escapeMboxrd prepends one '>' to >*From lines losslessly."""
        raw = b"From body\n>From nested\n>Normal quote\n"
        esc = gmail.MboxStreamer.escapeMboxrd(raw)
        self.assertEqual(esc, b">From body\n>>From nested\n>Normal quote\n")
        self.assertEqual(gmail.MboxStreamer.unescapeMboxrd(esc), raw)

    def test_decodeHeader(self) -> None:
        """Verify decodeHeader decodes RFC 2047 UTF-8 Base64 and Q words."""
        cls = gmail.MboxStreamer
        self.assertEqual(
            cls.decodeHeader("=?UTF-8?Q?Caf=C3=A9_Notes?="), "Café Notes"
        )
        self.assertEqual(
            cls.decodeHeader("=?UTF-8?B?V2FkZSBIb2xzdA==?= <w@e.com>"),
            "Wade Holst <w@e.com>",
        )
        self.assertEqual(cls.decodeHeader(None), "")

    def test_parseLabels(self) -> None:
        """Verify parseLabels handles quoted commas, RFC 2047, and dedup."""
        raw = 'Inbox,"[Gmail]/Sent Mail","Tax, 2026",Inbox'
        self.assertEqual(
            gmail.MboxStreamer.parseLabels(raw),
            ["Inbox", "[Gmail]/Sent Mail", "Tax, 2026"],
        )

    def test_parseDate(self) -> None:
        """Verify parseDate parses RFC 2822 and falls back to From envelope."""
        cls = gmail.MboxStreamer
        d1 = cls.parseDate("Fri, 18 Dec 2026 12:00:00 -0700")
        self.assertEqual(d1["timestamp_utc"], "2026-12-18T19:00:00Z")
        self.assertEqual(d1["date_ymd"], "2026-12-18")
        self.assertGreater(d1["timestamp_epoch_ms"], 0)

        d2 = cls.parseDate(
            "", from_line="From 123@xxx Fri Dec 18 13:30:00 +0000 2026"
        )
        self.assertEqual(d2["timestamp_utc"], "2026-12-18T13:30:00Z")
        self.assertEqual(d2["date_ymd"], "2026-12-18")

        d3 = cls.parseDate("not-a-date")
        self.assertEqual(d3["timestamp_epoch_ms"], 0)
        self.assertEqual(d3["date_ymd"], "")

    def test_shouldSkip(self) -> None:
        """Verify shouldSkip skips Spam and Trash by default and custom sets."""
        cls = gmail.MboxStreamer
        self.assertTrue(cls.shouldSkip(["Inbox", "[Gmail]/Spam"]))
        self.assertTrue(cls.shouldSkip(["[gmail]/trash"]))
        self.assertFalse(cls.shouldSkip(["Inbox", "Important"]))
        self.assertTrue(
            cls.shouldSkip(["Promotions"], ignored_labels=["Promotions"])
        )
        self.assertFalse(cls.shouldSkip(["[Gmail]/Spam"], ignored_labels=[]))

    def test_parseHeaders(self) -> None:
        """Verify parseHeaders extracts Gmail metadata, IDs, and references."""
        raw = (
            b"X-GM-THRID: 99887766\n"
            b"X-GM-LABELS: Inbox,Important\n"
            b"Message-ID: <a1@x.com>\n"
            b"In-Reply-To: <a0@x.com>\n"
            b"References: <r1@x.com> <a0@x.com>\n"
            b"List-Id: <dev.lists.example.com>\n"
            b"Subject: Test\n\nBody text\n"
        )
        meta = gmail.MboxStreamer.parseHeaders(raw)
        self.assertEqual(meta["gm_thrid"], "99887766")
        self.assertEqual(meta["gm_labels"], ["Inbox", "Important"])
        self.assertEqual(meta["message_id"], "<a1@x.com>")
        self.assertEqual(meta["in_reply_to"], "<a0@x.com>")
        self.assertEqual(meta["references"], ["<r1@x.com>", "<a0@x.com>"])
        self.assertEqual(
            meta["headers"]["list-id"], "<dev.lists.example.com>"
        )

    def test_iterStream(self) -> None:
        """Verify iterStream skips Spam, unescapes bodies, and tracks stats."""
        stats: dict = {}
        recs = list(
            gmail.MboxStreamer.iterStream(
                io.BytesIO(self._sampleMbox()), stats_out=stats
            )
        )
        self.assertEqual(len(recs), 2)
        self.assertEqual(stats["scanned"], 3)
        self.assertEqual(stats["skipped_labels"], 1)
        self.assertEqual(stats["yielded"], 2)
        self.assertEqual(recs[0]["subject"], "Café Notes")
        self.assertEqual(recs[0]["from_header"], "Wade Holst <wade@example.com>")
        self.assertIn(b"\nFrom the desk of Wade\n", recs[0]["raw_bytes"])
        self.assertIn(b"\n>From earlier quote\n", recs[0]["raw_bytes"])
        self.assertEqual(recs[1]["date_ymd"], "2026-12-18")
        self.assertEqual(recs[1]["in_reply_to"], "<m1@example.com>")

    def test_iterFile(self) -> None:
        """Verify iterFile streams from disk with custom ignored_labels."""
        with tempfile.TemporaryDirectory() as tmp:
            mbox_p = Path(tmp).resolve() / "AllMail.mbox"
            mbox_p.write_bytes(self._sampleMbox())
            all_recs = list(
                gmail.MboxStreamer.iterFile(mbox_p, ignored_labels=[])
            )
            self.assertEqual(len(all_recs), 3)
            self.assertEqual(all_recs[1]["message_id"], "<m2@bad.example>")

    def test_formatRecord(self) -> None:
        """Verify formatRecord round-trips mboxrd records cleanly."""
        raw = b"From: a@b.com\nSubject: Hi\n\nFrom line in body\n"
        block = gmail.MboxStreamer.formatRecord(
            raw, from_line="From 42@xxx Fri Dec 18 12:00:00 +0000 2026"
        )
        parsed = list(gmail.MboxStreamer.iterStream(io.BytesIO(block)))
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["raw_bytes"], raw)

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps MboxStreamer cleanly."""
        importlib.import_module("mxy.qs.takeout.gmail.MboxStreamer")
        self.assertTrue(isinstance(gmail.MboxStreamer, type))


if __name__ == "__main__":
    unittest.main()
