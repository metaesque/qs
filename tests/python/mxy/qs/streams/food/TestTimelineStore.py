#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.food.TimelineStore."""

import importlib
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
from mxy.qs.streams import food  # noqa: E402  # FoodExportReader, TimelineStore


class TestTimelineStore(unittest.TestCase):
    """Verify QsEvent projection, idempotent upsert, index stats, and search."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside resolved temp directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _normRec(kind: str, ymd: str, hm: str, meal: str, kcal: float) -> dict:
        """Build a normalized Tier-1 food record via FoodExportReader."""
        line = json.dumps(
            {
                "schema_version": 1,
                "record_kind": kind,
                "scope": "wade",
                "date_ymd": ymd,
                "time_hm": hm,
                "meal_name": meal,
                "location": "Lethbridge",
                "notes": ["training day"],
                "total_grams": 320.0,
                "meal_count": 3 if kind == "food_day" else 0,
                "totals": {
                    "kcal": kcal,
                    "protein_g": 45.0,
                    "carbs_g": 60.0,
                    "fat_g": 18.0,
                },
                "items": [{"label": "salmon_bowl", "grams": 320.0}],
                "logical_id": f"food:wade:{ymd}:{meal}",
            }
        )
        rec = food.FoodExportReader.parseLine(line, tz="UTC")
        assert rec is not None
        return rec

    def test_recordToEvent(self) -> None:
        """Convert normalized food_meal record into canonical QsEvent dict."""
        with tempfile.TemporaryDirectory() as tmp:
            st = food.TimelineStore(self._makePaths(tmp), scope="wade")
            rec = self._normRec("food_meal", "2026-10-05", "12:30", "lunch", 680.0)
            ev = st.recordToEvent(rec)
            self.assertEqual(ev["stream"], "food")
            self.assertEqual(ev["event_kind"], "food_meal")
            self.assertEqual(ev["account"], "wade")
            self.assertEqual(ev["date_ymd"], "2026-10-05")
            self.assertTrue("lunch: 680 kcal" in ev["title"], ev["title"])
            self.assertTrue("salmon_bowl" in ev["text_body"], ev["text_body"])

    def test_upsertRecords(self) -> None:
        """Persist .pbl.gz + .jsonl ledgers idempotently and populate index."""
        with tempfile.TemporaryDirectory() as tmp:
            st = food.TimelineStore(
                self._makePaths(tmp),
                scope="wade",
                clock_fn=lambda: "2026-12-22T18:00:00Z",
            )
            recs = [
                self._normRec("food_meal", "2026-10-05", "08:00", "breakfast", 550.0),
                self._normRec("food_day", "2026-10-05", "23:59", "daily_total", 2200.0),
            ]
            r1 = st.upsertRecords(recs)
            self.assertEqual(r1["days_updated"], 1)
            self.assertEqual(r1["events_upserted"], 2)
            self.assertEqual(r1["index"]["meal_events"], 1)
            self.assertEqual(r1["index"]["day_events"], 1)
            self.assertEqual(r1["index"]["mean_daily_kcal"], 2200.0)
            self.assertEqual(r1["index"]["format_counts"]["pbl.gz"], 1)
            self.assertEqual(r1["index"]["format_counts"]["jsonl"], 1)

            r2 = st.upsertRecords(recs)
            self.assertEqual(r2["index"]["event_count"], 2)

    def test_stats(self) -> None:
        """Load cached index.json or rebuild cleanly when absent."""
        with tempfile.TemporaryDirectory() as tmp:
            st = food.TimelineStore(self._makePaths(tmp), scope="default")
            empty = st.stats()
            self.assertEqual(empty["day_count"], 0)
            self.assertEqual(empty["event_count"], 0)
            self.assertTrue(st.indexPath().is_file())

    def test_search(self) -> None:
        """Search food Tier-2 timelines by regex and YYYY-MM-DD date window."""
        with tempfile.TemporaryDirectory() as tmp:
            st = food.TimelineStore(self._makePaths(tmp), scope="wade")
            st.upsertRecords(
                [
                    self._normRec("food_meal", "2026-10-05", "08:00", "breakfast", 510.0),
                    self._normRec("food_meal", "2026-11-12", "18:30", "dinner", 780.0),
                ]
            )
            hits = st.search("salmon_bowl", since="2026-11-01")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["date_ymd"], "2026-11-12")

            all_hits = st.search("breakfast|dinner")
            self.assertEqual(len(all_hits), 2)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps TimelineStore cleanly."""
        importlib.import_module("mxy.qs.streams.food.TimelineStore")
        self.assertTrue(isinstance(food.TimelineStore, type))


if __name__ == "__main__":
    unittest.main()
