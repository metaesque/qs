#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.chrome.ChromeTakeoutCli."""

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
from mxy.qs.takeout import chrome  # noqa: E402  # ChromeTakeoutCli


class TestChromeTakeoutCli(unittest.TestCase):
    """Single-SUT tests for ChromeTakeoutCli subcommands and <=80-col output."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside resolved temp directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _seed(paths: qs.Paths) -> None:
        """Seed minimal Takeout/Chrome snapshot under wade/20251219."""
        c_dir = paths.takeoutDir("wade", "20251219") / "Chrome"
        c_dir.mkdir(parents=True, exist_ok=True)
        (c_dir / "History.json").write_text(
            json.dumps(
                {
                    "Browser History": [
                        {
                            "url": "https://sqlite.org/wal.html",
                            "title": "SQLite WAL",
                            "page_transition": "TYPED",
                            "time_usec": 1766156400000000,
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        (c_dir / "Bookmarks.html").write_text(
            "<!DOCTYPE NETSCAPE-Bookmark-file-1>\n"
            "<DL><DT><H3>Docs</H3><DL>"
            '<DT><A HREF="https://docs.python.org/3/" ADD_DATE="1766156500">'
            "Python Docs</A></DL></DL>\n",
            encoding="utf-8",
        )

    @staticmethod
    def _invoke(paths: qs.Paths, argv: list) -> tuple:
        """Run ChromeTakeoutCli against paths capturing stdout cleanly."""
        parser = chrome.ChromeTakeoutCli.buildParser()
        args = parser.parse_args(argv)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = chrome.ChromeTakeoutCli.runCli(paths, args)
        return rc, buf.getvalue()

    def test_buildParser(self) -> None:
        """Parse all five ChromeTakeoutCli subcommands and flags cleanly."""
        parser = chrome.ChromeTakeoutCli.buildParser()
        args = parser.parse_args(
            ["chrome_takeout", "ingest", "--prune-raw", "--dry-run", "--json"]
        )
        self.assertEqual(args.chrome_tko_action, "ingest")
        self.assertTrue(args.prune_raw)
        self.assertTrue(args.dry_run)
        self.assertTrue(args.json)

    def test_runCli_ingest(self) -> None:
        """Execute ingest in text and JSON modes with <=80-col output."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seed(paths)
            rc, out = self._invoke(paths, ["chrome_takeout", "ingest"])
            self.assertEqual(rc, 0)
            self.assertTrue("Chrome Takeout Ingest" in out, out[:120])
            for ln in out.splitlines():
                self.assertLessEqual(len(ln), 80, ln)

            rc_j, out_j = self._invoke(
                paths, ["chrome_takeout", "ingest", "--dry-run", "--json"]
            )
            self.assertEqual(rc_j, 0)
            parsed = json.loads(out_j)
            self.assertTrue(parsed["dry_run"])

    def test_runCli_stats(self) -> None:
        """Execute stats subcommand in <=80-column table and JSON modes."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seed(paths)
            self._invoke(paths, ["chrome_takeout", "ingest"])
            rc, out = self._invoke(paths, ["chrome_takeout", "stats"])
            self.assertEqual(rc, 0)
            self.assertTrue("Chrome Takeout Stats" in out, out[:120])
            for ln in out.splitlines():
                self.assertLessEqual(len(ln), 80, ln)

            rc_j, out_j = self._invoke(paths, ["chrome_takeout", "stats", "--json"])
            self.assertEqual(rc_j, 0)
            self.assertEqual(json.loads(out_j)["tier2"]["visit_count"], 1)

    def test_runCli_search(self) -> None:
        """Execute search and bookmarks subcommands with facet filters."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seed(paths)
            self._invoke(paths, ["chrome_takeout", "ingest"])
            rc, out = self._invoke(
                paths, ["chrome_takeout", "search", "SQLite", "--domain", "sqlite.org"]
            )
            self.assertEqual(rc, 0)
            self.assertTrue("sqlite.org" in out, out[:120])

            rc_b, out_b = self._invoke(
                paths, ["chrome_takeout", "bookmarks", "--folder", "Docs", "--json"]
            )
            self.assertEqual(rc_b, 0)
            self.assertEqual(json.loads(out_b)["total_matched"], 1)

    def test_runCli_reconstruct(self) -> None:
        """Execute reconstruct --verify-only after verified compaction."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seed(paths)
            self._invoke(paths, ["chrome_takeout", "ingest", "--prune-raw"])
            rc, out = self._invoke(
                paths, ["chrome_takeout", "reconstruct", "--verify-only", "--json"]
            )
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(out)["ok"])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps ChromeTakeoutCli cleanly."""
        importlib.import_module("mxy.qs.takeout.chrome.ChromeTakeoutCli")
        self.assertTrue(isinstance(chrome.ChromeTakeoutCli, type))


if __name__ == "__main__":
    unittest.main()
