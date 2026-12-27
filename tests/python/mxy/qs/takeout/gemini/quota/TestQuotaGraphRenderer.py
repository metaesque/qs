#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.quota.QuotaGraphRenderer."""

import ast
import datetime
import inspect
from pathlib import Path
import sys
import tempfile
from typing import Any, Dict, List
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
from mxy.qs.takeout.gemini import model, quota  # noqa: E402  # Chat, Prompt, Response, Turn, CostCalibrator, QuotaGraphRenderer


class TestQuotaGraphRenderer(unittest.TestCase):
    """Verify zero-CDN Per-Chat and Per-Day SVG/HTML quota time-series graphs."""

    BASE_EP = datetime.datetime(
        2026, 12, 10, 14, 0, 0, tzinfo=datetime.timezone.utc
    ).timestamp()

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[ : 120]!r})"

    @staticmethod
    def _makePaths(tmp_dir: str) -> Any:
        """Create isolated Paths rooted in a resolved temporary workspace."""
        root = Path(tmp_dir).resolve() / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @classmethod
    def _buildChatFixture(cls) -> Dict[str, Any]:
        """Construct a 3-turn chat crossing 200k with an overnight gap."""
        specs = (
            (1, 0.0, 90_000, 3_000, 6.0, "HIGH", "gemini-4-carbon"),
            (2, 180.0, 125_000, 4_000, 9.0, "XHIGH", "gemini-4-carbon"),
            (3, 36_000.0, 15_000, 2_500, 3.0, "MED", "gemini-4-neon"),
        )
        turns: List[Any] = []
        base_rows: List[Dict[str, Any]] = []
        for idx, off, p_tok, r_tok, th_sec, gear, slug in specs:
            ep = cls.BASE_EP + off
            iso = datetime.datetime.fromtimestamp(
                ep, tz=datetime.timezone.utc
            ).strftime("%Y-%m-%dT%H:%M:%SZ")
            turn = model.Turn(
                chat_id="9d966e791258f272",
                timestamp_iso=iso,
                timestamp_utc=iso,
                timestamp_epoch=ep,
                date_ymd=iso[ : 10],
                prompt=model.Prompt(
                    f"[{gear}]\nPrompt {idx}",
                    token_count=p_tok,
                    token_count_source="rust_tokenizer",
                ),
                response=model.Response(
                    f"Reply {idx}",
                    token_count=r_tok,
                    token_count_source="rust_tokenizer",
                ),
                turn_index=idx,
                thought_duration_sec=th_sec,
                prompt_tokens=p_tok,
                response_tokens=r_tok,
                total_tokens=p_tok + r_tok,
                token_count_source="rust_tokenizer",
                model_slug=slug,
            )
            turns.append(turn)
            base_rows.append({
                "account": "wade",
                "provider": "gemini",
                "model_slug": slug,
                "chat_id": turn.chat_id,
                "turn_id": turn.turn_id,
                "turn_index": idx,
                "timestamp_epoch": ep,
                "date_ymd": iso[ : 10],
                "gear": gear,
                "attachment_count": 0,
                "prompt_tokens": p_tok,
                "attachment_tokens": 0,
                "thinking_tokens": 0,
                "response_tokens": r_tok,
                "total_tokens": p_tok + r_tok,
            })
        chat = model.Chat(
            "9d966e791258f272",
            account="wade",
            title="qs: Overnight Cost Graph Sprint",
            turns=turns,
        )
        cal = quota.CostCalibrator(default_tok_per_sec=80.0)
        enriched = cal.enrichTurns(chat, base_rows)
        c_sum = cal.summarizeRows(enriched)
        return {
            "account": "wade",
            "provider": "gemini",
            "chat_id": chat.chat_id,
            "title": chat.title(),
            "first_date_ymd": "2026-12-10",
            "last_date_ymd": "2026-12-11",
            "turn_count": len(enriched),
            "cost_summary": c_sum,
            "subscription_shares": cal.chatSubShares(c_sum),
            "turns": enriched,
        }

    @classmethod
    def _buildPortfolioFixture(cls, with_turns: bool = True) -> Dict[str, Any]:
        """Construct a 3-day portfolio report with 1 inactive zero-filled day."""
        detail = cls._buildChatFixture()
        rollup = {
            **detail,
            "date_ymd": "2026-12-11",
            "kv_cached_calibrated_usd": detail["cost_summary"][
                "kv_cached_calibrated_usd"
            ],
            "uncached_calibrated_usd": detail["cost_summary"][
                "uncached_calibrated_usd"
            ],
            "peak_input_tokens": detail["cost_summary"]["peak_input_tokens"],
        }
        if not with_turns:
            rollup.pop("turns", None)
        return {
            "accounts": ["wade"],
            "provider": "all",
            "by_chat": True,
            "bounds": {
                "start_ymd": "2026-12-09",
                "end_ymd": "2026-12-11",
                "span_days": 3.0,
            },
            "cost_models": {
                "kv_cached_calibrated_usd": 18.50,
                "uncached_calibrated_usd": 42.00,
                "uncached_visible_usd": 38.00,
                "kv_cached_visible_usd": 16.00,
                "calibrated_cumulative_tokens": 1_250_000,
            },
            "daily_rollups": [
                {
                    "date_ymd": "2026-12-09",
                    "chat_count": 2,
                    "turn_count": 8,
                    "cumulative_input_tokens": 420_000,
                    "cached_prefix_tokens": 310_000,
                    "response_tokens": 14_000,
                    "calibrated_thinking_tokens": 9_000,
                    "calibrated_output_tokens": 23_000,
                    "kv_cached_calibrated_usd": 4.20,
                    "uncached_calibrated_usd": 12.50,
                },
                {
                    "date_ymd": "2026-12-11",
                    "chat_count": 3,
                    "turn_count": 14,
                    "cumulative_input_tokens": 830_000,
                    "cached_prefix_tokens": 640_000,
                    "response_tokens": 22_000,
                    "calibrated_thinking_tokens": 18_000,
                    "calibrated_output_tokens": 40_000,
                    "kv_cached_calibrated_usd": 14.30,
                    "uncached_calibrated_usd": 29.50,
                },
            ],
            "chat_rollups": [rollup],
        }

    def test_ultraBreakEvenUsd(self) -> None:
        """Verify $6.54/day Ultra break-even calculation for $199/mo plan."""
        self.assertAlmostEqual(
            quota.QuotaGraphRenderer.ultraBreakEvenUsd(199.0), 6.54, places=2
        )

    def test_defaultOutPath(self) -> None:
        """Resolve single-chat, portfolio, and explicit output HTML paths."""
        qgr = quota.QuotaGraphRenderer
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            single_rep = {
                "mode": "single_chat",
                "selected_chats": [{"chat_id": "9d966e791258f272"}],
            }
            p_single = qgr.defaultOutPath(paths, single_rep)
            self.assertEqual(p_single.name, "quota_graph_chat_9d966e79.html")
            p_port = qgr.defaultOutPath(paths, {"by_chat": True})
            self.assertEqual(p_port.name, "quota_graphs.html")
            custom = Path(tmp).resolve() / "custom.html"
            self.assertEqual(
                qgr.defaultOutPath(paths, single_rep, custom), custom
            )

    def test_buildChatSeries(self) -> None:
        """Verify KV-hit vs evicted token splits, scaling, and X-toggle norms."""
        qgr = quota.QuotaGraphRenderer
        detail = self._buildChatFixture()
        series = qgr.buildChatSeries(detail)
        pts = series["points"]
        self.assertEqual(len(pts), 3)
        self.assertGreaterEqual(series["output_scale"], 2)

        self.assertEqual(pts[0]["cached_input_tokens"], 0)
        self.assertEqual(pts[0]["uncached_input_tokens"], 90_000)

        self.assertTrue(pts[1]["kv_cache_hit"])
        self.assertEqual(pts[1]["cached_input_tokens"], 93_000)
        self.assertEqual(pts[1]["uncached_input_tokens"], 125_000)

        self.assertFalse(pts[2]["kv_cache_hit"])
        self.assertEqual(pts[2]["cached_input_tokens"], 0)
        self.assertEqual(pts[2]["uncached_input_tokens"], 237_000)
        self.assertLess(pts[1]["x_time_norm"], 0.05)
        self.assertAlmostEqual(pts[1]["x_turn_norm"], 0.5, places=4)
        self.assertGreater(pts[2]["cum_uncached_usd"], pts[2]["cum_kv_usd"])

    def test_buildDailySeries(self) -> None:
        """Verify zero-filled inactive calendar days and $199/mo Ultra ROI."""
        qgr = quota.QuotaGraphRenderer
        rep = self._buildPortfolioFixture()
        daily = qgr.buildDailySeries(rep)
        pts = daily["points"]
        self.assertEqual(
            [p["date_ymd"] for p in pts],
            ["2026-12-09", "2026-12-10", "2026-12-11"],
        )
        self.assertEqual(pts[0]["cached_input_tokens"], 310_000)
        self.assertEqual(pts[0]["uncached_input_tokens"], 110_000)
        self.assertEqual(pts[1]["turn_count"], 0)
        self.assertEqual(pts[1]["kv_usd"], 0.0)

        roi = daily["roi"]
        self.assertAlmostEqual(roi["daily_break_even_usd"], 6.54, places=2)
        self.assertEqual(roi["active_days"], 2)
        self.assertEqual(roi["kv_break_even_days"], 1)
        self.assertEqual(roi["uncached_break_even_days"], 2)
        if roi["prorated_sub_usd"] > 18.5:
            self.assertLess(roi["kv_net_roi_usd"], 0.0)
        else:
            self.assertGreaterEqual(roi["kv_net_roi_usd"], -1.5)

    def test_renderChatSvg(self) -> None:
        """Verify Per-Chat SVG dual axes, 200k cliff, toggle, tips, and empty."""
        qgr = quota.QuotaGraphRenderer
        empty_c = qgr.renderChatSvg({"points": []})
        self.assertTrue("zero turns" in empty_c, self._diag(empty_c, "zero turns"))

        series = qgr.buildChatSeries(self._buildChatFixture())
        svg = qgr.renderChatSvg(series, chart_id="c1")
        for req in (
            'data-axis-mode="time"',
            "data-x-time=",
            "data-x-turn=",
            "data-pts-time=",
            "data-pts-turn=",
            "200k 2x Long-Context Tier",
            "gemini-4-carbon",
            "XHIGH",
            "bar-cached",
            "bar-uncached",
        ):
            self.assertTrue(req in svg, self._diag(svg, req))
        for cdn in ("https://", "http://", "cdn.", "unpkg", "jsdelivr"):
            self.assertTrue(cdn not in svg, self._diag(svg, cdn, want=False))

    def test_renderDailySvg(self) -> None:
        """Verify Per-Day SVG empty guard and break-even line rendering."""
        qgr = quota.QuotaGraphRenderer
        empty_d = qgr.renderDailySvg({"points": []})
        self.assertTrue(
            "No daily activity" in empty_d,
            self._diag(empty_d, "No daily activity"),
        )
        daily = qgr.buildDailySeries(self._buildPortfolioFixture())
        svg = qgr.renderDailySvg(daily, chart_id="daily-0")
        self.assertTrue(
            "Google AI Ultra Break-Even ($6.54/day = $199/mo)" in svg,
            self._diag(svg, "Google AI Ultra Break-Even"),
        )

    def test_renderHtml_single(self) -> None:
        """Render single-chat zero-CDN HTML with toggle and table fallback."""
        qgr = quota.QuotaGraphRenderer
        single_html = qgr.renderHtml({
            "mode": "single_chat",
            "accounts": ["wade"],
            "selected_chats": [self._buildChatFixture()],
        })
        for req in (
            "Wall-Clock Timestamp",
            "Turn Index (Compress Overnight Gaps)",
            "qs: Overnight Cost Graph Sprint",
            "AI Pro ($20/mo)",
        ):
            self.assertTrue(req in single_html, self._diag(single_html, req))
        self.assertTrue(
            "daily-portfolio" not in single_html,
            self._diag(single_html, "daily-portfolio", want=False),
        )
        for cdn in ("https://", "http://", "cdn.", "unpkg", "jsdelivr"):
            self.assertTrue(
                cdn not in single_html,
                self._diag(single_html, cdn, want=False),
            )
        rep_tbl = self._buildPortfolioFixture(with_turns=False)
        tbl_doc = qgr.renderHtml(rep_tbl)
        self.assertTrue(
            "Top Chats by AI Studio Cost" in tbl_doc,
            self._diag(tbl_doc, "Top Chats by AI Studio Cost"),
        )

    def test_exportHtml(self) -> None:
        """Atomically export portfolio HTML gallery and verify ROI cards."""
        qgr = quota.QuotaGraphRenderer
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            rep_gallery = self._buildPortfolioFixture(with_turns=True)
            receipt = qgr.exportHtml(paths, rep_gallery)
            out_p = receipt["output_path"]
            self.assertTrue(out_p.is_file())
            self.assertEqual(
                receipt["output_rel_path"], "qs/data/bundles/quota_graphs.html"
            )
            doc = out_p.read_text(encoding="utf-8")
            for req in (
                "Google AI Ultra Break-Even ($6.54/day = $199/mo)",
                "KV-Cached AI Studio Value",
                "Stateless Uncached Value",
                "qs: Overnight Cost Graph Sprint",
            ):
                self.assertTrue(req in doc, self._diag(doc, req))

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify snake_case aliases and QuotaGraphRenderer AST bounds."""
        qgr = quota.QuotaGraphRenderer
        for alias in (
            "ultra_break_even_usd",
            "default_output_path",
            "build_chat_series",
            "build_daily_series",
            "render_chat_svg",
            "render_daily_svg",
            "render_roi_banner",
            "render_html",
            "export_html",
        ):
            self.assertTrue(callable(getattr(qgr, alias)), alias)

        src = Path(inspect.getsourcefile(qgr) or "").read_text(encoding="utf-8")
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
