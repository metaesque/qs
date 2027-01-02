#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.corpus.HcipRubricPacker."""

import importlib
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
from mxy.qs.takeout.gemini import corpus, model  # noqa: E402  # HcipRubricPacker, Chat, Prompt, Response, Turn


class TestHcipRubricPacker(unittest.TestCase):
    """Verify full synthesis rubric packs, conversation.md, and 5-file sync."""

    @staticmethod
    def _makeWorkspace(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths with seeded prompt and schema snippets."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        p_dir = root / "config" / "prompts"
        s_dir = p_dir / "snippets"
        s_dir.mkdir(parents=True, exist_ok=True)
        (p_dir / "corpus_chat_summary_turn1_v11.md").write_text(
            "Turn-1 Layer-A Master Rubric Body\n", encoding="utf-8"
        )
        (p_dir / "corpus_chat_details_turn2_v11.md").write_text(
            "Turn-2 Layer-B Master Rubric Body\n", encoding="utf-8"
        )
        for idx, rel in enumerate(corpus.HcipRubricPacker.SNIPPET_RELS, start=1):
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(f"Schema Snippet {idx}: {dst.name}\n", encoding="utf-8")
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _makeChat(cid: str = "hcip01") -> Any:
        """Build a 2-turn HCIP Chat containing stamps, packs, and Mode-B blocks."""
        f5 = "\x60" * 5
        f3 = "\x60" * 3
        p1 = (
            "[HIGH]\n"
            "Evaluate the 800 VDC microgrid feeder topology.\n"
            "[READ]\nhcip/docs/AGENTS.md\n[/READ]\n"
            "[WMC-FILE-PAD id=F1 file=pack.txt: 1=aabbcc]\n"
            "# METACLAW MULTI-FILE PACK\n"
            "Attached boilerplate that must not leak into conversation.md\n"
        )
        r1 = (
            "The 800 VDC ring busway supports 2.5 MW per hall.\n\n"
            f"{f3}text\nBusway loss = 1.2%\n{f3}\n\n"
            f"{f5}text\n[FILE:hcip/data/spec.md]\nraw\n[/FILE:hcip/data/spec.md]\n{f5}\n"
            "[KV-ACK: T1#1=aabbcc]\n"
        )
        t1 = model.Turn(
            chat_id=cid,
            timestamp_iso="2026-12-20T10:00:00Z",
            timestamp_utc="2026-12-20T10:00:00Z",
            timestamp_epoch=1797760800.0,
            date_ymd="2026-12-20",
            prompt=model.Prompt(p1),
            response=model.Response(r1),
            turn_index=1,
        )
        return model.Chat(
            chat_id=cid,
            account="wade",
            title="hcip: 800 VDC Microgrid Busway",
            turns=[t1],
        )

    def test_rubricPaths(self) -> None:
        """Resolve Layer-A and Layer-B rubric bundle files under bundlesDir."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makeWorkspace(tmp)
            rp = corpus.HcipRubricPacker.rubricPaths(paths)
            self.assertEqual(rp["layer_a"].name, "hcip_chat_rubric_layer_a.md")
            self.assertEqual(rp["layer_b"].name, "hcip_chat_rubric_layer_b.md")

    def test_buildRubricText(self) -> None:
        """Assemble non-truncated Layer-A and Layer-B rubric Markdown."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makeWorkspace(tmp)
            la_txt, la_srcs = corpus.HcipRubricPacker.buildRubricText(
                paths.projects_root, "layer_a", fallback_root=None
            )
            self.assertEqual(len(la_srcs), 9)
            self.assertTrue("Turn-1 Layer-A Master Rubric Body" in la_txt)
            self.assertTrue("schema_records_jsonl_9kind.md" in la_txt)
            self.assertFalse("\x60" in la_txt)

            lb_txt, lb_srcs = corpus.HcipRubricPacker.buildRubricText(
                paths.projects_root, "layer_b", fallback_root=None
            )
            self.assertEqual(len(lb_srcs), 9)
            self.assertTrue("Turn-2 Layer-B Master Rubric Body" in lb_txt)
            self.assertTrue("corpus_layer_b_h1_meta.md" in lb_txt)

            with self.assertRaises(ValueError):
                corpus.HcipRubricPacker.buildRubricText(
                    paths.projects_root, "invalid_layer"
                )

    def test_compileRubrics(self) -> None:
        """Write Layer-A and Layer-B rubric bundles and honor dry_run."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makeWorkspace(tmp)
            dry = corpus.HcipRubricPacker.compileRubrics(
                paths, dry_run=True, fallback_root=None
            )
            self.assertTrue(dry["dry_run"])
            rp = corpus.HcipRubricPacker.rubricPaths(paths)
            self.assertFalse(rp["layer_a"].exists())

            live = corpus.HcipRubricPacker.compileRubrics(
                paths, dry_run=False, fallback_root=None
            )
            self.assertTrue(rp["layer_a"].is_file())
            self.assertTrue(rp["layer_b"].is_file())
            self.assertGreater(live["layer_a_bytes"], 200)
            self.assertGreater(live["layer_b_bytes"], 200)

    def test_cleanPromptMd(self) -> None:
        """Strip gear tags, READ blocks, and attached multi-file packs."""
        chat = self._makeChat()
        cleaned = corpus.HcipRubricPacker.cleanPromptMd(
            chat.turns[0].prompt.markdown
        )
        self.assertEqual(cleaned, "Evaluate the 800 VDC microgrid feeder topology.")

    def test_cleanResponseMd(self) -> None:
        """Preserve prose and illustrative blocks while stripping Mode-B writes."""
        chat = self._makeChat()
        cleaned = corpus.HcipRubricPacker.cleanResponseMd(
            chat.turns[0].response.markdown
        )
        self.assertTrue("800 VDC ring busway supports 2.5 MW" in cleaned)
        self.assertTrue("Busway loss = 1.2%" in cleaned)
        self.assertFalse("[FILE:" in cleaned)
        self.assertFalse("KV-ACK" in cleaned)

    def test_renderConversation(self) -> None:
        """Render non-truncated conversation.md with Turn headings and prose."""
        chat = self._makeChat("chat_conv_01")
        doc = corpus.HcipRubricPacker.renderConversation(chat)
        self.assertTrue("# hcip: 800 VDC Microgrid Busway" in doc)
        self.assertTrue("## Turn 1" in doc)
        self.assertTrue("Evaluate the 800 VDC microgrid feeder topology." in doc)
        self.assertFalse("METACLAW MULTI-FILE PACK" in doc)
        self.assertFalse("[FILE:" in doc)

    def test_ensureConversation(self) -> None:
        """Write missing conversation.md to both analysis and HCIP folders."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makeWorkspace(tmp)
            chat = self._makeChat("chat_conv_02")
            dest = paths.dataDir() / "hcip_chats" / "20261220-busway-chatconv"
            res = corpus.HcipRubricPacker.ensureConversation(
                chat, paths, dest_dir=dest
            )
            self.assertTrue(res["written"])
            self.assertTrue((dest / "conversation.md").is_file())
            self.assertTrue(
                (paths.chatAnalysisDir("chat_conv_02") / "conversation.md").is_file()
            )
            res2 = corpus.HcipRubricPacker.ensureConversation(
                chat, paths, dest_dir=dest
            )
            self.assertFalse(res2["written"])

    def test_syncFiveFiles(self) -> None:
        """Promote legacy Layer-A summary and sync all 5 files + item_meta.json."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makeWorkspace(tmp)
            cid = "aabbccddeeff0011"
            ana = paths.chatAnalysisDir(cid)
            dst = paths.dataDir() / "hcip_chats" / "20261220-venlo-aabbccdd"
            ana.mkdir(parents=True, exist_ok=True)
            dst.mkdir(parents=True, exist_ok=True)

            (dst / "transcript.md").write_text("# Transcript\n", encoding="utf-8")
            (dst / "conversation.md").write_text("# Conversation\n", encoding="utf-8")
            (ana / "summary.md").write_text(
                "# Layer A\n[RECORDS_JSONL]\n{\"kind\":\"MEM\"}\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            (ana / "details.md").write_text("# Details v12\n", encoding="utf-8")
            (dst / "item_meta.json").write_text(
                json.dumps(
                    {
                        "chat_id": cid,
                        "five_files": {},
                        "missing_files": ["analysis.md", "summary.md", "details.md"],
                        "five_file_complete": False,
                    }
                ),
                encoding="utf-8",
            )

            r1 = corpus.HcipRubricPacker.syncFiveFiles(paths, cid, dest_dir=dst)
            self.assertEqual(r1["missing_files"], ["summary.md"])
            self.assertFalse(r1["five_file_complete"])
            self.assertTrue((dst / "analysis.md").is_file())
            self.assertTrue((dst / "details.md").is_file())
            self.assertTrue((ana / "transcript.md").is_file())
            self.assertTrue((ana / "conversation.md").is_file())

            (ana / "summary.md").write_text("# Layer-B1 Brief\n", encoding="utf-8")
            r2 = corpus.HcipRubricPacker.syncFiveFiles(paths, cid, dest_dir=dst)
            self.assertTrue(r2["five_file_complete"])
            meta = json.loads((dst / "item_meta.json").read_text(encoding="utf-8"))
            self.assertTrue(meta["five_file_complete"])
            self.assertEqual(meta["missing_files"], [])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps HcipRubricPacker cleanly."""
        importlib.import_module("mxy.qs.takeout.gemini.corpus.HcipRubricPacker")
        self.assertTrue(isinstance(corpus.HcipRubricPacker, type))


if __name__ == "__main__":
    unittest.main()
