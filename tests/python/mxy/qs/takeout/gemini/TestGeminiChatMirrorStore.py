#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.GeminiChatMirrorStore Write-If-Missing semantics."""

import ast
import inspect
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Any
from unittest import mock
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # WorkspacePaths
from mxy.core import workspace  # noqa: E402  # GeminiTokenCounter
from mxy.qs.takeout import gemini  # noqa: E402  # Chat, GeminiChatMirrorStore, Prompt
from mxy.qs.takeout.gemini import model, store  # noqa: E402  # Response, Turn, ChatMirrorStore, IntermediaryStore, ProvenanceStore


class TestGeminiChatMirrorStore(unittest.TestCase):
    """Verify Write-If-Missing persistence, DOM upgrades, and provenance."""

    @staticmethod
    def _make_paths(tmp_dir: str) -> Any:
        """Create isolated WorkspacePaths inside a resolved temp directory."""
        root = Path(tmp_dir).resolve() / "a" / "b" / "c" / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.WorkspacePaths(
            projects_root=root,
            environ={"EXTERNAL_DRIVE_PATH": "/Volumes/UnmountedDrive_Test"},
        )

    def test_archiveChat_missing(self) -> None:
        """Verify Write-If-Missing preserves existing files and backfills gaps."""
        self.assertTrue(
            issubclass(gemini.GeminiChatMirrorStore, store.ChatMirrorStore)
        )
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(tmp)
            m_store = gemini.GeminiChatMirrorStore(paths=paths, account="wade")
            self.assertTrue((paths.data_dir() / ".gitignore").is_file())
            res1 = m_store.archive_chat({
                "chat_id": "arch_chat_01",
                "title": "Original Architectural Chat",
                "capture_source": "gemx_harvest",
                "turns": [
                    {
                        "turn_index": 1,
                        "prompt_markdown": "[HIGH]\nOriginal prompt T1",
                        "thinking_markdown": "- Original thought T1",
                        "response_markdown": "Original response T1",
                        "attachments": [{"filename": "seed_pack.txt", "approx_bytes": 412000}],
                    },
                    {
                        "turn_index": 2,
                        "prompt_markdown": "[MED]\nOriginal prompt T2",
                        "thinking_markdown": None,
                        "response_markdown": "Original response T2",
                    },
                ],
            })
            self.assertEqual(res1["turns_written"], 2)
            t1_dir = m_store.turn_mirror_dir("arch_chat_01", 1)
            t2_dir = m_store.turn_mirror_dir("arch_chat_01", 2)
            self.assertTrue((t1_dir / "thinking.md").is_file())
            self.assertFalse((t2_dir / "thinking.md").is_file())
            res2 = m_store.archive_chat({
                "chat_id": "arch_chat_01",
                "capture_source": "gemx_live",
                "sprint_id": "sprint-3b",
                "account_email": "wade@hq.example.com",
                "turns": [
                    {"turn_index": 1, "prompt_markdown": "MUTATED PROMPT IGNORED", "thinking_markdown": "MUTATED THOUGHT IGNORED", "response_markdown": "MUTATED RESPONSE IGNORED"},
                    {"turn_index": 2, "prompt_markdown": "MUTATED T2 PROMPT", "thinking_markdown": "- Backfilled T2 thoughts!", "thought_duration_sec": 8.4, "response_markdown": "MUTATED T2 RESPONSE"},
                    {"turn_index": 3, "prompt_markdown": "[MED]\nAppended prompt T3", "thinking_markdown": "- Thought T3", "response_markdown": "Appended response T3"},
                ],
            })
            self.assertEqual(res2["turns_written"], 1)
            self.assertEqual(res2["turns_backfilled"], 2)
            self.assertEqual(res2["turn_count"], 3)
            self.assertEqual((t1_dir / "prompt.md").read_text(encoding="utf-8").strip(), "[HIGH]\nOriginal prompt T1")
            self.assertEqual((t1_dir / "response.md").read_text(encoding="utf-8").strip(), "Original response T1")
            self.assertEqual((t2_dir / "thinking.md").read_text(encoding="utf-8").strip(), "- Backfilled T2 thoughts!")

    def test_archiveChat_idempotent(self) -> None:
        """Skip all existing turns cleanly on repeated archive_chat calls."""
        with tempfile.TemporaryDirectory() as tmp:
            m_store = gemini.GeminiChatMirrorStore(
                paths=self._make_paths(tmp), account="wade"
            )
            turns = [
                {
                    "turn_index": idx,
                    "prompt_markdown": f"[MED]\nPrompt T{idx}",
                    "thinking_markdown": f"- Thought T{idx}",
                    "response_markdown": f"Response T{idx}",
                }
                for idx in (1, 2, 3)
            ]
            m_store.archive_chat({"chat_id": "arch_idem_01", "turns": turns})
            res = m_store.archive_chat(
                {
                    "chat_id": "arch_idem_01",
                    "turns": [
                        {"turn_index": 1, "prompt_markdown": "x", "response_markdown": "y"},
                        {"turn_index": 2, "prompt_markdown": "x", "response_markdown": "y"},
                        {"turn_index": 3, "prompt_markdown": "x", "response_markdown": "y"},
                    ],
                }
            )
            self.assertEqual(res["turns_skipped"], 3)
            self.assertEqual(res["turns_written"], 0)

    def test_archiveChat_upgrade(self) -> None:
        """Verify GemX DOM harvest upgrades lossy Takeout mirror response."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(tmp)
            inter = store.IntermediaryStore(paths, "wade")
            t_to = model.Turn(
                chat_id="upgrade_chat_01",
                timestamp_iso="2026-11-25T15:00:00Z",
                timestamp_utc="2026-11-25T15:00:00Z",
                timestamp_epoch=1795618800.0,
                date_ymd="2026-11-25",
                prompt=gemini.Prompt("[HIGH]\nCompare 800 VDC busway options"),
                response=model.Response("Flattened lossy Takeout HTML table text"),
                turn_index=1,
                snapshot_ids=["snap_nov30"],
                capture_source="google_takeout",
            )
            inter.upsertChats(
                [gemini.Chat(chat_id="upgrade_chat_01", account="wade", turns=[t_to])]
            )

            mirror = gemini.GeminiChatMirrorStore(paths=paths, account="wade")
            res_up = mirror.archive_chat(
                {
                    "chat_id": "upgrade_chat_01",
                    "capture_source": "gemx_harvest",
                    "turns": [
                        {
                            "turn_index": 1,
                            "prompt_markdown": (
                                "[HIGH]\nCompare 800 VDC busway options\n[WMC-KV t=1 pin=cfdfeb]"
                            ),
                            "thinking_markdown": "- Compare busway losses",
                            "response_markdown": "| Bus | Voltage |\n| --- | --- |\n| Overhead | 800 VDC |",
                        }
                    ],
                }
            )
            self.assertEqual(res_up["turns_backfilled"], 1)
            t1_dir = mirror.turn_mirror_dir("upgrade_chat_01", 1)
            r1_txt = (t1_dir / "response.md").read_text(encoding="utf-8")
            self.assertTrue("| Overhead | 800 VDC |" in r1_txt, r1_txt[:120])
            t1_json = json.loads((t1_dir / "turn.json").read_text(encoding="utf-8"))
            self.assertEqual(t1_json["date_ymd"], "2026-11-25")
            self.assertEqual(t1_json["capture_source"], "gemx_harvest")

    def test_archiveChat_backfill(self) -> None:
        """Verify Takeout backfills dates on harvest mirrors and flags conflicts."""
        ticks = "\x60" * 3
        dom_resp = (
            "Verified compacted clay ring dike elevation exempt under Alta Reg 205/1998:\n"
            f"{ticks}python\ndike_m = 2.35\n{ticks}"
        )
        with tempfile.TemporaryDirectory() as tmp:
            mirror = gemini.GeminiChatMirrorStore(
                paths=self._make_paths(tmp), account="wade"
            )
            mirror.archive_chat(
                {
                    "chat_id": "harvest_first_02",
                    "capture_source": "gemx_harvest",
                    "turns": [
                        {
                            "turn_index": 1,
                            "date_ymd": "2026-12-01",
                            "prompt_markdown": "[HIGH]\nCheck pond dike height",
                            "thinking_markdown": "- Check Alta Reg 205/1998",
                            "response_markdown": dom_resp,
                        }
                    ],
                }
            )
            to_dict = model.Turn(
                chat_id="harvest_first_02",
                timestamp_iso="2026-11-24T19:30:00Z",
                timestamp_utc="2026-11-24T19:30:00Z",
                timestamp_epoch=1795548600.0,
                date_ymd="2026-11-24",
                prompt=gemini.Prompt("[HIGH]\nCheck pond dike height"),
                response=model.Response(
                    "Completely different regenerated response about solar wind stow angles at night."
                ),
                turn_index=1,
                snapshot_ids=["snap_dec01"],
                capture_source="google_takeout",
            ).toDict()
            res_bf = mirror.archive_chat(
                {
                    "chat_id": "harvest_first_02",
                    "capture_source": "google_takeout",
                    "snapshot_ids": ["snap_dec01"],
                    "turns": [to_dict],
                }
            )
            self.assertEqual(res_bf["turns_backfilled"], 1)
            self.assertEqual(len(res_bf["conflicts"]), 1)
            hf_dir = mirror.turn_mirror_dir("harvest_first_02", 1)
            self.assertEqual(
                (hf_dir / "response.md").read_text(encoding="utf-8").strip(),
                dom_resp,
            )

    def test_archiveTurn_aborted(self) -> None:
        """Verify aborted turns write attempts/{MM}_aborted/ and deduplicate."""
        with tempfile.TemporaryDirectory() as tmp:
            m_store = gemini.GeminiChatMirrorStore(
                paths=self._make_paths(tmp), account="wade"
            )
            ab1 = m_store.archive_turn(
                {
                    "chat_id": "arch_chat_02",
                    "aborted": True,
                    "turn_index": 4,
                    "prompt_markdown": "[HIGH]\nLong turn",
                    "thinking_markdown": "- Halfway thought",
                    "response_markdown": "Partial stream before error...",
                    "error_text": "An error occurred.",
                }
            )
            self.assertTrue(ab1["aborted"])
            self.assertFalse(ab1["deduplicated"])
            ab_dup = m_store.archive_turn(
                {
                    "chat_id": "arch_chat_02",
                    "aborted": True,
                    "turn_index": 4,
                    "prompt_markdown": "[HIGH]\nLong turn",
                    "thinking_markdown": "- Halfway thought",
                    "response_markdown": "Partial stream before error...",
                }
            )
            self.assertTrue(ab_dup["deduplicated"])
            self.assertEqual(ab_dup["attempt_index"], 1)

    def test_archiveChat_tokens(self) -> None:
        """Persist prompt, thinking, response, and total tokens without torch."""
        tok_cls = workspace.GeminiTokenCounter
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(tmp)
            tok_path = paths.projects_root / tok_cls.WORKSPACE_CACHE_REL
            tok_path.parent.mkdir(parents=True, exist_ok=True)
            tok_path.write_text('{"ok": true}', encoding="utf-8")

            class _StubTok:
                def encode(self, txt: str, add_special_tokens: bool = False) -> object:
                    return type("_E", (), {"ids": [w for w in txt.split() if w]})()

            stub_cnt = tok_cls(
                projects_root=paths.projects_root,
                tokenizer_path=tok_path,
                tokenizer_loader=lambda _p: _StubTok(),
            )
            with mock.patch.dict(
                sys.modules, {"torch": None, "transformers": None}
            ), mock.patch.object(tok_cls, "get_default", return_value=stub_cnt):
                mirror = gemini.GeminiChatMirrorStore(paths=paths, account="wade")
                res = mirror.archive_chat(
                    {
                        "chat_id": "harvest_tok_demo",
                        "title": "Token Harvest Test",
                        "turns": [
                            {
                                "turn_index": 1,
                                "prompt_markdown": "alpha beta",
                                "thinking_markdown": "gamma delta epsilon",
                                "response_markdown": "zeta eta theta iota",
                            }
                        ],
                    }
                )
                self.assertEqual(res["total_tokens"], 9)
                self.assertEqual(
                    res["token_count_source"], tok_cls.SOURCE_RUST_TOKENIZER
                )

    def test_archiveChat_unclip(self) -> None:
        """Verify clipped GemX prompt.md upgrades without losing DOM code."""
        ticks = "\x60" * 3
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(tmp)
            mirror = gemini.GeminiChatMirrorStore(paths=paths, account="wade")
            mirror.archive_chat(
                {
                    "chat_id": "clip_mirror_01",
                    "capture_source": "gemx_harvest",
                    "turns": [
                        {
                            "turn_index": 1,
                            "date_ymd": "2026-12-01",
                            "prompt_markdown": "anger danger danger check the 800 VDC breaker trip curve",
                            "thinking_markdown": "- Verify breaker trip curve",
                            "response_markdown": f"{ticks}python\ntrip_ms = 0.004\n{ticks}",
                        }
                    ],
                }
            )
            to_turn = model.Turn(
                chat_id="clip_mirror_01",
                timestamp_iso="2026-11-29T09:00:00Z",
                timestamp_utc="2026-11-29T09:00:00Z",
                timestamp_epoch=1795942800.0,
                date_ymd="2026-11-29",
                prompt=gemini.Prompt(
                    "[HIGH]\ndanger danger danger check the 800 VDC breaker trip curve"
                ),
                response=model.Response("trip_ms = 0.004 flattened takeout"),
                turn_index=1,
                snapshot_ids=["snap_dec01"],
                capture_source="google_takeout",
            ).toDict()
            res = mirror.archive_chat(
                {
                    "chat_id": "clip_mirror_01",
                    "capture_source": "google_takeout",
                    "turns": [to_turn],
                }
            )
            self.assertEqual(res["turns_backfilled"], 1)
            t1_dir = mirror.turn_mirror_dir("clip_mirror_01", 1)
            self.assertEqual(
                (t1_dir / "prompt.md").read_text(encoding="utf-8").strip(),
                "[HIGH]\ndanger danger danger check the 800 VDC breaker trip curve",
            )
            r_txt = (t1_dir / "response.md").read_text(encoding="utf-8")
            self.assertTrue(f"{ticks}python" in r_txt, r_txt[:80])

    def test_archiveTurn_hydrate(self) -> None:
        """Verify Takeout intermediary chats hydrate into mirrors cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(tmp)
            inter = store.IntermediaryStore(paths, "wade")
            t1 = model.Turn(
                chat_id="takeout_prior",
                timestamp_iso="2026-11-26T12:00:00Z",
                timestamp_utc="2026-11-26T12:00:00Z",
                timestamp_epoch=1795694400.0,
                date_ymd="2026-11-26",
                prompt=gemini.Prompt("Prior Takeout T1"),
                response=model.Response("Prior response T1"),
                turn_index=1,
            )
            inter.upsertChats(
                [gemini.Chat(chat_id="takeout_prior", account="wade", turns=[t1])]
            )
            mirror = gemini.GeminiChatMirrorStore(paths=paths, account="wade")
            res = mirror.archive_turn(
                {
                    "chat_id": "takeout_prior",
                    "turn_index": 2,
                    "prompt_markdown": "Live T2",
                    "response_markdown": "Live response T2",
                }
            )
            self.assertEqual(res["turn_count"], 2)

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify store.ChatMirrorStore honors <=90L AST method granularity."""
        src_file = Path(inspect.getsourcefile(store.ChatMirrorStore) or "")
        tree = ast.parse(src_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.end_lineno
            ):
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 90, node.name
                )

    def test_archiveChat_symlink(self) -> None:
        """Verify archive_chat creates lexical relative direct mirror symlink."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(tmp)
            writer = gemini.GeminiChatMirrorStore(
                paths=paths, account="operator@example.com"
            )
            res = writer.archive_chat(
                {
                    "chat_id": "sym_chat_01",
                    "title": "Direct Symlink Lookup Chat",
                    "turns": [
                        {
                            "turn_index": 1,
                            "prompt_markdown": "[MED]\nPing symlink",
                            "response_markdown": "Pong symlink",
                        }
                    ],
                }
            )
            self.assertEqual(
                res["direct_chat_json"],
                "qs/data/gemini/mirrors/sym_chat_01/chat.json",
            )
            direct_link = writer.direct_chat_mirror_path("sym_chat_01")
            self.assertTrue(direct_link.is_symlink())
            self.assertFalse(Path(os.readlink(direct_link)).is_absolute())

            other = gemini.GeminiChatMirrorStore(paths=paths, account="other")
            loaded = other.load_mirrored_chat("sym_chat_01")
            assert loaded is not None
            self.assertEqual(loaded.title(), "Direct Symlink Lookup Chat")

    def test_syncDirectLink(self) -> None:
        """Verify sync_direct_mirror_link writes JSON pointer on OSError."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(tmp)
            writer = gemini.GeminiChatMirrorStore(paths=paths, account="wade")
            with mock.patch("os.symlink", side_effect=OSError("disabled")):
                writer.archive_chat(
                    {
                        "chat_id": "ptr_chat_01",
                        "title": "Pointer Fallback Chat",
                        "turns": [
                            {"turn_index": 1, "prompt_markdown": "Q", "response_markdown": "A"}
                        ],
                    }
                )
            direct_file = writer.direct_chat_mirror_path("ptr_chat_01")
            self.assertFalse(direct_file.is_symlink())
            ptr_doc = json.loads(direct_file.read_text(encoding="utf-8"))
            self.assertTrue("canonical_rel_path" in ptr_doc, list(ptr_doc))

            reader = gemini.GeminiChatMirrorStore(paths=paths, account="other")
            loaded = reader.load_mirrored_chat("ptr_chat_01")
            assert loaded is not None
            self.assertEqual(loaded.title(), "Pointer Fallback Chat")

    def test_buildTurnPayload_stopwatch(self) -> None:
        """Verify Write-If-Missing backfill persists 4-phase stopwatch ms."""
        with tempfile.TemporaryDirectory() as tmp:
            m_store = gemini.GeminiChatMirrorStore(
                paths=self._make_paths(tmp), account="wade"
            )
            m_store.archive_turn(
                {
                    "chat_id": "sw_mirror_01",
                    "turn_index": 1,
                    "prompt_markdown": "[MED]\nInitial harvest",
                    "response_markdown": "Settled response",
                    "capture_source": "gemx_harvest",
                }
            )
            res_bf = m_store.archive_turn(
                {
                    "chat_id": "sw_mirror_01",
                    "turn_index": 1,
                    "prompt_markdown": "[MED]\nInitial harvest",
                    "response_markdown": "Settled response",
                    "capture_source": "gemx_live",
                    "stopwatch": {
                        "staged_at_ms": 2000,
                        "sent_at_ms": 2400,
                        "first_chunk_at_ms": 4400,
                        "completed_at_ms": 9400,
                    },
                }
            )
            self.assertEqual(res_bf["turns_backfilled"], 1)
            loaded = m_store.load_mirrored_chat("sw_mirror_01")
            assert loaded is not None
            self.assertEqual(loaded.turns[0].ttft_ms, 2000)
            self.assertEqual(loaded.turns[0].turn_wall_ms, 7400)

    def test_archiveChat_provenance(self) -> None:
        """Verify archive_turn and archive_chat preserve 3-source provenance."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(tmp)
            t_to = model.Turn(
                chat_id="prov_mirror_01",
                timestamp_iso="2026-12-06T18:00:00.125Z",
                timestamp_utc="2026-12-06T18:00:00.125Z",
                timestamp_epoch=1796647200.125,
                date_ymd="2026-12-06",
                prompt=gemini.Prompt("[HIGH]\nVerify turn provenance"),
                response=model.Response("Summary:\n\n- .\n- Grounded."),
                turn_index=1,
                cell_sha256="ee" * 32,
                snapshot_ids=["snap_20261206"],
                capture_source="google_takeout",
            )
            store.IntermediaryStore(paths, "wade").upsertChats(
                [gemini.Chat(chat_id="prov_mirror_01", account="wade", turns=[t_to])],
                snapshot_id="snap_20261206",
            )
            m_store = gemini.GeminiChatMirrorStore(paths=paths, account="wade")
            m_store.archive_turn({
                "chat_id": "prov_mirror_01",
                "turn_index": 1,
                "prompt_markdown": "[HIGH]\nVerify turn provenance",
                "thinking_markdown": "- Inspect live turn",
                "response_markdown": "Summary:\n\n- Unredacted.\n- Grounded.",
                "stopwatch": {
                    "staged_at_ms": 1000, "sent_at_ms": 1300,
                    "first_chunk_at_ms": 3300, "completed_at_ms": 7300,
                },
            })
            m_store.archive_chat({
                "chat_id": "prov_mirror_01",
                "capture_source": "gemx_harvest",
                "turns": [{
                    "turn_index": 1,
                    "prompt_markdown": "erify turn provenance",
                    "thinking_markdown": "- Inspect live turn",
                    "response_markdown": "Summary:\n\n- Unredacted.\n- Grounded.",
                }],
            })
            prov_doc = store.ProvenanceStore(paths=paths, account="wade").loadProv(
                "prov_mirror_01"
            )
            assert prov_doc is not None
            self.assertEqual(
                prov_doc["sources_present"],
                ["gemx_harvest", "gemx_live", "google_takeout"],
            )
            flags = prov_doc["turns"][0]["anomaly_flags"]
            self.assertTrue("takeout_citation_redacted" in flags, flags)
            self.assertTrue("clipped_prompt_restored" in flags, flags)


if __name__ == "__main__":
    unittest.main()
