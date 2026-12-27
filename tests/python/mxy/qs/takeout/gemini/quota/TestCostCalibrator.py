#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.quota.CostCalibrator."""

import importlib
import ast
import datetime
import inspect
from pathlib import Path
import sys
from typing import Any, Optional
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[7]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs.takeout.gemini import model, quota  # noqa: E402  # Chat, Prompt, Response, Turn, CostCalibrator


class TestCostCalibrator(unittest.TestCase):
    """Verify CostCalibrator Option 1B methods, Gemini 4 rate cards, and shims."""

    BASE_EP = datetime.datetime(
        2026, 12, 5, 12, 0, 0, tzinfo=datetime.timezone.utc
    ).timestamp()

    @classmethod
    def _mkTurn(
        cls,
        cid: str,
        idx: int,
        offset_sec: float,
        p_tok: int = 1_000,
        t_tok: int = 0,
        r_tok: int = 500,
        thought_sec: Optional[float] = None,
        sent_ms: Optional[int] = None,
        first_ms: Optional[int] = None,
        done_ms: Optional[int] = None,
        model_slug: Optional[str] = None,
    ) -> Any:
        """Build a deterministic Turn fixture with optional stopwatch fields."""
        ep = cls.BASE_EP + float(offset_sec)
        iso = datetime.datetime.fromtimestamp(
            ep, tz=datetime.timezone.utc
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        p_obj = model.Prompt(
            "[HIGH] Analyze design",
            token_count=p_tok,
            token_count_source="rust_tokenizer",
        )
        r_obj = model.Response(
            "Structured output.",
            code_block_count=0,
            capture_channels=[],
            emitted_files=[],
            token_count=r_tok,
            token_count_source="rust_tokenizer",
        )
        return model.Turn(
            chat_id=cid,
            timestamp_iso=iso,
            timestamp_utc=iso,
            timestamp_epoch=ep,
            date_ymd=iso[ : 10],
            prompt=p_obj,
            response=r_obj,
            turn_index=idx,
            thinking_markdown=" visible " if t_tok > 0 else None,
            thought_duration_sec=thought_sec,
            capture_source=model.Turn.CAPTURE_GEMX_LIVE,
            prompt_tokens=p_tok,
            thinking_tokens=t_tok,
            response_tokens=r_tok,
            total_tokens=p_tok + t_tok + r_tok,
            token_count_source="rust_tokenizer",
            sent_at_ms=sent_ms,
            first_chunk_at_ms=first_ms,
            completed_at_ms=done_ms,
            model_slug=model_slug,
        )

    @staticmethod
    def _baseRow(turn: Any, gear: str = "HIGH", att_tok: int = 0) -> dict:
        """Build base single-turn telemetry row matching QuotaReporter."""
        p_tok = int(turn.prompt_tokens or 0)
        t_tok = int(turn.thinking_tokens or 0)
        r_tok = int(turn.response_tokens or 0)
        return {
            "account": "operator@example.com",
            "chat_id": turn.chat_id,
            "turn_id": turn.turn_id,
            "turn_index": int(turn.turn_index or 0),
            "timestamp_epoch": float(turn.timestamp_epoch),
            "date_ymd": turn.date_ymd,
            "gear": gear,
            "model_slug": getattr(turn, "model_slug", "gemini-unverified"),
            "attachment_count": 1 if att_tok > 0 else 0,
            "prompt_tokens": p_tok,
            "attachment_tokens": att_tok,
            "thinking_tokens": t_tok,
            "response_tokens": r_tok,
            "total_tokens": p_tok + att_tok + t_tok + r_tok,
        }

    def test_calibrateRate(self) -> None:
        """Verify median tok/sec decode calibration and default prior fallback."""
        cc = quota.CostCalibrator
        t1 = self._mkTurn("c1", 1, 0, r_tok=800, first_ms=2_000, done_ms=12_000)
        t2 = self._mkTurn("c1", 2, 30, r_tok=900, first_ms=1_000, done_ms=10_000)
        res = cc.calibrateRate([t1, t2])
        self.assertEqual(res["source"], "stopwatch_median")
        self.assertAlmostEqual(res["tok_per_sec"], 90.0, places=2)

        fb = cc.calibrate_stream_rate([], default_rate=72.0)
        self.assertEqual(fb["source"], "default_prior")
        self.assertAlmostEqual(fb["tok_per_sec"], 72.0, places=2)

    def test_estimateThinking(self) -> None:
        """Calibrate thinking tokens from thought duration, gear prior, and TTFT."""
        cc = quota.CostCalibrator
        t_th = self._mkTurn("c2", 1, 0, t_tok=250, r_tok=600, thought_sec=10.0)
        est = cc.estimateThinking(t_th, "HIGH", 40_000, tok_per_sec=80.0)
        self.assertEqual(est["calibration_basis"], "thought_duration_sec")
        self.assertEqual(est["calibrated_thinking_tokens"], 800)

        t_xh = self._mkTurn("c2", 3, 60, r_tok=500)
        est_xh = cc.estimateThinking(t_xh, "XHIGH", 10_000, tok_per_sec=75.0)
        self.assertEqual(est_xh["calibration_basis"], "gear_prior")
        self.assertEqual(est_xh["calibrated_thinking_tokens"], 1000)

        t_ttft = self._mkTurn(
            "c2", 2, 30, r_tok=400, sent_ms=1_000, first_ms=12_750, done_ms=18_000
        )
        est_ttft = cc.estimate_turn_thinking(
            t_ttft, "HIGH", 40_000, tok_per_sec=80.0
        )
        self.assertEqual(est_ttft["calibration_basis"], "ttft_stopwatch")
        self.assertEqual(est_ttft["calibrated_thinking_tokens"], 800)

    def test_rateCardFor(self) -> None:
        """Resolve normalized Gemini 4 Carbon rate card and decode speed."""
        cc = quota.CostCalibrator
        carbon = cc.rateCardFor("Gemini 4 Carbon")
        self.assertEqual(carbon["model_slug"], "gemini-4-carbon")
        self.assertAlmostEqual(carbon["input_usd_per_mtok"], 4.00)
        self.assertAlmostEqual(carbon["output_usd_per_mtok"], 20.00)
        self.assertAlmostEqual(carbon["cached_input_usd_per_mtok"], 0.20)
        self.assertAlmostEqual(carbon["default_tok_per_sec"], 75.0)

    def test_priceTurn_models(self) -> None:
        """Verify Gemini 4 95% cache math, Neon 4096 floor, and $0 local farm."""
        cc = quota.CostCalibrator
        p_carb = cc.priceTurn(
            delta_input_tokens=10_000,
            cached_prefix_tokens=100_000,
            visible_output_tokens=2_000,
            calibrated_output_tokens=2_000,
            gap_sec=0.0,
            model_slug="gemini-4-carbon",
        )
        self.assertTrue(p_carb["kv_cache_hit"])
        self.assertAlmostEqual(p_carb["uncached_input_usd"], 0.44, places=6)
        self.assertAlmostEqual(p_carb["kv_cached_input_usd"], 0.06, places=6)
        self.assertAlmostEqual(p_carb["kv_cached_calibrated_usd"], 0.10, places=6)

        neon_below = cc.priceTurn(
            delta_input_tokens=1_000,
            cached_prefix_tokens=3_000,
            visible_output_tokens=1_000,
            calibrated_output_tokens=1_000,
            model_slug="gemini-4-neon",
        )
        self.assertFalse(neon_below["kv_cache_hit"])
        self.assertAlmostEqual(neon_below["kv_cached_input_usd"], 0.012, places=6)

        neon_above = cc.priceTurn(
            delta_input_tokens=1_000,
            cached_prefix_tokens=10_000,
            visible_output_tokens=1_000,
            calibrated_output_tokens=1_000,
            gap_sec=0.0,
            model_slug="gemini-4-neon",
        )
        self.assertTrue(neon_above["kv_cache_hit"])
        self.assertAlmostEqual(neon_above["kv_cached_input_usd"], 0.0045, places=6)

        local_p = cc.priceTurn(
            delta_input_tokens=50_000,
            cached_prefix_tokens=50_000,
            visible_output_tokens=5_000,
            calibrated_output_tokens=5_000,
            model_slug="llama-4-scout-109b",
        )
        self.assertTrue(local_p["is_local_farm"])
        self.assertAlmostEqual(local_p["uncached_calibrated_usd"], 0.0, places=6)
        self.assertAlmostEqual(local_p["kv_cached_calibrated_usd"], 0.0, places=6)

    def test_priceTurn_evicted(self) -> None:
        """Evict KV cache when inter-turn storage exceeds stateless input USD."""
        evicted = quota.CostCalibrator.priceTurn(
            delta_input_tokens=10_000,
            cached_prefix_tokens=100_000,
            visible_output_tokens=1_000,
            calibrated_output_tokens=1_000,
            gap_sec=7_200.0,
        )
        self.assertFalse(evicted["kv_cache_hit"])

    def test_enrichTurns_tiers(self) -> None:
        """Replay Turn 1..N across <=200k and >200k tiers and guard length."""
        cc = quota.CostCalibrator
        t1 = self._mkTurn("c_s", 1, 0, p_tok=80_000, r_tok=5_000, thought_sec=8.0)
        t2 = self._mkTurn("c_s", 2, 90, p_tok=130_000, r_tok=4_000, thought_sec=12.0)
        chat = model.Chat("c_s", turns=[t1, t2])
        rows = cc(default_tok_per_sec=80.0).enrichTurns(
            chat, [self._baseRow(t1), self._baseRow(t2)]
        )
        summary = cc.summarizeRows(rows)
        self.assertEqual(summary["turn_count"], 2)
        self.assertEqual(summary["le_200k_turns"], 1)
        self.assertEqual(summary["gt_200k_turns"], 1)
        self.assertEqual(summary["peak_input_tokens"], 215_000)
        self.assertLess(
            summary["kv_cached_calibrated_usd"],
            summary["uncached_calibrated_usd"],
        )
        with self.assertRaises(ValueError):
            cc().enrichTurns(chat, [self._baseRow(t1)])

    def test_chatSubShares(self) -> None:
        """Compute single-chat API USD share of 20, 100, and 200 USD plans."""
        cc = quota.CostCalibrator
        cost_summary = {
            "uncached_visible_usd": 8.0,
            "uncached_calibrated_usd": 10.0,
            "kv_cached_visible_usd": 3.0,
            "kv_cached_calibrated_usd": 4.0,
            "calibrated_cumulative_tokens": 2_000_000,
        }
        shares = cc.chatSubShares(cost_summary)
        self.assertEqual(
            [s["tier_monthly_usd"] for s in shares], [20.0, 100.0, 200.0]
        )
        self.assertAlmostEqual(shares[0]["kv_pct_of_monthly"], 20.0, places=2)
        self.assertAlmostEqual(
            shares[0]["uncached_pct_of_monthly"], 50.0, places=2
        )

    def test_normPlanSpecs(self) -> None:
        """Normalize numeric tiers and custom (label, usd) plan specs."""
        specs = quota.CostCalibrator.normPlanSpecs([20.0, ("Custom", 45.0)])
        self.assertEqual(specs, [("AI Pro", 20.0), ("Custom", 45.0)])

    def test_planRoiMatrix(self) -> None:
        """Compute pro-rated 20/99/199 USD plan ROI metrics over span_days."""
        cost_summary = {
            "uncached_visible_usd": 8.0,
            "uncached_calibrated_usd": 10.0,
            "kv_cached_visible_usd": 3.0,
            "kv_cached_calibrated_usd": 4.0,
            "calibrated_cumulative_tokens": 2_000_000,
        }
        roi = quota.CostCalibrator.planRoiMatrix(cost_summary, span_days=15.0)
        self.assertEqual(len(roi), 3)
        self.assertAlmostEqual(roi[0]["prorated_sub_usd"], 10.0, places=4)

    def test_summarizeRows_tiered(self) -> None:
        """Aggregate <=200k/>200k KV splits, implicit discount, and thinking tax."""
        cc = quota.CostCalibrator
        self.assertIs(quota.ThinkingTokenCalibrator, model.ThinkingTokenCalibrator)
        self.assertIs(quota.QuotaWindowReporter, quota.QuotaReporter)

        t1 = self._mkTurn(
            "c_fam", 1, 0, p_tok=90_000, t_tok=200, r_tok=4_000,
            thought_sec=10.0, model_slug="gemini-4-carbon",
        )
        t2 = self._mkTurn(
            "c_fam", 2, 60, p_tok=120_000, t_tok=150, r_tok=3_000,
            thought_sec=8.0, model_slug="gemini-4-carbon",
        )
        chat = model.Chat("c_fam", turns=[t1, t2])
        rows = cc().enrichTurns(chat, [self._baseRow(t1), self._baseRow(t2)])
        summary = cc.summarizeRows(rows)
        self.assertEqual(summary["le_200k_turns"], 1)
        self.assertEqual(summary["gt_200k_turns"], 1)
        self.assertGreater(summary["implicit_kv_discount_usd"], 0.0)
        self.assertGreater(summary["thinking_tax_usd"], 0.0)
        self.assertEqual(
            summary["verified_visible_usd"], summary["kv_cached_visible_usd"]
        )
        self.assertEqual(
            summary["calibrated_thinking_usd"], summary["kv_cached_calibrated_usd"]
        )
        self.assertAlmostEqual(
            summary["le_200k_kv_calibrated_usd"] + summary["gt_200k_kv_calibrated_usd"],
            summary["kv_cached_calibrated_usd"],
            places=3,
        )

    def test_columnLegend(self) -> None:
        """Render <=80-col zero-backtick and zero-dollar glossary lines."""
        for line in quota.CostCalibrator.columnLegend():
            self.assertLessEqual(len(line), 80, line)
            self.assertTrue(chr(96) not in line and chr(36) not in line, line)

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify CostCalibrator honors <=650L class and <=65L method caps."""
        src = Path(
            inspect.getsourcefile(quota.CostCalibrator) or ""
        ).read_text(encoding="utf-8")
        tree = ast.parse(src)
        pub_methods = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 650, node.name
                )
        for node in ast.walk(tree):
            if (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.end_lineno
            ):
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 65, node.name
                )
                if not node.name.startswith("_"):
                    pub_methods += 1
        self.assertLessEqual(pub_methods, 12)


if __name__ == "__main__":
    unittest.main()
