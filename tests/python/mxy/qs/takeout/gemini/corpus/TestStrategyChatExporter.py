#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.corpus.StrategyChatExporter."""

#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.corpus.StrategyChatExporter."""

import argparse
import ast
import contextlib
import inspect
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Any, Optional, Sequence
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
from mxy.qs import takeout  # noqa: E402  # Attachment
from mxy.qs.takeout.gemini import corpus, digest, model, store  # noqa: E402  # StrategyChatExporter, TranscriptExporter, Chat, Prompt, Response, Turn, IntermediaryStore


class TestStrategyChatExporter(unittest.TestCase):
    """Verify HCIP strategy-chat filtering, 5-file folders, and Output receipts."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[ : 120]!r})"

    @staticmethod
    def _makeChat(
        cid: str,
        title: str,
        p_md: str,
        r_md: str,
        ymd: str = "2026-12-08",
        sprint_id: Optional[str] = None,
        atts: Optional[Sequence[Any]] = None,
    ) -> Any:
        """Construct a deterministic 1-turn Chat fixture."""
        turn = model.Turn(
            chat_id=cid,
            timestamp_iso=f"{ymd}T15:00:00Z",
            timestamp_utc=f"{ymd}T15:00:00Z",
            timestamp_epoch=1796742000.0,
            date_ymd=ymd,
            prompt=model.Prompt(p_md, attachments=atts),
            response=model.Response(r_md),
            turn_index=1,
        )
        return model.Chat(
            chat_id=cid,
            account="wade",
            title=title,
            sprint_id=sprint_id,
            turns=[turn],
        )

    def test_stripBoilerplate(self) -> None:
        """Strip attached packs and READ/PROBE blocks and build dated slugs."""
        exp = corpus.StrategyChatExporter
        f3 = "\x60" * 3
        raw_prompt = (
            "Evaluate waterfall trail options.\n"
            f"{f3}text\nhcip_llm_v12.md\n{f3}\n"
            "[READ]\nhcip/docs/AGENTS.md\n[/READ]\n"
            "[WMC-FILE-PAD id=F1 file=hcip_pack.txt: 1=abcdef]\n"
            "# METACLAW MULTI-FILE PACK\n"
            "Port 7701 hcip and 800 VDC busbar boilerplate.\n"
        )
        cleaned = exp.stripBoilerplate(raw_prompt)
        self.assertEqual(cleaned, "Evaluate waterfall trail options.")
        self.assertTrue("hcip" not in cleaned.lower(), cleaned)

        chat = self._makeChat(
            "f4b3e02ba6375af9",
            "hcip: 800 VDC Microgrid & Venlo Loop Sizing",
            "Size the 800 VDC feeder.",
            "Feeder sized at 2.5 MW.",
            ymd="2026-12-09",
        )
        self.assertEqual(
            exp.buildFolderSlug(chat),
            "20261209-800-vdc-microgrid-venlo-loop-sizing-f4b3e02b",
        )

    def test_classifyChat(self) -> None:
        """Select HCIP strategy chats and tag buckets across hcip, metaxy, personal."""
        exp = corpus.StrategyChatExporter
        f5 = "\x60" * 5
        c_tag = self._makeChat(
            "hcip_tag_0001",
            "hcip: 800 VDC Busway & BESS Architecture",
            "Compare behind-the-meter microgrid topologies.",
            "Evaluated dual-ring 800 VDC busway.",
        )
        v_tag = exp.classifyChat(c_tag)
        self.assertTrue(v_tag["selected"])
        self.assertEqual(v_tag["bucket"], "hcip")
        self.assertIn("title_scope_tag", v_tag["match_reasons"])

        att = takeout.Attachment(
            href="gemx://hcip_llm_v12.md", display_name="hcip_llm_v12.md (94.0 KB)"
        )
        c_att = self._makeChat(
            "hcip_att_0002",
            "Anchor Tenant CapEx Sensitivity",
            "Check IRR sensitivity across phases.",
            "Phase 1 IRR holds above hurdle.",
            atts=[att],
        )
        v_att = exp.classifyChat(c_att)
        self.assertTrue(v_att["selected"])
        self.assertEqual(v_att["bucket"], "hcip")
        self.assertIn("hcip_attachment", v_att["match_reasons"])

        c_qs = self._makeChat(
            "qs_code_0003",
            "qs: add export-hcip-chats to qs_takeout",
            "Wire hcip chat exporter CLI in qs.",
            f"Done.\n\n{f5}text\n[FILE:qs/bin/qs_takeout.py]\nx = 1\n[/FILE:qs/bin/qs_takeout.py]\n{f5}",
        )
        v_qs = exp.classifyChat(c_qs)
        self.assertFalse(v_qs["selected"])
        self.assertEqual(v_qs["reason"], "non_hcip_project_scope")
        self.assertEqual(v_qs["bucket"], "metaxy:qs")

        c_hike = self._makeChat(
            "pers_hike_0004",
            "Oregon Waterfall Hike",
            "Recommend a canyon hike.\n# METACLAW MULTI-FILE PACK\n7701 hcip\n",
            "Try Silver Falls State Park.",
        )
        v_hike = exp.classifyChat(c_hike)
        self.assertFalse(v_hike["selected"])
        self.assertEqual(v_hike["bucket"], "personal")

        c_sp = self._makeChat(
            "hcip_sp_0005",
            "hcip_sim: Sprint HCIP-1",
            "[HIGH]\n### AUTO-SPRINT BATCH B1 (1/2): Core\nSize 800 VDC bus.",
            f"Built.\n\n{f5}text\n[FILE:hcip_sim/lib/A.py]\na = 1\n[/FILE:hcip_sim/lib/A.py]\n{f5}",
            sprint_id="HCIP-1",
        )
        self.assertEqual(exp.classifyChat(c_sp)["reason"], "excluded_sprint")
        self.assertTrue(exp.classifyChat(c_sp, include_sprints=True)["selected"])

        c_wk = self._makeChat(
            "wk_audio_0006",
            "Transcript Worker",
            "### MISSION: COMPLETE VERBATIM TRANSCRIPTION OF PART 01",
            "00:01 Line.\n[Canary: PART_01_INTACT]",
        )
        self.assertEqual(exp.classifyChat(c_wk)["reason"], "excluded_worker")

    def test_classifyChat_taint(self) -> None:
        """Exclude [X]/'/x' tainted HCIP chats unless max_tier='all'."""
        exp = corpus.StrategyChatExporter
        c_taint = self._makeChat(
            "hcip_taint_07",
            "hcip: Mixed Strategy & Candid Note",
            "[X] Candid personal note inside an HCIP chat",
            "Private reply.",
        )
        v_def = exp.classifyChat(c_taint)
        self.assertFalse(v_def["selected"])
        self.assertEqual(v_def["reason"], "excluded_sensitive")
        self.assertEqual(v_def["bucket"], "sensitive")
        self.assertEqual(v_def["primary_bucket"], "sensitive")
        v_all = exp.classifyChat(c_taint, max_tier="all")
        self.assertTrue(v_all["selected"])

    def test_exportChatFolder(self) -> None:
        """Promote legacy Layer-A summary.md and preserve all 5-file siblings."""
        exp = corpus.StrategyChatExporter
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
            paths = qs.Paths(projectsRoot=root, environ={})

            cid = "aa11bb22cc33dd44"
            ana_dir = paths.chatAnalysisDir(cid)
            ana_dir.mkdir(parents=True, exist_ok=True)
            legacy_la = "# Layer-A\n\n[RECORDS_JSONL]\n{\"kind\":\"MEM\"}\n[/RECORDS_JSONL]\n"
            (ana_dir / "summary.md").write_text(legacy_la, encoding="utf-8")
            (ana_dir / "details.md").write_text("# Layer-B Details\n", encoding="utf-8")
            (ana_dir / "conversation.md").write_text("# Reader\n", encoding="utf-8")

            c1 = self._makeChat(
                cid,
                "hcip: Initial Venlo Heat Balance",
                "Calculate 50C waste-heat loop delta-T.",
                "Verified closed-loop Venlo heat rejection.",
                ymd="2026-12-10",
            )
            v1 = exp.classifyChat(c1, paths=paths)
            r1 = exp.exportChatFolder(c1, paths, v1)
            self.assertTrue((ana_dir / "analysis.md").is_file())
            self.assertFalse((ana_dir / "summary.md").exists())
            f_dir1 = root / r1["folder_rel"]
            self.assertTrue((f_dir1 / "transcript.md").is_file())
            self.assertTrue((f_dir1 / "analysis.md").is_file())
            self.assertTrue((f_dir1 / "details.md").is_file())
            self.assertTrue((f_dir1 / "conversation.md").is_file())
            self.assertEqual(r1["missing_files"], ["summary.md"])
            self.assertFalse(r1["five_file_complete"])

            # Add Layer-B1 summary.md and rename chat title to test prior-folder sync
            (f_dir1 / "summary.md").write_text("# Layer-B1 Brief\n", encoding="utf-8")
            c1.applyTitle("hcip: Final Venlo Waste-Heat Loop")
            r2 = exp.exportChatFolder(c1, paths, v1)
            self.assertTrue(r2["five_file_complete"])
            self.assertEqual(r2["missing_files"], [])
            self.assertTrue((ana_dir / "summary.md").is_file())

    def test_exportChats(self) -> None:
        """Verify catalog export, bucket metadata, JSON mode, and Output lines."""
        exp = corpus.StrategyChatExporter
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
            paths = qs.Paths(projectsRoot=root, environ={})
            istore = store.IntermediaryStore(paths, "wade")

            c_hcip = self._makeChat(
                "1122334455667788",
                "hcip: 800 VDC Microgrid",
                "Model 800 VDC solar and BESS dispatch.",
                "Dispatch curve converged.",
                ymd="2026-12-11",
            )
            c_other = self._makeChat(
                "9988776655443322",
                "Camping Stove Tomatoes",
                "Best pan-seared cherry tomatoes recipe.",
                "Use high heat and olive oil.",
                ymd="2026-12-11",
            )
            istore.upsertChats([c_hcip, c_other])

            dry = exp.exportChats(paths, dry_run=True)
            self.assertEqual(dry["exported_count"], 1)
            self.assertFalse(exp.manifestPath(paths).is_file())

            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="subcommand")
            exp.configureParser(sub)

            buf = io.StringIO()
            args = parser.parse_args(["export-hcip-chats", "-q"])
            with contextlib.redirect_stdout(buf):
                rc = exp.runCli(paths, args)
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            for needle in (
                "[EXPORT-HCIP-CHATS] Exported=1 strategy chat(s)",
                "Output: qs/data/hcip_chats/20261211-800-vdc-microgrid-11223344/transcript.md",
                "Output: qs/data/bundles/hcip_strategy_chats.json",
            ):
                self.assertTrue(needle in out, self._diag(out, needle))
            self.assertTrue("\x60" not in out, self._diag(out, "\x60", False))

            meta_p = (
                root
                / "qs/data/hcip_chats/20261211-800-vdc-microgrid-11223344/item_meta.json"
            )
            meta_doc = json.loads(meta_p.read_text(encoding="utf-8"))
            self.assertEqual(meta_doc["bucket"], "hcip")
            self.assertEqual(meta_doc["primary_bucket"], "hcip")

            j_buf = io.StringIO()
            j_args = parser.parse_args(["export-hcip-chats", "--json"])
            with contextlib.redirect_stdout(j_buf):
                rc_j = exp.runCli(paths, j_args)
            self.assertEqual(rc_j, 0)
            parsed = json.loads(j_buf.getvalue())
            self.assertEqual(parsed["exported_count"], 1)
            self.assertEqual(parsed["items"][0]["chat_id"], "1122334455667788")

    def test_exportChats_incremental(self) -> None:
        """Skip unchanged transcript.md folders by mtime/turn signature unless --force."""
        exp = corpus.StrategyChatExporter
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
            paths = qs.Paths(projectsRoot=root, environ={})
            istore = store.IntermediaryStore(paths, "wade")
            c_hcip = self._makeChat(
                "2233445566778899",
                "hcip: Venlo Thermal Buffer Sizing",
                "Size the 50C waste-heat thermal buffer.",
                "Buffer sized at 450 m3.",
                ymd="2026-12-12",
            )
            istore.upsertChats([c_hcip])

            r1 = exp.exportChats(paths)
            self.assertEqual(r1["written_count"], 1)
            self.assertEqual(r1["unchanged_count"], 0)
            self.assertFalse(r1["items"][0]["skipped_unchanged"])
            tr_p = root / r1["items"][0]["transcript_rel"]
            tr_mt = tr_p.stat().st_mtime_ns

            with mock.patch.object(
                digest.TranscriptExporter,
                "renderTranscript",
                side_effect=AssertionError("renderTranscript must not run when unchanged"),
            ):
                r2 = exp.exportChats(paths)
            self.assertEqual(r2["exported_count"], 1)
            self.assertEqual(r2["written_count"], 0)
            self.assertEqual(r2["unchanged_count"], 1)
            self.assertTrue(r2["items"][0]["skipped_unchanged"])
            self.assertEqual(tr_p.stat().st_mtime_ns, tr_mt)

            r_force = exp.exportChats(paths, force=True)
            self.assertEqual(r_force["written_count"], 1)
            self.assertEqual(r_force["unchanged_count"], 0)

            i_path = istore.chatPath("2233445566778899")
            bumped = tr_p.stat().st_mtime_ns + 5_000_000_000
            os.utime(i_path, ns=(bumped, bumped))
            r_dirty = exp.exportChats(paths)
            self.assertEqual(r_dirty["written_count"], 1)
            self.assertEqual(r_dirty["unchanged_count"], 0)

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify StrategyChatExporter AST bounds and snake_case aliases."""
        exp = corpus.StrategyChatExporter
        self.assertTrue(callable(exp._loadTargetChats))
        self.assertTrue(callable(exp._exportMatchingChats))
        for alias in (
            "default_out_dir", "manifest_path", "strip_boilerplate",
            "build_folder_slug", "classify_chat", "export_chat_folder",
            "export_chats", "configure_parser", "run_cli",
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
