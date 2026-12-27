#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.catalog.ChatSelector."""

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
from mxy.qs.takeout.gemini import catalog, model, store  # noqa: E402  # ChatSelector, Chat, Prompt, Response, Turn, ChatMirrorStore, IntermediaryStore


class TestChatSelector(unittest.TestCase):
    """Verify exact, prefix, >=6-hex suffix, and active sprint_id selectors."""

    @staticmethod
    def _seedWorkspace(tmp_dir: str) -> Any:
        """Create isolated multi-account Paths with hex and sprint chats."""
        root = Path(tmp_dir).resolve() / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, environ={})

        def make_turn(cid: str, ep: float, ymd: str, text: str) -> Any:
            return model.Turn(
                chat_id=cid,
                timestamp_iso=f"{ymd}T10:00:00Z",
                timestamp_utc=f"{ymd}T10:00:00Z",
                timestamp_epoch=ep,
                date_ymd=ymd,
                prompt=model.Prompt(text),
                response=model.Response("Ack."),
                turn_index=1,
            )

        store.IntermediaryStore(paths, "u_0").upsertChats(
            [
                model.Chat(
                    "f4b3e02ba6375af9",
                    account="u_0",
                    title="Slot Copy",
                    turns=[make_turn("f4b3e02ba6375af9", 1796100000.0, "2026-12-01", "Slot")],
                )
            ]
        )
        store.IntermediaryStore(paths, "wade").upsertChats(
            [
                model.Chat(
                    "f4b3e02ba6375af9",
                    account="wade",
                    title="Bridge Harden Recon",
                    turns=[make_turn("f4b3e02ba6375af9", 1796200000.0, "2026-12-02", "Recon")],
                ),
                model.Chat(
                    "f4b3999911112222",
                    account="wade",
                    title="Shared Prefix Chat",
                    turns=[make_turn("f4b3999911112222", 1796150000.0, "2026-12-01", "Pref")],
                ),
                model.Chat(
                    "10002000deadbeef",
                    account="wade",
                    title="Collide Suffix A",
                    turns=[make_turn("10002000deadbeef", 1796000000.0, "2026-11-30", "A")],
                ),
                model.Chat(
                    "30004000deadbeef",
                    account="wade",
                    title="Collide Suffix B",
                    turns=[make_turn("30004000deadbeef", 1796050000.0, "2026-11-30", "B")],
                ),
            ]
        )
        mirror = store.ChatMirrorStore(paths=paths, account="metaxy")
        mirror.archiveTurn(
            {
                "chat_id": "c77788889999aaab",
                "account": "metaxy",
                "title": "Sprint PAUSED-OPS",
                "turn_index": 1,
                "timestamp_epoch": 1796300000.0,
                "timestamp_utc": "2026-12-03T12:00:00Z",
                "date_ymd": "2026-12-03",
                "prompt_markdown": "Batch prompt",
                "response_markdown": "Batch reply",
            },
            sync_intermediary=False,
        )
        return paths

    def test_normSelector(self) -> None:
        """Normalize @chat:, /u/N/app/ URLs, #TurnK anchors, and CSV lists."""
        sel = catalog.ChatSelector
        self.assertEqual(sel.normSelector("  @chat:AbCd1234#Turn3 "), "abcd1234")
        self.assertEqual(
            sel.normSelector("https://gemini.google.com/u/1/app/F4B3E02BA6375AF9#T2"),
            "f4b3e02ba6375af9",
        )
        self.assertEqual(
            sel.parseSelectors(["@chat:a6375af9, /u/2/app/c77788889999aaab", "a6375af9"]),
            ["a6375af9", "c77788889999aaab"],
        )
        self.assertIsNone(sel.extractScopeId("short"))
        self.assertEqual(sel.extractScopeId("/app/f4b3e02ba6375af9"), "f4b3e02ba6375af9")

    def test_resolveChat_suffix(self) -> None:
        """Resolve exact 16-hex, unique prefix, >=6-hex suffix, and 404 phrasing."""
        sel = catalog.ChatSelector
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            self.assertEqual(sel.resolveChat(paths, "latest"), ("metaxy", "c77788889999aaab"))
            self.assertEqual(
                sel.resolveChat(paths, "f4b3e02ba6375af9"), ("wade", "f4b3e02ba6375af9")
            )
            self.assertEqual(
                sel.resolveChat(paths, "f4b3e0"), ("wade", "f4b3e02ba6375af9")
            )
            self.assertEqual(
                sel.resolveChat(paths, "a6375af9"), ("wade", "f4b3e02ba6375af9")
            )
            self.assertEqual(
                sel.resolveChat(paths, "375af9"), ("wade", "f4b3e02ba6375af9")
            )
            with self.assertRaises(ValueError) as cm_miss:
                sel.resolveChat(paths, "75af9")
            self.assertIn("Unknown archived chat selector", str(cm_miss.exception))
            self.assertIn("not found", str(cm_miss.exception).lower())
            with self.assertRaisesRegex(ValueError, "Ambiguous chat prefix") as cm_pref:
                sel.resolveChat(paths, "f4b3")
            self.assertNotIn("not found", str(cm_pref.exception).lower())
            with self.assertRaisesRegex(ValueError, "Ambiguous chat suffix"):
                sel.resolveChat(paths, "deadbeef")

    def test_resolveChat_sprint(self) -> None:
        """Resolve RUNNING and PAUSED tasks/data/sprints/*.json sprint_ids."""
        sel = catalog.ChatSelector
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            sp_dir = paths.projects_root / "tasks" / "data" / "sprints"
            sp_dir.mkdir(parents=True, exist_ok=True)
            (sp_dir / "BRIDGE-HARDEN.json").write_text(
                json.dumps(
                    {
                        "sprint_id": "BRIDGE-HARDEN",
                        "status": "RUNNING",
                        "chat_scope": "/u/1/app/f4b3e02ba6375af9",
                        "batches": [{"id": "b1"}],
                    }
                ),
                encoding="utf-8",
            )
            (sp_dir / "sprint_PAUSED-OPS.json").write_text(
                json.dumps(
                    {
                        "sprint_id": "PAUSED-OPS",
                        "status": "PAUSED",
                        "batches": [{"id": "b2", "chat_scope": "/app/9999aaab"}],
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(
                sel.resolveChat(paths, "BRIDGE-HARDEN"), ("wade", "f4b3e02ba6375af9")
            )
            self.assertEqual(
                sel.resolveChat(paths, "paused-ops"), ("metaxy", "c77788889999aaab")
            )
            with self.assertRaisesRegex(ValueError, "Unknown archived chat selector"):
                sel.resolveChat(paths, "NO-SUCH-SPRINT")

    def test_resolveIds(self) -> None:
        """Verify resolveIds strict vs non-strict modes and Option 1B bounds."""
        sel = catalog.ChatSelector
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            ids = sel.resolveIds(paths, ["a6375af9", "9999aaab", "a6375af9"])
            self.assertEqual(ids, ["f4b3e02ba6375af9", "c77788889999aaab"])
            soft = sel.resolveIds(paths, ["a6375af9", "missing"], strict=False)
            self.assertEqual(soft, ["f4b3e02ba6375af9"])
            with self.assertRaisesRegex(ValueError, "Unknown archived chat selector"):
                sel.resolveIds(paths, ["missing"], strict=True)

        src = Path(inspect.getsourcefile(sel) or "").read_text(encoding="utf-8")
        tree = ast.parse(src)
        pub_methods = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 650, node.name)
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("wmc"):
                for alias in node.names:
                    self.assertFalse(alias.name[ : 1].isupper(), alias.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 65, node.name)
                if not node.name.startswith("_"):
                    pub_methods += 1
        self.assertLessEqual(pub_methods, 12)


if __name__ == "__main__":
    unittest.main()
