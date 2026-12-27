#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.journal.TimelineStore."""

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
from mxy.qs import proto, streams  # noqa: E402  # EventSchema, BaseTimelineStore
from mxy.qs.streams import journal  # noqa: E402  # OrgDayParser, TimelineStore


class TestTimelineStore(unittest.TestCase):
    """Verify journal Tier-2 QsEvent projection, upsert, stats, and search."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside a resolved temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _sampleRecords() -> list:
        """Parse a synthetic two-day Org journal fixture into Tier-1 records."""
        text = (
            "* Days\n"
            "** Tue 2026-06-16\n"
            "- Exercise\n"
            "  - 8:30am-9:15am Trail loop\n"
            "    Map https://example.org/trail\n"
            "** Wed 2026-06-17\n"
            "- Reading\n"
            "  - Systems architecture notes\n"
        )
        return journal.OrgDayParser.parseText(
            text,
            account="demo",
            subaccount="daily-2026",
            source_file="daily-2026.org",
            tz="UTC",
        )

    def test_toQsEvent(self) -> None:
        """Project Tier-1 journal record into 25-field QsEvent with zero residual."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = journal.TimelineStore(paths, scope="demo")
            self.assertIsInstance(store, streams.BaseTimelineStore)
            rec = self._sampleRecords()[0]
            ev = store.toQsEvent(rec)
            self.assertEqual(ev["stream"], "journal")
            self.assertEqual(ev["event_kind"], "journal_entry")
            self.assertEqual(ev["account"], "demo")
            self.assertEqual(ev["subaccount"], "daily-2026")
            self.assertEqual(ev["duration_sec"], 2700)
            self.assertEqual(ev["src"], "Exercise")
            self.assertEqual(ev["src2"], "8:30am-9:15am Trail loop")
            self.assertEqual(ev["title"], "Exercise: 8:30am-9:15am Trail loop")
            self.assertEqual(ev["url"], "https://example.org/trail")
            self.assertEqual(ev["payload_json"], "")
            self.assertEqual(proto.EventSchema.residualKeys(ev), {})

    def test_upsertRecords(self) -> None:
        """Write per-day .pbl.gz ledgers idempotently and persist index.json."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = journal.TimelineStore(
                paths,
                scope="demo",
                clock_fn=lambda: "2026-12-23T12:00:00Z",
            )
            recs = self._sampleRecords()
            r1 = store.upsertRecords(recs)
            self.assertEqual(r1["days_updated"], 2)
            self.assertEqual(r1["events_upserted"], 2)
            self.assertEqual(r1["total_events"], 2)

            r2 = store.upsertRecords(recs)
            self.assertEqual(r2["total_events"], 2)
            day_events = store.day_ledger.loadDay("2026-06-16", as_day_record=False)
            self.assertEqual(len(day_events), 1)
            self.assertEqual(day_events[0]["src"], "Exercise")
            self.assertEqual(day_events[0]["url"], "https://example.org/trail")

    def test_stats(self) -> None:
        """Report empty defaults before ingest and topic/date counts afterward."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = journal.TimelineStore(paths, scope="demo")
            empty = store.stats()
            self.assertEqual(empty["days"], 0)
            self.assertEqual(empty["total_events"], 0)

            store.upsertRecords(self._sampleRecords())
            st = store.stats()
            self.assertEqual(st["days"], 2)
            self.assertEqual(st["total_events"], 2)
            self.assertEqual(st["min_date"], "2026-06-16")
            self.assertEqual(st["max_date"], "2026-06-17")
            self.assertEqual(st["subaccounts"], ["daily-2026"])
            self.assertEqual(st["formats"]["pbl.gz"], 2)

    def test_search(self) -> None:
        """Filter Tier-2 journal events by regex, case sensitivity, and dates."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = journal.TimelineStore(paths, scope="demo")
            store.upsertRecords(self._sampleRecords())

            hits = store.search("trail")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["date_ymd"], "2026-06-16")

            self.assertEqual(store.search("TRAIL", case_sensitive=True), [])
            windowed = store.search(None, since="2026-06-17", until="2026-06-17")
            self.assertEqual(len(windowed), 1)
            self.assertEqual(windowed[0]["src"], "Reading")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps TimelineStore cleanly."""
        importlib.import_module("mxy.qs.streams.journal.TimelineStore")
        self.assertTrue(isinstance(journal.TimelineStore, type))


if __name__ == "__main__":
    unittest.main()
