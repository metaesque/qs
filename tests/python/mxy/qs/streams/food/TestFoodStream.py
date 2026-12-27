#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.food.FoodStream and StreamRegistry discovery."""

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

from mxy import qs  # noqa: E402  # Paths, Stream
from mxy.qs import cli  # noqa: E402  # StreamRegistry
from mxy.qs.streams import food  # noqa: E402  # FoodStream


class TestFoodStream(unittest.TestCase):
    """Verify FoodStream lifecycle, source resolution, and StreamRegistry wiring."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs + sibling metafood workspace inside temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _writeSampleExport(target: Path, scope: str = "wade") -> Path:
        """Write a two-line MetaFood JSONL export file for pipeline tests."""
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
                "total_grams": 900.0,
                "meal_count": 3,
                "totals": {"kcal": 2180.0, "protein_g": 148.0},
                "logical_id": f"food:{scope}:2026-10-05:day",
            },
        ]
        target.write_text(
            "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
        )
        return target

    def test_discoverSources(self) -> None:
        """Resolve WMC_FOOD_EXPORT_DIR, qs/data/raw/food, and sibling exports."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            env_dir = (Path(tmp).resolve() / "custom_food").resolve()
            env_dir.mkdir()
            raw_dir = paths.rawDir("food")
            raw_dir.mkdir(parents=True)
            sib_dir = paths.projects_root / "food" / "data" / "exports"
            sib_dir.mkdir(parents=True)

            st = food.FoodStream(
                paths=paths, environ={food.FoodStream.ENV_EXPORT_DIR: str(env_dir)}
            )
            found = st.discoverSources()
            self.assertEqual(found, [env_dir, raw_dir.resolve(), sib_dir.resolve()])

    def test_runPipeline(self) -> None:
        """Execute getRaw -> splitRaw -> cleanRaw end-to-end into Tier-1/Tier-2."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            exp_p = paths.projects_root / "food" / "data" / "exports" / "food_wade.jsonl"
            self._writeSampleExport(exp_p, scope="wade")
            st = food.FoodStream(
                paths=paths,
                environ={},
                clock_fn=lambda: "2026-12-22T18:00:00Z",
            )
            res = st.runPipeline(includeClean=True, tz="UTC")
            self.assertEqual(res["stream"], "food")
            self.assertEqual(res["raw"]["novel"], 2)
            self.assertEqual(res["intermediary"]["days_updated"], 1)
            self.assertEqual(res["intermediary"]["events_upserted"], 2)
            self.assertTrue(res["canonical"]["ready"])

            summary = st.stats(scope="wade")
            self.assertEqual(summary["tier1"]["record_count"], 2)
            self.assertEqual(summary["tier2"]["wade"]["meal_events"], 1)
            self.assertEqual(summary["tier2"]["wade"]["day_events"], 1)

            hits = st.search("protein_oats", scope="wade")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["date_ymd"], "2026-10-05")

    def test_splitRaw_dryrun(self) -> None:
        """Count projected records on dry_run without creating Tier-2 ledgers."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            exp_p = paths.rawDir("food") / "food.jsonl"
            self._writeSampleExport(exp_p, scope="default")
            st = food.FoodStream(paths=paths, environ={})
            st.getRaw(tz="UTC")
            dry = st.splitRaw(dry_run=True)
            self.assertTrue(dry["dry_run"])
            self.assertEqual(dry["events_upserted"], 2)
            self.assertEqual(paths.streamScopes("food"), [])

    def test_flow_registry(self) -> None:
        """Verify StreamRegistry dynamically auto-discovers FoodStream."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            reg = cli.StreamRegistry(paths=paths)
            found = reg.discover(refresh=True)
            self.assertIn("food", found, sorted(found.keys()))
            self.assertEqual(found["food"]["class_name"], "FoodStream")
            self.assertEqual(found["food"]["scope_kind"], "account")
            inst = reg.instantiate("food")
            self.assertIsInstance(inst, qs.Stream)
            self.assertEqual(inst.streamName(), "food")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps FoodStream cleanly."""
        importlib.import_module("mxy.qs.streams.food.FoodStream")
        self.assertTrue(isinstance(food.FoodStream, type))


if __name__ == "__main__":
    unittest.main()
