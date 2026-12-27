#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.quota.QuotaFormatter."""

import ast
import datetime
import inspect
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
from mxy.qs.takeout.gemini import model, quota, store  # noqa: E402  # Chat, Prompt, Response, Turn, QuotaFormatter, QuotaReporter, IntermediaryStore


class TestQuotaFormatter(unittest.TestCase):
    """Verify <=80-col ASCII quota formatting, per-model/chat cards, and bounds."""

    FIXED_NOW = datetime.datetime(
        2026, 12, 6, 18, 0, 0, tzinfo=datetime.timezone.utc
    ).timestamp()

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[:120]!r})"

    @staticmethod
    def _makePaths(tmp_dir: str) -> Any:
        """Create isolated Paths inside a resolved temporary workspace."""
        root = Path(tmp_dir).resolve() / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @classmethod
    def _seedChats(cls, paths: Any) -> None:
        """Seed multi-provider and multi-model chats into IntermediaryStore."""
        istore = store.IntermediaryStore(paths, "wade")
        t_gem = model.Turn(
            chat_id="c_gem_qf1",
            timestamp_iso="2026-12-06T12:00:00Z",
            timestamp_utc="2026-12-06T12:00:00Z",
            timestamp_epoch=cls.FIXED_NOW - 3600.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt(
                "[XHIGH]\nAnalyze Gemini token window",
                token_count=90_000,
                token_count_source="rust_tokenizer",
            ),
            response=model.Response(
                "Gemini window verified.",
                code_block_count=0,
                capture_channels=[],
                emitted_files=[],
                token_count=4_000,
                token_count_source="rust_tokenizer",
            ),
            turn_index=1,
            prompt_tokens=90_000,
            response_tokens=4_000,
            total_tokens=94_000,
            token_count_source="rust_tokenizer",
            provider="gemini",
            model_slug="gemini-4-neon",
        )
        t_cld = model.Turn(
            chat_id="c_cld_qf1",
            timestamp_iso="2026-12-06T13:00:00Z",
            timestamp_utc="2026-12-06T13:00:00Z",
            timestamp_epoch=cls.FIXED_NOW - 1800.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt(
                "[MED]\nAnalyze Claude token window",
                token_count=20_000,
                token_count_source="rust_tokenizer",
            ),
            response=model.Response(
                "Claude window verified.",
                code_block_count=0,
                capture_channels=[],
                emitted_files=[],
                token_count=2_000,
                token_count_source="rust_tokenizer",
            ),
            turn_index=1,
            prompt_tokens=20_000,
            response_tokens=2_000,
            total_tokens=22_000,
            token_count_source="rust_tokenizer",
            provider="claude",
        )
        istore.upsertChats(
            [
                model.Chat(
                    "c_gem_qf1",
                    account="wade",
                    title="qs: \x60Gem\x60 $100 \u2014 Window",
                    turns=[t_gem],
                ),
                model.Chat(
                    "c_cld_qf1",
                    account="wade",
                    title="qs: Claude Window",
                    turns=[t_cld],
                    provider="claude",
                ),
            ],
            record_provenance=False,
        )

    def test_fmtTok(self) -> None:
        """Format raw, k-scaled, and M-scaled token counts in <=6 chars."""
        qf = quota.QuotaFormatter
        self.assertEqual(qf.fmtTok(0), "0")
        self.assertEqual(qf.fmt_tok(9500), "9500")
        self.assertEqual(qf.fmtTok(12_500), "12.5k")
        self.assertEqual(qf.fmtTok(250_000), "250k")
        self.assertEqual(qf.fmtTok(2_450_000), "2.45M")
        self.assertEqual(qf.fmtTok(125_000_000), "125M")

    def test_formatReport(self) -> None:
        """Render multi-provider, dual visible/calibrated costs, and ROI <=80 cols."""
        qf = quota.QuotaFormatter
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedChats(paths)
            rep = quota.QuotaReporter(
                paths=paths, clock_fn=lambda: self.FIXED_NOW
            ).analyze(days=7.0)
            rendered = qf.formatReport(rep, verbose=True)
            for req in (
                "Verified Visible-Token Cost:",
                "Calibrated Thinking-Adjusted API Cost:",
                "Tier Split & KV Disc:",
                "Provider Breakdown:",
                "gemini",
                "claude",
                "Gear Breakdown:",
                "XHIGH",
                "Daily Chronological Rollup:",
                "Weekly Quota Glidepath (90% Cap = 12.86%/d",
                "Subscription Tier ROI",
                "Column & Metric Legend (--verbose):",
            ):
                self.assertTrue(req in rendered, self._diag(rendered, req))
            for bad in (chr(96), chr(36), "\u2014"):
                self.assertTrue(
                    bad not in rendered, self._diag(rendered, bad, want=False)
                )
            for line in rendered.splitlines():
                self.assertLessEqual(len(line), 80, line)

    def test_renderGlidepath(self) -> None:
        """Render Day 1..7 weekly glidepath, carryover, and capacity <=80 cols."""
        qf = quota.QuotaFormatter
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedChats(paths)
            rep = quota.QuotaReporter(
                paths=paths, clock_fn=lambda: self.FIXED_NOW
            ).analyze(days=7.0, weekly_pct=42.5, five_hour_pct=25.0)
            lines = qf.render_weekly_glidepath(rep)
            joined = "\n".join(lines)
            for req in (
                "Weekly Quota Glidepath (90% Cap = 12.86%/d",
                "Act 42.5%",
                "D1 ",
                "D7 ",
                "4-neon MED",
                "4-neon HIGH",
                "4-carbon HIGH",
            ):
                self.assertTrue(req in joined, self._diag(joined, req))
            for ln in lines:
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue(
                    chr(96) not in ln and chr(36) not in ln and "\u2014" not in ln,
                    ln,
                )

    def test_renderByModel(self) -> None:
        """Render <=80-col per-model Gemini 4 and local farm breakdown."""
        qf = quota.QuotaFormatter
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedChats(paths)
            rep = quota.QuotaReporter(
                paths=paths, clock_fn=lambda: self.FIXED_NOW
            ).analyze(days=7.0, by_model=True)
            txt = qf.formatReport(rep)
            for req in ("Per-Model Gemini 4 & Farm Breakdown:", "gemini-4-neon"):
                self.assertTrue(req in txt, self._diag(txt, req))
            for ln in txt.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue(chr(96) not in ln and chr(36) not in ln, ln)

    def test_renderByChat(self) -> None:
        """Render <=80-col ranked per-chat dual-cost AI Studio table."""
        qf = quota.QuotaFormatter
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedChats(paths)
            rep = quota.QuotaReporter(
                paths=paths, clock_fn=lambda: self.FIXED_NOW
            ).analyze(days=7.0, by_chat=True)
            txt = qf.formatReport(rep)
            for req in ("Ranked Per-Chat AI Studio Costs", "Vis KV", "KV USD"):
                self.assertTrue(req in txt, self._diag(txt, req))
            for ln in txt.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue(chr(96) not in ln and chr(36) not in ln, ln)

    def test_renderChatTurns(self) -> None:
        """Render <=80-col multi-chat Turn 1..N cost cards and sub shares."""
        qf = quota.QuotaFormatter
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedChats(paths)
            multi_rep = quota.QuotaReporter(
                paths=paths, clock_fn=lambda: self.FIXED_NOW
            ).chatCosts("c_gem_qf1,c_cld_qf1")
            turns_txt = qf.renderChatTurns(multi_rep, verbose=True)
            for req in (
                "Single-Chat AI Studio Cost: c_gem_qf1",
                "Verified Visible-Token Cost:",
                "Calibrated Thinking-Adjusted API Cost:",
                "Tier Split & KV Disc:",
                "Pro20",
                "Ult100",
                "Combined (2 chats",
            ):
                self.assertTrue(req in turns_txt, self._diag(turns_txt, req))
            for ln in turns_txt.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue(chr(96) not in ln and chr(36) not in ln, ln)

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify snake_case aliases and QuotaFormatter AST granularity."""
        qf = quota.QuotaFormatter
        for alias in (
            "fmt_tok",
            "render_provider_breakdown",
            "render_by_model",
            "render_windows_and_daily",
            "render_cost_and_roi_tables",
            "render_by_chat",
            "render_chat_turns",
            "render_weekly_glidepath",
            "format_report",
        ):
            self.assertTrue(callable(getattr(qf, alias)), alias)

        src = Path(inspect.getsourcefile(qf) or "").read_text(encoding="utf-8")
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
