#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.food.FoodCli and StreamRegistry wiring."""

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
from mxy.qs import cli  # noqa: E402  # StreamRegistry
from mxy.qs.streams import food  # noqa: E402  # FoodCli


class TestFoodCli(unittest.TestCase):
    """Verify FoodCli parser, <=80-col tables, runCli, main, and registry."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs workspace inside a resolved temporary directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _writeExport(target: Path, scope: str = "wade") -> Path:
        """Write sample food_meal and food_day JSONL records for CLI tests."""
        target.parent.mkdir(parents=True, exist_ok=True)
        rows = [
            {
                "schema_version": 1,
                "record_kind": "food_meal",
                "scope": scope,
                "date_ymd": "2026-10-05",
                "time_hm": "08:00",
                "meal_name": "breakfast",
                "location": "Lethbridge",
                "total_grams": 240.0,
                "totals": {"kcal": 610.0, "protein_g": 44.0},
                "items": [{"label": "protein_oats", "grams": 240.0}],
                "logical_id": f"food:{scope}:2026-10-05:breakfast:1",
            },
            {
                "schema_version": 1,
                "record_kind": "food_day",
                "scope": scope,
                "date_ymd": "2026-10-05",
                "time_hm": "23:59",
                "meal_name": "daily_total",
                "location": "Lethbridge",
                "total_grams": 910.0,
                "meal_count": 3,
                "totals": {"kcal": 2180.0, "protein_g": 148.0},
                "logical_id": f"food:{scope}:2026-10-05:day",
            },
        ]
        target.write_text(
            "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
        )
        return target

    def _assertCleanTable(self, text: str) -> None:
        """Verify <=80-column table width and zero inline backticks."""
        self.assertFalse("`" in text, "Backtick found in FoodCli output")
        for line in text.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_configureParser(self) -> None:
        """Register food subcommands cleanly on parent and standalone parsers."""
        root = argparse.ArgumentParser()
        sub = root.add_subparsers(dest="cmd", required=True)
        food.FoodCli.configureParser(sub)
        ns = root.parse_args(["food", "ingest", "--scope", "wade", "--dry-run"])
        self.assertEqual(ns.cmd, "food")
        self.assertEqual(ns.food_action, "ingest")
        self.assertEqual(ns.scope, "wade")
        self.assertTrue(ns.dry_run)

    def test_formatIngest(self) -> None:
        """Format ingest payload into <=80-col table with Output receipts."""
        out = food.FoodCli.formatIngest(
            {
                "raw": {
                    "files_discovered": 1,
                    "files_scanned": 1,
                    "files_skipped": 0,
                    "records_parsed": 2,
                    "novel": 2,
                    "deduplicated": 0,
                },
                "intermediary": {
                    "days_updated": 1,
                    "events_upserted": 2,
                    "scopes": ["wade"],
                    "written_paths": ["qs/data/stream/food/wade/days/2026-10-05.pbl.gz"],
                },
            }
        )
        self.assertTrue("[QS FOOD INGEST]" in out, out[:120])
        self.assertTrue("Output: qs/data/stream/food/wade/days/2026-10-05.pbl.gz" in out)
        self._assertCleanTable(out)

    def test_formatStats(self) -> None:
        """Format Tier-1 and Tier-2 scope stats into <=80-col TextTables."""
        out = food.FoodCli.formatStats(
            {
                "tier1": {
                    "record_count": 2,
                    "meal_records": 1,
                    "day_records": 1,
                    "date_min": "2026-10-05",
                    "date_max": "2026-10-05",
                    "tracked_sources": 1,
                },
                "tier2": {
                    "wade": {
                        "day_count": 1,
                        "meal_events": 1,
                        "mean_daily_kcal": 2180.0,
                        "mean_daily_protein": 148.0,
                        "date_min": "2026-10-05",
                        "date_max": "2026-10-05",
                    }
                },
            }
        )
        self.assertTrue("[QS FOOD STATS]" in out, out[:120])
        self.assertTrue("[TIER-2 SCOPES]" in out)
        self._assertCleanTable(out)

    def test_formatSearch(self) -> None:
        """Format regex search hits into <=80-col TextTable cleanly."""
        out = food.FoodCli.formatSearch(
            {
                "pattern": "breakfast",
                "hits": [
                    {
                        "date_ymd": "2026-10-05",
                        "scope": "wade",
                        "event_kind": "food_meal",
                        "title": "breakfast: 610 kcal, 44g P (240g)",
                    }
                ],
            }
        )
        self.assertTrue("[QS FOOD SEARCH]" in out, out[:120])
        self._assertCleanTable(out)

    def test_runCli(self) -> None:
        """Execute ingest, stats, and search in both table and JSON modes."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            exp = self._writeExport(Path(tmp).resolve() / "exports" / "food.jsonl")

            buf_ing = io.StringIO()
            with contextlib.redirect_stdout(buf_ing):
                rc = food.FoodCli.main(
                    ["ingest", "--source", str(exp), "--tz", "UTC"], paths=paths
                )
            self.assertEqual(rc, 0)
            self._assertCleanTable(buf_ing.getvalue())

            buf_st = io.StringIO()
            with contextlib.redirect_stdout(buf_st):
                rc_st = food.FoodCli.main(["stats", "--json"], paths=paths)
            self.assertEqual(rc_st, 0)
            st_doc = json.loads(buf_st.getvalue())
            self.assertEqual(st_doc["tier1"]["record_count"], 2)
            self.assertEqual(st_doc["tier2"]["wade"]["day_count"], 1)

            buf_srch = io.StringIO()
            with contextlib.redirect_stdout(buf_srch):
                rc_s = food.FoodCli.main(["search", "protein_oats", "--json"], paths=paths)
            self.assertEqual(rc_s, 0)
            srch_doc = json.loads(buf_srch.getvalue())
            self.assertEqual(srch_doc["count"], 1)

    def test_flow_registry(self) -> None:
        """Verify StreamRegistry auto-discovers FoodCli paired with FoodStream."""
        with tempfile.TemporaryDirectory() as tmp:
            reg = cli.StreamRegistry(paths=self._makePaths(tmp))
            found = reg.discover(refresh=True)
            self.assertIn("food", found)
            self.assertEqual(found["food"]["cli_name"], "FoodCli")
            self.assertIs(reg.allCliMap().get("food"), food.FoodCli)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps FoodCli cleanly."""
        importlib.import_module("mxy.qs.streams.food.FoodCli")
        self.assertTrue(isinstance(food.FoodCli, type))


if __name__ == "__main__":
    unittest.main()
