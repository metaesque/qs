#!/usr/bin/env python3
"""Unit tests for mxy.qs.web.OverviewBuilder."""

from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import web  # noqa: E402  # OverviewBuilder
from mxy.qs.takeout.gemini import model, store  # noqa: E402  # Chat, Prompt, Response, Turn, ChatMirrorStore, IntermediaryStore


class TestOverviewBuilder(unittest.TestCase):
    """Verify OverviewBuilder camelCase API, source coverage, and daily volume."""

    @staticmethod
    def _make_paths(tmp_dir: str) -> qs.Paths:
        """Create isolated Paths in a resolved temporary workspace."""
        root = Path(tmp_dir).resolve() / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    def test_resolveSources(self) -> None:
        """Verify resolveSources merges header sources and Takeout snapshots."""
        srcs = web.OverviewBuilder.resolveSources(
            {"capture_source": "gemx_harvest", "snapshot_ids": ["20261206"]},
            {"sources_present": ["gemx_live", "gemx_harvest"]},
        )
        self.assertEqual(srcs, ["gemx_harvest", "gemx_live", "google_takeout"])

    def test_loadProvMap(self) -> None:
        """Verify loadProvMap and loadThinkingMap index mirror and Tier-2 data."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(tmp)
            mirror = store.ChatMirrorStore(paths=paths, account="wade")
            mirror.archiveTurn(
                {
                    "chat_id": "ov_prov_1",
                    "turn_index": 1,
                    "prompt_markdown": "[HIGH]\nCheck provenance map",
                    "thinking_markdown": "- Inspect map",
                    "response_markdown": "Verified.",
                }
            )
            builder = web.OverviewBuilder(
                paths=paths, clockFn=lambda: 1796665000.0
            )
            pmap = builder.loadProvMap("wade")
            tmap = builder.loadThinkingMap("wade")
            self.assertTrue("ov_prov_1" in pmap)
            self.assertTrue(
                "gemx_live" in pmap["ov_prov_1"]["sources_present"]
            )
            self.assertEqual(tmap.get("ov_prov_1"), 1)

    def test_collectDailyVol(self) -> None:
        """Verify collectDailyVol filters by provider and bounds max_days."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            c_gem = model.Chat(
                chat_id="ov_gem",
                account="wade",
                provider="gemini",
                turns=[
                    model.Turn(
                        chat_id="ov_gem",
                        timestamp_iso="2026-12-05T10:00:00Z",
                        timestamp_utc="2026-12-05T10:00:00Z",
                        timestamp_epoch=1796464800.0,
                        date_ymd="2026-12-05",
                        prompt=model.Prompt("Gem prompt"),
                        response=model.Response("Gem reply"),
                        thinking_markdown="- Gem thought",
                    )
                ],
            )
            c_cld = model.Chat(
                chat_id="ov_cld",
                account="wade",
                provider="claude",
                turns=[
                    model.Turn(
                        chat_id="ov_cld",
                        timestamp_iso="2026-12-06T11:00:00Z",
                        timestamp_utc="2026-12-06T11:00:00Z",
                        timestamp_epoch=1796554800.0,
                        date_ymd="2026-12-06",
                        prompt=model.Prompt("Claude prompt"),
                        response=model.Response("Claude reply"),
                        provider="claude",
                    )
                ],
            )
            istore.upsertChats([c_gem, c_cld])

            builder = web.OverviewBuilder(paths=paths)
            all_days = builder.collectDailyVol(["wade"], provider_filter="all")
            self.assertEqual(
                [d["date_ymd"] for d in all_days],
                ["2026-12-05", "2026-12-06"],
            )
            self.assertEqual(all_days[0]["thinking_turns"], 1)

            cld_days = builder.collectDailyVol(
                ["wade"], provider_filter="claude"
            )
            self.assertEqual(
                [d["date_ymd"] for d in cld_days], ["2026-12-06"]
            )

    def test_buildOverview(self) -> None:
        """Verify buildOverview aggregates 3-source coverage and thinking."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(tmp)
            inter = store.IntermediaryStore(paths, "wade")
            inter.upsertChats(
                [
                    model.Chat(
                        chat_id="ov_three",
                        account="wade",
                        title="qs: Sprint QS-TEST Overview",
                        sprint_id="QS-TEST",
                        turns=[
                            model.Turn(
                                chat_id="ov_three",
                                timestamp_iso="2026-12-06T15:00:00Z",
                                timestamp_utc="2026-12-06T15:00:00Z",
                                timestamp_epoch=1796636400.0,
                                date_ymd="2026-12-06",
                                prompt=model.Prompt(
                                    "# Sprint QS-TEST: Overview\nVerify"
                                ),
                                response=model.Response("Turn 1 takeout."),
                                snapshot_ids=["20261206"],
                                capture_source="google_takeout",
                            )
                        ],
                    )
                ],
                snapshot_id="20261206",
            )
            mirror = store.ChatMirrorStore(paths=paths, account="wade")
            mirror.archiveTurn(
                {
                    "chat_id": "ov_three",
                    "turn_index": 1,
                    "prompt_markdown": "# Sprint QS-TEST: Overview\nVerify",
                    "thinking_markdown": "- Live thought",
                    "response_markdown": "Turn 1 live.",
                }
            )
            mirror.archiveChat(
                {
                    "chat_id": "ov_three",
                    "capture_source": "gemx_harvest",
                    "turns": [
                        {
                            "turn_index": 1,
                            "prompt_markdown": "# Sprint QS-TEST: Overview\nVerify",
                            "thinking_markdown": "- Live thought",
                            "response_markdown": "Turn 1 harvest.",
                        }
                    ],
                }
            )

            ov = web.OverviewBuilder(
                paths=paths, clockFn=lambda: 1796665000.0
            ).buildOverview()
            self.assertEqual(ov["totals"]["chat_count"], 1)
            self.assertEqual(ov["totals"]["turn_count"], 1)
            self.assertEqual(ov["source_coverage"]["three_source_chats"], 1)
            self.assertEqual(ov["source_coverage"]["multi_source_chats"], 1)
            self.assertEqual(
                ov["source_coverage"]["provenance_tracked_chats"], 1
            )
            self.assertEqual(ov["thinking_coverage"]["chats_with_thinking"], 1)
            self.assertEqual(
                ov["thinking_coverage"]["chat_coverage_pct"], 100.0
            )
            self.assertEqual(ov["by_provider"]["gemini"]["chat_count"], 1)
            self.assertEqual(len(ov["recent_chats"]), 1)
            self.assertTrue(ov["recent_chats"][0]["has_provenance"])


if __name__ == "__main__":
    unittest.main()
