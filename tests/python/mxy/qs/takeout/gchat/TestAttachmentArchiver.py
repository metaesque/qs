#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gchat.AttachmentArchiver."""

import importlib
import json
import os
from pathlib import Path
import stat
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
from mxy.core import archive  # noqa: E402  # CasArchiveStore
from mxy.qs.takeout import gchat  # noqa: E402  # AttachmentArchiver


class TestAttachmentArchiver(unittest.TestCase):
    """Verify Google Chat CAS attachment symlinking, dedup, and dry-run."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths and CAS root inside a temp directory."""
        base = Path(tmp).resolve()
        root = (base / "projects").resolve()
        cas_root = (base / "cas_store").resolve()
        cas_root.mkdir(parents=True, exist_ok=True)
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, archiveRoot=cas_root, environ={})

    @staticmethod
    def _seedGroupDir(paths: qs.Paths, group_name: str, payload: bytes) -> Path:
        """Create a Google Chat group directory with core JSON and media file."""
        g_dir = (
            paths.takeoutDir("operator@example.com", "20261218-120000")
            / "Google Chat"
            / "Groups"
            / group_name
        )
        g_dir.mkdir(parents=True, exist_ok=True)
        (g_dir / "group_info.json").write_text(
            json.dumps({"members": []}), encoding="utf-8"
        )
        (g_dir / "messages.json").write_text(
            json.dumps({"messages": []}), encoding="utf-8"
        )
        (g_dir / "File-photo.jpg").write_bytes(payload)
        return g_dir

    def test_isCoreFile(self) -> None:
        """Verify core group JSON/manifest and dotfiles are excluded."""
        cls = gchat.AttachmentArchiver
        self.assertTrue(cls.isCoreFile(Path("group_info.json")))
        self.assertTrue(cls.isCoreFile(Path("messages.json")))
        self.assertTrue(cls.isCoreFile(Path("messages.manifest.json.gz")))
        self.assertTrue(cls.isCoreFile(Path(".DS_Store")))
        self.assertFalse(cls.isCoreFile(Path("File-photo.jpg")))

    def test_listAttachments(self) -> None:
        """Verify listAttachments returns only non-core media files."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            g_dir = self._seedGroupDir(paths, "DM a1", b"img-bytes-001")
            found = gchat.AttachmentArchiver.listAttachments(g_dir)
            self.assertEqual([p.name for p in found], ["File-photo.jpg"])

    def test_ensureGateway(self) -> None:
        """Verify ensureGateway creates qs/data/archive symlink unless dry_run."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            gw_dry = gchat.AttachmentArchiver.ensureGateway(
                paths, paths.casRoot(), dry_run=True
            )
            self.assertFalse(gw_dry.exists())
            self.assertFalse(gw_dry.is_symlink())

            gw = gchat.AttachmentArchiver.ensureGateway(
                paths, paths.casRoot(), dry_run=False
            )
            self.assertTrue(gw.is_symlink())
            self.assertEqual(gw.resolve(), paths.casRoot().resolve())

    def test_archiveFile(self) -> None:
        """Verify archiveFile stores 0444 3-hex CAS blob and relative symlink."""
        payload = b"GCHAT-PHOTO-PAYLOAD-001"
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            g_dir = self._seedGroupDir(paths, "DM a1", payload)
            cas_store = archive.CasArchiveStore(paths.casRoot())
            fp = g_dir / "File-photo.jpg"

            res = gchat.AttachmentArchiver.archiveFile(
                fp,
                cas_store=cas_store,
                paths=paths,
                account="operator@example.com",
                snapshot_id="20261218-120000",
                group_id="DM a1",
            )
            self.assertTrue(res["created"])
            self.assertEqual(len(res["sha256"]), 64)
            self.assertTrue(res["cas_rel_path"].startswith(res["sha256"][:3] + "/"))
            self.assertTrue(fp.is_symlink())
            raw_link = os.readlink(fp)
            self.assertFalse(raw_link.startswith("/"))
            self.assertTrue("archive/" in raw_link, raw_link)
            self.assertEqual(fp.read_bytes(), payload)
            self.assertEqual(stat.S_IMODE(fp.resolve().stat().st_mode), 0o444)

            res2 = gchat.AttachmentArchiver.archiveFile(
                fp, cas_store=cas_store, paths=paths
            )
            self.assertEqual(res2["status"], "already_symlink")
            self.assertEqual(res2["sha256"], res["sha256"])

    def test_archiveFile_dryrun(self) -> None:
        """Verify dry_run previews CAS status without mutating files or CAS."""
        payload = b"GCHAT-DRYRUN-PAYLOAD"
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            g_dir = self._seedGroupDir(paths, "DM dry", payload)
            cas_store = archive.CasArchiveStore(paths.casRoot())
            fp = g_dir / "File-photo.jpg"

            res = gchat.AttachmentArchiver.archiveFile(
                fp, cas_store=cas_store, paths=paths, dry_run=True
            )
            self.assertEqual(res["status"], "dry_run")
            self.assertTrue(res["created"])
            self.assertFalse(fp.is_symlink())
            self.assertTrue(fp.is_file())
            self.assertFalse((paths.dataDir() / "archive").exists())

    def test_archiveGroupDir(self) -> None:
        """Verify archiveGroupDir deduplicates shared media across two groups."""
        payload = b"\x89PNG\r\n\x1a\nSHARED-MEME-IMAGE-BYTES"
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            g1 = self._seedGroupDir(paths, "DM one", payload)
            g2 = self._seedGroupDir(paths, "DM two", payload)
            cas_store = archive.CasArchiveStore(paths.casRoot())

            r1 = gchat.AttachmentArchiver.archiveGroupDir(
                g1, cas_store=cas_store, paths=paths, account="operator@example.com"
            )
            self.assertEqual(r1["blobs_created"], 1)
            self.assertEqual(r1["blobs_deduplicated"], 0)
            self.assertFalse((g1 / "messages.json").is_symlink())
            self.assertFalse((g1 / "group_info.json").is_symlink())

            r2 = gchat.AttachmentArchiver.archiveGroupDir(
                g2, cas_store=cas_store, paths=paths, account="operator@example.com"
            )
            self.assertEqual(r2["blobs_created"], 0)
            self.assertEqual(r2["blobs_deduplicated"], 1)
            self.assertTrue((g2 / "File-photo.jpg").is_symlink())
            self.assertEqual((g2 / "File-photo.jpg").read_bytes(), payload)

    def test_bindMessageMeta(self) -> None:
        """Verify bindMessageMeta stamps CAS sha256 and symlink metadata."""
        msg = {
            "text": "See image",
            "attached_files": [
                {"export_name": "File-photo.jpg", "original_name": "photo.jpg"}
            ],
        }
        archived = {
            "File-photo.jpg": {
                "sha256": "a" * 64,
                "size_bytes": 42,
                "cas_rel_path": "aaa/" + ("a" * 64) + ".jpg",
                "symlink_target": "../../../../../archive/aaa/" + ("a" * 64) + ".jpg",
            }
        }
        bound = gchat.AttachmentArchiver.bindMessageMeta(msg, archived)
        att = bound["attached_files"][0]
        self.assertEqual(att["sha256"], "a" * 64)
        self.assertEqual(att["size_bytes"], 42)
        self.assertTrue(att["symlink_target"].endswith(".jpg"))

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps AttachmentArchiver cleanly."""
        importlib.import_module("mxy.qs.takeout.gchat.AttachmentArchiver")
        self.assertTrue(isinstance(gchat.AttachmentArchiver, type))


if __name__ == "__main__":
    unittest.main()
