#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.chrome.HistoryReader."""

import datetime
import importlib
from pathlib import Path
import sqlite3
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
from mxy.qs.streams import chrome  # noqa: E402  # HistoryReader


class TestHistoryReader(unittest.TestCase):
    """Verify qchrome form-feed log discovery, parsing, dedup, and fallback."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside resolved temp directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _ffLine(ts: str, url: str, title: str = "") -> str:
        """Format one 3-field ASCII form-feed (0x0c) qchrome log line."""
        return f"{ts}\x0c{url}\x0c{title}\n"

    def test_validateProfile(self) -> None:
        """Default to primary and reject traversal or blank profile names."""
        hr = chrome.HistoryReader
        self.assertEqual(hr.validateProfile(None), "primary")
        self.assertEqual(hr.validateProfile("blockpower"), "blockpower")
        for bad in ("", "   ", ".", "..", "../etc", "a/b", "a\\b"):
            with self.assertRaises(ValueError):
                hr.validateProfile(bad)

    def test_defaultChromeRoot(self) -> None:
        """Resolve qs/data/raw/chrome without creating missing directories."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            root = chrome.HistoryReader.defaultChromeRoot(paths)
            self.assertEqual(root, paths.dataDir() / "raw" / "chrome")
            self.assertFalse(root.exists())

    def test_discoverProfiles(self) -> None:
        """Follow profile symlinks while ignoring README, files, and dotdirs."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            chrome_root = base / "raw_chrome"
            chrome_root.mkdir()
            (chrome_root / "README").write_text("qchrome docs\n", encoding="utf-8")
            (chrome_root / ".hidden").mkdir()
            (chrome_root / "primary").mkdir()
            ext_ccs = base / "ext_ccs"
            ext_ccs.mkdir()
            (chrome_root / "ccs").symlink_to(ext_ccs)
            (chrome_root / "broken").symlink_to(base / "does_not_exist")
            self.assertEqual(
                chrome.HistoryReader.discoverProfiles(chrome_root),
                ["ccs", "primary"],
            )

    def test_discoverLogs(self) -> None:
        """Follow symlinks to log-*.txt files and ignore README and 0-byte logs."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            chrome_root = base / "raw_chrome"
            chrome_root.mkdir()
            (chrome_root / "README").write_text("top readme\n", encoding="utf-8")
            p_dir = chrome_root / "primary"
            p_dir.mkdir()
            (p_dir / "log-20261201T000000Z.txt").write_text("", encoding="utf-8")
            (p_dir / "notes.txt").write_text("ignored\n", encoding="utf-8")
            ext_log = base / "log-20261219T120000Z.txt"
            ext_log.write_text(
                self._ffLine("20261219T110000.123Z", "https://example.org", "Ex"),
                encoding="utf-8",
            )
            (p_dir / "log-20261219T120000Z.txt").symlink_to(ext_log)
            ext_prof = base / "ext_ryder"
            ext_prof.mkdir()
            (ext_prof / "log-20261218T080000Z.txt").write_text(
                self._ffLine("20261218T070000.000Z", "https://example.net", "Net"),
                encoding="utf-8",
            )
            (chrome_root / "ryder").symlink_to(ext_prof)

            all_logs = chrome.HistoryReader.discoverLogs(chrome_root)
            self.assertEqual(
                [x["rel_path"] for x in all_logs],
                ["primary/log-20261219T120000Z.txt", "ryder/log-20261218T080000Z.txt"],
            )
            only_ryder = chrome.HistoryReader.discoverLogs(chrome_root, profile="ryder")
            self.assertEqual(len(only_ryder), 1)
            self.assertEqual(only_ryder[0]["profile"], "ryder")

    def test_parseTimestamp(self) -> None:
        """Parse explicit UTC millisecond timestamps and reject malformed inputs."""
        hr = chrome.HistoryReader
        res = hr.parseTimestamp("20261219T163005.250Z")
        self.assertTrue(res["valid"])
        self.assertEqual(res["timestamp_utc"], "2026-12-19T16:30:05.250Z")
        self.assertEqual(res["date_ymd"], "2026-12-19")
        expected_ms = (
            int(
                datetime.datetime(
                    2026, 12, 19, 16, 30, 5, tzinfo=datetime.timezone.utc
                ).timestamp()
            )
            * 1000
            + 250
        )
        self.assertEqual(res["timestamp_epoch_ms"], expected_ms)
        for bad in ("", "2026-12-19T16:30:05Z", "19990101T000000.000Z", "bad"):
            self.assertFalse(hr.parseTimestamp(bad)["valid"], bad)

    def test_dedupKey(self) -> None:
        """Produce canonical (profile, utc_ms, scrubbed_url) deduplication keys."""
        key = chrome.HistoryReader.dedupKey("primary", 1797692523456, "https://a.org")
        self.assertEqual(key, ("primary", 1797692523456, "https://a.org"))

    def test_parseLine(self) -> None:
        """Parse 3-field 0x0c lines, preserve empty titles, and scrub auth params."""
        hr = chrome.HistoryReader
        line = self._ffLine(
            "20261219T150000.456Z",
            "https://www.google.com/search?q=meta+qs&rapt=sec1&TL=tok2&dsh=d9",
            "Meta QS Search",
        )
        rec = hr.parseLine(line, profile="primary", source_file="primary/log.txt")
        assert rec is not None
        self.assertEqual(rec["profile"], "primary")
        self.assertEqual(rec["url"], "https://www.google.com/search?q=meta+qs")
        self.assertEqual(rec["title"], "Meta QS Search")
        self.assertEqual(rec["search_query"], "meta qs")
        self.assertEqual(rec["redacted_count"], 3)
        self.assertFalse(rec["is_auth_redirect"])

        empty_title = hr.parseLine(
            self._ffLine("20261219T150001.000Z", "https://accounts.google.com/SetOSID?osidt=x", ""),
            profile="ccs",
        )
        assert empty_title is not None
        self.assertEqual(empty_title["title"], "")
        self.assertTrue(empty_title["is_auth_redirect"])
        self.assertIsNone(hr.parseLine("20261219T150001.000Z\x0conly_two_fields\n"))

    def test_iterLogFile(self) -> None:
        """Stream form-feed log lines with stats and skip malformed or 0-byte files."""
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp).resolve() / "primary" / "log-20261219T120000Z.txt"
            p.parent.mkdir(parents=True)
            p.write_text(
                "".join(
                    [
                        self._ffLine("20261219T100000.100Z", "https://docs.python.org/3/", "Docs"),
                        "bad_line_no_ff\n",
                        self._ffLine("not-a-ts", "https://example.org", "Bad TS"),
                        self._ffLine("20261219T100000.100Z", "https://docs.python.org/3/", "Dup"),
                    ]
                ),
                encoding="utf-8",
            )
            stats: dict = {}
            recs = list(chrome.HistoryReader.iterLogFile(p, stats_out=stats))
            self.assertEqual(len(recs), 1)
            self.assertEqual(stats["skipped_malformed"], 1)
            self.assertEqual(stats["skipped_corrupt_ts"], 1)
            self.assertEqual(stats["deduplicated"], 1)

    def test_readVisits_overlap(self) -> None:
        """Deduplicate overlapping 90-day dumps by (profile, utc_ms, scrubbed_url)."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "chrome"
            p_dir = root / "primary"
            p_dir.mkdir(parents=True)
            shared_u1 = "https://example.org/page?rapt=first&tab=1"
            shared_u2 = "https://example.org/page?rapt=second&tab=1"
            (p_dir / "log-20261101T000000Z.txt").write_text(
                self._ffLine("20261015T120000.500Z", shared_u1, "Page A"),
                encoding="utf-8",
            )
            (p_dir / "log-20261219T000000Z.txt").write_text(
                self._ffLine("20261015T120000.500Z", shared_u2, "Page A")
                + self._ffLine("20261218T090000.250Z", "https://example.org/new", "New"),
                encoding="utf-8",
            )
            stats: dict = {}
            recs = chrome.HistoryReader.readVisits(root, stats_out=stats)
            self.assertEqual(len(recs), 2)
            self.assertEqual(stats["files_scanned"], 2)
            self.assertEqual(stats["deduplicated"], 1)
            self.assertEqual(recs[0]["url"], "https://example.org/page?tab=1")
            self.assertEqual(recs[1]["url"], "https://example.org/new")

    def test_iterVisits_sqlite(self) -> None:
        """Preserve transitional SQLite History reading for unmigrated callers."""
        with tempfile.TemporaryDirectory() as tmp:
            db_p = Path(tmp).resolve() / "History"
            conn = sqlite3.connect(str(db_p))
            conn.executescript(
                "CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, title TEXT);"
                "CREATE TABLE visits (id INTEGER PRIMARY KEY, url INTEGER, visit_time INTEGER);"
            )
            dt = datetime.datetime(2026, 12, 19, 15, 0, 0, tzinfo=datetime.timezone.utc)
            w_us = int(dt.timestamp() * 1_000_000) + chrome.HistoryReader.WEBKIT_EPOCH_OFFSET_US
            conn.execute("INSERT INTO urls VALUES (1, 'https://sqlite.org', 'SQLite')")
            conn.execute("INSERT INTO visits VALUES (1, 1, ?)", (w_us,))
            conn.commit()
            conn.close()
            recs = chrome.HistoryReader.readVisits(db_p, profile="primary")
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0]["url"], "https://sqlite.org")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps HistoryReader cleanly."""
        importlib.import_module("mxy.qs.streams.chrome.HistoryReader")
        self.assertTrue(isinstance(chrome.HistoryReader, type))


if __name__ == "__main__":
    unittest.main()
