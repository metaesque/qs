#!/usr/bin/env python3
"""Unit tests for mxy.qs.WorkspacePaths compatibility alias and path helpers."""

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

from mxy import qs  # noqa: E402  # Paths, WorkspacePaths


class TestWorkspacePaths(unittest.TestCase):
    """Verify WorkspacePaths shim parity, mirror/memory paths, and CAS root."""

    def test_flow_snapshot_mirrors(self) -> None:
        """Verify account/snapshot discovery, mirrors, and analysis guards."""
        self.assertIs(qs.WorkspacePaths, qs.Paths)
        with tempfile.TemporaryDirectory() as tmp:
            root = (Path(tmp) / "projects").resolve()
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / "qs" / sub).mkdir(parents=True)
            (
                root / "qs" / "data" / "account" / "wade" / "20261120" / "Takeout"
            ).mkdir(parents=True)

            paths = qs.WorkspacePaths(projects_root=root, environ={})
            self.assertEqual(paths.discover_accounts(), ["wade"])
            self.assertEqual(paths.discover_snapshots("wade"), ["20261120"])
            self.assertEqual(
                paths.chat_mirrors_dir("wade"),
                root / "qs" / "data" / "stream" / "gemini" / "wade" / "mirrors",
            )
            self.assertEqual(
                paths.intermediary_stream_dir("gemini_apps", "wade"),
                paths.streamDir("gemini", "wade"),
            )
            self.assertEqual(
                paths.analysis_root_dir(), root / "qs" / "data" / "analysis"
            )
            self.assertEqual(
                paths.chat_analysis_dir("AbCd_0123"),
                root / "qs" / "data" / "analysis" / "abcd_0123",
            )
            self.assertEqual(
                paths.workspace_chats_md_path(),
                root / "WORKSPACE_CHATS.md",
            )
            with self.assertRaises(ValueError):
                paths.account_dir("../escape")
            with self.assertRaises(ValueError):
                paths.chat_analysis_dir("../escape")
            with self.assertRaises(ValueError):
                paths.chat_analysis_dir("nested/chat")

    def test_flow_memory_paths(self) -> None:
        """Verify memory_dir, memories_jsonl_path, and Markdown index paths."""
        with tempfile.TemporaryDirectory() as tmp:
            root = (Path(tmp) / "projects").resolve()
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / "qs" / sub).mkdir(parents=True)

            paths = qs.WorkspacePaths(projects_root=root, environ={})
            self.assertEqual(
                paths.memory_dir(), root / "qs" / "data" / "memory"
            )
            self.assertEqual(
                paths.memories_jsonl_path(),
                root / "qs" / "data" / "memory" / "memories.jsonl",
            )
            self.assertEqual(
                paths.memory_md_path(),
                root / "qs" / "data" / "memory" / "MEMORY.md",
            )
            self.assertEqual(
                paths.stories_index_md_path(),
                root / "qs" / "data" / "memory" / "STORIES_INDEX.md",
            )

    def test_flow_story_weaver_web(self) -> None:
        """Verify story_weaver_dir, web_dir, and portal_bundle_dir."""
        with tempfile.TemporaryDirectory() as tmp:
            root = (Path(tmp) / "projects").resolve()
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / "qs" / sub).mkdir(parents=True)

            paths = qs.WorkspacePaths(projects_root=root, environ={})
            self.assertEqual(
                paths.story_weaver_dir(),
                root / "qs" / "data" / "memory" / "story_weaver",
            )
            self.assertEqual(paths.web_dir(), root / "qs" / "web")
            self.assertEqual(
                paths.portal_bundle_dir(),
                root / "qs" / "data" / "portal_bundle",
            )

    def test_flow_unmounted_cas_fallback(self) -> None:
        """Verify cas_archive_root falls back when external drive unmounted."""
        with tempfile.TemporaryDirectory() as tmp:
            base = (Path(tmp) / "a" / "b" / "c" / "projects").resolve()
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (base / "qs" / sub).mkdir(parents=True)

            paths_unmounted_env = qs.WorkspacePaths(
                projects_root=base,
                environ={
                    "EXTERNAL_DRIVE_PATH": "/Volumes/NonExistentDrive_999"
                },
            )
            self.assertEqual(
                paths_unmounted_env.cas_archive_root(),
                base / "qs" / "data" / "local_cas_archive",
            )

            paths_unmounted_cas_env = qs.WorkspacePaths(
                projects_root=base,
                environ={
                    "WMC_CAS_ARCHIVE_ROOT": "/Volumes/NonExistentDrive_999/cas"
                },
            )
            self.assertEqual(
                paths_unmounted_cas_env.cas_archive_root(),
                base / "qs" / "data" / "local_cas_archive",
            )

            mounted_ext = (Path(tmp) / "mounted_drive").resolve()
            mounted_ext.mkdir()
            paths_mounted = qs.WorkspacePaths(
                projects_root=base,
                environ={"EXTERNAL_DRIVE_PATH": str(mounted_ext)},
            )
            self.assertEqual(
                paths_mounted.cas_archive_root(),
                mounted_ext / "cas_archive",
            )


if __name__ == "__main__":
    unittest.main()
