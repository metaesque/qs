#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.chrome.BookmarksHtmlParser."""

import importlib
import io
from pathlib import Path
import sys
import tempfile
from typing import List
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import takeout  # noqa: E402  # ProgressReporter
from mxy.qs.takeout import chrome  # noqa: E402  # BookmarksHtmlParser


class TestBookmarksHtmlParser(unittest.TestCase):
    """Verify O(1)-RAM Netscape Bookmarks.html parsing and OAuth scrubbing."""

    @staticmethod
    def _tag(name: str, attrs: str = "", close: bool = False) -> str:
        """Assemble an HTML tag string cleanly for synthetic test fixtures."""
        prefix = "</" if close else "<"
        body = f"{name} {attrs}".strip() if attrs and not close else name
        return f"{prefix}{body}>"

    @classmethod
    def _sampleHtml(cls) -> str:
        """Build a nested Netscape Bookmarks.html fixture with OAuth tokens."""
        t = cls._tag
        lines = [
            "\ufeff<!DOCTYPE NETSCAPE-Bookmark-file-1>",
            f"{t('H1')}Bookmarks{t('H1', close=True)}",
            t("DL"),
            f"{t('DT')}{t('H3', 'ADD_DATE=\"1700000000\"')}Bookmarks Bar{t('H3', close=True)}",
            t("DL"),
            (
                f"{t('DT')}{t('A', 'HREF=\"https://user:pw@example.com/app?access_token=sec1&tab=1\" ADD_DATE=\"1766156400\" LAST_MODIFIED=\"1766157000\" ICON_URI=\"https://example.com/i.png?token=ic1\"')}"
                f"My App &amp; Tools{t('A', close=True)}"
            ),
            f"{t('DT')}{t('H3')}Research{t('H3', close=True)}",
            t("DL"),
            (
                f"{t('DT')}{t('A', 'HREF=\"https://sqlite.org/wal.html#intro\" ADD_DATE=\"1766156500\"')}"
                f"SQLite WAL{t('A', close=True)}"
            ),
            t("DL", close=True),
            t("DL", close=True),
            (
                f"{t('DT')}{t('A', 'HREF=\"https://docs.python.org/3/\" ADD_DATE=\"1766156600\"')}"
                f"Python Docs{t('A', close=True)}"
            ),
            t("DL", close=True),
        ]
        return "\n".join(lines) + "\n"

    def test_findBookmarksFile(self) -> None:
        """Locate Bookmarks.html inside Chrome Takeout directory."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "Chrome"
            root.mkdir()
            self.assertIsNone(
                chrome.BookmarksHtmlParser.findBookmarksFile(root)
            )
            b_path = root / "Bookmarks.html"
            b_path.write_text("", encoding="utf-8")
            self.assertEqual(
                chrome.BookmarksHtmlParser.findBookmarksFile(root), b_path
            )

    def test_normTimestamp(self) -> None:
        """Convert Unix seconds and milliseconds into UTC timestamp fields."""
        cls = chrome.BookmarksHtmlParser
        sec = cls.normTimestamp("1766156400")
        self.assertEqual(sec["utc_ms"], 1766156400000)
        self.assertEqual(sec["date_ymd"], "2025-12-19")
        self.assertEqual(sec["utc_month"], "2025-12")
        self.assertEqual(sec["timestamp_utc"], "2025-12-19T15:00:00Z")

        ms = cls.normTimestamp(1766156400000)
        self.assertEqual(ms["utc_ms"], sec["utc_ms"])

        zero = cls.normTimestamp("invalid")
        self.assertEqual(zero["utc_ms"], 0)
        self.assertEqual(zero["date_ymd"], "")

    def test_normalizeItem(self) -> None:
        """Scrub OAuth tokens prior to hashing and build deterministic IDs."""
        cls = chrome.BookmarksHtmlParser
        raw_a = {
            "url": "https://example.org/doc?rapt=secret1&page=2",
            "title": "  Doc   Page  ",
            "folder_path": ["Bookmarks Bar", " Dev "],
            "add_date": "1766156400",
        }
        raw_b = dict(raw_a)
        raw_b["url"] = "https://example.org/doc?rapt=secret2&page=2"
        rec_a = cls.normalizeItem(raw_a, account="wade")
        rec_b = cls.normalizeItem(raw_b, account="wade")
        self.assertIsNotNone(rec_a)
        self.assertIsNotNone(rec_b)
        assert rec_a is not None and rec_b is not None
        self.assertEqual(rec_a["url"], "https://example.org/doc?page=2")
        self.assertEqual(rec_a["folder"], "Bookmarks Bar/Dev")
        self.assertEqual(rec_a["redacted_count"], 1)
        self.assertEqual(rec_a["content_sha256"], rec_b["content_sha256"])
        self.assertEqual(rec_a["bookmark_id"], rec_b["bookmark_id"])
        self.assertTrue(rec_a["bookmark_id"].startswith("bmk_"))
        self.assertTrue(rec_a["event_id"].startswith("tko_chb_"))
        self.assertIsNone(cls.normalizeItem({"url": "  "}))

    def test_iterStream(self) -> None:
        """Stream nested folder stacks across tiny 13-char chunks."""
        recs = list(
            chrome.BookmarksHtmlParser.iterStream(
                io.StringIO(self._sampleHtml()),
                account="acct1",
                chunk_chars=13,
            )
        )
        self.assertEqual(len(recs), 3)
        self.assertEqual(recs[0]["folder_path"], ["Bookmarks Bar"])
        self.assertEqual(recs[0]["title"], "My App & Tools")
        self.assertEqual(recs[0]["url"], "https://example.com/app?tab=1")
        self.assertFalse("sec1" in recs[0]["url"])
        self.assertFalse("pw" in recs[0]["url"])
        self.assertFalse("ic1" in recs[0]["icon_uri"])
        self.assertEqual(recs[0]["last_modified_utc"], "2025-12-19T15:10:00Z")

        self.assertEqual(recs[1]["folder_path"], ["Bookmarks Bar", "Research"])
        self.assertEqual(recs[1]["folder"], "Bookmarks Bar/Research")
        self.assertEqual(recs[1]["domain"], "sqlite.org")

        self.assertEqual(recs[2]["folder_path"], [])
        self.assertEqual(recs[2]["domain"], "docs.python.org")

    def test_iterText(self) -> None:
        """Parse an in-memory HTML string via iterText."""
        recs = list(chrome.BookmarksHtmlParser.iterText(self._sampleHtml()))
        self.assertEqual(len(recs), 3)

    def test_iterFile(self) -> None:
        """Stream Bookmarks.html from disk with ProgressReporter telemetry."""
        lines: List[str] = []
        rep = takeout.ProgressReporter(
            sink_fn=lines.append,
            clock_fn=lambda: 100.0,
            every_entries=1,
            min_interval_sec=0.0,
        )
        with tempfile.TemporaryDirectory() as tmp:
            b_path = Path(tmp).resolve() / "Bookmarks.html"
            b_path.write_text(self._sampleHtml(), encoding="utf-8")
            recs = list(
                chrome.BookmarksHtmlParser.iterFile(
                    b_path, account="wade", chunk_chars=29, progress=rep
                )
            )
            self.assertEqual(len(recs), 3)
            self.assertGreaterEqual(len(lines), 3)

            with self.assertRaises(FileNotFoundError):
                list(
                    chrome.BookmarksHtmlParser.iterFile(
                        Path(tmp).resolve() / "absent.html"
                    )
                )

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps BookmarksHtmlParser cleanly."""
        importlib.import_module("mxy.qs.takeout.chrome.BookmarksHtmlParser")
        self.assertTrue(isinstance(chrome.BookmarksHtmlParser, type))


if __name__ == "__main__":
    unittest.main()
