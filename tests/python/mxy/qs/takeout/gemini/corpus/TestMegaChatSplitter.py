#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.corpus.MegaChatSplitter."""

import ast
import inspect
from pathlib import Path
import sys
import tempfile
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
from mxy.qs.takeout import gemini  # noqa: E402  # CorpusBatchManifestBuilder
from mxy.qs.takeout.gemini import corpus  # noqa: E402  # ManifestBuilder, MegaChatSplitter


class TestMegaChatSplitter(unittest.TestCase):
    """Verify <=200 KB entry caps, whole-line splitting, and 2-pass fusion."""

    def test_splitParts(self) -> None:
        """Split transcripts on turn boundaries and fall back to whole lines."""
        ms = corpus.MegaChatSplitter
        self.assertTrue((PROJECT_ROOT / "lib" / "python").is_dir())
        self.assertTrue(
            issubclass(
                gemini.CorpusBatchManifestBuilder, corpus.ManifestBuilder
            )
        )
        turn_blob = "Engineering row with UTF-8 \u03a9 check.\n" * 1200
        doc = ms.TURN_SEP.join(
            ["# Header"] + [f"## Turn #{i}\n\n{turn_blob}" for i in range(1, 6)]
        )
        parts = ms.splitParts(doc, "Context note.")
        self.assertGreaterEqual(len(parts), 2)
        for part in parts:
            self.assertLessEqual(
                len(part.encode("utf-8")), ms.MAX_PART_CHUNK_BYTES
            )
            self.assertTrue("Context note." in part)

        no_delim = "\n".join(
            f"{i :05d} Busbar thermal rise check row." for i in range(6000)
        )
        line_parts = ms.splitParts(no_delim)
        self.assertGreaterEqual(len(line_parts), 2)
        for part in line_parts:
            self.assertLessEqual(
                len(part.encode("utf-8")), ms.MAX_PART_CHUNK_BYTES
            )

    def test_expandSession(self) -> None:
        """Emit Pass-1 analysis_part_* files and accept legacy summary_part_*."""
        ms = corpus.MegaChatSplitter
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = qs.Paths(projectsRoot=root, environ={})
            cid = "mega_c01"
            a_dir = paths.chatAnalysisDir(cid)
            a_dir.mkdir(parents=True, exist_ok=True)

            blob = "Detailed engineering derivation row. " * 1800
            sections = ["# Transcript"] + [
                f"## Turn #{i}\n\n{blob}" for i in range(1, 6)
            ]
            (a_dir / "transcript.md").write_text(
                ms.TURN_SEP.join(sections) + "\n", encoding="utf-8"
            )
            (a_dir / "context.md").write_text(
                "Operator context.\n", encoding="utf-8"
            )

            sess = {
                "chat_ids": [cid],
                "session_mode": "solo_2_turn",
                "turn_1": {
                    "expected_outputs": [f"qs/data/analysis/{cid}/analysis.md"]
                },
                "turn_2": None,
            }
            norm1, seg1 = ms.expandSession(paths, sess)
            self.assertEqual(norm1, [])
            self.assertGreaterEqual(len(seg1), 2)

            for idx, (p_sess, _p_chunk, p_bytes) in enumerate(seg1, start=1):
                self.assertLessEqual(p_bytes, ms.MAX_SINGLE_ENTRY_BYTES - 256)
                b_spec = ms.buildPartBatch(idx, p_sess, "qs/data/bundles/w01.md")
                self.assertTrue("analysis_part_" in b_spec["expected_files"][0])
                self.assertLessEqual(len(b_spec["prompt"]), 800)
                self.assertTrue("\x60" not in b_spec["prompt"])
                (root / b_spec["expected_files"][0]).write_text(
                    "# Part Analysis\n" + ("Fact line.\n" * 60), encoding="utf-8"
                )

            norm2, seg2 = ms.expandSession(
                paths, sess, max_single_bytes=16 * 1024
            )
            self.assertEqual(seg2, [])
            self.assertEqual(len(norm2), 1)
            self.assertTrue("BEGIN CHAT_PART_SUMMARIES" in norm2[0][1])
            self.assertLessEqual(norm2[0][2], 16 * 1024)

            # Verify fresh legacy summary_part_XX_of_YY.md fallback
            for p_file in a_dir.glob("analysis_part_*.md"):
                leg_name = p_file.name.replace("analysis_part_", "summary_part_")
                p_file.rename(a_dir / leg_name)
            norm_leg, seg_leg = ms.expandSession(paths, sess)
            self.assertEqual(seg_leg, [])
            self.assertEqual(len(norm_leg), 1)
            self.assertTrue("summary_part_01_of_" in norm_leg[0][1])

    def test_expandAudioxItem(self) -> None:
        """Split >200 KB AudioX transcripts into analysis_part_* and fuse."""
        ms = corpus.MegaChatSplitter
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            ax_root = root / "hcip" / "data" / "audio"
            item_dir = ax_root / "meetings" / "20261110-call"
            item_dir.mkdir(parents=True, exist_ok=True)
            big_t = "\n".join(
                f"[00:05] **Speaker:** Verbatim line #{i} covering 800 VDC busway."
                for i in range(4200)
            )
            (item_dir / "transcript.md").write_text(
                big_t + "\n", encoding="utf-8"
            )
            item = {
                "collection": "meetings",
                "item_name": "20261110-call",
                "expected_outputs": ["meetings/20261110-call/analysis.md"],
            }
            norm1, seg1 = ms.expandAudioxItem(root, ax_root, item)
            self.assertEqual(norm1, [])
            self.assertGreaterEqual(len(seg1), 2)
            for idx, (p_item, _chunk, p_bytes) in enumerate(seg1, start=1):
                self.assertLessEqual(p_bytes, ms.MAX_SINGLE_ENTRY_BYTES - 256)
                spec = ms.buildAudioxBatch(
                    idx, p_item, "hcip/data/audio/w01.md"
                )
                self.assertTrue("analysis_part_" in spec["expected_files"][0])
                self.assertLessEqual(len(spec["id"]), 24)
                self.assertLessEqual(len(spec["prompt"]), 800)
                self.assertTrue("\x60" not in spec["prompt"])
                (root / spec["expected_files"][0]).write_text(
                    "# AudioX Part\n" + ("Point. " * 40) + "\n",
                    encoding="utf-8",
                )
            norm2, seg2 = ms.expandAudioxItem(root, ax_root, item)
            self.assertEqual(seg2, [])
            self.assertEqual(len(norm2), 1)
            self.assertTrue("BEGIN ITEM_PART_SUMMARIES" in norm2[0][1])

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify MegaChatSplitter honors AST <=650L class and <=65L methods."""
        src = Path(
            inspect.getsourcefile(corpus.MegaChatSplitter) or ""
        ).read_text(encoding="utf-8")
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
