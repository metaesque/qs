#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.journal.JournalCli."""

import argparse
import contextlib
import importlib
import io
import json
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

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import streams  # noqa: E402  # BaseStreamCli
from mxy.qs.streams import journal  # noqa: E402  # JournalCli


class TestJournalCli(unittest.TestCase):
    """Verify JournalCli argument parsing, <=80-col tables, and subcommands."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside a resolved temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _writeOrg(target: Path) -> Path:
        """Write a synthetic non-PII daily-2026.org journal fixture."""
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            "* Days\n"
            "** Tue 2026-06-16\n"
            "- Exercise\n"
            "  - 8:30am-9:15am Ridge loop\n"
            "    Map https://example.org/ridge\n",
            encoding="utf-8",
        )
        return target

    def test_configureParser(self) -> None:
        """Attach journal ingest, stats, and search onto parent subparsers."""
        root_p = argparse.ArgumentParser()
        sub = root_p.add_subparsers(dest="cmd", required=True)
        journal.JournalCli.configureParser(sub)
        ns = root_p.parse_args(
            ["journal", "ingest", "--account", "demo", "--dry-run", "--json"]
        )
        self.assertEqual(ns.journal_cmd, "ingest")
        self.assertEqual(ns.account, "demo")
        self.assertTrue(ns.dry_run and ns.as_json)

    def test_buildParser(self) -> None:
        """Build standalone parser supporting search flags and limits."""
        parser = journal.JournalCli.buildParser()
        ns = parser.parse_args(
            ["search", "ridge", "--account", "demo", "--since", "2026-06-01", "-n", "10"]
        )
        self.assertEqual(ns.journal_cmd, "search")
        self.assertEqual(ns.pattern, "ridge")
        self.assertEqual(ns.limit, 10)

    def test_formatIngest(self) -> None:
        """Render <=80-column ingest summary table with zero backticks."""
        out = journal.JournalCli.formatIngest(
            {
                "raw": {"files_discovered": 1, "files_scanned": 1, "files_skipped": 0, "records_parsed": 2, "novel": 2, "deduplicated": 0},
                "intermediary": {
                    "scopes": ["demo"],
                    "days_updated": 1,
                    "events_upserted": 2,
                    "dry_run": False,
                    "written_paths": ["qs/data/stream/journal/demo/index.json"],
                },
            }
        )
        self.assertTrue("[QS JOURNAL INGEST]" in out, out[:120])
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatStats(self) -> None:
        """Render <=80-column stats summary table with zero backticks."""
        out = journal.JournalCli.formatStats(
            {
                "scopes": ["demo"],
                "tier1": {"record_count": 2, "tracked_sources": 1},
                "tier2": {
                    "demo": {
                        "days": 1,
                        "total_events": 2,
                        "min_date": "2026-06-16",
                        "max_date": "2026-06-16",
                    }
                },
            }
        )
        self.assertTrue("[QS JOURNAL STATS]" in out, out[:120])
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatSearch(self) -> None:
        """Render <=80-column search results table with zero backticks."""
        out = journal.JournalCli.formatSearch(
            {
                "pattern": "ridge",
                "hits": [
                    {
                        "date_ymd": "2026-06-16",
                        "account": "demo",
                        "src": "Exercise",
                        "src2": "8:30am-9:15am Ridge loop",
                    }
                ],
            }
        )
        self.assertTrue("[QS JOURNAL SEARCH]" in out, out[:120])
        self.assertTrue("Exercise" in out, out[:160])
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_runCli(self) -> None:
        """Execute ingest, stats, and search end-to-end via JournalCli."""
        self.assertTrue(issubclass(journal.JournalCli, streams.BaseStreamCli))
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            org_p = self._writeOrg(paths.rawDir("journal") / "demo" / "daily-2026.org")

            buf_ing = io.StringIO()
            with contextlib.redirect_stdout(buf_ing):
                rc_ing = journal.JournalCli.main(
                    ["ingest", "--source", str(org_p), "--tz", "UTC", "--json"],
                    paths=paths,
                )
            self.assertEqual(rc_ing, 0)
            ing_doc = json.loads(buf_ing.getvalue())
            self.assertEqual(ing_doc["raw"]["novel"], 1)
            self.assertEqual(ing_doc["intermediary"]["events_upserted"], 1)

            buf_st = io.StringIO()
            with contextlib.redirect_stdout(buf_st):
                rc_st = journal.JournalCli.main(
                    ["stats", "--account", "demo", "--json"], paths=paths
                )
            self.assertEqual(rc_st, 0)
            st_doc = json.loads(buf_st.getvalue())
            self.assertEqual(st_doc["tier2"]["demo"]["total_events"], 1)

            buf_srch = io.StringIO()
            with contextlib.redirect_stdout(buf_srch):
                rc_srch = journal.JournalCli.main(
                    ["search", "ridge", "--account", "demo"], paths=paths
                )
            self.assertEqual(rc_srch, 0)
            out_txt = buf_srch.getvalue()
            self.assertTrue("[QS JOURNAL SEARCH]" in out_txt, out_txt[:120])
            for line in out_txt.splitlines():
                self.assertLessEqual(len(line), 80, line)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps JournalCli cleanly."""
        importlib.import_module("mxy.qs.streams.journal.JournalCli")
        self.assertTrue(isinstance(journal.JournalCli, type))


if __name__ == "__main__":
    unittest.main()
