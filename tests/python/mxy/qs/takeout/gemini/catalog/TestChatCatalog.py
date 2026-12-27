#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.catalog.ChatCatalog."""

import ast
import inspect
import json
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
from mxy.qs.takeout import gemini  # noqa: E402  # ChatCatalogHeaderCache
from mxy.qs.takeout.gemini import catalog  # noqa: E402  # ChatCatalog, HeaderCache
from mxy.qs.takeout.gemini import model  # noqa: E402  # Chat, ChatMerger, Prompt, Response, Turn
from mxy.qs.takeout.gemini import store  # noqa: E402  # ChatMirrorStore, IntermediaryStore
from mxy.core import log  # noqa: E402  # TextTable


class TestChatCatalog(unittest.TestCase):
    """Verify multi-account chat listing, sprint cross-ref, and bundling."""

    @staticmethod
    def _seedFixture(tmp_dir: str) -> Any:
        """Create isolated multi-account Paths with Tier-2 and mirror chats."""
        root = Path(tmp_dir).resolve() / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, environ={})
        t_rd = model.Turn(
            chat_id="f4b3e02ba6375af9",
            timestamp_iso="2026-11-25T10:00:00Z",
            timestamp_utc="2026-11-25T10:00:00Z",
            timestamp_epoch=1795600800.0,
            date_ymd="2026-11-25",
            prompt=model.Prompt("Analyze HCIP 800 VDC feeder breaker curve."),
            response=model.Response("Solid-state breaker verified at 4us."),
            turn_index=1,
        )
        store.IntermediaryStore(paths, "metaxy").upsertChats(
            [
                model.Chat(
                    "f4b3e02ba6375af9",
                    account="metaxy",
                    title="HCIP Breaker Sizing",
                    turns=[t_rd],
                )
            ]
        )
        mirror = store.ChatMirrorStore(paths=paths, account="wade")
        mirror.archiveTurn(
            {
                "chat_id": "b555666677778888",
                "account": "wade",
                "title": "Sprint CLEAN-QS Batch",
                "sprint_id": "CLEAN-QS",
                "turn_index": 1,
                "timestamp_epoch": 1796205600.0,
                "timestamp_utc": "2026-12-02T10:00:00Z",
                "date_ymd": "2026-12-02",
                "prompt_markdown": "### AUTO-SPRINT BATCH B19\n- Sprint: CLEAN-QS",
                "response_markdown": "Implemented catalog modules cleanly.",
            },
            sync_intermediary=False,
        )
        return paths

    def test_discoverAccounts(self) -> None:
        """Verify account discovery, selector normalization, and boundary shim."""
        cat = catalog.ChatCatalog
        self.assertTrue(
            issubclass(gemini.ChatCatalogHeaderCache, catalog.HeaderCache)
        )
        self.assertEqual(cat.normSelector("  @chat:AbCd1234#Turn3 "), "abcd1234")
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedFixture(tmp)
            self.assertEqual(cat.discoverAccounts(paths), ["metaxy", "wade"])
            self.assertEqual(cat.discoverAccounts(paths, account="wade"), ["wade"])
            self.assertEqual(
                cat.resolveChat(paths, "a6375af9"), ("metaxy", "f4b3e02ba6375af9")
            )

    def test_listChats(self) -> None:
        """Verify listChats filters, sprint ledger xref, and <=80-col table."""
        cat = catalog.ChatCatalog
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedFixture(tmp)
            sp_dir = paths.projects_root / "tasks" / "data" / "sprints"
            sp_dir.mkdir(parents=True, exist_ok=True)
            (sp_dir / "CLEAN-QS.json").write_text(
                json.dumps(
                    {
                        "sprint_id": "CLEAN-QS",
                        "status": "IN_PROGRESS",
                        "batches": [{"id": "b19"}],
                    }
                ),
                encoding="utf-8",
            )
            res = cat.listChats(paths)
            self.assertEqual(res["total_matched"], 2)
            tbl = cat.formatListTable(res)
            for ln in tbl.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
            wide = cat.formatListTable(res, wide=True)
            self.assertTrue("SHORTHAND" in wide, wide[ : 120])

            sp_res = cat.listChats(paths, sprints_only=True)
            self.assertEqual(sp_res["count"], 1)
            self.assertEqual(sp_res["chats"][0]["sprint_status"], "IN_PROGRESS")

    def test_formatListTable_dollar(self) -> None:
        """Render qs list via TextTable with '$' truncation and <=80-col compact width."""
        cat = catalog.ChatCatalog
        long_title = (
            "\x60HCIP\x60 microgrid busbar protection and switchgear coordination "
            "engineering analysis across phase one two and three feeders"
        )
        sample = {
            "accounts": ["metaxy"],
            "provider": "all",
            "total_matched": 1,
            "count": 1,
            "chats": [
                {
                    "chat_id": "f4b3e02ba6375af9",
                    "shorthand": "@chat:f4b3e02ba6375af9",
                    "provider": "gemini",
                    "account": "metaxy",
                    "capture_source": "google_takeout",
                    "turn_count": 12,
                    "date_ymd": "2026-12-17",
                    "digest_path": "(not yet bundled)",
                    "title": long_title,
                }
            ],
        }
        with mock.patch.object(log, "TextTable", wraps=log.TextTable) as spy_tbl:
            compact = cat.formatListTable(sample, max_title_chars=24)
            wide = cat.formatListTable(sample, wide=True)
            full_id = cat.formatListTable(sample, max_title_chars=24, full_id=True)
        self.assertEqual(spy_tbl.call_count, 3)
        for ln in compact.splitlines():
            self.assertLessEqual(len(ln), 80, ln)
        self.assertTrue("\x60" not in compact, compact)
        self.assertTrue("..." not in compact, compact)
        self.assertTrue(compact.splitlines()[-1].endswith("$"), compact)
        self.assertTrue("f4b3e02b " in compact, compact)
        self.assertTrue("f4b3e02ba6375af9 " in full_id, full_id)
        self.assertTrue(full_id.splitlines()[-1].endswith("$"), full_id)
        self.assertTrue("SHORTHAND" in wide and wide.splitlines()[-1].endswith("$"), wide)

    def test_loadSprintIndex(self) -> None:
        """Match /app/ and /u/N/app/ pathname chat_scope entries read-only."""
        cat = catalog.ChatCatalog
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedFixture(tmp)
            sp_dir = paths.projects_root / "tasks" / "data" / "sprints"
            sp_dir.mkdir(parents=True, exist_ok=True)
            (sp_dir / "HCIP-RD.json").write_text(
                json.dumps(
                    {
                        "sprint_id": "HCIP-RD",
                        "status": "COMPLETED",
                        "chat_scope": "/u/1/app/f4b3e02ba6375af9",
                        "batches": [
                            {
                                "id": "b1",
                                "chat_scope": "/app/b555666677778888",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            idx = cat.loadSprintIndex(paths)
            self.assertIn("f4b3e02ba6375af9", idx["by_chat_id"])
            self.assertIn("b555666677778888", idx["by_chat_id"])
            self.assertEqual(
                idx["by_chat_id"]["f4b3e02ba6375af9"]["sprint_id"], "HCIP-RD"
            )

            sp_res = cat.listChats(paths, sprints_only=True)
            self.assertEqual(sp_res["count"], 2)
            statuses = {r["chat_id"]: r["sprint_status"] for r in sp_res["chats"]}
            self.assertEqual(statuses["f4b3e02ba6375af9"], "COMPLETED")
            self.assertEqual(statuses["b555666677778888"], "COMPLETED")

    def test_listChats_grep(self) -> None:
        """Verify listChats -g matches suffix, sprint_id, and body unhydrated."""
        cat = catalog.ChatCatalog
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedFixture(tmp)
            sp_dir = paths.projects_root / "tasks" / "data" / "sprints"
            sp_dir.mkdir(parents=True, exist_ok=True)
            (sp_dir / "BRIDGE-HARDEN.json").write_text(
                json.dumps(
                    {
                        "sprint_id": "BRIDGE-HARDEN",
                        "status": "RUNNING",
                        "chat_scope": "/u/1/app/f4b3e02ba6375af9",
                    }
                ),
                encoding="utf-8",
            )
            catalog.HeaderCache.loadHeaders(paths, ["metaxy", "wade"])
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
                by_sfx = cat.listChats(paths, query_regex="a6375af9")
                self.assertEqual([c["chat_id"] for c in by_sfx["chats"]], ["f4b3e02ba6375af9"])
                by_sid = cat.listChats(paths, query_regex="BRIDGE-HARDEN")
                self.assertEqual([c["chat_id"] for c in by_sid["chats"]], ["f4b3e02ba6375af9"])
                by_body = cat.listChats(paths, query_regex="Solid-state breaker")
                self.assertEqual([c["chat_id"] for c in by_body["chats"]], ["f4b3e02ba6375af9"])

    def test_bundleChats_selectors(self) -> None:
        """Resolve >=6-hex suffix and RUNNING sprint_id in digest bundling."""
        cat = catalog.ChatCatalog
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedFixture(tmp)
            sp_dir = paths.projects_root / "tasks" / "data" / "sprints"
            sp_dir.mkdir(parents=True, exist_ok=True)
            (sp_dir / "BRIDGE-HARDEN.json").write_text(
                json.dumps(
                    {
                        "sprint_id": "BRIDGE-HARDEN",
                        "status": "RUNNING",
                        "chat_scope": "/u/0/app/f4b3e02ba6375af9",
                    }
                ),
                encoding="utf-8",
            )
            m_sfx = cat.bundleChats(paths, is_digest=True, chat_ids=["a6375af9"])
            self.assertEqual(m_sfx["matched_chats"][0]["chat_id"], "f4b3e02ba6375af9")
            m_sid = cat.bundleChats(paths, is_digest=True, chat_ids=["BRIDGE-HARDEN"])
            self.assertEqual(m_sid["matched_chats"][0]["chat_id"], "f4b3e02ba6375af9")
            with self.assertRaisesRegex(ValueError, "Unknown archived chat selector"):
                cat.bundleChats(paths, is_digest=True, chat_ids=["missing999"])

    def test_bundleChats(self) -> None:
        """Verify single-chat prose digest bundling, report, and AST bounds."""
        cat = catalog.ChatCatalog
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedFixture(tmp)
            self.assertIsNone(cat.canonicalDigestRel(paths, "b555666677778888"))
            meta = cat.bundleChats(paths, is_digest=True, chat_ids=["latest"])
            self.assertEqual(meta["chat_count"], 1)
            self.assertEqual(len(meta["matched_chats"]), 1)
            self.assertGreater(meta["matched_chats"][0]["estimated_tokens"], 0)
            rel = cat.canonicalDigestRel(paths, "b555666677778888")
            self.assertIsNotNone(rel)
            rep = cat.formatBundleReport(meta, is_digest=True)
            self.assertTrue("[DIGEST]" in rep, rep[ : 120])

        src_text = Path(inspect.getsourcefile(cat) or "").read_text(encoding="utf-8")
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
