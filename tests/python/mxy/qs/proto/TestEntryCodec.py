#!/usr/bin/env python3
"""Unit tests for mxy.qs.proto.EntryCodec 12-field Entry list round-trips."""

import importlib
from pathlib import Path
import sys
from typing import Any, Dict
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import proto  # noqa: E402  # EntryCodec, EventSchema


class TestEntryCodec(unittest.TestCase):
    """Verify CharIndices 0..11, date/text/value/url codecs, and round-trips."""

    @staticmethod
    def _sampleEvent() -> Dict[str, Any]:
        """Build a canonical QsEvent populating all 12 Entry concepts."""
        return proto.EventSchema.normalizeEvent(
            {
                "event_id": "j_001",
                "event_kind": "journal_entry",
                "stream": "journal",
                "account": "demo",
                "subaccount": "daily-2026",
                "start_epoch_ms": 1798012800250,
                "end_epoch_ms": 1798014600250,
                "duration_sec": 1800,
                "date_ymd": "2026-12-23",
                "text_body": "Line 1\nLine 2\\path\r\nLine 3",
                "values": [12.5, -3.25],
                "src": "Exercise",
                "src2": "8:00am Trail run",
                "dest": "park",
                "dest2": "ridge",
                "url": "https://example.org/a;https://example.org/b",
            }
        )

    def test_formatDate(self) -> None:
        """Format UTC epoch ms to compact ISO with optional milliseconds."""
        codec = proto.EntryCodec
        self.assertEqual(codec.formatDate(0), "")
        self.assertEqual(codec.formatDate(1798012800000, tz="UTC"), "20261223T080000")
        self.assertEqual(
            codec.formatDate(1798012800045, tz="UTC"), "20261223T080000.045"
        )
        self.assertEqual(
            codec.formatDate(1798012800000, tz="Etc/GMT+7"), "20261223T010000"
        )

    def test_parseDate(self) -> None:
        """Parse compact ISO strings with and without fractional ms."""
        codec = proto.EntryCodec
        self.assertEqual(codec.parseDate(""), 0)
        self.assertEqual(codec.parseDate("20261223T080000", tz="UTC"), 1798012800000)
        self.assertEqual(
            codec.parseDate("20261223T080000.25", tz="UTC"), 1798012800250
        )
        self.assertEqual(
            codec.parseDate("20261223T010000", tz="Etc/GMT+7"), 1798012800000
        )
        with self.assertRaises(ValueError):
            codec.parseDate("2026-12-23")

    def test_escapeText(self) -> None:
        """Escape backslashes and line breaks onto a single line."""
        codec = proto.EntryCodec
        escaped = codec.escapeText("a\\b\nc\rd")
        self.assertEqual(escaped, "a\\\\b\\nc\\rd")
        self.assertFalse("\n" in escaped)

    def test_unescapeText(self) -> None:
        """Reversibly unescape text containing literal \\n and backslashes."""
        codec = proto.EntryCodec
        samples = [
            "",
            "plain text",
            "line1\nline2",
            "literal \\n sequence",
            "win\r\nlines\\end\\",
        ]
        for txt in samples:
            self.assertEqual(codec.unescapeText(codec.escapeText(txt)), txt)

    def test_joinUrls(self) -> None:
        """Deduplicate URLs in first-seen order and join with semicolons."""
        codec = proto.EntryCodec
        self.assertEqual(codec.joinUrls(None), "")
        self.assertEqual(
            codec.joinUrls(
                [" https://a.test ", "https://b.test", "https://a.test", ""]
            ),
            "https://a.test;https://b.test",
        )
        self.assertEqual(
            codec.joinUrls("https://x.test ; https://x.test ; https://y.test"),
            "https://x.test;https://y.test",
        )

    def test_splitUrls(self) -> None:
        """Split semicolon-joined URL strings cleanly."""
        codec = proto.EntryCodec
        self.assertEqual(codec.splitUrls(""), [])
        self.assertEqual(
            codec.splitUrls("https://a.test;https://b.test"),
            ["https://a.test", "https://b.test"],
        )

    def test_coerceValues(self) -> None:
        """Coerce empty, scalar int/float, and numeric tuples into float lists."""
        codec = proto.EntryCodec
        self.assertEqual(codec.coerceValues(None), [])
        self.assertEqual(codec.coerceValues(""), [])
        self.assertEqual(codec.coerceValues(5), [5.0])
        self.assertEqual(codec.coerceValues(2.75), [2.75])
        self.assertEqual(codec.coerceValues((1, 2.5, -3)), [1.0, 2.5, -3.0])
        with self.assertRaises(TypeError):
            codec.coerceValues(True)

    def test_toEntryDict(self) -> None:
        """Project a canonical QsEvent into a 12-key Entry dictionary."""
        codec = proto.EntryCodec
        ev = self._sampleEvent()
        ed = codec.toEntryDict(ev, tz="UTC")
        self.assertEqual(tuple(ed.keys()), codec.FIELD_NAMES)
        self.assertEqual(ed["date"], "20261223T080000.250")
        self.assertEqual(ed["duration"], 1800)
        self.assertEqual(ed["stream"], "journal")
        self.assertEqual(ed["account"], "demo")
        self.assertEqual(ed["subaccount"], "daily-2026")
        self.assertEqual(ed["value"], (12.5, -3.25))
        self.assertEqual(ed["src"], "Exercise")
        self.assertEqual(ed["src2"], "8:00am Trail run")
        self.assertEqual(ed["dest"], "park")
        self.assertEqual(ed["dest2"], "ridge")
        self.assertEqual(ed["url"], "https://example.org/a;https://example.org/b")

    def test_fromEntryDict(self) -> None:
        """Build a canonical QsEvent from a 12-key Entry dict with scalar value."""
        codec = proto.EntryCodec
        ev = codec.fromEntryDict(
            {
                "date": "20261223T080000",
                "duration": 600,
                "stream": "journal",
                "account": "demo",
                "subaccount": "daily-2026",
                "text": "Notes",
                "value": 42,
                "src": "Topic",
                "src2": "Subtopic",
                "dest": "",
                "dest2": "",
                "url": ["https://example.org/1"],
            },
            tz="UTC",
            event_kind="journal_entry",
            event_id="j_002",
        )
        self.assertEqual(ev["start_epoch_ms"], 1798012800000)
        self.assertEqual(ev["end_epoch_ms"], 1798013400000)
        self.assertEqual(ev["duration_sec"], 600)
        self.assertEqual(ev["date_ymd"], "2026-12-23")
        self.assertEqual(ev["values"], [42.0])
        self.assertEqual(ev["url"], "https://example.org/1")

    def test_toList(self) -> None:
        """Project QsEvent into 12-element CharIndices 0..11 list form."""
        codec = proto.EntryCodec
        self.assertEqual(
            codec.CHAR_INDICES,
            ("@", ":", "%", "1", "2", "$", "#", "<", ",", ">", ".", "&"),
        )
        row = codec.toList(self._sampleEvent(), tz="UTC")
        self.assertEqual(len(row), 12)
        self.assertEqual(row[codec.CHAR_TO_INDEX["@"]], "20261223T080000.250")
        self.assertEqual(row[codec.CHAR_TO_INDEX[":"]], 1800)
        self.assertEqual(row[codec.CHAR_TO_INDEX["%"]], "journal")
        self.assertEqual(row[codec.CHAR_TO_INDEX["1"]], "demo")
        self.assertEqual(row[codec.CHAR_TO_INDEX["2"]], "daily-2026")
        self.assertEqual(
            row[codec.CHAR_TO_INDEX["$"]], "Line 1\\nLine 2\\\\path\\r\\nLine 3"
        )
        self.assertEqual(row[codec.CHAR_TO_INDEX["#"]], (12.5, -3.25))
        self.assertEqual(row[codec.CHAR_TO_INDEX["<"]], "Exercise")
        self.assertEqual(row[codec.CHAR_TO_INDEX[","]], "8:00am Trail run")
        self.assertEqual(row[codec.CHAR_TO_INDEX[">"]], "park")
        self.assertEqual(row[codec.CHAR_TO_INDEX["."]], "ridge")
        self.assertEqual(
            row[codec.CHAR_TO_INDEX["&"]],
            "https://example.org/a;https://example.org/b",
        )

    def test_fromList(self) -> None:
        """Round-trip 12-element Entry list and reject wrong list lengths."""
        codec = proto.EntryCodec
        ev = self._sampleEvent()
        row = codec.toList(ev, tz="UTC")
        restored = codec.fromList(
            row, tz="UTC", event_kind="journal_entry", event_id="j_001"
        )
        self.assertEqual(restored, ev)
        self.assertEqual(codec.toList(restored, tz="UTC"), row)
        with self.assertRaises(ValueError):
            codec.fromList(["too", "short"])

    def test_flow_proto_roundtrip(self) -> None:
        """Verify Entry list -> QsEvent -> proto3 wire -> QsEvent -> Entry list."""
        codec = proto.EntryCodec
        row = [
            "20261223T091500",
            900,
            "journal",
            "demo",
            "daily-2026",
            "First\\nSecond",
            7.5,
            "Reading",
            "Chapter 3",
            "notes",
            "shelf",
            "https://example.org/book",
        ]
        ev = codec.fromList(row, tz="UTC", event_kind="journal_entry", event_id="j_9")
        wire = proto.EventSchema.encodeEvent(ev)
        decoded = proto.EventSchema.decodeEvent(wire)
        self.assertEqual(codec.toList(decoded, tz="UTC"), row)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps EntryCodec cleanly."""
        importlib.import_module("mxy.qs.proto.EntryCodec")
        self.assertTrue(isinstance(proto.EntryCodec, type))


if __name__ == "__main__":
    unittest.main()
