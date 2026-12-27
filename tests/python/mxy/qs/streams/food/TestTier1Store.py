#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.food.Tier1Store."""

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

from mxy.qs.streams import food  # noqa: E402  # Tier1Store


class TestTier1Store(unittest.TestCase):
    """Verify food Tier-1 sharding, cursor resume, rotation, and scope stats."""

    @staticmethod
    def _clock() -> str:
        """Return deterministic UTC ISO-8601 timestamp."""
        return "2026-12-22T18:00:00Z"

    @staticmethod
    def _rec(
        *,
        kind: str = "food_meal",
        scope: str = "wade",
        ymd: str = "2026-10-05",
        hm: str = "08:00",
        meal: str = "breakfast",
        kcal: float = 550.0,
    ) -> str:
        """Serialize one valid MetaFood JSONL record line."""
        return json.dumps(
            {
                "schema_version": 1,
                "record_kind": kind,
                "scope": scope,
                "date_ymd": ymd,
                "time_hm": hm,
                "meal_name": meal,
                "location": "Lethbridge",
                "total_grams": 220.0,
                "totals": {"kcal": kcal, "protein_g": 40.0},
                "logical_id": f"food:{scope}:{ymd}:{meal}",
            }
        )

    def test_ingestSources(self) -> None:
        """Ingest JSONL records into shards and skip unchanged repeat scans."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / "exports" / "food_wade.jsonl"
            src.parent.mkdir(parents=True)
            src.write_text(
                self._rec(meal="breakfast", kcal=520.0)
                + "\n"
                + self._rec(kind="food_day", hm="23:59", meal="daily_total", kcal=2100.0)
                + "\n",
                encoding="utf-8",
            )
            store = food.Tier1Store(root / "cas", clock_fn=self._clock)
            r1 = store.ingestSources([root / "exports"], collect_records=True, tz="UTC")
            self.assertEqual(r1["files_scanned"], 1)
            self.assertEqual(r1["novel"], 2)
            self.assertEqual(r1["meal_records"], 1)
            self.assertEqual(r1["day_records"], 1)
            sha0 = r1["novel_records"][0]["content_sha256"]
            self.assertTrue(store.hasSha(sha0))

            r2 = store.ingestSources([root / "exports"], tz="UTC")
            self.assertEqual(r2["files_skipped"], 1)
            self.assertEqual(r2["novel"], 0)

    def test_ingestSources_resume(self) -> None:
        """Resume appended JSONL export from saved byte_offset watermark."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / "exports" / "food.jsonl"
            src.parent.mkdir(parents=True)
            src.write_text(self._rec(meal="breakfast") + "\n", encoding="utf-8")
            store = food.Tier1Store(root / "cas", clock_fn=self._clock)
            store.ingestSources([src], tz="UTC")

            with src.open("a", encoding="utf-8") as fh:
                fh.write(self._rec(meal="lunch", hm="12:30", kcal=700.0) + "\n")
            r2 = store.ingestSources([src], collect_records=True, tz="UTC")
            self.assertEqual(r2["resumed_files"], 1)
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["novel_records"][0]["meal_name"], "lunch")

    def test_ingestSources_rotate(self) -> None:
        """Detect rotated export file, rescan fully, and deduplicate overlap."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / "exports" / "food.jsonl"
            src.parent.mkdir(parents=True)
            l1 = self._rec(meal="breakfast", kcal=500.0)
            l2 = self._rec(meal="lunch", hm="12:30", kcal=650.0)
            l3 = self._rec(meal="dinner", hm="18:45", kcal=800.0)
            src.write_text(f"{l1}\n{l2}\n", encoding="utf-8")
            store = food.Tier1Store(root / "cas", clock_fn=self._clock)
            store.ingestSources([src], tz="UTC")

            src.write_text(f"{l2}\n{l3}\n", encoding="utf-8")
            r2 = store.ingestSources([src], tz="UTC")
            self.assertEqual(r2["rotated_files"], 1)
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["deduplicated"], 1)

    def test_ingestSources_scope(self) -> None:
        """Filter records by scope without polluting unscoped watermarks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / "exports" / "mixed.jsonl"
            src.parent.mkdir(parents=True)
            src.write_text(
                self._rec(scope="wade", meal="breakfast")
                + "\n"
                + self._rec(scope="guest", meal="lunch", hm="12:30")
                + "\n",
                encoding="utf-8",
            )
            store = food.Tier1Store(root / "cas", clock_fn=self._clock)
            r_wade = store.ingestSources([src], scope="wade", tz="UTC")
            self.assertEqual(r_wade["novel"], 1)
            self.assertEqual(r_wade["filtered_out"], 1)
            self.assertEqual(store.discoveredScopes(), ["wade"])

            r_all = store.ingestSources([src], tz="UTC")
            self.assertEqual(r_all["novel"], 1)
            self.assertEqual(r_all["deduplicated"], 1)
            self.assertEqual(store.discoveredScopes(), ["guest", "wade"])

    def test_ingestSources_dryrun(self) -> None:
        """Report novel counts on dry_run without creating shards or watermarks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / "food.jsonl"
            src.write_text(self._rec() + "\n", encoding="utf-8")
            store = food.Tier1Store(root / "cas", clock_fn=self._clock)
            res = store.ingestSources([src], dry_run=True, tz="UTC")
            self.assertEqual(res["novel"], 1)
            self.assertFalse(store.watermarksPath().is_file())
            self.assertEqual(store.stats()["record_count"], 0)

    def test_recordsByScope(self) -> None:
        """Group stored records chronologically per scope and report stats."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / "food.jsonl"
            src.write_text(
                self._rec(scope="wade", ymd="2026-10-18", meal="dinner", hm="19:00")
                + "\n"
                + self._rec(scope="wade", ymd="2026-10-05", meal="breakfast", hm="08:00")
                + "\n"
                + self._rec(scope="alt", ymd="2026-11-01", kind="food_day", hm="23:59", meal="daily_total")
                + "\n",
                encoding="utf-8",
            )
            store = food.Tier1Store(root / "cas", clock_fn=self._clock)
            store.ingestSources([src], tz="UTC")
            grouped = store.recordsByScope()
            self.assertEqual(list(grouped.keys()), ["alt", "wade"])
            self.assertEqual(
                [r["date_ymd"] for r in grouped["wade"]],
                ["2026-10-05", "2026-10-18"],
            )
            st_w = store.stats(scope="wade")
            self.assertEqual(st_w["record_count"], 2)
            self.assertEqual(st_w["meal_records"], 2)
            self.assertEqual(st_w["day_records"], 0)
            self.assertEqual(st_w["date_min"], "2026-10-05")
            self.assertEqual(st_w["date_max"], "2026-10-18")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps Tier1Store cleanly."""
        importlib.import_module("mxy.qs.streams.food.Tier1Store")
        self.assertTrue(isinstance(food.Tier1Store, type))


if __name__ == "__main__":
    unittest.main()
