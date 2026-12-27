#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.chrome.ChromeCli."""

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
from mxy.qs.streams import chrome  # noqa: E402  # ChromeCli


class TestChromeCli(unittest.TestCase):
    """Verify qs_chrome.py multi-profile form-feed ingest, stats, and search."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside resolved temp directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _seedLogs(paths: qs.Paths) -> Path:
        """Seed multi-profile form-feed qchrome logs under qs/data/raw/chrome."""
        raw_chrome = paths.rawDir("chrome")
        p_dir = raw_chrome / "primary"
        c_dir = raw_chrome / "ccs"
        p_dir.mkdir(parents=True, exist_ok=True)
        c_dir.mkdir(parents=True, exist_ok=True)
        (p_dir / "log-20261219T150000Z.txt").write_text(
            "".join(
                [
                    "20261219T150000.100Z\x0chttps://www.google.com/search?q=alberta+compute&rapt=tok9\x0cGoogle\n",
                    "20261219T150200.000Z\x0chttps://accounts.google.com/ServiceLogin?TL=a\x0cSign in\n",
                    "20261219T150200.400Z\x0chttps://sqlite.org/wal.html\x0cSQLite WAL\n",
                ]
            ),
            encoding="utf-8",
        )
        (c_dir / "log-20261219T150000Z.txt").write_text(
            "20261219T150500.000Z\x0chttps://ccs.example/studio\x0cStudio\n",
            encoding="utf-8",
        )
        return raw_chrome

    @staticmethod
    def _runMain(paths: qs.Paths, argv: list) -> tuple:
        """Invoke ChromeCli.main capturing stdout, stderr, and return code."""
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            rc = chrome.ChromeCli.main(argv=argv, paths=paths)
        return rc, out_buf.getvalue(), err_buf.getvalue()

    def test_formatIngest(self) -> None:
        """Render <=80-col TextTable ingest summary with OAuth and file metrics."""
        out = chrome.ChromeCli.formatIngest(
            {
                "profile": "all",
                "profiles": ["ccs", "primary"],
                "dry_run": False,
                "raw": {
                    "action": "scan",
                    "files_discovered": 2,
                    "files_scanned": 2,
                    "files_skipped": 0,
                    "lines_read": 4,
                    "novel": 4,
                    "deduplicated": 0,
                    "redacted_entries": 2,
                    "redacted_params": 2,
                    "tier1_stats": {"shard_count": 1, "record_count": 4},
                },
                "intermediary": {
                    "days_updated": 2,
                    "visits_added": 3,
                    "searches_added": 1,
                    "sessions_written": 2,
                    "index": {
                        "total_dwell_sec": 70.0,
                        "auth_chains_collapsed": 1,
                        "auth_hops_collapsed": 1,
                    },
                },
                "output_rel_paths": ["qs/data/stream/chrome/primary/index.json"],
            }
        )
        self.assertTrue("[CHROME-INGEST]" in out)
        self.assertTrue("auth_chains=1" in out)
        self.assertTrue("Output: qs/data/stream/chrome/primary/index.json" in out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatStats(self) -> None:
        """Render <=80-col TextTable stats with tracked files and OAuth metrics."""
        out = chrome.ChromeCli.formatStats(
            {
                "profile": "primary",
                "tier1": {
                    "record_count": 3,
                    "tracked_files": 1,
                    "shard_count": 1,
                    "tracked_profiles": 1,
                },
                "tier2": {
                    "first_day_ymd": "2026-12-19",
                    "last_day_ymd": "2026-12-19",
                    "day_count": 1,
                    "visit_count": 2,
                    "search_count": 1,
                    "session_count": 1,
                    "unique_domains": 2,
                    "total_dwell_sec": 70.0,
                    "redacted_visits": 1,
                    "auth_chains_collapsed": 1,
                    "auth_hops_collapsed": 1,
                    "day_formats": {"pbl.gz": 1, "jsonl": 1},
                    "top_domains": [{"domain": "sqlite.org", "visits": 1}],
                    "top_queries": [{"query": "alberta compute", "count": 1}],
                },
            }
        )
        self.assertTrue("profile=primary" in out)
        self.assertTrue("files=1" in out)
        self.assertTrue("auth_chains=1" in out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatSearch(self) -> None:
        """Render empty and populated <=80-col Chrome search tables."""
        empty = chrome.ChromeCli.formatSearch(
            {"profile": "all", "scanned_days": 1, "matches": []}
        )
        self.assertTrue("0 matches" in empty)
        out = chrome.ChromeCli.formatSearch(
            {
                "profile": "primary",
                "returned": 1,
                "total_matched": 1,
                "matches": [
                    {
                        "date_ymd": "2026-12-19",
                        "event_kind": "chrome_visit",
                        "duration_sec": 50.0,
                        "domain": "sqlite.org",
                        "title": "SQLite WAL",
                    }
                ],
            }
        )
        self.assertTrue("sqlite.org" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_main(self) -> None:
        """Run multi-profile ingest, stats, and search end-to-end via CLI."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedLogs(paths)

            rc1, out1, err1 = self._runMain(paths, ["ingest"])
            self.assertEqual(rc1, 0)
            self.assertTrue("Output:" in out1)
            self.assertTrue("[PROGRESS chrome]" in err1, err1)

            rc2, out2, err2 = self._runMain(paths, ["stats"])
            self.assertEqual(rc2, 0)
            self.assertEqual(err2, "")
            self.assertTrue("sqlite.org" in out2)
            self.assertTrue("ccs.example" in out2)

            rc3, out3, err3 = self._runMain(
                paths,
                ["search", "--domain", "google.com", "--query", "alberta", "--kind", "search", "--json"],
            )
            self.assertEqual(rc3, 0)
            self.assertEqual(err3, "")
            parsed = json.loads(out3)
            self.assertEqual(parsed["total_matched"], 1)
            self.assertEqual(parsed["matches"][0]["query"], "alberta compute")

            rc4, out4, err4 = self._runMain(paths, ["ingest", "--dry-run", "--json"])
            self.assertEqual(rc4, 0)
            self.assertEqual(err4, "")
            self.assertTrue(json.loads(out4)["dry_run"])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps ChromeCli cleanly."""
        importlib.import_module("mxy.qs.streams.chrome.ChromeCli")
        self.assertTrue(isinstance(chrome.ChromeCli, type))


if __name__ == "__main__":
    unittest.main()
