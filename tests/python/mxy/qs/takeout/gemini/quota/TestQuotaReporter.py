#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.quota.QuotaReporter."""

import argparse
import ast
import contextlib
import datetime
import inspect
import io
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
from mxy.qs import takeout  # noqa: E402  # Attachment
from mxy.qs.takeout.gemini import model, quota, store  # noqa: E402  # Chat, Prompt, Response, Turn, QuotaReporter, IntermediaryStore


class TestQuotaReporter(unittest.TestCase):
    """Verify QuotaReporter Option 1B surface, --by-chat, --chat, and CLI."""

    FIXED_NOW = datetime.datetime(
        2026, 12, 6, 18, 0, 0, tzinfo=datetime.timezone.utc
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
    def _seedWorkspace(cls, paths: Any) -> None:
        """Seed one older >200k 2-turn chat and two recent chats."""
        istore = store.IntermediaryStore(paths, "wade")
        old_ep = cls.FIXED_NOW - 60.0 * 86400.0
        old_t1 = model.Turn(
            chat_id="olddeep99887766",
            timestamp_iso="2026-10-07T10:00:00Z",
            timestamp_utc="2026-10-07T10:00:00Z",
            timestamp_epoch=old_ep,
            date_ymd="2026-10-07",
            prompt=model.Prompt(
                "[HIGH]\nSeed 150k context",
                token_count=150_000,
                token_count_source="rust_tokenizer",
            ),
            response=model.Response(
                "Turn 1 reply.",
                code_block_count=0,
                capture_channels=[],
                emitted_files=[],
                token_count=10_000,
                token_count_source="rust_tokenizer",
            ),
            turn_index=1,
            thought_duration_sec=10.0,
            prompt_tokens=150_000,
            response_tokens=10_000,
            total_tokens=160_000,
            token_count_source="rust_tokenizer",
        )
        old_t2 = model.Turn(
            chat_id="olddeep99887766",
            timestamp_iso="2026-10-07T10:05:00Z",
            timestamp_utc="2026-10-07T10:05:00Z",
            timestamp_epoch=old_ep + 300.0,
            date_ymd="2026-10-07",
            prompt=model.Prompt(
                "[HIGH]\nCross 200k cliff",
                token_count=60_000,
                token_count_source="rust_tokenizer",
            ),
            response=model.Response(
                "Turn 2 long-context reply.",
                code_block_count=0,
                capture_channels=[],
                emitted_files=[],
                token_count=8_000,
                token_count_source="rust_tokenizer",
            ),
            turn_index=2,
            thought_duration_sec=15.0,
            prompt_tokens=60_000,
            response_tokens=8_000,
            total_tokens=68_000,
            token_count_source="rust_tokenizer",
        )
        rec_a = model.Turn(
            chat_id="reca111122223333",
            timestamp_iso="2026-12-06T12:00:00Z",
            timestamp_utc="2026-12-06T12:00:00Z",
            timestamp_epoch=cls.FIXED_NOW - 7200.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt(
                "[HIGH]\nHigh cost recent sprint",
                token_count=90_000,
                token_count_source="rust_tokenizer",
            ),
            response=model.Response(
                "Sprint output.",
                code_block_count=0,
                capture_channels=[],
                emitted_files=[],
                token_count=12_000,
                token_count_source="rust_tokenizer",
            ),
            turn_index=1,
            prompt_tokens=90_000,
            response_tokens=12_000,
            total_tokens=102_000,
            token_count_source="rust_tokenizer",
        )
        rec_b = model.Turn(
            chat_id="recb444455556666",
            timestamp_iso="2026-12-06T15:00:00Z",
            timestamp_utc="2026-12-06T15:00:00Z",
            timestamp_epoch=cls.FIXED_NOW - 1800.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt(
                "[MED]\nQuick lookup question",
                token_count=20,
                token_count_source="bytes_estimate",
            ),
            response=model.Response(
                "Concise answer from latest turn.",
                code_block_count=0,
                capture_channels=[],
                emitted_files=[],
                token_count=24,
                token_count_source="bytes_estimate",
            ),
            turn_index=1,
            prompt_tokens=20,
            response_tokens=24,
            total_tokens=44,
            token_count_source="bytes_estimate",
        )
        istore.upsertChats(
            [
                model.Chat(
                    "olddeep99887766",
                    account="wade",
                    title="hcip: Deep 220k Sim Audit",
                    turns=[old_t1, old_t2],
                ),
                model.Chat(
                    "reca111122223333",
                    account="wade",
                    title="qs: Cost Table Sprint",
                    turns=[rec_a],
                ),
                model.Chat(
                    "recb444455556666",
                    account="wade",
                    title="qs: Latest Quick Check",
                    turns=[rec_b],
                ),
            ],
            record_provenance=False,
        )

    def test_timeBounds(self) -> None:
        """Verify timeBounds span calculation and inverted-range rejection."""
        qr = quota.QuotaReporter
        bnd = qr.timeBounds(since_ymd="2026-12-01", until_ymd="2026-12-06")
        self.assertEqual(bnd["span_days"], 6.0)
        with self.assertRaises(ValueError):
            qr.timeBounds(since_ymd="2026-12-08", until_ymd="2026-12-06")

    def test_attTokens_basic(self) -> None:
        """Verify flat image token count and code-file byte estimation."""
        qr = quota.QuotaReporter
        img = takeout.Attachment(href="a.png", size_bytes=50_000)
        code = takeout.Attachment(href="b.py", size_bytes=3_200)
        self.assertEqual(qr.attTokens(img), 258)
        self.assertGreater(qr.attTokens(code), 258)

    def test_attTokens_audio(self) -> None:
        """Calibrate audio attachments at 32 tok/sec or bytes/128 in telemetry."""
        qr = quota.QuotaReporter
        chunk = takeout.Attachment(
            href="session_00h30m00s_to_01h00m00s.m4a",
            size_bytes=7_200_000,
        )
        self.assertEqual(qr.attTokens(chunk), 57_600)
        self.assertEqual(
            qr.attTokens(
                takeout.Attachment(
                    href="session_00h30m00s_to_01h00m00s.m4a",
                    size_bytes=None,
                )
            ),
            57_600,
        )
        raw_wav = takeout.Attachment(href="clip.wav", size_bytes=7_200_000)
        self.assertEqual(qr.attTokens(raw_wav), 56_250)

        turn = model.Turn(
            chat_id="c_aud",
            timestamp_iso="2026-12-16T12:00:00Z",
            timestamp_utc="2026-12-16T12:00:00Z",
            timestamp_epoch=self.FIXED_NOW,
            date_ymd="2026-12-16",
            prompt=model.Prompt(
                "Transcribe audio chunk",
                attachments=[chunk],
                token_count=12,
                token_count_source="rust_tokenizer",
            ),
            response=model.Response(
                "Transcript text.",
                token_count=200,
                token_count_source="rust_tokenizer",
            ),
            turn_index=1,
            prompt_tokens=12,
            response_tokens=200,
            total_tokens=212,
            token_count_source="rust_tokenizer",
        )
        tel = qr.turnTelemetry(turn, account="wade")
        self.assertEqual(tel["attachment_tokens"], 57_600)
        self.assertEqual(tel["total_tokens"], 57_812)

    def test_analyze_chats(self) -> None:
        """Verify --by-chat ranked table, --top-chats limit, and <=80 cols."""
        qr = quota.QuotaReporter
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedWorkspace(paths)
            rep_obj = qr(paths=paths, clock_fn=lambda: self.FIXED_NOW)
            res = rep_obj.analyze(days=14.0, by_chat=True, top_chats=1)
            self.assertEqual(res["matched_chat_count"], 2)
            self.assertEqual(len(res["chat_rollups"]), 1)
            self.assertEqual(
                res["chat_rollups"][0]["chat_id"], "reca111122223333"
            )

            full_res = rep_obj.analyze(days=14.0, by_chat=True)
            txt = qr.formatReport(full_res)
            for req in (
                "Ranked Per-Chat AI Studio Costs",
                "reca1111",
                "recb4444",
            ):
                self.assertTrue(req in txt, self._diag(txt, req))
            for ln in txt.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue(chr(96) not in ln and chr(36) not in ln, ln)

    def test_analyze_models(self) -> None:
        """Verify --by-model breakdown table and --model slug filtering."""
        qr = quota.QuotaReporter
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            t_carb = model.Turn(
                chat_id="m_carb_01",
                timestamp_iso="2026-12-06T11:00:00Z",
                timestamp_utc="2026-12-06T11:00:00Z",
                timestamp_epoch=self.FIXED_NOW - 5400.0,
                date_ymd="2026-12-06",
                prompt=model.Prompt(
                    "[XHIGH]\nCarbon blueprint",
                    token_count=50_000,
                    token_count_source="rust_tokenizer",
                ),
                response=model.Response(
                    "Carbon output.",
                    token_count=4_000,
                    token_count_source="rust_tokenizer",
                ),
                turn_index=1,
                model_slug="gemini-4-carbon",
                prompt_tokens=50_000,
                response_tokens=4_000,
                total_tokens=54_000,
                token_count_source="rust_tokenizer",
            )
            t_farm = model.Turn(
                chat_id="m_farm_01",
                timestamp_iso="2026-12-06T13:00:00Z",
                timestamp_utc="2026-12-06T13:00:00Z",
                timestamp_epoch=self.FIXED_NOW - 2400.0,
                date_ymd="2026-12-06",
                prompt=model.Prompt(
                    "[MED]\nLocal farm check",
                    token_count=12_000,
                    token_count_source="rust_tokenizer",
                ),
                response=model.Response(
                    "Scout output.",
                    token_count=1_500,
                    token_count_source="rust_tokenizer",
                ),
                turn_index=1,
                model_slug="llama-4-scout-109b",
                prompt_tokens=12_000,
                response_tokens=1_500,
                total_tokens=13_500,
                token_count_source="rust_tokenizer",
            )
            istore.upsertChats(
                [
                    model.Chat(
                        "m_carb_01", account="wade", title="Carbon Sprint", turns=[t_carb]
                    ),
                    model.Chat(
                        "m_farm_01", account="wade", title="Farm Sprint", turns=[t_farm]
                    ),
                ],
                record_provenance=False,
            )

            rep_obj = qr(paths=paths, clock_fn=lambda: self.FIXED_NOW)
            by_mod = rep_obj.analyze(days=7.0, by_model=True)
            slugs = [r["model_slug"] for r in by_mod["model_breakdown"]]
            self.assertEqual(set(slugs), {"gemini-4-carbon", "llama-4-scout-109b"})
            txt = qr.formatReport(by_mod)
            for req in (
                "Per-Model Gemini 4 & Farm Breakdown:",
                "gemini-4-carbon",
                "llama-4-scout-109b",
            ):
                self.assertTrue(req in txt, self._diag(txt, req))
            for ln in txt.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue(chr(96) not in ln and chr(36) not in ln, ln)

            filtered = rep_obj.analyze(days=7.0, model_filter="Gemini 4 Carbon")
            self.assertEqual(filtered["totals"]["turn_count"], 1)
            self.assertEqual(filtered["model_filter"], "gemini-4-carbon")

    def test_chatCosts(self) -> None:
        """Verify --chat prefix, @chat:id, comma list, and 60d cutoff bypass."""
        qr = quota.QuotaReporter
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedWorkspace(paths)
            rep_obj = qr(paths=paths, clock_fn=lambda: self.FIXED_NOW)

            single = rep_obj.chatCosts("@chat:olddeep#Turn2")
            self.assertEqual(single["mode"], "single_chat")
            card = single["selected_chats"][0]
            self.assertEqual(card["chat_id"], "olddeep99887766")
            self.assertEqual(card["turns"][0]["tier_slug"], "<=200k")
            self.assertEqual(card["turns"][1]["tier_slug"], ">200k")

            rendered = qr.formatReport(single)
            for req in (">200k", "Pro20", "Ult100", "Ult200"):
                self.assertTrue(req in rendered, self._diag(rendered, req))
            for ln in rendered.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue(chr(96) not in ln and chr(36) not in ln, ln)

            multi = rep_obj.analyze(chat_selector="olddeep,latest")
            self.assertEqual(len(multi["selected_chats"]), 2)
            m_txt = rep_obj.formatReport(multi)
            self.assertTrue(
                "Combined (2 chats" in m_txt,
                self._diag(m_txt, "Combined (2 chats"),
            )

    def test_runCli_graphs(self) -> None:
        """Verify --graph-html across --days, --by-chat gallery, and --chat."""
        qr = quota.QuotaReporter
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedWorkspace(paths)
            rep_obj = qr(paths=paths, clock_fn=lambda: self.FIXED_NOW)
            plain = rep_obj.analyze(days=14.0, by_chat=True)
            self.assertTrue("turns" not in plain["chat_rollups"][0])
            rich = rep_obj.analyze(days=14.0, by_chat=True, include_turns=True)
            self.assertEqual(len(rich["chat_rollups"][0]["turns"]), 1)

            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="subcommand")
            qr.configureParser(sub)
            self.assertTrue("\x60" not in parser.format_help())

            args_gal = parser.parse_args(
                ["quota", "--days", "14", "--by-chat", "--graph-html"]
            )
            buf_gal = io.StringIO()
            with contextlib.redirect_stdout(buf_gal):
                rc_g = qr.runCli(paths, args_gal, clock_fn=lambda: self.FIXED_NOW)
            self.assertEqual(rc_g, 0)
            gal_out = buf_gal.getvalue()
            self.assertTrue(
                "  Output: qs/data/bundles/quota_graphs.html" in gal_out,
                self._diag(gal_out, "  Output: qs/data/bundles/quota_graphs.html"),
            )
            gal_p = paths.bundlesDir() / "quota_graphs.html"
            self.assertTrue(gal_p.is_file())
            gal_doc = gal_p.read_text(encoding="utf-8")
            for req in (
                "Google AI Ultra Break-Even",
                "qs: Cost Table Sprint",
                "Wall-Clock Timestamp",
            ):
                self.assertTrue(req in gal_doc, self._diag(gal_doc, req))

            custom_p = paths.bundlesDir() / "custom_drill.html"
            args_chat = parser.parse_args(
                ["quota", "--chat", "olddeep", "--graph-html", str(custom_p)]
            )
            buf_c = io.StringIO()
            with contextlib.redirect_stdout(buf_c):
                rc_c = qr.runCli(paths, args_chat, clock_fn=lambda: self.FIXED_NOW)
            self.assertEqual(rc_c, 0)
            self.assertTrue(custom_p.is_file())
            c_out = buf_c.getvalue()
            self.assertTrue(
                "  Output: qs/data/bundles/custom_drill.html" in c_out,
                self._diag(c_out, "  Output: qs/data/bundles/custom_drill.html"),
            )
            c_doc = custom_p.read_text(encoding="utf-8")
            self.assertTrue(
                "200k 2x Long-Context Tier" in c_doc,
                self._diag(c_doc, "200k 2x Long-Context Tier"),
            )

    def test_runCli_output(self) -> None:
        """Verify validation guards and runCli -o Output path receipt."""
        qr = quota.QuotaReporter
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedWorkspace(paths)
            rep_obj = qr(paths=paths, clock_fn=lambda: self.FIXED_NOW)
            with self.assertRaises(ValueError):
                rep_obj.analyze(window_hours=0.0)
            with self.assertRaises(ValueError):
                rep_obj.analyze(top_chats=0)
            with self.assertRaises(ValueError):
                rep_obj.chatCosts("rec")

            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="subcommand")
            qr.configureParser(sub)
            out_q = paths.dataDir() / "bundles" / "chat_cost.txt"
            args = parser.parse_args(
                ["quota", "--chat", "olddeep", "-o", str(out_q)]
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = qr.runCli(paths, args, clock_fn=lambda: self.FIXED_NOW)
            self.assertEqual(rc, 0)
            self.assertTrue(out_q.is_file())
            out_txt = buf.getvalue()
            self.assertTrue(
                "  Output: qs/data/bundles/chat_cost.txt" in out_txt,
                self._diag(out_txt, "  Output: qs/data/bundles/chat_cost.txt"),
            )

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify snake_case aliases and QuotaReporter AST class/method caps."""
        qr = quota.QuotaReporter
        for alias in (
            "resolve_time_bounds",
            "compute_peak_windows",
            "compute_daily_rollups",
            "analyze_chat_costs",
            "configure_subparser",
            "run_cli",
            "_collect_enriched_rows",
            "_build_provider_breakdown",
        ):
            self.assertTrue(callable(getattr(qr, alias)), alias)

        src = Path(inspect.getsourcefile(qr) or "").read_text(encoding="utf-8")
        tree = ast.parse(src)
        pub_methods = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 645, node.name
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

    def test_analyze_glidepath(self) -> None:
        """Verify --weekly-pct, --five-hour-pct, and acyclic quota imports."""
        qr = quota.QuotaReporter
        self.assertIsNotNone(quota.WeeklyGlidepathCalculator)
        self.assertIsNotNone(quota.SprintQuotaCalibrator)
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedWorkspace(paths)
            rep_obj = qr(paths=paths, clock_fn=lambda: self.FIXED_NOW)
            res = rep_obj.analyze(
                days=7.0,
                weekly_pct=35.0,
                five_hour_pct=20.0,
                weekly_cap_pct=90.0,
                reset_anchor="Tue 22:32",
            )
            gp = res["weekly_glidepath"]
            self.assertEqual(gp["cap_pct"], 90.0)
            self.assertAlmostEqual(gp["actual_weekly_pct"], 35.0, places=2)
            self.assertAlmostEqual(gp["actual_five_hour_pct"], 20.0, places=2)
            self.assertEqual(len(gp["schedule"]), 7)
            self.assertEqual(len(gp["capacity"]), 3)

            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="subcommand")
            qr.configureParser(sub)
            args = parser.parse_args(
                [
                    "quota",
                    "--weekly-pct",
                    "35",
                    "--five-hour-pct",
                    "20",
                    "--weekly-cap-pct",
                    "90",
                    "--reset-anchor",
                    "Tue 22:32",
                ]
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = qr.runCli(paths, args, clock_fn=lambda: self.FIXED_NOW)
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            for req in (
                "Weekly Quota Glidepath (90% Cap = 12.86%/d",
                "4-neon MED",
                "4-neon HIGH",
                "4-carbon HIGH",
            ):
                self.assertTrue(req in out, self._diag(out, req))
            for ln in out.splitlines():
                self.assertLessEqual(len(ln), 80, ln)


if __name__ == "__main__":
    unittest.main()
