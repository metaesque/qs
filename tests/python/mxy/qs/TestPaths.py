#!/usr/bin/env python3
"""Unit tests for mxy.qs.Paths and WorkspacePaths alias parity."""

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


class TestPaths(unittest.TestCase):
    """Verify camelCase Paths resolution, CAS fallbacks, and shim parity."""

    @staticmethod
    def _makeRoot(tmp: str) -> Path:
        """Create isolated projects_root with standard qs subdirectories."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests", "web"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return root

    def test_lexicalRel(self) -> None:
        """Verify lexicalRel keeps leaf symlink names un-dereferenced."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            ext_target = Path(tmp).resolve() / "external_blob.txt"
            ext_target.write_text("payload", encoding="utf-8")
            paths = qs.Paths(projectsRoot=root, environ={})
            link_p = paths.dataDir() / "archive_link.txt"
            link_p.symlink_to(ext_target)
            self.assertEqual(paths.lexicalRel(link_p), "qs/data/archive_link.txt")
            self.assertEqual(paths.docsDir(), root / "qs" / "docs")
            self.assertEqual(paths.binDir(), root / "qs" / "bin")

    def test_accounts(self) -> None:
        """Verify accounts, snapshots, snapshotDir, and traversal guards."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            (root / "qs" / "data" / "account" / "wade" / "20261120" / "Takeout").mkdir(
                parents=True
            )
            paths = qs.Paths(projectsRoot=root, environ={})
            self.assertEqual(paths.accounts(), ["wade"])
            self.assertEqual(paths.snapshots("wade"), ["20261120"])
            self.assertEqual(
                paths.snapshotDir("wade", "20261120"),
                root / "qs" / "data" / "account" / "wade" / "20261120",
            )
            with self.assertRaises(ValueError):
                paths.accountDir("../escape")
            with self.assertRaises(ValueError):
                paths.snapshotDir("wade", "bad/snap")

    def test_geminiDir(self) -> None:
        """Verify Takeout Gemini/AI Mode activity dirs and Tier-1 stream CAS."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            paths = qs.Paths(projectsRoot=root, environ={})
            self.assertEqual(
                paths.geminiDir("wade", "20261206"),
                root
                / "qs"
                / "data"
                / "account"
                / "wade"
                / "20261206"
                / "Takeout"
                / "My Activity"
                / "Gemini Apps",
            )
            self.assertEqual(
                paths.aiModeDir("wade", "20261206"),
                root
                / "qs"
                / "data"
                / "account"
                / "wade"
                / "20261206"
                / "Takeout"
                / "My Activity"
                / "AI Mode",
            )
            self.assertEqual(
                paths.streamCasDir("gemini"),
                root / "qs" / "data" / "stream_cas" / "gemini",
            )
            self.assertEqual(
                paths.streamCasDir("gemini_apps"),
                root / "qs" / "data" / "stream_cas" / "gemini",
            )

    def test_chatMirrorsDir(self) -> None:
        """Verify chatMirrorsDir, streamDir delegation, and chatAnalysisDir."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            paths = qs.Paths(projectsRoot=root, environ={})
            self.assertEqual(
                paths.chatMirrorsDir("wade"),
                root / "qs" / "data" / "stream" / "gemini" / "wade" / "mirrors",
            )
            self.assertEqual(
                paths.interStreamDir("gemini_apps", "wade"),
                paths.streamDir("gemini", "wade"),
            )
            self.assertEqual(
                paths.intermediary_stream_dir("gemini_apps", "wade"),
                paths.streamDir("gemini", "wade"),
            )
            self.assertEqual(
                paths.chatAnalysisDir("AbCd_0123"),
                root / "qs" / "data" / "analysis" / "abcd_0123",
            )
            with self.assertRaises(ValueError):
                paths.chatAnalysisDir("../escape")

    def test_casRoot(self) -> None:
        """Verify casRoot falls back to localCasDir when external mount is absent."""
        with tempfile.TemporaryDirectory() as tmp:
            base = (Path(tmp).resolve() / "a" / "b" / "c" / "projects").resolve()
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (base / "qs" / sub).mkdir(parents=True)
            unmounted = qs.Paths(
                projectsRoot=base,
                environ={"EXTERNAL_DRIVE_PATH": "/Volumes/NonExistentDrive_999"},
            )
            self.assertEqual(unmounted.casRoot(), base / "qs" / "data" / "local_cas_archive")

            mounted_ext = (Path(tmp).resolve() / "mounted_drive").resolve()
            mounted_ext.mkdir()
            mounted = qs.Paths(
                projectsRoot=base,
                environ={"EXTERNAL_DRIVE_PATH": str(mounted_ext)},
            )
            self.assertEqual(mounted.casRoot(), mounted_ext / "cas_archive")

    def test_flow_workspace_paths(self) -> None:
        """Verify memory/web accessors, snake_case wrappers, and WorkspacePaths shim."""
        self.assertIs(qs.Paths, qs.WorkspacePaths)
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            paths = qs.WorkspacePaths(projects_root=root, environ={})
            self.assertIsInstance(paths, qs.Paths)
            self.assertEqual(paths.memoriesPath(), paths.memories_jsonl_path())
            self.assertEqual(paths.memoryMdPath(), paths.memory_md_path())
            self.assertEqual(paths.storiesMdPath(), paths.stories_index_md_path())
            self.assertEqual(paths.twinDir(), paths.story_weaver_dir())
            self.assertEqual(paths.webDir(), paths.web_dir())
            self.assertEqual(paths.portalBundleDir(), paths.portal_bundle_dir())
            self.assertEqual(paths.chatsMdPath(), paths.workspace_chats_md_path())
            self.assertEqual(
                paths.gemini_apps_activity_dir(account="w", snapshot_id="s1"),
                paths.geminiDir("w", "s1"),
            )

    def test_canonicalStream(self) -> None:
        """Verify tier constants, canonicalStream aliasing, and traversal guard."""
        self.assertEqual(qs.Paths.TIER0_RAW_DIR, "raw")
        self.assertEqual(qs.Paths.TIER0_HOST_SUBDIR, "host")
        self.assertEqual(qs.Paths.TIER1_CAS_DIR, "stream_cas")
        self.assertEqual(qs.Paths.TIER2_DIR, "stream")
        self.assertEqual(qs.Paths.LEGACY_TIER2_DIR, "intermediary")
        self.assertEqual(qs.Paths.STREAM_GEMINI, "gemini")
        self.assertEqual(qs.Paths.STREAM_ALIASES["gemini_apps"], "gemini")
        self.assertEqual(qs.Paths.canonicalStream("gemini_apps"), "gemini")
        self.assertEqual(qs.Paths.canonicalStream("gemini"), "gemini")
        self.assertEqual(qs.Paths.canonicalStream("bash"), "bash")
        with self.assertRaises(ValueError):
            qs.Paths.canonicalStream("../escape")

    def test_rawHostDir(self) -> None:
        """Verify rawDir and rawHostDir resolve Tier-0 paths without mkdir."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            paths = qs.Paths(projectsRoot=root, environ={})
            self.assertEqual(paths.rawDir(), root / "qs" / "data" / "raw")
            self.assertEqual(paths.rawDir("bash"), root / "qs" / "data" / "raw" / "bash")
            self.assertEqual(paths.rawHostDir(), root / "qs" / "data" / "raw" / "host")
            self.assertEqual(
                paths.rawHostDir("peridot"),
                root / "qs" / "data" / "raw" / "host" / "peridot",
            )
            self.assertFalse(paths.rawHostDir().exists())
            with self.assertRaises(ValueError):
                paths.rawHostDir("../bad")

    def test_streamScopes(self) -> None:
        """Verify streamRootDir, streamDir, and sorted non-hidden streamScopes."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            paths = qs.Paths(projectsRoot=root, environ={})
            self.assertEqual(
                paths.streamRootDir(), root / "qs" / "data" / qs.Paths.TIER2_DIR
            )
            bash_root = paths.streamDir("bash")
            (bash_root / "peridot").mkdir(parents=True)
            (bash_root / "spark1").mkdir(parents=True)
            (bash_root / ".hidden").mkdir(parents=True)
            (bash_root / "_tmp").mkdir(parents=True)
            (bash_root / "index.json").write_text("{}", encoding="utf-8")
            self.assertEqual(paths.streamScopes("bash"), ["peridot", "spark1"])
            self.assertEqual(paths.streamScopes("missing"), [])

    def test_dailyDir(self) -> None:
        """Verify dailyDir resolves qs/data/daily without creating directories."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            paths = qs.Paths(projectsRoot=root, environ={})
            self.assertEqual(paths.dailyDir(), root / "qs" / "data" / "daily")
            self.assertFalse(paths.dailyDir().exists())

    def test_privacyConfigPath(self) -> None:
        """Verify privacyConfigPath checks env override, METAXY_ROOT, and HOME."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            root = self._makeRoot(tmp)
            fake_home = base / "home"
            paths_home = qs.Paths(
                projectsRoot=root, environ={"HOME": str(fake_home)}
            )
            self.assertEqual(
                paths_home.privacyConfigPath(),
                (fake_home / ".config" / "wmc" / "qs" / "privacy.json").resolve(),
            )
            mxy_root = base / "metaxy"
            paths_mxy = qs.Paths(
                projectsRoot=root,
                environ={"HOME": str(fake_home), "METAXY_ROOT": str(mxy_root)},
            )
            self.assertEqual(
                paths_mxy.privacyConfigPath(),
                (mxy_root / "local" / "qs" / "privacy.json").resolve(),
            )
            custom_cfg = base / "custom_privacy.json"
            paths_env = qs.Paths(
                projectsRoot=root,
                environ={
                    "METAXY_ROOT": str(mxy_root),
                    qs.Paths.ENV_PRIVACY_CONFIG: str(custom_cfg),
                },
            )
            self.assertEqual(paths_env.privacyConfigPath(), custom_cfg.resolve())

    def test_chatsMdPath_shadow(self) -> None:
        """Route WORKSPACE_CHATS.md into config/local when shadow exists."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            paths = qs.Paths(projectsRoot=root, environ={})
            self.assertEqual(paths.chatsMdPath(), root / "WORKSPACE_CHATS.md")
            (root / "config" / "local").mkdir(parents=True)
            self.assertEqual(
                paths.chatsMdPath(),
                root / "config" / "local" / "WORKSPACE_CHATS.md",
            )


if __name__ == "__main__":
    unittest.main()
