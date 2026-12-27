#!/usr/bin/env python3
"""Unit tests for mxy.qs.PathMigrator safe on-disk path migration."""

import importlib
from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[4]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402


class _V1Paths(qs.Paths):
    """Test Paths subclass pinning legacy intermediary/gemini_apps constants."""

    TIER2_DIR = "intermediary"
    STREAM_GEMINI = "gemini_apps"


class _V2Paths(qs.Paths):
    """Test Paths subclass simulating post-cutover stream/gemini constants."""

    TIER2_DIR = "stream"
    STREAM_GEMINI = "gemini"


class TestPathMigrator(unittest.TestCase):
    """Verify atomic rename, non-destructive merge, conflicts, and autoMigrate."""

    @staticmethod
    def _makeRoot(tmp: str) -> Path:
        """Create isolated projects_root with qs subdirectories."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return root

    def test_migrate(self) -> None:
        """Atomically rename intermediary -> stream and gemini_apps -> gemini."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            paths = qs.Paths(projectsRoot=root, environ={})
            d = paths.dataDir()
            (d / "intermediary" / "gemini_apps" / "wade").mkdir(parents=True)
            (d / "intermediary" / "gemini_apps" / "wade" / "index.json").write_text(
                '{"ok":true}', encoding="utf-8"
            )
            (d / "intermediary" / "bash" / "peridot").mkdir(parents=True)
            (d / "intermediary" / "bash" / "peridot" / "index.json").write_text(
                '{"b":1}', encoding="utf-8"
            )
            (d / "stream_cas" / "gemini_apps").mkdir(parents=True)
            (d / "stream_cas" / "gemini_apps" / "index.jsonl").write_text(
                "{}\n", encoding="utf-8"
            )

            res = qs.PathMigrator.migrate(paths, dry_run=False)
            self.assertTrue(res["migrated"])
            self.assertEqual(res["planned_changes"], 3)
            self.assertEqual(res["conflicts"], [])
            self.assertFalse((d / "intermediary").exists())
            self.assertTrue((d / "stream" / "gemini" / "wade" / "index.json").is_file())
            self.assertTrue((d / "stream" / "bash" / "peridot" / "index.json").is_file())
            self.assertTrue((d / "stream_cas" / "gemini" / "index.jsonl").is_file())

    def test_migrate_merge(self) -> None:
        """Merge intermediary into existing stream/ without touching chrome/."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            paths = qs.Paths(projectsRoot=root, environ={})
            d = paths.dataDir()
            (d / "stream" / "chrome" / "primary").mkdir(parents=True)
            (d / "stream" / "chrome" / "primary" / "index.json").write_text(
                '{"chrome":1}', encoding="utf-8"
            )
            (d / "intermediary" / "bash" / "peridot").mkdir(parents=True)
            (d / "intermediary" / "bash" / "peridot" / "index.json").write_text(
                '{"bash":1}', encoding="utf-8"
            )
            (d / "intermediary" / "gemini_apps" / "wade").mkdir(parents=True)
            (d / "intermediary" / "gemini_apps" / "wade" / "index.json").write_text(
                '{"gem":1}', encoding="utf-8"
            )

            res = qs.PathMigrator.migrate(paths, dry_run=False)
            self.assertTrue(res["migrated"])
            self.assertEqual(res["conflicts"], [])
            self.assertFalse((d / "intermediary").exists())
            self.assertTrue((d / "stream" / "chrome" / "primary" / "index.json").is_file())
            self.assertTrue((d / "stream" / "bash" / "peridot" / "index.json").is_file())
            self.assertTrue((d / "stream" / "gemini" / "wade" / "index.json").is_file())

    def test_migrate_conflict(self) -> None:
        """Never overwrite conflicting destination files and keep source intact."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            paths = qs.Paths(projectsRoot=root, environ={})
            d = paths.dataDir()
            (d / "stream" / "bash" / "peridot").mkdir(parents=True)
            (d / "stream" / "bash" / "peridot" / "index.json").write_text(
                '{"dst":1}', encoding="utf-8"
            )
            (d / "intermediary" / "bash" / "peridot").mkdir(parents=True)
            (d / "intermediary" / "bash" / "peridot" / "index.json").write_text(
                '{"src":2}', encoding="utf-8"
            )
            (d / "intermediary" / "bash" / "peridot" / "extra.json").write_text(
                '{"extra":3}', encoding="utf-8"
            )

            res = qs.PathMigrator.migrate(paths, dry_run=False)
            self.assertEqual(len(res["conflicts"]), 1)
            self.assertEqual(
                (d / "stream" / "bash" / "peridot" / "index.json").read_text(encoding="utf-8"),
                '{"dst":1}',
            )
            self.assertTrue((d / "intermediary" / "bash" / "peridot" / "index.json").is_file())
            self.assertTrue((d / "stream" / "bash" / "peridot" / "extra.json").is_file())

    def test_migrate_dryrun(self) -> None:
        """Preview chained Tier-2 and Tier-1 migrations without touching disk."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            paths = qs.Paths(projectsRoot=root, environ={})
            d = paths.dataDir()
            (d / "intermediary" / "gemini_apps" / "wade").mkdir(parents=True)
            (d / "stream_cas" / "gemini_apps").mkdir(parents=True)

            res = qs.PathMigrator.plan(paths)
            self.assertTrue(res["dry_run"])
            self.assertFalse(res["migrated"])
            self.assertEqual(res["planned_changes"], 3)
            self.assertTrue((d / "intermediary" / "gemini_apps").is_dir())
            self.assertFalse((d / "stream").exists())

    def test_autoMigrate(self) -> None:
        """Skip autoMigrate under legacy constants and run once post-cutover."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            d = root / "qs" / "data"
            (d / "intermediary" / "gemini_apps" / "wade").mkdir(parents=True)
            v1_paths = _V1Paths(projectsRoot=root, environ={})
            r1 = qs.PathMigrator.autoMigrate(v1_paths)
            self.assertTrue(r1["skipped"])
            self.assertEqual(r1["reason"], "legacy_active")
            self.assertTrue((d / "intermediary").is_dir())

            v2_paths = _V2Paths(projectsRoot=root, environ={})
            r2 = qs.PathMigrator.autoMigrate(v2_paths)
            self.assertTrue(r2["migrated"])
            self.assertTrue((d / "stream" / "gemini" / "wade").is_dir())

            r3 = qs.PathMigrator.autoMigrate(v2_paths)
            self.assertTrue(r3["skipped"])
            self.assertEqual(r3["reason"], "clean")

    def test_formatReport(self) -> None:
        """Render <=80-column plain-text report with Output receipts."""
        out = qs.PathMigrator.formatReport(
            {
                "dry_run": True,
                "planned_changes": 1,
                "conflicts": [],
                "actions": [
                    {
                        "label": "tier2_root",
                        "action": "rename",
                        "src": "qs/data/intermediary",
                        "dst": "qs/data/stream",
                        "moved": 1,
                    }
                ],
                "output_rel_paths": ["qs/data/stream"],
            }
        )
        self.assertTrue("[MIGRATE-PATHS DRY-RUN]" in out)
        self.assertTrue("Output: qs/data/stream" in out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps PathMigrator cleanly."""
        importlib.import_module("mxy.qs.PathMigrator")
        self.assertTrue(isinstance(qs.PathMigrator, type))


if __name__ == "__main__":
    unittest.main()
