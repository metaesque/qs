#!/usr/bin/env python3
"""Unit tests for CorpusSprintPacker wave manifests, schema guards, and pre-v2.9 archival."""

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

from mxy import qs  # noqa: E402  # WorkspacePaths
from mxy.qs import takeout  # noqa: E402  # Attachment
from mxy.qs.takeout import gemini  # noqa: E402  # Chat, CorpusBatchManifestBuilder, CorpusSprintPacker, Prompt
from mxy.qs.takeout.gemini import corpus, digest, model, store  # noqa: E402  # SprintPacker, TranscriptExporter, Response, Turn, IntermediaryStore


class TestCorpusSprintPacker(unittest.TestCase):
    """Verify Section-6 SPRINT wave generation, guards, and pre-v2.9 archival."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[ : 120]!r})"

    @staticmethod
    def _mk_turn(
        cid: str, idx: int, ymd: str, ep: float, p_txt: str, r_txt: str
    ) -> Any:
        """Build a pre-tokenized Turn fixture for fast deterministic tests."""
        iso = f"{ymd}T10:{idx:02d}:00Z"
        return model.Turn(
            chat_id=cid,
            timestamp_iso=iso,
            timestamp_utc=iso,
            timestamp_epoch=ep,
            date_ymd=ymd,
            prompt=gemini.Prompt(
                p_txt, token_count=12, token_count_source="bytes_estimate"
            ),
            response=model.Response(
                r_txt,
                code_block_count=0,
                capture_channels=[],
                emitted_files=[],
                token_count=48,
                token_count_source="bytes_estimate",
            ),
            turn_index=idx,
            prompt_tokens=12,
            thinking_tokens=0,
            response_tokens=48,
            total_tokens=60,
            token_count_source="bytes_estimate",
        )

    @staticmethod
    def _seed_workspace(root: Path) -> Any:
        """Seed temporary workspace governance, prompts, and HCIP files."""
        mb = gemini.CorpusBatchManifestBuilder
        for proj in ("qs", "hcip", "audio"):
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / proj / sub).mkdir(parents=True, exist_ok=True)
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
            "# Analysis v1.3\n", encoding="utf-8"
        )
        (root / "hcip" / "data" / "hcip_llm_v11.md").write_text(
            "# HCIP v11\n", encoding="utf-8"
        )
        for rel in (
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
        return qs.WorkspacePaths(projects_root=root, environ={})

    def test_buildChatWaves_schema(self) -> None:
        """Verify <=16-char chat wave sprint_id, data_only, and no backlog."""
        mb = gemini.CorpusBatchManifestBuilder
        sp = gemini.CorpusSprintPacker
        self.assertTrue(issubclass(sp, corpus.SprintPacker))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seed_workspace(root)
            istore = store.IntermediaryStore(paths, "wade")
            chat = gemini.Chat(
                chat_id="chat_alpha_01",
                account="wade",
                turns=[
                    self._mk_turn(
                        "chat_alpha_01",
                        1,
                        "2026-11-30",
                        1796040000.0,
                        "Review HCIP 800 VDC busbar sizing on SE 30.",
                        "2x1,600A busways satisfy CEC 8-104(6).",
                    )
                ],
            )
            istore.upsertChats([chat], record_provenance=False)

            man = mb.build_chat_meta_manifest(
                paths=paths, version=11, account="wade"
            )
            waves = sp.build_chat_sprint_waves(paths, man, version=11)
            self.assertEqual(len(waves), 1)
            s_txt = (root / waves[0]["sprint_file_rel"]).read_text("utf-8")
            s_obj = json.loads(
                s_txt.split("[SPRINT]\n", 1)[1].split("\n[/SPRINT]", 1)[0]
            )
            val = sp.validate_sprint_manifest_schema(s_obj, root)
            self.assertEqual(val["sprint_id"], "qs-chat-v11-w01")
            self.assertLessEqual(len(val["sprint_id"]), 16)
            self.assertTrue(val["data_only"])
            self.assertLessEqual(len(val["context_files"]), 10)
            self.assertTrue(mb.PROMPT_CHAT_T1_REL in val["context_files"])
            self.assertTrue(
                "config/SPRINTS_BACKLOG.md" not in val["context_files"]
            )
            b_p = val["batches"][0]["prompt"]
            self.assertLessEqual(len(b_p), 800)
            for req in ("PROJECTS_ROOT", "context.proposed.md"):
                self.assertTrue(req in b_p, self._diag(b_p, req))

    def test_archivePreV29(self) -> None:
        """Archive pre-v2.9 AudioX items and validate AudioX wave schemas."""
        mb = gemini.CorpusBatchManifestBuilder
        sp = gemini.CorpusSprintPacker
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seed_workspace(root)
            ax_root = root / "hcip" / "data" / "audio"
            mtg = ax_root / "meetings" / "20261129-1842-Bros"
            long_slug = (
                "20261113-1426-Simson-Maxwell-Chris-Extended-76Char-Folder"
            )
            long_mtg = ax_root / "moonshots" / long_slug
            mtg.mkdir(parents=True)
            long_mtg.mkdir(parents=True)
            (mtg / "transcript.md").write_text(
                "[00:01] **Wade Holst:** Walkthrough.\n" * 12, encoding="utf-8"
            )
            (mtg / "context.md").write_text("NW corner.\n", encoding="utf-8")
            (mtg / "summary.md").write_text("Legacy\n", encoding="utf-8")
            (mtg / "actions_v11.md").write_text("Old\n", encoding="utf-8")
            (long_mtg / "transcript.md").write_text(
                "[00:01] **Host:** Long slug check.\n" * 12, encoding="utf-8"
            )

            arch = sp.archive_pre_v29_audiox_artifacts(ax_root, version=11)
            self.assertEqual(arch["archived_count"], 1)
            self.assertTrue((mtg / "transcript.md").is_file())
            self.assertTrue((mtg / "context.md").is_file())
            self.assertFalse((mtg / "actions_v11.md").exists())
            self.assertTrue(
                (mtg / "_legacy_archive" / "pre_v29" / "actions_v11.md").is_file()
            )

            ax_man = mb.build_audiox_transcript_manifest(
                root, ax_root, version=11
            )
            ax_waves = sp.build_audiox_sprint_waves(
                root, ax_root, ax_man, version=11
            )
            self.assertEqual(len(ax_waves), 1)
            ax_txt = (root / ax_waves[0]["sprint_file_rel"]).read_text("utf-8")
            ax_obj = json.loads(
                ax_txt.split("[SPRINT]\n", 1)[1].split("\n[/SPRINT]", 1)[0]
            )
            sp.validate_sprint_manifest_schema(ax_obj, root)
            self.assertEqual(ax_obj["sprint_id"], "ax-v11-w01")
            self.assertTrue(
                "config/SPRINTS_BACKLOG.md" not in ax_obj["context_files"]
            )
            for b_spec in ax_obj["batches"]:
                self.assertFalse(b_spec["id"].endswith("-"))
                self.assertLessEqual(len(b_spec["prompt"]), 800)

    def test_buildChatWaves_mega(self) -> None:
        """Split >200 KB mega-chats into Pass-1 analysis parts and fuse Pass 2."""
        mb = gemini.CorpusBatchManifestBuilder
        sp = gemini.CorpusSprintPacker
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seed_workspace(root)
            istore = store.IntermediaryStore(paths, "wade")
            big_prose = (
                "HCIP SE 30 800 VDC thermal hydronic engineering prose. " * 600
            )
            turns = [
                self._mk_turn(
                    "mega_oct_chat", idx, "2026-10-25", 1792920000.0 + idx * 60,
                    f"Installment {idx} prompt on HCIP architecture.", big_prose,
                )
                for idx in range(1, 13)
            ]
            istore.upsertChats(
                [gemini.Chat(chat_id="mega_oct_chat", account="wade", turns=turns)],
                record_provenance=False,
            )

            man1 = mb.build_chat_meta_manifest(paths=paths, version=11, account="wade")
            waves1 = sp.build_chat_sprint_waves(paths, man1, version=11)
            self.assertGreaterEqual(len(waves1), 2)
            for w in waves1:
                self.assertLessEqual(w["wave_bytes"], sp.MAX_SINGLE_ENTRY_BYTES)
                s_txt = (root / w["sprint_file_rel"]).read_text("utf-8")
                s_obj = json.loads(
                    s_txt.split("[SPRINT]\n", 1)[1].split("\n[/SPRINT]", 1)[0]
                )
                sp.validate_sprint_manifest_schema(s_obj, root)
                for b_spec in s_obj["batches"]:
                    for exp_rel in b_spec["expected_files"]:
                        self.assertTrue("analysis_part_" in exp_rel, exp_rel)
                        (root / exp_rel).write_text(
                            "# Part Digest\n" + ("Row " * 80) + "\n", encoding="utf-8"
                        )

            man2 = mb.build_chat_meta_manifest(paths=paths, version=11, account="wade")
            waves2 = sp.build_chat_sprint_waves(paths, man2, version=11)
            self.assertEqual(len(waves2), 1)
            s2_txt = (root / waves2[0]["sprint_file_rel"]).read_text("utf-8")
            s2_obj = json.loads(
                s2_txt.split("[SPRINT]\n", 1)[1].split("\n[/SPRINT]", 1)[0]
            )
            b2 = s2_obj["batches"][0]
            self.assertEqual(
                b2["expected_files"],
                [
                    "qs/data/analysis/mega_oct_chat/analysis.md",
                    "qs/data/analysis/mega_oct_chat/summary.md",
                    "qs/data/analysis/mega_oct_chat/details.md",
                ],
            )
            for req in ("PROJECTS_ROOT", "context.proposed.md"):
                self.assertTrue(req in b2["prompt"], self._diag(b2["prompt"], req))

    def test_validateSchema(self) -> None:
        """Accept valid Section-6 manifests and reject malformed batch specs."""
        sp = gemini.CorpusSprintPacker
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
            base = {
                "sprint_id": "valid-sprint-01",
                "title": "Valid Title",
                "target_projects": ["qs"],
                "context_files": ["AGENTS.md"],
                "batches": [
                    {
                        "id": "B1",
                        "title": "Batch 1",
                        "gear": "HIGH",
                        "expected_files": ["qs/data/analysis/c1/summary.md"],
                        "run_tests": False,
                        "prompt": "Valid concise prompt.",
                    }
                ],
            }
            self.assertEqual(
                sp.validate_sprint_manifest_schema(base, root)["sprint_id"],
                "valid-sprint-01",
            )
            for bad in (
                {**base, "batches": [{**base["batches"][0], "id": "x" * 25}]},
                {**base, "batches": [{**base["batches"][0], "expected_files": []}]},
                {**base, "context_files": ["missing_file.md"]},
            ):
                with self.assertRaises(ValueError):
                    sp.validate_sprint_manifest_schema(bad, root)

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify corpus.SprintPacker honors <=650L class and <=65L methods."""
        src = Path(
            inspect.getsourcefile(corpus.SprintPacker) or ""
        ).read_text(encoding="utf-8")
        tree = ast.parse(src)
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

    def test_flow_transcript_exporter(self) -> None:
        """Verify 6-tick fences, NBSP/ZWSP cleanup, and legacy file stubs."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "rfq_template.txt").write_text(
                "To: {to}\n" + "Line\n" * 30, encoding="utf-8"
            )
            p_md = "### PART 1\n\u200b1. First\n\u00a0 \u00a0- Nested bullet"
            leg_body = "\n".join(f"line {i}" for i in range(40))
            f3 = "\x60" * 3
            r_md = (
                "### Assistant Heading\n\n#### File 1: \x60rfq_template.txt\x60\n\n"
                f"{f3}text\n{leg_body}\n{f3}\n\n"
                "| Col A | Col B |\n| --- | --- |\n| 1 | 2 |"
            )
            att_a = takeout.Attachment(
                href="gemx://spec.md", display_name="spec.md (40.0 KB)"
            )
            att_b = takeout.Attachment(
                href="spec-0123456789abcdef.txt", display_name="spec.md"
            )
            t = model.Turn(
                chat_id="legacy_v8_chat",
                timestamp_iso="2026-11-05T20:25:25-07:00",
                timestamp_utc="2026-11-06T03:25:25Z",
                timestamp_epoch=1793935525.0,
                date_ymd="2026-11-05",
                prompt=gemini.Prompt(p_md, attachments=[att_a, att_b]),
                response=model.Response(r_md),
                turn_index=1,
            )
            chat = gemini.Chat(
                chat_id="legacy_v8_chat", account="wade", turns=[t]
            )
            doc, _ = digest.TranscriptExporter.renderTranscript(chat, root)
            for bad in ("\u200b", "\u00a0"):
                self.assertTrue(
                    bad not in doc, self._diag(doc, bad, want=False)
                )
            f6 = "\x60" * 6
            for req in (
                f"{f6}markdown\n### PART 1\n1. First\n   - Nested bullet\n{f6}",
                "LEGACY FENCED BLOCK ELIDED: file=rfq_template.txt",
                "| Col A | Col B |",
                "- **Turn Files:** spec.md (40.0 KB)",
            ):
                self.assertTrue(req in doc, self._diag(doc, req))
            self.assertEqual(doc.count("spec.md"), 1)

    def test_resolveWaveCtx(self) -> None:
        """Keep summaries_only static context <45 KB with zero HCIP/backlog."""
        mb = gemini.CorpusBatchManifestBuilder
        sp = gemini.CorpusSprintPacker
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seed_workspace(root)
            for extra in (
                "config/SPRINTS_BACKLOG.md",
                "hcip/data/hcip_llm_v11.md",
                "hcip/data/hcip_master_v11_addendum.md",
                "hcip/data/mail/VENDOR_QUOTES_VS_BOM.md",
            ):
                p = root / extra
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("# Heavy HCIP Doc\n" * 4000, encoding="utf-8")

            wave_rel = "qs/data/bundles/corpus_chat_summary_wave_01.md"
            (root / wave_rel).parent.mkdir(parents=True, exist_ok=True)
            (root / wave_rel).write_text("# Wave\n", encoding="utf-8")

            ctx = sp.resolve_wave_context_files(
                root, 11, wave_rel, stream="chat", wave_mode="summaries_only"
            )
            self.assertEqual(
                ctx,
                [
                    "AGENTS.md",
                    "config/prompts/profiles/gemini_web.md",
                    mb.PROMPT_CHAT_T1_REL,
                    wave_rel,
                ],
            )
            static_b = sum((root / r).stat().st_size for r in ctx[:-1])
            self.assertLess(static_b, 45 * 1024)

    def test_buildChatWaves_layers(self) -> None:
        """Verify 200 KB wave cap, 5-file summaries_only, and 4..8 details_only."""
        mb = gemini.CorpusBatchManifestBuilder
        sp = gemini.CorpusSprintPacker
        self.assertEqual(sp.MAX_WAVE_BUNDLE_BYTES, 200 * 1024)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seed_workspace(root)
            chats = [
                gemini.Chat(
                    chat_id=f"layer_chat_{idx:02d}", account="wade",
                    turns=[self._mk_turn(
                        f"layer_chat_{idx:02d}", 1, "2026-12-02",
                        1796170000.0 + idx * 3600, f"HCIP SE 30 check {idx}.",
                        "Engineering response " * 40,
                    )],
                )
                for idx in range(1, 12)
            ]
            store.IntermediaryStore(paths, "wade").upsertChats(
                chats, record_provenance=False
            )
            for idx in range(1, 11):
                cid = f"layer_chat_{idx:02d}"
                a_dir = paths.chat_analysis_dir(cid)
                a_dir.mkdir(parents=True, exist_ok=True)
                (a_dir / "summary.md").write_text(
                    f"# Summary {cid}\n" + ("Summary line for HCIP synthesis.\n" * 60)
                    + '\n[RECORDS_JSONL]\n{"kind":"FACT"}\n[/RECORDS_JSONL]\n',
                    encoding="utf-8",
                )
            man_a = mb.build_chat_meta_manifest(
                paths=paths, version=11, account="wade", summaries_only=True
            )
            waves_a = sp.build_chat_sprint_waves(paths, man_a, version=11)
            self.assertEqual(len(waves_a), 1)
            sa_txt = (root / waves_a[0]["sprint_file_rel"]).read_text("utf-8")
            sa_obj = json.loads(
                sa_txt.split("[SPRINT]\n", 1)[1].split("\n[/SPRINT]", 1)[0]
            )
            self.assertEqual(
                sa_obj["batches"][0]["expected_files"],
                ["qs/data/analysis/layer_chat_11/analysis.md"],
            )
            self.assertFalse("hcip/data/hcip_llm_v11.md" in sa_obj["context_files"])

            man_b = mb.build_chat_meta_manifest(
                paths=paths, version=11, account="wade", details_only=True
            )
            waves_b = sp.build_chat_sprint_waves(paths, man_b, version=11)
            self.assertEqual([w["batch_count"] for w in waves_b], [5, 5])
            for w_item in waves_b:
                self.assertLessEqual(w_item["wave_bytes"], 180 * 1024)
                sb_txt = (root / w_item["sprint_file_rel"]).read_text("utf-8")
                sb_obj = json.loads(
                    sb_txt.split("[SPRINT]\n", 1)[1].split("\n[/SPRINT]", 1)[0]
                )
                sp.validate_sprint_manifest_schema(sb_obj, root)
                exp_pair = sb_obj["batches"][0]["expected_files"]
                self.assertEqual(
                    [p.rsplit("/", 1)[-1] for p in exp_pair],
                    ["summary.md", "details.md"],
                )

    def test_buildAudioxWaves_layers(self) -> None:
        """Verify AudioX summaries_only (<45 KB), details_only, and >200 KB."""
        mb = gemini.CorpusBatchManifestBuilder
        sp = gemini.CorpusSprintPacker
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seed_workspace(root)
            ax_root = root / "hcip" / "data" / "audio"
            ax_root.mkdir(parents=True, exist_ok=True)
            (ax_root / "hcip_primer.md").write_text("# Entity Primer\n" * 200, "utf-8")
            (root / "hcip" / "data" / "hcip_llm_v11.md").write_text(
                "# HCIP v11\n" * 2000, encoding="utf-8"
            )
            w1_dir = ax_root / "meetings" / "20261101-wave01-239kb"
            w2_dir = ax_root / "meetings" / "20261102-wave02-376kb"
            w1_dir.mkdir(parents=True, exist_ok=True)
            w2_dir.mkdir(parents=True, exist_ok=True)
            (w1_dir / "transcript.md").write_text(
                "[00:05] **Wade Holst:** Verbatim 239 KB transcript line.\n" * 3800,
                encoding="utf-8",
            )
            (w2_dir / "transcript.md").write_text(
                "[00:05] **Todd Holst:** Verbatim 376 KB transcript line.\n" * 6000,
                encoding="utf-8",
            )
            sum_man = mb.build_audiox_transcript_manifest(
                root, ax_root, version=11, summaries_only=True
            )
            sum_waves = sp.build_audiox_sprint_waves(
                root, ax_root, sum_man, version=11, wave_mode="summaries_only"
            )
            self.assertGreaterEqual(len(sum_waves), 4)
            self.assertEqual(sum_waves[0]["sprint_id"], "ax-sum-w01")
            for w in sum_waves:
                self.assertLessEqual(w["wave_bytes"], sp.MAX_WAVE_BUNDLE_BYTES)
                static_b = sum((root / r).stat().st_size for r in w["context_files"][:-1])
                self.assertLess(static_b, 45 * 1024)

            for idx in range(1, 11):
                it_dir = ax_root / "moonshots" / f"202611{idx:02d}-ep{idx:02d}"
                it_dir.mkdir(parents=True, exist_ok=True)
                (it_dir / "transcript.md").write_text(
                    "[00:01] **Host:** Line.\n" * 20, encoding="utf-8"
                )
                (it_dir / "summary.md").write_text(
                    f"# Summary {idx}\n" + ("Summary bullet.\n" * 50)
                    + '\n[RECORDS_JSONL]\n{"kind":"FACT"}\n[/RECORDS_JSONL]\n',
                    encoding="utf-8",
                )
            det_man = mb.build_audiox_transcript_manifest(
                root, ax_root, version=11, details_only=True
            )
            det_waves = sp.build_audiox_sprint_waves(
                root, ax_root, det_man, version=11, wave_mode="details_only"
            )
            self.assertEqual([w["batch_count"] for w in det_waves], [5, 5])
            self.assertEqual(det_waves[0]["sprint_id"], "ax-det-v11-w01")

    def test_buildChatWaves_epoch(self) -> None:
        """Embed layer_a_epoch and prompt_sha12 directives inside waves."""
        mb = gemini.CorpusBatchManifestBuilder
        sp = gemini.CorpusSprintPacker
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seed_workspace(root)
            store.IntermediaryStore(paths, "wade").upsertChats(
                [
                    gemini.Chat(
                        chat_id="c_epoch_wave1",
                        account="wade",
                        turns=[
                            self._mk_turn(
                                "c_epoch_wave1",
                                1,
                                "2026-12-06",
                                1796625600.0,
                                "HCIP SE 30 800 VDC pilot wave check.",
                                "Verified 800 VDC sizing.",
                            )
                        ],
                    )
                ],
                record_provenance=False,
            )

            man = mb.build_chat_meta_manifest(
                paths=paths,
                version=11,
                account="wade",
                layer_a_epoch=3,
                pilot=True,
            )
            waves = sp.build_chat_sprint_waves(paths, man, version=11)
            self.assertEqual(len(waves), 1)
            self.assertEqual(waves[0]["layer_a_epoch"], 3)
            self.assertTrue(waves[0]["pilot"])
            s_txt = (root / waves[0]["sprint_file_rel"]).read_text("utf-8")
            s_obj = json.loads(
                s_txt.split("[SPRINT]\n", 1)[1].split("\n[/SPRINT]", 1)[0]
            )
            b_prompt = s_obj["batches"][0]["prompt"]
            for req in (
                "layer_a_epoch: 3",
                f"prompt_sha12: {man['prompt_sha12']}",
            ):
                self.assertTrue(req in b_prompt, self._diag(b_prompt, req))
            self.assertTrue(
                "\x60" not in b_prompt,
                self._diag(b_prompt, "\x60", want=False),
            )
            self.assertLessEqual(len(b_prompt), 800)


if __name__ == "__main__":
    unittest.main()
