#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.catalog.ChatSearcher."""

import ast
import inspect
from pathlib import Path
import sys
import tempfile
from typing import Any
import unittest
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import takeout  # noqa: E402  # Attachment
from mxy.qs.takeout.gemini import catalog  # noqa: E402  # ChatSearcher, HeaderCache
from mxy.qs.takeout.gemini import digest  # noqa: E402  # TranscriptExporter
from mxy.qs.takeout.gemini import model  # noqa: E402  # Chat, ChatMerger, Prompt, Response, Turn
from mxy.qs.takeout.gemini import store  # noqa: E402  # ChatMirrorStore, IntermediaryStore


class TestChatSearcher(unittest.TestCase):
    """Verify 1-based transcript/mirror regex search, 5-file sidecars, and formats."""

    @staticmethod
    def _seedSearchWorkspace(tmp_dir: str) -> Any:
        """Seed transcript, mirror fallback, thought, and 5-file sidecar fixtures."""
        root = Path(tmp_dir).resolve() / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, environ={})
        mirror = store.ChatMirrorStore(paths=paths, account="wade")
        mirror.archiveChat(
            {
                "chat_id": "a1b2c3d4e5f60001",
                "account": "wade",
                "title": "Agrivoltaic Busway Audit",
                "turns": [
                    {
                        "turn_index": 1,
                        "date_ymd": "2026-11-28",
                        "timestamp_iso": "2026-11-28T15:00:00Z",
                        "timestamp_epoch": 1795878000.0,
                        "prompt_markdown": "[HIGH]\nCheck [WMC-KV] retention for Wade Holst.",
                        "thinking_markdown": "- Hidden thought ZETA_THINK_99",
                        "response_markdown": "Busway drop holds with Paige Holst.",
                    }
                ],
            },
            sync_intermediary=True,
        )
        c1 = mirror.loadMirroredChat("a1b2c3d4e5f60001")
        assert c1 is not None
        digest.TranscriptExporter.export_chat(c1, paths)
        a_dir = paths.chatAnalysisDir("a1b2c3d4e5f60001")
        (a_dir / "summary.md").write_text(
            "# 5-Min Brief\n- **project_version:** 12\nSUMMARY_BEACON_42\n",
            encoding="utf-8",
        )
        (a_dir / "analysis.md").write_text(
            "# Forensic Analysis\n- **layer_a_epoch:** 2\n## 1. Ledger\nANALYSIS_BEACON_55\n",
            encoding="utf-8",
        )
        (a_dir / "details.md").write_text(
            "# Details\n\nDETAILS_UNVER_70\n", encoding="utf-8"
        )
        (a_dir / "details_v12.md").write_text(
            "# Details v12\n\nDETAILS_BEACON_77\n", encoding="utf-8"
        )

        mirror.archiveChat(
            {
                "chat_id": "f9e8d7c6b5a40002",
                "account": "wade",
                "title": "Mirror Fallback Chat",
                "turns": [
                    {
                        "turn_index": 1,
                        "date_ymd": "2026-11-30",
                        "timestamp_iso": "2026-11-30T12:00:00Z",
                        "timestamp_epoch": 1796040000.0,
                        "prompt_markdown": "Line 1\nFallback MIRROR_NEEDLE_88 here.",
                        "response_markdown": "Mirror reply.",
                    }
                ],
            },
            sync_intermediary=False,
        )
        p_dir = paths.chatAnalysisDir("f9e8d7c6b5a40002")
        p_dir.mkdir(parents=True, exist_ok=True)
        (p_dir / "summary_part_01_of_02.md").write_text(
            "# Summary Part 1\nLine 2\nSUM_PART_BEACON_11\n", encoding="utf-8"
        )
        (p_dir / "analysis_part_02_of_02.md").write_text(
            "# Analysis Part 2\nLine 2\nLine 3\nLine 4\nANA_PART_BEACON_22\n",
            encoding="utf-8",
        )
        return paths

    def test_compileQuery(self) -> None:
        """Validate empty-pattern guard and centered snippet truncation."""
        cs = catalog.ChatSearcher
        with self.assertRaises(ValueError):
            cs.compileQuery("")
        rx = cs.compileQuery("needle", ignore_case=True)
        long_ln = ("prefix " * 10) + "NEEDLE_TOKEN" + (" suffix" * 10)
        m_obj = rx.search(long_ln)
        assert m_obj is not None
        snip = cs.extractSnippet(long_ln, m_obj, max_chars=36)
        self.assertLessEqual(len(snip), 36)
        self.assertTrue("NEEDLE" in snip, snip)

    def test_search(self) -> None:
        """Verify 1-based transcript/mirror line numbers and grep/compact."""
        cs = catalog.ChatSearcher
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedSearchWorkspace(tmp)
            res = cs.search(paths, r"\[wmc-kv\]", ignore_case=True)
            self.assertEqual(res["match_count"], 1)
            hit = res["matches"][0]
            self.assertEqual(hit["role"], "user")
            grep_txt = cs.formatGrepLines(res)
            self.assertTrue(
                grep_txt.startswith(f"{hit['path']}:{hit['line']}: "),
                grep_txt[ : 120],
            )
            comp_txt = cs.formatCompactLines(res)
            for ln in comp_txt.splitlines():
                self.assertLessEqual(len(ln), 80, ln)

            fb = cs.search(paths, "MIRROR_NEEDLE_88", chat_ids=["b5a40002"])
            self.assertEqual(fb["match_count"], 1)
            self.assertEqual(fb["matches"][0]["line"], 2)

    def test_matchesChat(self) -> None:
        """Match warm header fields and raw files without hydrating Chat."""
        cs = catalog.ChatSearcher
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedSearchWorkspace(tmp)
            att = takeout.Attachment(
                href="spec-0011223344556677.pdf", display_name="breaker_curve.pdf"
            )
            t_raw = model.Turn(
                chat_id="1234567890abcdef",
                timestamp_iso="2026-12-01T10:00:00Z",
                timestamp_utc="2026-12-01T10:00:00Z",
                timestamp_epoch=1796119200.0,
                date_ymd="2026-12-01",
                prompt=model.Prompt("Inspect RAW_JSON_TOKEN_77", attachments=[att]),
                response=model.Response("Done.", emitted_files=["qs/lib/Demo.py"]),
                turn_index=1,
            )
            store.IntermediaryStore(paths, "wade").upsertChats(
                [model.Chat("1234567890abcdef", account="wade", turns=[t_raw])]
            )
            hdrs = {
                h["chat_id"]: h
                for h in catalog.HeaderCache.loadHeaders(paths, ["wade"])
            }
            hdr_t = {**hdrs["a1b2c3d4e5f60001"], "sprint_id": "BRIDGE-HARDEN"}
            hdr_j = hdrs["1234567890abcdef"]
            with (
                mock.patch.object(
                    catalog.HeaderCache,
                    "hydrateChat",
                    side_effect=AssertionError("hydrateChat forbidden"),
                ),
                mock.patch.object(
                    model.ChatMerger,
                    "dedupTurns",
                    side_effect=AssertionError("dedupTurns forbidden"),
                ),
            ):
                self.assertTrue(cs.matchesChat(paths, hdr_t, cs.compileQuery("e5f60001")))
                self.assertTrue(cs.matchesChat(paths, hdr_t, cs.compileQuery("BRIDGE-HARDEN")))
                self.assertTrue(cs.matchesChat(paths, hdr_t, cs.compileQuery("ZETA_THINK_99")))
                self.assertTrue(cs.matchesChat(paths, hdr_j, cs.compileQuery("qs/lib/Demo.py")))
                self.assertTrue(cs.matchesChat(paths, hdr_j, cs.compileQuery("RAW_JSON_TOKEN_77")))
                self.assertTrue(cs.matchesChat(paths, hdr_j, cs.compileQuery("breaker_curve.pdf")))
                self.assertFalse(cs.matchesChat(paths, hdr_j, cs.compileQuery("^capture_source$")))
                self.assertFalse(cs.matchesChat(paths, hdr_j, cs.compileQuery("NEVER_PRESENT_999")))

    def test_scanSidecars(self) -> None:
        """Verify summary.md, analysis.md, part fallbacks, and 1-based lines."""
        cs = catalog.ChatSearcher
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedSearchWorkspace(tmp)
            self.assertEqual(cs.search(paths, "ZETA_THINK_99")["match_count"], 0)
            self.assertEqual(
                cs.search(paths, "ZETA_THINK_99", include_thoughts=True)["match_count"], 1
            )

            sum_res = cs.search(paths, "SUMMARY_BEACON_42", include_summaries=True)
            self.assertEqual(sum_res["match_count"], 1)
            self.assertEqual(sum_res["matches"][0]["line"], 3)
            self.assertEqual(sum_res["matches"][0]["role"], "summary")
            self.assertTrue(
                sum_res["matches"][0]["path"].endswith("/summary.md"),
                sum_res["matches"][0]["path"],
            )

            ana_res = cs.search(paths, "ANALYSIS_BEACON_55", include_summaries=True)
            self.assertEqual(ana_res["match_count"], 1)
            self.assertEqual(ana_res["matches"][0]["line"], 4)
            self.assertEqual(ana_res["matches"][0]["role"], "analysis")
            self.assertTrue(
                ana_res["matches"][0]["path"].endswith("/analysis.md"),
                ana_res["matches"][0]["path"],
            )

            sp_res = cs.search(paths, "SUM_PART_BEACON_11", include_summaries=True)
            self.assertEqual(sp_res["match_count"], 1)
            self.assertEqual(sp_res["matches"][0]["line"], 3)
            self.assertTrue(
                sp_res["matches"][0]["path"].endswith("/summary_part_01_of_02.md")
            )

            ap_res = cs.search(paths, "ANA_PART_BEACON_22", include_summaries=True)
            self.assertEqual(ap_res["match_count"], 1)
            self.assertEqual(ap_res["matches"][0]["line"], 5)
            self.assertTrue(
                ap_res["matches"][0]["path"].endswith("/analysis_part_02_of_02.md")
            )

            self.assertEqual(
                cs.search(paths, "DETAILS_UNVER_70", include_details=True)["match_count"], 1
            )
            self.assertEqual(
                cs.search(paths, "DETAILS_BEACON_77", include_details=True)["match_count"], 1
            )

        src_text = Path(inspect.getsourcefile(cs) or "").read_text(encoding="utf-8")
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
