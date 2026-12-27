"""Offline 1:1 unit tests for mxy.qs.takeout.contacts.PersonDirectory."""

import importlib
from pathlib import Path
import tempfile
import unittest

from mxy import qs  # Paths
from mxy.qs import proto  # EventFrameStore
from mxy.qs.takeout import contacts  # PersonDirectory


class TestPersonDirectory(unittest.TestCase):
    """Single-SUT tests covering Tier-2 PersonDirectory persistence and queries."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create an isolated qs.Paths workspace inside a resolved temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _sampleCards() -> list:
        """Build two parsed vCard fixtures with emails, phones, and REV dates."""
        return [
            {
                "raw_sha256": "a" * 64,
                "uid": "uid-ada",
                "fn": "Ada Lovelace",
                "org": ["Analytical Engine Lab"],
                "title": "Chief Mathematician",
                "emails": [{"value": "Ada@Example.ORG", "types": ["work"]}],
                "phones": [{"value": "(403) 555-0101", "types": ["cell"]}],
                "categories": ["Founders"],
                "notes": ["Met in Calgary"],
                "rev": "2026-12-18T12:00:00Z",
                "photos": [{"kind": "inline", "sha256": "1" * 64, "ext": "jpg"}],
            },
            {
                "raw_sha256": "b" * 64,
                "uid": "uid-grace",
                "fn": "Grace Hopper",
                "org": ["Compiler Group"],
                "emails": [{"value": "grace@example.org", "types": ["work"]}],
                "phones": [{"value": "+1-555-010-9999", "types": ["work"]}],
                "rev": "20261219T093000Z",
            },
        ]

    def test_upsertContacts_merge(self) -> None:
        """Union-merge across snapshots and write persons, dir index, and pbl.gz."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            pdir = contacts.PersonDirectory(
                paths,
                account="wade@hq.example.com",
                clock_fn=lambda: "2026-12-23T11:00:00Z",
            )
            r1 = pdir.upsertContacts(self._sampleCards(), snapshot_id="20261219")
            self.assertEqual(r1["person_count"], 2)
            self.assertEqual(r1["email_index_count"], 2)
            self.assertEqual(r1["phone_index_count"], 2)
            self.assertEqual(r1["days_written"], 2)

            # Second snapshot adds a new phone to Ada via shared email.
            r2 = pdir.upsertContacts(
                [
                    {
                        "raw_sha256": "c" * 64,
                        "fn": "Ada Byron",
                        "emails": [{"value": "ada@example.org"}],
                        "phones": [{"value": "403-555-0199"}],
                        "rev": "2026-12-20T08:00:00Z",
                    }
                ],
                snapshot_id="20261220",
            )
            self.assertEqual(r2["person_count"], 2)
            self.assertEqual(r2["phone_index_count"], 3)
            pbl = pdir.day_ledger.dayPath("2026-12-19", "pbl.gz")
            self.assertTrue(pbl.is_file())
            ver = proto.EventFrameStore.verifyFile(pbl)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["frame_count"], 1)

    def test_upsertContacts_reset(self) -> None:
        """Reset clears prior persons, indexes, and daily ledgers cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            pdir = contacts.PersonDirectory(paths, account="wade@hq.example.com")
            pdir.upsertContacts(self._sampleCards(), snapshot_id="s1")
            res = pdir.upsertContacts(
                [self._sampleCards()[0]], snapshot_id="s2", reset=True
            )
            self.assertEqual(res["person_count"], 1)
            self.assertIsNone(pdir.lookupEmail("grace@example.org"))
            self.assertEqual(pdir.day_ledger.listDates(), ["2026-12-18"])

    def test_lookupEmail(self) -> None:
        """Resolve case-insensitive and mailto-wrapped email lookups."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            pdir = contacts.PersonDirectory(paths, account="wade@hq.example.com")
            pdir.upsertContacts(self._sampleCards(), write_ledger=False)
            hit = pdir.lookupEmail("MAILTO:ADA@EXAMPLE.ORG")
            self.assertIsNotNone(hit)
            assert hit is not None
            self.assertEqual(hit["fn"], "Ada Lovelace")
            self.assertIsNone(pdir.lookupEmail("missing@example.org"))

    def test_lookupPhone(self) -> None:
        """Normalize raw NANP and E.164 queries to match canonical person."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            pdir = contacts.PersonDirectory(paths, account="wade@hq.example.com")
            pdir.upsertContacts(self._sampleCards(), write_ledger=False)
            hit = pdir.lookupPhone("403.555.0101")
            self.assertIsNotNone(hit)
            assert hit is not None
            self.assertEqual(hit["fn"], "Ada Lovelace")
            self.assertIsNone(pdir.lookupPhone("911"))

    def test_lookupPerson(self) -> None:
        """Look up a canonical person directly by person_id."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            pdir = contacts.PersonDirectory(paths, account="wade@hq.example.com")
            pdir.upsertContacts(self._sampleCards(), write_ledger=False)
            pid = pdir.loadDirIndex()["emails"]["grace@example.org"]
            hit = pdir.lookupPerson(pid)
            self.assertIsNotNone(hit)
            assert hit is not None
            self.assertEqual(hit["fn"], "Grace Hopper")
            self.assertIsNone(pdir.lookupPerson("person_000000000000"))

    def test_search(self) -> None:
        """Search across notes, organizations, and phones with regex and limit."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            pdir = contacts.PersonDirectory(paths, account="wade@hq.example.com")
            pdir.upsertContacts(self._sampleCards(), write_ledger=False)
            calgary = pdir.search("calgary")
            self.assertEqual([p["fn"] for p in calgary], ["Ada Lovelace"])
            capped = pdir.search("example\\.org", limit=1)
            self.assertEqual(len(capped), 1)

    def test_search_labels(self) -> None:
        """Search canonical persons by multi-label Takeout memberships."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            pdir = contacts.PersonDirectory(paths, account="wade@hq.example.com")
            pdir.upsertContacts(
                [
                    {
                        "raw_sha256": "l1",
                        "fn": "Ada Lovelace",
                        "emails": [{"value": "ada@example.org"}],
                        "labels": ["All Contacts", "Family"],
                        "rev": "2026-12-23T16:48:13Z",
                    }
                ],
                write_ledger=False,
            )
            hits = pdir.search("family")
            self.assertEqual([p["fn"] for p in hits], ["Ada Lovelace"])

    def test_personToEvent(self) -> None:
        """Project person REV timestamp into private 17-field QsEvent."""
        person = {
            "person_id": "person_1234567890ab",
            "fn": "Ada Lovelace",
            "emails": [{"email": "ada@example.org"}],
            "phones": [{"e164": "+14035550101"}],
            "categories": ["Founders"],
            "rev": "2026-12-18T12:00:00Z",
            "photo_refs": [{"sha256": "1" * 64}],
        }
        ev = contacts.PersonDirectory.personToEvent(
            person, account="wade@hq.example.com", privacy_tier="private"
        )
        self.assertIsNotNone(ev)
        assert ev is not None
        self.assertEqual(ev["stream"], "contacts")
        self.assertEqual(ev["privacy_tier"], "private")
        self.assertEqual(ev["date_ymd"], "2026-12-18")
        self.assertEqual(ev["entity_ref"], "person_1234567890ab")
        self.assertEqual(ev["metrics"]["photo_count"], 1.0)

    def test_personToEvent_sidecar(self) -> None:
        """Project sidecar SHA-256 refs, photo_urls, and labels into QsEvent."""
        person = {
            "person_id": "person_abcdef123456",
            "fn": "Ada Lovelace",
            "emails": [{"email": "ada@example.org"}],
            "categories": ["Founders"],
            "labels": ["All Contacts", "Family"],
            "rev": "2026-12-23T16:48:13Z",
            "photo_refs": [
                {"kind": "sidecar", "sha256": "a" * 64, "filename": "Ada.jpg"},
                {"kind": "inline", "sha256": "b" * 64},
            ],
            "photo_urls": ["https://lh3.googleusercontent.com/contacts/ada"],
        }
        ev = contacts.PersonDirectory.personToEvent(
            person, account="wade@hq.example.com"
        )
        self.assertIsNotNone(ev)
        assert ev is not None
        self.assertEqual(ev["metrics"]["photo_count"], 2.0)
        self.assertEqual(ev["metrics"]["sidecar_photo_count"], 1.0)
        self.assertEqual(ev["metrics"]["photo_url_count"], 1.0)
        self.assertEqual(ev["tags"], ["All Contacts", "Family", "Founders"])
        self.assertTrue("sidecar_photo_count" in ev["payload_json"])
        self.assertTrue("lh3.googleusercontent.com" in ev["payload_json"])

    def test_stats(self) -> None:
        """Return empty defaults before ingest and persisted counts afterward."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            pdir = contacts.PersonDirectory(paths, account="wade@hq.example.com")
            empty_st = pdir.stats()
            self.assertEqual(empty_st["person_count"], 0)
            pdir.upsertContacts(self._sampleCards(), snapshot_id="20261223")
            st = pdir.stats()
            self.assertEqual(st["person_count"], 2)
            self.assertEqual(st["photo_count"], 1)
            self.assertEqual(st["ingested_snapshots"], ["20261223"])

    def test_upsertContacts_labels(self) -> None:
        """Persist sidecar counts, photo_urls, and label index in directory stats."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            pdir = contacts.PersonDirectory(paths, account="wade@hq.example.com")
            cards = [
                {
                    "raw_sha256": "s1",
                    "fn": "Ada Lovelace",
                    "label": "All Contacts",
                    "emails": [{"value": "ada@example.org"}],
                    "photo_urls": ["https://example.org/ada.jpg"],
                    "photos": [
                        {
                            "kind": "sidecar",
                            "sha256": "a" * 64,
                            "filename": "Ada Lovelace.jpg",
                            "label": "All Contacts",
                            "cas_rel_path": "aaa/" + ("a" * 64) + ".jpg",
                        }
                    ],
                    "rev": "2026-12-23T16:48:13Z",
                },
                {
                    "raw_sha256": "s2",
                    "fn": "Ada Lovelace",
                    "label": "Family",
                    "emails": [{"value": "ada@example.org"}],
                    "photos": [
                        {
                            "kind": "sidecar",
                            "sha256": "a" * 64,
                            "filename": "Ada Lovelace.jpg",
                            "label": "Family",
                            "cas_rel_path": "aaa/" + ("a" * 64) + ".jpg",
                        }
                    ],
                    "rev": "2026-12-23T16:48:13Z",
                },
            ]
            res = pdir.upsertContacts(
                cards, snapshot_id="20261223-164813", write_ledger=False
            )
            self.assertEqual(res["person_count"], 1)
            self.assertEqual(res["sidecar_photo_count"], 1)
            self.assertEqual(res["photo_url_count"], 1)
            self.assertEqual(res["label_count"], 2)
            d_idx = pdir.loadDirIndex()
            self.assertEqual(sorted(d_idx["labels"].keys()), ["All Contacts", "Family"])
            st = pdir.stats()
            self.assertEqual(st["sidecar_photo_count"], 1)
            self.assertEqual(st["photo_url_count"], 1)
            self.assertEqual(st["label_count"], 2)
            self.assertEqual(st["labels"], {"All Contacts": 1, "Family": 1})

    def test_flow_export(self) -> None:
        """Keep contacts.PersonDirectory bound to the class after submodule import."""
        importlib.import_module("mxy.qs.takeout.contacts.PersonDirectory")
        self.assertIsInstance(contacts.PersonDirectory, type)
