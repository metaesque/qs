#!/usr/bin/env python3
"""Unit tests for mxy.qs.proto.DayLedgerAdapter dual-read daily timelines."""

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

from mxy.qs import proto  # noqa: E402  # DayLedgerAdapter


class TestDayLedgerAdapter(unittest.TestCase):
    """Verify DayLedgerAdapter format precedence, union merge, and pruning."""

    @staticmethod
    def _sampleRecs() -> List[Dict[str, Any]]:
        """Build two Tier-2 daily ledger records for adapter testing."""
        return [
            {
                "record_kind": "gemini_turn",
                "record_id": "t_1",
                "chat_id": "c_1",
                "timestamp_epoch": 1796166000.0,
                "date_ymd": "2026-12-01",
                "prompt": {"markdown": "Prompt one"},
            },
            {
                "record_kind": "gemini_event",
                "record_id": "ev_2",
                "event_id": "ev_2",
                "timestamp_epoch": 1796166100.0,
                "date_ymd": "2026-12-01",
                "content_markdown": "Event two",
            },
        ]

    def test_isValidYmd(self) -> None:
        """Verify isValidYmd accepts real dates and rejects zeros or junk."""
        cls = proto.DayLedgerAdapter
        self.assertTrue(cls.isValidYmd("2026-12-18"))
        self.assertFalse(cls.isValidYmd("0000-00-00"))
        self.assertFalse(cls.isValidYmd("2026/12/18"))

    def test_dayPath(self) -> None:
        """Verify dayPath resolves formats and rejects bad dates or formats."""
        with tempfile.TemporaryDirectory() as tmp:
            adapter = proto.DayLedgerAdapter(Path(tmp).resolve() / "days")
            self.assertTrue(
                adapter.dayPath("2026-12-18", "pbl.gz")
                .as_posix()
                .endswith("days/2026/2026-12-18.pbl.gz")
            )
            with self.assertRaises(ValueError):
                adapter.dayPath("bad-date")
            with self.assertRaises(ValueError):
                adapter.dayPath("2026-12-18", "csv")

    def test_writeDay(self) -> None:
        """Verify writeDay and loadDay round-trip .pbl.gz, .pbl, and .jsonl."""
        recs = self._sampleRecs()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for fmt in ("pbl.gz", "pbl", "jsonl"):
                adapter = proto.DayLedgerAdapter(
                    root / f"days_{fmt.replace('.', '_')}",
                    stream="gemini",
                    account="wade",
                )
                res = adapter.writeDay("2026-12-01", recs, fmt=fmt)
                self.assertEqual(res["record_count"], 2)
                self.assertEqual(adapter.loadDay("2026-12-01"), recs)

    def test_appendDay(self) -> None:
        """Verify appendDay grows .pbl.gz and .jsonl ledgers incrementally."""
        recs = self._sampleRecs()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            a_pb = proto.DayLedgerAdapter(root / "d_pb", stream="gemini")
            a_pb.appendDay("2026-12-01", [recs[0]], fmt="pbl.gz")
            a_pb.appendDay("2026-12-01", [recs[1]], fmt="pbl.gz")
            self.assertEqual(a_pb.loadDay("2026-12-01"), recs)

            a_js = proto.DayLedgerAdapter(root / "d_js", stream="gemini")
            a_js.appendDay("2026-12-01", [recs[0]], fmt="jsonl")
            a_js.appendDay("2026-12-01", [recs[1]], fmt="jsonl")
            self.assertEqual(a_js.loadDay("2026-12-01"), recs)

    def test_loadDay_priority(self) -> None:
        """Verify loadDay prefers .pbl.gz over .pbl over .jsonl by default."""
        recs = self._sampleRecs()
        with tempfile.TemporaryDirectory() as tmp:
            adapter = proto.DayLedgerAdapter(
                Path(tmp).resolve() / "days", stream="gemini"
            )
            adapter.writeDay("2026-12-01", [recs[0]], fmt="jsonl")
            self.assertEqual(len(adapter.loadDay("2026-12-01")), 1)
            adapter.writeDay("2026-12-01", recs, fmt="pbl.gz")
            self.assertEqual(len(adapter.loadDay("2026-12-01")), 2)

    def test_loadDay_merge(self) -> None:
        """Verify loadDay with merge_all=True deduplicates across formats."""
        recs = self._sampleRecs()
        with tempfile.TemporaryDirectory() as tmp:
            adapter = proto.DayLedgerAdapter(
                Path(tmp).resolve() / "days", stream="gemini"
            )
            adapter.writeDay("2026-12-01", [recs[0]], fmt="pbl.gz")
            adapter.writeDay("2026-12-01", recs, fmt="jsonl")
            merged = adapter.loadDay("2026-12-01", merge_all=True)
            self.assertEqual(len(merged), 2)
            self.assertEqual(
                [r["record_id"] for r in merged], ["t_1", "ev_2"]
            )

    def test_pruneDay(self) -> None:
        """Verify pruneDay removes all format variants for a date."""
        recs = self._sampleRecs()
        with tempfile.TemporaryDirectory() as tmp:
            adapter = proto.DayLedgerAdapter(Path(tmp).resolve() / "days")
            adapter.writeDay("2026-12-01", [recs[0]], fmt="pbl.gz")
            adapter.writeDay("2026-12-01", [recs[0]], fmt="jsonl")
            self.assertEqual(adapter.pruneDay("2026-12-01"), 2)
            self.assertEqual(adapter.loadDay("2026-12-01"), [])

    def test_countDays(self) -> None:
        """Verify countDays counts unique dates once across mixed formats."""
        recs = self._sampleRecs()
        with tempfile.TemporaryDirectory() as tmp:
            adapter = proto.DayLedgerAdapter(Path(tmp).resolve() / "days")
            adapter.writeDay("2026-12-01", [recs[0]], fmt="jsonl")
            adapter.writeDay("2026-12-01", [recs[0]], fmt="pbl.gz")
            adapter.writeDay("2026-12-02", [recs[1]], fmt="pbl")
            self.assertEqual(adapter.countDays(), 2)
            self.assertEqual(adapter.listDates(), ["2026-12-01", "2026-12-02"])


if __name__ == "__main__":
    unittest.main()
