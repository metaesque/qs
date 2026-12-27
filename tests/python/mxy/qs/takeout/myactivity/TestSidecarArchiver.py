"""Unit tests for mxy.qs.takeout.myactivity.SidecarArchiver."""

import importlib
import os
from pathlib import Path
import stat
import tempfile
import unittest

from mxy import qs  # Paths
from mxy.core import archive  # CasArchiveStore
from mxy.qs.takeout import myactivity  # SidecarArchiver


class TestSidecarArchiver(unittest.TestCase):
    """Single-SUT tests for SidecarArchiver."""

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
    def _seedProductDir(paths: qs.Paths, product: str, payload: bytes) -> Path:
        """Create a My Activity/<Product> folder with core JSON and sidecar."""
        p_dir = (
            paths.takeoutDir("user@example.com", "20261223-100000")
            / "My Activity"
            / product
        )
        p_dir.mkdir(parents=True, exist_ok=True)
        (p_dir / "MyActivity.json").write_text("[]", encoding="utf-8")
        (p_dir / "MyActivity.html").write_text("", encoding="utf-8")
        (p_dir / ".DS_Store").write_text("x", encoding="utf-8")
        (p_dir / "clip-0123456789abcdef.jpg").write_bytes(payload)
        return p_dir

    def test_listSidecars(self) -> None:
        """Verify listSidecars excludes core MyActivity files and dotfiles."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            p_dir = self._seedProductDir(paths, "Search", b"img-001")
            found = myactivity.SidecarArchiver.listSidecars(p_dir)
            self.assertEqual([p.name for p in found], ["clip-0123456789abcdef.jpg"])

    def test_ensureGateway(self) -> None:
        """Verify ensureGateway creates qs/data/archive symlink unless dry_run."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            gw_dry = myactivity.SidecarArchiver.ensureGateway(
                paths, paths.casRoot(), dry_run=True
            )
            self.assertFalse(gw_dry.exists())
            self.assertFalse(gw_dry.is_symlink())
            gw = myactivity.SidecarArchiver.ensureGateway(
                paths, paths.casRoot(), dry_run=False
            )
            self.assertTrue(gw.is_symlink())
            self.assertEqual(gw.resolve(), paths.casRoot().resolve())

    def test_archiveFile(self) -> None:
        """Verify archiveFile writes 0444 CAS blob, relative symlink, and is idempotent."""
        payload = b"MYACT-MEDIA-PAYLOAD-001"
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            p_dir = self._seedProductDir(paths, "YouTube", payload)
            cas_store = archive.CasArchiveStore(paths.casRoot())
            fp = p_dir / "clip-0123456789abcdef.jpg"

            res = myactivity.SidecarArchiver.archiveFile(
                fp,
                cas_store=cas_store,
                paths=paths,
                account="user@example.com",
                snapshot_id="20261223-100000",
                product_slug="youtube",
            )
            self.assertTrue(res["created"])
            self.assertEqual(len(res["sha256"]), 64)
            self.assertTrue(fp.is_symlink())
            raw_link = os.readlink(fp)
            self.assertFalse(raw_link.startswith("/"))
            self.assertTrue("archive/" in raw_link)
            self.assertEqual(fp.read_bytes(), payload)
            self.assertEqual(stat.S_IMODE(fp.resolve().stat().st_mode), 0o444)

            res2 = myactivity.SidecarArchiver.archiveFile(
                fp, cas_store=cas_store, paths=paths
            )
            self.assertEqual(res2["status"], "already_symlink")
            self.assertEqual(res2["sha256"], res["sha256"])

    def test_archiveFile_dryrun(self) -> None:
        """Verify dry_run leaves source file and gateway untouched on disk."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            p_dir = self._seedProductDir(paths, "Maps", b"DRYRUN-BYTES")
            cas_store = archive.CasArchiveStore(paths.casRoot())
            fp = p_dir / "clip-0123456789abcdef.jpg"
            res = myactivity.SidecarArchiver.archiveFile(
                fp, cas_store=cas_store, paths=paths, dry_run=True
            )
            self.assertEqual(res["status"], "dry_run")
            self.assertTrue(res["created"])
            self.assertFalse(fp.is_symlink())
            self.assertFalse((paths.dataDir() / "archive").exists())

    def test_archiveProductDir(self) -> None:
        """Verify archiveProductDir deduplicates identical sidecars across products."""
        payload = b"\x89PNG\r\n\x1a\nSHARED-THUMB-BYTES"
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            p1 = self._seedProductDir(paths, "Search", payload)
            p2 = self._seedProductDir(paths, "Discover", payload)
            cas_store = archive.CasArchiveStore(paths.casRoot())

            r1 = myactivity.SidecarArchiver.archiveProductDir(
                p1, cas_store=cas_store, paths=paths, account="user@example.com"
            )
            self.assertEqual(r1["blobs_created"], 1)
            self.assertEqual(r1["blobs_deduplicated"], 0)
            self.assertFalse((p1 / "MyActivity.json").is_symlink())

            r2 = myactivity.SidecarArchiver.archiveProductDir(
                p2, cas_store=cas_store, paths=paths, account="user@example.com"
            )
            self.assertEqual(r2["blobs_created"], 0)
            self.assertEqual(r2["blobs_deduplicated"], 1)
            self.assertTrue((p2 / "clip-0123456789abcdef.jpg").is_symlink())
            self.assertEqual(len(r2["refs"]), 1)

    def test_resolveBlob(self) -> None:
        """Verify resolveBlob finds archived sidecar by rel path or sha256."""
        payload = b"RESOLVE-BLOB-DATA"
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            p_dir = self._seedProductDir(paths, "Assistant", payload)
            cas_store = archive.CasArchiveStore(paths.casRoot())
            res = myactivity.SidecarArchiver.archiveFile(
                p_dir / "clip-0123456789abcdef.jpg",
                cas_store=cas_store,
                paths=paths,
            )
            by_rel = myactivity.SidecarArchiver.resolveBlob(
                paths.casRoot(), res["sha256"], cas_rel_path=res["cas_rel_path"]
            )
            by_sha = myactivity.SidecarArchiver.resolveBlob(
                paths.casRoot(), res["sha256"]
            )
            self.assertIsNotNone(by_rel)
            self.assertEqual(by_rel, by_sha)
            self.assertIsNone(
                myactivity.SidecarArchiver.resolveBlob(paths.casRoot(), "0" * 64)
            )

    def test_flow_pep549(self) -> None:
        """Verify PEP 549 package export unwraps SidecarArchiver cleanly."""
        importlib.import_module("mxy.qs.takeout.myactivity.SidecarArchiver")
        self.assertTrue(isinstance(myactivity.SidecarArchiver, type))


if __name__ == "__main__":
    unittest.main()
