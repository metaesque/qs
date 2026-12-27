#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.catalog.TitleAuditor."""

import argparse
import ast
import contextlib
import inspect
import io
from pathlib import Path
import sys
import tempfile
from typing import Any
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "common" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths
from mxy.core import workspace  # noqa: E402  # AtomicFileWriter
from mxy.qs.takeout.gemini import catalog  # noqa: E402  # HeaderCache, TitleAuditor
from mxy.qs.takeout.gemini import model  # noqa: E402  # Chat, Prompt, Response, Turn
from mxy.qs.takeout.gemini import store  # noqa: E402  # ChatMirrorStore


class TestTitleAuditor(unittest.TestCase):
    """Verify 5-file signal reading, <=48-char title compaction, and --apply."""

    FIXED_CLOCK = "2026-12-06T20:30:00Z"

    @staticmethod
    def _makePaths(tmp_dir: str) -> Any:
        """Create isolated Paths layout inside a resolved temp directory."""
        root = Path(tmp_dir).resolve() / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
            (root / "common" / sub).mkdir(parents=True, exist_ok=True)
        (root / "todo" / "data" / "sprints").mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _makeChat(
        chat_id: str,
        title: str,
        prompt_md: str,
        emitted_files: tuple = (),
        account: str = "wade",
    ) -> Any:
        """Build a single-turn Chat fixture for TitleAuditor tests."""
        turn = model.Turn(
            chat_id=chat_id,
            timestamp_iso="2026-12-04T14:00:00Z",
            timestamp_utc="2026-12-04T14:00:00Z",
            timestamp_epoch=1796392800.0,
            date_ymd="2026-12-04",
            prompt=model.Prompt(prompt_md),
            response=model.Response("Done.", emitted_files=list(emitted_files)),
            turn_index=1,
        )
        return model.Chat(
            chat_id=chat_id, account=account, title=title, turns=[turn]
        )

    def test_loadSprintLedgers(self) -> None:
        """Verify read-only sprint ledger indexing and legacy summary signals."""
        ta = catalog.TitleAuditor
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            workspace.AtomicFileWriter.write_json_atomic(
                paths.projects_root / "todo" / "data" / "sprints" / "P2.9.json",
                {
                    "sprint_id": "P2.9",
                    "title": "HUD Quarantine Self-Heal",
                    "target_projects": ["gemx", "todo"],
                    "chat_scope": "/app/1122334455667788",
                },
            )
            idx = ta.loadSprintLedgers(paths)
            self.assertTrue("p2.9" in idx["by_sprint_id"])
            self.assertEqual(
                idx["by_chat_id"]["1122334455667788"]["target_projects"],
                ["gemx", "todo"],
            )

            cid = "abcd1234ef567890"
            workspace.AtomicFileWriter.write_text_atomic(
                paths.chatAnalysisDir(cid) / "summary.md",
                "# Summary\n\n"
                "- **One-Sentence Summary:** Structured ITA Section 256 firewall.\n"
                '{"kind":"MEM","scope":"tax","slug":"sbd"}\n',
            )
            sig = ta.readSummarySignals(paths, cid)
            self.assertTrue("Section 256" in sig["one_sentence"], sig["one_sentence"])
            self.assertEqual(sig["record_scopes"], ["tax"])

    def test_readSummarySignals(self) -> None:
        """Prefer Layer-B1 summary.md brief and analysis.md MEM/STORY scopes."""
        ta = catalog.TitleAuditor
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            cid_5f = "c555000011112222"
            d_5f = paths.chatAnalysisDir(cid_5f)
            workspace.AtomicFileWriter.write_text_atomic(
                d_5f / "summary.md",
                "# 5-Minute Executive Brief\n- **project_version:** 12\n"
                "- **One-Sentence Summary:** Locked Layer-B1 v12 ceramics kiln schedule.\n",
            )
            workspace.AtomicFileWriter.write_text_atomic(
                d_5f / "analysis.md",
                "# Timeless Forensic Analysis\n## 1. Overview\n"
                "- **One-Sentence Summary:** Timeless Layer-A kiln notes.\n"
                "[RECORDS_JSONL]\n"
                '{"kind":"FACT","scope":"ignored_fact_scope","fact":"Cone 6 firing"}\n'
                '{"kind":"MEM","scope":"ceramics","slug":"epk_sub","summary":"EPK"}\n'
                '{"kind":"STORY","scope":"workspace","story_slug":"kiln_arc","summary":"Kiln"}\n'
                "[/RECORDS_JSONL]\n",
            )
            sig_5f = ta.readSummarySignals(paths, cid_5f)
            self.assertEqual(
                sig_5f["one_sentence"], "Locked Layer-B1 v12 ceramics kiln schedule."
            )
            self.assertEqual(sig_5f["record_scopes"], ["ceramics", "workspace"])

            auditor = ta(paths=paths, max_chars=48, clock_fn=lambda: self.FIXED_CLOCK)
            audited = auditor.auditChat(self._makeChat(cid_5f, "Untitled Chat", "Studio notes"))
            self.assertEqual(audited["scope"], "Ceramics")
            self.assertTrue(audited["proposed_title"].startswith("Ceramics: Locked Layer-B1"))

            cid_t1 = "c111222233334444"
            workspace.AtomicFileWriter.write_text_atomic(
                paths.chatAnalysisDir(cid_t1) / "analysis_part_01_of_02.md",
                "# Analysis Part 1\n## 1. Overview\n"
                "Derived Section-1 part outcome without summary brief.\n"
                "## 2. Deep Notes\n[RECORDS_JSONL]\n"
                '{"story_slug":"playa_anchor","scope":"travel","summary":"Anchors"}\n'
                "[/RECORDS_JSONL]\n",
            )
            sig_t1 = ta.read_summary_signals(paths, cid_t1)
            self.assertEqual(
                sig_t1["one_sentence"], "Derived Section-1 part outcome without summary brief."
            )
            self.assertEqual(sig_t1["record_scopes"], ["travel"])

            cid_lp = "c999888877776666"
            d_lp = paths.chatAnalysisDir(cid_lp)
            workspace.AtomicFileWriter.write_text_atomic(
                d_lp / "summary.md",
                "# Brief\n- **project_version:** 12\n- **One-Sentence Summary:** Brief head.\n",
            )
            workspace.AtomicFileWriter.write_text_atomic(
                d_lp / "summary_part_01_of_02.md",
                "[RECORDS_JSONL]\n{\"kind\":\"MEM\",\"scope\":\"crypto\",\"slug\":\"cold\"}\n[/RECORDS_JSONL]\n",
            )
            sig_lp = ta.readSummarySignals(paths, cid_lp)
            self.assertEqual(sig_lp["one_sentence"], "Brief head.")
            self.assertEqual(sig_lp["record_scopes"], ["crypto"])

    def test_buildCompactTitle(self) -> None:
        """Verify <=48-char title compaction, legacy slugs, and '(MMM D)'."""
        ta = catalog.TitleAuditor
        with self.assertRaises(ValueError):
            ta(max_chars=12)
        built = ta.buildCompactTitle(
            scope="gemx",
            raw_outcome="Sprint P2.9 \u2014 Autonomous \x60Quarantine\x60 Self-Heal Gate",
            sprint_id="P2.9",
            max_chars=48,
        )
        self.assertTrue(built.startswith("chelax: Sprint P2.9 "), built)
        self.assertLessEqual(len(built), 48)
        self.assertTrue("\x60" not in built and "\u2014" not in built, built)

        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            workspace.AtomicFileWriter.write_json_atomic(
                paths.projects_root / "todo" / "data" / "sprints" / "P2.9.json",
                {
                    "sprint_id": "P2.9",
                    "title": "HUD Quarantine Self-Heal Gate",
                    "target_projects": ["gemx", "todo"],
                },
            )
            auditor = ta(paths=paths, max_chars=48, clock_fn=lambda: self.FIXED_CLOCK)
            c_mis = self._makeChat(
                "1122334455667788",
                "HCIP: Sprint P2.9 Autonomous Quarantine Self-Heal",
                "[HIGH]\n# Sprint P2.9: HUD Quarantine Self-Heal",
                emitted_files=("gemx/ext/hud.js",),
            )
            res = auditor.auditChat(c_mis)
            self.assertTrue("mislabeled_scope" in res["anomalies"], str(res["anomalies"]))
            self.assertTrue(res["proposed_title"].startswith("chelax: Sprint P2.9 "))

    def test_auditChat_legacy(self) -> None:
        """Map legacy prefixes to canonical slugs and 'part N' to '(MMM D)'."""
        ta = catalog.TitleAuditor
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            auditor = ta(paths=paths, max_chars=48, clock_fn=lambda: self.FIXED_CLOCK)

            t_dec16 = model.Turn(
                chat_id="c_mc16",
                timestamp_iso="2026-12-16T09:30:00Z",
                timestamp_utc="2026-12-16T09:30:00Z",
                timestamp_epoch=1797413400.0,
                date_ymd="2026-12-16",
                prompt=model.Prompt("Review sprint velocity queue"),
                response=model.Response("Velocity green."),
                turn_index=1,
            )
            c_mc = model.Chat(
                chat_id="c_mc16",
                account="wade",
                title="GemX: Sprint Mission Control part 3",
                turns=[t_dec16],
            )
            r_mc = auditor.auditChat(c_mc)
            self.assertTrue("mislabeled_scope" in r_mc["anomalies"], str(r_mc["anomalies"]))
            self.assertTrue("opaque_series_suffix" in r_mc["anomalies"], str(r_mc["anomalies"]))
            self.assertIsNone(r_mc["sprint_id"])
            self.assertEqual(r_mc["proposed_title"], "chelax: Sprint Mission Control (Dec 16)")
            self.assertLessEqual(len(r_mc["proposed_title"]), 48)

            c_mc_clean = model.Chat(
                chat_id="c_mc16",
                account="wade",
                title=r_mc["proposed_title"],
                turns=[t_dec16],
            )
            self.assertFalse(auditor.auditChat(c_mc_clean)["needs_update"])

            for cid, raw_title, exp_prefix in (
                ("c_mm", "MetaMedia: DaVinci Resolve Scene Sync", "metamedia: "),
                ("c_hc", "HCIP: 800 VDC Busbar Fault Study", "hcip: "),
                ("c_ph", "Philosophy: Eudaimonia and Post-Labor Ethics", "Phil: "),
            ):
                row = auditor.auditChat(self._makeChat(cid, raw_title, "Notes"))
                self.assertTrue("mislabeled_scope" in row["anomalies"], raw_title)
                self.assertTrue(
                    row["proposed_title"].startswith(exp_prefix),
                    row["proposed_title"],
                )
                self.assertLessEqual(len(row["proposed_title"]), 48)

    def test_auditChat_sprint(self) -> None:
        """Accept canonical '<primary_project>: Sprint <sprint_id>' without truncation."""
        ta = catalog.TitleAuditor
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            auditor = ta(paths=paths, max_chars=48, clock_fn=lambda: self.FIXED_CLOCK)
            for cid, title, exp_sid in (
                ("c_sp1", "gemx: Sprint SPRINT-FINISHER", "SPRINT-FINISHER"),
                ("c_sp2", "common: Sprint SPRINT-FINISHER", "SPRINT-FINISHER"),
                (
                    "c_sp3",
                    "hcip_sim: Sprint SPRINT-LONG-CANONICAL-IDENTIFIER-2026-V12",
                    "SPRINT-LONG-CANONICAL-IDENTIFIER-2026-V12",
                ),
            ):
                row = auditor.auditChat(self._makeChat(cid, title, "[MED] Batch work"))
                self.assertEqual(row["anomalies"], [], title)
                self.assertFalse(row["needs_update"], title)
                self.assertEqual(row["proposed_title"], title)
                self.assertEqual(row["sprint_id"], exp_sid)

            built_long = ta.buildCompactTitle(
                scope="hcip_sim",
                raw_outcome="Sprint SPRINT-LONG-CANONICAL-IDENTIFIER-2026-V12",
                sprint_id="SPRINT-LONG-CANONICAL-IDENTIFIER-2026-V12",
                max_chars=48,
            )
            self.assertEqual(
                built_long,
                "hcip_sim: Sprint SPRINT-LONG-CANONICAL-IDENTIFIER-2026-V12",
            )

    def test_auditCatalog(self) -> None:
        """Verify --apply updates mirror/Tier-2/cache, CLI output, and AST."""
        ta = catalog.TitleAuditor
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            cid = "aabbccdd11223344"
            mirror = store.ChatMirrorStore(paths=paths, account="wade")
            mirror.archiveChat(
                {
                    "chat_id": cid,
                    "account": "wade",
                    "title": "Code/hcip: Designing the 800 VDC Behind-the-Meter Microgrid Topology",
                    "turns": [
                        {
                            "turn_index": 1,
                            "timestamp_iso": "2026-12-04T15:00:00Z",
                            "timestamp_utc": "2026-12-04T15:00:00Z",
                            "timestamp_epoch": 1796396400.0,
                            "date_ymd": "2026-12-04",
                            "prompt_markdown": "[HIGH] Design hcip/docs/DESIGN.md 800 VDC bus",
                            "response_markdown": "Designed 800 VDC busway.",
                        }
                    ],
                },
                sync_intermediary=True,
            )

            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="subcommand")
            ta.configureParser(sub)
            out_rep = paths.bundlesDir() / "audit.txt"
            args = parser.parse_args(["audit-titles", "--apply", "-o", str(out_rep)])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ta.runCli(paths, args, clock_fn=lambda: self.FIXED_CLOCK)
            self.assertEqual(rc, 0)
            out_txt = buf.getvalue()
            self.assertTrue("  Output: qs/data/bundles/audit.txt" in out_txt, out_txt)
            for ln in out_txt.splitlines():
                if not ln.startswith("  Output"):
                    self.assertLessEqual(len(ln), 80, ln)

            headers = catalog.HeaderCache.loadHeaders(paths, ["wade"])
            self.assertTrue(headers[0]["title"].startswith("hcip: "), headers[0]["title"])
            auditor = ta(paths=paths, max_chars=48)
            self.assertEqual(auditor.auditCatalog(account="wade")["needs_update_count"], 0)

        src_text = Path(inspect.getsourcefile(ta) or "").read_text(encoding="utf-8")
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
