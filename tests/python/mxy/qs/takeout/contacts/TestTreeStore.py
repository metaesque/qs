"""Offline 1:1 unit tests for mxy.qs.takeout.contacts.TreeStore."""

import hashlib
import importlib
import os
from pathlib import Path
import tempfile
import unittest

from mxy.core import archive  # CasArchiveStore
from mxy.qs.takeout import contacts  # Tier1Store, TreeStore, VcardParser


class TestTreeStore(unittest.TestCase):
    """Single-SUT tests covering multi-label Contacts tree compact and rebuild."""

    JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIFtree-photo"
    PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRorphan"

    @classmethod
    def _seedTree(cls, root: Path) -> Path:
        """Create a multi-label Takeout/Contacts tree with sidecars and 0B vcf."""
        c_dir = root / "Takeout" / "Contacts"
        all_dir = c_dir / "All Contacts"
        fam_dir = c_dir / "Family"
        empty_dir = c_dir / "Empty Group"
        for d in (all_dir, fam_dir, empty_dir):
            d.mkdir(parents=True, exist_ok=True)
        card = (
            "BEGIN:VCARD\r\nVERSION:3.0\r\nUID:u-ada\r\nFN:Ada Lovelace\r\n"
            "EMAIL:ada@example.org\r\nEND:VCARD\r\n"
        )
        (all_dir / "All Contacts.vcf").write_text(card, encoding="utf-8")
        (all_dir / "Ada Lovelace.jpg").write_bytes(cls.JPEG_BYTES)
        (all_dir / "Orphan Face.jpg").write_bytes(cls.PNG_BYTES)
        (fam_dir / "Family.vcf").write_text(card, encoding="utf-8")
        (fam_dir / "Ada Lovelace.jpg").write_bytes(cls.JPEG_BYTES)
        (empty_dir / "Empty Group.vcf").write_bytes(b"")
        return c_dir

    def test_manifestPath(self) -> None:
        """Return contacts.manifest.json.gz at the Contacts tree root."""
        got = contacts.TreeStore.manifestPath(Path("/tmp/Takeout/Contacts"))
        self.assertEqual(got.name, "contacts.manifest.json.gz")

    def test_discover(self) -> None:
        """Discover sorted label folders, .vcf files, and loose sidecars."""
        with tempfile.TemporaryDirectory() as tmp:
            c_dir = self._seedTree(Path(tmp).resolve())
            tree = contacts.TreeStore.discover(c_dir)
            self.assertEqual(
                [e["label"] for e in tree["labels"]],
                ["All Contacts", "Empty Group", "Family"],
            )
            self.assertEqual(len(tree["labels"][0]["sidecar_files"]), 2)

    def test_compact(self) -> None:
        """Compact multi-label tree, symlink sidecars to CAS, and dedup rerun."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = self._seedTree(root)
            cas = archive.CasArchiveStore(root / "cas")
            t1 = contacts.Tier1Store(root / "stream_cas", cas_store=cas)

            res = contacts.TreeStore.compact(
                t1, c_dir, account="wade@hq.example.com", snapshot_id="20261223-164813"
            )
            self.assertTrue(res["parity_ok"])
            self.assertEqual(res["label_count"], 3)
            self.assertEqual(res["empty_vcf_count"], 1)
            self.assertEqual(res["sidecars_total"], 3)
            self.assertEqual(res["sidecars_created"], 2)
            self.assertEqual(res["sidecars_dedup"], 1)
            self.assertEqual(res["sidecars_linked"], 2)
            self.assertEqual(res["sidecars_orphan"], 1)
            sc_p = c_dir / "All Contacts" / "Ada Lovelace.jpg"
            self.assertTrue(sc_p.is_symlink())
            self.assertFalse(os.readlink(sc_p).startswith("/"))
            units = list(t1.iterManifest(res["manifest_path"]))
            self.assertEqual(
                units[0]["photo_refs"][0]["sha256"],
                hashlib.sha256(self.JPEG_BYTES).hexdigest(),
            )

            res2 = contacts.TreeStore.compact(
                t1, c_dir, account="wade@hq.example.com", snapshot_id="20261223-164813"
            )
            self.assertEqual(res2["sidecars_already_linked"], 3)
            self.assertEqual(res2["novel_count"], 0)

    def test_compact_dryrun(self) -> None:
        """Leave raw .vcf files, sidecars, and manifests untouched in dry_run."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = self._seedTree(root)
            cas = archive.CasArchiveStore(root / "cas")
            t1 = contacts.Tier1Store(root / "stream_cas", cas_store=cas)
            res = contacts.TreeStore.compact(
                t1, c_dir, snapshot_id="20261223-164813", dry_run=True
            )
            self.assertEqual(res["sidecars_total"], 3)
            self.assertFalse((c_dir / "All Contacts" / "Ada Lovelace.jpg").is_symlink())
            self.assertFalse(Path(res["manifest_path"]).exists())

    def test_reconstruct(self) -> None:
        """Verify and rebuild label directories, 0B .vcf files, and CAS images."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = self._seedTree(root)
            cas = archive.CasArchiveStore(root / "cas")
            t1 = contacts.Tier1Store(root / "stream_cas", cas_store=cas)
            comp = contacts.TreeStore.compact(
                t1, c_dir, account="wade@hq.example.com", snapshot_id="20261223-164813"
            )
            m_path = Path(comp["manifest_path"])

            ver = contacts.TreeStore.reconstruct(t1, m_path, verify_only=True)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["sidecars_restored"], 3)

            out_dir = root / "rebuilt"
            reb = contacts.TreeStore.reconstruct(t1, m_path, output_dir=out_dir)
            self.assertTrue(reb["ok"])
            self.assertEqual(
                (out_dir / "Empty Group" / "Empty Group.vcf").read_bytes(), b""
            )
            self.assertEqual(
                (out_dir / "All Contacts" / "Ada Lovelace.jpg").read_bytes(),
                self.JPEG_BYTES,
            )
            re_cards = list(
                contacts.VcardParser.iterFile(
                    out_dir / "All Contacts" / "All Contacts.vcf"
                )
            )
            self.assertEqual([c["fn"] for c in re_cards], ["Ada Lovelace"])

            bad = contacts.TreeStore.reconstruct(
                t1, m_path, verify_only=True, cas_root=root / "empty_cas"
            )
            self.assertFalse(bad["ok"])
            self.assertEqual(len(bad["sidecars_missing"]), 3)

    def test_flow_export(self) -> None:
        """Keep contacts.TreeStore bound to the class after submodule import."""
        importlib.import_module("mxy.qs.takeout.contacts.TreeStore")
        self.assertIsInstance(contacts.TreeStore, type)
