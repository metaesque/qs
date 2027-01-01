#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.catalog.IndexCompiler."""

import ast
import inspect
from pathlib import Path
import sys
import tempfile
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
from mxy.qs.takeout.gemini import catalog  # noqa: E402  # IndexCompiler
from mxy.qs.takeout.gemini import model  # noqa: E402  # Chat, Prompt, Response, Turn
from mxy.qs.takeout.gemini import store  # noqa: E402  # IntermediaryStore


class TestIndexCompiler(unittest.TestCase):
    """Verify WORKSPACE_CHATS.md byte cap, monthly shards, and hygiene."""

    def test_parseSummaryMd(self) -> None:
        """Verify backtick removal, stamp filtering, and summary parsing."""
        ic = catalog.IndexCompiler
        mid = "Wade " + "Martin " + "Holst"
        self.assertEqual(
            ic.cleanPlainLine(f" Reviewed \x60bus\x60 with {mid} "),
            "Reviewed bus with Wade Holst",
        )
        self.assertEqual(ic.resolveMonthSlug("2026-10-01", "2026-11-28"), "2026_11")
        self.assertEqual(ic.resolveMonthSlug("", "0000-00-00"), "UNDATED")

        parsed = ic.parseSummaryMd(
            "# Summary\n"
            "- **One-Sentence Summary:** Proved ITA s. 256 firewall.\n"
            "## 1. Turn Ledger\n"
            "| Turn | Timestamp | Intent | Outcome | Disposition |\n"
            "| :--- | :--- | :--- | :--- | :--- |\n"
            "| T01 | 2026-11-28 | Asked rule. | Proved rule. | APPLIED_ON_DISK |\n"
        )
        self.assertEqual(parsed["one_sentence_summary"], "Proved ITA s. 256 firewall.")
        self.assertEqual(len(parsed["turn_rows"]), 1)
        self.assertTrue("T01:" in parsed["pivotal_turns"], parsed["pivotal_turns"])

        brief_parsed = ic.parseSummaryMd(
            "# 5-Minute Executive Brief\n"
            "- **project_version:** 12\n"
            "- **layer_b_epoch:** 1\n"
            "- **prompt_sha12:** a1b2c3d4e5f6\n\n"
            "Locked 800 VDC busway topology and thermal margins for v12.\n"
        )
        self.assertEqual(
            brief_parsed["one_sentence_summary"],
            "Locked 800 VDC busway topology and thermal margins for v12.",
        )

    def test_readChatSynthesis(self) -> None:
        """Read brief/pivotal from Layer-B1 summary.md and rows from analysis.md."""
        ic = catalog.IndexCompiler
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            d_five = base / "c_five"
            d_five.mkdir()
            (d_five / "summary.md").write_text(
                "# Executive Brief\n"
                "- **project_version:** 12\n"
                "- **layer_b_epoch:** 1\n"
                "- **One-Sentence Summary:** Brief outcome from Layer-B1 summary.\n"
                "- **Pivotal Turns:** T02: Locked Layer-B1 v12 firewall\n",
                encoding="utf-8",
            )
            (d_five / "analysis.md").write_text(
                "# Timeless Forensic Analysis\n"
                "- **layer_a_epoch:** 2\n"
                "## 1. Executive Overview & Turn Ledger\n"
                "- **One-Sentence Summary:** Timeless Layer-A overview.\n"
                "- **Pivotal Turns:** T01: Initial Layer-A turn\n"
                "| Turn | Timestamp | Intent | Outcome | Disposition |\n"
                "| :--- | :--- | :--- | :--- | :--- |\n"
                "| T01 | 2026-11-28 | Ask busway. | Computed losses. | APPLIED_ON_DISK |\n"
                "| T02 | 2026-11-28 | Ask SBD. | Proved s. 256. | APPLIED_ON_DISK |\n"
                "## 2. Deep Technical Notes\n"
                "| T99 | 2026-11-28 | Non-ledger table. | Ignored. | NONE |\n",
                encoding="utf-8",
            )
            r_five = ic.readChatSynthesis(d_five)
            self.assertTrue(r_five["has_synthesis"])
            self.assertEqual(
                r_five["one_sentence_summary"],
                "Brief outcome from Layer-B1 summary.",
            )
            self.assertEqual(
                r_five["pivotal_turns"], "T02: Locked Layer-B1 v12 firewall"
            )
            self.assertEqual([r["turn_index"] for r in r_five["turn_rows"]], [1, 2])

            d_t1 = base / "c_turn1_only"
            d_t1.mkdir()
            (d_t1 / "analysis_part_01_of_02.md").write_text(
                "# Analysis Part 1\n"
                "- **layer_a_epoch:** 2\n"
                "## 1. Overview & Turn Ledger\n"
                "Synthesized part-one forensic overview cleanly.\n"
                "| Turn | Timestamp | Intent | Outcome | Disposition |\n"
                "| :--- | :--- | :--- | :--- | :--- |\n"
                "| T01 | 2026-11-29 | Part 1 ask. | Part 1 out. | APPLIED_ON_DISK |\n"
                "## 2. Forensic Details\nBody text.\n",
                encoding="utf-8",
            )
            (d_t1 / "analysis_part_02_of_02.md").write_text(
                "# Analysis Part 2\n"
                "## 1. Overview & Turn Ledger\n"
                "| Turn | Timestamp | Intent | Outcome | Disposition |\n"
                "| :--- | :--- | :--- | :--- | :--- |\n"
                "| T02 | 2026-11-29 | Part 2 ask. | Part 2 out. | PROSE_LOCKED_UNPERSISTED |\n",
                encoding="utf-8",
            )
            r_t1 = ic.read_chat_synthesis(d_t1)
            self.assertTrue(r_t1["has_synthesis"])
            self.assertEqual(
                r_t1["one_sentence_summary"],
                "Synthesized part-one forensic overview cleanly.",
            )
            self.assertEqual([r["turn_index"] for r in r_t1["turn_rows"]], [1, 2])
            self.assertTrue("T01:" in r_t1["pivotal_turns"])

            d_leg = base / "c_legacy"
            d_leg.mkdir()
            (d_leg / "summary.md").write_text(
                "# Legacy Summary\n"
                "- **One-Sentence Summary:** Legacy single-file summary.\n"
                "## 1. Turn Ledger\n"
                "| Turn | Timestamp | Intent | Outcome | Disposition |\n"
                "| :--- | :--- | :--- | :--- | :--- |\n"
                "| T01 | 2026-11-20 | Legacy ask. | Legacy out. | APPLIED_ON_DISK |\n",
                encoding="utf-8",
            )
            r_leg = ic.readChatSynthesis(d_leg)
            self.assertEqual(
                r_leg["one_sentence_summary"], "Legacy single-file summary."
            )
            self.assertEqual(len(r_leg["turn_rows"]), 1)

    def test_compileIndexes(self) -> None:
        """Compile 5-file, legacy, and fallback chats while skipping workers."""
        ic = catalog.IndexCompiler
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            for proj in ("qs", "hcip"):
                for sub in ("bin", "data", "docs", "lib", "tests"):
                    (root / proj / sub).mkdir(parents=True, exist_ok=True)
            paths = qs.Paths(projectsRoot=root, environ={})
            istore = store.IntermediaryStore(paths, "wade")
            emitted_rel = "hcip/data/hcip_analysis.md"
            (root / emitted_rel).write_text("# Manual\n", encoding="utf-8")

            c_nov = model.Chat(
                "nov_rd_chat",
                account="wade",
                turns=[
                    model.Turn(
                        chat_id="nov_rd_chat",
                        timestamp_iso="2026-11-28T10:00:00Z",
                        timestamp_utc="2026-11-28T10:00:00Z",
                        timestamp_epoch=1795860000.0,
                        date_ymd="2026-11-28",
                        prompt=model.Prompt("Derive ITA s. 256 SBD rules for HCIP."),
                        response=model.Response(
                            f"Verified.\n[FILE:{emitted_rel}]\nx\n[/FILE:{emitted_rel}]"
                        ),
                        turn_index=1,
                    )
                ],
            )
            c_dir = paths.chatAnalysisDir("nov_rd_chat")
            c_dir.mkdir(parents=True, exist_ok=True)
            (c_dir / "summary.md").write_text(
                "# Executive Brief\n"
                "- **project_version:** 12\n"
                "- **layer_b_epoch:** 1\n\n"
                "Confirmed ITA s. 256 SBD firewall across HCIP entities.\n",
                encoding="utf-8",
            )
            (c_dir / "analysis.md").write_text(
                "# Forensic Analysis\n"
                "- **layer_a_epoch:** 2\n"
                "## 1. Turn Ledger\n"
                "| Turn | Timestamp | Intent | Outcome | Disposition |\n"
                "| :--- | :--- | :--- | :--- | :--- |\n"
                "| T01 | 2026-11-28 10:00 | Derive ITA s. 256. | Emitted hcip_analysis. | APPLIED_ON_DISK |\n",
                encoding="utf-8",
            )
            c_wrk = model.Chat(
                "worker_skip",
                account="wade",
                turns=[
                    model.Turn(
                        chat_id="worker_skip",
                        timestamp_iso="2026-11-30T08:00:00Z",
                        timestamp_utc="2026-11-30T08:00:00Z",
                        timestamp_epoch=1796025600.0,
                        date_ymd="2026-11-30",
                        prompt=model.Prompt(
                            "### MISSION: COMPLETE VERBATIM TRANSCRIPTION OF PART 01"
                        ),
                        response=model.Response("00:02 Test.\n[Canary: PART_01_INTACT]"),
                        turn_index=1,
                    )
                ],
            )
            istore.upsertChats([c_nov, c_wrk])

            res = ic.compileIndexes(paths, account="wade")
            self.assertEqual(res["indexed_chat_count"], 1)
            self.assertEqual(res["skipped_counts"]["worker"], 1)
            root_txt = (root / "WORKSPACE_CHATS.md").read_text(encoding="utf-8")
            self.assertTrue("\x60" not in root_txt and "\u2014" not in root_txt)
            self.assertTrue("@chat:nov_rd_chat" in root_txt, root_txt[ : 120])
            self.assertTrue(
                "Confirmed ITA s. 256 SBD firewall across HCIP entities." in root_txt,
                root_txt[ : 180],
            )
            shard_txt = (paths.docsDir() / "CHATS_TURNS_2026_11.md").read_text(
                encoding="utf-8"
            )
            self.assertTrue("\x60" not in shard_txt and "\u2014" not in shard_txt)
            self.assertTrue(
                "Emitted hcip_analysis." in shard_txt, shard_txt[ : 180]
            )

    def test_compileIndexes_taint(self) -> None:
        """Exclude [X]/'/x' tainted chats from WORKSPACE_CHATS.md unless root."""
        ic = catalog.IndexCompiler
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
            paths = qs.Paths(projectsRoot=root, environ={})
            istore = store.IntermediaryStore(paths, "wade")
            c_clean = model.Chat(
                "clean_rd_01",
                account="wade",
                turns=[
                    model.Turn(
                        chat_id="clean_rd_01",
                        timestamp_iso="2026-12-01T10:00:00Z",
                        timestamp_utc="2026-12-01T10:00:00Z",
                        timestamp_epoch=1796119200.0,
                        date_ymd="2026-12-01",
                        prompt=model.Prompt(
                            "Design modular busbar protection and relay coordination across both feeders."
                        ),
                        response=model.Response(
                            "Completed relay coordination study with verified thermal and fault margins."
                        ),
                        turn_index=1,
                    )
                ],
            )
            c_taint = model.Chat(
                "tainted_x_02",
                account="wade",
                turns=[
                    model.Turn(
                        chat_id="tainted_x_02",
                        timestamp_iso="2026-12-01T11:00:00Z",
                        timestamp_utc="2026-12-01T11:00:00Z",
                        timestamp_epoch=1796122800.0,
                        date_ymd="2026-12-01",
                        prompt=model.Prompt(
                            "Outline the weekly project milestones and thermal loop commissioning checks."
                        ),
                        response=model.Response(
                            "Outlined weekly milestones across electrical, thermal, and governance workstreams."
                        ),
                        turn_index=1,
                    ),
                    model.Turn(
                        chat_id="tainted_x_02",
                        timestamp_iso="2026-12-01T11:05:00Z",
                        timestamp_utc="2026-12-01T11:05:00Z",
                        timestamp_epoch=1796123100.0,
                        date_ymd="2026-12-01",
                        prompt=model.Prompt(
                            "/x Private candid personal reflection that must remain quarantined."
                        ),
                        response=model.Response(
                            "Acknowledged and kept strictly quarantined from non-root indexes."
                        ),
                        turn_index=2,
                    ),
                ],
            )
            istore.upsertChats([c_clean, c_taint])

            res = ic.compileIndexes(paths, account="wade")
            self.assertEqual(res["indexed_chat_count"], 1)
            self.assertEqual(res["skipped_counts"]["sensitive"], 1)
            root_txt = (root / "WORKSPACE_CHATS.md").read_text(encoding="utf-8")
            self.assertTrue("@chat:clean_rd_01" in root_txt, root_txt[ : 120])
            self.assertFalse("@chat:tainted_x_02" in root_txt, "Leaked tainted chat")

            res_all = ic.compileIndexes(paths, account="wade", max_tier="all")
            self.assertEqual(res_all["indexed_chat_count"], 2)

    def test_renderRootMd(self) -> None:
        """Enforce <= 85,000-byte root ceiling and AST class/method bounds."""
        ic = catalog.IndexCompiler
        items = [
            {
                "chat_id": f"c{i :04d}abcdef0123",
                "archetype": "rd",
                "title": f"HCIP Architecture Session {i :04d}",
                "turn_count": 10,
                "first_ymd": "2026-11-01",
                "last_ymd": "2026-11-30",
                "sort_epoch": float(1796000000 + i),
                "has_summary": True,
                "summary_line": "Evaluated 800 VDC busway losses and SBD firewall.",
                "pivotal_line": "T01: Busway losses; T10: SBD firewall",
                "verified_files": ["hcip/data/hcip_analysis.md"],
                "shard_slug": "2026_11",
                "shard_rel": "qs/docs/CHATS_TURNS_2026_11.md",
                "turn_rows": [],
            }
            for i in range(1, 40)
        ]
        doc, meta = ic.renderRootMd(items, {"worker": 2, "dud": 1}, max_bytes=3200)
        self.assertLessEqual(len(doc.encode("utf-8")), 3200)
        self.assertGreater(meta["overflow_count"], 0)

        src_text = Path(inspect.getsourcefile(ic) or "").read_text(encoding="utf-8")
        tree = ast.parse(src_text)
        pub_methods = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 650, node.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 65, node.name)
                if not node.name.startswith("_"):
                    pub_methods += 1
        self.assertLessEqual(pub_methods, 12)


if __name__ == "__main__":
    unittest.main()
