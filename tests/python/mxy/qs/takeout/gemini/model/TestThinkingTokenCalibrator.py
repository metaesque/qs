#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.model.ThinkingTokenCalibrator."""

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

from mxy.qs import takeout  # noqa: E402  # Attachment
from mxy.qs.takeout.gemini import model, quota  # noqa: E402  # Prompt, Response, ThinkingTokenCalibrator, Turn, CostCalibrator, QuotaReporter, QuotaWindowReporter


class TestThinkingTokenCalibrator(unittest.TestCase):
    """Verify model-family stopwatch calibration, summary floors, and >200k splits."""

    BASE_EP = datetime.datetime(
        2026, 12, 12, 12, 0, 0, tzinfo=datetime.timezone.utc
    ).timestamp()

    @classmethod
    def _mkTurn(
        cls,
        idx: int = 1,
        p_tok: int = 20_000,
        t_tok: int = 0,
        r_tok: int = 1_000,
        thought_sec: Optional[float] = None,
        thinking_md: Optional[str] = None,
        sent_ms: Optional[int] = None,
        first_ms: Optional[int] = None,
        done_ms: Optional[int] = None,
        model_slug: Optional[str] = None,
    ) -> Any:
        """Build a deterministic Turn fixture for ThinkingTokenCalibrator tests."""
        ep = cls.BASE_EP + idx * 60.0
        iso = datetime.datetime.fromtimestamp(ep, tz=datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )
        return model.Turn(
            chat_id="c_ttc",
            timestamp_iso=iso,
            timestamp_utc=iso,
            timestamp_epoch=ep,
            date_ymd=iso[ : 10],
            prompt=model.Prompt("[HIGH]\nDesign audit", token_count=p_tok, token_count_source="rust_tokenizer"),
            response=model.Response("Output.", token_count=r_tok, token_count_source="rust_tokenizer"),
            turn_index=idx,
            thinking_markdown=thinking_md,
            thought_duration_sec=thought_sec,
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

    def test_resolveFamily(self) -> None:
        """Verify 4 Carbon, 4 Neon, 4 Hydrogen, local-farm, and unverified routing."""
        ttc = model.ThinkingTokenCalibrator
        self.assertEqual(ttc.resolveFamily("4 Carbon"), "4-carbon")
        self.assertEqual(ttc.resolveFamily("4-carbon"), "4-carbon")
        self.assertEqual(ttc.resolve_family("gemini-4-neon"), "4-neon")
        self.assertEqual(ttc.resolveFamily("4 Neon"), "4-neon")
        self.assertEqual(ttc.resolveFamily("4 Hydrogen"), "4-hydrogen")
        self.assertEqual(ttc.resolveFamily("4-hydrogen"), "4-hydrogen")
        self.assertEqual(ttc.resolveFamily("llama-4-scout-109b"), "local-farm")
        self.assertEqual(ttc.resolveFamily("gemini-unverified"), "unverified")
        self.assertEqual(ttc.resolveFamily(None), "unverified")
        self.assertEqual(ttc.normGear("xhigh"), "XHIGH")
        self.assertEqual(ttc.norm_gear("unknown"), "NONE")

    def test_calibrateTurn(self) -> None:
        """Compare 4 Carbon vs 4 Neon vs 4 Hydrogen stopwatch and summary scaling."""
        ttc = model.ThinkingTokenCalibrator
        t_carb = self._mkTurn(
            t_tok=180,
            r_tok=1_200,
            thought_sec=12.0,
            thinking_md="- Step 1\n- Step 2\n- Step 3\n- Step 4",
            model_slug="gemini-4-carbon",
        )
        c_est = ttc.calibrateTurn(t_carb, "HIGH", 50_000, tok_per_sec=75.0)
        self.assertEqual(c_est["model_family"], "4-carbon")
        self.assertEqual(c_est["calibration_basis"], "thought_duration_sec")
        self.assertGreater(c_est["calibrated_thinking_tokens"], 1_000)
        self.assertGreater(c_est["summary_floor_tokens"], 180)

        t_neon = self._mkTurn(
            t_tok=220,
            r_tok=900,
            thinking_md="- Outline A\n- Outline B\n- Outline C",
            model_slug="gemini-4-neon",
        )
        n_est = ttc.calibrateTurn(t_neon, "MED", 30_000, tok_per_sec=110.0)
        self.assertEqual(n_est["model_family"], "4-neon")
        self.assertEqual(n_est["calibration_basis"], "thought_summary_scaled")
        self.assertGreater(n_est["calibrated_thinking_tokens"], 220)

        t_hyd = self._mkTurn(
            t_tok=80,
            r_tok=400,
            sent_ms=1_000,
            first_ms=4_500,
            done_ms=6_000,
            model_slug="gemini-4-hydrogen",
        )
        h_est = ttc.calibrate_turn(t_hyd, "LOW", 20_000, tok_per_sec=180.0)
        self.assertEqual(h_est["model_family"], "4-hydrogen")
        self.assertEqual(h_est["calibration_basis"], "ttft_stopwatch")
        self.assertGreater(h_est["calibrated_thinking_tokens"], 80)

    def test_splitTierCosts(self) -> None:
        """Verify <=200k vs >200k cost splits and implicit KV-cache discounts."""
        cc = quota.CostCalibrator
        le_row = cc.priceTurn(
            delta_input_tokens=20_000,
            cached_prefix_tokens=80_000,
            visible_output_tokens=2_000,
            calibrated_output_tokens=5_000,
            gap_sec=0.0,
            model_slug="gemini-4-carbon",
        )
        self.assertEqual(le_row["tier_slug"], "<=200k")
        self.assertGreater(le_row["implicit_kv_discount_usd"], 0.25)
        self.assertGreater(le_row["thinking_tax_usd"], 0.0)
        self.assertEqual(le_row["verified_visible_usd"], le_row["kv_cached_visible_usd"])
        self.assertEqual(le_row["calibrated_thinking_usd"], le_row["kv_cached_calibrated_usd"])
        self.assertGreater(le_row["le_200k_kv_calibrated_usd"], 0.0)
        self.assertEqual(le_row["gt_200k_kv_calibrated_usd"], 0.0)

        gt_row = cc.priceTurn(
            delta_input_tokens=30_000,
            cached_prefix_tokens=210_000,
            visible_output_tokens=2_000,
            calibrated_output_tokens=6_000,
            gap_sec=0.0,
            model_slug="gemini-4-neon",
        )
        self.assertEqual(gt_row["tier_slug"], ">200k")
        self.assertEqual(gt_row["tier_multiplier"], 2.0)
        self.assertEqual(gt_row["le_200k_kv_calibrated_usd"], 0.0)
        self.assertGreater(gt_row["gt_200k_kv_calibrated_usd"], gt_row["gt_200k_kv_visible_usd"])

    def test_attachmentExt(self) -> None:
        """Resolve lowercase extension from canonical_ext or filename fields."""
        ttc = model.ThinkingTokenCalibrator
        by_canon = takeout.Attachment(href="blob", canonical_ext=".M4A")
        self.assertEqual(ttc.attachmentExt(by_canon), ".m4a")
        by_href = takeout.Attachment(href="chunk_01.MP3")
        self.assertEqual(ttc.attachment_ext(by_href), ".mp3")
        no_ext = takeout.Attachment(href="README")
        self.assertEqual(ttc.attachmentExt(no_ext), "")

    def test_parseAudioSpanSec(self) -> None:
        """Parse chunk duration spans and reject reversed or missing spans."""
        ttc = model.ThinkingTokenCalibrator
        self.assertEqual(
            ttc.parseAudioSpanSec("meeting_00h30m00s_to_01h00m00s.m4a"),
            1800.0,
        )
        self.assertEqual(
            ttc.parse_audio_span_sec("clip_00h00m00s_to_00h05m30s.opus"),
            330.0,
        )
        self.assertIsNone(ttc.parseAudioSpanSec("bad_01h00m00s_to_00h30m00s.m4a"))
        self.assertIsNone(ttc.parseAudioSpanSec("plain_notes.m4a"))

    def test_estimateAudioTokens(self) -> None:
        """Estimate 32-tok/sec audio tokens from span or bytes/128 fallback."""
        ttc = model.ThinkingTokenCalibrator
        span_att = takeout.Attachment(
            href="rec_00h30m00s_to_01h00m00s.m4a", size_bytes=7_200_000
        )
        self.assertEqual(ttc.estimateAudioTokens(span_att), 57_600)

        span_nosize = takeout.Attachment(
            href="rec_00h00m00s_to_00h10m00s.aac", size_bytes=None
        )
        self.assertEqual(ttc.estimate_audio_tokens(span_nosize), 19_200)

        for ext in (".mp3", ".wav", ".ogg", ".opus"):
            fb_att = takeout.Attachment(href=f"voice{ext}", size_bytes=12_800)
            self.assertEqual(ttc.estimateAudioTokens(fb_att), 100, ext)

        empty_aud = takeout.Attachment(href="empty.m4a", size_bytes=None)
        self.assertEqual(ttc.estimateAudioTokens(empty_aud), 0)
        text_att = takeout.Attachment(href="notes.txt", size_bytes=4_000)
        self.assertIsNone(ttc.estimateAudioTokens(text_att))

    def test_flow_reexports_ast_bounds(self) -> None:
        """Verify quota.ThinkingTokenCalibrator, QuotaWindowReporter, and AST bounds."""
        self.assertIs(quota.ThinkingTokenCalibrator, model.ThinkingTokenCalibrator)
        self.assertIs(quota.QuotaWindowReporter, quota.QuotaReporter)
        self.assertTrue("ThinkingTokenCalibrator" in getattr(quota, "__all__", ()))
        self.assertTrue("QuotaWindowReporter" in getattr(quota, "__all__", ()))

        src = Path(
            inspect.getsourcefile(model.ThinkingTokenCalibrator) or ""
        ).read_text(encoding="utf-8")
        tree = ast.parse(src)
        pub_methods = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 650, node.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 65, node.name)
                if not node.name.startswith("_"):
                    pub_methods += 1
        self.assertLessEqual(pub_methods, 12)


if __name__ == "__main__":
    unittest.main()
