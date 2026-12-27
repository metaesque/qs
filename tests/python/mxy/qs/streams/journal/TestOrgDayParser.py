#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.journal.OrgDayParser."""

import importlib
from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs.streams import journal  # noqa: E402  # OrgDayParser


class TestOrgDayParser(unittest.TestCase):
    """Verify Org daily journal parsing, wrapping, clocks, details, and URLs."""

    @staticmethod
    def _sampleOrg() -> str:
        """Build a synthetic non-PII daily-2026.org journal fixture."""
        return (
            "#+TITLE: Daily Log 2026\n"
            "* Preamble Notes\n"
            "- Ignored before Days section\n"
            "* Days\n"
            "** Tue 2026-06-16\n"
            "- Exercise\n"
            "  - 8:30am-9:15am Ridge loop with\n"
            "  wrapped continuation line\n"
            "    - Split 1: 4.5 km steady pace\n"
            "      - Heart rate zone 2\n"
            "    See map https://example.org/route and\n"
            "    [[https://example.org/weather][Forecast]]\n"
            "  - 1:00pm Mobility stretch\n"
            "- Reading\n"
            "    Finished chapter 4 of Systems Primer.\n"
            "** Wed 2026-06-17\n"
            "- Coding\n"
            "  - Reviewed parser specs at https://example.org/spec.\n"
            "* Archive\n"
            "** Thu 2026-06-18\n"
            "- Should be ignored after next top-level heading\n"
        )

    def test_normScope(self) -> None:
        """Normalize empty and whitespace scopes to default."""
        parser = journal.OrgDayParser
        self.assertEqual(parser.normScope("  demo "), "demo")
        self.assertEqual(parser.normScope(""), "default")
        self.assertEqual(parser.normScope(None), "default")

    def test_extractUrls(self) -> None:
        """Extract bare and Org-bracket http(s) URLs deduplicated in order."""
        parser = journal.OrgDayParser
        urls = parser.extractUrls(
            "Check https://example.org/a, and [[https://example.org/b][B]].",
            "Repeat https://example.org/a and (http://example.org/c).",
        )
        self.assertEqual(
            urls,
            [
                "https://example.org/a",
                "https://example.org/b",
                "http://example.org/c",
            ],
        )

    def test_parseClockTime(self) -> None:
        """Parse 12-hour, 24-hour, and range clock prefixes cleanly."""
        parser = journal.OrgDayParser
        self.assertEqual(parser.parseClockTime("8:30am Coffee walk"), ((8, 30), 0))
        self.assertEqual(parser.parseClockTime("1:00pm Lunch"), ((13, 0), 0))
        self.assertEqual(
            parser.parseClockTime("8:30am-9:15am Ridge loop"), ((8, 30), 2700)
        )
        self.assertEqual(
            parser.parseClockTime("14:00 - 15:30 Deep work"), ((14, 0), 5400)
        )
        self.assertEqual(parser.parseClockTime("Untimed note"), (None, 0))
        self.assertEqual(parser.parseClockTime("3 items bought"), (None, 0))

    def test_buildTimestamp(self) -> None:
        """Convert local date and optional clock time into UTC epoch ms."""
        parser = journal.OrgDayParser
        ms_utc, iso_utc = parser.buildTimestamp("2026-06-16", (8, 30), tz="UTC")
        self.assertEqual(iso_utc, "2026-06-16T08:30:00Z")
        self.assertEqual(ms_utc, 1781598600000)
        _, iso_midnight = parser.buildTimestamp("2026-06-16", None, tz="UTC")
        self.assertEqual(iso_midnight, "2026-06-16T00:00:00Z")

    def test_parseText(self) -> None:
        """Skip preamble and trailing top-level sections and emit all entries."""
        recs = journal.OrgDayParser.parseText(
            self._sampleOrg(),
            account="demo",
            subaccount="daily-2026",
            source_file="daily-2026.org",
            tz="UTC",
        )
        self.assertEqual(len(recs), 4)
        self.assertEqual([r["date_ymd"] for r in recs], [
            "2026-06-16",
            "2026-06-16",
            "2026-06-16",
            "2026-06-17",
        ])
        self.assertEqual(recs[0]["src"], "Exercise")
        self.assertEqual(recs[1]["src"], "Exercise")
        self.assertEqual(recs[2]["src"], "Reading")
        self.assertEqual(recs[3]["src"], "Coding")

    def test_parseText_wrapped(self) -> None:
        """Merge 2-space wrapped continuation lines onto subtopic src2."""
        recs = journal.OrgDayParser.parseText(
            self._sampleOrg(), account="demo", subaccount="daily-2026", tz="UTC"
        )
        self.assertEqual(
            recs[0]["src2"], "8:30am-9:15am Ridge loop with wrapped continuation line"
        )
        self.assertEqual(recs[0]["duration_sec"], 2700)
        self.assertEqual(recs[0]["timestamp_utc"], "2026-06-16T08:30:00Z")
        self.assertEqual(recs[1]["timestamp_utc"], "2026-06-16T13:00:00Z")

    def test_parseText_details(self) -> None:
        """Bundle level-3+ bullets and unbulleted blocks into text and urls."""
        recs = journal.OrgDayParser.parseText(
            self._sampleOrg(), account="demo", subaccount="daily-2026", tz="UTC"
        )
        body0 = recs[0]["text_body"]
        self.assertTrue("- Split 1: 4.5 km steady pace" in body0, body0)
        self.assertTrue("  - Heart rate zone 2" in body0, body0)
        self.assertTrue("See map https://example.org/route" in body0, body0)
        self.assertEqual(
            recs[0]["url"],
            "https://example.org/route;https://example.org/weather",
        )
        self.assertEqual(recs[2]["src2"], "")
        self.assertEqual(
            recs[2]["text_body"], "Finished chapter 4 of Systems Primer."
        )
        self.assertEqual(recs[3]["url"], "https://example.org/spec")

    def test_parseFile(self) -> None:
        """Parse daily-2026.org from disk deriving account and subaccount."""
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp).resolve() / "demo" / "daily-2026.org"
            fp.parent.mkdir(parents=True)
            fp.write_text(self._sampleOrg(), encoding="utf-8")
            recs = journal.OrgDayParser.parseFile(fp, tz="UTC")
            self.assertEqual(len(recs), 4)
            self.assertEqual(recs[0]["account"], "demo")
            self.assertEqual(recs[0]["subaccount"], "daily-2026")
            self.assertEqual(recs[0]["source_file"], "daily-2026.org")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps OrgDayParser cleanly."""
        importlib.import_module("mxy.qs.streams.journal.OrgDayParser")
        self.assertTrue(isinstance(journal.OrgDayParser, type))


if __name__ == "__main__":
    unittest.main()
