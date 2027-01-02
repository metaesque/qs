#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini_cfg.GeminiConfigStream."""

import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths, Stream
from mxy.qs import takeout  # noqa: E402  # ProgressReporter
from mxy.qs.takeout import gemini_cfg  # noqa: E402  # GeminiConfigStream


class TestGeminiConfigStream(unittest.TestCase):
    """Verify Takeout/Gemini discovery, Tier-1 compaction, replay, and diffs."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths inside a resolved temp directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _seedSnap(
        paths: qs.Paths,
        account: str,
        snap: str,
        gem_instr: str,
        *,
        sched_prompt: str = "Check daily HCIP queue.",
    ) -> Path:
        """Seed Takeout/Gemini with a Gem, Skill, Saved Info, and Schedule."""
        g_dir = paths.takeoutDir(account, snap) / "Gemini"
        (g_dir / "Gems").mkdir(parents=True, exist_ok=True)
        (g_dir / "Skills").mkdir(parents=True, exist_ok=True)
        (g_dir / "Saved Info").mkdir(parents=True, exist_ok=True)
        (g_dir / "Scheduled Actions").mkdir(parents=True, exist_ok=True)

        (g_dir / "Gems" / "peer.json").write_text(
            json.dumps(
                {
                    "id": "hcip_peer",
                    "name": "HCIP Peer",
                    "instructions": gem_instr,
                    "updated_at": f"{snap[:4]}-{snap[4:6]}-{snap[6:8]}T10:00:00Z",
                }
            ),
            encoding="utf-8",
        )
        (g_dir / "Skills" / "audit.md").write_text(
            "# Option 1B Auditor\nCheck class and method bounds.\n",
            encoding="utf-8",
        )
        (g_dir / "Saved Info" / "prefs.json").write_text(
            json.dumps([{"id": "p1", "text": "Never drink coffee."}]),
            encoding="utf-8",
        )
        (g_dir / "Scheduled Actions" / "actions.json").write_text(
            json.dumps(
                [
                    {
                        "id": "morning",
                        "title": "Morning Check",
                        "cadence": "daily",
                        "prompt": sched_prompt,
                    }
                ]
            ),
            encoding="utf-8",
        )
        return g_dir

    def test_discoverTargets(self) -> None:
        """Discover Takeout/Gemini snapshot folders and reject missing explicit IDs."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnap(paths, "wade@holst.ca", "20261220-100000", "v1")
            st = gemini_cfg.GeminiConfigStream(paths=paths, account="wade@holst.ca")
            self.assertIsInstance(st, qs.Stream)
            self.assertEqual(st.default_privacy_tier, "private")
            targets = st.discoverTargets()
            self.assertEqual(len(targets), 1)
            self.assertEqual(targets[0]["snapshot_id"], "20261220-100000")
            self.assertEqual(targets[0]["raw_file_count"], 4)
            with self.assertRaises(FileNotFoundError):
                st.discoverTargets(snapshot_ids=["20990101-000000"])

    def test_getRaw(self) -> None:
        """Compact Takeout/Gemini files into Tier-1 shards and support dry_run."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            g1 = self._seedSnap(paths, "wade@holst.ca", "20261220-100000", "v1")
            st = gemini_cfg.GeminiConfigStream(paths=paths, account="wade@holst.ca")
            dry = st.getRaw(dry_run=True)
            self.assertEqual(dry["novel_units"], 4)
            self.assertTrue((g1 / "Gems" / "peer.json").is_file())

            live = st.getRaw(remove_original=True)
            self.assertEqual(live["novel_units"], 4)
            self.assertEqual(live["deleted_raw_files"], 4)
            self.assertFalse((g1 / "Gems" / "peer.json").exists())

    def test_ingest(self) -> None:
        """Run multi-snapshot ingest, prune raw files, and track unified diffs."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnap(
                paths, "wade@holst.ca", "20261220-100000", "Check 800 VDC math."
            )
            self._seedSnap(
                paths,
                "wade@holst.ca",
                "20261225-100000",
                "Check 800 VDC math.\nCheck Venlo delta-T.",
            )
            msgs: list[str] = []
            rep = takeout.ProgressReporter(sink_fn=msgs.append, every_entries=1)
            st = gemini_cfg.GeminiConfigStream(paths=paths, account="wade@holst.ca")

            r1 = st.ingest(
                snapshot_ids=["20261220-100000"],
                remove_original=True,
                progress=rep,
            )
            self.assertEqual(r1["tier2"]["created"], 4)
            self.assertGreaterEqual(len(msgs), 1)

            r2 = st.ingest(
                snapshot_ids=["20261225-100000"],
                remove_original=True,
                skip_ingested=True,
            )
            self.assertEqual(r2["tier2"]["updated"], 1)
            self.assertEqual(r2["tier2"]["unchanged"], 3)

            revs = st.diffRevisions(entity_id="gem:hcip_peer")
            self.assertEqual(len(revs), 2)
            self.assertTrue("+Check Venlo delta-T." in revs[1]["diff_unified"])

            combined = st.stats()
            self.assertEqual(combined["tier2"]["entity_count"], 4)
            self.assertEqual(combined["tier2"]["by_kind"]["scheduled_action"], 1)

    def test_splitRaw_replay(self) -> None:
        """Replay entities cleanly from compacted Tier-1 manifest after raw prune."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            g1 = self._seedSnap(paths, "wade@holst.ca", "20261220-100000", "Replay rule")
            st = gemini_cfg.GeminiConfigStream(paths=paths, account="wade@holst.ca")
            st.getRaw(remove_original=True)
            self.assertFalse((g1 / "Gems" / "peer.json").exists())

            res = st.splitRaw()
            self.assertEqual(res["created"], 4)
            clean = st.cleanRaw()
            self.assertEqual(clean["ready_entities"], 4)
            self.assertEqual(clean["ready_revisions"], 4)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps GeminiConfigStream cleanly."""
        importlib.import_module("mxy.qs.takeout.gemini_cfg.GeminiConfigStream")
        self.assertTrue(isinstance(gemini_cfg.GeminiConfigStream, type))


if __name__ == "__main__":
    unittest.main()
