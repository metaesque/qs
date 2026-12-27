"""Offline 1:1 unit tests for mxy.qs.takeout.contacts.SidecarArchiver."""

import hashlib
import importlib
import os
from pathlib import Path
import stat
import tempfile
import unittest

from mxy import qs  # Paths
from mxy.core import archive  # CasArchiveStore
from mxy.qs.takeout import contacts  # SidecarArchiver, VcardParser


class TestSidecarArchiver(unittest.TestCase):
    """Single-SUT tests for Contacts sidecar CAS symlinks and stem linking."""

    JPEG_A = b"\xff\xd8\xff\xe0\x00\x10JFIFsidecar-alpha"
    JPEG_B = b"\xff\xd8\xff\xe0\x00\x10JFIFsidecar-beta"
    JPEG_C = b"\xff\xd8\xff\xe0\x00\x10JFIFsidecar-gamma"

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
    def _seedLabelDir(
        paths: qs.Paths, label: str, files: dict[str, bytes]
    ) -> Path:
        """Create a Takeout/Contacts/{label} directory with loose sidecars."""
        l_dir = (
            paths.takeoutDir("wade@hq.example.com", "20261223-164813")
            / "Contacts"
            / label
        )
        l_dir.mkdir(parents=True, exist_ok=True)
        (l_dir / f"{label}.vcf").write_bytes(b"")
        for name, data in files.items():
            (l_dir / name).write_bytes(data)
        return l_dir

    def test_flow_export(self) -> None:
        """Keep contacts.SidecarArchiver bound to class after submodule import."""
        importlib.import_module("mxy.qs.takeout.contacts.SidecarArchiver")
        self.assertIsInstance(contacts.SidecarArchiver, type)

    def test_isSidecar(self) -> None:
        """Accept image sidecars and exclude .vcf, manifests, and dotfiles."""
        cls = contacts.SidecarArchiver
        self.assertTrue(cls.isSidecar(Path("Ada Lovelace.jpg")))
        self.assertTrue(cls.isSidecar(Path("Ada Lovelace (1).JPEG")))
        self.assertTrue(cls.isSidecar(Path("ada@example.org.png")))
        self.assertFalse(cls.isSidecar(Path("All Contacts.vcf")))
        self.assertFalse(cls.isSidecar(Path("All Contacts.manifest.json.gz")))
        self.assertFalse(cls.isSidecar(Path(".DS_Store")))

    def test_listSidecars(self) -> None:
        """List only sorted image sidecar files inside a label directory."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            l_dir = self._seedLabelDir(
                paths,
                "All Contacts",
                {"B.jpg": self.JPEG_B, "A.jpeg": self.JPEG_A, ".hidden.jpg": b"x"},
            )
            found = contacts.SidecarArchiver.listSidecars(l_dir)
            self.assertEqual([p.name for p in found], ["A.jpeg", "B.jpg"])

    def test_ensureGateway(self) -> None:
        """Create relative qs/data/archive symlink unless dry_run is True."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            gw_dry = contacts.SidecarArchiver.ensureGateway(
                paths, paths.casRoot(), dry_run=True
            )
            self.assertFalse(gw_dry.exists())
            gw = contacts.SidecarArchiver.ensureGateway(
                paths, paths.casRoot(), dry_run=False
            )
            self.assertTrue(gw.is_symlink())
            self.assertEqual(gw.resolve(), paths.casRoot().resolve())

    def test_parseStem(self) -> None:
        """Extract FN, email, and Takeout (N) duplicate indices accurately."""
        cls = contacts.SidecarArchiver
        p1 = cls.parseStem("Ada Lovelace.jpg")
        self.assertEqual(p1["base"], "Ada Lovelace")
        self.assertEqual(p1["dup_index"], 0)
        p2 = cls.parseStem("Ada Lovelace (2).jpg")
        self.assertEqual(p2["base"], "Ada Lovelace")
        self.assertEqual(p2["dup_index"], 2)
        p3 = cls.parseStem("ada@example.org(1).JPG")
        self.assertEqual(p3["email_key"], "ada@example.org")
        self.assertEqual(p3["dup_index"], 1)
        p4 = cls.parseStem("Smith (Work).jpg")
        self.assertEqual(p4["base"], "Smith (Work)")
        self.assertEqual(p4["dup_index"], 0)

    def test_archiveFile(self) -> None:
        """Archive sidecar to 0444 CAS blob, link relative POSIX, and rerun."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            l_dir = self._seedLabelDir(
                paths, "All Contacts", {"Ada Lovelace.jpg": self.JPEG_A}
            )
            cas_store = archive.CasArchiveStore(paths.casRoot())
            fp = l_dir / "Ada Lovelace.jpg"

            r1 = contacts.SidecarArchiver.archiveFile(
                fp,
                cas_store=cas_store,
                paths=paths,
                account="wade@hq.example.com",
                snapshot_id="20261223-164813",
                label="All Contacts",
            )
            self.assertTrue(r1["created"])
            self.assertEqual(
                r1["sha256"], hashlib.sha256(self.JPEG_A).hexdigest()
            )
            self.assertTrue(fp.is_symlink())
            raw_link = os.readlink(fp)
            self.assertFalse(raw_link.startswith("/"))
            self.assertTrue("archive/" in raw_link, raw_link)
            self.assertEqual(fp.read_bytes(), self.JPEG_A)
            self.assertEqual(stat.S_IMODE(fp.resolve().stat().st_mode), 0o444)

            r2 = contacts.SidecarArchiver.archiveFile(
                fp, cas_store=cas_store, paths=paths, label="All Contacts"
            )
            self.assertEqual(r2["status"], "already_symlink")
            self.assertEqual(r2["sha256"], r1["sha256"])

    def test_archiveFile_dryrun(self) -> None:
        """Preview sidecar archival in dry_run without mutating raw files."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            l_dir = self._seedLabelDir(
                paths, "Family", {"Ada.jpg": self.JPEG_A}
            )
            cas_store = archive.CasArchiveStore(paths.casRoot())
            fp = l_dir / "Ada.jpg"

            res = contacts.SidecarArchiver.archiveFile(
                fp, cas_store=cas_store, paths=paths, label="Family", dry_run=True
            )
            self.assertEqual(res["status"], "dry_run")
            self.assertTrue(res["created"])
            self.assertFalse(fp.is_symlink())
            self.assertFalse((paths.dataDir() / "archive").exists())

    def test_archiveFile_fallback(self) -> None:
        """Support verified manual CAS archival when cas_store is None."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            l_dir = self._seedLabelDir(
                paths, "Family", {"Grace.jpg": self.JPEG_B}
            )
            fp = l_dir / "Grace.jpg"

            r1 = contacts.SidecarArchiver.archiveFile(
                fp, cas_store=None, paths=paths, label="Family"
            )
            self.assertEqual(r1["status"], "stored")
            self.assertTrue(fp.is_symlink())
            self.assertEqual(fp.read_bytes(), self.JPEG_B)

            r2 = contacts.SidecarArchiver.archiveFile(
                fp, cas_store=None, paths=paths, label="Family"
            )
            self.assertEqual(r2["status"], "already_symlink")

    def test_archiveLabelDir(self) -> None:
        """Deduplicate identical sidecar bytes across two label folders."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            d1 = self._seedLabelDir(
                paths, "All Contacts", {"Ada.jpg": self.JPEG_A}
            )
            d2 = self._seedLabelDir(paths, "Family", {"Ada.jpg": self.JPEG_A})
            cas_store = archive.CasArchiveStore(paths.casRoot())

            r1 = contacts.SidecarArchiver.archiveLabelDir(
                d1, cas_store=cas_store, paths=paths, account="wade@hq.example.com"
            )
            self.assertEqual(r1["blobs_created"], 1)
            self.assertEqual(r1["blobs_deduplicated"], 0)
            self.assertFalse((d1 / "All Contacts.vcf").is_symlink())

            r2 = contacts.SidecarArchiver.archiveLabelDir(
                d2, cas_store=cas_store, paths=paths, account="wade@hq.example.com"
            )
            self.assertEqual(r2["blobs_created"], 0)
            self.assertEqual(r2["blobs_deduplicated"], 1)
            self.assertTrue((d2 / "Ada.jpg").is_symlink())

    def test_linkCards_stems(self) -> None:
        """Match FN, email, (N) duplicate, and orphan sidecars cleanly."""
        vcf = (
            "BEGIN:VCARD\nVERSION:3.0\nFN:Ada Lovelace\n"
            "EMAIL:ada@example.org\nEND:VCARD\n"
            "BEGIN:VCARD\nVERSION:3.0\nFN:Ada Lovelace\n"
            "EMAIL:ada2@example.org\nEND:VCARD\n"
            "BEGIN:VCARD\nVERSION:3.0\nEMAIL:solo@example.org\nEND:VCARD\n"
        )
        cards = contacts.VcardParser.parseText(vcf)
        archived = [
            {
                "filename": "Ada Lovelace.jpg",
                "label": "All Contacts",
                "sha256": "a" * 64,
                "size_bytes": 10,
                "mime": "image/jpeg",
                "ext": "jpg",
                "status": "stored",
                "cas_rel_path": "aaa/" + ("a" * 64) + ".jpg",
                "symlink_target": "../../archive/aaa/" + ("a" * 64) + ".jpg",
            },
            {
                "filename": "Ada Lovelace (1).jpg",
                "label": "All Contacts",
                "sha256": "b" * 64,
                "size_bytes": 12,
                "mime": "image/jpeg",
                "ext": "jpg",
                "status": "stored",
                "cas_rel_path": "bbb/" + ("b" * 64) + ".jpg",
                "symlink_target": "../../archive/bbb/" + ("b" * 64) + ".jpg",
            },
            {
                "filename": "solo@example.org.jpg",
                "label": "All Contacts",
                "sha256": "c" * 64,
                "size_bytes": 14,
                "mime": "image/jpeg",
                "ext": "jpg",
                "status": "stored",
                "cas_rel_path": "ccc/" + ("c" * 64) + ".jpg",
                "symlink_target": "../../archive/ccc/" + ("c" * 64) + ".jpg",
            },
            {
                "filename": "Unknown Person.jpg",
                "label": "All Contacts",
                "sha256": "d" * 64,
                "size_bytes": 16,
                "mime": "image/jpeg",
                "ext": "jpg",
                "status": "stored",
                "cas_rel_path": "ddd/" + ("d" * 64) + ".jpg",
                "symlink_target": "../../archive/ddd/" + ("d" * 64) + ".jpg",
            },
        ]
        res = contacts.SidecarArchiver.linkCards(
            cards, archived, label="All Contacts"
        )
        self.assertEqual(res["linked_count"], 3)
        self.assertEqual(res["orphan_count"], 1)
        self.assertEqual(res["refs_by_pos"][0][0]["sha256"], "a" * 64)
        self.assertEqual(res["refs_by_pos"][0][0]["match_kind"], "fn")
        self.assertEqual(res["refs_by_pos"][1][0]["sha256"], "b" * 64)
        self.assertEqual(res["refs_by_pos"][1][0]["match_kind"], "fn_dup")
        self.assertEqual(res["refs_by_pos"][2][0]["sha256"], "c" * 64)
        self.assertEqual(res["refs_by_pos"][2][0]["match_kind"], "email")
        self.assertEqual(res["orphans"][0]["filename"], "Unknown Person.jpg")

    def test_resolveBlob(self) -> None:
        """Resolve archived blob inside cas_root by rel path or 3-hex shard."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            l_dir = self._seedLabelDir(
                paths, "All Contacts", {"Ada.jpg": self.JPEG_C}
            )
            cas_store = archive.CasArchiveStore(paths.casRoot())
            info = contacts.SidecarArchiver.archiveFile(
                l_dir / "Ada.jpg", cas_store=cas_store, paths=paths
            )
            p1 = contacts.SidecarArchiver.resolveBlob(
                paths.casRoot(), info["sha256"], cas_rel_path=info["cas_rel_path"]
            )
            self.assertIsNotNone(p1)
            assert p1 is not None
            self.assertEqual(p1.read_bytes(), self.JPEG_C)
            p2 = contacts.SidecarArchiver.resolveBlob(
                paths.casRoot(), info["sha256"], ext="jpg"
            )
            self.assertEqual(p2, p1)
