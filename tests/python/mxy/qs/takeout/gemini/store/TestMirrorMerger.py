#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.store.MirrorMerger."""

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
from mxy.qs.takeout.gemini import model, store  # noqa: E402  # Chat, Prompt, Response, Turn, ChatSyncAuditor, MirrorMerger


class TestMirrorMerger(unittest.TestCase):
    """Verify lossless Takeout backfill against richer local ChatX mirrors."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths inside a resolved temporary workspace."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _mkTurn(
        cid: str,
        prompt_md: str,
        resp_md: str,
        ymd: str,
        epoch: float,
        source: str,
        idx: int,
    ) -> Any:
        """Construct a deterministic Turn fixture."""
        iso = f"{ymd}T12:00:00Z"
        return model.Turn(
            chat_id=cid,
            timestamp_iso=iso,
            timestamp_utc=iso,
            timestamp_epoch=epoch,
            date_ymd=ymd,
            prompt=model.Prompt(prompt_md),
            response=model.Response(resp_md),
            turn_index=idx,
            capture_source=source,
        )

    def test_mirrorChatDir(self) -> None:
        """Resolve safe mirror dirs and reject traversal chat_id tokens."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            mm = store.MirrorMerger
            got = mm.mirrorChatDir(paths, "wade", "AbCd_01")
            self.assertEqual(got, paths.chatMirrorsDir("wade") / "abcd_01")
            self.assertIsNone(mm.mirrorChatDir(paths, "wade", "../escape"))
            self.assertIsNone(mm.mirrorChatDir(paths, "wade", ""))

    def test_loadMirrorChat(self) -> None:
        """Hydrate chat.json and per-turn turn_*/turn.json mirror payloads."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            m_dir = paths.chatMirrorsDir("wade") / "c_hyd"
            (m_dir / "turn_001").mkdir(parents=True)
            t1 = self._mkTurn(
                "c_hyd", "Design busway", "Detailed **ChatX** reply",
                "2026-12-02", 1796250000.0, "gemx_live", 1,
            )
            (m_dir / "chat.json").write_text(
                json.dumps({"chat_id": "c_hyd", "title": "Busway", "turns": []}),
                encoding="utf-8",
            )
            (m_dir / "turn_001" / "turn.json").write_text(
                json.dumps(t1.toDict()), encoding="utf-8"
            )
            loaded = store.MirrorMerger.loadMirrorChat(m_dir, account="wade")
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(len(loaded.turns), 1)
            self.assertEqual(loaded.account, "wade")
            self.assertTrue("Detailed **ChatX**" in loaded.turns[0].response.markdown)
            self.assertIsNone(store.MirrorMerger.loadMirrorChat(m_dir / "missing"))

    def test_mergeWithMirror(self) -> None:
        """Backfill missing historical Takeout turn without clobbering ChatX turn."""
        f5 = "\x60" * 5
        rich_resp = (
            "Detailed **ChatX** architecture table.\n\n"
            f"{f5}text\n[FILE:qs/lib/demo.py]\nx = 1\n[/FILE:qs/lib/demo.py]\n{f5}"
        )
        m_t2 = self._mkTurn(
            "c_mix", "Evaluate 800 VDC feeder", rich_resp,
            "2026-12-02", 1796250000.0, "gemx_live", 2,
        )
        mirror_chat = model.Chat(
            "c_mix", account="wade", title="hcip: Feeder Design",
            turns=[m_t2], capture_source="gemx_live",
        )
        to_t1 = self._mkTurn(
            "c_mix", "Initial load estimate", "Historical Takeout Turn 1 reply.",
            "2026-12-01", 1796166000.0, "google_takeout", 1,
        )
        to_t2 = self._mkTurn(
            "c_mix", "Evaluate 800 VDC feeder", "Flattened takeout text.",
            "2026-12-02", 1796250000.0, "google_takeout", 2,
        )
        takeout_chat = model.Chat(
            "c_mix", account="wade", turns=[to_t1, to_t2],
            capture_source="google_takeout",
        )

        merged, stats = store.MirrorMerger.mergeWithMirror(takeout_chat, mirror_chat)
        self.assertEqual(len(merged.turns), 2)
        self.assertEqual(stats["historical_turns_added"], 1)
        self.assertEqual(stats["mirror_turns_preserved"], 1)
        by_prompt = {t.prompt.markdown: t for t in merged.turns}
        self.assertIn("Initial load estimate", by_prompt)
        rich_t = by_prompt["Evaluate 800 VDC feeder"]
        self.assertTrue("Detailed **ChatX**" in rich_t.response.markdown)
        self.assertIn("qs/lib/demo.py", rich_t.response.emitted_files)

    def test_mergeBatch(self) -> None:
        """Merge matching mirror chats and pass through unmatched Takeout chats."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            m_dir = paths.chatMirrorsDir("wade") / "c_hit"
            m_chat = model.Chat(
                "c_hit", account="wade", title="Mirror Hit",
                turns=[
                    self._mkTurn(
                        "c_hit", "Turn two", "Rich local ChatX response body",
                        "2026-12-02", 1796250000.0, "gemx_live", 2,
                    )
                ],
                capture_source="gemx_live",
            )
            store.ChatSyncAuditor.syncMirrorDir(m_dir, m_chat)

            to_hit = model.Chat(
                "c_hit", account="wade",
                turns=[
                    self._mkTurn(
                        "c_hit", "Turn one", "Historical Turn 1",
                        "2026-12-01", 1796166000.0, "google_takeout", 1,
                    )
                ],
            )
            to_miss = model.Chat(
                "c_miss", account="wade",
                turns=[
                    self._mkTurn(
                        "c_miss", "Only takeout", "Reply",
                        "2026-12-01", 1796166000.0, "google_takeout", 1,
                    )
                ],
            )
            merged_list, st = store.MirrorMerger.mergeBatch(
                paths, "wade", [to_hit, to_miss]
            )
            self.assertEqual(len(merged_list), 2)
            self.assertEqual(st["mirrors_matched"], 1)
            self.assertEqual(st["historical_turns_added"], 1)
            self.assertEqual(len(merged_list[0].turns), 2)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps MirrorMerger cleanly."""
        importlib.import_module("mxy.qs.takeout.gemini.store.MirrorMerger")
        self.assertTrue(isinstance(store.MirrorMerger, type))


if __name__ == "__main__":
    unittest.main()
