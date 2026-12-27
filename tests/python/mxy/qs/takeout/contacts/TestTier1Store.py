"""Offline 1:1 unit tests for mxy.qs.takeout.contacts.Tier1Store."""

import base64
import hashlib
import importlib
import os
from pathlib import Path
import tempfile
import unittest

from mxy.core import archive  # CasArchiveStore
from mxy.qs.takeout import contacts  # Tier1Store, VcardParser

"""Offline 1:1 unit tests for mxy.qs.takeout.contacts.Tier1Store."""

"""Offline 1:1 unit tests for mxy.qs.takeout.contacts.Tier1Store."""

import base64
import hashlib
import importlib
import os
from pathlib import Path
import tempfile
import unittest

from mxy.core import archive  # CasArchiveStore
from mxy.qs.takeout import contacts  # Tier1Store, VcardParser


class _FakeCasStore:
    """Deterministic in-memory CasArchiveStore stub for unit tests."""

    def __init__(self, root: Path) -> None:
        """Bind fake CAS root and call counter."""
        self.root = root
        self.calls = 0

    def putBytes(self, data: bytes, filename: str = "") -> dict:
        """Store raw bytes by filename and return cas_path dict."""
        self.calls += 1
        target = self.root / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return {"cas_path": str(target)}


class TestTier1Store(unittest.TestCase):
    """Single-SUT tests for Contacts Tier-1 pack shards, photo CAS, and rebuilds."""

    JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIFcontact-photo"
    PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRsidecar"

    @classmethod
    def _sampleVcfBytes(cls) -> bytes:
        """Build a 2-contact .vcf fixture with an inline base64 JPEG photo."""
        b64 = base64.b64encode(cls.JPEG_BYTES).decode("ascii")
        return (
            "BEGIN:VCARD\r\n"
            "VERSION:3.0\r\n"
            "UID:uid-1\r\n"
            "FN:Ada Lovelace\r\n"
            "EMAIL:ada@example.org\r\n"
            "REV:2026-12-01T10:00:00Z\r\n"
            f"PHOTO;ENCODING=B;TYPE=JPEG:{b64}\r\n"
            "END:VCARD\r\n"
            "BEGIN:VCARD\r\n"
            "VERSION:3.0\r\n"
            "UID:uid-2\r\n"
            "FN:Grace Hopper\r\n"
            "TEL:+1-403-555-0199\r\n"
            "REV:2026-12-02T10:00:00Z\r\n"
            "END:VCARD\r\n"
        ).encode("utf-8")

    def test_manifestPathFor(self) -> None:
        """Place {stem}.manifest.json.gz beside the source .vcf file."""
        p = Path("/tmp/Takeout/Contacts/All Contacts.vcf")
        got = contacts.Tier1Store.manifestPathFor(p)
        self.assertEqual(got.name, "All Contacts.manifest.json.gz")

    def test_treeManifestPath(self) -> None:
        """Place contacts.manifest.json.gz at the Contacts tree root."""
        p = Path("/tmp/Takeout/Contacts")
        self.assertEqual(
            contacts.Tier1Store.treeManifestPath(p).name,
            "contacts.manifest.json.gz",
        )

    def test_unitSha256(self) -> None:
        """Recompute 64-hex SHA-256 over raw_vcard_b64 and handle empty units."""
        raw = b"BEGIN:VCARD\r\nFN:Ada\r\nEND:VCARD\r\n"
        unit = {"raw_vcard_b64": base64.b64encode(raw).decode("ascii")}
        self.assertEqual(
            contacts.Tier1Store.unitSha256(unit),
            hashlib.sha256(raw).hexdigest(),
        )
        self.assertEqual(contacts.Tier1Store.unitSha256({}), "")

    def test_buildUnit(self) -> None:
        """Build immutable Tier-1 unit preserving raw vCard bytes and photo refs."""
        card = contacts.VcardParser.parseText(
            "BEGIN:VCARD\nVERSION:3.0\nUID:u1\nFN:Ada\nEND:VCARD\n"
        )[0]
        unit = contacts.Tier1Store.buildUnit(card, photo_refs=[{"sha256": "abc"}])
        self.assertEqual(unit["content_sha256"], card["raw_sha256"])
        self.assertEqual(unit["uid"], "u1")
        self.assertEqual(unit["photo_refs"], [{"sha256": "abc"}])
        self.assertEqual(contacts.Tier1Store.unitSha256(unit), card["raw_sha256"])

    def test_archivePhoto_inline(self) -> None:
        """Archive inline photo bytes under cas_root content-addressed path."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = contacts.Tier1Store(root / "stream_cas", cas_root=root / "cas")
            ref = t1.archivePhoto(
                {"kind": "inline", "bytes": self.JPEG_BYTES, "mime": "image/jpeg", "ext": "jpg"}
            )
            self.assertTrue(ref["archived"])
            self.assertEqual(ref["sha256"], hashlib.sha256(self.JPEG_BYTES).hexdigest())
            self.assertTrue(Path(ref["cas_path"]).is_file())
            self.assertEqual(Path(ref["cas_path"]).read_bytes(), self.JPEG_BYTES)

    def test_archivePhoto_sidecar(self) -> None:
        """Resolve and archive relative sidecar photo inside source_dir only."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src_dir = root / "Takeout" / "Contacts"
            img = src_dir / "photos" / "grace.png"
            img.parent.mkdir(parents=True, exist_ok=True)
            img.write_bytes(self.PNG_BYTES)
            t1 = contacts.Tier1Store(root / "stream_cas", cas_root=root / "cas")
            ref = t1.archivePhoto(
                {"kind": "sidecar", "uri": "photos/grace.png", "bytes": None},
                source_dir=src_dir,
            )
            self.assertTrue(ref["archived"])
            self.assertEqual(ref["mime"], "image/png")
            self.assertEqual(ref["ext"], "png")
            self.assertTrue(Path(ref["cas_path"]).is_file())

            blocked = t1.archivePhoto(
                {"kind": "sidecar", "uri": "../../outside.png", "bytes": None},
                source_dir=src_dir,
            )
            self.assertFalse(blocked["archived"])

    def test_archivePhoto_store(self) -> None:
        """Route photo archival through an injected CasArchiveStore collaborator."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            fake_cas = _FakeCasStore(root / "fake_cas")
            t1 = contacts.Tier1Store(root / "stream_cas", cas_store=fake_cas)
            ref = t1.archivePhoto({"kind": "inline", "bytes": self.PNG_BYTES})
            self.assertTrue(ref["archived"])
            self.assertEqual(fake_cas.calls, 1)
            self.assertTrue(Path(ref["cas_path"]).is_file())

    def test_compactVcf(self) -> None:
        """Compact .vcf into Tier-1 shards, archive photos, and unlink on request."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = contacts.Tier1Store(root / "stream_cas", cas_root=root / "cas")
            vcf_p = root / "Takeout" / "Contacts" / "All.vcf"
            vcf_p.parent.mkdir(parents=True, exist_ok=True)
            vcf_p.write_bytes(self._sampleVcfBytes())

            res = t1.compactVcf(
                vcf_p,
                account="wade@hq.example.com",
                snapshot_id="20261223",
                remove_original=True,
            )
            self.assertEqual(res["stored_count"], 2)
            self.assertEqual(res["novel_count"], 2)
            self.assertEqual(res["dedup_count"], 0)
            self.assertEqual(res["photos_archived"], 1)
            self.assertTrue(res["parity_ok"])
            self.assertTrue(res["deleted_raw_monolith"])
            self.assertFalse(vcf_p.exists())
            self.assertTrue(Path(res["manifest_path"]).is_file())

    def test_compactVcf_dryrun(self) -> None:
        """Leave raw .vcf intact and write zero shards or manifests in dry_run."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = contacts.Tier1Store(root / "stream_cas", cas_root=root / "cas")
            vcf_p = root / "All.vcf"
            vcf_p.write_bytes(self._sampleVcfBytes())

            res = t1.compactVcf(vcf_p, dry_run=True, remove_original=True)
            self.assertEqual(res["stored_count"], 2)
            self.assertEqual(res["novel_count"], 2)
            self.assertFalse(res["deleted_raw_monolith"])
            self.assertTrue(vcf_p.is_file())
            self.assertFalse(Path(res["manifest_path"]).exists())
            self.assertEqual(t1.stats()["pack_records"], 0)

    def test_compactVcf_dedup(self) -> None:
        """Deduplicate identical vCard units 100% across consecutive snapshots."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = contacts.Tier1Store(root / "stream_cas", cas_root=root / "cas")
            v1 = root / "s1" / "All.vcf"
            v2 = root / "s2" / "All.vcf"
            v1.parent.mkdir(parents=True, exist_ok=True)
            v2.parent.mkdir(parents=True, exist_ok=True)
            v1.write_bytes(self._sampleVcfBytes())
            v2.write_bytes(self._sampleVcfBytes())

            t1.compactVcf(v1, snapshot_id="s1")
            res2 = t1.compactVcf(v2, snapshot_id="s2")
            self.assertEqual(res2["novel_count"], 0)
            self.assertEqual(res2["dedup_count"], 2)

    def test_compactVcf_empty(self) -> None:
        """Compact 0-byte .vcf files cleanly with parity_ok True."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = contacts.Tier1Store(root / "stream_cas", cas_root=root / "cas")
            empty_vcf = root / "Empty.vcf"
            empty_vcf.write_bytes(b"")
            res = t1.compactVcf(empty_vcf, snapshot_id="20261223-164813")
            self.assertEqual(res["stored_count"], 0)
            self.assertTrue(res["parity_ok"])

    @classmethod
    def _seedMultiLabelTree(cls, root: Path) -> Path:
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

    def test_discoverTree(self) -> None:
        """Discover per-label .vcf files and loose sidecars deterministically."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = self._seedMultiLabelTree(root)
            tree = contacts.Tier1Store.discoverTree(c_dir)
            self.assertEqual(
                [e["label"] for e in tree["labels"]],
                ["All Contacts", "Empty Group", "Family"],
            )
            self.assertEqual(len(tree["labels"][0]["sidecar_files"]), 2)

    def test_compactTree(self) -> None:
        """Compact multi-label tree, symlink sidecars to CAS, and dedup reruns."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = self._seedMultiLabelTree(root)
            cas = archive.CasArchiveStore(root / "cas")
            t1 = contacts.Tier1Store(root / "stream_cas", cas_store=cas)

            res = t1.compactTree(
                c_dir, account="wade@hq.example.com", snapshot_id="20261223-164813"
            )
            self.assertTrue(res["parity_ok"])
            self.assertEqual(res["label_count"], 3)
            self.assertEqual(res["vcf_count"], 3)
            self.assertEqual(res["empty_vcf_count"], 1)
            self.assertEqual(res["fallback_rev"], "2026-12-23T16:48:13Z")
            self.assertEqual(res["sidecars_total"], 3)
            self.assertEqual(res["sidecars_created"], 2)
            self.assertEqual(res["sidecars_dedup"], 1)
            self.assertEqual(res["sidecars_linked"], 2)
            self.assertEqual(res["sidecars_orphan"], 1)
            sc_path = c_dir / "All Contacts" / "Ada Lovelace.jpg"
            self.assertTrue(sc_path.is_symlink())
            self.assertFalse(os.readlink(sc_path).startswith("/"))
            units = list(t1.iterManifest(res["manifest_path"]))
            self.assertEqual(units[0]["rev"], "2026-12-23T16:48:13Z")
            self.assertEqual(
                units[0]["photo_refs"][0]["sha256"],
                hashlib.sha256(self.JPEG_BYTES).hexdigest(),
            )

            res2 = t1.compactTree(
                c_dir, account="wade@hq.example.com", snapshot_id="20261223-164813"
            )
            self.assertEqual(res2["sidecars_already_linked"], 3)
            self.assertEqual(res2["novel_count"], 0)

    def test_compactTree_dryrun(self) -> None:
        """Keep raw sidecars, .vcf files, and manifests untouched in dry_run."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = self._seedMultiLabelTree(root)
            cas = archive.CasArchiveStore(root / "cas")
            t1 = contacts.Tier1Store(root / "stream_cas", cas_store=cas)
            res = t1.compactTree(
                c_dir, snapshot_id="20261223-164813", dry_run=True
            )
            self.assertEqual(res["sidecars_total"], 3)
            self.assertFalse((c_dir / "All Contacts" / "Ada Lovelace.jpg").is_symlink())
            self.assertFalse(Path(res["manifest_path"]).exists())

    def test_verifyParity(self) -> None:
        """Pass on intact Tier-1 units and fail when stored vCard bytes are tampered."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = contacts.Tier1Store(root / "stream_cas", cas_root=root / "cas")
            vcf_p = root / "All.vcf"
            vcf_p.write_bytes(self._sampleVcfBytes())
            comp = t1.compactVcf(vcf_p)
            m_path = Path(comp["manifest_path"])

            ok = t1.verifyParity(m_path, expected_count=2)
            self.assertTrue(ok["ok"])

            units = list(t1.iterManifest(m_path))
            t1_bad = contacts.Tier1Store(root / "bad_cas")
            bad_u = dict(units[0])
            bad_u["raw_vcard_b64"] = base64.b64encode(b"TAMPERED").decode("ascii")
            t1_bad.unit_store.putUnit(bad_u["content_sha256"], bad_u)
            t1_bad.unit_store.putUnit(units[1]["content_sha256"], units[1])
            fail = t1_bad.verifyParity(m_path, expected_count=2)
            self.assertFalse(fail["ok"])
            self.assertEqual(len(fail["digest_mismatches"]), 1)

    def test_iterManifest(self) -> None:
        """Yield Tier-1 contact units in exact snapshot manifest order."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = contacts.Tier1Store(root / "stream_cas", cas_root=root / "cas")
            vcf_p = root / "All.vcf"
            vcf_p.write_bytes(self._sampleVcfBytes())
            comp = t1.compactVcf(vcf_p)
            units = list(t1.iterManifest(comp["manifest_path"]))
            self.assertEqual([u["uid"] for u in units], ["uid-1", "uid-2"])

    def test_iterUnits(self) -> None:
        """Yield stored Tier-1 units from pack shards with optional SHA filtering."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = contacts.Tier1Store(root / "stream_cas", cas_root=root / "cas")
            vcf_p = root / "All.vcf"
            vcf_p.write_bytes(self._sampleVcfBytes())
            t1.compactVcf(vcf_p)
            all_units = list(t1.iterUnits())
            self.assertEqual(len(all_units), 2)
            sub = list(t1.iterUnits(wanted_shas={all_units[0]["content_sha256"]}))
            self.assertEqual(len(sub), 1)
            self.assertEqual(sub[0]["uid"], all_units[0]["uid"])

    def test_reconstructVcf(self) -> None:
        """Verify and atomically reconstruct a parseable .vcf file from shards."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = contacts.Tier1Store(root / "stream_cas", cas_root=root / "cas")
            vcf_p = root / "All.vcf"
            vcf_p.write_bytes(self._sampleVcfBytes())
            comp = t1.compactVcf(vcf_p)
            m_path = Path(comp["manifest_path"])

            ver = t1.reconstructVcf(m_path, verify_only=True)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["contact_count"], 2)

            out_vcf = root / "rebuilt.vcf"
            reb = t1.reconstructVcf(m_path, output_path=out_vcf)
            self.assertTrue(reb["ok"])
            re_parsed = list(contacts.VcardParser.iterFile(out_vcf))
            self.assertEqual([c["fn"] for c in re_parsed], ["Ada Lovelace", "Grace Hopper"])

    def test_reconstructTree(self) -> None:
        """Restore multi-label .vcf files, 0B files, and CAS sidecars cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = self._seedMultiLabelTree(root)
            cas = archive.CasArchiveStore(root / "cas")
            t1 = contacts.Tier1Store(root / "stream_cas", cas_store=cas)
            comp = t1.compactTree(
                c_dir, account="wade@hq.example.com", snapshot_id="20261223-164813"
            )
            m_path = Path(comp["manifest_path"])

            ver = t1.reconstructTree(m_path, verify_only=True)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["vcf_count"], 3)
            self.assertEqual(ver["empty_vcf_count"], 1)
            self.assertEqual(ver["sidecars_restored"], 3)

            out_dir = root / "rebuilt_contacts"
            reb = t1.reconstructTree(m_path, output_dir=out_dir)
            self.assertTrue(reb["ok"])
            self.assertEqual(
                (out_dir / "Empty Group" / "Empty Group.vcf").read_bytes(), b""
            )
            self.assertEqual(
                (out_dir / "All Contacts" / "Ada Lovelace.jpg").read_bytes(),
                self.JPEG_BYTES,
            )
            self.assertEqual(
                (out_dir / "All Contacts" / "Orphan Face.jpg").read_bytes(),
                self.PNG_BYTES,
            )
            re_cards = list(
                contacts.VcardParser.iterFile(
                    out_dir / "All Contacts" / "All Contacts.vcf"
                )
            )
            self.assertEqual([c["fn"] for c in re_cards], ["Ada Lovelace"])

            bad = t1.reconstructTree(
                m_path, verify_only=True, cas_root=root / "empty_cas"
            )
            self.assertFalse(bad["ok"])
            self.assertEqual(len(bad["sidecars_missing"]), 3)

    def test_stats(self) -> None:
        """Report pack-shard record and shard counts via stats."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = contacts.Tier1Store(root / "stream_cas", cas_root=root / "cas")
            vcf_p = root / "All.vcf"
            vcf_p.write_bytes(self._sampleVcfBytes())
            t1.compactVcf(vcf_p)
            st = t1.stats()
            self.assertEqual(st["pack_records"], 2)
            self.assertGreaterEqual(st["pack_shards"], 1)

    def test_flow_export(self) -> None:
        """Keep contacts.Tier1Store bound to the class after submodule import."""
        importlib.import_module("mxy.qs.takeout.contacts.Tier1Store")
        self.assertIsInstance(contacts.Tier1Store, type)
