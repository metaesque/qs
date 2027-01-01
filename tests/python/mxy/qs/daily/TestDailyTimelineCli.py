#!/usr/bin/env python3
"""Unit tests for mxy.qs.daily.DailyTimelineCli."""

import argparse
import contextlib
import importlib
import io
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
from mxy.qs import daily, proto  # noqa: E402  # DailyTimelineCli, DayLedgerAdapter


class TestDailyTimelineCli(unittest.TestCase):
    """Verify qs daily argument defaults, atomic HTML output, and privacy gating."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths inside a resolved temp directory."""
        base = Path(tmp).resolve()
        root = base / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={"HOME": str(base / "home")})

    @staticmethod
    def _seedLedgers(paths: qs.Paths) -> None:
        """Seed personal bash events and sensitive ryder events across two days."""
        b_days = paths.streamDir("bash", "peridot") / "days"
        adapter_b = proto.DayLedgerAdapter(b_days, stream="bash", account="peridot")
        adapter_b.writeDay(
            "2026-12-18",
            [
                {
                    "event_id": "b0",
                    "stream": "bash",
                    "event_kind": "bash_command",
                    "account": "peridot",
                    "start_epoch_ms": 1797595200000,
                    "end_epoch_ms": 1797595205000,
                    "date_ymd": "2026-12-18",
                    "title": "git status",
                }
            ],
            fmt="pbl.gz",
        )
        adapter_b.writeDay(
            "2026-12-19",
            [
                {
                    "event_id": "b1",
                    "stream": "bash",
                    "event_kind": "bash_command",
                    "account": "peridot",
                    "start_epoch_ms": 1797681600000,
                    "end_epoch_ms": 1797681612000,
                    "date_ymd": "2026-12-19",
                    "title": "make test",
                }
            ],
            fmt="pbl.gz",
        )
        s_days = paths.streamDir("chrome", "ryder") / "days"
        proto.DayLedgerAdapter(s_days, stream="chrome", account="ryder").writeDay(
            "2026-12-19",
            [
                {
                    "event_id": "r1",
                    "stream": "chrome",
                    "event_kind": "visit",
                    "account": "ryder",
                    "start_epoch_ms": 1797681900000,
                    "end_epoch_ms": 1797681960000,
                    "date_ymd": "2026-12-19",
                    "title": "SENSITIVE_HIDDEN_MARKER",
                }
            ],
            fmt="pbl.gz",
        )

    def test_configureParser(self) -> None:
        """Verify qs daily defaults safely to --max-tier personal."""
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="cmd")
        daily.DailyTimelineCli.configureParser(sub)
        ns = parser.parse_args(["daily"])
        self.assertEqual(ns.max_tier, "personal")
        self.assertIsNone(ns.start_date)
        self.assertIsNone(ns.end_date)

    def test_buildTimelines(self) -> None:
        """Write YYYY-MM-DD.html and index.html while hiding sensitive events."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedLedgers(paths)
            res = daily.DailyTimelineCli.buildTimelines(paths=paths, tz="UTC")
            self.assertEqual(res["max_tier"], "personal")
            self.assertEqual(res["days_rendered"], 2)
            self.assertEqual(res["total_visible"], 2)
            self.assertEqual(res["total_redacted"], 1)

            day19 = (paths.dailyDir() / "2026-12-19.html").read_text(encoding="utf-8")
            self.assertTrue("make test" in day19, f"Missing visible event in {len(day19)}B")
            self.assertFalse("SENSITIVE_HIDDEN_MARKER" in day19, "Leaked sensitive event")
            self.assertTrue("1 event hidden" in day19, f"Missing redacted notice in {len(day19)}B")
            self.assertTrue((paths.dailyDir() / "index.html").is_file())

    def test_buildTimelines_all(self) -> None:
        """Include sensitive events when --max-tier all is explicitly requested."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedLedgers(paths)
            out_dir = Path(tmp).resolve() / "custom_out"
            res = daily.DailyTimelineCli.buildTimelines(
                paths=paths, max_tier="all", out_dir=out_dir, tz="UTC"
            )
            self.assertEqual(res["total_visible"], 3)
            self.assertEqual(res["total_redacted"], 0)
            day19 = (out_dir / "2026-12-19.html").read_text(encoding="utf-8")
            self.assertTrue("SENSITIVE_HIDDEN_MARKER" in day19, "Missing unlocked event")

    def test_buildTimelines_audience(self) -> None:
        """Emit zero-tombstone HTML and index when --audience is non-root."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedLedgers(paths)
            out_dir = Path(tmp).resolve() / "family_out"
            res = daily.DailyTimelineCli.buildTimelines(
                paths=paths, audience="family", out_dir=out_dir, tz="UTC"
            )
            self.assertEqual(res["audience"], "family")
            self.assertTrue(res["zero_tombstone"])
            day19 = (out_dir / "2026-12-19.html").read_text(encoding="utf-8")
            idx_html = (out_dir / "index.html").read_text(encoding="utf-8")
            self.assertTrue("make test" in day19, f"Missing visible event in {len(day19)}B")
            self.assertFalse("SENSITIVE_HIDDEN_MARKER" in day19, "Leaked sensitive event")
            self.assertFalse("event hidden" in day19, "Leaked redacted banner")
            self.assertFalse("<th>Hidden</th>" in idx_html, "Leaked Hidden column")

    def test_buildTimelines_single(self) -> None:
        """Render a single day when only START_DATE is passed and reject inverted."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedLedgers(paths)
            res = daily.DailyTimelineCli.buildTimelines(
                paths=paths, start_date="2026-12-19", tz="UTC"
            )
            self.assertEqual(res["dates"], ["2026-12-19"])
            with self.assertRaises(ValueError):
                daily.DailyTimelineCli.buildTimelines(
                    paths=paths, start_date="2026-12-20", end_date="2026-12-18"
                )

    def test_formatReport(self) -> None:
        """Render <=80-column TextTable summary with Output receipts."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedLedgers(paths)
            res = daily.DailyTimelineCli.buildTimelines(paths=paths, tz="UTC")
            txt = daily.DailyTimelineCli.formatReport(res)
            self.assertTrue("[QS DAILY]" in txt, txt[:120])
            self.assertTrue("Output: qs/data/daily/index.html" in txt, txt)
            self.assertFalse("`" in txt)
            for line in txt.splitlines():
                self.assertLessEqual(len(line), 80, line)

    def test_runCli(self) -> None:
        """Execute qs daily CLI in JSON and text modes end-to-end."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedLedgers(paths)
            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="cmd")
            daily.DailyTimelineCli.configureParser(sub)
            ns = parser.parse_args(["daily", "2026-12-19", "--json"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = daily.DailyTimelineCli.runCli(paths, ns)
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["dates"], ["2026-12-19"])
            self.assertEqual(payload["max_tier"], "personal")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps DailyTimelineCli cleanly."""
        importlib.import_module("mxy.qs.daily.DailyTimelineCli")
        self.assertTrue(isinstance(daily.DailyTimelineCli, type))


if __name__ == "__main__":
    unittest.main()
