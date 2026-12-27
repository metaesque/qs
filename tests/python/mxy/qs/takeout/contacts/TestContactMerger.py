"""Offline 1:1 unit tests for mxy.qs.takeout.contacts.ContactMerger."""

import unittest

from mxy.qs.takeout import contacts  # ContactMerger, VcardParser


class TestContactMerger(unittest.TestCase):
    """Single-SUT tests covering E.164 normalization, person_id, and merges."""

    def test_normEmail_clean(self) -> None:
        """Trim mailto wrapper, angle brackets, and uppercase characters."""
        self.assertEqual(
            contacts.ContactMerger.normEmail("  mailto:<Ada@Example.ORG> "),
            "ada@example.org",
        )
        self.assertEqual(contacts.ContactMerger.normEmail("not-an-email"), "")

    def test_normPhone_nanp(self) -> None:
        """Normalize 10-digit and 11-digit NANP numbers with extensions."""
        res10 = contacts.ContactMerger.normPhone("(403) 555-0199 ext. 42")
        self.assertEqual(res10["e164"], "+14035550199")
        self.assertEqual(res10["ext"], "42")
        self.assertEqual(res10["raw"], "(403) 555-0199 ext. 42")
        res11 = contacts.ContactMerger.normPhone("1-403-555-0199 x7")
        self.assertEqual(res11["e164"], "+14035550199")
        self.assertEqual(res11["ext"], "7")

    def test_normPhone_intl(self) -> None:
        """Handle explicit plus, 00, and 011 international exit prefixes."""
        self.assertEqual(
            contacts.ContactMerger.normPhone("+44 20 7946 0958")["e164"],
            "+442079460958",
        )
        self.assertEqual(
            contacts.ContactMerger.normPhone("00 33 1 42 68 53 00")["e164"],
            "+33142685300",
        )
        self.assertEqual(
            contacts.ContactMerger.normPhone("011-81-3-1234-5678")["e164"],
            "+81312345678",
        )
        self.assertEqual(
            contacts.ContactMerger.normPhone("020 7946 0958", default_cc="44")["e164"],
            "+442079460958",
        )

    def test_normPhone_short(self) -> None:
        """Leave shortcodes empty for E.164 while keeping raw digits."""
        res = contacts.ContactMerger.normPhone("911")
        self.assertEqual(res["e164"], "")
        self.assertEqual(res["digits"], "911")
        self.assertEqual(res["raw"], "911")

    def test_normName_space(self) -> None:
        """Collapse internal whitespace and casefold display names."""
        self.assertEqual(
            contacts.ContactMerger.normName("  Ada   Lovelace \t "),
            "ada lovelace",
        )

    def test_personId_stable(self) -> None:
        """Anchor canonical person_id to sorted primary email regardless of order."""
        p1 = {
            "emails": [{"email": "b@example.org"}, {"email": "a@example.org"}],
            "phones": [{"e164": "+14035550101"}],
            "uids": ["u1"],
            "fn": "Ada",
        }
        p2 = {
            "emails": [{"email": "a@example.org"}],
            "phones": [],
            "uids": ["u2"],
            "fn": "Ada Byron",
        }
        pid1 = contacts.ContactMerger.personId(p1)
        pid2 = contacts.ContactMerger.personId(p2)
        self.assertTrue(pid1.startswith("person_"))
        self.assertEqual(len(pid1), 19)
        self.assertEqual(pid1, pid2)

    def test_personId_fallback(self) -> None:
        """Fall back from phone to uid to name when email is absent."""
        by_phone = contacts.ContactMerger.personId({"phones": [{"e164": "+14035550101"}]})
        by_uid = contacts.ContactMerger.personId({"uids": ["uid-99"]})
        by_name = contacts.ContactMerger.personId({"fn": "Grace Hopper"})
        self.assertEqual(len({by_phone, by_uid, by_name}), 3)

    def test_fromCard_photos(self) -> None:
        """Strip raw photo bytes when constructing a canonical Tier-2 person."""
        card = {
            "raw_sha256": "abc123",
            "fn": "Ada Lovelace",
            "emails": [{"value": "ADA@Example.ORG", "types": ["WORK"], "pref": 1}],
            "phones": [{"value": "403-555-0101", "types": ["CELL"]}],
            "photos": [
                {
                    "kind": "inline",
                    "sha256": "deadbeef",
                    "mime": "image/png",
                    "ext": "png",
                    "size_bytes": 12,
                    "bytes": b"secret-binary",
                }
            ],
            "rev": "2026-12-01T00:00:00Z",
        }
        person = contacts.ContactMerger.fromCard(
            card, seen_at="2026-12-20T00:00:00Z", snapshot_id="20261220"
        )
        self.assertEqual(person["emails"][0]["email"], "ada@example.org")
        self.assertEqual(person["phones"][0]["e164"], "+14035550101")
        self.assertNotIn("bytes", person["photo_refs"][0])
        self.assertEqual(person["first_seen"], "2026-12-01T00:00:00Z")
        self.assertEqual(person["last_seen"], "2026-12-20T00:00:00Z")

    def test_fromCard_sidecar(self) -> None:
        """Preserve sidecar SHA-256 metadata, photo_urls, labels, and 8-field ADR."""
        card = {
            "raw_sha256": "s1",
            "fn": "Ada Lovelace",
            "label": "All Contacts",
            "emails": [{"value": "ada@example.org"}],
            "addresses": [
                {
                    "street": "100 Range Rd",
                    "city": "Hays",
                    "country": "Canada",
                    "extra": ["CA"],
                }
            ],
            "photo_urls": ["https://lh3.googleusercontent.com/contacts/ada"],
            "rev": "2026-12-23T16:48:13Z",
            "rev_source": "fallback",
        }
        sref = {
            "kind": "sidecar",
            "sha256": "A" * 64,
            "mime": "image/jpeg",
            "ext": "jpg",
            "size_bytes": 42,
            "filename": "Ada Lovelace.jpg",
            "label": "All Contacts",
            "rel_path": "All Contacts/Ada Lovelace.jpg",
            "cas_rel_path": "aaa/" + ("a" * 64) + ".jpg",
            "match_kind": "fn",
        }
        person = contacts.ContactMerger.fromCard(card, photo_refs=[sref])
        self.assertEqual(person["labels"], ["All Contacts"])
        self.assertEqual(person["rev_source"], "fallback")
        self.assertEqual(person["addresses"][0]["extra"], ["CA"])
        self.assertEqual(
            person["photo_urls"],
            ["https://lh3.googleusercontent.com/contacts/ada"],
        )
        self.assertEqual(person["photo_refs"][0]["sha256"], "a" * 64)
        self.assertEqual(person["photo_refs"][0]["labels"], ["All Contacts"])

    def test_mergePair_union(self) -> None:
        """Union emails, phones, notes, photo refs, and timestamps losslessly."""
        c1 = contacts.ContactMerger.fromCard(
            {
                "raw_sha256": "sha1",
                "uid": "u1",
                "fn": "ada@example.org",
                "emails": [{"value": "ada@example.org", "types": ["home"]}],
                "notes": ["Note A"],
                "rev": "2025-01-01T00:00:00Z",
            },
            seen_at="2025-02-01T00:00:00Z",
            snapshot_id="s1",
        )
        c2 = contacts.ContactMerger.fromCard(
            {
                "raw_sha256": "sha2",
                "uid": "u1",
                "fn": "Ada Lovelace",
                "emails": [
                    {"value": "ada@example.org", "types": ["work"], "label": "Main"},
                    {"value": "ada@metaxy.org", "types": ["work"]},
                ],
                "phones": [{"value": "(403) 555-0102", "types": ["cell"]}],
                "notes": ["Note B"],
                "rev": "2026-06-01T00:00:00Z",
            },
            seen_at="2026-06-02T00:00:00Z",
            snapshot_id="s2",
        )
        merged = contacts.ContactMerger.mergePair(c1, c2)
        self.assertEqual(merged["fn"], "Ada Lovelace")
        self.assertEqual(merged["alt_names"], ["ada@example.org"])
        self.assertEqual(
            [e["email"] for e in merged["emails"]],
            ["ada@example.org", "ada@metaxy.org"],
        )
        self.assertEqual(merged["emails"][0]["types"], ["home", "work"])
        self.assertEqual(merged["emails"][0]["label"], "Main")
        self.assertEqual(merged["notes"], ["Note A", "Note B"])
        self.assertEqual(len(merged["provenance"]), 2)
        self.assertEqual(merged["first_seen"], "2025-01-01T00:00:00Z")
        self.assertEqual(merged["last_seen"], "2026-06-02T00:00:00Z")

    def test_mergePair_labels(self) -> None:
        """Deduplicate sidecar SHA-256 refs across labels and prefer vcard REV."""
        sha = "f" * 64
        p1 = contacts.ContactMerger.fromCard(
            {
                "raw_sha256": "r1",
                "fn": "Ada Lovelace",
                "label": "All Contacts",
                "emails": [{"value": "ada@example.org"}],
                "photo_urls": ["https://example.org/p1.jpg"],
                "rev": "2026-12-23T16:48:13Z",
                "rev_source": "fallback",
            },
            photo_refs=[
                {
                    "kind": "sidecar",
                    "sha256": sha,
                    "filename": "Ada.jpg",
                    "label": "All Contacts",
                    "cas_rel_path": f"fff/{sha}.jpg",
                }
            ],
        )
        p2 = contacts.ContactMerger.fromCard(
            {
                "raw_sha256": "r2",
                "fn": "Ada Lovelace",
                "label": "Family",
                "emails": [{"value": "ada@example.org"}],
                "photo_urls": [
                    "https://example.org/p1.jpg",
                    "https://example.org/p2.jpg",
                ],
                "rev": "2025-05-01T10:00:00Z",
                "rev_source": "vcard",
            },
            photo_refs=[
                {
                    "kind": "sidecar",
                    "sha256": sha,
                    "filename": "Ada.jpg",
                    "label": "Family",
                    "cas_rel_path": f"fff/{sha}.jpg",
                }
            ],
        )
        merged = contacts.ContactMerger.mergePair(p1, p2)
        self.assertEqual(merged["labels"], ["All Contacts", "Family"])
        self.assertEqual(len(merged["photo_refs"]), 1)
        self.assertEqual(
            merged["photo_refs"][0]["labels"], ["All Contacts", "Family"]
        )
        self.assertEqual(
            merged["photo_urls"],
            ["https://example.org/p1.jpg", "https://example.org/p2.jpg"],
        )
        self.assertEqual(merged["rev"], "2025-05-01T10:00:00Z")
        self.assertEqual(merged["rev_source"], "vcard")

    def test_mergePair_adr8(self) -> None:
        """Deduplicate identical 8-field ADRs while keeping distinct 8th fields."""
        p1 = contacts.ContactMerger.fromCard(
            {
                "raw_sha256": "a1",
                "fn": "Grace Hopper",
                "emails": [{"value": "g@ex.org"}],
                "addresses": [
                    {"street": "1 Main", "city": "Hays", "extra": ["CA"]},
                ],
            }
        )
        p2 = contacts.ContactMerger.fromCard(
            {
                "raw_sha256": "a2",
                "fn": "Grace Hopper",
                "emails": [{"value": "g@ex.org"}],
                "addresses": [
                    {"street": "1 Main", "city": "Hays", "extra": ["CA"]},
                    {"street": "1 Main", "city": "Hays", "extra": ["US"]},
                ],
            }
        )
        merged = contacts.ContactMerger.mergePair(p1, p2)
        self.assertEqual(len(merged["addresses"]), 2)
        self.assertEqual(
            [a["extra"] for a in merged["addresses"]], [["CA"], ["US"]]
        )

    def test_mergeAll_bridge(self) -> None:
        """Bridge separate email and phone clusters when a third card links them."""
        cards = [
            {"raw_sha256": "s1", "fn": "Alan", "emails": [{"value": "a@ex.org"}]},
            {"raw_sha256": "s2", "fn": "Alan T", "phones": [{"value": "403-555-0111"}]},
            {
                "raw_sha256": "s3",
                "fn": "Alan Turing",
                "emails": [{"value": "a@ex.org"}],
                "phones": [{"value": "+1 403 555 0111"}],
            },
        ]
        merged = contacts.ContactMerger.mergeAll(cards, seen_at="2026-12-23T00:00:00Z")
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["fn"], "Alan Turing")
        self.assertEqual(merged[0]["emails"][0]["email"], "a@ex.org")
        self.assertEqual(merged[0]["phones"][0]["e164"], "+14035550111")

    def test_mergeAll_conflict(self) -> None:
        """Never merge same-name contacts carrying disjoint unique emails."""
        cards = [
            {"raw_sha256": "s1", "fn": "John Smith", "emails": [{"value": "j1@ex.org"}]},
            {"raw_sha256": "s2", "fn": "John Smith", "emails": [{"value": "j2@ex.org"}]},
        ]
        merged = contacts.ContactMerger.mergeAll(cards)
        self.assertEqual(len(merged), 2)

    def test_mergeAll_safename(self) -> None:
        """Merge same-name contacts when one holds email and the other holds phone."""
        cards = [
            {"raw_sha256": "s1", "fn": "Grace Hopper", "emails": [{"value": "g@ex.org"}]},
            {"raw_sha256": "s2", "fn": "Grace Hopper", "phones": [{"value": "403-555-0155"}]},
        ]
        merged = contacts.ContactMerger.mergeAll(cards)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["emails"][0]["email"], "g@ex.org")
        self.assertEqual(merged[0]["phones"][0]["e164"], "+14035550155")
