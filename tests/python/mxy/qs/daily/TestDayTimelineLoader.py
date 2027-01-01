#!/usr/bin/env python3
"""Unit tests for mxy.qs.daily.DayTimelineLoader."""

import importlib
import json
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
from mxy.qs import daily, proto  # noqa: E402  # DayTimelineLoader, DayLedgerAdapter


class TestDayTimelineLoader(unittest.TestCase):
    """Verify dynamic multi-stream day loading, normalization, and gating."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside a resolved temp dir."""
        base = Path(tmp).resolve()
        root = base / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={"HOME": str(base / "home")})

    @staticmethod
    def _seedMultiStream(paths: qs.Paths) -> None:
        """Seed bash (.pbl.gz), gmail (.jsonl), and flat sensitive chrome day."""
        b_days = paths.streamDir("bash", "peridot") / "days"
        proto.DayLedgerAdapter(b_days, stream="bash", account="peridot").writeDay(
            "2026-12-19",
            [
                {
                    "event_id": "b1",
                    "stream": "bash",
                    "event_kind": "bash_command",
                    "account": "peridot",
                    "start_epoch_ms": 1797681600000,
                    "end_epoch_ms": 1797681600000,
                    "date_ymd": "2026-12-19",
                    "title": "pytest",
                    "text_body": "pytest -q",
                    "attrs": {"dur_ms": "2500"},
                }
            ],
            fmt="pbl.gz",
        )
        g_days = paths.streamDir("gmail", "ccs") / "days"
        proto.DayLedgerAdapter(g_days, stream="gmail", account="ccs").writeDay(
            "2026-12-19",
            [
                {
                    "record_kind": "gmail_message",
                    "record_id": "gm1",
                    "date_ymd": "2026-12-19",
                    "timestamp_epoch": 1797681500.0,
                    "title": "Kiln invoice",
                    "text_body": "Confidential quote",
                }
            ],
            fmt="jsonl",
        )
        r_days = paths.streamDir("chrome", "ryder") / "days"
        r_days.mkdir(parents=True, exist_ok=True)
        (r_days / "2026-12-19.jsonl").write_text(
            json.dumps(
                {
                    "event_id": "r1",
                    "stream": "chrome",
                    "event_kind": "visit",
                    "account": "ryder",
                    "start_epoch_ms": 1797681900000,
                    "end_epoch_ms": 1797681960000,
                    "date_ymd": "2026-12-19",
                    "title": "Hidden sensitive tab",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        e_days = paths.streamDir("emacs", "peridot") / "days"
        proto.DayLedgerAdapter(e_days, stream="emacs", account="peridot").writeDay(
            "2026-12-20",
            [
                {
                    "event_id": "e1",
                    "stream": "emacs",
                    "event_kind": "emacs_focus",
                    "account": "peridot",
                    "start_epoch_ms": 1797768000000,
                    "end_epoch_ms": 1797768300000,
                    "date_ymd": "2026-12-20",
                    "title": "DESIGN.md",
                }
            ],
            fmt="pbl.gz",
        )

    def test_discoverStreams(self) -> None:
        """Discover all stream/scope pairs dynamically and honor filters."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedMultiStream(paths)
            loader = daily.DayTimelineLoader(paths=paths)
            all_t = [(s, sc) for s, sc, _ in loader.discoverStreams()]
            self.assertEqual(
                all_t,
                [
                    ("bash", "peridot"),
                    ("chrome", "ryder"),
                    ("emacs", "peridot"),
                    ("gmail", "ccs"),
                ],
            )
            only_p = [(s, sc) for s, sc, _ in loader.discoverStreams(scopes=["peridot"])]
            self.assertEqual(only_p, [("bash", "peridot"), ("emacs", "peridot")])

    def test_listDates(self) -> None:
        """List sorted unique dates across nested and flat ledgers with bounds."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedMultiStream(paths)
            loader = daily.DayTimelineLoader(paths=paths)
            self.assertEqual(loader.listDates(), ["2026-12-19", "2026-12-20"])
            self.assertEqual(
                loader.listDates(start_date="2026-12-20"), ["2026-12-20"]
            )
            with self.assertRaises(ValueError):
                loader.listDates(start_date="bad-date")

    def test_normalizeEvent(self) -> None:
        """Normalize legacy and canonical records and compute dwell duration."""
        ev = daily.DayTimelineLoader.normalizeEvent(
            {
                "event_id": "x1",
                "start_epoch_ms": 1797681600000,
                "end_epoch_ms": 1797681600000,
                "attrs": {"dur_ms": "4500"},
                "title": "cmd",
            },
            stream="bash",
            scope="peridot",
            date_ymd="2026-12-19",
        )
        self.assertEqual(ev["duration_sec"], 4.5)
        self.assertEqual(ev["end_epoch_ms"], 1797681604500)

    def test_loadDay(self) -> None:
        """Gate confidential/sensitive events by default and tally redacted counts."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedMultiStream(paths)
            loader = daily.DayTimelineLoader(paths=paths)

            pers = loader.loadDay("2026-12-19")
            self.assertEqual(pers["max_tier"], "personal")
            self.assertEqual(pers["visible_count"], 1)
            self.assertEqual(pers["redacted_count"], 2)
            self.assertEqual(pers["redacted_by_stream"], {"chrome": 1, "gmail": 1})
            self.assertEqual(pers["events"][0]["event_id"], "b1")
            self.assertEqual(pers["events"][0]["duration_sec"], 2.5)

            full = loader.loadDay("2026-12-19", max_tier="all")
            self.assertEqual(full["visible_count"], 3)
            self.assertEqual(full["redacted_count"], 0)
            self.assertEqual(
                [e["event_id"] for e in full["events"]], ["gm1", "b1", "r1"]
            )

    def test_loadDay_audience(self) -> None:
        """Enforce trusted/family/root audience presets and facet gating."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedMultiStream(paths)
            j_days = paths.streamDir("journal", "primary") / "days"
            proto.DayLedgerAdapter(j_days, stream="journal", account="primary").writeDay(
                "2026-12-19",
                [
                    {
                        "event_id": "j1",
                        "stream": "journal",
                        "event_kind": "entry",
                        "account": "primary",
                        "start_epoch_ms": 1797681700000,
                        "end_epoch_ms": 1797681760000,
                        "date_ymd": "2026-12-19",
                        "title": "[REFLECT] Friend reflection",
                    },
                    {
                        "event_id": "j2",
                        "stream": "journal",
                        "event_kind": "entry",
                        "account": "primary",
                        "start_epoch_ms": 1797681800000,
                        "end_epoch_ms": 1797681860000,
                        "date_ymd": "2026-12-19",
                        "title": "[X] Explicit note",
                    },
                ],
                fmt="pbl.gz",
            )
            loader = daily.DayTimelineLoader(paths=paths)
            fam = loader.loadDay("2026-12-19", audience="family")
            self.assertTrue(fam["zero_tombstone"])
            self.assertEqual([e["event_id"] for e in fam["events"]], ["b1"])

            trusted = loader.loadDay("2026-12-19", audience="trusted")
            self.assertTrue(trusted["zero_tombstone"])
            self.assertEqual([e["event_id"] for e in trusted["events"]], ["b1", "j1"])

            root = loader.loadDay("2026-12-19", audience="root")
            self.assertFalse(root["zero_tombstone"])
            self.assertEqual(root["visible_count"], 5)

    def test_loadRange(self) -> None:
        """Load chronological multi-day range and aggregate visible/redacted totals."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedMultiStream(paths)
            loader = daily.DayTimelineLoader(paths=paths)
            rng = loader.loadRange("2026-12-19", "2026-12-20", max_tier="personal")
            self.assertEqual(rng["dates"], ["2026-12-19", "2026-12-20"])
            self.assertEqual(rng["total_visible"], 2)
            self.assertEqual(rng["total_redacted"], 2)
            self.assertEqual(rng["streams_present"], ["bash", "emacs"])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps DayTimelineLoader cleanly."""
        importlib.import_module("mxy.qs.daily.DayTimelineLoader")
        self.assertTrue(isinstance(daily.DayTimelineLoader, type))


if __name__ == "__main__":
    unittest.main()
