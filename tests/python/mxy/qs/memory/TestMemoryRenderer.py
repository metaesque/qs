#!/usr/bin/env python3
"""Unit tests for mxy.qs.memory.MemoryRenderer."""

import argparse
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402
from mxy.qs import memory  # noqa: E402


class TestMemoryRenderer(unittest.TestCase):
    """Verify MemoryRenderer 5-file scanning, extraction, and Markdown output."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char diagnostic string for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[:120]!r})"

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths inside a resolved temporary directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    def test_cleanText(self) -> None:
        """Verify cleanText strips backticks, dashes, and normalizes names."""
        mid_name = "Wade " + "Martin " + "Holst"
        cleaned = memory.MemoryRenderer.cleanText(
            f"{mid_name} and Paige Fletcher use \x60Meta(X)\x60\u2014cleanly."
        )
        self.assertTrue("\x60" not in cleaned, self._diag(cleaned, "\x60", False))
        self.assertTrue("\u2014" not in cleaned, self._diag(cleaned, "\u2014", False))
        self.assertTrue("Wade Holst" in cleaned, self._diag(cleaned, "Wade Holst"))
        self.assertTrue("Paige Holst" in cleaned, self._diag(cleaned, "Paige Holst"))

    def test_extractSummary(self) -> None:
        """Extract MEM and STORY from 9-Kind RECORDS_JSONL and count rejects."""
        md = (
            "### [RECORDS_JSONL]\n"
            '{"kind":"FACT","fact":"ignored fact"}\n'
            '{"kind":"QUOTE","quote":"ignored quote"}\n'
            '{"kind":"PERSON","slug":"p1"}\n'
            '{"kind":"DEPENDENCY","slug":"d1"}\n'
            '{"kind":"QA","question":"q"}\n'
            '{"kind":"ISSUE","slug":"i1"}\n'
            '{"kind":"TICKLER","slug":"t1"}\n'
            '{"kind":"MEM","scope":"user","category":"notation","slug":"m1","summary":"Valid fact."}\n'
            '{"story_slug":"s_arc","summary":"Inferred story kind.","source":"Turn 2"}\n'
            '{"kind":"MEM","scope":"user","category":"biography","slug":"bad","summary":"DO-NOT-INGEST x"}\n'
            "### [/RECORDS_JSONL]\n"
        )
        recs, rej = memory.MemoryRenderer.extractSummary(
            md, default_source_ref="@chat:c1", default_recorded_at="2026-12-06"
        )
        self.assertEqual(len(recs), 2)
        self.assertEqual(rej, 1)
        self.assertEqual([r["slug"] for r in recs], ["m1", "s_arc"])
        self.assertEqual(recs[1]["kind"], "STORY")

    def test_scanSummaries(self) -> None:
        """Scan analysis.md and parts first across QS/AudioX with legacy fallback."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            qs_5f = paths.chatAnalysisDir("a_chat_5f")
            qs_5f.mkdir(parents=True, exist_ok=True)
            (qs_5f / "analysis.md").write_text(
                "[RECORDS_JSONL]\n"
                '{"kind":"MEM","scope":"workspace","category":"architecture","slug":"r1","summary":"Rule one."}\n'
                "[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            (qs_5f / "summary.md").write_text("# Zero-JSONL Brief\n", encoding="utf-8")

            qs_part = paths.chatAnalysisDir("b_chat_parts")
            qs_part.mkdir(parents=True, exist_ok=True)
            (qs_part / "analysis_part_01_of_02.md").write_text(
                "[RECORDS_JSONL]\n"
                '{"kind":"MEM","scope":"workspace","category":"architecture","slug":"r_part","summary":"Part rule."}\n'
                "[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            (qs_part / "summary.md").write_text("# Layer-B1 Brief\n", encoding="utf-8")

            qs_leg = paths.chatAnalysisDir("c_chat_legacy")
            qs_leg.mkdir(parents=True, exist_ok=True)
            (qs_leg / "summary.md").write_text(
                "[RECORDS_JSONL]\n"
                '{"kind":"MEM","scope":"user","category":"preference","slug":"r2","summary":"Legacy rule."}\n'
                "[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )

            ax_leg = paths.projects_root / "audio" / "data" / "a_leg"
            ax_leg.mkdir(parents=True, exist_ok=True)
            (ax_leg / "summary.md").write_text(
                "[RECORDS_JSONL]\n"
                '{"kind":"MEM","scope":"user","category":"notation","slug":"ax_l","summary":"Legacy audiox."}\n'
                "[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )

            ax_5f = paths.projects_root / "audio" / "data" / "z_5f"
            ax_5f.mkdir(parents=True, exist_ok=True)
            (ax_5f / "analysis.md").write_text(
                "[RECORDS_JSONL]\n"
                '{"kind":"STORY","scope":"user","category":"biography","story_slug":"st1","summary":"Telling one."}\n'
                "[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            (ax_5f / "summary.md").write_text("# 5-Min Brief\n", encoding="utf-8")

            skip_ana = (
                paths.projects_root
                / "audio"
                / "data"
                / "_legacy_archive"
                / "old"
                / "analysis.md"
            )
            skip_ana.parent.mkdir(parents=True, exist_ok=True)
            skip_ana.write_text(
                "[RECORDS_JSONL]\n"
                '{"kind":"MEM","scope":"user","category":"notation","slug":"old","summary":"Skip."}\n'
                "[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )

            res = memory.MemoryRenderer.scanSummaries(paths)
            self.assertEqual(res["scanned_files"], 5)
            self.assertEqual(res["extracted_count"], 5)
            self.assertEqual(
                [r["slug"] for r in res["extracted_records"]],
                ["r1", "r_part", "r2", "ax_l", "st1"],
            )

    def test_renderMemoryMd(self) -> None:
        """Verify renderMemoryMd and renderStoriesMd emit zero-backtick indexes."""
        rows = [
            {
                "kind": "MEM",
                "scope": "workspace",
                "category": "architecture",
                "slug": "old_law",
                "summary": "Old \x60rule\x60",
                "details": "",
                "source_ref": "c1",
                "recorded_at": "2026-12-01",
                "supersedes": "",
                "archived": False,
            },
            {
                "kind": "MEM",
                "scope": "workspace",
                "category": "architecture",
                "slug": "new_law",
                "summary": "New clean law",
                "details": "Strict.",
                "source_ref": "c2",
                "recorded_at": "2026-12-02",
                "supersedes": "old_law",
                "archived": False,
            },
            {
                "kind": "STORY",
                "scope": "user",
                "category": "biography",
                "slug": "kodiak_camp",
                "story_slug": "kodiak_camp",
                "summary": "10x14 canvas tent setup.",
                "details": "24V solar.",
                "source_ref": "c3",
                "recorded_at": "2026-08-15",
                "archived": False,
            },
        ]
        mem_md = memory.MemoryRenderer.renderMemoryMd(rows)
        stories_md = memory.MemoryRenderer.renderStoriesMd(rows)
        self.assertTrue("\x60" not in mem_md, self._diag(mem_md, "\x60", False))
        self.assertTrue("new_law" in mem_md, self._diag(mem_md, "new_law"))
        self.assertTrue(
            "## Superseded Memories" in mem_md,
            self._diag(mem_md, "## Superseded Memories"),
        )
        self.assertTrue(
            "kodiak_camp" in stories_md, self._diag(stories_md, "kodiak_camp")
        )
        self.assertTrue("\x60" not in stories_md, self._diag(stories_md, "\x60", False))

    def test_renderMemoryMd_taint(self) -> None:
        """Exclude SENSITIVE and [X] tainted memories unless max_tier='all'."""
        rows = [
            {
                "kind": "MEM",
                "scope": "user",
                "category": "preference",
                "slug": "clean_pref",
                "summary": "Prefers tea over coffee.",
                "details": "",
                "source_ref": "c1",
                "recorded_at": "2026-12-01",
                "supersedes": "",
                "archived": False,
                "privacy_tier": "personal",
            },
            {
                "kind": "MEM",
                "scope": "user",
                "category": "biography",
                "slug": "explicit_note",
                "summary": "[X] Candid private reflection",
                "details": "",
                "source_ref": "c2",
                "recorded_at": "2026-12-02",
                "supersedes": "",
                "archived": False,
                "privacy_tier": "private",
            },
            {
                "kind": "STORY",
                "scope": "user",
                "category": "biography",
                "slug": "sens_story",
                "story_slug": "sens_story",
                "summary": "Root-only story.",
                "details": "",
                "source_ref": "c3",
                "recorded_at": "2026-12-03",
                "archived": False,
                "privacy_tier": "sensitive",
            },
        ]
        mem_md = memory.MemoryRenderer.renderMemoryMd(rows)
        self.assertTrue("clean_pref" in mem_md, self._diag(mem_md, "clean_pref"))
        self.assertFalse("explicit_note" in mem_md, self._diag(mem_md, "explicit_note", False))

        mem_all = memory.MemoryRenderer.renderMemoryMd(rows, max_tier="all")
        self.assertTrue("explicit_note" in mem_all, self._diag(mem_all, "explicit_note"))

        st_md = memory.MemoryRenderer.renderStoriesMd(rows)
        self.assertFalse("sens_story" in st_md, self._diag(st_md, "sens_story", False))
        st_all = memory.MemoryRenderer.renderStoriesMd(rows, max_tier="all")
        self.assertTrue("sens_story" in st_all, self._diag(st_all, "sens_story"))

    def test_runStoreCli(self) -> None:
        """Verify buildStoreParser and runStoreCli execute add and query."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="cmd")
            memory.MemoryRenderer.buildStoreParser(sub, memory.MemoryStore)
            self.assertTrue("\x60" not in parser.format_help())
            ns_add = parser.parse_args(
                ["memory", "--add", "Clean note", "--slug", "clean_n"]
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = memory.MemoryRenderer.runStoreCli(
                    memory.MemoryStore, paths, ns_add
                )
            self.assertEqual(rc, 0)
            out_txt = buf.getvalue()
            self.assertTrue("[MEMORY ADD]" in out_txt, self._diag(out_txt, "[MEMORY ADD]"))


if __name__ == "__main__":
    unittest.main()
