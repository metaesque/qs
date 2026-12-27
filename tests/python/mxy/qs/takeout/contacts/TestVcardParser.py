"""Offline 1:1 unit tests for mxy.qs.takeout.contacts.VcardParser."""

import base64
import hashlib
import importlib
import io
from pathlib import Path
import tempfile
import unittest

from mxy.qs.takeout import contacts  # VcardParser


class TestVcardParser(unittest.TestCase):
    """Single-SUT tests covering vCard 3.0/4.0 unfolding, decoding, and photos."""

    PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRfake"
    JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIFfake"

    def test_flow_export(self) -> None:
        """Keep contacts.VcardParser bound to the class after submodule import."""
        importlib.import_module("mxy.qs.takeout.contacts.VcardParser")
        self.assertIsInstance(contacts.VcardParser, type)
        self.assertTrue(hasattr(contacts.VcardParser, "parseCard"))

    def test_unfoldLines_fold(self) -> None:
        """Unfold CRLF space and tab continuation lines cleanly."""
        raw = "FN:Ada\r\n  Lovelace\r\nNOTE:Line one\r\n\tcontinued\r\n"
        lines = contacts.VcardParser.unfoldLines(raw)
        self.assertEqual(lines, ["FN:Ada Lovelace", "NOTE:Line onecontinued"])

    def test_unfoldLines_qp(self) -> None:
        """Unfold quoted-printable soft line breaks with or without indent."""
        raw = (
            "NOTE;ENCODING=QUOTED-PRINTABLE:Hello =\r\n"
            "World=\r\n"
            " =C3=A9\r\n"
            "END:VCARD\r\n"
        )
        lines = contacts.VcardParser.unfoldLines(raw)
        self.assertEqual(
            lines,
            ["NOTE;ENCODING=QUOTED-PRINTABLE:Hello World=C3=A9", "END:VCARD"],
        )

    def test_decodeQp_utf8(self) -> None:
        """Decode UTF-8 quoted-printable accents accurately."""
        out = contacts.VcardParser.decodeQp("Caf=C3=A9 =E2=98=95", charset="UTF-8")
        self.assertEqual(out, "Café ☕")

    def test_decodeQp_latin1(self) -> None:
        """Decode ISO-8859-1 quoted-printable bytes using declared charset."""
        out = contacts.VcardParser.decodeQp("R=E9sum=E9", charset="ISO-8859-1")
        self.assertEqual(out, "Résumé")

    def test_parseProp_group(self) -> None:
        """Parse Apple/Google item group prefixes and bare TYPE/PREF params."""
        prop = contacts.VcardParser.parseProp("item1.EMAIL;INTERNET;PREF:ada@example.org")
        self.assertIsNotNone(prop)
        assert prop is not None
        self.assertEqual(prop["group"], "item1")
        self.assertEqual(prop["name"], "EMAIL")
        self.assertEqual(prop["params"]["TYPE"], ["INTERNET"])
        self.assertEqual(prop["params"]["PREF"], ["1"])
        self.assertEqual(prop["value"], "ada@example.org")

    def test_parseProp_quoted(self) -> None:
        """Ignore colons and semicolons inside double-quoted parameter values."""
        line = 'PHOTO;MEDIATYPE="image/jpeg";ALT="a:b;c":https://example.org/p.jpg'
        prop = contacts.VcardParser.parseProp(line)
        self.assertIsNotNone(prop)
        assert prop is not None
        self.assertEqual(prop["name"], "PHOTO")
        self.assertEqual(prop["params"]["MEDIATYPE"], ["image/jpeg"])
        self.assertEqual(prop["params"]["ALT"], ["a:b;c"])
        self.assertEqual(prop["value"], "https://example.org/p.jpg")

    def test_decodePhoto_base64(self) -> None:
        """Decode folded base64 PHOTO bytes and infer JPEG MIME and extension."""
        b64 = base64.b64encode(self.JPEG_BYTES).decode("ascii")
        photo = contacts.VcardParser.decodePhoto(b64, {"ENCODING": ["B"]})
        self.assertIsNotNone(photo)
        assert photo is not None
        self.assertEqual(photo["kind"], "inline")
        self.assertEqual(photo["mime"], "image/jpeg")
        self.assertEqual(photo["ext"], "jpg")
        self.assertEqual(photo["bytes"], self.JPEG_BYTES)
        self.assertEqual(
            photo["sha256"], hashlib.sha256(self.JPEG_BYTES).hexdigest()
        )

    def test_decodePhoto_datauri(self) -> None:
        """Decode RFC 6350 data-URI PHOTO payload into PNG bytes."""
        b64 = base64.b64encode(self.PNG_BYTES).decode("ascii")
        uri = f"data:image/png;base64,{b64}"
        photo = contacts.VcardParser.decodePhoto(uri, {})
        self.assertIsNotNone(photo)
        assert photo is not None
        self.assertEqual(photo["kind"], "inline")
        self.assertEqual(photo["mime"], "image/png")
        self.assertEqual(photo["ext"], "png")
        self.assertEqual(photo["bytes"], self.PNG_BYTES)

    def test_decodePhoto_sidecar(self) -> None:
        """Preserve relative sidecar image paths without inventing binary bytes."""
        photo = contacts.VcardParser.decodePhoto("photos/ada.png", {})
        self.assertIsNotNone(photo)
        assert photo is not None
        self.assertEqual(photo["kind"], "sidecar")
        self.assertEqual(photo["uri"], "photos/ada.png")
        self.assertEqual(photo["ext"], "png")
        self.assertIsNone(photo["bytes"])

    def test_decodePhoto_remote(self) -> None:
        """Extract escaped remote PHOTO URLs and VALUE=URI without base64 decode."""
        escaped_url = "https\\://lh3.googleusercontent.com/contacts/AD123?sz=200"
        p1 = contacts.VcardParser.decodePhoto(escaped_url, {"TYPE": ["JPEG"]})
        self.assertIsNotNone(p1)
        assert p1 is not None
        self.assertEqual(p1["kind"], "uri")
        self.assertEqual(
            p1["uri"], "https://lh3.googleusercontent.com/contacts/AD123?sz=200"
        )
        self.assertEqual(p1["mime"], "image/jpeg")
        self.assertEqual(p1["ext"], "jpg")
        self.assertIsNone(p1["bytes"])

        p2 = contacts.VcardParser.decodePhoto(
            "https://example.org/avatar.webp?v=1",
            {"VALUE": ["URI"], "ENCODING": ["B"]},
        )
        self.assertIsNotNone(p2)
        assert p2 is not None
        self.assertEqual(p2["kind"], "uri")
        self.assertEqual(p2["uri"], "https://example.org/avatar.webp?v=1")
        self.assertEqual(p2["ext"], "webp")
        self.assertIsNone(p2["bytes"])

    def test_parseCard_v3(self) -> None:
        """Parse vCard 3.0 card with QP, group X-ABLABEL, ADR, and base64 photo."""
        b64 = base64.b64encode(self.JPEG_BYTES).decode("ascii")
        raw = (
            "BEGIN:VCARD\r\n"
            "VERSION:3.0\r\n"
            "UID:uid-ada-01\r\n"
            "FN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:Ren=C3=A9 =\r\n"
            "Holst\r\n"
            "N:Holst;René;;Dr.;\r\n"
            "ORG:Metaxy Research;Compute\r\n"
            "TITLE:Founder\r\n"
            "BDAY:1970-05-12\r\n"
            "item1.EMAIL;TYPE=INTERNET,WORK;PREF=1:rene@example.org\r\n"
            "item1.X-ABLABEL:Primary\r\n"
            "TEL;TYPE=CELL:+1 (403) 555-0101\r\n"
            "ADR;TYPE=HOME:;;123 Main St;Hays;AB;T0K 1B0;Canada\r\n"
            "URL:https://example.org\r\n"
            "CATEGORIES:Family,Founders\r\n"
            "NOTE:Line 1\\nLine 2\r\n"
            "REV:2026-12-20T10:00:00Z\r\n"
            f"PHOTO;ENCODING=B;TYPE=JPEG:{b64[:8]}\r\n"
            f" {b64[8:]}\r\n"
            "END:VCARD\r\n"
        ).encode("utf-8")
        card = contacts.VcardParser.parseCard(raw)
        self.assertEqual(card["raw_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(card["version"], "3.0")
        self.assertEqual(card["fn"], "René Holst")
        self.assertEqual(card["n"]["family"], "Holst")
        self.assertEqual(card["org"], ["Metaxy Research", "Compute"])
        self.assertEqual(card["emails"][0]["label"], "Primary")
        self.assertEqual(card["emails"][0]["pref"], 1)
        self.assertEqual(card["phones"][0]["value"], "+1 (403) 555-0101")
        self.assertEqual(card["addresses"][0]["city"], "Hays")
        self.assertNotIn("extra", card["addresses"][0])
        self.assertEqual(card["categories"], ["Family", "Founders"])
        self.assertEqual(card["notes"], ["Line 1\nLine 2"])
        self.assertEqual(card["photos"][0]["bytes"], self.JPEG_BYTES)
        self.assertEqual(card["photo_urls"], [])
        self.assertEqual(card["rev_source"], "vcard")

    def test_parseCard_v4(self) -> None:
        """Parse vCard 4.0 tel URI, anniversary, and data-URI photo."""
        b64 = base64.b64encode(self.PNG_BYTES).decode("ascii")
        raw = (
            "BEGIN:VCARD\n"
            "VERSION:4.0\n"
            "UID:urn:uuid:1234\n"
            "FN:Grace Hopper\n"
            "ANNIVERSARY:1952-01-01\n"
            "TEL;VALUE=uri;TYPE=work;PREF=1:tel:+1-555-010-9999\n"
            f"PHOTO:data:image/png;base64,{b64}\n"
            "END:VCARD\n"
        ).encode("utf-8")
        card = contacts.VcardParser.parseCard(raw)
        self.assertEqual(card["version"], "4.0")
        self.assertEqual(card["anniversary"], "1952-01-01")
        self.assertEqual(card["phones"][0]["value"], "+1-555-010-9999")
        self.assertEqual(card["photos"][0]["ext"], "png")

    def test_parseCard_adr8(self) -> None:
        """Preserve 8-field semicolon-delimited ADR components losslessly."""
        raw = (
            "BEGIN:VCARD\r\n"
            "VERSION:3.0\r\n"
            "FN:Eight Field\r\n"
            "ADR;TYPE=HOME:;;100 Range Rd;Hays;AB;T0K 1B0;Canada;CA\r\n"
            "END:VCARD\r\n"
        ).encode("utf-8")
        card = contacts.VcardParser.parseCard(raw)
        self.assertEqual(len(card["addresses"]), 1)
        adr = card["addresses"][0]
        self.assertEqual(adr["street"], "100 Range Rd")
        self.assertEqual(adr["country"], "Canada")
        self.assertEqual(adr["extra"], ["CA"])

    def test_parseCard_xabempty(self) -> None:
        """Tolerate empty grouped X-ABLabel without losing fallback types."""
        raw = (
            "BEGIN:VCARD\r\n"
            "VERSION:3.0\r\n"
            "FN:Empty Label\r\n"
            "item1.TEL;TYPE=CELL:+1 403 555 0199\r\n"
            "item1.X-ABLabel:\r\n"
            "item2.EMAIL;TYPE=WORK:work@example.org\r\n"
            "item2.X-ABLabel:Office\r\n"
            "item2.X-ABLabel:   \r\n"
            "END:VCARD\r\n"
        ).encode("utf-8")
        card = contacts.VcardParser.parseCard(raw)
        self.assertEqual(card["phones"][0]["types"], ["cell"])
        self.assertEqual(card["phones"][0]["label"], "")
        self.assertEqual(card["emails"][0]["label"], "Office")

    def test_parseCard_photourl(self) -> None:
        """Separate remote PHOTO URLs from inline base64 payloads on cards."""
        b64 = base64.b64encode(self.JPEG_BYTES).decode("ascii")
        raw = (
            "BEGIN:VCARD\r\n"
            "VERSION:3.0\r\n"
            "FN:Remote Photo\r\n"
            "PHOTO:https\\://lh3.googleusercontent.com/contacts/abc\r\n"
            "PHOTO;VALUE=URI:https://lh3.googleusercontent.com/contacts/abc\r\n"
            f"PHOTO;ENCODING=B;TYPE=JPEG:{b64}\r\n"
            "END:VCARD\r\n"
        ).encode("utf-8")
        card = contacts.VcardParser.parseCard(raw)
        self.assertEqual(
            card["photo_urls"],
            ["https://lh3.googleusercontent.com/contacts/abc"],
        )
        inline = [p for p in card["photos"] if p["kind"] == "inline"]
        self.assertEqual(len(inline), 1)
        self.assertEqual(inline[0]["bytes"], self.JPEG_BYTES)

    def test_parseCard_fallback(self) -> None:
        """Apply fallback_rev only when vCard lacks an explicit REV."""
        no_rev = b"BEGIN:VCARD\nVERSION:3.0\nFN:No Rev\nEND:VCARD\n"
        c1 = contacts.VcardParser.parseCard(
            no_rev, fallback_rev="2026-12-23T16:48:13Z"
        )
        self.assertEqual(c1["rev"], "2026-12-23T16:48:13Z")
        self.assertEqual(c1["rev_source"], "fallback")

        with_rev = (
            b"BEGIN:VCARD\nVERSION:3.0\nFN:Has Rev\n"
            b"REV:2025-01-02T03:04:05Z\nEND:VCARD\n"
        )
        c2 = contacts.VcardParser.parseCard(
            with_rev, fallback_rev="2026-12-23T16:48:13Z"
        )
        self.assertEqual(c2["rev"], "2025-01-02T03:04:05Z")
        self.assertEqual(c2["rev_source"], "vcard")

    def test_snapshotRev_stamp(self) -> None:
        """Normalize Takeout snapshot folder stamps into UTC ISO REV strings."""
        self.assertEqual(
            contacts.VcardParser.snapshotRev("20261223-164813"),
            "2026-12-23T16:48:13Z",
        )
        self.assertEqual(
            contacts.VcardParser.snapshotRev("20261223T164813Z"),
            "2026-12-23T16:48:13Z",
        )
        self.assertEqual(
            contacts.VcardParser.snapshotRev("snap-2026-12-23"),
            "2026-12-23T00:00:00Z",
        )
        self.assertEqual(contacts.VcardParser.snapshotRev("invalid"), "")

    def test_iterStream_multi(self) -> None:
        """Stream multiple contacts with sequential card_index and source_path."""
        payload = (
            b"BEGIN:VCARD\r\nVERSION:3.0\r\nFN:One\r\nEND:VCARD\r\n"
            b"BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Two\r\nEND:VCARD\r\n"
        )
        cards = list(
            contacts.VcardParser.iterStream(io.BytesIO(payload), source_path="all.vcf")
        )
        self.assertEqual([c["fn"] for c in cards], ["One", "Two"])
        self.assertEqual([c["card_index"] for c in cards], [0, 1])
        self.assertEqual(cards[0]["source_path"], "all.vcf")

    def test_iterStream_blank(self) -> None:
        """Yield zero cards for 0-byte, whitespace-only, and BOM-only streams."""
        for raw in (b"", b"   \r\n\t\n", b"\xef\xbb\xbf   \r\n"):
            cards = list(contacts.VcardParser.iterStream(io.BytesIO(raw)))
            self.assertEqual(cards, [])

    def test_iterFile_bom(self) -> None:
        """Strip UTF-8 BOM on .vcf files and stream cards from disk."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            vcf = root / "contacts.vcf"
            vcf.write_bytes(
                b"\xef\xbb\xbfBEGIN:VCARD\nVERSION:3.0\nFN:Bom User\nEND:VCARD\n"
            )
            cards = list(contacts.VcardParser.iterFile(vcf))
            self.assertEqual(len(cards), 1)
            self.assertEqual(cards[0]["fn"], "Bom User")
            self.assertEqual(cards[0]["source_path"], str(vcf))

    def test_iterFile_empty(self) -> None:
        """Treat 0-byte .vcf files as valid empty streams yielding zero cards."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            vcf = root / "empty.vcf"
            vcf.write_bytes(b"")
            cards = list(contacts.VcardParser.iterFile(vcf))
            self.assertEqual(cards, [])

    def test_iterFile_fallback(self) -> None:
        """Propagate fallback_rev through iterFile and parseText."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            vcf = root / "norev.vcf"
            vcf.write_text(
                "BEGIN:VCARD\nVERSION:3.0\nFN:No Rev\nEND:VCARD\n",
                encoding="utf-8",
            )
            cards = list(
                contacts.VcardParser.iterFile(
                    vcf, fallback_rev="2026-12-23T16:48:13Z"
                )
            )
            self.assertEqual(cards[0]["rev"], "2026-12-23T16:48:13Z")

        parsed = contacts.VcardParser.parseText(
            "BEGIN:VCARD\nVERSION:3.0\nFN:Text No Rev\nEND:VCARD\n",
            fallback_rev="2026-12-23T16:48:13Z",
        )
        self.assertEqual(parsed[0]["rev"], "2026-12-23T16:48:13Z")

    def test_parseText_escapes(self) -> None:
        """Preserve escaped semicolons and commas inside structured fields."""
        text = (
            "BEGIN:VCARD\n"
            "VERSION:3.0\n"
            "FN:Smith\\, Jr.\n"
            "ORG:Alpha\\;Beta;Division\n"
            "END:VCARD\n"
        )
        cards = contacts.VcardParser.parseText(text)
        self.assertEqual(cards[0]["fn"], "Smith, Jr.")
        self.assertEqual(cards[0]["org"], ["Alpha;Beta", "Division"])
