#!/usr/bin/env python3
"""Unit tests for CorpusWavePreflight, induced-KB tables, and QS/AudioX CLI flags."""

import argparse
import ast
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import inspect
import io
from pathlib import Path
import sys
import tempfile
from types import ModuleType
from typing import Any
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "audio" / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # WorkspacePaths
from mxy.qs.takeout import gemini  # noqa: E402  # Chat, CorpusBatchManifestBuilder, CorpusSprintPacker, CorpusWavePreflight, Prompt
from mxy.qs.takeout.gemini import corpus, model, store  # noqa: E402  # WavePreflight, Response, Turn, IntermediaryStore


def _load_cli_module(script_path: Path) -> ModuleType:
    """Load a bin/ CLI script dynamically without executing __main__."""
    spec = importlib.util.spec_from_file_location(script_path.stem, script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestCorpusWavePreflight(unittest.TestCase):
    """Verify dry-run wave preflight summaries, caps, and CLI receipts."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[ : 120]!r})"

    @staticmethod
    def _mk_turn(cid: str, idx: int, prompt_txt: str, resp_txt: str) -> Any:
        """Build a pre-tokenized Turn fixture for deterministic tests."""
        return model.Turn(
            chat_id=cid,
            timestamp_iso=f"2026-12-03T10:{idx:02d}:00Z",
            timestamp_utc=f"2026-12-03T10:{idx:02d}:00Z",
            timestamp_epoch=1796290000.0 + idx * 60,
            date_ymd="2026-12-03",
            prompt=gemini.Prompt(
                prompt_txt, token_count=10, token_count_source="bytes_estimate"
            ),
            response=model.Response(
                resp_txt,
                code_block_count=0,
                capture_channels=[],
                emitted_files=[],
                token_count=60,
                token_count_source="bytes_estimate",
            ),
            turn_index=idx,
            prompt_tokens=10,
            thinking_tokens=0,
            response_tokens=60,
            total_tokens=70,
            token_count_source="bytes_estimate",
        )

    @classmethod
    def _seedCliChat(cls, paths: Any, cid: str = "cli_chat_01") -> None:
        """Seed one HCIP chat in Tier-2 store for export-queue CLI tests."""
        chat = gemini.Chat(
            chat_id=cid,
            account="wade",
            turns=[
                cls._mk_turn(
                    cid,
                    1,
                    "Check HCIP SE 30 800 VDC feeder protection.",
                    "Verified DC breaker clearing curve.",
                )
            ],
        )
        store.IntermediaryStore(paths, "wade").upsertChats(
            [chat], record_provenance=False
        )

    @staticmethod
    def _seedAudioxItems(root: Path) -> Path:
        """Seed one >200 KB AudioX meeting and one summarized item."""
        ax_root = root / "hcip" / "data" / "audio"
        big_dir = ax_root / "meetings" / "20261101-wave01-big"
        done_dir = ax_root / "meetings" / "20261102-done-item"
        big_dir.mkdir(parents=True, exist_ok=True)
        done_dir.mkdir(parents=True, exist_ok=True)
        (big_dir / "transcript.md").write_text(
            "[00:05] **Wade Holst:** Verbatim 240 KB meeting segment line.\n"
            * 3900,
            encoding="utf-8",
        )
        (done_dir / "transcript.md").write_text(
            "[00:01] **Todd Holst:** Short line.\n" * 20, encoding="utf-8"
        )
        (done_dir / "summary.md").write_text(
            "# Summary\n"
            + ("Point.\n" * 40)
            + '\n[RECORDS_JSONL]\n{"kind":"FACT"}\n[/RECORDS_JSONL]\n',
            encoding="utf-8",
        )
        return ax_root

    @staticmethod
    def _seed_temp_workspace(root: Path) -> Any:
        """Seed isolated temporary workspace files without live hcip writes."""
        mb = gemini.CorpusBatchManifestBuilder
        for proj in ("qs", "hcip", "audio"):
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / proj / sub).mkdir(parents=True, exist_ok=True)
        for rel in (
            "AGENTS.md",
            "config/prompts/profiles/gemini_web.md",
            mb.PROMPT_RECORDING_REL,
            mb.PROMPT_CHAT_T1_REL,
            mb.PROMPT_CHAT_T2_REL,
        ):
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(
                (PROJECTS_ROOT / rel).read_text(encoding="utf-8"),
                encoding="utf-8",
            )
        ax_root = root / "hcip" / "data" / "audio"
        ax_root.mkdir(parents=True, exist_ok=True)
        (ax_root / "hcip_primer.md").write_text(
            "# HCIP Primer\n" * 80, encoding="utf-8"
        )
        (root / "hcip" / "data" / "hcip_llm_v11.md").write_text(
            "# HCIP v11\n" * 600, encoding="utf-8"
        )
        return qs.WorkspacePaths(projects_root=root, environ={})

    def test_summarizeWaves(self) -> None:
        """Verify dry-run QS preflight writes zero wave files and passes."""
        mb = gemini.CorpusBatchManifestBuilder
        sp = gemini.CorpusSprintPacker
        wp = gemini.CorpusWavePreflight
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seed_temp_workspace(root)
            chat = gemini.Chat(
                chat_id="preflight_chat_01",
                account="wade",
                turns=[
                    self._mk_turn(
                        "preflight_chat_01",
                        1,
                        "Evaluate HCIP SE 30 irrigation pivot clearance.",
                        "Verified clearance and 800 VDC trench routing.",
                    )
                ],
            )
            store.IntermediaryStore(paths, "wade").upsertChats(
                [chat], record_provenance=False
            )
            man = mb.build_chat_meta_manifest(
                paths=paths,
                version=11,
                account="wade",
                summaries_only=True,
                dry_run=True,
            )
            self.assertFalse(
                (
                    paths.chat_analysis_dir("preflight_chat_01")
                    / "transcript.md"
                ).exists()
            )
            waves = sp.build_chat_sprint_waves(
                paths, man, version=11, wave_mode="summaries_only", dry_run=True
            )
            self.assertEqual(len(waves), 1)
            self.assertEqual(waves[0]["sprint_id"], "qs-sum-w01")
            self.assertFalse((root / waves[0]["wave_pack_rel"]).exists())
            self.assertFalse((root / waves[0]["sprint_file_rel"]).exists())

            report = wp.summarize_waves(
                root, waves, stream="chat", wave_mode="summaries_only"
            )
            self.assertTrue(report["all_caps_ok"])
            self.assertLess(
                report["static_bytes"], wp.STATIC_SUMMARIES_CAP_BYTES
            )

    def test_renderTable(self) -> None:
        """Render zero-backtick ASCII induced-KB preflight table cleanly."""
        wp = gemini.CorpusWavePreflight
        report = {
            "stream": "chat",
            "wave_mode": "summaries_only",
            "wave_count": 1,
            "total_batches": 1,
            "static_bytes": 4096,
            "max_wave_bytes": 8192,
            "max_induced_turn1_bytes": 12288,
            "all_caps_ok": True,
            "waves": [
                {
                    "wave_index": 1,
                    "sprint_id": "qs-sum-w01",
                    "batch_count": 1,
                    "static_bytes": 4096,
                    "wave_bytes": 8192,
                    "max_entry_bytes": 8192,
                    "induced_turn1_bytes": 12288,
                    "cap_ok": True,
                }
            ],
        }
        table = wp.render_preflight_table(report)
        for needle in ("qs-sum-w01", "PASS"):
            self.assertTrue(needle in table, self._diag(table, needle))
        self.assertTrue(
            "\x60" not in table, self._diag(table, "\x60", want=False)
        )

    def test_expandDrySession(self) -> None:
        """Split >200 KB unexported chats into <=200 KB dry-run wave parts."""
        mb = gemini.CorpusBatchManifestBuilder
        sp = gemini.CorpusSprintPacker
        wp = gemini.CorpusWavePreflight
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seed_temp_workspace(root)
            blob = "HCIP 800 VDC thermal hydronic derivation row. " * 900
            turns = [
                self._mk_turn("dry_mega_01", idx, f"Turn {idx} prompt.", blob)
                for idx in range(1, 8)
            ]
            store.IntermediaryStore(paths, "wade").upsertChats(
                [gemini.Chat(chat_id="dry_mega_01", account="wade", turns=turns)],
                record_provenance=False,
            )

            man = mb.build_chat_meta_manifest(
                paths=paths,
                version=11,
                account="wade",
                summaries_only=True,
                dry_run=True,
            )
            waves = sp.build_chat_sprint_waves(
                paths, man, version=11, wave_mode="summaries_only", dry_run=True
            )
            self.assertGreaterEqual(len(waves), 2)
            report = wp.summarize_waves(
                root, waves, stream="chat", wave_mode="summaries_only"
            )
            self.assertTrue(report["all_caps_ok"])
            self.assertLessEqual(report["max_wave_bytes"], 200 * 1024)

    def test_runCli_preflight(self) -> None:
        """Verify qs_takeout.py export-queue --preflight writes zero files."""
        qs_cli = _load_cli_module(PROJECT_ROOT / "bin" / "qs_takeout.py")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seed_temp_workspace(root)
            self._seedCliChat(paths)

            out_dry, err_dry = io.StringIO(), io.StringIO()
            with redirect_stdout(out_dry), redirect_stderr(err_dry):
                rc = qs_cli.main(
                    [
                        "--projects-root",
                        str(root),
                        "export-queue",
                        "--account",
                        "wade",
                        "--summaries-only",
                        "--preflight",
                    ]
                )
            self.assertEqual(rc, 0)
            dry_txt = out_dry.getvalue()
            for needle in (
                "[PREFLIGHT] Stream=chat | Mode=summaries_only",
                "qs-sum-w01",
                "(0 files written)",
            ):
                self.assertTrue(needle in dry_txt, self._diag(dry_txt, needle))
            self.assertTrue(
                "\x60" not in dry_txt, self._diag(dry_txt, "\x60", want=False)
            )
            q_file = (
                paths.bundles_dir()
                / "gemini_meta_chat_summaries_queue_v11.json"
            )
            self.assertFalse(q_file.exists())

    def test_runCli_export(self) -> None:
        """Verify qs_takeout.py export-queue --preflight --export-sprints."""
        qs_cli = _load_cli_module(PROJECT_ROOT / "bin" / "qs_takeout.py")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seed_temp_workspace(root)
            self._seedCliChat(paths)

            out_live, err_live = io.StringIO(), io.StringIO()
            with redirect_stdout(out_live), redirect_stderr(err_live):
                rc2 = qs_cli.main(
                    [
                        "--projects-root",
                        str(root),
                        "export-queue",
                        "--account",
                        "wade",
                        "--summaries-only",
                        "--preflight",
                        "--export-sprints",
                    ]
                )
            self.assertEqual(rc2, 0)
            live_txt = out_live.getvalue()
            for needle in (
                "[PREFLIGHT]",
                "  Output: qs/data/bundles/gemini_meta_chat_summaries_queue_v11.json",
                "  Output: qs/data/bundles/sprint_qs_chats_summary_wave_01.txt",
            ):
                self.assertTrue(
                    needle in live_txt, self._diag(live_txt, needle)
                )
            self.assertTrue(
                (
                    paths.bundles_dir() / "sprint_qs_chats_summary_wave_01.txt"
                ).is_file()
            )

    def test_flow_audiox_summaries(self) -> None:
        """Verify AudioX CLI --summaries-only across --preflight and live."""
        ax_cli = _load_cli_module(
            PROJECTS_ROOT / "audio" / "bin" / "export_corpus_queue.py"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seed_temp_workspace(root)
            ax_root = self._seedAudioxItems(root)

            out_pre = io.StringIO()
            with redirect_stdout(out_pre):
                rc_pre = ax_cli.main(
                    ["--projects-root", str(root), "--summaries-only", "--preflight"]
                )
            self.assertEqual(rc_pre, 0)
            pre_txt = out_pre.getvalue()
            for needle in (
                "[PREFLIGHT] Stream=audiox | Mode=summaries_only",
                "ax-sum-w01",
                "PASS",
                "(0 files written)",
            ):
                self.assertTrue(needle in pre_txt, self._diag(pre_txt, needle))
            self.assertTrue(
                "\x60" not in pre_txt, self._diag(pre_txt, "\x60", want=False)
            )
            self.assertFalse((ax_root / "sprint_waves").exists())

            out_sum = io.StringIO()
            with redirect_stdout(out_sum):
                rc_sum = ax_cli.main(["--projects-root", str(root), "--summaries-only"])
            self.assertEqual(rc_sum, 0)
            sum_txt = out_sum.getvalue()
            for needle in (
                "  Output: hcip/data/audio/corpus_transcript_summaries_queue_v11.json",
                "  Output: hcip/data/audio/sprint_waves/sprint_audiox_summary_wave_01.txt",
            ):
                self.assertTrue(needle in sum_txt, self._diag(sum_txt, needle))

    def test_flow_audiox_details(self) -> None:
        """Verify AudioX CLI --details-only across --preflight and live."""
        ax_cli = _load_cli_module(
            PROJECTS_ROOT / "audio" / "bin" / "export_corpus_queue.py"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seed_temp_workspace(root)
            self._seedAudioxItems(root)

            out_det_pre = io.StringIO()
            with redirect_stdout(out_det_pre):
                rc_det_pre = ax_cli.main(
                    ["--projects-root", str(root), "--details-only", "--preflight"]
                )
            self.assertEqual(rc_det_pre, 0)
            det_pre_txt = out_det_pre.getvalue()
            for needle in (
                "ax-det-v11-w01",
                "  Output pattern: hcip/data/audio/corpus_transcript_details_queue_v11.json (0 files written)",
            ):
                self.assertTrue(
                    needle in det_pre_txt, self._diag(det_pre_txt, needle)
                )

            out_det = io.StringIO()
            with redirect_stdout(out_det):
                rc_det = ax_cli.main(
                    ["--projects-root", str(root), "--details-only", "--export-sprints"]
                )
            self.assertEqual(rc_det, 0)
            det_txt = out_det.getvalue()
            for needle in (
                "  Output: hcip/data/audio/corpus_transcript_details_queue_v11.json",
                "  Output: hcip/data/audio/sprint_waves/sprint_audiox_details_v11_wave_01.txt",
            ):
                self.assertTrue(needle in det_txt, self._diag(det_txt, needle))

    def test_runCli_pilot(self) -> None:
        """Verify --reanalyze-below-epoch archival and --pilot receipts."""
        wp = gemini.CorpusWavePreflight
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seed_temp_workspace(root)
            istore = store.IntermediaryStore(paths, "wade")
            for idx, cid in enumerate(("pilot_older", "pilot_newest"), start=1):
                turn = model.Turn(
                    chat_id=cid,
                    timestamp_iso=f"2026-12-0{idx + 3}T12:00:00Z",
                    timestamp_utc=f"2026-12-0{idx + 3}T12:00:00Z",
                    timestamp_epoch=1796300000.0 + idx * 86400,
                    date_ymd=f"2026-12-0{idx + 3}",
                    prompt=gemini.Prompt(
                        f"Evaluate HCIP SE 30 800 VDC pilot check for {cid}.",
                        token_count=12,
                        token_count_source="bytes_estimate",
                    ),
                    response=model.Response(
                        "Verified 800 VDC busway protection and thermal margins.",
                        code_block_count=0,
                        capture_channels=[],
                        emitted_files=[],
                        token_count=18,
                        token_count_source="bytes_estimate",
                    ),
                    turn_index=1,
                    prompt_tokens=12,
                    thinking_tokens=0,
                    response_tokens=18,
                    total_tokens=30,
                    token_count_source="bytes_estimate",
                )
                istore.upsertChats(
                    [gemini.Chat(chat_id=cid, account="wade", turns=[turn])],
                    record_provenance=False,
                )
            newest_dir = paths.chat_analysis_dir("pilot_newest")
            newest_dir.mkdir(parents=True, exist_ok=True)
            (newest_dir / "summary.md").write_text(
                "# Summary\n- **layer_a_epoch:** 1\n"
                "- **prompt_sha12:** 112233445566\n\n"
                '[RECORDS_JSONL]\n{"kind":"MEM"}\n[/RECORDS_JSONL]\n',
                encoding="utf-8",
            )

            parser = argparse.ArgumentParser()
            wp.configure_export_queue_parser(
                parser.add_subparsers(dest="subcommand")
            )
            args = parser.parse_args(
                [
                    "export-queue", "--account", "wade", "--layer-a-epoch",
                    "2", "--reanalyze-below-epoch", "2", "--pilot",
                ]
            )
            out_buf, err_buf = io.StringIO(), io.StringIO()
            with redirect_stdout(out_buf), redirect_stderr(err_buf):
                rc = wp.run_export_queue_cli(paths, args)
            self.assertEqual(rc, 0)
            stdout_txt = out_buf.getvalue()
            for needle in (
                "[EXPORT-QUEUE PILOT]",
                "Epoch=2",
                "Candidates=1",
                "  Output: qs/data/bundles/gemini_meta_chat_pilot_queue_v11.json",
                "  Output: qs/data/analysis/pilot_newest/_legacy_archive/summary_epoch1_112233445566.md",
                "  Output: qs/data/bundles/sprint_qs_chats_wave_01.txt",
            ):
                self.assertTrue(
                    needle in stdout_txt, self._diag(stdout_txt, needle)
                )
            self.assertFalse((newest_dir / "summary.md").exists())

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify WavePreflight shim parity and AST class/method bounds."""
        self.assertTrue(
            issubclass(gemini.CorpusWavePreflight, corpus.WavePreflight)
        )
        wp_src = Path(
            inspect.getsourcefile(corpus.WavePreflight) or ""
        ).read_text(encoding="utf-8")
        tree = ast.parse(wp_src)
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

        cli_tree = ast.parse(
            (PROJECT_ROOT / "bin" / "qs_takeout.py").read_text(encoding="utf-8")
        )
        for node in ast.walk(cli_tree):
            if (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.end_lineno
            ):
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 90, node.name
                )


if __name__ == "__main__":
    unittest.main()
