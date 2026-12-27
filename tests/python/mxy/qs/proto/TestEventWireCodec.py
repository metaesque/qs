#!/usr/bin/env python3
"""Unit tests for mxy.qs.proto.EventWireCodec 25-field wire and textproto."""

import importlib
from pathlib import Path
import struct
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

from mxy.qs import proto  # noqa: E402  # EventWireCodec


class TestEventWireCodec(unittest.TestCase):
    """Verify pure-Python proto3 wire codec, packed doubles, and textproto."""

    @staticmethod
    def _sampleFull() -> Dict[str, Any]:
        """Build a 25-field QsEvent dictionary covering fields 1..25."""
        return {
            "event_id": "evt_20261223_001",
            "stream": "journal",
            "event_kind": "journal_entry",
            "account": "demo",
            "actor": "org_parser",
            "start_epoch_ms": 1798012800000,
            "end_epoch_ms": 1798014600000,
            "entity_ref": "daily-2026",
            "significance": 3,
            "privacy_tier": "personal",
            "date_ymd": "2026-12-23",
            "title": "Walk: trail loop",
            "text_body": "Morning ridge walk.",
            "tags": ["journal", "outdoors"],
            "metrics": {"distance_km": 4.5},
            "attrs": {"source": "daily-2026.org"},
            "payload_json": "",
            "duration_sec": 1800,
            "subaccount": "daily-2026",
            "values": [4.5, -1.25, 0.0],
            "src": "Walk",
            "src2": "trail loop",
            "dest": "park",
            "dest2": "north gate",
            "url": "https://example.org/a;https://example.org/b",
        }

    def test_encodeVarint(self) -> None:
        """Encode zero, positive, multi-byte, and signed negative varints."""
        codec = proto.EventWireCodec
        self.assertEqual(codec.encodeVarint(0), b"\x00")
        self.assertEqual(codec.encodeVarint(300), b"\xac\x02")
        self.assertEqual(len(codec.encodeVarint(-1)), 10)

    def test_decodeVarint(self) -> None:
        """Decode valid varints and reject truncated or oversized sequences."""
        codec = proto.EventWireCodec
        val, pos = codec.decodeVarint(b"\xac\x02\xff", 0)
        self.assertEqual((val, pos), (300, 2))
        with self.assertRaises(ValueError):
            codec.decodeVarint(b"\x80\x80", 0)
        with self.assertRaises(ValueError):
            codec.decodeVarint(b"\x80" * 11, 0)

    def test_skipField(self) -> None:
        """Skip wire types 0, 1, 2, and 5 and reject invalid wire types."""
        codec = proto.EventWireCodec
        self.assertEqual(codec.skipField(b"\x01tail", 0, 0), 1)
        self.assertEqual(codec.skipField(b"\x00" * 8 + b"x", 0, 1), 8)
        self.assertEqual(codec.skipField(b"\x03abc!", 0, 2), 4)
        self.assertEqual(codec.skipField(b"\x00" * 4 + b"z", 0, 5), 4)
        with self.assertRaises(ValueError):
            codec.skipField(b"\x00", 0, 3)

    def test_encodeDoubles(self) -> None:
        """Encode repeated doubles as proto3 packed wire-type 2 payload."""
        codec = proto.EventWireCodec
        self.assertEqual(codec.encodeDoubles(20, []), b"")
        raw = codec.encodeDoubles(20, [1.5, -2.25])
        expected_tag = codec.encodeVarint((20 << 3) | 2)
        expected_body = struct.pack("<2d", 1.5, -2.25)
        self.assertEqual(raw, expected_tag + b"\x10" + expected_body)

    def test_decodeDoubles(self) -> None:
        """Decode packed double bytes and reject misaligned byte lengths."""
        codec = proto.EventWireCodec
        self.assertEqual(codec.decodeDoubles(b""), [])
        buf = struct.pack("<3d", 0.0, 3.25, -9.5)
        self.assertEqual(codec.decodeDoubles(buf), [0.0, 3.25, -9.5])
        with self.assertRaises(ValueError):
            codec.decodeDoubles(b"\x00\x01\x02")

    def test_encodeWire(self) -> None:
        """Round-trip all 25 QsEvent fields deterministically on the wire."""
        codec = proto.EventWireCodec
        sample = self._sampleFull()
        b1 = codec.encodeWire(sample)
        b2 = codec.encodeWire(sample)
        self.assertEqual(b1, b2)
        self.assertEqual(codec.decodeWire(b1), sample)

    def test_decodeWire_unpacked(self) -> None:
        """Decode unpacked wire-type 1 repeated double entries for field 20."""
        codec = proto.EventWireCodec
        tag_unpacked = codec.encodeVarint((20 << 3) | 1)
        raw = (
            tag_unpacked
            + struct.pack("<d", 10.5)
            + tag_unpacked
            + struct.pack("<d", -0.75)
        )
        ev = codec.decodeWire(raw)
        self.assertEqual(ev["values"], [10.5, -0.75])

    def test_decodeWire_legacy(self) -> None:
        """Decode legacy 17-field wire payloads with safe defaults for 18..25."""
        codec = proto.EventWireCodec
        legacy = {
            "event_id": "leg_1",
            "stream": "bash",
            "event_kind": "cmd",
            "account": "host1",
            "start_epoch_ms": 1700000000000,
            "date_ymd": "2023-11-14",
            "title": "ls",
        }
        raw = codec.encodeWire(legacy)
        ev = codec.decodeWire(raw)
        self.assertEqual(ev["event_id"], "leg_1")
        self.assertEqual(ev["duration_sec"], 0)
        self.assertEqual(ev["subaccount"], "")
        self.assertEqual(ev["values"], [])
        self.assertEqual(ev["src"], "")
        self.assertEqual(ev["url"], "")

    def test_decodeWire_corrupt(self) -> None:
        """Reject zero field numbers and truncated wire-type 1/2 payloads."""
        codec = proto.EventWireCodec
        tag_unpacked = codec.encodeVarint((20 << 3) | 1)
        for bad in (b"\x00\x01", b"\x0a\x10abc", tag_unpacked + b"\x00\x01"):
            with self.assertRaises(ValueError):
                codec.decodeWire(bad)

    def test_renderText(self) -> None:
        """Render additive fields including repeated values into textproto."""
        codec = proto.EventWireCodec
        txt = codec.renderText(self._sampleFull())
        self.assertTrue("duration_sec: 1800" in txt, txt[:160])
        self.assertTrue('subaccount: "daily-2026"' in txt, txt[:160])
        self.assertTrue("values: 4.5" in txt, txt[:160])
        self.assertTrue('src2: "trail loop"' in txt, txt[:160])
        self.assertTrue('url: "https://example.org/a;https://example.org/b"' in txt)

    def test_parseText(self) -> None:
        """Parse rendered and inline-list textproto back into 25-field dict."""
        codec = proto.EventWireCodec
        sample = self._sampleFull()
        rendered = codec.renderText(sample)
        self.assertEqual(codec.parseText(rendered), sample)
        inline = 'event_id: "e2"\nvalues: [1.5, 2.5]\nsrc: "a"\n'
        parsed = codec.parseText(inline)
        self.assertEqual(parsed["values"], [1.5, 2.5])
        self.assertEqual(parsed["src"], "a")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps EventWireCodec cleanly."""
        importlib.import_module("mxy.qs.proto.EventWireCodec")
        self.assertTrue(isinstance(proto.EventWireCodec, type))


if __name__ == "__main__":
    unittest.main()
