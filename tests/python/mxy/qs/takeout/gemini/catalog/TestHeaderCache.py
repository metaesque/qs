#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.catalog.HeaderCache."""

import ast
import inspect
import io
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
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
from mxy.core import workspace  # noqa: E402  # AtomicFileWriter
from mxy.qs import takeout  # noqa: E402  # ProgressReporter
from mxy.qs.takeout.gemini import catalog  # noqa: E402  # HeaderCache
from mxy.qs.takeout.gemini import model  # noqa: E402  # Chat, Prompt, Response, Turn
from mxy.qs.takeout.gemini import store  # noqa: E402  # ChatMirrorStore, IntermediaryStore


class TestHeaderCache(unittest.TestCase):
    """Verify warm header persistence, cross-store hydration, and stats."""

    def test_sourceFlag(self) -> None:
        """Verify 1-char source flags and collision-free account codes."""
        hc = catalog.HeaderCache
        self.assertEqual(hc.sourceFlag(model.Turn.CAPTURE_GEMX_HARVEST), "H")
        self.assertEqual(hc.sourceFlag(model.Turn.CAPTURE_GEMX_LIVE), "L")
        self.assertEqual(hc.source_flag(model.Turn.CAPTURE_TAKEOUT), "T")
        codes = hc.assignAccountCodes(["metaxy", "metawade", "wade"])
        self.assertEqual(len(set(codes.values())), 3)
        self.assertEqual(codes["wade"], "w")

    def test_buildHeaderChat(self) -> None:
        """Verify buildHeaderChat matches buildHeaderFromRaw with artifacts."""
        hc = catalog.HeaderCache
        ticks = "\x60" * 5
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = qs.Paths(projectsRoot=root, environ={})
            paths.bundlesDir().mkdir(parents=True, exist_ok=True)
            (paths.bundlesDir() / "chat_c111222233334444_digest.md").write_text(
                "# Digest\n", encoding="utf-8"
            )
            a_dir = paths.chatAnalysisDir("c111222233334444")
            a_dir.mkdir(parents=True, exist_ok=True)
            (a_dir / "transcript.md").write_text("# Transcript\n", encoding="utf-8")

            d_map, t_map = hc.scanArtifactMaps(paths)
            turn = model.Turn(
                chat_id="c111222233334444",
                timestamp_iso="2026-12-01T12:00:00Z",
                timestamp_utc="2026-12-01T12:00:00Z",
                timestamp_epoch=1796126400.0,
                date_ymd="2026-12-01",
                prompt=model.Prompt(
                    "# Sprint 3C-R4: Catalog Filters\nExecute sprint_id: '3C-R4'."
                ),
                response=model.Response(
                    f"Blueprint ready.\n\n{ticks}text\n[SPRINT]\n{{}}\n[/SPRINT]\n{ticks}"
                ),
                turn_index=1,
            )
            chat = model.Chat(
                chat_id="c111222233334444", account="wade", turns=[turn]
            )
            from_chat = hc.buildHeaderChat(
                paths,
                "wade",
                chat,
                1796126400.0,
                0.0,
                digest_info=d_map.get("c111222233334444"),
                transcript_info=t_map.get("c111222233334444"),
            )
            from_raw = hc.buildHeaderFromRaw(
                paths,
                "wade",
                chat.chat_id,
                chat.toDict(),
                1796126400.0,
                0.0,
                digest_info=d_map.get("c111222233334444"),
                transcript_info=t_map.get("c111222233334444"),
            )
            self.assertEqual(from_chat, from_raw)
            self.assertEqual(from_chat["archetype"], "sprint")
            self.assertEqual(from_chat["sprint_id"], "3C-R4")
            self.assertTrue(from_chat["has_artifact"])

    def test_loadHeadersStats(self) -> None:
        """Verify zero-hydration misses, RO Seatbelt safety, and warm hits."""
        hc = catalog.HeaderCache
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
            paths = qs.Paths(projectsRoot=root, environ={})
            istore = store.IntermediaryStore(paths, "wade")
            rd_chat = model.Chat(
                chat_id="d222333344445555",
                account="wade",
                title="HCIP 800 VDC Busbar Sizing",
                turns=[
                    model.Turn(
                        chat_id="d222333344445555",
                        timestamp_iso="2026-12-02T09:00:00Z",
                        timestamp_utc="2026-12-02T09:00:00Z",
                        timestamp_epoch=1796202000.0,
                        date_ymd="2026-12-02",
                        prompt=model.Prompt("Evaluate HCIP SE 30 busbar."),
                        response=model.Response("Verified margin."),
                        turn_index=1,
                    )
                ],
            )
            istore.upsertChats([rd_chat])
            mirror = store.ChatMirrorStore(paths=paths, account="wade")
            mirror.archiveTurn(
                {
                    "chat_id": "e333444455556666",
                    "account": "wade",
                    "sprint_id": "2E-5",
                    "turn_index": 1,
                    "timestamp_epoch": 1796205600.0,
                    "timestamp_utc": "2026-12-02T10:00:00Z",
                    "date_ymd": "2026-12-02",
                    "prompt_markdown": "### AUTO-SPRINT BATCH B1",
                    "response_markdown": "Batch B1 complete.",
                },
                sync_intermediary=False,
            )

            with (
                patch.object(
                    model.Chat,
                    "fromDict",
                    side_effect=AssertionError("Chat.fromDict forbidden"),
                ),
                patch.object(
                    workspace.AtomicFileWriter,
                    "write_json_atomic",
                    side_effect=PermissionError("RO Seatbelt"),
                ),
            ):
                ro_hdrs, ro_stats = hc.loadHeadersStats(paths, ["wade"])
            self.assertEqual(len(ro_hdrs), 2)
            self.assertEqual(ro_stats["persisted"], 0)

            rw_hdrs, rw_stats = hc.loadHeadersStats(paths, ["wade"])
            self.assertEqual(rw_stats["persisted"], 1)
            self.assertEqual(len(rw_hdrs), 2)
            _, hit_stats = hc.load_headers_with_stats(paths, ["wade"])
            self.assertEqual(hit_stats["cache_hits"], 2)

            hydrated = hc.hydrateChat(paths, "wade", "e333444455556666")
            assert hydrated is not None
            self.assertEqual(len(hydrated.turns), 1)

    def test_loadHeaders(self) -> None:
        """Emit indented cold-scan sub-phase progress and silence warm loads."""
        hc = catalog.HeaderCache
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
            paths = qs.Paths(projectsRoot=root, environ={})
            istore = store.IntermediaryStore(paths, "wade")
            chats = [
                model.Chat(
                    chat_id=f"f44455556666777{i}",
                    account="wade",
                    title=f"Cold Header Chat {i}",
                    turns=[
                        model.Turn(
                            chat_id=f"f44455556666777{i}",
                            timestamp_iso="2026-12-05T10:00:00Z",
                            timestamp_utc="2026-12-05T10:00:00Z",
                            timestamp_epoch=1796532000.0 + i,
                            date_ymd="2026-12-05",
                            prompt=model.Prompt("Check header cache."),
                            response=model.Response("Verified."),
                            turn_index=1,
                        )
                    ],
                )
                for i in range(3)
            ]
            istore.upsertChats(chats)

            cold_clock = iter([0.0, 0.8, 1.7, 3.9, 4.0])
            cold_buf = io.StringIO()
            cold_rep = takeout.ProgressReporter.forStdout(
                stage="pack",
                stream=cold_buf,
                clock_fn=lambda: next(cold_clock, 4.0),
            )
            loaded = hc.loadHeaders(paths, ["wade"], progress=cold_rep)
            self.assertEqual(len(loaded), 3)
            cold_out = cold_buf.getvalue()
            self.assertTrue("  - [" in cold_out, cold_out)
            self.assertTrue("Scanning catalog headers" in cold_out, cold_out)

            warm_buf = io.StringIO()
            warm_rep = takeout.ProgressReporter.forStdout(
                stage="pack", stream=warm_buf, clock_fn=lambda: 10.0
            )
            hc.loadHeaders(paths, ["wade"], progress=warm_rep)
            self.assertEqual(warm_buf.getvalue(), "")

    def test_patchTitle(self) -> None:
        """Patch title and file signatures in catalog_headers.json keeping warm hits."""
        hc = catalog.HeaderCache
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
            paths = qs.Paths(projectsRoot=root, environ={})
            m_store = store.ChatMirrorStore(paths=paths, account="wade")
            m_store.archiveChat(
                {
                    "chat_id": "c_patch01",
                    "title": "Initial Title",
                    "turns": [
                        {
                            "turn_index": 1,
                            "timestamp_utc": "2026-12-21T10:00:00Z",
                            "prompt_markdown": "Inspect inverter bus",
                            "response_markdown": "Inverter bus verified.",
                        }
                    ],
                }
            )
            _, warm_stats = hc.loadHeadersStats(paths, ["wade"])
            self.assertEqual(warm_stats["persisted"], 1)
            m_store.updateChatTitle("c_patch01", "hcip: Inverter Bus")
            with patch.object(
                model.Chat,
                "fromDict",
                side_effect=AssertionError("Chat.fromDict forbidden in patchTitle"),
            ):
                patched = hc.patchTitle(paths, "wade", "c_patch01", "hcip: Inverter Bus")
            self.assertTrue(patched["ok"])
            self.assertTrue(patched["updated"])
            self.assertTrue(patched["cache_hit"])
            hdrs, hit_stats = hc.loadHeadersStats(paths, ["wade"])
            self.assertEqual(hit_stats["cache_hits"], 1)
            self.assertEqual(hit_stats["cache_misses"], 0)
            self.assertEqual(hdrs[0]["title"], "hcip: Inverter Bus")

    def test_buildStatsSummary(self) -> None:
        """Verify per-provider stats synthesis and AST class/method bounds."""
        hc = catalog.HeaderCache
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = qs.Paths(projectsRoot=root, environ={})
            self.assertIsNone(hc.buildStatsSummary(paths, "missing_acct"))
            istore = store.IntermediaryStore(paths, "wade")
            c_gem = model.Chat(
                chat_id="c_stat_gem",
                account="wade",
                turns=[
                    model.Turn(
                        chat_id="c_stat_gem",
                        timestamp_iso="2026-12-06T10:00:00Z",
                        timestamp_utc="2026-12-06T10:00:00Z",
                        timestamp_epoch=1796618400.0,
                        date_ymd="2026-12-06",
                        prompt=model.Prompt("Gemini turn"),
                        response=model.Response("Gemini reply"),
                        turn_index=1,
                    )
                ],
            )
            c_gpt = model.Chat(
                chat_id="c_stat_gpt",
                account="wade",
                provider="chatgpt",
                turns=[
                    model.Turn(
                        chat_id="c_stat_gpt",
                        timestamp_iso="2026-12-06T11:00:00Z",
                        timestamp_utc="2026-12-06T11:00:00Z",
                        timestamp_epoch=1796622000.0,
                        date_ymd="2026-12-06",
                        prompt=model.Prompt("ChatGPT turn"),
                        response=model.Response("ChatGPT reply"),
                        turn_index=1,
                        provider="chatgpt",
                    )
                ],
            )
            istore.upsertChats([c_gem, c_gpt])
            summary = hc.buildStatsSummary(paths, "wade")
            assert summary is not None
            self.assertEqual(
                summary["totals"]["provider_counts"],
                {"chatgpt": 1, "gemini": 1},
            )

        src_text = Path(inspect.getsourcefile(hc) or "").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(src_text)
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 650, node.name
                )
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.end_lineno:
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 65, node.name
                )


if __name__ == "__main__":
    unittest.main()
