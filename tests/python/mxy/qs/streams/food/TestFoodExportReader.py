#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.food.FoodExportReader."""

import gzip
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

from mxy.qs.streams import food  # noqa: E402  # FoodExportReader


class TestFoodExportReader(unittest.TestCase):
    """Verify MetaFood JSONL validation, UTC conversion, resume, and discovery."""

    @staticmethod
    def _sampleMeal(**overrides: object) -> dict:
        """Build a valid synthetic food_meal export dictionary."""
        rec = {
            "schema_version": 1,
            "record_kind": "food_meal",
            "scope": "wade",
            "date_ymd": "2026-10-05",
            "time_hm": "07:45",
            "meal_name": "breakfast",
            "location": "Lethbridge Home",
            "notes": ["Post-walk"],
            "total_grams": 249.0,
            "totals": {"kcal": 612.5, "protein_g": 45.2},
            "items": [{"label": "protein_oats", "grams": 249.0, "kcal": 612.5}],
            "unresolved": [],
            "logical_id": "food:wade:2026-10-05:breakfast:1",
        }
        rec.update(overrides)
        return rec

    def test_normScope(self) -> None:
        """Normalize empty, traversal, and punctuation scopes safely."""
        rdr = food.FoodExportReader
        self.assertEqual(rdr.normScope(""), "default")
        self.assertEqual(rdr.normScope(".."), "default")
        self.assertEqual(rdr.normScope("wade@hq.example.com"), "wade@hq.example.com")
        self.assertEqual(rdr.normScope("My Scope!"), "My_Scope")

    def test_toUtcIso(self) -> None:
        """Convert local YYYY-MM-DD HH:MM timestamps into UTC ISO and epoch ms."""
        rdr = food.FoodExportReader
        iso, ms = rdr.toUtcIso("2026-10-05", "07:45", tz="UTC")
        self.assertEqual(iso, "2026-10-05T07:45:00Z")
        self.assertGreater(ms, 0)
        iso_edm, _ = rdr.toUtcIso("2026-10-05", "07:45", tz="America/Edmonton")
        self.assertEqual(iso_edm, "2026-10-05T13:45:00Z")
        with self.assertRaises(ValueError):
            rdr.toUtcIso("bad-date", "07:45", tz="UTC")
        with self.assertRaises(ValueError):
            rdr.toUtcIso("2026-10-05", "25:99", tz="UTC")

    def test_parseLine(self) -> None:
        """Parse valid food_meal and food_day lines and stamp 64-hex SHA-256."""
        rdr = food.FoodExportReader
        self.assertIsNone(rdr.parseLine("   "))
        meal = rdr.parseLine(json.dumps(self._sampleMeal()), tz="UTC")
        assert meal is not None
        self.assertEqual(meal["record_kind"], "food_meal")
        self.assertEqual(meal["scope"], "wade")
        self.assertEqual(meal["timestamp_utc"], "2026-10-05T07:45:00Z")
        self.assertEqual(len(meal["content_sha256"]), 64)
        self.assertAlmostEqual(meal["totals"]["kcal"], 612.5, places=2)

        day_line = json.dumps(
            {
                "record_kind": "food_day",
                "date_ymd": "2026-10-05",
                "meal_count": 3,
                "totals": {"kcal": 2150.0},
            }
        )
        day_rec = rdr.parseLine(day_line, tz="UTC")
        assert day_rec is not None
        self.assertEqual(day_rec["time_hm"], "23:59")
        self.assertEqual(day_rec["scope"], "default")

    def test_parseLine_invalid(self) -> None:
        """Reject malformed JSON, non-object rows, and unknown record kinds."""
        rdr = food.FoodExportReader
        with self.assertRaises(ValueError):
            rdr.parseLine("{broken")
        with self.assertRaises(ValueError):
            rdr.parseLine("[1, 2, 3]")
        with self.assertRaises(ValueError):
            rdr.parseLine(json.dumps({"record_kind": "other", "date_ymd": "2026-10-05"}))

    def test_readFromOffset(self) -> None:
        """Support byte-offset resume, scope filtering, and bad-line skipping."""
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp).resolve() / "food.jsonl"
            l1 = json.dumps(self._sampleMeal(scope="wade")) + "\n"
            l2 = "{malformed\n"
            l3 = json.dumps(self._sampleMeal(scope="other", time_hm="12:30")) + "\n"
            fp.write_text(l1 + l2, encoding="utf-8")

            r1 = food.FoodExportReader.readFromOffset(fp, tz="UTC", scope_filter="wade")
            self.assertEqual(len(r1["records"]), 1)
            self.assertEqual(r1["malformed_lines"], 1)

            with fp.open("a", encoding="utf-8") as fh:
                fh.write(l3)
            r2 = food.FoodExportReader.readFromOffset(
                fp,
                start_offset=r1["end_offset"],
                start_line=r1["line_number"] + 1,
                tz="UTC",
                scope_filter="wade",
            )
            self.assertEqual(len(r2["records"]), 0)
            self.assertEqual(r2["filtered_out"], 1)

    def test_readFromOffset_gz(self) -> None:
        """Read gzip-compressed .jsonl.gz MetaFood export files cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            gz_p = Path(tmp).resolve() / "food.jsonl.gz"
            with gzip.open(gz_p, "wt", encoding="utf-8") as fh:
                fh.write(json.dumps(self._sampleMeal()) + "\n")
            recs = food.FoodExportReader.readFile(gz_p, tz="UTC")
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0]["meal_name"], "breakfast")

    def test_discoverFiles(self) -> None:
        """Discover sorted *.jsonl and *.jsonl.gz exports ignoring dotfiles."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "a.jsonl").write_text("", encoding="utf-8")
            (root / "sub").mkdir()
            (root / "sub" / "b.jsonl.gz").write_bytes(b"")
            (root / ".hidden.jsonl").write_text("", encoding="utf-8")
            (root / "notes.txt").write_text("", encoding="utf-8")
            found = food.FoodExportReader.discoverFiles([root, root / "missing"])
            self.assertEqual([p.name for p in found], ["a.jsonl", "b.jsonl.gz"])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps FoodExportReader cleanly."""
        importlib.import_module("mxy.qs.streams.food.FoodExportReader")
        self.assertTrue(isinstance(food.FoodExportReader, type))


if __name__ == "__main__":
    unittest.main()
