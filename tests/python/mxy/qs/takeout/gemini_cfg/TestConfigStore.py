#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini_cfg.ConfigStore."""

import importlib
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

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import proto  # noqa: E402  # DayLedgerAdapter
from mxy.qs.takeout import gemini_cfg  # noqa: E402  # ConfigStore, GemSkillParser


class TestConfigStore(unittest.TestCase):
    """Verify Tier-2 gemini_config entities, unified prompt diffs, and ledgers."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths inside a resolved temp directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    def test_diffText(self) -> None:
        """Generate deterministic unified line diffs between prompt versions."""
        diff = gemini_cfg.ConfigStore.diffText(
            "Line one\nLine two",
            "Line one\nLine two revised\nLine three",
            from_label="snap1",
            to_label="snap2",
        )
        self.assertTrue("--- snap1" in diff, diff[:120])
        self.assertTrue("+++ snap2" in diff, diff[:120])
        self.assertTrue("-Line two" in diff, diff[:120])
        self.assertTrue("+Line two revised" in diff, diff[:120])

    def test_upsertSnapshot(self) -> None:
        """Track created, updated, and unchanged entities with unified diffs."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = gemini_cfg.ConfigStore(paths, "wade@holst.ca")
            p = gemini_cfg.GemSkillParser

            gem_v1 = p.parseGem(
                {
                    "id": "hcip",
                    "name": "HCIP Peer",
                    "instructions": "Be direct.\nCheck 800 VDC math.",
                    "updated_at": "2026-12-20T10:00:00Z",
                },
                source_rel="Gems/hcip.json",
            )
            r1 = store.upsertSnapshot("20261220-100000", [gem_v1])
            self.assertEqual(r1["created"], 1)
            self.assertEqual(r1["updated"], 0)
            self.assertEqual(r1["days_written"], 1)

            # Re-ingesting identical content is idempotent
            r_dup = store.upsertSnapshot("20261221-100000", [gem_v1])
            self.assertEqual(r_dup["unchanged"], 1)
            self.assertEqual(r_dup["updated"], 0)

            # Mutated instructions produce an updated revision with unified diff
            gem_v2 = p.parseGem(
                {
                    "id": "hcip",
                    "name": "HCIP Peer",
                    "instructions": "Be direct.\nCheck 800 VDC math.\nVerify Venlo delta-T.",
                    "updated_at": "2026-12-25T10:00:00Z",
                },
                source_rel="Gems/hcip.json",
            )
            r2 = store.upsertSnapshot("20261225-100000", [gem_v2])
            self.assertEqual(r2["updated"], 1)
            self.assertEqual(r2["totals"]["revision_count"], 2)

            revs = store.diffEntity("gem:hcip")
            self.assertEqual(len(revs), 2)
            self.assertEqual(revs[0]["action"], "created")
            self.assertEqual(revs[1]["action"], "updated")
            self.assertTrue("+Verify Venlo delta-T." in revs[1]["diff_unified"])
            self.assertEqual(
                revs[1]["memory_provenance"]["memories_rel"],
                "qs/data/memory/memories.jsonl",
            )

            # Verify Tier-2 .pbl.gz day ledger contains the event
            adapter = proto.DayLedgerAdapter(
                store.daysDir(), stream="gemini_config", account="wade@holst.ca"
            )
            day_recs = adapter.loadDay("2026-12-25", as_day_record=True)
            self.assertEqual(len(day_recs), 1)
            self.assertEqual(day_recs[0]["entity_ref"], "gem:hcip")

            st = store.stats()
            self.assertEqual(st["entity_count"], 1)
            self.assertEqual(st["by_kind"], {"gem": 1})

    def test_stats_empty(self) -> None:
        """Return zeroed stats before any snapshot is ingested."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = gemini_cfg.ConfigStore(paths, "wade@holst.ca")
            st = store.stats()
            self.assertEqual(st["entity_count"], 0)
            self.assertEqual(st["revision_count"], 0)
            with self.assertRaises(ValueError):
                gemini_cfg.ConfigStore(paths, "   ")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps ConfigStore cleanly."""
        importlib.import_module("mxy.qs.takeout.gemini_cfg.ConfigStore")
        self.assertTrue(isinstance(gemini_cfg.ConfigStore, type))


if __name__ == "__main__":
    unittest.main()
