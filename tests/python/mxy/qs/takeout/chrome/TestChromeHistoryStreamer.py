#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.chrome.ChromeHistoryStreamer."""

import importlib
import io
import json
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
from mxy.qs.takeout import chrome  # noqa: E402  # ChromeHistoryStreamer


class TestChromeHistoryStreamer(unittest.TestCase):
    """Verify O(1)-RAM Chrome History.json streaming and OAuth scrubbing."""

    @staticmethod
    def _samplePayload() -> str:
        """Build a Browser History JSON payload with BOM, braces, and OAuth."""
        doc = {
            "meta": {"schema": 1},
            "Browser History": [
                {
                    "favicon_url": "https://user:pw@www.google.com/favicon.ico?token=ft1",
                    "page_transition": "GENERATED",
                    "title": 'Query {"nested": [1, 2]} \\"escaped\\"',
                    "url": (
                        "https://www.google.com/search?q=hcip+microgrid"
                        "&rapt=sec_rapt&access_token=sec_tok#id_token=sec_hash"
                    ),
                    "client_id": "client_alpha",
                    "time_usec": 1766156400123456,
                },
                {
                    "page_transition": "TYPED",
                    "title": "Docs with } brace in title",
                    "url": "https://sqlite.org/wal.html#overview",
                    "client_id": "client_beta",
                    "time_usec": 1766156460500000,
                },
                {
                    "page_transition": "LINK",
                    "title": "Empty URL skipped",
                    "url": "   ",
                    "time_usec": 1766156490000000,
                },
            ],
            "trailing": True,
        }
        return "\ufeff" + json.dumps(doc, indent=2)

    def test_findHistoryFile(self) -> None:
        """Locate History.json first, then BrowserHistory.json fallback."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "Chrome"
            root.mkdir()
            self.assertIsNone(chrome.ChromeHistoryStreamer.findHistoryFile(root))
            alt = root / "BrowserHistory.json"
            alt.write_text('{"Browser History": []}', encoding="utf-8")
            self.assertEqual(
                chrome.ChromeHistoryStreamer.findHistoryFile(root), alt
            )
            primary = root / "History.json"
            primary.write_text('{"Browser History": []}', encoding="utf-8")
            self.assertEqual(
                chrome.ChromeHistoryStreamer.findHistoryFile(root), primary
            )

    def test_normTimestamp(self) -> None:
        """Convert Unix and WebKit microsecond epochs into UTC fields."""
        cls = chrome.ChromeHistoryStreamer
        unix_ts = cls.normTimestamp(1766156400123456)
        self.assertEqual(unix_ts["utc_ms"], 1766156400123)
        self.assertEqual(unix_ts["date_ymd"], "2025-12-19")
        self.assertEqual(unix_ts["utc_month"], "2025-12")
        self.assertEqual(unix_ts["timestamp_utc"], "2025-12-19T15:00:00Z")

        webkit_usec = 1766156400123456 + cls.WEBKIT_OFFSET_US
        wk_ts = cls.normTimestamp(webkit_usec)
        self.assertEqual(wk_ts["utc_ms"], unix_ts["utc_ms"])
        self.assertEqual(wk_ts["utc_month"], "2025-12")

        zero_ts = cls.normTimestamp(None)
        self.assertEqual(zero_ts["utc_ms"], 0)
        self.assertEqual(zero_ts["date_ymd"], "")

    def test_normTransition(self) -> None:
        """Map uppercase Chrome transition labels to lowercase slugs."""
        cls = chrome.ChromeHistoryStreamer
        self.assertEqual(cls.normTransition("TYPED"), "typed")
        self.assertEqual(cls.normTransition("AUTO_BOOKMARK"), "auto_bookmark")
        self.assertEqual(cls.normTransition("FORM_SUBMIT"), "form_submit")
        self.assertEqual(cls.normTransition("UNKNOWN_KIND"), "link")
        self.assertEqual(cls.normTransition(""), "link")

    def test_normalizeItem(self) -> None:
        """Scrub OAuth tokens prior to SHA-256 hashing and keep search query."""
        cls = chrome.ChromeHistoryStreamer
        raw_a = {
            "url": "https://www.google.com/search?q=alberta+solar&rapt=s1&code=c1",
            "title": "  Alberta   Solar  ",
            "page_transition": "GENERATED",
            "time_usec": 1766156400000000,
            "client_id": "cid1",
        }
        raw_b = dict(raw_a)
        raw_b["url"] = (
            "https://www.google.com/search?q=alberta+solar&rapt=s2&code=c2"
        )
        rec_a = cls.normalizeItem(raw_a, account="primary")
        rec_b = cls.normalizeItem(raw_b, account="primary")
        self.assertIsNotNone(rec_a)
        self.assertIsNotNone(rec_b)
        assert rec_a is not None and rec_b is not None
        self.assertEqual(
            rec_a["url"], "https://www.google.com/search?q=alberta+solar"
        )
        self.assertEqual(rec_a["search_query"], "alberta solar")
        self.assertEqual(rec_a["search_engine"], "google")
        self.assertEqual(rec_a["redacted_count"], 2)
        self.assertEqual(rec_a["content_sha256"], rec_b["content_sha256"])
        self.assertEqual(rec_a["event_id"], rec_b["event_id"])
        self.assertTrue(rec_a["event_id"].startswith("tko_chv_"))

    def test_iterStream(self) -> None:
        """Stream Browser History across tiny 11-char chunks and fail closed."""
        cls = chrome.ChromeHistoryStreamer
        recs = list(
            cls.iterStream(
                io.StringIO(self._samplePayload()),
                account="acct1",
                chunk_chars=11,
            )
        )
        self.assertEqual(len(recs), 2)
        self.assertEqual(recs[0]["account"], "acct1")
        self.assertEqual(recs[0]["domain"], "google.com")
        self.assertEqual(recs[0]["search_query"], "hcip microgrid")
        self.assertFalse("sec_rapt" in recs[0]["url"])
        self.assertFalse("sec_tok" in recs[0]["url"])
        self.assertFalse("sec_hash" in recs[0]["url"])
        self.assertFalse("ft1" in recs[0]["favicon_url"])
        self.assertFalse("pw" in recs[0]["favicon_url"])
        self.assertTrue('{"nested": [1, 2]}' in recs[0]["title"])
        self.assertEqual(recs[1]["domain"], "sqlite.org")
        self.assertEqual(recs[1]["transition"], "typed")

        empty = list(cls.iterStream(io.StringIO('{"Browser History": []}')))
        self.assertEqual(empty, [])

        for bad in (
            "",
            '{"Other": []}',
            '{"Browser History": [{"url": "https://a.test"}',
            "123",
        ):
            with self.assertRaises(ValueError):
                list(cls.iterStream(io.StringIO(bad)))

    def test_iterText(self) -> None:
        """Support bare top-level JSON arrays in addition to Browser History."""
        payload = json.dumps(
            [
                {
                    "url": "https://example.org/docs",
                    "title": "Docs",
                    "time_usec": 1766156400000000,
                }
            ]
        )
        recs = list(chrome.ChromeHistoryStreamer.iterText(payload, chunk_chars=9))
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["domain"], "example.org")

    def test_iterFile(self) -> None:
        """Stream History.json from disk with ProgressReporter and missing check."""
        lines: List[str] = []
        rep = takeout.ProgressReporter(
            sink_fn=lines.append,
            clock_fn=lambda: 100.0,
            every_entries=1,
            min_interval_sec=0.0,
        )
        with tempfile.TemporaryDirectory() as tmp:
            h_path = Path(tmp).resolve() / "History.json"
            h_path.write_text(self._samplePayload(), encoding="utf-8")
            recs = list(
                chrome.ChromeHistoryStreamer.iterFile(
                    h_path, account="wade", chunk_chars=23, progress=rep
                )
            )
            self.assertEqual(len(recs), 2)
            self.assertEqual(recs[0]["source_file"], "History.json")
            self.assertGreaterEqual(len(lines), 2)

            with self.assertRaises(FileNotFoundError):
                list(
                    chrome.ChromeHistoryStreamer.iterFile(
                        Path(tmp).resolve() / "missing.json"
                    )
                )

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps ChromeHistoryStreamer cleanly."""
        importlib.import_module("mxy.qs.takeout.chrome.ChromeHistoryStreamer")
        self.assertTrue(isinstance(chrome.ChromeHistoryStreamer, type))


if __name__ == "__main__":
    unittest.main()
