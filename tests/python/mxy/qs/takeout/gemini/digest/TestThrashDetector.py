#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.digest.ThrashDetector."""

import ast
import inspect
import json
from pathlib import Path
import sys
import tempfile
from typing import Any, Optional, Sequence
from unittest.mock import patch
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
from mxy.qs.takeout.gemini import catalog, digest, model, store  # noqa: E402  # HeaderCache, ThrashDetector, Chat, Prompt, Response, Turn, IntermediaryStore


class TestThrashDetector(unittest.TestCase):
    """Verify ghost-repair, duplicate-chip, canned-error, and Pareto metrics."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[ : 120]!r})"

    @staticmethod
    def _makeTurn(
        cid: str,
        idx: int,
        p_md: str,
        r_md: str,
        p_tok: int = 1000,
        r_tok: int = 200,
        epoch: float = 1796900000.0,
        atts: Optional[Sequence[Any]] = None,
    ) -> Any:
        """Build one deterministic Turn with explicit token counts."""
        return model.Turn(
            chat_id=cid,
            timestamp_iso="2026-12-12T10:00:00Z",
            timestamp_utc="2026-12-12T10:00:00Z",
            timestamp_epoch=epoch + idx * 60.0,
            date_ymd="2026-12-12",
            prompt=model.Prompt(p_md, attachments=atts, token_count=p_tok),
            response=model.Response(r_md, token_count=r_tok),
            turn_index=idx,
            prompt_tokens=p_tok,
            response_tokens=r_tok,
            total_tokens=p_tok + r_tok,
        )

    @classmethod
    def _seedThrashWorkspace(cls, root: Path) -> Any:
        """Seed one thrashing sprint chat and one clean 1-shot sprint chat."""
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        sp_dir = root / "tasks" / "data" / "sprints"
        sp_dir.mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, environ={})
        istore = store.IntermediaryStore(paths, "wade")
        f5 = "\x60" * 5
        sp_json = json.dumps({
            "sprint_id": "TH-1",
            "batches": [
                {"id": "B1", "title": "Core", "expected_files": ["qs/lib/A.py"]},
                {"id": "B2", "title": "CLI", "expected_files": ["qs/lib/B.py"]},
            ],
        })
        dup_att = takeout.Attachment(
            href="gemx://handoff_pack (1).txt",
            display_name="handoff_pack (1).txt (18.4 KB)",
            dup_index=1,
        )
        c_thrash = model.Chat(
            chat_id="thrash11aaaa0001",
            account="wade",
            title="Sprint TH-1 Demo",
            sprint_id="TH-1",
            turns=[
                cls._makeTurn(
                    "thrash11aaaa0001", 1, "# Sprint TH-1: Demo",
                    f"Recon.\n\n{f5}text\n[READ]\nqs/lib/A.py\n[/READ]\n{f5}",
                    p_tok=1000, r_tok=200, atts=[dup_att],
                ),
                cls._makeTurn(
                    "thrash11aaaa0001", 2,
                    "### SPRINT AUTOMATED 1-ROUND TRACEBACK REPAIR - Batch B0\nFAIL: TestOld.test_x\n",
                    "Something went wrong. Please try again later.",
                    p_tok=1500, r_tok=100,
                ),
                cls._makeTurn(
                    "thrash11aaaa0001", 3, "### [READ] Workspace File Results",
                    f"Blueprint.\n\n{f5}text\n[SPRINT]\n{sp_json}\n[/SPRINT]\n{f5}",
                    p_tok=2000, r_tok=400,
                ),
                cls._makeTurn(
                    "thrash11aaaa0001", 4, "[MED]\n### AUTO-SPRINT BATCH B1 (1/2): Core",
                    f"Built A.\n\n{f5}text\n[FILE:qs/lib/A.py]\na = 1\n[/FILE:qs/lib/A.py]\n{f5}",
                    p_tok=2200, r_tok=300,
                ),
                cls._makeTurn(
                    "thrash11aaaa0001", 5, "[MED]\n### AUTO-SPRINT BATCH B2 (2/2): CLI",
                    "I'm sorry, I cannot fulfill this request.",
                    p_tok=2400, r_tok=100,
                ),
                cls._makeTurn(
                    "thrash11aaaa0001", 6,
                    "### SPRINT AUTOMATED 1-ROUND TRACEBACK REPAIR - Batch B2\nFAIL: TestB.test_cli\n",
                    f"Built B.\n\n{f5}text\n[FILE:qs/lib/B.py]\nb = 2\n[/FILE:qs/lib/B.py]\n{f5}",
                    p_tok=2600, r_tok=400,
                ),
                cls._makeTurn(
                    "thrash11aaaa0001", 7,
                    "### SPRINT AUTOMATED 1-ROUND TRACEBACK REPAIR - Batch B1\nFAIL: TestA.test_stale\n",
                    f"Noop.\n\n{f5}text\n[PATCH:qs/lib/A.py]\n@@ replace a\na = 1\n[/PATCH:qs/lib/A.py]\n{f5}",
                    p_tok=1700, r_tok=100,
                ),
            ],
        )
        c_clean = model.Chat(
            chat_id="clean222bbbb0002",
            account="wade",
            title="Sprint TH-2 Clean",
            sprint_id="TH-2",
            turns=[
                cls._makeTurn(
                    "clean222bbbb0002", 1, "[MED]\n### AUTO-SPRINT BATCH B1 (1/1): Fast",
                    f"Ok.\n\n{f5}text\n[FILE:qs/lib/C.py]\nc = 3\n[/FILE:qs/lib/C.py]\n{f5}",
                    p_tok=1800, r_tok=200,
                )
            ],
        )
        istore.upsertChats([c_thrash, c_clean])
        for sid, cid in (("TH-1", "thrash11aaaa0001"), ("TH-2", "clean222bbbb0002")):
            (sp_dir / f"{sid}.json").write_text(
                json.dumps({"sprint_id": sid, "status": "COMPLETED", "chat_scope": f"/app/{cid}"}),
                encoding="utf-8",
            )
        return paths

    def test_detectDupChips(self) -> None:
        """Detect '(1)'/'(2)' chip retries while ignoring size badges and code."""
        td = digest.ThrashDetector
        f3 = "\x60" * 3
        a_norm = takeout.Attachment(href="gemx://spec.md", display_name="spec.md (12.0 KB)")
        a_twin = takeout.Attachment(href="spec-0123456789abcdef.txt", display_name="spec.md")
        t_clean = self._makeTurn(
            "c1", 1, f"Check code:\n{f3}python\nfoo (1).txt\n{f3}\n", "Ok.", atts=[a_norm, a_twin]
        )
        self.assertEqual(td.detectDupChips(t_clean), [])

        a_dup = takeout.Attachment(
            href="seed (1)-0123456789abcdef.txt", display_name="seed (1).txt (9.1 KB)", dup_index=1
        )
        t_dup = self._makeTurn(
            "c1", 2,
            "discovery_pack (2).txt\n- Attached pack: wave (3).md (4.0 KB)\n"
            "[WMC-FILE-PAD id=F1 file=pad_pack (1).txt: 1=abcdef]\n",
            "Ok.",
            atts=[a_dup],
        )
        chips = td.detectDupChips(t_dup)
        self.assertEqual(
            chips,
            ["seed (1).txt", "discovery_pack (2).txt", "wave (3).md", "pad_pack (1).txt"],
        )

    def test_detectCannedError(self) -> None:
        """Classify empty, halt, error, and refusal turns without false hits."""
        td = digest.ThrashDetector
        f5 = "\x60" * 5
        self.assertEqual(td.detectCannedError(self._makeTurn("c", 1, "Hi", "   ")), "EMPTY_RESPONSE")
        self.assertEqual(
            td.detectCannedError(
                self._makeTurn("c", 2, "[HIGH]\nGo", "HARD STOP - CARBON HIGH VERIFICATION FAILED")
            ),
            "EFFORT_OR_COMPACT_HALT",
        )
        self.assertEqual(
            td.detectCannedError(
                self._makeTurn("c", 3, "Go", "COMPACTED\n[KV-ACK: COMPACTED]")
            ),
            "EFFORT_OR_COMPACT_HALT",
        )
        self.assertEqual(
            td.detectCannedError(
                self._makeTurn("c", 4, "Go", "Something went wrong. Please try again later.")
            ),
            "PLATFORM_ERROR",
        )
        self.assertEqual(
            td.detectCannedError(
                self._makeTurn("c", 5, "Go", "I'm sorry, but I cannot fulfill that request.")
            ),
            "CANNED_REFUSAL",
        )
        code_turn = self._makeTurn(
            "c", 6, "Go",
            f" Guard.\n\n{f5}text\n[FILE:qs/lib/X.py]\nMSG = 'Something went wrong'\n[/FILE:qs/lib/X.py]\n{f5}",
        )
        self.assertIsNone(td.detectCannedError(code_turn))

    def test_detectGhostRepair_allSignals(self) -> None:
        """Verify ghost-repair subtypes vs legitimate 422 and test repairs."""
        td = digest.ThrashDetector
        f5 = "\x60" * 5
        t_disc = self._makeTurn("c", 1, "Recon", f"{f5}text\n[PROBE]\ncmd: ls\n[/PROBE]\n{f5}")
        t_read = self._makeTurn("c", 1, "Recon", f"{f5}text\n[READ] qs/lib/A.py#L1-L20\n{f5}")
        t_ghost_disc = self._makeTurn(
            "c", 2, "### SPRINT AUTOMATED 1-ROUND TRACEBACK REPAIR - Batch B1\nFAIL: TestX.test_a\n", "Ok"
        )
        self.assertEqual(td.detectGhostRepair(t_disc, t_ghost_disc), "POST_DISCOVERY_GHOST")
        self.assertEqual(td.detectGhostRepair(t_read, t_ghost_disc), "POST_DISCOVERY_GHOST")

        t_legit_disc422 = self._makeTurn(
            "c", 2, "### MODE B 422 QUARANTINE\n[PROBE_PIPE_FORBIDDEN] pipe disallowed\n", "Ok"
        )
        self.assertIsNone(td.detectGhostRepair(t_disc, t_legit_disc422))

        t_bp = self._makeTurn("c", 2, "Plan", f"{f5}text\n[SPRINT]\n{{\"sprint_id\":\"S\"}}\n[/SPRINT]\n{f5}")
        self.assertEqual(td.detectGhostRepair(t_bp, t_ghost_disc), "POST_BLUEPRINT_GHOST")
        t_bp_422 = self._makeTurn(
            "c", 3, "### SPRINT SYNTAX / SCHEMA QUARANTINE\nInvalid [SPRINT] JSONDecodeError\n", "Ok"
        )
        self.assertIsNone(td.detectGhostRepair(t_bp, t_bp_422))

        t_write = self._makeTurn(
            "c", 3, "[MED]\n### AUTO-SPRINT BATCH B2 (2/2): CLI",
            f"{f5}text\n[FILE:qs/lib/B.py]\nb = 1\n[/FILE:qs/lib/B.py]\n{f5}",
        )
        t_stale = self._makeTurn(
            "c", 4, "### SPRINT AUTOMATED 1-ROUND TRACEBACK REPAIR - Batch B1\nFAIL: TestA.test_a\n", "Ok"
        )
        self.assertEqual(
            td.detectGhostRepair(t_write, t_stale, active_batch_id="B2"), "STALE_BATCH_GHOST"
        )
        t_abort = self._makeTurn("c", 4, "### RETRYING ABORTED TURN - Batch B2\n", "Ok")
        self.assertEqual(
            td.detectGhostRepair(t_write, t_abort, active_batch_id="B2"), "SETTLED_ABORT_GHOST"
        )
        t_pass_gate = self._makeTurn(
            "c", 4, "### SPRINT AUTOMATED 1-ROUND TRACEBACK REPAIR - Batch B2\n[OK] 18 passed\n", "Ok"
        )
        self.assertEqual(
            td.detectGhostRepair(t_write, t_pass_gate, active_batch_id="B2"), "PASSING_GATE_GHOST"
        )
        t_std_rep = self._makeTurn(
            "c", 4,
            "### SPRINT AUTOMATED 1-ROUND TRACEBACK REPAIR - Batch B2\nFAIL: TestB.test_b\n",
            f"{f5}text\n[FILE:qs/lib/B.py]\nb = 2\n[/FILE:qs/lib/B.py]\n{f5}",
        )
        self.assertIsNone(td.detectGhostRepair(t_write, t_std_rep, active_batch_id="B2"))
        self.assertEqual(
            td.detectGhostRepair(t_std_rep, t_std_rep, active_batch_id="B2"), "DUP_REPAIR_GHOST"
        )
        self.assertEqual(
            td.detectGhostRepair(
                t_write, t_std_rep, active_batch_id="B2", completed_epoch=1796900000.0
            ),
            "POST_COMPLETION_GHOST",
        )

    def test_analyzeChat_waste(self) -> None:
        """Verify deduplicated wasted repair token share on multi-signal sprint."""
        td = digest.ThrashDetector
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedThrashWorkspace(Path(tmp).resolve() / "projects")
            chat = store.IntermediaryStore(paths, "wade").loadChat("thrash11aaaa0001")
            assert chat is not None
            row = td.analyzeChat(chat, ledger={"sprint_id": "TH-1", "status": "COMPLETED"})
            self.assertEqual(row["active_turns"], 7)
            self.assertEqual(row["total_tokens"], 15000)
            self.assertEqual(row["ghost_repair_turns"], 2)
            self.assertEqual(row["dup_chip_turns"], 1)
            self.assertEqual(row["dup_chip_count"], 1)
            self.assertEqual(row["canned_error_turns"], 2)
            self.assertEqual(row["std_repair_turns"], 1)
            # Turns 1 (1200), 2 (1600), 5 (2500), 6 (3000), 7 (1800) -> 10100 wasted
            self.assertEqual(row["wasted_repair_turns"], 5)
            self.assertEqual(row["wasted_repair_tokens"], 10100)
            self.assertEqual(row["pure_thrash_turns"], 4)
            self.assertEqual(row["pure_thrash_tokens"], 7100)
            self.assertAlmostEqual(row["wasted_token_pct"], 67.33, places=2)

    def test_syncLedger_warm(self) -> None:
        """Persist sprint_thrash_ledger.jsonl and perform zero warm hydrations."""
        td = digest.ThrashDetector
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedThrashWorkspace(Path(tmp).resolve() / "projects")
            cold = td.syncLedger(paths)
            self.assertEqual(cold["sprint_count"], 2)
            self.assertEqual(cold["hydrated_sprints"], 2)
            self.assertEqual(cold["reused_sprints"], 0)

            with (
                patch.object(
                    catalog.HeaderCache,
                    "hydrateChat",
                    side_effect=AssertionError("Warm sync must not hydrateChat"),
                ),
                patch.object(
                    model.Chat,
                    "fromDict",
                    side_effect=AssertionError("Warm sync must not fromDict"),
                ),
            ):
                warm = td.syncLedger(paths)
            self.assertEqual(warm["reused_sprints"], 2)
            self.assertEqual(warm["hydrated_sprints"], 0)
            self.assertLess(warm["elapsed_ms"], 300.0)
            self.assertEqual(len(td.loadLedger(paths)), 2)

    def test_summarizeThrash(self) -> None:
        """Render <=80-col zero-backtick Pareto report for populated and clean runs."""
        td = digest.ThrashDetector
        clean_md = td.renderPareto(td.summarizeThrash([]))
        self.assertTrue("CLEAN" in clean_md, self._diag(clean_md, "CLEAN"))

        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedThrashWorkspace(Path(tmp).resolve() / "projects")
            res = td.runAudit(paths)
            md = res["pareto_markdown"]
            for needle in (
                "# Sprint Thrash & Wasted Repair Pareto",
                "Sprints: 2 (Thrash: 1)",
                "59.4%",
                "GHOST_REPAIR",
                "DUP_CHIP",
                "CANNED_ERROR",
                "STD_REPAIR",
                "TH-1",
            ):
                self.assertTrue(needle in md, self._diag(md, needle))
            for ln in md.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue(
                    "\x60" not in ln and "\x24" not in ln and "\u2014" not in ln, ln
                )

    def test_analyzeChat_eras(self) -> None:
        """Stamp engine_version v2 rows and compare pre vs post v1.13.33 eras."""
        td = digest.ThrashDetector
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedThrashWorkspace(root)
            td.syncLedger(paths)
            sp_dir = root / "tasks" / "data" / "sprints"
            (sp_dir / "TH-1.json").write_text(
                json.dumps({
                    "sprint_id": "TH-1",
                    "status": "COMPLETED",
                    "engine_version": "v1.13.30",
                    "chat_scope": "/app/thrash11aaaa0001",
                }),
                encoding="utf-8",
            )
            (sp_dir / "TH-2.json").write_text(
                json.dumps({
                    "sprint_id": "TH-2",
                    "status": "COMPLETED",
                    "gemx_version": "1.13.34",
                    "chat_scope": "/u/0/app/clean222bbbb0002",
                }),
                encoding="utf-8",
            )
            res = td.runAudit(paths, force=False)
            era_comp = res["summary"]["era_comparison"]
            self.assertEqual(era_comp["pre"]["sprint_count"], 1)
            self.assertEqual(era_comp["post"]["sprint_count"], 1)
            self.assertGreater(era_comp["pre"]["ghost_turn_rate_pct"], 0.0)
            self.assertEqual(era_comp["post"]["ghost_turn_rate_pct"], 0.0)
            self.assertLess(era_comp["deltas"]["ghost_turn_rate_delta_pct"], 0.0)
            md = res["pareto_markdown"]
            for req in (
                "Pre- vs. Post-v1.13.33 Era Thrash Scorecard:",
                "pre-v1.13.33",
                "post-v1.13.33",
                "Delta (Post)",
            ):
                self.assertTrue(req in md, self._diag(md, req))

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify ThrashDetector AST bounds and legacy snake_case aliases."""
        td = digest.ThrashDetector
        for alias in (
            "ledger_path", "pareto_path", "detect_dup_chips",
            "detect_canned_error", "detect_ghost_repair", "analyze_chat",
            "load_ledger", "sync_ledger", "summarize_thrash",
            "render_pareto", "run_audit",
        ):
            self.assertTrue(callable(getattr(td, alias)), alias)
        src = Path(inspect.getsourcefile(td) or "").read_text(encoding="utf-8")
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
