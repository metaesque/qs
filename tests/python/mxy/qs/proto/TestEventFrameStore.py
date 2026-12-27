#!/usr/bin/env python3
"""Unit tests for mxy.qs.proto.EventFrameStore binary event persistence."""

import json
from pathlib import Path
import sys
import tempfile
from typing import Any, Dict, List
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
from mxy.qs import proto  # noqa: E402  # EventFrameStore


class TestEventFrameStore(unittest.TestCase):
    """Verify EventFrameStore writes, appends, verification, and JSONL IO."""

    @staticmethod
    def _sampleRows() -> List[Dict[str, Any]]:
        """Build two representative Tier-2 daily ledger records."""
        return [
            {
                "record_kind": "gemini_turn",
                "record_id": "t_101",
                "chat_id": "c_alpha",
                "chat_title": "qs: Proto test",
                "timestamp_epoch": 1796166000.0,
                "date_ymd": "2026-12-01",
                "capture_source": "gemx_live",
                "prompt": {"markdown": "First prompt"},
                "response": {"markdown": "First response"},
                "total_tokens": 120,
            },
            {
                "record_kind": "gemini_event",
                "record_id": "ev_202",
                "event_id": "ev_202",
                "event_type": "canvas_created",
                "timestamp_epoch": 1796169600.0,
                "date_ymd": "2026-12-01",
                "content_markdown": "Canvas draft text",
            },
        ]

    def test_writeEvents(self) -> None:
        """Verify writeEvents and readEvents round-trip .pbl and .pbl.gz."""
        store = proto.EventFrameStore
        rows = self._sampleRows()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for fname in ("day.pbl", "day.pbl.gz"):
                fp = root / fname
                res = store.writeEvents(fp, rows, account="wade")
                self.assertEqual(res["frame_count"], 2)
                canon = store.readEvents(fp)
                self.assertEqual(len(canon), 2)
                self.assertEqual(canon[0]["event_id"], "t_101")
                self.assertEqual(canon[0]["stream"], qs.Paths.STREAM_GEMINI)
                day_recs = store.readEvents(fp, as_day_record=True)
                self.assertEqual(day_recs, rows)

    def test_appendEvents(self) -> None:
        """Verify appendEvents grows a .pbl.gz file across multiple appends."""
        store = proto.EventFrameStore
        rows = self._sampleRows()
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp).resolve() / "append.pbl.gz"
            store.appendEvents(fp, [rows[0]], account="wade")
            store.appendEvents(fp, [rows[1]], account="wade")
            loaded = store.readEvents(fp, as_day_record=True)
            self.assertEqual(loaded, rows)

    def test_verifyFile(self) -> None:
        """Verify verifyFile checks framing, decoding, and tail recovery."""
        store = proto.EventFrameStore
        rows = self._sampleRows()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            missing = store.verifyFile(root / "missing.pbl")
            self.assertFalse(missing["ok"])

            fp = root / "check.pbl"
            store.writeEvents(fp, rows, account="wade")
            clean = store.verifyFile(fp)
            self.assertTrue(clean["ok"])
            self.assertEqual(clean["frame_count"], 2)
            self.assertEqual(clean["decode_errors"], 0)

            with open(fp, "ab") as fh:
                fh.write(b"\x09cut")
            bad = store.verifyFile(fp, recover_tail=False)
            self.assertFalse(bad["ok"])
            self.assertTrue(bad["truncated_tail"])

            fixed = store.verifyFile(fp, recover_tail=True)
            self.assertTrue(fixed["ok"])
            self.assertTrue(fixed["recovered"])
            self.assertEqual(fixed["frame_count"], 2)

    def test_convertJsonl(self) -> None:
        """Verify convertJsonl compiles JSONL to .pbl.gz with ratio stats."""
        store = proto.EventFrameStore
        rows = self._sampleRows()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / "2026-12-01.jsonl"
            dst = root / "2026-12-01.pbl.gz"
            src.write_text(
                "\n".join(json.dumps(r) for r in rows) + "\n",
                encoding="utf-8",
            )
            stats = store.convertJsonl(src, dst, account="wade")
            self.assertEqual(stats["event_count"], 2)
            self.assertTrue(stats["compressed"])
            self.assertGreater(stats["jsonl_bytes"], 0)
            self.assertGreater(stats["proto_bytes"], 0)
            self.assertGreaterEqual(stats["elapsed_ms"], 0.0)
            self.assertEqual(store.readEvents(dst, as_day_record=True), rows)

    def test_exportJsonl(self) -> None:
        """Verify exportJsonl writes lossless day records back to JSONL."""
        store = proto.EventFrameStore
        rows = self._sampleRows()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            pb_p = root / "day.pbl.gz"
            out_p = root / "out.jsonl"
            store.writeEvents(pb_p, rows, account="wade")
            res = store.exportJsonl(pb_p, out_p, as_day_record=True)
            self.assertEqual(res["event_count"], 2)
            self.assertGreater(res["bytes_written"], 0)
            lines = [
                json.loads(ln)
                for ln in out_p.read_text(encoding="utf-8").splitlines()
                if ln.strip()
            ]
            self.assertEqual(lines, rows)


if __name__ == "__main__":
    unittest.main()
