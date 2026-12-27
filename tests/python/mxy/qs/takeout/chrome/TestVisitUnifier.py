#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.chrome.VisitUnifier."""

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
from mxy.qs import proto  # noqa: E402  # DayLedgerAdapter, EventSchema
from mxy.qs.takeout import chrome  # noqa: E402  # VisitUnifier


class TestVisitUnifier(unittest.TestCase):
    """Verify local Chrome Tier-2 and SQLite visit indexing and unification."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside resolved temp directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _seedSqlite(db_path: Path, rows: list) -> None:
        """Create a minimal local Chrome History SQLite DB for testing."""
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute(
                "CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT NOT NULL)"
            )
            conn.execute(
                "CREATE TABLE visits (id INTEGER PRIMARY KEY, "
                "url INTEGER NOT NULL, visit_time INTEGER NOT NULL)"
            )
            for idx, (utc_ms, url) in enumerate(rows, start=1):
                wk_us = (int(utc_ms) * 1000) + chrome.VisitUnifier.WEBKIT_OFFSET_US
                conn.execute("INSERT INTO urls (id, url) VALUES (?, ?)", (idx, url))
                conn.execute(
                    "INSERT INTO visits (id, url, visit_time) VALUES (?, ?, ?)",
                    (idx, idx, wk_us),
                )
            conn.commit()
        finally:
            conn.close()

    def test_addLocalVisit(self) -> None:
        """Scrub OAuth tokens on addLocalVisit and deduplicate identical keys."""
        unifier = chrome.VisitUnifier(tolerance_ms=1000)
        self.assertTrue(
            unifier.addLocalVisit(
                1766156400000,
                "https://example.org/p?rapt=sec1&tab=1",
                source="local_tier2:primary",
            )
        )
        self.assertFalse(
            unifier.addLocalVisit(
                1766156400000,
                "https://example.org/p?rapt=sec2&tab=1",
                source="local_tier2:primary",
            )
        )
        self.assertEqual(unifier.count(), 1)

    def test_loadTier2(self) -> None:
        """Index chrome_visit events from qs/data/stream/chrome/<profile>/days."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            days_dir = paths.streamDir("chrome", "primary") / "days"
            adapter = proto.DayLedgerAdapter(
                days_dir, stream="chrome", account="primary"
            )
            ev = proto.EventSchema.normalizeEvent(
                {
                    "event_id": "chv_0001",
                    "stream": "chrome",
                    "account": "primary",
                    "event_kind": "chrome_visit",
                    "start_epoch_ms": 1766156400000,
                    "end_epoch_ms": 1766156410000,
                    "title": "SQLite WAL",
                    "attrs": {"url": "https://sqlite.org/wal.html"},
                }
            )
            adapter.writeDay("2025-12-19", [ev], fmt=proto.DayLedgerAdapter.FMT_PBL_GZ)
            unifier = chrome.VisitUnifier()
            res = unifier.loadTier2(paths)
            self.assertEqual(res["profiles"], ["primary"])
            self.assertEqual(res["indexed"], 1)
            hit = unifier.matchVisit(
                {"utc_ms": 1766156400400, "url": "https://sqlite.org/wal.html"}
            )
            self.assertIsNotNone(hit)
            assert hit is not None
            self.assertEqual(hit["match_kind"], "tolerance")
            self.assertEqual(hit["delta_ms"], 400)

    def test_loadSqlite(self) -> None:
        """Copy local Chrome SQLite History DB safely and index WebKit visits."""
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp).resolve() / "History"
            self._seedSqlite(
                db,
                [
                    (1766156400000, "https://github.com/metaesque/qs?token=s1"),
                    (1766156500000, "https://docs.python.org/3/"),
                ],
            )
            unifier = chrome.VisitUnifier()
            res = unifier.loadSqlite(db, profile="primary")
            self.assertEqual(res["indexed"], 2)
            self.assertEqual(res["source"], "local_sqlite:primary")
            hit = unifier.matchVisit(
                {"utc_ms": 1766156400000, "url": "https://github.com/metaesque/qs"}
            )
            self.assertIsNotNone(hit)
            assert hit is not None
            self.assertEqual(hit["match_kind"], "exact")

            with self.assertRaises(FileNotFoundError):
                unifier.loadSqlite(Path(tmp).resolve() / "missing")

    def test_matchVisit(self) -> None:
        """Match exact and <=1000ms bucketed timestamps while rejecting >1000ms."""
        unifier = chrome.VisitUnifier(tolerance_ms=1000)
        unifier.addLocalVisit(1766156400900, "https://example.com/a", "local:p")
        exact = unifier.matchVisit(
            {"utc_ms": 1766156400900, "url": "https://example.com/a"}
        )
        self.assertIsNotNone(exact)
        assert exact is not None
        self.assertEqual(exact["match_kind"], "exact")

        cross_bucket = unifier.matchVisit(
            {"utc_ms": 1766156401500, "url": "https://example.com/a"}
        )
        self.assertIsNotNone(cross_bucket)
        assert cross_bucket is not None
        self.assertEqual(cross_bucket["match_kind"], "tolerance")
        self.assertEqual(cross_bucket["delta_ms"], 600)

        outside = unifier.matchVisit(
            {"utc_ms": 1766156402500, "url": "https://example.com/a"}
        )
        self.assertIsNone(outside)

    def test_unifyVisits(self) -> None:
        """Annotate overlaps, drop Takeout repeats, and optionally filter overlaps."""
        unifier = chrome.VisitUnifier(tolerance_ms=1000)
        unifier.addLocalVisit(1766156400000, "https://a.test/1", "local:p")
        unifier.addLocalVisit(1766156500000, "https://b.test/2", "local:p")
        incoming = [
            {"utc_ms": 1766156400000, "url": "https://a.test/1"},
            {"utc_ms": 1766156400000, "url": "https://a.test/1"},
            {"utc_ms": 1766156500400, "url": "https://b.test/2"},
            {"utc_ms": 1766156600000, "url": "https://c.test/3"},
        ]
        tagged = unifier.unifyVisits(incoming, drop_duplicates=False)
        self.assertEqual(tagged["total_in"], 4)
        self.assertEqual(tagged["takeout_dups"], 1)
        self.assertEqual(tagged["exact_overlaps"], 1)
        self.assertEqual(tagged["tolerance_overlaps"], 1)
        self.assertEqual(tagged["takeout_only"], 1)
        self.assertEqual(tagged["kept"], 3)
        self.assertTrue(tagged["visits"][0]["local_overlap"])
        self.assertFalse(tagged["visits"][2]["local_overlap"])

        filtered = unifier.unifyVisits(incoming, drop_duplicates=True)
        self.assertEqual(filtered["kept"], 1)
        self.assertEqual(filtered["visits"][0]["url"], "https://c.test/3")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps VisitUnifier cleanly."""
        importlib.import_module("mxy.qs.takeout.chrome.VisitUnifier")
        self.assertTrue(isinstance(chrome.VisitUnifier, type))


if __name__ == "__main__":
    unittest.main()
