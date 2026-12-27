"""Offline 1:1 unit tests for mxy.qs.takeout.contacts.ContactsStream."""

import base64
import hashlib
import importlib
import json
import os
from pathlib import Path
import tempfile
import unittest

from mxy import qs  # Paths
from mxy.qs import cli, takeout  # ProgressReporter, StreamRegistry
from mxy.qs.takeout import contacts  # ContactsStream


class TestContactsStream(unittest.TestCase):
    """Single-SUT tests covering ContactsStream lifecycle and StreamRegistry."""

    JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIFstream-photo"

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths and CAS root inside a resolved temp dir."""
        base = Path(tmp).resolve()
        root = (base / "projects").resolve()
        cas_root = (base / "cas_store").resolve()
        cas_root.mkdir(parents=True, exist_ok=True)
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, archiveRoot=cas_root, environ={})

    @classmethod
    def _seedSnapshot(
        cls, paths: qs.Paths, account: str, snap: str, extra_phone: str = ""
    ) -> Path:
        """Write a Takeout/Contacts/All Contacts.vcf snapshot on disk."""
        c_dir = paths.takeoutDir(account, snap) / "Contacts"
        c_dir.mkdir(parents=True, exist_ok=True)
        b64 = base64.b64encode(cls.JPEG_BYTES).decode("ascii")
        extra_line = f"TEL;TYPE=WORK:{extra_phone}\r\n" if extra_phone else ""
        vcf = c_dir / "All Contacts.vcf"
        vcf.write_bytes(
            (
                "BEGIN:VCARD\r\n"
                "VERSION:3.0\r\n"
                "UID:uid-ada\r\n"
                "FN:Ada Lovelace\r\n"
                "EMAIL;TYPE=WORK:ada@example.org\r\n"
                "TEL;TYPE=CELL:(403) 555-0101\r\n"
                f"{extra_line}"
                "REV:2026-12-20T10:00:00Z\r\n"
                f"PHOTO;ENCODING=B;TYPE=JPEG:{b64}\r\n"
                "END:VCARD\r\n"
            ).encode("utf-8")
        )
        return vcf

    def test_discoverTargets(self) -> None:
        """Discover .vcf snapshots under Takeout/Contacts/ for an account."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths, "wade@hq.example.com", "20261220-100000")
            stream = contacts.ContactsStream(paths=paths, account="wade@hq.example.com")
            targets = stream.discoverTargets()
            self.assertEqual(len(targets), 1)
            self.assertEqual(targets[0]["snapshot_id"], "20261220-100000")
            self.assertTrue(targets[0]["has_raw"])

    def test_getRaw(self) -> None:
        """Compact .vcf into Tier-1 shards and archive photo under casRoot."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths, "wade@hq.example.com", "20261220-100000")
            stream = contacts.ContactsStream(paths=paths, account="wade@hq.example.com")
            res = stream.getRaw(remove_original=True)
            self.assertEqual(res["stored"], 1)
            self.assertEqual(res["photos_archived"], 1)
            self.assertEqual(res["deleted_monoliths"], 1)

    def test_splitRaw(self) -> None:
        """Build Tier-2 PersonDirectory from compacted Tier-1 manifests."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths, "wade@hq.example.com", "20261220-100000")
            stream = contacts.ContactsStream(paths=paths, account="wade@hq.example.com")
            stream.getRaw(remove_original=True)
            res = stream.splitRaw()
            self.assertEqual(res["person_count"], 1)
            self.assertEqual(res["email_index_count"], 1)
            self.assertEqual(res["phone_index_count"], 1)
            pdir = stream.personDirectory()
            hit = pdir.lookupPhone("403-555-0101")
            self.assertIsNotNone(hit)
            assert hit is not None
            self.assertEqual(hit["fn"], "Ada Lovelace")

    def test_ingest(self) -> None:
        """Run end-to-end ingest across two snapshots and union-merge phones."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths, "wade@hq.example.com", "20261220-100000")
            stream = contacts.ContactsStream(paths=paths, account="wade@hq.example.com")
            r1 = stream.ingest(remove_original=False)
            self.assertEqual(r1["intermediary"]["person_count"], 1)
            self.assertGreaterEqual(len(r1["output_rel_paths"]), 3)

            self._seedSnapshot(
                paths, "wade@hq.example.com", "20261221-100000", extra_phone="403-555-0199"
            )
            r2 = stream.ingest(remove_original=False)
            self.assertEqual(r2["snapshots_selected"], ["20261221-100000"])
            self.assertEqual(r2["intermediary"]["person_count"], 1)
            self.assertEqual(r2["intermediary"]["phone_index_count"], 2)

    def test_ingest_progress(self) -> None:
        """Forward a live ProgressReporter through ingest without TypeError."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths, "wade@hq.example.com", "20261220-100000")
            lines = []
            rep = takeout.ProgressReporter(
                sink_fn=lines.append, every_entries=1, stage="contacts"
            )
            stream = contacts.ContactsStream(paths=paths, account="wade@hq.example.com")
            res = stream.ingest(remove_original=False, progress=rep)
            self.assertEqual(res["raw"]["stored"], 1)
            self.assertEqual(rep.scanned_entries, 1)
            self.assertGreaterEqual(len(lines), 1)

    def test_cleanRaw(self) -> None:
        """Audit Tier-1 shards and Tier-2 PersonDirectory counts via cleanRaw."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths, "wade@hq.example.com", "20261220-100000")
            stream = contacts.ContactsStream(paths=paths, account="wade@hq.example.com")
            stream.ingest()
            audit = stream.cleanRaw()
            self.assertEqual(audit["stream"], "contacts")
            self.assertEqual(audit["tier1"]["pack_records"], 1)
            self.assertEqual(audit["tier2"]["person_count"], 1)

    def test_reconstruct(self) -> None:
        """Verify and reconstruct latest snapshot .vcf from Tier-1 shards."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths, "wade@hq.example.com", "20261220-100000")
            stream = contacts.ContactsStream(paths=paths, account="wade@hq.example.com")
            stream.ingest(remove_original=True)
            ver = stream.reconstruct(verify_only=True)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["contact_count"], 1)

    def test_ingest_tree(self) -> None:
        """Ingest multi-label tree, link CAS symlinks, and reconstruct dir."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            c_dir = paths.takeoutDir("wade@hq.example.com", "20261223-164813") / "Contacts"
            all_dir = c_dir / "All Contacts"
            fam_dir = c_dir / "Family"
            empty_dir = c_dir / "Empty"
            for d in (all_dir, fam_dir, empty_dir):
                d.mkdir(parents=True, exist_ok=True)
            card = (
                "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Ada Lovelace\r\n"
                "EMAIL:ada@example.org\r\n"
                "PHOTO:https\\://lh3.googleusercontent.com/contacts/ada\r\n"
                "END:VCARD\r\n"
            )
            (all_dir / "All Contacts.vcf").write_text(card, encoding="utf-8")
            (all_dir / "Ada Lovelace.jpg").write_bytes(self.JPEG_BYTES)
            (all_dir / "Orphan.jpg").write_bytes(b"\xff\xd8\xff\xe0orphan")
            (fam_dir / "Family.vcf").write_text(card, encoding="utf-8")
            (fam_dir / "Ada Lovelace.jpg").write_bytes(self.JPEG_BYTES)
            (empty_dir / "Empty.vcf").write_bytes(b"")

            stream = contacts.ContactsStream(paths=paths, account="wade@hq.example.com")
            res = stream.ingest(remove_original=False)
            raw = res["raw"]
            self.assertEqual(raw["label_count"], 3)
            self.assertEqual(raw["empty_vcf_count"], 1)
            self.assertEqual(raw["sidecars_total"], 3)
            self.assertEqual(raw["sidecars_created"], 2)
            self.assertEqual(raw["sidecars_dedup"], 1)
            self.assertEqual(raw["sidecars_linked"], 2)
            self.assertEqual(raw["sidecars_orphan"], 1)
            sc_p = all_dir / "Ada Lovelace.jpg"
            self.assertTrue(sc_p.is_symlink())
            self.assertFalse(os.readlink(sc_p).startswith("/"))
            self.assertTrue("archive/" in os.readlink(sc_p))

            p = stream.personDirectory().lookupEmail("ada@example.org")
            self.assertIsNotNone(p)
            assert p is not None
            self.assertEqual(p["rev"], "2026-12-23T16:48:13Z")
            self.assertEqual(p["labels"], ["All Contacts", "Family"])
            self.assertEqual(len(p["photo_refs"]), 1)
            self.assertEqual(p["photo_refs"][0]["kind"], "sidecar")
            self.assertEqual(
                p["photo_refs"][0]["labels"], ["All Contacts", "Family"]
            )
            self.assertEqual(
                p["photo_urls"],
                ["https://lh3.googleusercontent.com/contacts/ada"],
            )

            out_dir = Path(tmp).resolve() / "rebuilt_tree"
            reb = stream.reconstruct(output_dir=out_dir)
            self.assertTrue(reb["ok"])
            self.assertEqual(reb["sidecars_restored"], 3)
            self.assertEqual((out_dir / "Empty" / "Empty.vcf").read_bytes(), b"")
            self.assertEqual(
                (out_dir / "All Contacts" / "Ada Lovelace.jpg").read_bytes(),
                self.JPEG_BYTES,
            )

    @classmethod
    def _materializeProtoTree(cls, dest_dir: Path) -> dict:
        """Materialize tracked prototype fixtures into an isolated Contacts dir."""
        fix_dir = Path(__file__).resolve().parents[5] / "fixtures" / "takeout" / "contacts"
        manifest = json.loads((fix_dir / "tree_manifest.json").read_text(encoding="utf-8"))
        sidecar_bytes: dict = {}
        for entry in manifest["labels"]:
            l_dir = dest_dir / str(entry["label"])
            l_dir.mkdir(parents=True, exist_ok=True)
            src_vcf = fix_dir / str(entry["vcf_fixture"])
            raw_vcf = src_vcf.read_bytes()
            if src_vcf.name == "empty.vcf" or raw_vcf.lstrip().startswith(b"#"):
                raw_vcf = b""
            (l_dir / str(entry["vcf_name"])).write_bytes(raw_vcf)
            for sc in entry.get("sidecars") or ():
                raw = base64.b64decode(str(sc["b64"]).encode("ascii"))
                fname = str(sc["filename"])
                (l_dir / fname).write_bytes(raw)
                sidecar_bytes[f"{entry['label']}/{fname}"] = raw
        return {"manifest": manifest, "sidecar_bytes": sidecar_bytes}

    def test_flow_proto_tree(self) -> None:
        """Verify end-to-end ingest, CAS symlinks, and reconstruct on proto fixtures."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            c_dir = paths.takeoutDir("wade@hq.example.com", "20261223-164813") / "Contacts"
            mat = self._materializeProtoTree(c_dir)
            sc_bytes = mat["sidecar_bytes"]
            stream = contacts.ContactsStream(paths=paths, account="wade@hq.example.com")

            res = stream.ingest(remove_original=False)
            raw = res["raw"]
            self.assertEqual(raw["label_count"], 3)
            self.assertEqual(raw["empty_vcf_count"], 1)
            self.assertEqual(raw["sidecars_total"], 6)
            self.assertEqual(raw["sidecars_created"], 5)
            self.assertEqual(raw["sidecars_dedup"], 1)
            self.assertEqual(raw["sidecars_linked"], 5)
            self.assertEqual(raw["sidecars_orphan"], 1)
            for rel_p in sc_bytes:
                sp = c_dir / rel_p
                self.assertTrue(sp.is_symlink(), rel_p)
                self.assertFalse(os.readlink(sp).startswith("/"))
                self.assertTrue("archive/" in os.readlink(sp))

            pdir = stream.personDirectory()
            ada = pdir.lookupEmail("ada@example.org")
            self.assertIsNotNone(ada)
            assert ada is not None
            self.assertEqual(ada["labels"], ["All Contacts", "Family"])
            self.assertEqual(ada["rev"], "2025-05-01T10:00:00Z")
            self.assertEqual(ada["addresses"][0]["extra"], ["CA"])
            self.assertEqual(ada["phones"][0]["types"], ["cell"])
            self.assertEqual(ada["phones"][0]["label"], "")
            self.assertEqual(
                ada["photo_urls"],
                ["https://lh3.googleusercontent.com/contacts/ada"],
            )
            self.assertEqual(len(ada["photo_refs"]), 1)
            self.assertEqual(
                ada["photo_refs"][0]["sha256"],
                hashlib.sha256(sc_bytes["All Contacts/Ada Lovelace.jpg"]).hexdigest(),
            )
            g1 = pdir.lookupEmail("grace1@example.org")
            g2 = pdir.lookupEmail("grace2@example.org")
            solo = pdir.lookupEmail("solo@example.org")
            assert g1 is not None and g2 is not None and solo is not None
            self.assertEqual(g1["rev"], "2026-12-23T16:48:13Z")
            self.assertEqual(
                g1["photo_refs"][0]["sha256"],
                hashlib.sha256(sc_bytes["All Contacts/Grace Hopper.jpg"]).hexdigest(),
            )
            self.assertEqual(
                g2["photo_refs"][0]["sha256"],
                hashlib.sha256(sc_bytes["All Contacts/Grace Hopper (1).jpg"]).hexdigest(),
            )
            self.assertEqual(
                solo["photo_refs"][0]["sha256"],
                hashlib.sha256(sc_bytes["All Contacts/solo@example.org.jpg"]).hexdigest(),
            )

            res2 = stream.ingest(remove_original=False, skip_ingested=False)
            self.assertEqual(res2["raw"]["sidecars_already_linked"], 6)
            self.assertEqual(res2["raw"]["novel"], 0)
            st = stream.cleanRaw()["tier2"]
            self.assertEqual(st["person_count"], 4)
            self.assertEqual(st["sidecar_photo_count"], 4)
            self.assertEqual(st["photo_url_count"], 1)

            ver = stream.reconstruct(verify_only=True)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["sidecars_restored"], 6)
            out_dir = Path(tmp).resolve() / "rebuilt_proto"
            reb = stream.reconstruct(output_dir=out_dir)
            self.assertTrue(reb["ok"])
            self.assertEqual((out_dir / "Empty Group" / "Empty Group.vcf").read_bytes(), b"")
            for rel_p, expected_b in sc_bytes.items():
                self.assertEqual((out_dir / rel_p).read_bytes(), expected_b)

    def test_flow_registry(self) -> None:
        """Verify cli.StreamRegistry discovers contacts -> ContactsStream."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            reg = cli.StreamRegistry(paths=paths)
            entry = reg.get("contacts")
            self.assertIsNotNone(entry)
            assert entry is not None
            self.assertIs(entry["stream_cls"], contacts.ContactsStream)
            self.assertEqual(entry["scope_kind"], "account")

    def test_flow_export(self) -> None:
        """Keep contacts.ContactsStream bound to the class after import."""
        importlib.import_module("mxy.qs.takeout.contacts.ContactsStream")
        self.assertIsInstance(contacts.ContactsStream, type)
