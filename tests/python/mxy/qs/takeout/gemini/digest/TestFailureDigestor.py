#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.digest.FailureDigestor."""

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
from mxy.qs.takeout.gemini import digest, model  # noqa: E402  # FailureDigestor, Chat, Prompt, Response, Turn


class TestFailureDigestor(unittest.TestCase):
    """Verify sprint failure digest compression, 1-shot receipts, and scorecards."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[:120]!r})"

    @staticmethod
    def _buildSprintChat() -> Any:
        """Build a 5-turn sprint Chat with Recon, Blueprint, 1-shot, and repair."""
        f5, f4 = "\x60" * 5, "\x60" * 4
        boiler = (
            "### COMPACT 6-LINE VERBATIM PATCH HEADER SYNTAX REFERENCE:\n"
            + "\n".join(f"{i}. Reminder {i}" for i in range(1, 5))
            + "\n### PRE-EMIT MECHANICAL GATE CHECKLIST:\n- Rule 1\n"
        )
        slice_body = "\n".join(f"def fn_{i}():\n    return {i}" for i in range(60))
        manifest = json.dumps({
            "sprint_id": "QS-FD",
            "batches": [
                {"id": "B1", "title": "Core", "gear": "MED", "expected_files": ["qs/lib/A.py"]},
                {"id": "B2", "title": "CLI", "gear": "HIGH", "expected_files": ["qs/bin/cli.py", "qs/lib/B.py", "qs/lib/C.py"]},
            ],
        })
        dup_tb = (
            "E| Traceback (most recent call last):\n"
            'E|   File "qs/tests/TestCli.py", line 12, in test_cli\n'
            "E| AssertionError: 1 != 0\n"
        )
        turns = [
            model.Turn(
                chat_id="fd_chat_01", timestamp_iso="2026-12-05T09:00:00Z",
                timestamp_utc="2026-12-05T09:00:00Z", timestamp_epoch=1796461200.0,
                date_ymd="2026-12-05", prompt=model.Prompt("# Sprint QS-FD: Demo"),
                response=model.Response(f"* Target A.py.\n\n{f5}text\n[READ]\nqs/lib/A.py\n[/READ]\n{f5}"),
                turn_index=1,
            ),
            model.Turn(
                chat_id="fd_chat_01", timestamp_iso="2026-12-05T09:02:00Z",
                timestamp_utc="2026-12-05T09:02:00Z", timestamp_epoch=1796461320.0,
                date_ymd="2026-12-05",
                prompt=model.Prompt(f"### [READ] Workspace File Results\n#### qs/lib/A.py\n{f4}text\n{slice_body}\n{f4}"),
                response=model.Response(f"* **Design:** Stateless A.\n\n{f5}text\n[SPRINT]\n{manifest}\n[/SPRINT]\n{f5}"),
                turn_index=2,
            ),
            model.Turn(
                chat_id="fd_chat_01", timestamp_iso="2026-12-05T09:04:00Z",
                timestamp_utc="2026-12-05T09:04:00Z", timestamp_epoch=1796461440.0,
                date_ymd="2026-12-05",
                prompt=model.Prompt(f"[MED]\n### AUTO-SPRINT BATCH B1 (1/2): Core\n{boiler}", token_count=4000),
                response=model.Response(f"* Built A.\n\n{f5}text\n[FILE:qs/lib/A.py]\n{slice_body}\n[/FILE:qs/lib/A.py]\n{f5}", token_count=600),
                turn_index=3, model_slug="gemini-4-neon", prompt_tokens=4000, response_tokens=600,
                staged_at_ms=1000, sent_at_ms=1200, first_chunk_at_ms=2200, completed_at_ms=6200,
            ),
            model.Turn(
                chat_id="fd_chat_01", timestamp_iso="2026-12-05T09:06:00Z",
                timestamp_utc="2026-12-05T09:06:00Z", timestamp_epoch=1796461560.0,
                date_ymd="2026-12-05",
                prompt=model.Prompt(
                    "[HIGH]\n### AUTO-SPRINT BATCH B2 (2/2): CLI\n"
                    "### PRE-BATCH MECHANICAL CONTRACT:\n"
                    "- qs/bin/cli.py: 120L | mode: PATCH | imports: sys | patch symbols: main\n"
                    f"{boiler}\n{dup_tb}",
                    token_count=6000,
                ),
                response=model.Response(f"* Probing.\n\n{f5}text\n[PROBE]\ncmd: python3 qs/bin/cli.py --help\n[/PROBE]\n{f5}", token_count=200),
                turn_index=4, model_slug="gemini-4-carbon", prompt_tokens=6000, response_tokens=200,
            ),
            model.Turn(
                chat_id="fd_chat_01", timestamp_iso="2026-12-05T09:08:00Z",
                timestamp_utc="2026-12-05T09:08:00Z", timestamp_epoch=1796461680.0,
                date_ymd="2026-12-05",
                prompt=model.Prompt(
                    "### SPRINT SYNTAX / SCHEMA QUARANTINE SELF-HEAL - BATCH B2\n"
                    "- Quarantine Error: 422 on main\n"
                    f"#### qs/bin/cli.py#main\n{f4}text\n{slice_body}\n{f4}\n{boiler}\n{dup_tb}",
                    token_count=7000,
                ),
                response=model.Response(
                    f"* Fixed main.\n\n{f5}text\n[PATCH:qs/bin/cli.py]\n@@ replace main\n{slice_body}\n[/PATCH:qs/bin/cli.py]\n{f5}",
                    token_count=800,
                ),
                turn_index=5, model_slug="gemini-4-carbon", prompt_tokens=7000, response_tokens=800,
            ),
        ]
        return model.Chat("fd_chat_01", account="wade", title="Sprint QS-FD", sprint_id="QS-FD", turns=turns)

    def test_extractManifest(self) -> None:
        """Verify Blueprint manifest extraction and batch roster parsing."""
        fd = digest.FailureDigestor
        chat = self._buildSprintChat()
        bullets, batches = fd.extractManifest(chat.turns[1].response.markdown)
        self.assertEqual(len(bullets), 1)
        self.assertEqual([b["id"] for b in batches], ["B1", "B2"])

    def test_summarizeModeB(self) -> None:
        """Keep PROBE blocks, summarize PATCH receipts, and dedup tracebacks."""
        fd = digest.FailureDigestor
        chat = self._buildSprintChat()
        p_sum = fd.summarizeModeB(chat.turns[3].response)
        self.assertTrue("[PROBE]" in p_sum, self._diag(p_sum, "[PROBE]"))
        w_sum = fd.summarizeModeB(chat.turns[4].response)
        self.assertTrue(
            "[PATCH RECEIPT] qs/bin/cli.py" in w_sum,
            self._diag(w_sum, "[PATCH RECEIPT]"),
        )
        self.assertTrue("def fn_10" not in w_sum, self._diag(w_sum, "fn_10", False))

        seen: dict = {}
        c4 = fd.cleanDiagPrompt(chat.turns[3].prompt.markdown, seen, 4)
        c5 = fd.cleanDiagPrompt(chat.turns[4].prompt.markdown, seen, 5)
        self.assertTrue("patch symbols:" not in c4, self._diag(c4, "symbols", False))
        self.assertTrue("AssertionError: 1 != 0" in c4, self._diag(c4, "AssertionError"))
        self.assertTrue("[Hydrated slice body omitted:" in c5, self._diag(c5, "slice"))
        self.assertTrue(
            "[Duplicate error log omitted - identical to Turn 4" in c5,
            self._diag(c5, "Duplicate"),
        )

    def test_partitionEpisodes_export(self) -> None:
        """Flag 1-shot vs diagnostic batches and export failure_digest.md."""
        fd = digest.FailureDigestor
        chat = self._buildSprintChat()
        _, specs = fd.extractManifest(chat.turns[1].response.markdown)
        eps = fd.partitionEpisodes(chat.turns, setup_turns=2, batch_specs=specs)
        self.assertEqual(len(eps), 2)
        self.assertTrue(eps[0]["one_shot"])
        self.assertFalse(eps[1]["one_shot"])
        rec_line = fd.formatOneShot(eps[0])
        self.assertTrue("[PASS 1-SHOT] Turn 3 | Batch B1" in rec_line, rec_line)

        metrics = {
            "sprint_id": "QS-FD", "status": "COMPLETED", "planned_batches": 2,
            "setup_turns": 2, "exec_turns": 3, "exec_turn_multiplier": 1.5,
            "actual_turns": 5, "turn_multiplier": 2.5, "sprint_update_splits": 0,
            "repair_turns": 1,
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            (root / "qs" / "data").mkdir(parents=True, exist_ok=True)
            paths = qs.Paths(projectsRoot=root, environ={})
            res = fd.exportChatDigest(chat, paths, metrics, raw_transcript_bytes=18000)
            self.assertEqual(
                res["rel_path"], "qs/data/analysis/fd_chat_01/failure_digest.md"
            )
            doc = Path(res["output_path"]).read_text(encoding="utf-8")
            self.assertTrue("\x60" not in doc and "\u2014" not in doc)
            self.assertTrue("### [DIAGNOSTIC] Batch B2" in doc, self._diag(doc, "B2"))

    def test_partitionEpisodes_enrichment(self) -> None:
        """Verify enriched episode fields and expected_files fallback."""
        fd = digest.FailureDigestor
        chat = self._buildSprintChat()
        _, specs = fd.extractManifest(chat.turns[1].response.markdown)
        eps = fd.partitionEpisodes(chat.turns, setup_turns=2, batch_specs=specs)

        ep1 = eps[0]
        self.assertEqual(ep1["model_slug"], "gemini-4-neon")
        self.assertEqual(ep1["file_count"], 1)
        self.assertEqual(ep1["file_count_bucket"], "1-2")
        self.assertEqual(ep1["patch_vs_file"], "FILE")
        self.assertAlmostEqual(ep1["tok_per_sec"], 150.0, places=1)
        self.assertAlmostEqual(ep1["wall_sec"], 5.2, places=1)
        self.assertGreater(ep1["kv_cached_calibrated_usd"], 0.0)

        ep2 = eps[1]
        self.assertEqual(ep2["model_slug"], "gemini-4-carbon")
        self.assertEqual(ep2["patch_vs_file"], "PATCH")
        self.assertIsNone(ep2["wall_sec"])
        self.assertGreater(ep2["kv_cached_calibrated_usd"], 0.0)

        probe_only = fd.partitionEpisodes([chat.turns[3]], setup_turns=0, batch_specs=[specs[1]])
        self.assertEqual(probe_only[0]["patch_vs_file"], "NONE")
        self.assertEqual(probe_only[0]["file_count"], 3)
        self.assertEqual(probe_only[0]["file_count_bucket"], "3-4")

    def test_summarizeStopwatches(self) -> None:
        """Aggregate turn stopwatches and render zero-backtick scorecard."""
        fd = digest.FailureDigestor
        chat = self._buildSprintChat()
        sw = fd.summarizeStopwatches(chat.turns)
        self.assertEqual(sw["stopwatch_turns"], 1)
        self.assertEqual(sw["avg_ttft_ms"], 1000)
        self.assertEqual(sw["avg_stream_ms"], 4000)
        self.assertEqual(sw["avg_turn_wall_ms"], 5200)

        row = {
            "sprint_id": "QS-FD", "chat_id": "fd_chat_01", "status": "COMPLETED",
            "wall_clock_min": 6.5, "avg_batch_sec": 195.0, "planned_batches": 2,
            "exec_turns": 3, "exec_turn_multiplier": 1.5, "actual_turns": 5,
            "turn_multiplier": 2.5, "sprint_update_splits": 0, "repair_turns": 1,
            **sw,
        }
        card = fd.renderScorecard([row])
        for needle in (
            "# Sprint Velocity Scorecard",
            "6.50m",
            "195.0s",
            "1t / ttft 1000ms / stream 4000ms / wall 5200ms / sum 5.2s",
        ):
            self.assertTrue(needle in card, self._diag(card, needle))
        self.assertTrue("\x60" not in card, self._diag(card, "\x60", False))

    def test_splitPostSprintTurns(self) -> None:
        """Trim post-sprint Q&A turns and separate stopwatch/capped active exec."""
        fd = digest.FailureDigestor
        f5 = "\x60" * 5
        manifest = json.dumps({
            "sprint_id": "QS-TRIM",
            "batches": [
                {"id": "B1", "title": "First", "gear": "MED", "expected_files": ["qs/lib/A.py"]},
                {"id": "B2", "title": "Second", "gear": "MED", "expected_files": ["qs/lib/B.py"]},
            ],
        })
        turns = [
            model.Turn(
                chat_id="trim_01", timestamp_iso="2026-12-10T10:00:00Z",
                timestamp_utc="2026-12-10T10:00:00Z", timestamp_epoch=1796896800.0,
                date_ymd="2026-12-10", prompt=model.Prompt("# Sprint QS-TRIM: Clean"),
                response=model.Response(f"* Plan.\n\n{f5}text\n[SPRINT]\n{manifest}\n[/SPRINT]\n{f5}"),
                turn_index=1, staged_at_ms=1000, sent_at_ms=1200, first_chunk_at_ms=2000, completed_at_ms=5000,
            ),
            model.Turn(
                chat_id="trim_01", timestamp_iso="2026-12-10T10:01:00Z",
                timestamp_utc="2026-12-10T10:01:00Z", timestamp_epoch=1796896860.0,
                date_ymd="2026-12-10", prompt=model.Prompt("[MED]\n### AUTO-SPRINT BATCH B1 (1/2): First"),
                response=model.Response(f"Done B1.\n\n{f5}text\n[FILE:qs/lib/A.py]\na = 1\n[/FILE:qs/lib/A.py]\n{f5}"),
                turn_index=2, staged_at_ms=1000, sent_at_ms=1100, first_chunk_at_ms=2100, completed_at_ms=7000,
            ),
            model.Turn(
                chat_id="trim_01", timestamp_iso="2026-12-10T14:01:00Z",
                timestamp_utc="2026-12-10T14:01:00Z", timestamp_epoch=1796911260.0,
                date_ymd="2026-12-10", prompt=model.Prompt("[MED]\n### AUTO-SPRINT BATCH B2 (2/2): Second"),
                response=model.Response(f"Done B2.\n\n{f5}text\n[FILE:qs/lib/B.py]\nb = 2\n[/FILE:qs/lib/B.py]\n{f5}"),
                turn_index=3, staged_at_ms=2000, sent_at_ms=2300, first_chunk_at_ms=3300, completed_at_ms=12000,
            ),
            model.Turn(
                chat_id="trim_01", timestamp_iso="2026-12-10T14:15:00Z",
                timestamp_utc="2026-12-10T14:15:00Z", timestamp_epoch=1796912100.0,
                date_ymd="2026-12-10",
                prompt=model.Prompt("Stage-4 host verification complete. Can you summarize the trade-offs?"),
                response=model.Response("Both modules stayed stateless and under 100 lines."),
                turn_index=4,
            ),
        ]
        chat = model.Chat("trim_01", account="wade", title="Sprint QS-TRIM", sprint_id="QS-TRIM", turns=turns)
        _, specs = fd.extractManifest(turns[0].response.markdown)
        active, post = fd.splitPostSprintTurns(turns, setup_turns=1, batch_specs=specs)
        self.assertEqual(len(active), 3)
        self.assertEqual(len(post), 1)
        self.assertEqual(post[0][0], 4)

        act_sec = fd.computeActiveExec(active, started_at="2026-12-10T10:00:00Z", completed_at="2026-12-10T14:02:00Z")
        self.assertEqual(act_sec, 20.0)

        episodes = fd.partitionEpisodes(turns, setup_turns=1, batch_specs=specs)
        self.assertEqual(len(episodes), 2)
        self.assertTrue(episodes[0]["one_shot"])
        self.assertTrue(episodes[1]["one_shot"])

        metrics = {
            "sprint_id": "QS-TRIM", "status": "COMPLETED", "active_exec_min": 0.33,
            "wall_clock_min": 242.0, "avg_batch_sec": 7260.0, "planned_batches": 2,
            "setup_turns": 1, "exec_turns": 2, "exec_turn_multiplier": 1.0,
            "actual_turns": 4, "turn_multiplier": 2.0, "sprint_update_splits": 0,
            "repair_turns": 0, "completed_at": "2026-12-10T14:02:00Z",
        }
        doc, meta = fd.renderChatDigest(chat, metrics)
        self.assertEqual(meta["one_shot_batches"], 2)
        self.assertEqual(meta["diagnostic_batches"], 0)
        self.assertEqual(meta["post_sprint_turns"], 1)
        self.assertTrue("## Post-Sprint Interactive Q&A (1 turn(s) trimmed)" in doc, self._diag(doc, "Post-Sprint"))
        self.assertTrue("Active Exec=0.33m" in doc, self._diag(doc, "Active Exec=0.33m"))
        self.assertTrue("\x60" not in doc, self._diag(doc, "\x60", False))

    def test_stripGhostTurns_dedup(self) -> None:
        """Deduplicate 0.0s mirror ghost-replay turns while keeping distinct turns."""
        fd = digest.FailureDigestor
        t1 = model.Turn(
            chat_id="gh_01", timestamp_iso="2026-12-10T10:00:00Z",
            timestamp_utc="2026-12-10T10:00:00Z", timestamp_epoch=1796896800.0,
            date_ymd="2026-12-10", prompt=model.Prompt("### AUTO-SPRINT BATCH B1"),
            response=model.Response("Done B1."), turn_index=1,
        )
        t_ghost_dt = model.Turn(
            chat_id="gh_01", timestamp_iso="2026-12-10T10:00:00Z",
            timestamp_utc="2026-12-10T10:00:00Z", timestamp_epoch=1796896800.0,
            date_ymd="2026-12-10", prompt=model.Prompt("### AUTO-SPRINT BATCH B1"),
            response=model.Response("Done B1."), turn_index=2,
        )
        t_ghost_wall = model.Turn(
            chat_id="gh_01", timestamp_iso="2026-12-10T10:01:00Z",
            timestamp_utc="2026-12-10T10:01:00Z", timestamp_epoch=1796896860.0,
            date_ymd="2026-12-10", prompt=model.Prompt("### AUTO-SPRINT BATCH B1"),
            response=model.Response(""), turn_index=3,
            sent_at_ms=5000, completed_at_ms=5000,
        )
        t_distinct = model.Turn(
            chat_id="gh_01", timestamp_iso="", timestamp_utc="", timestamp_epoch=0.0,
            date_ymd="0000-00-00", prompt=model.Prompt("### AUTO-SPRINT BATCH B2"),
            response=model.Response("Done B2."), turn_index=4,
        )
        clean, ghosts = fd.stripGhostTurns([t1, t_ghost_dt, t_ghost_wall, t_distinct])
        self.assertEqual(len(clean), 2)
        self.assertEqual([g[0] for g in ghosts], [2, 3])

    def test_extractManifest_model(self) -> None:
        """Preserve optional model and tier fields on extracted batch specs."""
        fd = digest.FailureDigestor
        f5 = "\x60" * 5
        sp = json.dumps({
            "sprint_id": "QS-M",
            "batches": [
                {"id": "B1", "title": "Core", "gear": "MED", "tier": "mechanical", "model": "4 Neon", "expected_files": ["qs/a.py"]},
            ],
        })
        _, batches = fd.extractManifest(f"* Plan.\n\n{f5}text\n[SPRINT]\n{sp}\n[/SPRINT]\n{f5}")
        self.assertEqual(batches[0]["model"], "4 Neon")
        self.assertEqual(batches[0]["tier"], "mechanical")

    def test_renderScorecard_columns(self) -> None:
        """Render Chat Base, Overhead, Post-Sprint Q&A, and Ghost Turns columns."""
        fd = digest.FailureDigestor
        card = fd.renderScorecard([{
            "sprint_id": "QS-C", "chat_id": "c1", "status": "COMPLETED",
            "active_exec_min": 2.5, "wall_clock_min": 3.0, "avg_batch_sec": 90.0,
            "planned_batches": 6, "chat_base_batches": 2, "setup_turns": 0,
            "expected_min_turns": 2, "overhead_turns": 0, "exec_turns": 2,
            "exec_turn_multiplier": 1.0, "actual_turns": 2, "turn_multiplier": 1.0,
            "post_sprint_turns": 3, "ghost_turns": 1, "sprint_update_splits": 0,
            "repair_turns": 0, "stopwatch_turns": 0,
        }])
        for needle in ("Chat Base", "Overhead", "Post-Sprint Q&A", "Ghost Turns", "2/2 (+0)"):
            self.assertTrue(needle in card, self._diag(card, needle))
        self.assertTrue("\x60" not in card, self._diag(card, "\x60", False))

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify FailureDigestor honors AST <=645L class and <=65L methods."""
        fd = digest.FailureDigestor
        self.assertTrue(callable(fd.strip_ghost_turns))
        self.assertTrue(callable(fd.split_post_sprint_turns))
        self.assertTrue(callable(fd.compute_active_exec))
        self.assertIsNotNone(getattr(fd, "_BATCH_HDR_RE", None))
        src = Path(inspect.getsourcefile(fd) or "").read_text(encoding="utf-8")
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


if __name__ == "__main__":
    unittest.main()
