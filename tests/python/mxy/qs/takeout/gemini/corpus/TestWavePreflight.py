#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.corpus.WavePreflight."""

import argparse
import ast
from contextlib import redirect_stderr, redirect_stdout
import inspect
import io
from pathlib import Path
import sys
import tempfile
from typing import Any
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
from mxy.qs.takeout import gemini  # noqa: E402  # CorpusSprintPacker, CorpusWavePreflight
from mxy.qs.takeout.gemini import corpus, model, store  # noqa: E402  # ManifestBuilder, MegaChatSplitter, SprintPacker, WavePreflight, Chat, Prompt, Response, Turn, IntermediaryStore


class TestWavePreflight(unittest.TestCase):
    """Verify WavePreflight schemas, dry-run expansion, tables, and shims."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[ : 120]!r})"

    @staticmethod
    def _seedWorkspace(root: Path) -> Any:
        """Seed isolated temporary workspace files without touching live data."""
        mb = corpus.ManifestBuilder
        for proj in ("qs", "hcip", "audio"):
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / proj / sub).mkdir(parents=True, exist_ok=True)
        (root / "hcip" / "data" / "audio").mkdir(parents=True, exist_ok=True)
        (root / "config" / "prompts" / "profiles").mkdir(
            parents=True, exist_ok=True
        )
        (root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
        (root / "config" / "prompts" / "profiles" / "gemini_web.md").write_text(
            "# Web\n", encoding="utf-8"
        )
        (root / "hcip" / "data" / "audio" / "hcip_primer.md").write_text(
            "# Primer\n" * 40, encoding="utf-8"
        )
        (root / "hcip" / "data" / "hcip_llm_v11.md").write_text(
            "# HCIP v11\n" * 100, encoding="utf-8"
        )
        for rel, body in (
            (
                mb.PROMPT_RECORDING_REL,
                "Synthesize {{ITEM_NAME}} v{{VERSION}} {{CONTEXT_ATTACHMENT_LIST}}\n",
            ),
            (
                mb.PROMPT_CHAT_T1_REL,
                "Summarize {{CHAT_ID}} v{{VERSION}} ep={{LAYER_A_EPOCH}} sha={{PROMPT_SHA12}}\n",
            ),
            (
                mb.PROMPT_CHAT_T2_REL,
                "Details {{CHAT_ID}} v{{VERSION}} {{CONTEXT_ATTACHMENT_LIST}}\n",
            ),
        ):
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(body, encoding="utf-8")
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _mkTurn(cid: str, idx: int, prompt_txt: str, resp_txt: str) -> Any:
        """Build a pre-tokenized Turn fixture for fast deterministic tests."""
        return model.Turn(
            chat_id=cid,
            timestamp_iso=f"2026-12-04T10:{idx :02d}:00Z",
            timestamp_utc=f"2026-12-04T10:{idx :02d}:00Z",
            timestamp_epoch=1796378400.0 + idx * 60,
            date_ymd="2026-12-04",
            prompt=model.Prompt(
                prompt_txt, token_count=10, token_count_source="bytes_estimate"
            ),
            response=model.Response(
                resp_txt,
                code_block_count=0,
                capture_channels=[],
                emitted_files=[],
                token_count=40,
                token_count_source="bytes_estimate",
            ),
            turn_index=idx,
            prompt_tokens=10,
            thinking_tokens=0,
            response_tokens=40,
            total_tokens=50,
            token_count_source="bytes_estimate",
        )

    def test_formatKb(self) -> None:
        """Verify 1-decimal KB formatting and snake_case alias parity."""
        wp = corpus.WavePreflight
        self.assertEqual(wp.formatKb(2048), "2.0")
        self.assertEqual(wp.format_kb(1536), "1.5")

    def test_isSafeRelPath(self) -> None:
        """Accept safe workspace-relative POSIX paths and reject unsafe ones."""
        wp = corpus.WavePreflight
        self.assertTrue(wp.isSafeRelPath("qs/data/bundles/wave_01.md"))
        self.assertTrue(
            wp.is_safe_rel_path("core/lib/javascript/mxy/core/a.js")
        )
        for unsafe in (
            "",
            "/etc/passwd",
            "~/secret.txt",
            "qs/../escape.md",
            "qs\\win.md",
            "qs/a.bak",
            "config/probe/out.txt",
            "chatx/lib/javascript/mxy/core/a.js",
        ):
            self.assertFalse(wp.isSafeRelPath(unsafe), unsafe)

    def test_formatWaveNaming(self) -> None:
        """Verify deterministic <=16-char sprint_id and em-dash-free titles."""
        wp = corpus.WavePreflight
        for stream, mode, expected_id in (
            ("chat", "summaries_only", "qs-sum-w01"),
            ("chat", "details_only", "qs-det-v11-w01"),
            ("chat", "both", "qs-chat-v11-w01"),
            ("audiox", "summaries_only", "ax-sum-w01"),
            ("audiox", "details_only", "ax-det-v11-w01"),
            ("audiox", "both", "ax-v11-w01"),
        ):
            naming = wp.formatWaveNaming(stream, mode, 11, 1, 2, 4)
            self.assertEqual(naming["sprint_id"], expected_id)
            self.assertLessEqual(len(naming["sprint_id"]), 16)
            self.assertTrue("\u2014" not in naming["title"], naming["title"])

    def test_validateSchema(self) -> None:
        """Validate <=16-char Section-6 SPRINT schemas and bounds."""
        wp = corpus.WavePreflight
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
            valid = {
                "sprint_id": "qs-sum-w01",
                "title": "Wave 1",
                "data_only": True,
                "target_projects": ["qs"],
                "max_discovery_turns": 0,
                "context_files": ["AGENTS.md"],
                "batches": [
                    {
                        "id": "C01-chat1",
                        "title": "Chat 1",
                        "gear": "HIGH",
                        "expected_files": ["qs/data/analysis/c1/summary.md"],
                        "run_tests": False,
                        "prompt": "Concise prompt.",
                    }
                ],
            }
            self.assertEqual(
                wp.validateSchema(valid, root)["sprint_id"], "qs-sum-w01"
            )
            with self.assertRaises(ValueError):
                wp.validateSchema({**valid, "max_discovery_turns": 5}, root)

    def test_expandDrySession(self) -> None:
        """Expand >200 KB mega-chat into dry-run analysis parts without IO."""
        wp = corpus.WavePreflight
        mb = corpus.ManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            istore = store.IntermediaryStore(paths, "wade")
            blob = "HCIP SE 30 800 VDC thermal hydronic derivation row. " * 750
            turns = [
                self._mkTurn("dry_mega_wp", i, f"Turn {i}", blob)
                for i in range(1, 8)
            ]
            istore.upsertChats(
                [model.Chat("dry_mega_wp", account="wade", turns=turns)],
                record_provenance=False,
            )

            man = mb.buildChatManifest(
                paths=paths,
                version=11,
                account="wade",
                summaries_only=True,
                dry_run=True,
            )
            self.assertFalse(
                (paths.chatAnalysisDir("dry_mega_wp") / "transcript.md").exists()
            )
            norm_e, seg_e = wp.expandDrySession(paths, man["sessions"][0])
            self.assertEqual(norm_e, [])
            self.assertGreaterEqual(len(seg_e), 2)
            part_outs = seg_e[0][0]["turn_1"]["expected_outputs"]
            self.assertTrue(
                "analysis_part_01_of_" in part_outs[0],
                part_outs[0],
            )

    def test_expandDetails_legacy(self) -> None:
        """Expand legacy summary.md with context.md when analysis.md absent."""
        wp = corpus.WavePreflight
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            a_dir = paths.chatAnalysisDir("det_c1")
            a_dir.mkdir(parents=True, exist_ok=True)
            (a_dir / "summary.md").write_text(
                "# Legacy Summary\nBody.\n", "utf-8"
            )
            (a_dir / "context.md").write_text("Operator note.\n", "utf-8")
            det = wp.expandDetails(
                "chat", root, [{"chat_ids": ["det_c1"]}], 180 * 1024, 256, paths
            )
            self.assertEqual(len(det), 1)
            self.assertTrue(
                "Operator note." in det[0][1],
                self._diag(det[0][1], "Operator note."),
            )
            self.assertTrue(
                "Legacy Summary" in det[0][1],
                self._diag(det[0][1], "Legacy Summary"),
            )

    def test_expandDetails_analysis(self) -> None:
        """Prefer analysis.md over zero-JSONL summary.md in Layer-B waves."""
        wp = corpus.WavePreflight
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)

            c5 = paths.chatAnalysisDir("det_5file")
            c5.mkdir(parents=True, exist_ok=True)
            (c5 / "analysis.md").write_text(
                "# Forensic Analysis\n[RECORDS_JSONL]\n{\"kind\":\"FACT\"}\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            (c5 / "summary.md").write_text(
                "# 5-Min Executive Brief\nShort human brief without JSONL.\n",
                encoding="utf-8",
            )
            det5 = wp.expandDetails(
                "chat", root, [{"chat_ids": ["det_5file"]}], 180 * 1024, 256, paths
            )
            self.assertEqual(len(det5), 1)
            self.assertTrue(
                "Forensic Analysis" in det5[0][1],
                self._diag(det5[0][1], "Forensic Analysis"),
            )
            self.assertTrue(
                "Short human brief" not in det5[0][1],
                self._diag(det5[0][1], "Short human brief", want=False),
            )

    def test_expandDetails_parts(self) -> None:
        """Join multi-part analysis_part_* files for AudioX Layer-B waves."""
        wp = corpus.WavePreflight
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seedWorkspace(root)
            ax_dir = (
                root / "hcip" / "data" / "audio" / "meetings" / "20261129-call"
            )
            ax_dir.mkdir(parents=True, exist_ok=True)
            (ax_dir / "analysis_part_01_of_02.md").write_text(
                "# Part One Forensic\n", "utf-8"
            )
            (ax_dir / "analysis_part_02_of_02.md").write_text(
                "# Part Two Forensic\n", "utf-8"
            )
            det_ax = wp.expandDetails(
                "audiox",
                root / "hcip" / "data" / "audio",
                [{"collection": "meetings", "item_name": "20261129-call"}],
                180 * 1024,
                256,
            )
            self.assertEqual(len(det_ax), 1)
            self.assertTrue(
                "Part One Forensic" in det_ax[0][1]
                and "Part Two Forensic" in det_ax[0][1],
                self._diag(det_ax[0][1], "Part Two Forensic"),
            )

    def test_measureStaticCtx(self) -> None:
        """Sum static context_files bytes excluding wave_pack_rel."""
        wp = corpus.WavePreflight
        sp = corpus.SprintPacker
        mb = corpus.ManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            c1 = model.Chat(
                "pre_c1",
                account="wade",
                turns=[
                    self._mkTurn(
                        "pre_c1",
                        1,
                        "Evaluate HCIP SE 30 irrigation pivot.",
                        "Verified 800 VDC trench routing.",
                    )
                ],
            )
            store.IntermediaryStore(paths, "wade").upsertChats(
                [c1], record_provenance=False
            )
            man = mb.buildChatManifest(
                paths=paths,
                version=11,
                account="wade",
                summaries_only=True,
                dry_run=True,
            )
            waves = sp.buildChatWaves(
                paths, man, version=11, wave_mode="summaries_only", dry_run=True
            )
            static_b, rows = wp.measureStaticCtx(
                root, waves[0]["context_files"], waves[0]["wave_pack_rel"]
            )
            self.assertGreater(static_b, 0)
            self.assertEqual(len(rows), 3)

    def test_summarizeWaves(self) -> None:
        """Compute static KB, wave KB, and cap_ok status across dry waves."""
        wp = corpus.WavePreflight
        sp = corpus.SprintPacker
        mb = corpus.ManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            c1 = model.Chat(
                "pre_c1",
                account="wade",
                turns=[
                    self._mkTurn(
                        "pre_c1",
                        1,
                        "Evaluate HCIP SE 30 irrigation pivot.",
                        "Verified 800 VDC trench routing.",
                    )
                ],
            )
            store.IntermediaryStore(paths, "wade").upsertChats(
                [c1], record_provenance=False
            )
            man = mb.buildChatManifest(
                paths=paths,
                version=11,
                account="wade",
                summaries_only=True,
                dry_run=True,
            )
            waves = sp.buildChatWaves(
                paths, man, version=11, wave_mode="summaries_only", dry_run=True
            )
            rep = wp.summarizeWaves(
                root, waves, stream="chat", wave_mode="summaries_only"
            )
            self.assertTrue(rep["all_caps_ok"])
            self.assertLess(rep["static_bytes"], wp.STATIC_SUMMARIES_CAP_BYTES)

    def test_renderTable(self) -> None:
        """Render zero-backtick ASCII induced-KB preflight table."""
        wp = corpus.WavePreflight
        rep = {
            "stream": "chat",
            "wave_mode": "summaries_only",
            "wave_count": 1,
            "total_batches": 1,
            "static_bytes": 1024,
            "max_wave_bytes": 2048,
            "max_induced_turn1_bytes": 3072,
            "all_caps_ok": True,
            "waves": [
                {
                    "wave_index": 1,
                    "sprint_id": "qs-sum-w01",
                    "batch_count": 1,
                    "static_bytes": 1024,
                    "wave_bytes": 2048,
                    "max_entry_bytes": 2048,
                    "induced_turn1_bytes": 3072,
                    "cap_ok": True,
                }
            ],
        }
        tbl = wp.renderTable(rep)
        self.assertTrue("qs-sum-w01" in tbl, self._diag(tbl, "qs-sum-w01"))
        self.assertTrue("PASS" in tbl, self._diag(tbl, "PASS"))
        self.assertTrue("\x60" not in tbl, tbl)

    def test_configureParser(self) -> None:
        """Register zero-backtick export-queue subparser on ArgumentParser."""
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="subcommand")
        corpus.WavePreflight.configureParser(sub)
        self.assertTrue("\x60" not in parser.format_help())

    def test_runCli_preflight(self) -> None:
        """Execute export-queue --preflight writing zero files to disk."""
        wp = corpus.WavePreflight
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            c1 = model.Chat(
                "cli_wp_01",
                account="wade",
                turns=[
                    self._mkTurn(
                        "cli_wp_01",
                        1,
                        "Evaluate HCIP SE 30 800 VDC feeder protection.",
                        "Verified solid-state DC breaker clearing curve.",
                    )
                ],
            )
            store.IntermediaryStore(paths, "wade").upsertChats(
                [c1], record_provenance=False
            )
            parser = argparse.ArgumentParser()
            wp.configureParser(parser.add_subparsers(dest="subcommand"))
            dry_args = parser.parse_args(
                ["export-queue", "--account", "wade", "--summaries-only", "--preflight"]
            )
            out_dry, err_dry = io.StringIO(), io.StringIO()
            with redirect_stdout(out_dry), redirect_stderr(err_dry):
                rc1 = wp.runCli(paths, dry_args)
            self.assertEqual(rc1, 0)
            dry_txt = out_dry.getvalue()
            self.assertTrue(
                "(0 files written)" in dry_txt,
                self._diag(dry_txt, "(0 files written)"),
            )

    def test_runCli_pilot(self) -> None:
        """Execute export-queue --pilot --export-sprints via alias."""
        wp = corpus.WavePreflight
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            c1 = model.Chat(
                "cli_wp_01",
                account="wade",
                turns=[
                    self._mkTurn(
                        "cli_wp_01",
                        1,
                        "Evaluate HCIP SE 30 800 VDC feeder protection.",
                        "Verified solid-state DC breaker clearing curve.",
                    )
                ],
            )
            store.IntermediaryStore(paths, "wade").upsertChats(
                [c1], record_provenance=False
            )
            parser = argparse.ArgumentParser()
            wp.configureParser(parser.add_subparsers(dest="subcommand"))
            live_args = parser.parse_args(
                ["export-queue", "--account", "wade", "--pilot", "--export-sprints"]
            )
            out_live, err_live = io.StringIO(), io.StringIO()
            with redirect_stdout(out_live), redirect_stderr(err_live):
                rc2 = wp.run_export_queue_cli(paths, live_args)
            self.assertEqual(rc2, 0)
            live_txt = out_live.getvalue()
            self.assertTrue(
                "[EXPORT-QUEUE PILOT]" in live_txt,
                self._diag(live_txt, "[EXPORT-QUEUE PILOT]"),
            )
            self.assertTrue(
                (paths.bundlesDir() / "sprint_qs_chats_wave_01.txt").is_file()
            )

    def test_runCli_pilotready(self) -> None:
        """Emit <=80-col TextTable pilot readiness report and Output receipts."""
        wp = corpus.WavePreflight
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            c1 = model.Chat(
                "cli_wp_pilot01",
                account="wade",
                turns=[
                    self._mkTurn(
                        "cli_wp_pilot01",
                        1,
                        "Evaluate HCIP SE 30 800 VDC feeder protection.",
                        "Verified solid-state DC breaker clearing curve.",
                    )
                ],
            )
            store.IntermediaryStore(paths, "wade").upsertChats(
                [c1], record_provenance=False
            )
            parser = argparse.ArgumentParser()
            wp.configureParser(parser.add_subparsers(dest="subcommand"))

            dry_buf, dry_err = io.StringIO(), io.StringIO()
            with redirect_stdout(dry_buf), redirect_stderr(dry_err):
                rc1 = wp.runCli(
                    paths,
                    parser.parse_args(["export-queue", "--account", "wade", "--pilot", "--preflight"]),
                )
            self.assertEqual(rc1, 0)
            dry_txt = dry_buf.getvalue()
            self.assertTrue("[PILOT-READY]" in dry_txt, self._diag(dry_txt, "[PILOT-READY]"))
            self.assertTrue("SPRINT_ID" in dry_txt, self._diag(dry_txt, "SPRINT_ID"))
            self.assertTrue("Output pattern:" in dry_txt, self._diag(dry_txt, "Output pattern:"))
            self.assertTrue("\x60" not in dry_txt, dry_txt[:120])
            table_lines = [
                ln for ln in dry_txt.splitlines()
                if not ln.startswith(("[EXPORT-QUEUE", "  Output"))
            ]
            self.assertTrue(all(len(ln) <= 80 for ln in table_lines), table_lines)

            live_buf, live_err = io.StringIO(), io.StringIO()
            with redirect_stdout(live_buf), redirect_stderr(live_err):
                rc2 = wp.runCli(
                    paths,
                    parser.parse_args(["export-queue", "--account", "wade", "--pilot", "--export-sprints"]),
                )
            self.assertEqual(rc2, 0)
            live_txt = live_buf.getvalue()
            self.assertTrue("[PILOT-READY]" in live_txt, self._diag(live_txt, "[PILOT-READY]"))
            self.assertTrue("  Output: qs/data/bundles/" in live_txt, self._diag(live_txt, "  Output: qs/data/bundles/"))

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify audiox-boundary shims, snake_case aliases, and AST bounds."""
        wp = corpus.WavePreflight
        self.assertTrue(
            issubclass(gemini.CorpusSprintPacker, corpus.SprintPacker)
        )
        self.assertTrue(issubclass(gemini.CorpusWavePreflight, wp))
        for alias in (
            "format_kb", "is_safe_rel_path", "validate_sprint_manifest_schema",
            "format_wave_naming", "expand_details_entries",
            "expand_dry_run_chat_session", "measure_static_context_bytes",
            "summarize_waves", "render_preflight_table",
            "configure_export_queue_parser", "run_export_queue_cli",
        ):
            self.assertTrue(callable(getattr(wp, alias)), alias)

        src = Path(inspect.getsourcefile(wp) or "").read_text(encoding="utf-8")
        self.assertTrue("rmtree" not in src)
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
