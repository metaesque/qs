#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.quota.QuotaSeriesBuilder."""

import ast
import datetime
import inspect
from pathlib import Path
import sys
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[7]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs.takeout.gemini import quota  # noqa: E402  # QuotaSeriesBuilder


class TestQuotaSeriesBuilder(unittest.TestCase):
    """Verify QuotaSeriesBuilder projection, scaling, zero-fill, and ROI math."""

    BASE_EP = datetime.datetime(
        2026, 12, 12, 9, 0, 0, tzinfo=datetime.timezone.utc
    ).timestamp()

    def test_ultraBreakEvenUsd(self) -> None:
        """Verify $6.54/day Ultra break-even calculation for $199/mo plan."""
        self.assertAlmostEqual(
            quota.QuotaSeriesBuilder.ultraBreakEvenUsd(199.0), 6.54, places=2
        )

    def test_niceCeil(self) -> None:
        """Round positive axis maxima up to clean 1/1.5/2/2.5/5/10 grid steps."""
        qsb = quota.QuotaSeriesBuilder
        self.assertAlmostEqual(qsb.niceCeil(0.0, 5.0), 5.0, places=2)
        self.assertAlmostEqual(qsb.niceCeil(215_000.0), 250_000.0, places=1)
        self.assertAlmostEqual(qsb.niceCeil(18.5), 20.0, places=2)

    def test_chooseOutScale(self) -> None:
        """Select visual multiplier for output+thinking overlay scaling."""
        qsb = quota.QuotaSeriesBuilder
        self.assertGreaterEqual(qsb.chooseOutScale(200_000, 5_000), 10)
        self.assertEqual(qsb.chooseOutScale(0, 500), 1)

    def test_buildChatSeries(self) -> None:
        """Verify KV-hit vs miss splits, gap labels, and cumulative USD totals."""
        qsb = quota.QuotaSeriesBuilder
        series = qsb.buildChatSeries({
            "chat_id": "abcd1234567890ef",
            "title": "qs: Series Test",
            "provider": "gemini",
            "turns": [
                {
                    "turn_index": 1,
                    "timestamp_epoch": self.BASE_EP,
                    "cumulative_input_tokens": 50_000,
                    "cached_prefix_tokens": 0,
                    "kv_cache_hit": False,
                    "response_tokens": 2_000,
                    "calibrated_thinking_tokens": 1_000,
                    "kv_cached_calibrated_usd": 0.25,
                    "uncached_calibrated_usd": 0.25,
                },
                {
                    "turn_index": 2,
                    "timestamp_epoch": self.BASE_EP + 7200.0,
                    "inter_turn_gap_sec": 7200.0,
                    "cumulative_input_tokens": 62_000,
                    "cached_prefix_tokens": 52_000,
                    "kv_cache_hit": True,
                    "response_tokens": 3_000,
                    "calibrated_thinking_tokens": 2_000,
                    "kv_cached_calibrated_usd": 0.15,
                    "uncached_calibrated_usd": 0.40,
                },
            ],
        })
        pts = series["points"]
        self.assertEqual(len(pts), 2)
        self.assertEqual(pts[0]["cached_input_tokens"], 0)
        self.assertEqual(pts[1]["cached_input_tokens"], 52_000)
        self.assertEqual(pts[1]["uncached_input_tokens"], 10_000)
        self.assertEqual(pts[1]["gap_label"], "2.0h")
        self.assertAlmostEqual(series["total_kv_usd"], 0.40, places=4)
        self.assertAlmostEqual(series["total_uncached_usd"], 0.65, places=4)

    def test_buildDailySeries(self) -> None:
        """Verify calendar zero-fill and Google AI Ultra net ROI summary."""
        qsb = quota.QuotaSeriesBuilder
        daily = qsb.buildDailySeries({
            "bounds": {
                "start_ymd": "2026-12-10",
                "end_ymd": "2026-12-12",
                "span_days": 3.0,
            },
            "daily_rollups": [
                {
                    "date_ymd": "2026-12-10",
                    "chat_count": 1,
                    "turn_count": 4,
                    "cumulative_input_tokens": 180_000,
                    "cached_prefix_tokens": 120_000,
                    "response_tokens": 8_000,
                    "calibrated_thinking_tokens": 4_000,
                    "kv_cached_calibrated_usd": 9.00,
                    "uncached_calibrated_usd": 18.00,
                },
                {
                    "date_ymd": "2026-12-12",
                    "chat_count": 2,
                    "turn_count": 6,
                    "cumulative_input_tokens": 300_000,
                    "cached_prefix_tokens": 210_000,
                    "response_tokens": 10_000,
                    "calibrated_thinking_tokens": 6_000,
                    "kv_cached_calibrated_usd": 16.00,
                    "uncached_calibrated_usd": 32.00,
                },
            ],
        })
        self.assertEqual(len(daily["points"]), 3)
        self.assertEqual(daily["points"][1]["turn_count"], 0)
        self.assertGreater(daily["roi"]["kv_net_roi_usd"], 0.0)
        self.assertEqual(daily["roi"]["kv_break_even_days"], 2)

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify snake_case aliases and QuotaSeriesBuilder AST granularity."""
        qsb = quota.QuotaSeriesBuilder
        for alias in (
            "ultra_break_even_usd",
            "nice_ceil",
            "choose_out_scale",
            "build_chat_series",
            "build_daily_series",
        ):
            self.assertTrue(callable(getattr(qsb, alias)), alias)

        src = Path(inspect.getsourcefile(qsb) or "").read_text(encoding="utf-8")
        tree = ast.parse(src)
        pub_methods = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 650, node.name
                )
                for item in node.body:
                    if (
                        isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                        and item.end_lineno
                    ):
                        self.assertLessEqual(
                            item.end_lineno - item.lineno + 1, 65, item.name
                        )
                        if not item.name.startswith("_"):
                            pub_methods += 1
                            self.assertLessEqual(len(item.name), 18, item.name)
        self.assertLessEqual(pub_methods, 12)


if __name__ == "__main__":
    unittest.main()
