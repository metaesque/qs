#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.store.ChatMirrorStore."""

import ast
import inspect
import json
from pathlib import Path
import sys
import tempfile
from typing import Any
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
from mxy.core import workspace  # noqa: E402  # GeminiTokenCounter
from mxy.qs.takeout import gemini  # noqa: E402  # GeminiChatMirrorStore
from mxy.qs.takeout.gemini import catalog, model, store  # noqa: E402  # SyncAuditor, Chat, Prompt, Response, Turn, ChatMirrorStore, IntermediaryStore, MirrorStore


class TestChatMirrorStore(unittest.TestCase):
    """Verify Write-If-Missing mirror archiving, symlinks, and aborted turns."""

    @classmethod
    def setUpClass(cls) -> None:
        """Bind an offline byte-estimate token counter for sub-ms fixtures."""
        fast = workspace.GeminiTokenCounter(
            projects_root=Path("/nonexistent"), home_dir=Path("/nonexistent"), environ={}
        )
        cls._tok_patches = [
            mock.patch.object(workspace.GeminiTokenCounter, attr, return_value=fast)
            for attr in ("getDefault", "get_default")
            if hasattr(workspace.GeminiTokenCounter, attr)
        ]
        for p in cls._tok_patches:
            p.start()

    @classmethod
    def tearDownClass(cls) -> None:
        """Restore the default GeminiTokenCounter singleton seam."""
        for p in cls._tok_patches:
            p.stop()

    @staticmethod
    def _makePaths(tmp_dir: str) -> Any:
        """Create isolated Paths inside a resolved temporary workspace."""
        root = Path(tmp_dir).resolve() / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    def test_resolveAccountSlug(self) -> None:
        """Verify account slug resolution from email, gaia, slot, and storage."""
        cls = store.ChatMirrorStore
        self.assertTrue(issubclass(gemini.GeminiChatMirrorStore, cls))
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self.assertEqual(cls.resolveAccountSlug(paths), "default")
            self.assertEqual(cls.resolveAccountSlug(paths, gaia_user_id="99"), "gaia_99")
            self.assertEqual(cls.resolveAccountSlug(paths, url_user_slot="2"), "u_2")
            (paths.accountDir("wade") / "20261201" / "Takeout").mkdir(parents=True)
            self.assertEqual(cls.resolveAccountSlug(paths, account_email="wade@hq.example.com"), "wade")
            m_store = cls(paths=paths, account="wade")
            self.assertTrue((paths.dataDir() / ".gitignore").is_file())
            self.assertTrue(m_store.mirror_root.is_dir())

    def test_sanitizeChatUid(self) -> None:
        """Verify UID normalization, path helpers, and traversal guards."""
        cls = store.ChatMirrorStore
        self.assertEqual(cls.sanitizeChatUid("  AbCd_09  "), "abcd_09")
        for bad in ("", "../escape", "nested/id", "a..b"):
            with self.assertRaises(ValueError):
                cls.sanitizeChatUid(bad)
        with tempfile.TemporaryDirectory() as tmp:
            m_store = cls(paths=self._makePaths(tmp), account="wade")
            self.assertTrue(m_store.turnMirrorDir("C1", 2).as_posix().endswith("c1/turns/002"))
            self.assertTrue(m_store.abortedAttemptDir("C1", 1).as_posix().endswith("c1/attempts/01_aborted"))

    def test_syncDirectLink(self) -> None:
        """Verify direct mirror symlink and JSON pointer fallback loading."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            m_store = store.ChatMirrorStore(paths=paths, account="wade")
            m_store.archiveTurn({"chat_id": "c_lnk", "prompt_markdown": "Ping", "response_markdown": "Pong"})
            link_p = m_store.directMirrorPath("c_lnk")
            self.assertTrue(link_p.is_symlink() or link_p.is_file())
            loaded = m_store.loadMirroredChat("c_lnk")
            assert loaded is not None
            self.assertEqual(len(loaded.turns), 1)
            link_p.unlink()
            with mock.patch("os.symlink", side_effect=OSError("no symlink")):
                m_store.syncDirectLink("c_lnk")
            self.assertTrue(link_p.is_file() and not link_p.is_symlink())
            via_ptr = store.ChatMirrorStore(paths=paths, account="other").loadMirroredChat("c_lnk")
            assert via_ptr is not None
            self.assertEqual(via_ptr.chat_id, "c_lnk")

    def test_buildTurnPayload(self) -> None:
        """Verify 4-phase stopwatch extraction, model_slug, and chips."""
        turn = store.ChatMirrorStore.buildTurnPayload(
            "c_sw",
            {
                "turn_number": 3, "model": "Gemini 4 Neon",
                "prompt_text": "[XHIGH]\nCheck busway", "response_text": "Busway verified.",
                "thinking_markdown": "- Step 1",
                "attached_chips": [{"filename": "pack.txt", "approx_bytes": 2048}, "readme.md"],
                "stopwatch": {"staged_at_ms": 100, "sent_at_ms": 200, "first_chunk_at_ms": 550, "completed_at_ms": 950},
            },
        )
        self.assertEqual(turn.turn_index, 3)
        self.assertEqual(turn.prompt.prompt_gear, "XHIGH")
        self.assertEqual(turn.model_slug, "gemini-4-neon")
        self.assertEqual(len(turn.prompt.attachments), 2)
        self.assertEqual(turn.sent_at_ms, 200)
        self.assertEqual(turn.completed_at_ms, 950)

    def test_archiveChat_upgrade(self) -> None:
        """Verify Write-If-Missing preserves DOM tables while unclipping."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            to_turn = model.Turn(
                chat_id="c_up", timestamp_iso="2026-11-29T12:00:00Z", timestamp_utc="2026-11-29T12:00:00Z",
                timestamp_epoch=1795953600.0, date_ymd="2026-11-29",
                prompt=model.Prompt("Analyze 800 VDC solid-state feeder breaker"),
                response=model.Response("Flattened takeout table"), turn_index=1, capture_source="google_takeout",
            )
            istore.upsertChats([model.Chat("c_up", account="wade", turns=[to_turn])])
            m_store = store.ChatMirrorStore(paths=paths, account="wade")
            res = m_store.archiveChat(
                {
                    "chat_id": "c_up", "title": "DC Breaker Spec", "capture_source": "gemx_harvest",
                    "turns": [{
                        "turn_index": 1, "date_ymd": "2026-12-02", "model_slug": "gemini-4-carbon",
                        "prompt_markdown": "lyze 800 VDC solid-state feeder breaker",
                        "thinking_markdown": "- Check clearing time",
                        "response_markdown": "| kV | Clearing |\n| --- | --- |\n| 0.8 | 4us |",
                    }],
                }
            )
            self.assertEqual(res["turns_backfilled"], 1)
            merged = m_store.loadMirroredChat("c_up")
            assert merged is not None
            self.assertEqual(merged.title(), "DC Breaker Spec")
            self.assertEqual(merged.turns[0].date_ymd, "2026-11-29")
            self.assertEqual(merged.turns[0].model_slug, "gemini-4-carbon")
            self.assertEqual(merged.turns[0].prompt.markdown, "Analyze 800 VDC solid-state feeder breaker")
            self.assertTrue("| 0.8 | 4us |" in merged.turns[0].response.markdown)

    def test_archiveChat_inflation(self) -> None:
        """Collapse partial-harvest + full-harvest merges without inflating turns."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            m_store = store.ChatMirrorStore(paths=paths, account="wade")
            partial = [
                {
                    "turn_index": j, "capture_source": "gemx_harvest",
                    "prompt_markdown": f"Execute sprint batch {i:02d} upgrade",
                    "response_markdown": f"Batch {i:02d} passed all checks.",
                    "thinking_markdown": f"- Rich trace {i}", "thought_duration_sec": 7.5,
                    "stopwatch": {"sent_at_ms": 1000 + i, "completed_at_ms": 5000 + i},
                }
                for j, i in enumerate((3, 4, 5), start=1)
            ]
            r1 = m_store.archiveChat({"chat_id": "c_inf", "capture_source": "gemx_harvest", "turns": partial})
            self.assertEqual(r1["turn_count"], 3)

            full = [
                {
                    "turn_index": i, "capture_source": "gemx_harvest",
                    "prompt_markdown": f"Execute sprint batch {i:02d} upgrade with full context",
                    "response_markdown": f"Batch {i:02d} passed all checks.",
                }
                for i in range(1, 6)
            ]
            r2 = m_store.archiveChat({"chat_id": "c_inf", "capture_source": "gemx_harvest", "turns": full})
            self.assertEqual(r2["turn_count"], 5)
            self.assertGreaterEqual(r2["suffix_collapsed"], 3)
            self.assertEqual(m_store.archivedTurnNums("c_inf"), [1, 2, 3, 4, 5])
            reloaded = m_store.loadMirroredChat("c_inf")
            assert reloaded is not None
            self.assertTrue("batch 01" in reloaded.turns[0].prompt.markdown)
            self.assertTrue("with full context" in reloaded.turns[2].prompt.markdown)
            self.assertEqual(reloaded.turns[2].thinking_markdown, "- Rich trace 3")
            self.assertEqual(reloaded.turns[2].thought_duration_sec, 7.5)
            self.assertEqual(reloaded.turns[2].sent_at_ms, 1003)
            self.assertGreater(reloaded.turns[2].prompt_tokens or 0, 0)
            self.assertGreater(reloaded.turns[2].total_tokens or 0, 0)
            inter_c = store.IntermediaryStore(paths, "wade").loadChat("c_inf")
            assert inter_c is not None
            self.assertEqual(len(inter_c.turns), 5)
            self.assertGreater(inter_c.turns[2].total_tokens or 0, 0)

    def test_recordAbortedTurn(self) -> None:
        """Verify aborted stream snapshotting and signature deduplication."""
        with tempfile.TemporaryDirectory() as tmp:
            m_store = store.ChatMirrorStore(paths=self._makePaths(tmp), account="wade")
            payload = {
                "chat_id": "c_ab", "status": "aborted", "turn_index": 2,
                "prompt_markdown": "Draft blueprint", "partial_response": "Partial stream",
                "thinking_markdown": "- Partial outline",
            }
            r1 = m_store.archiveTurn(payload)
            self.assertTrue(r1["aborted"] and not r1["deduplicated"])
            r2 = m_store.archive_turn(payload)
            self.assertTrue(r2["deduplicated"])
            self.assertEqual(r2["attempt_index"], 1)

    def test_archiveTurn_replay(self) -> None:
        """Merge virtual-scroll replay turns in place keeping non-zero timings."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            m_store = store.ChatMirrorStore(paths=paths, account="wade")
            r1 = m_store.archiveTurn(
                {
                    "chat_id": "c_rep",
                    "turn_index": 1,
                    "timestamp_utc": "2026-12-16T10:00:00Z",
                    "prompt_markdown": "[MED]\nCheck thermal loop",
                    "response_markdown": "Loop delta-T is 12 C.",
                    "thought_duration_sec": 8.4,
                    "stopwatch": {
                        "staged_at_ms": 1000,
                        "sent_at_ms": 1200,
                        "first_chunk_at_ms": 3400,
                        "completed_at_ms": 6800,
                    },
                }
            )
            self.assertEqual(r1["turn_count"], 1)
            first_chat = m_store.loadMirroredChat("c_rep")
            assert first_chat is not None
            orig_tid = first_chat.turns[0].turn_id

            r2 = m_store.archiveTurn(
                {
                    "chat_id": "c_rep",
                    "turn_index": 2,
                    "timestamp_utc": "2026-12-16T10:05:00Z",
                    "prompt_markdown": "[MED]\nCheck thermal loop",
                    "response_markdown": "Loop delta-T is 12 C.",
                    "thought_duration_sec": 0.0,
                }
            )
            self.assertEqual(r2["turn_count"], 1)
            self.assertEqual(m_store.archivedTurnNums("c_rep"), [1])
            self.assertFalse(m_store.turnMirrorDir("c_rep", 2).exists())
            reloaded = m_store.loadMirroredChat("c_rep")
            assert reloaded is not None
            self.assertEqual(reloaded.turns[0].turn_id, orig_tid)
            self.assertEqual(reloaded.turns[0].thought_duration_sec, 8.4)
            self.assertEqual(reloaded.turns[0].sent_at_ms, 1200)
            self.assertEqual(reloaded.turns[0].completed_at_ms, 6800)

    def test_updateChatTitle_canonical(self) -> None:
        """Apply force_title/canonical_title via archiveChat and updateChatTitle."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            m_store = store.ChatMirrorStore(paths=paths, account="wade")
            m_store.archiveChat(
                {
                    "chat_id": "c_fin",
                    "title": "Untitled Sprint Chat",
                    "turns": [
                        {
                            "turn_index": 1,
                            "timestamp_utc": "2026-12-17T10:00:00Z",
                            "prompt_markdown": "[MED] Start batch",
                            "response_markdown": "Batch applied.",
                        }
                    ],
                }
            )
            res = m_store.archiveChat(
                {
                    "chat_id": "c_fin",
                    "title": "chatx: Sprint SPRINT-FINISHER",
                    "canonical_title": "chatx: Sprint SPRINT-FINISHER",
                    "force_title": True,
                    "turns": [],
                }
            )
            self.assertEqual(res["title"], "chatx: Sprint SPRINT-FINISHER")
            mirrored = m_store.loadMirroredChat("c_fin")
            assert mirrored is not None
            self.assertEqual(mirrored.title(), "chatx: Sprint SPRINT-FINISHER")
            self.assertEqual(mirrored.title_history[-1]["previous_title"], "Untitled Sprint Chat")
            istore = store.IntermediaryStore(paths, "wade")
            inter_chat = istore.loadChat("c_fin")
            assert inter_chat is not None
            self.assertEqual(inter_chat.title(), "chatx: Sprint SPRINT-FINISHER")

            upd = m_store.updateChatTitle("c_fin", "qs: Sprint SPRINT-FINISHER")
            self.assertTrue(upd["ok"])
            self.assertTrue(upd["updated"])
            self.assertTrue(upd["mirror_updated"])
            self.assertTrue(upd["intermediary_updated"])
            reloaded = m_store.loadMirroredChat("c_fin")
            assert reloaded is not None
            self.assertEqual(reloaded.title(), "qs: Sprint SPRINT-FINISHER")
            inter_re = istore.loadChat("c_fin")
            assert inter_re is not None
            self.assertEqual(inter_re.title(), "qs: Sprint SPRINT-FINISHER")
            idem = m_store.update_chat_title("c_fin", "qs: Sprint SPRINT-FINISHER")
            self.assertTrue(idem["ok"])
            self.assertFalse(idem["updated"])

    def test_updateChatTitle_fast(self) -> None:
        """Patch Tier-2 index in place without rebuildIndex or touching turns."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            m_store = store.ChatMirrorStore(paths=paths, account="wade")
            m_store.archiveChat(
                {
                    "chat_id": "c_fast",
                    "title": "Old Strategy Title",
                    "turns": [
                        {
                            "turn_index": 1,
                            "timestamp_utc": "2026-12-20T10:00:00Z",
                            "prompt_markdown": "Review microgrid sizing",
                            "response_markdown": "Sizing verified.",
                        }
                    ],
                }
            )
            t_dir = m_store.turnMirrorDir("c_fast", 1)
            turn_mt = (t_dir / "turn.json").stat().st_mtime_ns
            prompt_mt = (t_dir / "prompt.md").stat().st_mtime_ns
            istore = store.IntermediaryStore(paths, "wade")
            with mock.patch.object(
                store.IntermediaryStore,
                "rebuildIndex",
                side_effect=AssertionError("rebuildIndex must not run on title sync"),
            ):
                upd = m_store.updateChatTitle(
                    "c_fast", "hcip: Microgrid Sizing", reason="manual_rename"
                )
            self.assertTrue(upd["ok"])
            self.assertTrue(upd["updated"])
            self.assertEqual(upd["previous_title"], "Old Strategy Title")
            self.assertEqual(len(upd["written_paths"]), 3)
            self.assertEqual((t_dir / "turn.json").stat().st_mtime_ns, turn_mt)
            self.assertEqual((t_dir / "prompt.md").stat().st_mtime_ns, prompt_mt)
            mirrored = m_store.loadMirroredChat("c_fast")
            assert mirrored is not None
            self.assertEqual(mirrored.title_history[-1]["previous_title"], "Old Strategy Title")
            idx_doc = istore.loadIndex()
            assert idx_doc is not None
            entry = next(c for c in idx_doc["chats"] if c["chat_id"] == "c_fast")
            self.assertEqual(entry["title"], "hcip: Microgrid Sizing")

    def test_listArchivedChats(self) -> None:
        """Verify listArchivedChats, O(1) HUD turn lookups, exports, and AST caps."""
        self.assertIs(store.MirrorStore, store.ChatMirrorStore)
        self.assertIs(catalog.SyncAuditor, store.ChatSyncAuditor)
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            m_store = gemini.GeminiChatMirrorStore(paths=paths, account="wade")
            m_store.archive_turn({"chat_id": "c_l1", "timestamp_utc": "2026-12-01T10:00:00Z", "prompt_markdown": "First", "response_markdown": "Resp 1"})
            m_store.archiveTurn({"chat_id": "c_l2", "turn_index": 2, "timestamp_utc": "2026-12-02T10:00:00Z", "prompt_markdown": "Second", "response_markdown": "Resp 2"}, sync_intermediary=False)
            self.assertEqual(m_store.archivedTurnNums("c_l1"), [1])
            self.assertEqual(m_store.archived_turn_nums("c_l2"), [2])
            hud = m_store.hudTurnStatus("c_l2", expected_total=3)
            self.assertEqual(hud["badge"], "T1/3")
            self.assertEqual(hud["missing_turns"], [1, 3])
            self.assertEqual([r["chat_id"] for r in m_store.listArchivedChats()], ["c_l2", "c_l1"])
        src_text = Path(inspect.getsourcefile(store.ChatMirrorStore) or "").read_text(encoding="utf-8")
        tree = ast.parse(src_text)
        pub_count = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 645, node.name)
                pub_count += sum(1 for it in node.body if isinstance(it, ast.FunctionDef) and not it.name.startswith("_"))
        self.assertLessEqual(pub_count, 16)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 90, node.name)


if __name__ == "__main__":
    unittest.main()
