#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.catalog.ArchetypeClassifier."""

import ast
import inspect
from pathlib import Path
import sys
from typing import Any, Optional
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import takeout  # noqa: E402  # Attachment
from mxy.qs.takeout.gemini import catalog  # noqa: E402  # ArchetypeClassifier
from mxy.qs.takeout.gemini import model  # noqa: E402  # Chat, Prompt, Response, Turn


class TestArchetypeClassifier(unittest.TestCase):
    """Verify deterministic classification across rd, sprint, worker, dud, other."""

    @staticmethod
    def _makeChat(
        chat_id: str,
        prompt_md: str,
        resp_md: str,
        sprint_id: Optional[str] = None,
        att_name: str = "",
    ) -> Any:
        """Build a single-turn Chat fixture for archetype tests."""
        atts = (
            [takeout.Attachment(href=att_name, logical_name=att_name)]
            if att_name
            else []
        )
        turn = model.Turn(
            chat_id=chat_id,
            timestamp_iso="2026-11-29T12:00:00Z",
            timestamp_utc="2026-11-29T12:00:00Z",
            timestamp_epoch=1795953600.0,
            date_ymd="2026-11-29",
            prompt=model.Prompt(prompt_md, attachments=atts),
            response=model.Response(resp_md),
            turn_index=1,
            sprint_id=sprint_id,
        )
        return model.Chat(
            chat_id=chat_id, account="wade", turns=[turn], sprint_id=sprint_id
        )

    def test_classifyChat(self) -> None:
        """Verify rd, sprint, worker, dud, and other routing invariants."""
        cls = catalog.ArchetypeClassifier
        c_empty = model.Chat(chat_id="c_empty", account="wade")
        c_dud = self._makeChat("c_dud", "hi", "")
        c_abort = self._makeChat(
            "c_abort",
            "Long question about HCIP solar",
            "HARD STOP - CARBON HIGH VERIFICATION FAILED",
        )
        c_worker = self._makeChat(
            "c_worker",
            "[MED]\n\n### MISSION: COMPLETE VERBATIM TRANSCRIPTION OF PART 01 OF 03",
            "00:05 Wade Holst: Testing mic.\n[Canary: PART_01_INTACT]",
            att_name="part01_of_03_00h00m00s_to_00h30m00s.m4a",
        )
        c_sprint = self._makeChat(
            "c_sprint",
            "### AUTO-SPRINT BATCH B1 (1/4): Implement parser",
            "Implemented parser cleanly across module boundaries.",
            sprint_id="sprint-3c-demo",
        )
        c_rd = self._makeChat(
            "c_rd",
            "Analyze ITA s. 256 small business deduction association rules for Regional Ventures Inc. and SE 30-13-14-W4M.",
            "Under ITA s. 256(1)(c)-(e), holding below 25 percent cross-ownership preserves each farm CCPC deduction.",
        )
        c_other = self._makeChat(
            "c_other",
            "What are good walking neighborhoods and coworking cafes in Porto and Guimaraes for a winter month?",
            "Cedofeita and Bonfim in Porto offer quiet streets, fiber apartments, and easy train access to Guimaraes.",
        )

        self.assertEqual(cls.classifyArchetype(c_empty), "dud")
        self.assertEqual(cls.classifyArchetype(c_dud), "dud")
        self.assertEqual(cls.classify_archetype(c_abort), "dud")
        self.assertEqual(cls.classifyArchetype(c_worker), "worker")
        self.assertEqual(cls.classifyArchetype(c_sprint), "sprint")
        self.assertEqual(cls.classifyArchetype(c_rd), "rd")
        self.assertEqual(cls.classifyArchetype(c_other), "other")

        other_info = cls.classifyChat(c_other)
        self.assertTrue(other_info["include_in_workspace_chats"])
        self.assertFalse(other_info["is_hcip_related"])
        self.assertFalse(other_info["eligible_for_hcip_details"])

        worker_info = cls.classify_chat(c_worker)
        self.assertFalse(worker_info["include_in_workspace_chats"])
        rd_info = cls.classifyChat(c_rd)
        self.assertTrue(rd_info["eligible_for_hcip_details"])

    def test_summarizeCatalog(self) -> None:
        """Verify summarizeCatalog aggregation and AST class/method bounds."""
        cls = catalog.ArchetypeClassifier
        chats = [
            self._makeChat("c_dud", "x", ""),
            self._makeChat(
                "c_wrk",
                "[MED]\n\n### MULTI-TRANSCRIPT BATCH PACK FOR ROLLUP SYNTHESIS",
                "Synthesized multi-transcript batch output across worker pack.",
                att_name="transcripts_pack_01.txt",
            ),
            self._makeChat(
                "c_spr",
                "Stage-0 Discovery Seed for Sprint CLEAN-QS",
                "Ready.",
            ),
            self._makeChat(
                "c_ws",
                "Review AGENTS.md and mxy.qs package architecture in MetaClaw.",
                "Reviewed modular boundaries across mxy.qs.",
            ),
            self._makeChat(
                "c_oth",
                "Recommend scenic waterfall day hikes in southern Oregon near Ashland.",
                "Mill Creek Falls and Barr Creek Falls offer shaded river trails near Prospect.",
            ),
        ]
        summary = cls.summarizeCatalog(chats)
        self.assertEqual(summary["total_chats"], 5)
        for arch in cls.VALID_ARCHETYPES:
            self.assertEqual(summary["counts"][arch], 1, summary["counts"])
        alias_sum = cls.summarize_catalog(chats)
        self.assertEqual(alias_sum["by_archetype"], summary["by_archetype"])

        src_text = Path(inspect.getsourcefile(cls) or "").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(src_text)
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 550, node.name
                )
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.end_lineno:
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 65, node.name
                )


if __name__ == "__main__":
    unittest.main()
