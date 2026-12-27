#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.digest.SprintAuditWaveExporter."""

import ast
import contextlib
import importlib.util
import inspect
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
from typing import Any
from unittest import mock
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
from mxy.core import workspace  # noqa: E402  # GeminiTokenCounter
from mxy.qs import takeout  # noqa: E402  # ProgressReporter
from mxy.qs.takeout.gemini import digest, model, store  # noqa: E402  # SprintAuditWaveExporter, ForensicPacker, Chat, Prompt, Response, Turn, IntermediaryStore


class TestSprintAuditWaveExporter(unittest.TestCase):
    """Verify Layer-1 kind='audit' waves and <=120 KB Layer-2 delta reducer."""

    _cli_mod: Any = None

    @classmethod
    def setUpClass(cls) -> None:
        """Bind offline token counter and cache qs_takeout CLI module once."""
        fast = workspace.GeminiTokenCounter(
            projects_root=Path("/nonexistent"),
            home_dir=Path("/nonexistent"),
            environ={},
        )
        cls._tok_patches = [
            mock.patch.object(workspace.GeminiTokenCounter, attr, return_value=fast)
            for attr in ("getDefault", "get_default")
            if hasattr(workspace.GeminiTokenCounter, attr)
        ]
        for p in cls._tok_patches:
            p.start()
        cli_path = PROJECT_ROOT / "bin" / "qs_takeout.py"
        spec = importlib.util.spec_from_file_location("qs_takeout_audit_suite", cli_path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        cls._cli_mod = mod

    @classmethod
    def tearDownClass(cls) -> None:
        """Restore the default GeminiTokenCounter singleton seam."""
        for p in getattr(cls, "_tok_patches", ()):
            p.stop()

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[:120]!r})"

    @staticmethod
    def _seedAuditWorkspace(root: Path, failing_count: int = 2) -> Any:
        """Seed 1 clean 1-shot sprint plus failing_count non-1-shot sprints."""
        for sub in ("bin", "config/prompts", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        src_tpl = PROJECT_ROOT / "config" / "prompts" / "sprint_forensic_reducer.md"
        if src_tpl.is_file():
            shutil.copyfile(
                src_tpl, root / "qs" / "config" / "prompts" / "sprint_forensic_reducer.md"
            )
        sprints_dir = root / "tasks" / "data" / "sprints"
        sprints_dir.mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, environ={})
        istore = store.IntermediaryStore(paths, "wade")

        f5 = "\x60" * 5
        clean_chat = model.Chat(
            chat_id="clean1111aaaa000",
            account="wade",
            title="Sprint AU-CLEAN",
            sprint_id="AU-CLEAN",
            turns=[
                model.Turn(
                    chat_id="clean1111aaaa000", timestamp_iso="2026-12-10T09:00:00Z",
                    timestamp_utc="2026-12-10T09:00:00Z", timestamp_epoch=1796893200.0,
                    date_ymd="2026-12-10",
                    prompt=model.Prompt("[MED]\n### AUTO-SPRINT BATCH B1 (1/1): Clean"),
                    response=model.Response(f"Ok.\n\n{f5}text\n[FILE:qs/lib/Ok.py]\nx = 1\n[/FILE:qs/lib/Ok.py]\n{f5}"),
                    turn_index=1, model_slug="gemini-4-carbon",
                    staged_at_ms=1000, sent_at_ms=1200, first_chunk_at_ms=2000, completed_at_ms=5000,
                )
            ],
        )
        chats = [clean_chat]
        (sprints_dir / "AU-CLEAN.json").write_text(
            json.dumps({
                "sprint_id": "AU-CLEAN",
                "status": "COMPLETED",
                "chat_scope": "/app/clean1111aaaa000",
                "started_at": "2026-12-10T09:00:00Z",
                "completed_at": "2026-12-10T09:02:00Z",
                "batches": [{"id": "B1"}],
            }),
            encoding="utf-8",
        )

        for idx in range(1, failing_count + 1):
            cid = f"fail2222bbbb{idx :04d}"
            sid = f"AU-F{idx}"
            sp_json = json.dumps({"sprint_id": sid, "batches": [{"id": "B1"}]})
            chats.append(
                model.Chat(
                    chat_id=cid,
                    account="wade",
                    title=f"Sprint {sid} Repair",
                    sprint_id=sid,
                    turns=[
                        model.Turn(
                            chat_id=cid, timestamp_iso="2026-12-11T10:00:00Z",
                            timestamp_utc="2026-12-11T10:00:00Z", timestamp_epoch=1796983200.0 + idx,
                            date_ymd="2026-12-11", prompt=model.Prompt(f"# Sprint {sid}: Plan"),
                            response=model.Response(f"Plan.\n\n{f5}text\n[SPRINT]\n{sp_json}\n[/SPRINT]\n{f5}"),
                            turn_index=1,
                        ),
                        model.Turn(
                            chat_id=cid, timestamp_iso="2026-12-11T10:02:00Z",
                            timestamp_utc="2026-12-11T10:02:00Z", timestamp_epoch=1796983320.0 + idx,
                            date_ymd="2026-12-11",
                            prompt=model.Prompt("[MED]\n### AUTO-SPRINT BATCH B1 (1/1): Build"),
                            response=model.Response(f"Probe.\n\n{f5}text\n[PROBE]\ncmd: ls qs\n[/PROBE]\n{f5}"),
                            turn_index=2, model_slug="gemini-4-neon",
                        ),
                        model.Turn(
                            chat_id=cid, timestamp_iso="2026-12-11T10:04:00Z",
                            timestamp_utc="2026-12-11T10:04:00Z", timestamp_epoch=1796983440.0 + idx,
                            date_ymd="2026-12-11",
                            prompt=model.Prompt(
                                "### SPRINT AUTOMATED 1-ROUND TRACEBACK REPAIR - Batch B1\n"
                                "[FILE_LINE_CEILING_EXCEEDED] qs/lib/X.py has 790 lines.\n"
                                "FAIL: TestX.test_bounds\n"
                            ),
                            response=model.Response(f"Fixed.\n\n{f5}text\n[FILE:qs/lib/X.py]\nx = {idx}\n[/FILE:qs/lib/X.py]\n{f5}"),
                            turn_index=3, model_slug="gemini-4-carbon",
                        ),
                    ],
                )
            )
            (sprints_dir / f"{sid}.json").write_text(
                json.dumps({
                    "sprint_id": sid,
                    "status": "COMPLETED",
                    "chat_scope": f"/app/{cid}",
                    "started_at": "2026-12-11T10:00:00Z",
                    "completed_at": "2026-12-11T10:05:00Z",
                    "batches": [{"id": "B1"}],
                }),
                encoding="utf-8",
            )
        istore.upsertChats(chats)
        return paths

    def test_renderReducerPrompt(self) -> None:
        """Verify 80-col zero-backtick prompt template and engine audit doc."""
        exp = digest.SprintAuditWaveExporter
        tpl_path = PROJECTS_ROOT / "config" / "prompts" / "sprint_forensic_reducer.md"
        self.assertTrue(tpl_path.is_file(), f"Missing prompt: {tpl_path}")
        tpl_txt = tpl_path.read_text(encoding="utf-8")
        self.assertTrue("\x60" not in tpl_txt and "\u2014" not in tpl_txt)
        for ln in tpl_txt.splitlines():
            self.assertLessEqual(len(ln), 80, ln)

        with tempfile.TemporaryDirectory() as tmp:
            proj_root = Path(tmp).resolve() / "projects"
            (proj_root / "config" / "prompts").mkdir(parents=True, exist_ok=True)
            shutil.copyfile(
                tpl_path, proj_root / "config" / "prompts" / "sprint_forensic_reducer.md"
            )
            paths = self._seedAuditWorkspace(proj_root, failing_count=1)
            doc_p = exp.ensureEngineAuditDoc(paths)
            self.assertTrue(doc_p.is_file())
            prompt = exp.renderReducerPrompt(
                paths, "qs/data/bundles/sprint_audit_delta_pack.txt", 1
            )
            self.assertTrue("\x60" not in prompt, self._diag(prompt, "\x60", False))
            self.assertTrue("SPRINT_ENGINE_AUDIT.md" in prompt, self._diag(prompt, "SPRINT_ENGINE_AUDIT.md"))

    def test_exportAuditWaves(self) -> None:
        """Export kind='audit' SPRINT waves only for uncarded non-1-shot sprints."""
        exp = digest.SprintAuditWaveExporter
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedAuditWorkspace(Path(tmp).resolve() / "projects", failing_count=2)
            card1 = paths.chatAnalysisDir("fail2222bbbb0001") / "sprint_forensic.md"
            card1.parent.mkdir(parents=True, exist_ok=True)
            card1.write_text("# Forensic Card AU-F1\n\n[SPRINT_ISSUES_JSONL]\n{\"sprint_id\":\"AU-F1\"}\n[/SPRINT_ISSUES_JSONL]\n", encoding="utf-8")

            res = exp.exportAuditWaves(paths)
            self.assertEqual(res["total_sprints"], 3)
            self.assertEqual(res["non_one_shot_sprints"], 2)
            self.assertEqual(res["uncarded_count"], 1)
            self.assertEqual(res["wave_count"], 1)

            wave = res["waves"][0]
            self.assertEqual(wave["chat_ids"], ["fail2222bbbb0002"])
            manifest = wave["manifest"]
            self.assertLessEqual(len(manifest["sprint_id"]), 16)
            self.assertEqual(manifest["kind"], "audit")
            self.assertEqual(manifest["max_discovery_turns"], 0)
            self.assertTrue(manifest["data_only"])
            b0 = manifest["batches"][0]
            self.assertFalse(b0["run_tests"])
            self.assertEqual(
                b0["expected_files"],
                ["qs/data/analysis/fail2222bbbb0002/sprint_forensic.md"],
            )
            self.assertTrue("[SPRINT_ISSUES_JSONL]" in b0["prompt"], b0["prompt"])

    def test_buildDeltaPack_cap(self) -> None:
        """Prefer sprint_forensic.md cards, honor 120 KB cap, and skip reviewed."""
        exp = digest.SprintAuditWaveExporter
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedAuditWorkspace(Path(tmp).resolve() / "projects", failing_count=6)
            for idx in range(1, 7):
                cid = f"fail2222bbbb{idx :04d}"
                card_p = paths.chatAnalysisDir(cid) / "sprint_forensic.md"
                card_p.parent.mkdir(parents=True, exist_ok=True)
                pad = "\n".join(f"- Root-cause evidence line {n} for {cid}" for n in range(520))
                card_p.write_text(f"# Forensic Card {cid}\n\n{pad}\n", encoding="utf-8")

            res = exp.buildDeltaPack(paths, max_bytes=122_880, export_waves=False)
            self.assertLessEqual(res["output_bytes"], 122_880)
            self.assertGreaterEqual(res["included_count"], 1)
            self.assertGreaterEqual(res["deferred_count"], 1)
            pack_txt = Path(res["output_path"]).read_text(encoding="utf-8")
            self.assertTrue(
                "FILE: qs/data/bundles/sprint_era_pareto.md" in pack_txt,
                self._diag(pack_txt, "sprint_era_pareto.md"),
            )
            self.assertTrue(
                "FILE: qs/data/sprints/SPRINT_ENGINE_AUDIT.md" in pack_txt,
                self._diag(pack_txt, "SPRINT_ENGINE_AUDIT.md"),
            )

            first_inc = res["included_sprints"][0]
            digest.ForensicPacker.saveAuditState(
                paths, [first_inc["chat_id"]], [first_inc["sprint_id"]]
            )
            res2 = exp.buildDeltaPack(paths, max_bytes=122_880, export_waves=False)
            inc2_cids = [r["chat_id"] for r in res2["included_sprints"]]
            self.assertNotIn(first_inc["chat_id"], inc2_cids)

    def test_flow_cli_sprint_audit(self) -> None:
        """Verify qs_takeout.py sprint-audit text, --waves-only, and --json."""
        cli_mod = self._cli_mod
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seedAuditWorkspace(root, failing_count=2)

            buf_txt = io.StringIO()
            with contextlib.redirect_stdout(buf_txt):
                rc = cli_mod.main(["--projects-root", str(root), "sprint-audit"])
            self.assertEqual(rc, 0)
            out_txt = buf_txt.getvalue()
            for needle in (
                "[SPRINT-AUDIT] Included=2/2",
                "Output: qs/data/sprints/SPRINT_ENGINE_AUDIT.md",
                "Output: qs/data/bundles/sprint_audit_wave_01_sprint.txt",
                "Output: qs/data/bundles/sprint_audit_delta_pack.txt",
            ):
                self.assertTrue(needle in out_txt, self._diag(out_txt, needle))

            buf_json = io.StringIO()
            with contextlib.redirect_stdout(buf_json):
                rc_j = cli_mod.main([
                    "--projects-root", str(root), "sprint-audit", "--waves-only", "--json"
                ])
            self.assertEqual(rc_j, 0)
            parsed = json.loads(buf_json.getvalue())
            self.assertEqual(parsed["uncarded_count"], 2)
            self.assertEqual(parsed["wave_count"], 1)

    def test_flow_thrash_pareto_hcip(self) -> None:
        """Verify sprint-audit Thrash Pareto output and export-hcip-chats CLI."""
        cli_mod = self._cli_mod
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedAuditWorkspace(root, failing_count=1)
            istore = store.IntermediaryStore(paths, "wade")
            hcip_chat = model.Chat(
                chat_id="hcip3333cccc0001",
                account="wade",
                title="hcip: 800 VDC Microgrid Strategy",
                turns=[
                    model.Turn(
                        chat_id="hcip3333cccc0001",
                        timestamp_iso="2026-12-12T10:00:00Z",
                        timestamp_utc="2026-12-12T10:00:00Z",
                        timestamp_epoch=1797069600.0,
                        date_ymd="2026-12-12",
                        prompt=model.Prompt("Evaluate 800 VDC feeder protection."),
                        response=model.Response("Dual-ring busway confirmed."),
                        turn_index=1,
                    )
                ],
            )
            istore.upsertChats([hcip_chat])

            a_buf = io.StringIO()
            with contextlib.redirect_stdout(a_buf):
                rc_a = cli_mod.main(["--projects-root", str(root), "sprint-audit", "-q"])
            self.assertEqual(rc_a, 0)
            a_out = a_buf.getvalue()
            for needle in (
                "# Sprint Thrash & Wasted Repair Pareto",
                "GHOST_REPAIR",
                "POST_DISCOVERY_GHOST",
                "Output: qs/data/bundles/sprint_thrash_ledger.jsonl",
                "Output: qs/data/bundles/sprint_thrash_pareto.md",
            ):
                self.assertTrue(needle in a_out, self._diag(a_out, needle))

            j_buf = io.StringIO()
            with contextlib.redirect_stdout(j_buf):
                rc_j = cli_mod.main(["--projects-root", str(root), "sprint-audit", "--no-waves", "--json"])
            self.assertEqual(rc_j, 0)
            j_res = json.loads(j_buf.getvalue())
            self.assertEqual(j_res["thrash_audit"]["ghost_repair_turns"], 1)
            self.assertEqual(j_res["thrash_audit"]["wasted_repair_turns"], 1)

            h_buf = io.StringIO()
            with contextlib.redirect_stdout(h_buf):
                rc_h = cli_mod.main(["--projects-root", str(root), "export-hcip-chats", "-q"])
            self.assertEqual(rc_h, 0)
            h_out = h_buf.getvalue()
            for needle in (
                "[EXPORT-HCIP-CHATS] Exported=1 strategy chat(s)",
                "Output: qs/data/hcip_chats/20261212-800-vdc-microgrid-strategy-hcip3333/transcript.md",
                "Output: qs/data/bundles/hcip_strategy_chats.json",
            ):
                self.assertTrue(needle in h_out, self._diag(h_out, needle))

    def test_buildDeltaPack_progress(self) -> None:
        """Emit flushed <=80-col stdout milestones and suppress on -q/--json."""
        cli_mod = self._cli_mod
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedAuditWorkspace(root, failing_count=2)

            lib_buf = io.StringIO()
            rep = takeout.ProgressReporter.forStdout(stage="audit", stream=lib_buf)
            digest.SprintAuditWaveExporter.buildDeltaPack(paths, progress=rep)
            lib_out = lib_buf.getvalue()
            for needle in (
                "Computing Layer-0 era stats",
                "Scanning uncarded sprints",
                "[1/2]",
                "[2/2]",
                "Assembling <=120 KB Layer-2 reducer bundle",
            ):
                self.assertTrue(needle in lib_out, self._diag(lib_out, needle))
            for ln in lib_out.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue("\x60" not in ln, ln)

            cli_buf = io.StringIO()
            with contextlib.redirect_stdout(cli_buf):
                rc = cli_mod.main(["--projects-root", str(root), "sprint-audit"])
            self.assertEqual(rc, 0)
            cli_out = cli_buf.getvalue()
            self.assertTrue("[PROGRESS " in cli_out, self._diag(cli_out, "[PROGRESS "))
            self.assertLess(
                cli_out.index("[PROGRESS "), cli_out.index("[SPRINT-AUDIT]")
            )

            q_buf = io.StringIO()
            with contextlib.redirect_stdout(q_buf):
                rc_q = cli_mod.main(["--projects-root", str(root), "sprint-audit", "-q"])
            self.assertEqual(rc_q, 0)
            q_out = q_buf.getvalue()
            self.assertTrue(
                "[PROGRESS " not in q_out, self._diag(q_out, "[PROGRESS ", False)
            )
            self.assertTrue(
                "[SPRINT-AUDIT]" in q_out, self._diag(q_out, "[SPRINT-AUDIT]")
            )

    def test_flow_calibrate_quota_era(self) -> None:
        """Verify calibrate-quota CLI and pre vs post v1.13.33 sprint-audit."""
        cli_mod = self._cli_mod
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seedAuditWorkspace(root, failing_count=1)
            sp_dir = root / "tasks" / "data" / "sprints"
            (sp_dir / "AU-F1.json").write_text(
                json.dumps({
                    "sprint_id": "AU-F1",
                    "status": "COMPLETED",
                    "engine_version": "v1.13.31",
                    "chat_scope": "/app/fail2222bbbb0001",
                    "batches": [{"id": "B1"}],
                }),
                encoding="utf-8",
            )
            (sp_dir / "AU-CLEAN.json").write_text(
                json.dumps({
                    "sprint_id": "AU-CLEAN",
                    "status": "COMPLETED",
                    "gemx_version": "1.13.34",
                    "chat_scope": "/app/clean1111aaaa000",
                    "batches": [{"id": "B1"}],
                }),
                encoding="utf-8",
            )

            c_buf = io.StringIO()
            with contextlib.redirect_stdout(c_buf):
                rc_c = cli_mod.main([
                    "--projects-root", str(root), "calibrate-quota", "--days", "365", "-q"
                ])
            self.assertEqual(rc_c, 0)
            c_out = c_buf.getvalue()
            for req in (
                "Empirical 5h Quota Burn Calibration (80% Drain Cap)",
                "4 Carbon",
                "4 Neon",
                "4 Hydrogen",
                "Output: qs/data/quota_calibration.json",
            ):
                self.assertTrue(req in c_out, self._diag(c_out, req))
            self.assertTrue((root / "qs" / "data" / "quota_calibration.json").is_file())

            a_buf = io.StringIO()
            with contextlib.redirect_stdout(a_buf):
                rc_a = cli_mod.main([
                    "--projects-root", str(root), "sprint-audit", "--no-waves", "-q"
                ])
            self.assertEqual(rc_a, 0)
            a_out = a_buf.getvalue()
            for req in (
                "Pre- vs. Post-v1.13.33 Era Thrash Scorecard:",
                "pre-v1.13.33",
                "post-v1.13.33",
                "Delta (Post)",
            ):
                self.assertTrue(req in a_out, self._diag(a_out, req))

    def test_flow_workImpact_in_sprintAudit(self) -> None:
        """Verify sprint-audit embeds WorkImpactScorer table, JSON, and receipts."""
        cli_mod = self._cli_mod
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedAuditWorkspace(root, failing_count=1)

            a_buf = io.StringIO()
            with contextlib.redirect_stdout(a_buf):
                rc_a = cli_mod.main(["--projects-root", str(root), "sprint-audit", "--no-waves", "-q"])
            self.assertEqual(rc_a, 0)
            a_out = a_buf.getvalue()
            for req in (
                "# Sprint Work-Output Impact vs. Self-Repair Churn",
                "AU-CLEAN",
                "AU-F1",
                "Output: qs/data/bundles/sprint_work_impact.jsonl",
                "Output: qs/data/bundles/sprint_work_impact.md",
            ):
                self.assertTrue(req in a_out, self._diag(a_out, req))

            pack_txt = (paths.bundlesDir() / "sprint_audit_delta_pack.txt").read_text(encoding="utf-8")
            self.assertTrue(
                "FILE: qs/data/bundles/sprint_work_impact.md" in pack_txt,
                self._diag(pack_txt, "sprint_work_impact.md"),
            )

            j_buf = io.StringIO()
            with contextlib.redirect_stdout(j_buf):
                rc_j = cli_mod.main(["--projects-root", str(root), "sprint-audit", "--no-waves", "--json"])
            self.assertEqual(rc_j, 0)
            j_res = json.loads(j_buf.getvalue())
            self.assertEqual(j_res["work_impact"]["sprint_count"], 2)
            self.assertGreaterEqual(j_res["work_impact"]["files_created"], 2)
            for ln in str(j_res["work_impact_markdown"]).splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue("\x60" not in ln and "\x24" not in ln and "\u2014" not in ln, ln)

    def test_buildDeltaPack_scorecard(self) -> None:
        """Embed 5-cohort worker scorecard in sprint-audit and --tier-audit."""
        cli_mod = self._cli_mod
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedAuditWorkspace(root, failing_count=1)
            res = digest.SprintAuditWaveExporter.buildDeltaPack(
                paths, export_waves=False
            )
            self.assertEqual(
                res["tier_audit_rel_path"], "qs/data/bundles/tier_audit_report.md"
            )
            self.assertEqual(len(res["tier_audit"]["worker_scorecard"]), 5)
            card_md = str(res["worker_scorecard_markdown"])
            for req in (
                "4-Neon vs. 4-Carbon Worker Velocity & Compliance Scorecard",
                "4-neon MED",
                "4-carbon HIGH",
                "4-hydrogen LOW",
            ):
                self.assertTrue(req in card_md, self._diag(card_md, req))
            for ln in card_md.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue(
                    "\x60" not in ln and "\x24" not in ln and "\u2014" not in ln, ln
                )

            pack_txt = Path(res["output_path"]).read_text(encoding="utf-8")
            self.assertTrue(
                "FILE: qs/data/bundles/tier_audit_report.md" in pack_txt,
                self._diag(pack_txt, "tier_audit_report.md"),
            )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_mod.main(
                    ["--projects-root", str(root), "sprint-audit", "--no-waves", "--tier-audit", "-q"]
                )
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            for req in (
                "Empirical Batch Tier-Efficiency & Repair-Tax Audit",
                "4-Neon vs. 4-Carbon Worker Velocity & Compliance Scorecard",
                "Output: qs/data/bundles/tier_audit_report.md",
            ):
                self.assertTrue(req in out, self._diag(out, req))

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify SprintAuditWaveExporter AST bounds and snake_case aliases."""
        exp = digest.SprintAuditWaveExporter
        pack_sample = exp._formatPackText(
            [("qs/data/bundles/sample.md", "# Sample\n")], "2026-12-13 00:00:00"
        )
        self.assertTrue(
            "# METACLAW MULTI-FILE PACK" in pack_sample,
            self._diag(pack_sample, "METACLAW MULTI-FILE PACK"),
        )
        for alias in (
            "delta_pack_path", "engine_audit_path", "ensure_engine_audit_doc",
            "load_reducer_template", "render_reducer_prompt",
            "export_audit_waves", "build_delta_pack", "configure_parser", "run_cli",
        ):
            self.assertTrue(callable(getattr(exp, alias)), alias)
        src = Path(inspect.getsourcefile(exp) or "").read_text(encoding="utf-8")
        tree = ast.parse(src)
        pub_methods = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 650, node.name)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 65, node.name)
                if not node.name.startswith("_"):
                    pub_methods += 1
        self.assertLessEqual(pub_methods, 12)


if __name__ == "__main__":
    unittest.main()
