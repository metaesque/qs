#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.quota.WeeklyGlidepathCalculator."""

import datetime
import json
from pathlib import Path
import sys
import tempfile
from typing import Any
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[7]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths
from mxy.qs.takeout.gemini import quota  # noqa: E402  # WeeklyGlidepathCalculator


class TestWeeklyGlidepathCalculator(unittest.TestCase):
    """Verify 168-hour weekly glidepath, carryover, snapshots, and capacity."""

    TZ_MST = datetime.timezone(datetime.timedelta(hours=-7))

    @staticmethod
    def _makePaths(tmp_dir: str) -> Any:
        """Create isolated Paths rooted in a resolved temporary workspace."""
        root = Path(tmp_dir).resolve() / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        (root / "tasks" / "data").mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    def test_parseAnchor_default(self) -> None:
        """Parse default Tue 22:32 and full weekday reset anchors."""
        calc = quota.WeeklyGlidepathCalculator
        res = calc.parseAnchor()
        self.assertEqual(res["weekday"], 1)
        self.assertEqual(res["hour"], 22)
        self.assertEqual(res["minute"], 32)
        self.assertEqual(res["anchor_label"], "Tue 22:32")

        sun = calc.parseAnchor("Sunday 08:05")
        self.assertEqual(sun["weekday"], 6)
        self.assertEqual(sun["anchor_label"], "Sun 08:05")

    def test_parseAnchor_invalid(self) -> None:
        """Reject malformed weekday or out-of-range clock anchors."""
        calc = quota.WeeklyGlidepathCalculator
        with self.assertRaises(ValueError):
            calc.parseAnchor("Funday 10:00")
        with self.assertRaises(ValueError):
            calc.parseAnchor("Tue 25:00")

    def test_cycleWindow_midweek(self) -> None:
        """Compute elapsed hours and active day 3.5 days after Tue 22:32."""
        calc = quota.WeeklyGlidepathCalculator
        now_dt = datetime.datetime(2026, 12, 19, 10, 32, tzinfo=self.TZ_MST)
        win = calc.cycleWindow(
            now_epoch=now_dt.timestamp(),
            reset_anchor="Tue 22:32",
            tzinfo=self.TZ_MST,
        )
        self.assertAlmostEqual(win["elapsed_hours"], 84.0, places=2)
        self.assertAlmostEqual(win["remaining_hours"], 84.0, places=2)
        self.assertEqual(win["active_day"], 4)
        self.assertTrue(
            "2026-12-15T22:32" in win["cycle_start_iso"],
            f"Unexpected start {win['cycle_start_iso']!r}",
        )

    def test_cycleWindow_rollover(self) -> None:
        """Wrap to prior week when current time is before Tuesday 22:32."""
        calc = quota.WeeklyGlidepathCalculator
        before = datetime.datetime(2026, 12, 15, 22, 0, tzinfo=self.TZ_MST)
        win = calc.cycleWindow(
            now_epoch=before.timestamp(),
            reset_anchor="Tue 22:32",
            tzinfo=self.TZ_MST,
        )
        self.assertEqual(win["active_day"], 7)
        self.assertAlmostEqual(win["remaining_hours"], 32.0 / 60.0, places=2)
        self.assertTrue(
            "2026-12-08T22:32" in win["cycle_start_iso"],
            f"Unexpected start {win['cycle_start_iso']!r}",
        )

    def test_loadSnapshot(self) -> None:
        """Read scraped weekly and 5h snapshot from todo state fallback."""
        calc = quota.WeeklyGlidepathCalculator
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            state_p = (
                Path(paths.projects_root)
                / "tasks"
                / "data"
                / ".sync_todos_state.json"
            )
            state_p.write_text(
                json.dumps(
                    {
                        "quotaSnapshot": {
                            "weeklyPct": 34.5,
                            "fiveHourPct": 22.0,
                            "weeklyResetAt": "2026-12-22T22:32:00-07:00",
                        }
                    }
                ),
                encoding="utf-8",
            )
            snap = calc.loadSnapshot(paths)
            self.assertTrue(snap["found"])
            self.assertAlmostEqual(snap["weekly_pct"] or 0.0, 34.5, places=2)
            self.assertAlmostEqual(snap["five_hour_pct"] or 0.0, 22.0, places=2)
            self.assertEqual(
                snap["source_rel_path"], "tasks/data/.sync_todos_state.json"
            )

    def test_loadBurnRates(self) -> None:
        """Load per-tier batch burn rates from qs/data/quota_calibration.json."""
        calc = quota.WeeklyGlidepathCalculator
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            cal_p = paths.dataDir() / "quota_calibration.json"
            cal_p.write_text(
                json.dumps(
                    {
                        "by_slug_gear": {
                            "4-neon:MED": {
                                "usage_pct_per_batch": 1.2,
                                "weekly_pct_per_batch": 0.4,
                                "calibration_basis": "empirical_delta",
                            },
                            "4-neon:HIGH": {
                                "usage_pct_per_batch": 2.0,
                                "calibration_basis": "peak_window_proxy",
                            },
                            "4-carbon:HIGH": {
                                "usage_pct_per_batch": 4.0,
                                "calibration_basis": "empirical_delta",
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )
            loaded = calc.loadBurnRates(paths)
            self.assertEqual(loaded["source"], "qs/data/quota_calibration.json")
            rates = loaded["rates"]
            self.assertAlmostEqual(
                rates["4-neon:MED"]["weekly_pct_per_batch"], 0.4, places=3
            )
            self.assertAlmostEqual(
                rates["4-neon:HIGH"]["weekly_pct_per_batch"], 0.5, places=3
            )
            self.assertAlmostEqual(
                rates["4-carbon:HIGH"]["five_hour_pct_per_batch"], 4.0, places=3
            )

    def test_buildSchedule(self) -> None:
        """Compute Day 1..7 target vs. token-weighted actual and carryover."""
        calc = quota.WeeklyGlidepathCalculator
        now_dt = datetime.datetime(2026, 12, 18, 22, 32, tzinfo=self.TZ_MST)
        win = calc.cycleWindow(
            now_epoch=now_dt.timestamp(), tzinfo=self.TZ_MST
        )
        rollups = [
            {"date_ymd": "2026-12-15", "total_tokens": 100_000},
            {"date_ymd": "2026-12-16", "total_tokens": 100_000},
            {"date_ymd": "2026-12-17", "total_tokens": 200_000},
            {"date_ymd": "2026-12-18", "total_tokens": 0},
        ]
        sched = calc.buildSchedule(
            win, cap_pct=90.0, actual_weekly_pct=30.0, daily_rollups=rollups
        )
        self.assertEqual(len(sched), 7)
        self.assertAlmostEqual(sched[0]["target_raw_pct"], 12.86, places=2)
        self.assertAlmostEqual(sched[6]["target_raw_pct"], 90.0, places=2)
        active = sched[win["active_day"] - 1]
        self.assertEqual(active["status"], "active")
        self.assertAlmostEqual(active["actual_raw_pct"] or 0.0, 30.0, places=2)
        self.assertGreater(active["carryover_pct"] or 0.0, 0.0)

    def test_batchCapacity(self) -> None:
        """Compute remaining Neon MED/HIGH and Carbon HIGH batch counts."""
        calc = quota.WeeklyGlidepathCalculator
        rates = {
            "source": "test",
            "rates": {
                "4-neon:MED": {
                    "weekly_pct_per_batch": 0.5,
                    "five_hour_pct_per_batch": 1.0,
                    "basis": "empirical_delta",
                },
                "4-neon:HIGH": {
                    "weekly_pct_per_batch": 1.0,
                    "five_hour_pct_per_batch": 2.0,
                    "basis": "empirical_delta",
                },
                "4-carbon:HIGH": {
                    "weekly_pct_per_batch": 2.0,
                    "five_hour_pct_per_batch": 4.0,
                    "basis": "empirical_delta",
                },
            },
        }
        cap = calc.batchCapacity(
            remaining_weekly_pct=40.0,
            burn_rates=rates,
            five_hour_pct=60.0,
            five_hour_cap_pct=80.0,
        )
        by_key = {row["key"]: row for row in cap}
        self.assertEqual(by_key["4-neon:MED"]["remaining_weekly_batches"], 80)
        self.assertEqual(by_key["4-neon:MED"]["remaining_five_hour_batches"], 20)
        self.assertEqual(by_key["4-neon:HIGH"]["remaining_weekly_batches"], 40)
        self.assertEqual(by_key["4-carbon:HIGH"]["remaining_weekly_batches"], 20)
        self.assertEqual(
            by_key["4-carbon:HIGH"]["remaining_five_hour_batches"], 5
        )

    def test_calculate_overrides(self) -> None:
        """Honor explicit weekly_pct and five_hour_pct overrides end-to-end."""
        calc_cls = quota.WeeklyGlidepathCalculator
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            now_dt = datetime.datetime(2026, 12, 19, 10, 32, tzinfo=self.TZ_MST)
            calc = calc_cls(
                paths=paths,
                clock_fn=lambda: now_dt.timestamp(),
                tzinfo=self.TZ_MST,
            )
            res = calc.calculate(weekly_pct=40.0, five_hour_pct=30.0)
            self.assertEqual(res["cap_pct"], 90.0)
            self.assertEqual(res["daily_budget_display_pct"], 12.86)
            self.assertAlmostEqual(res["pro_rata_target_pct"], 45.0, places=2)
            self.assertAlmostEqual(res["carryover_pct"] or 0.0, 5.0, places=2)
            self.assertAlmostEqual(
                res["remaining_usable_pct"] or 0.0, 50.0, places=2
            )
            self.assertEqual(res["weekly_source"], "cli_override")
            self.assertEqual(len(res["schedule"]), 7)
            self.assertEqual(len(res["capacity"]), 3)

    def test_calculate_unmeasured(self) -> None:
        """Return clean unmeasured glidepath when no snapshot or override exists."""
        calc_cls = quota.WeeklyGlidepathCalculator
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            now_dt = datetime.datetime(2026, 12, 17, 10, 32, tzinfo=self.TZ_MST)
            calc = calc_cls(
                paths=paths,
                clock_fn=lambda: now_dt.timestamp(),
                tzinfo=self.TZ_MST,
            )
            res = calc.calculate()
            self.assertEqual(res["weekly_source"], "unmeasured")
            self.assertIsNone(res["actual_weekly_pct"])
            self.assertIsNone(res["carryover_pct"])
            self.assertIsNone(res["remaining_usable_pct"])
            with self.assertRaises(ValueError):
                calc.calculate(cap_pct=0.0)
            with self.assertRaises(ValueError):
                calc.calculate(weekly_pct=105.0)


if __name__ == "__main__":
    unittest.main()
