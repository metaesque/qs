#!/usr/bin/env python3
"""Unit tests for CorpusBatchManifestBuilder, layer wave modes, and OPSEC digests."""

import ast
import importlib.util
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
    PROJECTS_ROOT / "audio" / "lib" / "python",
    PROJECTS_ROOT / "hcip" / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # WorkspacePaths
from mxy.core import workspace  # noqa: E402  # PromptLoader
from mxy.qs.takeout import gemini  # noqa: E402  # Chat, CorpusBatchManifestBuilder, Prompt
from mxy.qs.takeout.gemini import corpus, digest, model, store  # noqa: E402  # EpochArchiver, ManifestBuilder, MegaChatSplitter, SprintPacker, ForensicPacker, SprintAuditWaveExporter, Response, Turn, IntermediaryStore


class TestCorpusBatchManifestBuilder(unittest.TestCase):
    """Verify Master Prompts hygiene, session grouping, layers, and OPSEC."""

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
            chat_id=cid, timestamp_iso=iso, timestamp_utc=iso,
            timestamp_epoch=ep, date_ymd=ymd,
            prompt=gemini.Prompt(
                p_txt, token_count=12, token_count_source="bytes_estimate"
            ),
            response=model.Response(
                r_txt, code_block_count=0, capture_channels=[],
                emitted_files=[], token_count=24,
                token_count_source="bytes_estimate",
            ),
            turn_index=idx, prompt_tokens=12, thinking_tokens=0,
            response_tokens=24, total_tokens=36,
            token_count_source="bytes_estimate",
        )

    @staticmethod
    def _seed_workspace_prompts(root: Path) -> Any:
        """Create temporary qs/hcip/audiox folders and copy canonical prompts."""
        mb = gemini.CorpusBatchManifestBuilder
        for proj in ("qs", "hcip", "audio"):
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / proj / sub).mkdir(parents=True, exist_ok=True)
        (root / "config" / "prompts" / "profiles").mkdir(parents=True, exist_ok=True)
        (root / "config" / "prompts" / "snippets").mkdir(parents=True, exist_ok=True)
        (root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
        (root / "config" / "prompts" / "profiles" / "gemini_web.md").write_text(
            "# Web\n", encoding="utf-8"
        )
        (root / "hcip" / "data" / "hcip_llm_v11.md").write_text(
            "# HCIP v11\n", encoding="utf-8"
        )
        for rel in (
            mb.PROMPT_RECORDING_REL,
            mb.PROMPT_CHAT_T1_REL,
            mb.PROMPT_CHAT_T2_REL,
            "config/prompts/corpus_wave_layer_a.md",
            "config/prompts/corpus_wave_layer_b.md",
            "config/prompts/corpus_wave_combined.md",
            "config/prompts/corpus_megachat_part.md",
            "config/prompts/sprint_forensic_reducer.md",
        ):
            src = PROJECTS_ROOT / rel
            if src.is_file():
                dst = root / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        src_snips = PROJECTS_ROOT / "config" / "prompts" / "snippets"
        if src_snips.is_dir():
            for cand in src_snips.iterdir():
                if (
                    not workspace.PromptLoader.isIgnoredPromptFile(cand.name)
                    and cand.is_file()
                    and cand.suffix == ".md"
                ):
                    (root / "config" / "prompts" / "snippets" / cand.name).write_text(
                        cand.read_text(encoding="utf-8"), encoding="utf-8"
                    )
        return qs.WorkspacePaths(projects_root=root, environ={})

    def test_loadTemplate(self) -> None:
        """Verify Master Prompts and externalized corpus/forensic templates."""
        mb = gemini.CorpusBatchManifestBuilder
        self.assertTrue(issubclass(mb, corpus.ManifestBuilder))
        cur_sym, tick, em_dash = chr(36), chr(96), "\u2014"
        bad_mid = "Wade " + "Martin " + "Holst"
        loader = workspace.PromptLoader(projects_root=PROJECTS_ROOT)
        for rel in (
            mb.PROMPT_RECORDING_REL,
            mb.PROMPT_CHAT_T1_REL,
            mb.PROMPT_CHAT_T2_REL,
            "config/prompts/corpus_wave_layer_a.md",
            "config/prompts/corpus_wave_layer_b.md",
            "config/prompts/corpus_wave_combined.md",
            "config/prompts/corpus_megachat_part.md",
            "config/prompts/sprint_forensic_reducer.md",
        ):
            raw_txt = mb.load_prompt_template(PROJECTS_ROOT, rel)
            exp_txt = loader.readPromptTemplate(Path(rel).stem, strict=True)
            for txt in (raw_txt, exp_txt):
                for bad in (tick, cur_sym, em_dash, bad_mid):
                    self.assertTrue(bad not in txt, self._diag(txt, bad, want=False))
            self.assertTrue(
                "{{SNIPPET:" not in exp_txt,
                self._diag(exp_txt, "{{SNIPPET:", want=False),
            )

    def test_flow_wave_prompts(self) -> None:
        """Verify PromptLoader hydration across EpochArchiver, Packer, Splitter."""
        sp, ms, ea = corpus.SprintPacker, corpus.MegaChatSplitter, corpus.EpochArchiver
        charter = ea.formatEpochPrompt(4, "abcdef012345")
        self.assertTrue("layer_a_epoch: 4" in charter, self._diag(charter, "layer_a_epoch: 4"))
        self.assertTrue("abcdef012345" in charter, self._diag(charter, "abcdef012345"))
        self.assertTrue("\x60" not in charter, self._diag(charter, "\x60", want=False))

        sess = {
            "chat_ids": ["c_ext_01"],
            "turn_1": {"expected_outputs": ["qs/data/analysis/c_ext_01/analysis.md"]},
            "turn_2": {
                "expected_outputs": [
                    "qs/data/analysis/c_ext_01/summary.md",
                    "qs/data/analysis/c_ext_01/details.md",
                ]
            },
        }
        ax_item = {"collection": "meetings", "item_name": "20261201-call"}
        for mode in ("summaries_only", "details_only", "both"):
            cb = sp._buildChatBatch(
                1, sess, "qs/data/bundles/w01.md", 12, mode, 4, "abcdef012345"
            )
            ab = sp._buildAudioxBatch(
                1, ax_item, "hcip/data/audio/meetings/20261201-call",
                "hcip/data/audio/sprint_waves/w01.md", 12, mode,
            )
            for b_spec in (cb, ab):
                p_txt = b_spec["prompt"]
                self.assertLessEqual(len(p_txt), 800)
                self.assertTrue("{{" not in p_txt, self._diag(p_txt, "{{", want=False))
                self.assertTrue("\x60" not in p_txt, self._diag(p_txt, "\x60", want=False))
            if mode != "details_only":
                self.assertTrue("layer_a_epoch: 4" in cb["prompt"], cb["prompt"])

        p_chat = ms.buildPartBatch(
            1,
            {
                "chat_ids": ["c_mega_01"], "_part_index": 2, "_part_total": 5,
                "turn_1": {"expected_outputs": ["qs/data/analysis/c_mega_01/analysis_part_02_of_05.md"]},
            },
            "qs/data/bundles/w_mega.md",
        )
        p_ax = ms.buildAudioxBatch(
            1,
            {
                "collection": "meetings", "item_name": "20261201-long",
                "_part_index": 2, "_part_total": 5,
                "expected_outputs": ["hcip/data/audio/meetings/20261201-long/analysis_part_02_of_05.md"],
            },
            "hcip/data/audio/sprint_waves/w_mega.md",
        )
        for p_spec in (p_chat, p_ax):
            self.assertTrue("Part 2/5" in p_spec["prompt"], p_spec["prompt"])
            self.assertTrue("{{" not in p_spec["prompt"], p_spec["prompt"])
            self.assertTrue("\x60" not in p_spec["prompt"], p_spec["prompt"])

    def test_flow_reducer_prompts(self) -> None:
        """Load forensic reducer and Mission Control prompts strictly from root."""
        fp, exp = digest.ForensicPacker, digest.SprintAuditWaveExporter
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seed_workspace_prompts(root)
            decoy_dir = root / "qs" / "config" / "prompts"
            decoy_dir.mkdir(parents=True, exist_ok=True)
            (decoy_dir / "sprint_forensic_reducer.md").write_text(
                "DECOY_LEGACY_QS_PROMPT\n", encoding="utf-8"
            )
            self.assertEqual(exp.PROMPT_REL, "config/prompts/sprint_forensic_reducer.md")
            red_p = exp.renderReducerPrompt(
                paths, "qs/data/bundles/sprint_audit_delta_pack.txt", 3
            )
            mc_p = fp.buildAuditPrompt("qs/data/bundles/sprint_pack.txt", 3, root)
            for out_p in (red_p, mc_p):
                self.assertTrue("DECOY_LEGACY_QS_PROMPT" not in out_p, out_p)
                self.assertTrue("{{" not in out_p, out_p)
                self.assertTrue("\x60" not in out_p, out_p)
            self.assertTrue("SPRINT_ENGINE_AUDIT.md" in red_p, red_p)
            self.assertTrue("10-minute one-shot sprints" in mc_p, mc_p)

    def test_buildChatManifest_grouping(self) -> None:
        """Group >=10T solo chats separately from <=3 tiny <15KB chats."""
        mb = gemini.CorpusBatchManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seed_workspace_prompts(root)
            istore = store.IntermediaryStore(paths, "wade")
            sub_turns = [
                self._mk_turn(
                    "sub_hcip_12t", idx, "2026-11-29", 1795946400.0 + idx * 60,
                    f"Turn {idx} HCIP 800 VDC microgrid and SE 30.",
                    f"Turn {idx} detailed engineering answer.",
                )
                for idx in range(1, 13)
            ]
            tiny_chats = [
                gemini.Chat(
                    chat_id=f"tiny_hcip_{k}", account="wade",
                    turns=[
                        self._mk_turn(
                            f"tiny_hcip_{k}", j, "2026-11-28",
                            1795830000.0 + k * 600 + j * 60,
                            f"Quick HCIP BRID check #{k}.{j}",
                            f"BRID answer #{k}.{j} turnout elevation.",
                        )
                        for j in (1, 2)
                    ],
                )
                for k in range(1, 5)
            ]
            c_sub = gemini.Chat(chat_id="sub_hcip_12t", account="wade", turns=sub_turns)
            istore.upsertChats([c_sub, *tiny_chats], record_provenance=False)

            out_json = paths.bundles_dir() / "meta_chat_queue.json"
            manifest = mb.build_chat_meta_manifest(
                paths=paths, version=11, account="wade", out_path=out_json
            )
            self.assertTrue(out_json.is_file())
            self.assertEqual(manifest["candidate_chat_count"], 5)
            self.assertEqual(manifest["solo_session_count"], 1)
            self.assertEqual(manifest["grouped_tiny_session_count"], 2)
            solo = [
                s for s in manifest["sessions"] if s["session_mode"] == "solo_2_turn"
            ][0]
            self.assertTrue("hcip/data/hcip_llm_v11.md" not in solo["turn_1"]["files"])
            self.assertTrue("hcip/data/hcip_llm_v11.md" in solo["turn_2"]["files"])

    def test_buildAudioxQueue_raw(self) -> None:
        """Report untranscribed AudioX folders alongside transcribed items."""
        mb = gemini.CorpusBatchManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seed_workspace_prompts(root)
            ax_base = root / "hcip" / "data" / "audio" / "meetings"
            mtg_dir = ax_base / "20261129-1842-Bros"
            raw_dir = ax_base / "20261102-1911-MarkEvanSpeaker"
            mtg_dir.mkdir(parents=True)
            raw_dir.mkdir(parents=True)
            ts_ln = "[00" + ":05] **Wade Holst:** Speech line.\n"
            (mtg_dir / "transcript.md").write_text(ts_ln * 15, encoding="utf-8")
            (raw_dir / "original.m4a").write_bytes(b"m4a")
            ax_man = mb.build_audiox_transcript_manifest(
                projects_root=root,
                audiox_root=root / "hcip" / "data" / "audio",
                version=11,
            )
            self.assertEqual(ax_man["queued_item_count"], 1)
            self.assertEqual(
                ax_man["raw_audio_untranscribed"],
                ["meetings/20261102-1911-MarkEvanSpeaker"],
            )

    def test_buildChatManifest_layers(self) -> None:
        """Skip valid RECORDS_JSONL summaries and emit summary+details targets."""
        mb = gemini.CorpusBatchManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seed_workspace_prompts(root)
            cids = ("chat_done_sum", "chat_stale_sum", "chat_missing_sum")
            chats = [
                gemini.Chat(
                    chat_id=cid, account="wade",
                    turns=[
                        self._mk_turn(
                            cid, 1, "2026-12-01", 1796120000.0 + idx * 3600,
                            f"HCIP SE 30 800 VDC check {cid}.",
                            "Verified engineering response.",
                        )
                    ],
                )
                for idx, cid in enumerate(cids, start=1)
            ]
            store.IntermediaryStore(paths, "wade").upsertChats(
                chats, record_provenance=False
            )
            done_dir = paths.chat_analysis_dir("chat_done_sum")
            done_dir.mkdir(parents=True, exist_ok=True)
            (done_dir / "summary.md").write_text(
                '# Summary\n\n[RECORDS_JSONL]\n{"kind":"FACT"}\n[/RECORDS_JSONL]\n',
                encoding="utf-8",
            )
            stale_dir = paths.chat_analysis_dir("chat_stale_sum")
            stale_dir.mkdir(parents=True, exist_ok=True)
            (stale_dir / "summary.md").write_text(
                "# Legacy Summary\n" + ("Prose line. " * 30) + "\n",
                encoding="utf-8",
            )

            sum_man = mb.build_chat_meta_manifest(
                paths=paths, version=11, account="wade", summaries_only=True
            )
            self.assertEqual(sum_man["wave_mode"], "summaries_only")
            queued = {cid for s in sum_man["sessions"] for cid in s["chat_ids"]}
            self.assertEqual(queued, {"chat_stale_sum", "chat_missing_sum"})
            for s_item in sum_man["sessions"]:
                self.assertIsNone(s_item["turn_2"])

            forced = mb.build_chat_meta_manifest(
                paths=paths, version=11, account="wade",
                summaries_only=True, force_reanalyze=True,
            )
            self.assertEqual(forced["candidate_chat_count"], 3)

            det_man = mb.build_chat_meta_manifest(
                paths=paths, version=11, account="wade", details_only=True
            )
            det_ids = {s["chat_ids"][0] for s in det_man["sessions"]}
            self.assertEqual(det_ids, {"chat_done_sum", "chat_stale_sum"})
            outs = det_man["sessions"][0]["turn_1"]["expected_outputs"]
            self.assertEqual(
                [p.rsplit("/", 1)[-1] for p in outs], ["summary.md", "details.md"]
            )

    def test_normWaveMode(self) -> None:
        """Reject mutually exclusive summaries_only and details_only flags."""
        with self.assertRaises(ValueError):
            gemini.CorpusBatchManifestBuilder.normalize_wave_mode(
                summaries_only=True, details_only=True
            )

    def test_buildAudioxQueue_layers(self) -> None:
        """Verify AudioX summaries_only, 5-file details_only, and dry_run."""
        mb = gemini.CorpusBatchManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seed_workspace_prompts(root)
            ax_root = root / "hcip" / "data" / "audio"
            ax_root.mkdir(parents=True, exist_ok=True)
            (root / "config" / "SPRINTS_BACKLOG.md").write_text("# Backlog\n", "utf-8")
            (ax_root / "hcip_primer.md").write_text("# Primer\n", encoding="utf-8")
            base_files = mb.resolve_hcip_baseline_files(root, version=11)
            self.assertTrue("config/SPRINTS_BACKLOG.md" not in base_files)

            ts_ln = "[00" + ":01] **Wade Holst:** Line.\n"
            for nm in ("20261101-done", "20261102-stale", "20261103-fresh"):
                d = ax_root / "meetings" / nm
                d.mkdir(parents=True, exist_ok=True)
                (d / "transcript.md").write_text(ts_ln * 16, encoding="utf-8")
            (ax_root / "meetings" / "20261101-done" / "summary.md").write_text(
                '# Summary\n\n[RECORDS_JSONL]\n{"kind":"FACT"}\n[/RECORDS_JSONL]\n',
                encoding="utf-8",
            )
            (ax_root / "meetings" / "20261102-stale" / "summary.md").write_text(
                "# Pre-v2.9 Summary\n" + ("Line. " * 45) + "\n", encoding="utf-8"
            )

            out_dry = ax_root / "dry_queue.json"
            sum_man = mb.build_audiox_transcript_manifest(
                projects_root=root, audiox_root=ax_root, version=11,
                summaries_only=True, out_path=out_dry, dry_run=True,
            )
            self.assertFalse(out_dry.exists())
            self.assertEqual(
                [it["item_name"] for it in sum_man["items"]],
                ["20261102-stale", "20261103-fresh"],
            )
            it0 = sum_man["items"][0]
            self.assertTrue("hcip/data/hcip_llm_v11.md" not in it0["files"])
            self.assertTrue("hcip/data/audio/hcip_primer.md" in it0["files"])

            det_man = mb.build_audiox_transcript_manifest(
                projects_root=root, audiox_root=ax_root, version=11, details_only=True
            )
            self.assertEqual(
                det_man["items"][0]["expected_outputs"],
                [
                    "meetings/20261101-done/summary.md",
                    "meetings/20261101-done/details.md",
                ],
            )

    def test_renderFamilyDigest(self) -> None:
        """Scrub OPSEC, DO-NOT-INGEST, middle name, and currency symbols."""
        raw_notes = "\n".join(
            [
                "- Confirmed NW corner of SE 30 clears CNRL road curve.",
                "- Internal floor at 7.25 USD/GPU-hr on Vera Rubin NVL72 [TIER-1-PROJECT-OPSEC].",
                "- Personal medical syncope note [DO-NOT-INGEST-PERSONAL-OR-THIRD-PARTY].",
                "- Stripped CA" + chr(36) + "609,000 Ontario HST illusion for Wade "
                + "Martin " + "Holst.",
            ]
        )
        fam = gemini.CorpusBatchManifestBuilder.render_family_progress_digest(raw_notes)
        for req in (
            "Confirmed NW corner of SE 30",
            "609,000 CAD Ontario HST illusion for Wade Holst.",
        ):
            self.assertTrue(req in fam, self._diag(fam, req))
        for bad in ("7.25", "Vera Rubin", "syncope", "DO-NOT-INGEST", "\x60"):
            self.assertTrue(bad not in fam, self._diag(fam, bad, want=False))

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify qs_takeout CLI loads and ManifestBuilder honors AST caps."""
        cli_file = PROJECT_ROOT / "bin" / "qs_takeout.py"
        spec = importlib.util.spec_from_file_location(cli_file.stem, cli_file)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertTrue(hasattr(mod, "main"))

        src = Path(inspect.getsourcefile(corpus.ManifestBuilder) or "").read_text("utf-8")
        tree = ast.parse(src)
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 650, node.name)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 65, node.name)

    def test_buildChatManifest_epoch(self) -> None:
        """Archive summary.md below epoch and stamp layer_a_epoch headers."""
        mb = gemini.CorpusBatchManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seed_workspace_prompts(root)
            istore = store.IntermediaryStore(paths, "wade")
            for idx, cid in enumerate(("chat_ep1", "chat_ep2"), start=1):
                istore.upsertChats(
                    [
                        gemini.Chat(
                            chat_id=cid, account="wade",
                            turns=[
                                self._mk_turn(
                                    cid, 1, "2026-12-03", 1796290000.0 + idx * 3600,
                                    f"Evaluate HCIP SE 30 800 VDC busway for {cid}.",
                                    "Verified 800 VDC feeder ampacity and heat recovery.",
                                )
                            ],
                        )
                    ],
                    record_provenance=False,
                )
            for cid, ep, sha in (("chat_ep1", 1, "001122334455"), ("chat_ep2", 2, "aabbccddeeff")):
                d = paths.chat_analysis_dir(cid)
                d.mkdir(parents=True, exist_ok=True)
                (d / "summary.md").write_text(
                    f"# Summary\n- **layer_a_epoch:** {ep}\n- **prompt_sha12:** {sha}\n\n"
                    '[RECORDS_JSONL]\n{"kind":"MEM"}\n[/RECORDS_JSONL]\n',
                    encoding="utf-8",
                )

            man = mb.build_chat_meta_manifest(
                paths=paths, version=11, account="wade",
                summaries_only=True, layer_a_epoch=2, reanalyze_below_epoch=2,
            )
            self.assertEqual(man["layer_a_epoch"], 2)
            self.assertEqual(man["candidate_chat_count"], 1)
            self.assertEqual(man["sessions"][0]["chat_ids"], ["chat_ep1"])
            t1_p = man["sessions"][0]["turn_1"]["prompt"]
            self.assertTrue("layer_a_epoch" in t1_p, self._diag(t1_p, "layer_a_epoch"))
            self.assertFalse((paths.chat_analysis_dir("chat_ep1") / "summary.md").exists())
            self.assertTrue((root / man["archived_legacy_summaries"][0]).is_file())

    def test_buildChatManifest_pilot(self) -> None:
        """Select strictly 1 newest eligible chat in solo mode for pilot."""
        mb = gemini.CorpusBatchManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seed_workspace_prompts(root)
            chats = [
                gemini.Chat(
                    chat_id=f"pilot_cand_{idx}", account="wade",
                    turns=[
                        self._mk_turn(
                            f"pilot_cand_{idx}", 1, ymd, 1796100000.0 + idx * 86400,
                            f"HCIP SE 30 pilot verification #{idx}.",
                            "Pilot engineering verification.",
                        )
                    ],
                )
                for idx, ymd in enumerate(("2026-12-01", "2026-12-04", "2026-12-06"), start=1)
            ]
            store.IntermediaryStore(paths, "wade").upsertChats(
                chats, record_provenance=False
            )
            pilot_man = mb.build_chat_meta_manifest(
                paths=paths, version=11, account="wade", pilot=True
            )
            self.assertTrue(pilot_man["pilot"])
            self.assertEqual(pilot_man["candidate_chat_count"], 1)
            self.assertEqual(pilot_man["solo_session_count"], 1)
            self.assertEqual(pilot_man["sessions"][0]["chat_ids"], ["pilot_cand_3"])

    @staticmethod
    def _seed_v12_hcip(root: Path) -> None:
        """Populate categorized v12 HCIP project.json and baseline files."""
        hcip_data = root / "hcip" / "data"
        for sub in (
            "spec/compiled", "finance/renders", "mail", "tasks",
            "audio", "releases/_legacy/v11",
        ):
            (hcip_data / sub).mkdir(parents=True, exist_ok=True)
        (hcip_data / "project.json").write_text(
            json.dumps({
                "major_version": 12,
                "canonical_paths": {
                    "llm_md": "spec/compiled/llm.md",
                    "bom_json": "finance/bom.json",
                    "cpa_json": "finance/cpa.json",
                    "webapp_html": "finance/renders/webapp.html",
                },
            }),
            encoding="utf-8",
        )
        (hcip_data / "audio" / "audiox_project.json").write_text(
            json.dumps({
                "primerAttachment": "audio/hcip_primer.md",
                "contextAttachments": [
                    {"candidates": ["spec/compiled/llm.md", "hcip_llm_v{VER}.md"]},
                    {"candidates": ["SPEC_INDEX.md"]},
                    {"candidates": ["finance/bom.json"]},
                    {"candidates": ["spec/compiled/master_addendum.md"], "sameVersionOnly": True},
                    {"candidates": ["mail/VENDOR_QUOTES_VS_BOM.md"]},
                    {"candidates": ["tasks/FUTURE_TICKLERS.md"]},
                ],
            }),
            encoding="utf-8",
        )
        html_stub = "<" + "html></" + "html>\n"
        for rel, body in (
            ("audio/hcip_primer.md", "# Primer\n"),
            ("spec/compiled/llm.md", "# HCIP v12 LLM\n"),
            ("spec/compiled/master_addendum.md", "# v12 Addendum\n"),
            ("SPEC_INDEX.md", "# Spec Index\n"),
            ("finance/bom.json", '{"ver":12}\n'),
            ("finance/cpa.json", '{"hurdle":0.10}\n'),
            ("finance/renders/webapp.html", html_stub),
            ("mail/VENDOR_QUOTES_VS_BOM.md", "# Quotes\n"),
            ("tasks/FUTURE_TICKLERS.md", "# Ticklers\n"),
            ("releases/_legacy/v11/hcip_llm_v11.md", "# Legacy v11\n"),
        ):
            (hcip_data / rel).write_text(body, encoding="utf-8")
        (hcip_data / "hcip_llm_v11.md").unlink(missing_ok=True)

    def test_resolveHcipFiles(self) -> None:
        """Resolve categorized v12 baselines and legacy v11 archive paths."""
        mb = gemini.CorpusBatchManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seed_workspace_prompts(root)
            self._seed_v12_hcip(root)

            v12_files = mb.resolve_hcip_baseline_files(root)
            for req in (
                "hcip/data/audio/hcip_primer.md",
                "hcip/data/spec/compiled/llm.md",
                "hcip/data/SPEC_INDEX.md",
                "hcip/data/finance/bom.json",
                "hcip/data/finance/cpa.json",
                "hcip/data/mail/VENDOR_QUOTES_VS_BOM.md",
                "hcip/data/tasks/FUTURE_TICKLERS.md",
            ):
                self.assertTrue(req in v12_files, f"Missing {req}: {v12_files}")
            self.assertFalse("hcip/data/finance/renders/webapp.html" in v12_files)

            v11_files = mb.resolve_hcip_baseline_files(root, version=11)
            self.assertTrue("hcip/data/releases/_legacy/v11/hcip_llm_v11.md" in v11_files)
            self.assertFalse("hcip/data/spec/compiled/master_addendum.md" in v11_files)

    def test_buildChatManifest_rotate(self) -> None:
        """Rotate stale v11 details.md into _legacy_archive under v12."""
        mb = gemini.CorpusBatchManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seed_workspace_prompts(root)
            self._seed_v12_hcip(root)
            istore = store.IntermediaryStore(paths, "wade")
            for idx, cid in enumerate(("chat_v11_rot", "chat_v12_cur"), start=1):
                istore.upsertChats(
                    [
                        gemini.Chat(
                            chat_id=cid, account="wade",
                            turns=[
                                self._mk_turn(
                                    cid, 1, "2026-12-06", 1796550000.0 + idx * 3600,
                                    f"HCIP SE 30 800 VDC v12 audit {cid}.",
                                    "Verified 800 VDC busway and thermal loop.",
                                )
                            ],
                        )
                    ],
                    record_provenance=False,
                )
                c_dir = paths.chat_analysis_dir(cid)
                c_dir.mkdir(parents=True, exist_ok=True)
                (c_dir / "summary.md").write_text(
                    '# Summary\n- **layer_a_epoch:** 1\n\n[RECORDS_JSONL]\n{"kind":"FACT"}\n[/RECORDS_JSONL]\n',
                    encoding="utf-8",
                )
            rot_dir = paths.chat_analysis_dir("chat_v11_rot")
            (rot_dir / "details.md").write_text(
                "# Details\n- **project_version:** 11\n- **layer_b_epoch:** 1\n"
                "- **prompt_sha12:** 112233445566\n\n" + ("Old v11 details body. " * 8),
                encoding="utf-8",
            )
            cur_dir = paths.chat_analysis_dir("chat_v12_cur")
            (cur_dir / "details.md").write_text(
                "# Details\n- **project_version:** 12\n- **layer_b_epoch:** 1\n"
                "- **prompt_sha12:** aabbccddeeff\n\n" + ("Current v12 details body. " * 8),
                encoding="utf-8",
            )

            det_man = mb.build_chat_meta_manifest(
                paths=paths, account="wade", details_only=True
            )
            self.assertEqual(det_man["target_version"], 12)
            self.assertEqual(det_man["candidate_chat_count"], 1)
            self.assertFalse((rot_dir / "details.md").exists())
            arch_p = rot_dir / "_legacy_archive" / "details_v11_epoch1_112233445566.md"
            self.assertTrue(arch_p.is_file())
            self.assertTrue((cur_dir / "details.md").is_file())


if __name__ == "__main__":
    unittest.main()
