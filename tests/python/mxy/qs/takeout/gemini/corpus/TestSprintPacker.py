#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.corpus.SprintPacker."""

import ast
import inspect
import json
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
from mxy.qs.takeout.gemini import corpus, model, store  # noqa: E402  # ManifestBuilder, SprintPacker, Chat, Prompt, Response, Turn, IntermediaryStore


class TestSprintPacker(unittest.TestCase):
    """Verify SprintPacker Section-6 schemas, wave packing, and AST bounds."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[ : 120]!r})"

    @staticmethod
    def _seedWorkspace(root: Path) -> Any:
        """Seed isolated temporary workspace governance, prompts, and HCIP."""
        mb = corpus.ManifestBuilder
        for proj in ("qs", "hcip", "audio"):
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / proj / sub).mkdir(parents=True, exist_ok=True)
        (root / "hcip" / "data" / "audio").mkdir(parents=True, exist_ok=True)
        (root / "config" / "prompts" / "profiles").mkdir(
            parents=True, exist_ok=True
        )
        (root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
        (root / "config" / "SPRINTS_BACKLOG.md").write_text(
            "# Backlog\n", encoding="utf-8"
        )
        (root / "config" / "prompts" / "profiles" / "gemini_web.md").write_text(
            "# Web\n", encoding="utf-8"
        )
        (root / "hcip" / "docs" / "AGENTS.md").write_text(
            "# HCIP Agents\n", encoding="utf-8"
        )
        (root / "hcip" / "data" / "hcip_analysis.md").write_text(
            "# HCIP Analysis\n", encoding="utf-8"
        )
        (root / "hcip" / "data" / "hcip_llm_v11.md").write_text(
            "# HCIP v11\n", encoding="utf-8"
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
    def _seedLayerChats(paths: Any) -> None:
        """Seed 11 HCIP chats with 10 pre-populated Layer-A analysis files."""
        istore = store.IntermediaryStore(paths, "wade")
        chats = [
            model.Chat(
                chat_id=f"c_lay_{idx:02d}",
                account="wade",
                turns=[
                    model.Turn(
                        chat_id=f"c_lay_{idx:02d}",
                        timestamp_iso=f"2026-12-02T{idx:02d}:00:00Z",
                        timestamp_utc=f"2026-12-02T{idx:02d}:00:00Z",
                        timestamp_epoch=1796170000.0 + idx * 3600,
                        date_ymd="2026-12-02",
                        prompt=model.Prompt(
                            f"Evaluate HCIP SE 30 800 VDC check {idx}.",
                            token_count=12,
                            token_count_source="bytes_estimate",
                        ),
                        response=model.Response(
                            "Verified 800 VDC feeder coordination. " * 20,
                            code_block_count=0,
                            capture_channels=[],
                            emitted_files=[],
                            token_count=120,
                            token_count_source="bytes_estimate",
                        ),
                        turn_index=1,
                        prompt_tokens=12,
                        thinking_tokens=0,
                        response_tokens=120,
                        total_tokens=132,
                        token_count_source="bytes_estimate",
                    )
                ],
            )
            for idx in range(1, 12)
        ]
        istore.upsertChats(chats, record_provenance=False)
        for idx in range(1, 11):
            cid = f"c_lay_{idx:02d}"
            a_dir = paths.chatAnalysisDir(cid)
            a_dir.mkdir(parents=True, exist_ok=True)
            (a_dir / "analysis.md").write_text(
                f"# Analysis {cid}\n"
                + ("Forensic bullet.\n" * 40)
                + '\n[RECORDS_JSONL]\n{"kind":"FACT"}\n[/RECORDS_JSONL]\n',
                encoding="utf-8",
            )

    @staticmethod
    def _seedMegaChat(paths: Any) -> None:
        """Seed one >200 KB multi-turn HCIP mega-chat in Tier-2 store."""
        istore = store.IntermediaryStore(paths, "wade")
        big_prose = "HCIP SE 30 800 VDC thermal hydronic derivation row. " * 600
        turns = [
            model.Turn(
                chat_id="mega_sp_01",
                timestamp_iso=f"2026-10-25T10:{idx:02d}:00Z",
                timestamp_utc=f"2026-10-25T10:{idx:02d}:00Z",
                timestamp_epoch=1792920000.0 + idx * 60,
                date_ymd="2026-10-25",
                prompt=model.Prompt(
                    f"Turn {idx} HCIP architecture.",
                    token_count=8,
                    token_count_source="bytes_estimate",
                ),
                response=model.Response(
                    big_prose,
                    code_block_count=0,
                    capture_channels=[],
                    emitted_files=[],
                    token_count=7500,
                    token_count_source="bytes_estimate",
                ),
                turn_index=idx,
                prompt_tokens=8,
                thinking_tokens=0,
                response_tokens=7500,
                total_tokens=7508,
                token_count_source="bytes_estimate",
            )
            for idx in range(1, 12)
        ]
        istore.upsertChats(
            [model.Chat("mega_sp_01", account="wade", turns=turns)],
            record_provenance=False,
        )

    @staticmethod
    def _seedAudioxItem(root: Path) -> tuple[Path, Path, str]:
        """Seed one AudioX moonshots transcript with an HCIP primer."""
        ax_root = root / "hcip" / "data" / "audio"
        ax_root.mkdir(parents=True, exist_ok=True)
        (ax_root / "hcip_primer.md").write_text(
            "# Primer\n" * 40, encoding="utf-8"
        )
        long_slug = "20261113-1426-Simson-Maxwell-Chris-Extended-76Char-Folder"
        m_dir = ax_root / "moonshots" / long_slug
        m_dir.mkdir(parents=True, exist_ok=True)
        (m_dir / "transcript.md").write_text(
            "[00:01] **Wade Holst:** Line.\n" * 16, encoding="utf-8"
        )
        return ax_root, m_dir, long_slug

    def test_validateSchema_guards(self) -> None:
        """Validate Section-6 SPRINT schemas and reject malformed fields."""
        sp = corpus.SprintPacker
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
            base = {
                "sprint_id": "valid-sp-01",
                "title": "Valid Wave Title",
                "data_only": True,
                "target_projects": ["qs"],
                "context_files": ["AGENTS.md", "qs/data/virtual_pack.md"],
                "batches": [
                    {
                        "id": "B1",
                        "title": "Batch 1",
                        "gear": "HIGH",
                        "expected_files": ["qs/data/analysis/c1/summary.md"],
                        "run_tests": False,
                        "prompt": "Concise valid batch prompt.",
                    }
                ],
            }
            validated = sp.validateSchema(
                base, root, virtual_files=("qs/data/virtual_pack.md",)
            )
            self.assertEqual(validated["sprint_id"], "valid-sp-01")
            self.assertEqual(
                sp.validate_sprint_manifest_schema(
                    base, root, virtual_files=("qs/data/virtual_pack.md",)
                )["sprint_id"],
                "valid-sp-01",
            )

            for bad_obj in (
                {**base, "sprint_id": "overlong-sprint-id-99"},
                {**base, "batches": [{**base["batches"][0], "id": "x" * 25}]},
                {
                    **base,
                    "batches": [{**base["batches"][0], "expected_files": []}],
                },
                {**base, "context_files": ["missing_file.md"]},
            ):
                with self.assertRaises(ValueError):
                    sp.validateSchema(bad_obj, root)

    def test_resolveWaveCtx(self) -> None:
        """Verify <=10 context_files scoping across summaries_only and both."""
        sp = corpus.SprintPacker
        mb = corpus.ManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seedWorkspace(root)
            wave_rel = "qs/data/bundles/corpus_chat_summary_wave_01.md"
            (root / wave_rel).parent.mkdir(parents=True, exist_ok=True)
            (root / wave_rel).write_text("# Wave\n", encoding="utf-8")

            sum_ctx = sp.resolveWaveCtx(
                root, 11, wave_rel, stream="chat", wave_mode="summaries_only"
            )
            self.assertEqual(
                sum_ctx,
                [
                    "AGENTS.md",
                    "config/prompts/profiles/gemini_web.md",
                    mb.PROMPT_CHAT_T1_REL,
                    wave_rel,
                ],
            )
            both_ctx = sp.resolve_wave_context_files(
                root, 11, wave_rel, stream="chat", wave_mode="both"
            )
            self.assertLessEqual(len(both_ctx), 10)
            self.assertEqual(both_ctx[-1], wave_rel)
            self.assertTrue("config/SPRINTS_BACKLOG.md" not in both_ctx)

    def test_renderCaptureText(self) -> None:
        """Wrap validated SPRINT manifest JSON in a 5-backtick text fence."""
        sp = corpus.SprintPacker
        cap = sp.renderCaptureText({"sprint_id": "s1", "title": "Wave 1"})
        b5 = "\x60" * 5
        self.assertTrue(cap.startswith(f"{b5}text\n[SPRINT]\n"), cap[:40])
        self.assertTrue(cap.endswith(f"\n[/SPRINT]\n{b5}\n"), cap[-40:])

    def test_archivePreV29(self) -> None:
        """Archive pre-v2.9 artifacts while keeping v2.9 RECORDS_JSONL items."""
        sp = corpus.SprintPacker
        with tempfile.TemporaryDirectory() as tmp:
            ax_root = Path(tmp).resolve() / "audio"
            old_dir = ax_root / "meetings" / "20261101-old"
            v29_dir = ax_root / "meetings" / "20261102-v29"
            old_dir.mkdir(parents=True)
            v29_dir.mkdir(parents=True)

            (old_dir / "transcript.md").write_text(
                "[00:01] **Wade Holst:** Speech.\n" * 12, encoding="utf-8"
            )
            (old_dir / "context.md").write_text("Note.\n", encoding="utf-8")
            (old_dir / "summary.md").write_text(
                "Legacy summary without records\n", encoding="utf-8"
            )
            (old_dir / "actions_v11.md").write_text("Old\n", encoding="utf-8")

            (v29_dir / "transcript.md").write_text(
                "[00:01] **Wade Holst:** Speech.\n" * 12, encoding="utf-8"
            )
            (v29_dir / "summary.md").write_text(
                "# Summary\n[RECORDS_JSONL]\n{}\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            (v29_dir / "details_v11.md").write_text(
                "# Details\n[RECORDS_JSONL]\n{}\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )

            res = sp.archivePreV29(ax_root, version=11)
            self.assertEqual(res["archived_count"], 1)
            self.assertEqual(res["preserved_v29_count"], 1)
            self.assertTrue((old_dir / "transcript.md").is_file())
            self.assertTrue((old_dir / "context.md").is_file())
            self.assertFalse((old_dir / "actions_v11.md").exists())
            self.assertTrue(
                (
                    old_dir / "_legacy_archive" / "pre_v29" / "actions_v11.md"
                ).is_file()
            )
            self.assertTrue((v29_dir / "summary.md").is_file())

    def test_buildChatWaves_summaries(self) -> None:
        """Pack summaries_only chat waves with explicit layer_a_epoch headers."""
        sp = corpus.SprintPacker
        mb = corpus.ManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            self._seedLayerChats(paths)

            man_sum = mb.buildChatManifest(
                paths=paths,
                version=11,
                account="wade",
                summaries_only=True,
                layer_a_epoch=3,
            )
            w_sum = sp.buildChatWaves(paths, man_sum, version=11)
            self.assertEqual(len(w_sum), 1)
            self.assertEqual(w_sum[0]["layer_a_epoch"], 3)
            s_txt = (root / w_sum[0]["sprint_file_rel"]).read_text("utf-8")
            s_obj = json.loads(
                s_txt.split("[SPRINT]\n", 1)[1].split("\n[/SPRINT]", 1)[0]
            )
            b0 = s_obj["batches"][0]
            self.assertTrue(
                b0["expected_files"][0].endswith("/analysis.md"),
                str(b0["expected_files"]),
            )
            self.assertTrue(
                "layer_a_epoch: 3" in b0["prompt"],
                self._diag(b0["prompt"], "layer_a_epoch: 3"),
            )
            self.assertTrue("\x60" not in b0["prompt"], b0["prompt"])

    def test_buildChatWaves_details(self) -> None:
        """Pack details_only chat waves balanced across summary and details."""
        sp = corpus.SprintPacker
        mb = corpus.ManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            self._seedLayerChats(paths)

            man_det = mb.buildChatManifest(
                paths=paths, version=11, account="wade", details_only=True
            )
            w_det = sp.build_chat_sprint_waves(paths, man_det, version=11)
            self.assertEqual([w["batch_count"] for w in w_det], [5, 5])
            sd_txt = (root / w_det[0]["sprint_file_rel"]).read_text("utf-8")
            sd_obj = json.loads(
                sd_txt.split("[SPRINT]\n", 1)[1].split("\n[/SPRINT]", 1)[0]
            )
            det_exp = sd_obj["batches"][0]["expected_files"]
            self.assertEqual(len(det_exp), 2)
            self.assertTrue(det_exp[0].endswith("/summary.md"), str(det_exp))
            self.assertTrue(det_exp[1].endswith("/details.md"), str(det_exp))

    def test_buildChatWaves_mega(self) -> None:
        """Split >200 KB mega-chats into Pass-1 analysis parts and fuse Pass 2."""
        sp = corpus.SprintPacker
        mb = corpus.ManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            self._seedMegaChat(paths)

            man1 = mb.buildChatManifest(paths=paths, version=11, account="wade")
            waves1 = sp.buildChatWaves(paths, man1, version=11)
            self.assertGreaterEqual(len(waves1), 2)
            part_files_written = 0
            for w in waves1:
                self.assertLessEqual(w["wave_bytes"], sp.MAX_WAVE_BUNDLE_BYTES)
                s_txt = (root / w["sprint_file_rel"]).read_text("utf-8")
                s_obj = json.loads(
                    s_txt.split("[SPRINT]\n", 1)[1].split("\n[/SPRINT]", 1)[0]
                )
                for b_spec in s_obj["batches"]:
                    for exp_rel in b_spec["expected_files"]:
                        self.assertTrue("analysis_part_" in exp_rel, exp_rel)
                        (root / exp_rel).write_text(
                            "# Part Analysis\n" + ("Row " * 80) + "\n",
                            encoding="utf-8",
                        )
                        part_files_written += 1
            self.assertGreaterEqual(part_files_written, 3)

            man2 = mb.buildChatManifest(paths=paths, version=11, account="wade")
            waves2 = sp.buildChatWaves(paths, man2, version=11)
            self.assertEqual(len(waves2), 1)
            s2_txt = (root / waves2[0]["sprint_file_rel"]).read_text("utf-8")
            s2_obj = json.loads(
                s2_txt.split("[SPRINT]\n", 1)[1].split("\n[/SPRINT]", 1)[0]
            )
            self.assertEqual(
                s2_obj["batches"][0]["expected_files"],
                [
                    "qs/data/analysis/mega_sp_01/analysis.md",
                    "qs/data/analysis/mega_sp_01/summary.md",
                    "qs/data/analysis/mega_sp_01/details.md",
                ],
            )

    def test_buildAudioxWaves_summaries(self) -> None:
        """Compile AudioX summaries_only waves across dry_run and live modes."""
        sp = corpus.SprintPacker
        mb = corpus.ManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seedWorkspace(root)
            ax_root, _, _ = self._seedAudioxItem(root)

            man = mb.buildAudioxQueue(
                root, ax_root, version=11, summaries_only=True
            )
            dry_w = sp.buildAudioxWaves(
                root, ax_root, man, version=11, dry_run=True
            )
            self.assertEqual(len(dry_w), 1)
            self.assertFalse((root / dry_w[0]["sprint_file_rel"]).exists())

            live_w = sp.build_audiox_sprint_waves(
                root, ax_root, man, version=11
            )
            self.assertEqual(live_w[0]["sprint_id"], "ax-sum-w01")
            s_txt = (root / live_w[0]["sprint_file_rel"]).read_text("utf-8")
            s_obj = json.loads(
                s_txt.split("[SPRINT]\n", 1)[1].split("\n[/SPRINT]", 1)[0]
            )
            sp.validateSchema(s_obj, root)
            b0 = s_obj["batches"][0]
            self.assertFalse(b0["id"].endswith("-"))
            self.assertTrue(b0["expected_files"][0].endswith("/analysis.md"))

    def test_buildAudioxWaves_details(self) -> None:
        """Compile AudioX details_only waves targeting summary and details."""
        sp = corpus.SprintPacker
        mb = corpus.ManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seedWorkspace(root)
            ax_root, m_dir, long_slug = self._seedAudioxItem(root)
            (m_dir / "analysis.md").write_text(
                "# Analysis\n[RECORDS_JSONL]\n{}\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            man_det = mb.buildAudioxQueue(
                root, ax_root, version=11, details_only=True
            )
            det_w = sp.buildAudioxWaves(root, ax_root, man_det, version=11)
            sd_txt = (root / det_w[0]["sprint_file_rel"]).read_text("utf-8")
            sd_obj = json.loads(
                sd_txt.split("[SPRINT]\n", 1)[1].split("\n[/SPRINT]", 1)[0]
            )
            self.assertEqual(
                sd_obj["batches"][0]["expected_files"],
                [
                    f"hcip/data/audio/moonshots/{long_slug}/summary.md",
                    f"hcip/data/audio/moonshots/{long_slug}/details.md",
                ],
            )

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify SprintPacker honors AST <=650L class and <=65L methods."""
        src = Path(
            inspect.getsourcefile(corpus.SprintPacker) or ""
        ).read_text(encoding="utf-8")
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
