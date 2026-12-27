#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.BaseTimelineStore."""

import importlib
from pathlib import Path
import sys
import tempfile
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
from mxy.qs import proto, streams  # noqa: E402  # EventSchema, BaseTimelineStore


class _SampleTimeline(streams.BaseTimelineStore):
    """Concrete BaseTimelineStore subclass for testing shared ledger helpers."""

    STREAM_NAME = "sample"
    DEFAULT_DAY_FORMAT = streams.BaseTimelineStore.FMT_BOTH


class TestBaseTimelineStore(unittest.TestCase):
    """Verify BaseTimelineStore path binding, ledgers, index IO, and scoping."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside resolved temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _mkEvent(eid: str, ymd: str, ts_ms: int) -> dict:
        """Build one normalized 17-field QsEvent dict."""
        return proto.EventSchema.normalizeEvent(
            {
                "event_id": eid,
                "stream": "sample",
                "event_kind": "sample_ev",
                "account": "peridot",
                "start_epoch_ms": ts_ms,
                "end_epoch_ms": ts_ms,
                "date_ymd": ymd,
                "title": eid,
            }
        )

    def test_daysDir(self) -> None:
        """Bind store_root under qs/data/stream/<stream>/<scope>/ and validate formats."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            st = _SampleTimeline(paths=paths, scope="peridot")
            self.assertEqual(st.scope, "peridot")
            self.assertEqual(st.account, "peridot")
            self.assertEqual(st.store_root, paths.streamDir("sample", "peridot"))
            self.assertEqual(st.daysDir(), st.store_root / "days")
            self.assertEqual(st.indexPath(), st.store_root / "index.json")

            legacy = _SampleTimeline(paths=paths, account="spark1")
            self.assertEqual(legacy.scope, "spark1")
            with self.assertRaises(ValueError):
                _SampleTimeline(paths=paths, scope="peridot", day_format="csv")

    def test_writeIndex(self) -> None:
        """Atomically persist and reload index.json summary manifests."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            st = _SampleTimeline(paths=paths, scope="peridot")
            self.assertIsNone(st.loadIndex())
            st.writeIndex({"stream": "sample", "scope": "peridot", "count": 4})
            loaded = st.loadIndex()
            assert loaded is not None
            self.assertEqual(loaded["count"], 4)

    def test_resetLedgers(self) -> None:
        """Write multi-format days, scope dates, count formats, and reset cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            st = _SampleTimeline(paths=paths, scope="peridot", day_format="both")
            fmts = st._targetFormats()
            self.assertEqual(fmts, ("pbl.gz", "jsonl"))
            st._writeDayLedgers(
                "2026-12-18", [self._mkEvent("e1", "2026-12-18", 1797600000000)], fmts
            )
            st._writeDayLedgers(
                "2026-12-19",
                [self._mkEvent("e2", "2026-12-19", 1797686400000)],
                ("pbl.gz",),
            )
            self.assertEqual(st._scopedDates(reverse=True), ["2026-12-19", "2026-12-18"])
            self.assertEqual(
                st._scopedDates(since_ymd="2026-12-19", reverse=False), ["2026-12-19"]
            )
            counts = st._countDayFormats(["2026-12-18", "2026-12-19"])
            self.assertEqual(counts, {"pbl.gz": 2, "pbl": 0, "jsonl": 1})

            pruned = st.resetLedgers()
            self.assertEqual(pruned, 2)
            self.assertEqual(st.day_ledger.listDates(), [])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps BaseTimelineStore cleanly."""
        importlib.import_module("mxy.qs.streams.BaseTimelineStore")
        self.assertTrue(isinstance(streams.BaseTimelineStore, type))


if __name__ == "__main__":
    unittest.main()
