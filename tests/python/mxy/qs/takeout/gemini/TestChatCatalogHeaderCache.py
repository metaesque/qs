#!/usr/bin/env python3
"""Unit tests for ChatCatalogHeaderCache warm headers, archetype caching, and stats."""

import ast
import inspect
import json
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

from mxy import qs  # noqa: E402  # WorkspacePaths
from mxy.core import workspace  # noqa: E402  # AtomicFileWriter
from mxy.qs.takeout import gemini  # noqa: E402  # ChatCatalogHeaderCache
from mxy.qs.takeout.gemini import catalog, model, store  # noqa: E402  # HeaderCache, Chat, Prompt, Response, Turn, ChatMirrorStore, IntermediaryStore


class TestChatCatalogHeaderCache(unittest.TestCase):
    """Verify atomic header caching, cached archetype/sprint_id, and stats."""

    def test_sourceFlag(self) -> None:
        """Verify ChatCatalogHeaderCache subclass parity and 1-char source flags."""
        hc = gemini.ChatCatalogHeaderCache
        self.assertTrue(issubclass(hc, catalog.HeaderCache))
        self.assertEqual(hc.source_flag(model.Turn.CAPTURE_GEMX_HARVEST), "H")
        self.assertEqual(hc.source_flag(model.Turn.CAPTURE_GEMX_LIVE), "L")
        self.assertEqual(hc.source_flag(model.Turn.CAPTURE_TAKEOUT), "T")

    def test_assignAccountCodes(self) -> None:
        """Assign deterministic collision-free 1-char account codes."""
        codes = gemini.ChatCatalogHeaderCache.assign_account_codes(
            ["metaxy", "metawade", "wade"]
        )
        self.assertEqual(len(set(codes.values())), 3)
        self.assertEqual(codes["wade"], "w")

    def test_buildHeaderChat(self) -> None:
        """Verify build_header_from_chat populates archetype and artifacts."""
        hc = gemini.ChatCatalogHeaderCache
        ticks = "\x60" * 5
        with tempfile.TemporaryDirectory() as tmp:
            root = (Path(tmp) / "projects").resolve()
            paths = qs.WorkspacePaths(projects_root=root, environ={})
            paths.bundles_dir().mkdir(parents=True, exist_ok=True)
            (paths.bundles_dir() / "chat_c111222233334444_digest.md").write_text(
                "# Digest\n", encoding="utf-8"
            )
            a_dir = paths.chat_analysis_dir("c111222233334444")
            a_dir.mkdir(parents=True, exist_ok=True)
            (a_dir / "transcript.md").write_text("# Transcript\n", encoding="utf-8")

            d_map, t_map = hc.scan_artifact_maps(paths)
            s_turn = model.Turn(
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
            s_chat = model.Chat(
                chat_id="c111222233334444", account="wade", turns=[s_turn]
            )
            hdr = hc.build_header_from_chat(
                paths,
                "wade",
                s_chat,
                1796126400.0,
                0.0,
                digest_info=d_map.get("c111222233334444"),
                transcript_info=t_map.get("c111222233334444"),
            )
            self.assertEqual(hdr["archetype"], "sprint")
            self.assertEqual(hdr["sprint_id"], "3C-R4")
            self.assertTrue(hdr["is_bundled"] and hdr["has_transcript"])

    def test_loadHeaders(self) -> None:
        """Verify warm header persistence, archetype caching, and reuse."""
        hc = gemini.ChatCatalogHeaderCache
        with tempfile.TemporaryDirectory() as tmp:
            root = (Path(tmp) / "projects").resolve()
            paths = qs.WorkspacePaths(projects_root=root, environ={})
            istore = store.IntermediaryStore(paths, "wade")
            rd_turn = model.Turn(
                chat_id="d222333344445555",
                timestamp_iso="2026-12-02T09:00:00Z",
                timestamp_utc="2026-12-02T09:00:00Z",
                timestamp_epoch=1796202000.0,
                date_ymd="2026-12-02",
                prompt=model.Prompt("Evaluate HCIP SE 30 busbar ampacity."),
                response=model.Response("Verified ampacity margin."),
                turn_index=1,
            )
            istore.upsertChats(
                [model.Chat("d222333344445555", account="wade", turns=[rd_turn])]
            )
            mirror = store.ChatMirrorStore(paths=paths, account="wade")
            mirror.archiveTurn(
                {
                    "chat_id": "e333444455556666",
                    "account": "wade",
                    "sprint_id": "2E-5",
                    "capture_source": model.Turn.CAPTURE_GEMX_LIVE,
                    "turn_index": 1,
                    "timestamp_epoch": 1796205600.0,
                    "timestamp_utc": "2026-12-02T10:00:00Z",
                    "date_ymd": "2026-12-02",
                    "prompt_markdown": "### AUTO-SPRINT BATCH B1\n- Sprint: 2E-5",
                    "response_markdown": "Batch B1 complete.",
                },
                sync_intermediary=False,
            )

            headers1, _ = hc.load_headers_with_stats(paths, ["wade"])
            self.assertEqual(len(headers1), 2)
            self.assertTrue(hc.cache_path(paths).is_file())
            by_id = {h["chat_id"]: h for h in hc.load_headers(paths, ["wade"])}
            self.assertEqual(by_id["d222333344445555"]["archetype"], "rd")
            self.assertEqual(by_id["e333444455556666"]["sprint_id"], "2E-5")

    def test_hydrateChat(self) -> None:
        """Hydrate a mirrored chat cleanly through ChatCatalogHeaderCache."""
        hc = gemini.ChatCatalogHeaderCache
        with tempfile.TemporaryDirectory() as tmp:
            root = (Path(tmp) / "projects").resolve()
            paths = qs.WorkspacePaths(projects_root=root, environ={})
            mirror = store.ChatMirrorStore(paths=paths, account="wade")
            mirror.archiveTurn(
                {
                    "chat_id": "e333444455556666",
                    "account": "wade",
                    "sprint_id": "2E-5",
                    "capture_source": model.Turn.CAPTURE_GEMX_LIVE,
                    "turn_index": 1,
                    "timestamp_epoch": 1796205600.0,
                    "timestamp_utc": "2026-12-02T10:00:00Z",
                    "date_ymd": "2026-12-02",
                    "prompt_markdown": "### AUTO-SPRINT BATCH B1\n- Sprint: 2E-5",
                    "response_markdown": "Batch B1 complete.",
                },
                sync_intermediary=False,
            )
            hydrated = hc.hydrate_chat(paths, "wade", "e333444455556666")
            assert hydrated is not None
            self.assertEqual(len(hydrated.turns), 1)

    def test_buildStatsSummary_basic(self) -> None:
        """Synthesize account stats summary and return None for missing account."""
        hc = gemini.ChatCatalogHeaderCache
        with tempfile.TemporaryDirectory() as tmp:
            root = (Path(tmp) / "projects").resolve()
            paths = qs.WorkspacePaths(projects_root=root, environ={})
            self.assertIsNone(hc.build_stats_summary(paths, "missing_acct"))
            istore = store.IntermediaryStore(paths, "wade")
            t1 = model.Turn(
                chat_id="f444555566667777",
                timestamp_iso="2026-12-02T15:00:00Z",
                timestamp_utc="2026-12-02T15:00:00Z",
                timestamp_epoch=1796223600.0,
                date_ymd="2026-12-02",
                prompt=model.Prompt("Compute stats."),
                response=model.Response("Stats computed."),
                turn_index=1,
            )
            istore.upsertChats(
                [model.Chat("f444555566667777", account="wade", turns=[t1])]
            )
            summary = hc.build_stats_summary(paths, "wade")
            assert summary is not None
            self.assertEqual(summary["totals"]["chat_count"], 1)

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify catalog.HeaderCache honors <=650L class and <=90L methods."""
        src = Path(inspect.getsourcefile(catalog.HeaderCache) or "").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(src)
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 650, node.name
                )
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.end_lineno:
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 90, node.name
                )

    def test_loadHeadersStats_seatbelt(self) -> None:
        """Verify zero Turn/Response hydration on misses and RO Seatbelt safety."""
        hc = gemini.ChatCatalogHeaderCache
        with tempfile.TemporaryDirectory() as tmp:
            root = (Path(tmp) / "projects").resolve()
            paths = qs.WorkspacePaths(projects_root=root, environ={})
            t1 = model.Turn(
                chat_id="a999888877776666",
                timestamp_iso="2026-12-04T01:00:00Z",
                timestamp_utc="2026-12-04T01:00:00Z",
                timestamp_epoch=1796346000.0,
                date_ymd="2026-12-04",
                prompt=model.Prompt("[HIGH]\nExecute Sprint P2."),
                response=model.Response("Completed.", emitted_files=["qs/lib/A.py"]),
                turn_index=1,
            )
            store.IntermediaryStore(paths, "wade").upsertChats(
                [
                    model.Chat(
                        "a999888877776666",
                        account="wade",
                        sprint_id="P2",
                        turns=[t1],
                    )
                ]
            )
            with (
                patch.object(
                    model.Chat, "fromDict", side_effect=AssertionError("forbidden")
                ),
                patch.object(
                    model.Turn, "fromDict", side_effect=AssertionError("forbidden")
                ),
                patch.object(
                    model.Response, "__init__", side_effect=AssertionError("forbidden")
                ),
                patch.object(
                    workspace.AtomicFileWriter,
                    "write_json_atomic",
                    side_effect=PermissionError("RO"),
                ),
            ):
                headers_ro, stats_ro = hc.load_headers_with_stats(paths, ["wade"])
            self.assertEqual(len(headers_ro), 1)
            self.assertEqual(stats_ro["persisted"], 0)
            self.assertEqual(headers_ro[0]["sprint_id"], "P2")

            _, stats_rw = hc.load_headers_with_stats(paths, ["wade"])
            self.assertEqual(stats_rw["persisted"], 1)
            _, stats_hit = hc.load_headers_with_stats(paths, ["wade"])
            self.assertEqual(stats_hit["cache_hits"], 1)

    def test_buildHeaderFromRaw(self) -> None:
        """Verify build_header_from_raw matches build_header_from_chat."""
        hc = gemini.ChatCatalogHeaderCache
        with tempfile.TemporaryDirectory() as tmp:
            root = (Path(tmp) / "projects").resolve()
            paths = qs.WorkspacePaths(projects_root=root, environ={})
            t1 = model.Turn(
                chat_id="b1234567890abcde",
                timestamp_iso="2026-12-04T02:00:00Z",
                timestamp_utc="2026-12-04T02:00:00Z",
                timestamp_epoch=1796349600.0,
                date_ymd="2026-12-04",
                prompt=model.Prompt("[HIGH]\nCheck HCIP 800 VDC busbar sizing."),
                response=model.Response("Verified.", emitted_files=["hcip/lib/Bus.py"]),
                turn_index=1,
            )
            chat = model.Chat("b1234567890abcde", account="wade", turns=[t1])
            self.assertEqual(
                hc.build_header_from_raw(
                    paths, "wade", chat.chat_id, chat.toDict(), 10.0, 0.0
                ),
                hc.build_header_from_chat(paths, "wade", chat, 10.0, 0.0),
            )

    def test_loadHeadersStats_provider(self) -> None:
        """Refresh warm cache entries lacking provider cleanly."""
        hc = gemini.ChatCatalogHeaderCache
        with tempfile.TemporaryDirectory() as tmp:
            root = (Path(tmp) / "projects").resolve()
            paths = qs.WorkspacePaths(projects_root=root, environ={})
            t1 = model.Turn(
                chat_id="c_claude_cache1",
                timestamp_iso="2026-12-06T12:00:00Z",
                timestamp_utc="2026-12-06T12:00:00Z",
                timestamp_epoch=1796625600.0,
                date_ymd="2026-12-06",
                prompt=model.Prompt("Analyze Claude provider refresh."),
                response=model.Response("Refreshed."),
                turn_index=1,
                provider="claude",
            )
            store.IntermediaryStore(paths, "wade").upsertChats(
                [
                    model.Chat(
                        "c_claude_cache1",
                        account="wade",
                        provider="claude",
                        turns=[t1],
                    )
                ]
            )
            hc.load_headers_with_stats(paths, ["wade"])
            cache_file = hc.cache_path(paths)
            raw_cache = json.loads(cache_file.read_text(encoding="utf-8"))
            raw_cache["entries"]["wade::c_claude_cache1"].pop("provider", None)
            cache_file.write_text(json.dumps(raw_cache), encoding="utf-8")

            refreshed, stats = hc.load_headers_with_stats(paths, ["wade"])
            self.assertEqual(stats["cache_misses"], 1)
            self.assertEqual(refreshed[0]["provider"], "claude")

    def test_buildStatsSummary_provider(self) -> None:
        """Aggregate per-provider chat and turn counts in build_stats_summary."""
        hc = gemini.ChatCatalogHeaderCache
        with tempfile.TemporaryDirectory() as tmp:
            root = (Path(tmp) / "projects").resolve()
            paths = qs.WorkspacePaths(projects_root=root, environ={})
            c_gem = model.Chat(
                "c_stat_gem1",
                account="wade",
                turns=[
                    model.Turn(
                        chat_id="c_stat_gem1",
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
                "c_stat_gpt1",
                account="wade",
                provider="chatgpt",
                turns=[
                    model.Turn(
                        chat_id="c_stat_gpt1",
                        timestamp_iso="2026-12-06T11:00:00Z",
                        timestamp_utc="2026-12-06T11:00:00Z",
                        timestamp_epoch=1796622000.0,
                        date_ymd="2026-12-06",
                        prompt=model.Prompt("ChatGPT turn one"),
                        response=model.Response("ChatGPT reply one"),
                        turn_index=1,
                        provider="chatgpt",
                    ),
                    model.Turn(
                        chat_id="c_stat_gpt1",
                        timestamp_iso="2026-12-06T11:05:00Z",
                        timestamp_utc="2026-12-06T11:05:00Z",
                        timestamp_epoch=1796622300.0,
                        date_ymd="2026-12-06",
                        prompt=model.Prompt("ChatGPT turn two"),
                        response=model.Response("ChatGPT reply two"),
                        turn_index=2,
                        provider="chatgpt",
                    ),
                ],
            )
            store.IntermediaryStore(paths, "wade").upsertChats([c_gem, c_gpt])
            summary = hc.build_stats_summary(paths, "wade")
            assert summary is not None
            self.assertEqual(
                summary["totals"]["provider_counts"], {"chatgpt": 1, "gemini": 1}
            )
            self.assertEqual(
                summary["totals"]["provider_turn_counts"],
                {"chatgpt": 2, "gemini": 1},
            )


if __name__ == "__main__":
    unittest.main()
