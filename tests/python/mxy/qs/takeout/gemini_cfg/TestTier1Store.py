#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini_cfg.Tier1Store."""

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

from mxy import qs  # noqa: E402  # Paths
from mxy.qs.takeout import gemini_cfg  # noqa: E402  # Tier1Store


class TestTier1Store(unittest.TestCase):
    """Verify Takeout/Gemini Tier-1 pack-shard compaction, parity, and pruning."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths inside a resolved temp directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _seedGeminiDir(paths: qs.Paths, account: str, snap: str, text: str) -> Path:
        """Write sample Gems and Scheduled Actions files under Takeout/Gemini."""
        g_dir = paths.takeoutDir(account, snap) / "Gemini"
        (g_dir / "Gems").mkdir(parents=True, exist_ok=True)
        (g_dir / "Scheduled Actions").mkdir(parents=True, exist_ok=True)
        (g_dir / "Gems" / "arch.json").write_text(
            json.dumps({"id": "arch", "name": "Arch", "instructions": text}),
            encoding="utf-8",
        )
        (g_dir / "Scheduled Actions" / "daily.json").write_text(
            json.dumps([{"id": "d1", "title": "Brief", "cadence": "daily", "prompt": "Go"}]),
            encoding="utf-8",
        )
        return g_dir

    def test_buildUnit(self) -> None:
        """Encode UTF-8 and binary files into deterministic Tier-1 unit payloads."""
        sha1, b1 = gemini_cfg.Tier1Store.buildUnit(
            "Gems/arch.json", b'{"a":1}', account="wade", snapshot_id="20261220"
        )
        sha2, b2 = gemini_cfg.Tier1Store.buildUnit(
            "Gems/arch.json", b'{"a":1}', account="wade", snapshot_id="20261220"
        )
        self.assertEqual(sha1, sha2)
        self.assertEqual(b1, b2)
        doc = json.loads(b1.decode("utf-8"))
        self.assertEqual(doc["rel_path"], "Gems/arch.json")
        self.assertEqual(doc["text"], '{"a":1}')

        _, bin_b = gemini_cfg.Tier1Store.buildUnit("Gems/icon.bin", b"\xff\xfe\x00")
        bin_doc = json.loads(bin_b.decode("utf-8"))
        self.assertIsNone(bin_doc["text"])
        self.assertTrue(len(bin_doc["base64"]) > 0)

    def test_compactDir(self) -> None:
        """Compact snapshot into pack shards, verify parity, and prune raw files."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            g1 = self._seedGeminiDir(paths, "wade", "20261220-100000", "Version 1")
            t1 = gemini_cfg.Tier1Store(paths)

            dry = t1.compactDir(g1, "wade", "20261220-100000", dry_run=True)
            self.assertEqual(dry["novel_units"], 2)
            self.assertFalse(t1.manifestPathFor(g1).is_file())

            res = t1.compactDir(
                g1, "wade", "20261220-100000", remove_original=True
            )
            self.assertTrue(res["parity_ok"])
            self.assertEqual(res["novel_units"], 2)
            self.assertEqual(len(res["pruned_files"]), 2)
            self.assertTrue(t1.manifestPathFor(g1).is_file())
            self.assertFalse((g1 / "Gems" / "arch.json").exists())

            parity = t1.verifyParity(g1)
            self.assertTrue(parity["ok"])
            self.assertEqual(parity["total"], 2)

            units = list(t1.iterManifest(t1.manifestPathFor(g1)))
            self.assertEqual(len(units), 2)
            rels = sorted(u["rel_path"] for u in units)
            self.assertEqual(rels, ["Gems/arch.json", "Scheduled Actions/daily.json"])
            self.assertIsNone(t1.readBySha("0" * 64))

    def test_compactDir_mutation(self) -> None:
        """Detect logical mutation across snapshots when Gem content changes."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            g1 = self._seedGeminiDir(paths, "wade", "20261220-100000", "Rule v1")
            g2 = self._seedGeminiDir(paths, "wade", "20261225-100000", "Rule v2")
            t1 = gemini_cfg.Tier1Store(paths)
            r1 = t1.compactDir(g1, "wade", "20261220-100000")
            self.assertEqual(r1["mutations_detected"], 0)
            r2 = t1.compactDir(g2, "wade", "20261225-100000")
            self.assertGreaterEqual(r2["mutations_detected"], 1)
            st = t1.stats()
            self.assertEqual(st["stream"], "gemini_config")
            self.assertGreaterEqual(st["pack_count"], 1)
            self.assertGreaterEqual(st["mutation_count"], 1)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps Tier1Store cleanly."""
        importlib.import_module("mxy.qs.takeout.gemini_cfg.Tier1Store")
        self.assertTrue(isinstance(gemini_cfg.Tier1Store, type))


if __name__ == "__main__":
    unittest.main()
