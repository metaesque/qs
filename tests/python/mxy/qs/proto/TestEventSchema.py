#!/usr/bin/env python3
"""Unit tests for mxy.qs.proto.EventSchema 25-field wire parity and textproto."""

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

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import proto  # noqa: E402  # EventSchema, EventWireCodec


class TestEventSchema(unittest.TestCase):
    """Verify QsEvent 25-field proto3 schema, wire parity, and legacy decode."""

    @staticmethod
    def _sampleEvent() -> Dict[str, Any]:
        """Build a representative 25-field QsEvent dictionary."""
        return {
            "event_id": "evt_20261218_001",
            "stream": qs.Paths.STREAM_GEMINI,
            "event_kind": "gemini_turn",
            "account": "metawade",
            "actor": "gemx_live",
            "start_epoch_ms": 1797600000123,
            "end_epoch_ms": 1797600004567,
            "entity_ref": "chat_abc123",
            "significance": 42,
            "privacy_tier": "private",
            "date_ymd": "2026-12-18",
            "title": "qs: Protobuf Tier-2 framing",
            "text_body": "Design varint length-delimited store for Tier-2.",
            "tags": ["proto3", "tier2", "qs"],
            "metrics": {"prompt_tokens": 128.0, "response_tokens": 512.5},
            "attrs": {"host": "peridot", "model": "4-neon"},
            "payload_json": '{"record_kind":"gemini_turn","turn_index":1}',
            "duration_sec": 300,
            "subaccount": "daily-2026",
            "values": [12.5, -3.25, 0.0],
            "src": "Research",
            "src2": "Proto schema",
            "dest": "qs",
            "dest2": "tier2",
            "url": "https://example.org/spec;https://example.org/ref",
        }

    def test_hasProtobuf(self) -> None:
        """Verify dynamic google.protobuf descriptor compilation is active."""
        schema = proto.EventSchema
        self.assertTrue(schema.hasProtobuf())
        msg_cls = schema.messageClass()
        self.assertIsNotNone(msg_cls)
        self.assertEqual(msg_cls.DESCRIPTOR.full_name, "mxy.qs.proto.QsEvent")
        fnums = {f.number: f.name for f in msg_cls.DESCRIPTOR.fields}
        self.assertEqual(fnums[18], "duration_sec")
        self.assertEqual(fnums[19], "subaccount")
        self.assertEqual(fnums[20], "values")
        self.assertEqual(fnums[25], "url")

    def test_normalizeEvent(self) -> None:
        """Verify defaults, numeric coercion, additive fields, and map sorting."""
        ev = proto.EventSchema.normalizeEvent(
            {
                "event_id": "e1",
                "start_epoch_ms": "1700000000000",
                "duration_sec": "45",
                "values": 7.5,
                "src": "Walk",
                "metrics": {"z": 2, "a": 1.25},
                "attrs": {"b": 2, "a": "x"},
            },
            default_stream="bash_hist",
            default_account="wade",
        )
        self.assertEqual(ev["stream"], "bash_hist")
        self.assertEqual(ev["account"], "wade")
        self.assertEqual(ev["privacy_tier"], "private")
        self.assertEqual(ev["start_epoch_ms"], 1700000000000)
        self.assertEqual(ev["duration_sec"], 45)
        self.assertEqual(ev["values"], [7.5])
        self.assertEqual(ev["src"], "Walk")
        self.assertEqual(ev["url"], "")
        self.assertEqual(list(ev["metrics"].keys()), ["a", "z"])
        self.assertEqual(ev["attrs"], {"a": "x", "b": "2"})

    def test_fromDayRecord(self) -> None:
        """Verify day-record mapping uses account_email and strips prompt dupes."""
        day_row = {
            "record_kind": "gemini_turn",
            "record_id": "t_01",
            "chat_id": "c_99",
            "chat_title": "qs: Proto test",
            "account_email": "operator@example.com",
            "timestamp_epoch": 1796166000.25,
            "date_ymd": "2026-12-01",
            "capture_source": "google_takeout",
            "prompt": {"markdown": "UniquePromptTextNoDupe"},
            "response": {"markdown": "World proto"},
            "prompt_tokens": 10,
            "total_tokens": 35,
        }
        ev = proto.EventSchema.fromDayRecord(day_row)
        self.assertEqual(ev["event_id"], "t_01")
        self.assertEqual(ev["stream"], qs.Paths.STREAM_GEMINI)
        self.assertEqual(ev["account"], "operator@example.com")
        self.assertEqual(ev["event_kind"], "gemini_turn")
        self.assertEqual(ev["entity_ref"], "c_99")
        self.assertEqual(ev["start_epoch_ms"], 1796166000250)
        self.assertEqual(ev["text_body"], "UniquePromptTextNoDupe")
        self.assertEqual(ev["metrics"]["total_tokens"], 35.0)
        self.assertEqual(ev["duration_sec"], 0)
        self.assertEqual(ev["values"], [])
        self.assertFalse("UniquePromptTextNoDupe" in ev["payload_json"])
        self.assertEqual(proto.EventSchema.toDayRecord(ev), day_row)

    def test_toDayRecord(self) -> None:
        """Verify toDayRecord restores legacy payload_json losslessly."""
        day_row = {
            "record_kind": "gemini_event",
            "record_id": "ev_7",
            "event_id": "ev_7",
            "event_type": "canvas_created",
            "date_ymd": "2026-12-02",
            "timestamp_epoch": 1796250000.0,
            "content_markdown": "Canvas text",
            "snapshot_ids": ["s1"],
        }
        ev = proto.EventSchema.fromDayRecord(day_row, account="wade")
        restored = proto.EventSchema.toDayRecord(ev)
        self.assertEqual(restored, day_row)

    def test_residualKeys(self) -> None:
        """Verify residualKeys measures unmodeled catch-all keys without markers."""
        day_row = {
            "record_kind": "gemini_turn",
            "record_id": "t_res",
            "date_ymd": "2026-12-18",
            "timestamp_epoch": 1797600000.0,
            "prompt": {"markdown": "Short prompt"},
            "response": {"markdown": "Heavy assistant response payload"},
        }
        ev = proto.EventSchema.fromDayRecord(day_row, account="wade")
        res_keys = proto.EventSchema.residualKeys(ev)
        self.assertNotIn("__qs_body", res_keys)
        self.assertIn("response", res_keys)
        self.assertGreater(res_keys["response"], 30)

    def test_encodeEvent(self) -> None:
        """Verify google.protobuf encodeEvent and decodeEvent round-trip."""
        sample = self._sampleEvent()
        raw_bytes = proto.EventSchema.encodeEvent(sample)
        self.assertIsInstance(raw_bytes, bytes)
        self.assertGreater(len(raw_bytes), 20)
        decoded = proto.EventSchema.decodeEvent(raw_bytes)
        self.assertEqual(decoded, sample)

    def test_encodeEvent_legacy(self) -> None:
        """Verify legacy 17-field wire payloads decode with additive defaults."""
        codec = proto.EventWireCodec
        legacy_wire = (
            codec.encodeVarint((1 << 3) | 2)
            + codec.encodeVarint(4)
            + b"e_17"
            + codec.encodeVarint((2 << 3) | 2)
            + codec.encodeVarint(4)
            + b"bash"
            + codec.encodeVarint((6 << 3) | 0)
            + codec.encodeVarint(1700000000000)
        )
        pb_ev = proto.EventSchema.decodeEvent(legacy_wire, use_pure=False)
        pure_ev = proto.EventSchema.decodePure(legacy_wire)
        self.assertEqual(pb_ev, pure_ev)
        self.assertEqual(pb_ev["event_id"], "e_17")
        self.assertEqual(pb_ev["duration_sec"], 0)
        self.assertEqual(pb_ev["values"], [])
        self.assertEqual(pb_ev["src"], "")
        self.assertEqual(pb_ev["url"], "")

    def test_decodeEvent(self) -> None:
        """Verify decodeEvent rejects malformed wire payloads cleanly."""
        with self.assertRaises(ValueError):
            proto.EventSchema.decodeEvent(b"\x0a\x7fshort", use_pure=False)

    def test_decodeEvent_unpacked(self) -> None:
        """Verify both codecs accept unpacked wire-type 1 repeated field 20."""
        codec = proto.EventWireCodec
        tag_unpacked = codec.encodeVarint((20 << 3) | 1)
        raw = (
            tag_unpacked
            + struct.pack("<d", 4.25)
            + tag_unpacked
            + struct.pack("<d", -8.5)
        )
        pb_ev = proto.EventSchema.decodeEvent(raw, use_pure=False)
        pure_ev = proto.EventSchema.decodePure(raw)
        self.assertEqual(pb_ev, pure_ev)
        self.assertEqual(pb_ev["values"], [4.25, -8.5])

    def test_encodePure(self) -> None:
        """Verify pure-Python encoder produces deterministic proto3 bytes."""
        sample = self._sampleEvent()
        b1 = proto.EventSchema.encodePure(sample)
        b2 = proto.EventSchema.encodePure(sample)
        self.assertEqual(b1, b2)
        self.assertEqual(proto.EventSchema.decodePure(b1), sample)

    def test_decodePure_negative(self) -> None:
        """Verify signed negative int64 and int32 round-trip across codecs."""
        ev = proto.EventSchema.normalizeEvent(
            {
                "event_id": "neg_1",
                "start_epoch_ms": -86400000,
                "end_epoch_ms": -1000,
                "significance": -5,
                "duration_sec": -120,
            }
        )
        pure_bytes = proto.EventSchema.encodePure(ev)
        pb_bytes = proto.EventSchema.encodeEvent(ev, use_pure=False)
        self.assertEqual(pure_bytes, pb_bytes)
        self.assertEqual(proto.EventSchema.decodePure(pb_bytes), ev)
        self.assertEqual(proto.EventSchema.decodeEvent(pure_bytes, use_pure=False), ev)

    def test_decodePure_corrupt(self) -> None:
        """Verify pure-Python decoder raises ValueError on truncated wire bytes."""
        for bad in (b"\x80\x80", b"\x00\x01", b"\x0a\x10abc"):
            with self.assertRaises(ValueError):
                proto.EventSchema.decodePure(bad)

    def test_toTextproto(self) -> None:
        """Verify textproto rendering includes fields in pure and pb modes."""
        sample = self._sampleEvent()
        pb_txt = proto.EventSchema.toTextproto(sample, use_pure=False)
        pure_txt = proto.EventSchema.toTextproto(sample, use_pure=True)
        for rendered in (pb_txt, pure_txt):
            self.assertTrue("evt_20261218_001" in rendered, rendered[:120])
            self.assertTrue("prompt_tokens" in rendered, rendered[:120])
            self.assertTrue("duration_sec: 300" in rendered, rendered[:120])
            self.assertTrue("subaccount" in rendered, rendered[:120])

    def test_fromTextproto(self) -> None:
        """Verify cross-parsing textproto between google.protobuf and pure mode."""
        sample = self._sampleEvent()
        pb_txt = proto.EventSchema.toTextproto(sample, use_pure=False)
        pure_txt = proto.EventSchema.toTextproto(sample, use_pure=True)
        self.assertEqual(proto.EventSchema.fromTextproto(pb_txt, use_pure=True), sample)
        self.assertEqual(proto.EventSchema.fromTextproto(pure_txt, use_pure=False), sample)

    def test_flow_wire_parity(self) -> None:
        """Verify 100% byte-for-byte parity between google.protobuf and pure codec."""
        sample = self._sampleEvent()
        pb_bytes = proto.EventSchema.encodeEvent(sample, use_pure=False)
        pure_bytes = proto.EventSchema.encodePure(sample)
        self.assertEqual(pure_bytes, pb_bytes)
        self.assertEqual(proto.EventSchema.decodeEvent(pure_bytes, use_pure=False), sample)
        self.assertEqual(proto.EventSchema.decodePure(pb_bytes), sample)


if __name__ == "__main__":
    unittest.main()
