#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.emacs.EmacsCli."""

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
from mxy.qs.streams import emacs  # noqa: E402  # EmacsCli


class TestEmacsCli(unittest.TestCase):
    """Verify host-scoped emacs CLI flags, zero Gmail fallback, and <=80-col tables."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace with a Gmail account dir present."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, environ={})
        paths.accountDir("operator@example.com").mkdir(parents=True, exist_ok=True)
        return paths

    @staticmethod
    def _runCmd(paths: qs.Paths, argv: list) -> tuple:
        """Parse and execute emacs CLI argv capturing stdout, stderr, and rc."""
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="subcommand")
        emacs.EmacsCli.configureParser(sub)
        args = parser.parse_args(argv)
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            rc = emacs.EmacsCli.runCli(paths, args)
        return rc, out_buf.getvalue(), err_buf.getvalue()

    def test_formatIngest(self) -> None:
        """Render <=80-col TextTable with host scope and stream/ Output receipts."""
        self.assertTrue(issubclass(emacs.EmacsCli, streams.BaseStreamCli))
        out = emacs.EmacsCli.formatIngest(
            {
                "hosts": ["peridot"],
                "dry_run": False,
                "raw": {
                    "files_discovered": 1,
                    "files_scanned": 1,
                    "files_skipped": 0,
                    "resumed_files": 0,
                    "rotated_files": 0,
                    "records_parsed": 6,
                    "novel": 6,
                    "deduplicated": 0,
                    "redacted_entries": 1,
                    "redacted_items": 2,
                    "tier1_stats": {"shard_count": 1},
                },
                "intermediary": {
                    "hosts": ["peridot"],
                    "days_updated": 1,
                    "intervals_added": 3,
                    "points_added": 1,
                    "per_host": {"peridot": {"index": {"total_dwell_sec": 420.0}}},
                },
                "output_rel_paths": ["qs/data/stream/emacs/peridot/index.json"],
            }
        )
        self.assertTrue("[EMACS-INGEST] host=peridot" in out, out)
        self.assertTrue("Output: qs/data/stream/emacs/peridot/index.json" in out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatStats(self) -> None:
        """Render <=80-col TextTable including host scope label."""
        out = emacs.EmacsCli.formatStats(
            {
                "hosts": ["peridot"],
                "host_filter": "peridot",
                "tier1": {
                    "record_count": 12,
                    "shard_count": 1,
                    "compressed_bytes": 1024,
                    "tracked_sources": 1,
                },
                "tier2": {
                    "first_day_ymd": "2026-12-19",
                    "last_day_ymd": "2026-12-19",
                    "day_count": 1,
                    "event_count": 8,
                    "interval_count": 6,
                    "point_count": 2,
                    "capped_count": 1,
                    "command_count": 0,
                    "redacted_events": 1,
                    "total_dwell_sec": 1800.0,
                    "day_formats": {"pbl.gz": 1, "jsonl": 0},
                    "top_projects": [{"project": "qs", "dwell_sec": 1200.0}],
                    "top_modes": [{"major_mode": "python-mode", "dwell_sec": 1200.0}],
                },
            }
        )
        self.assertTrue("host=peridot" in out, out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatSearch(self) -> None:
        """Render empty and populated <=80-col search tables."""
        empty = emacs.EmacsCli.formatSearch(
            {"hosts": ["peridot"], "scanned_days": 1, "matches": []}
        )
        self.assertTrue("0 matches" in empty)
        out = emacs.EmacsCli.formatSearch(
            {
                "hosts": ["peridot"],
                "returned": 1,
                "total_matched": 1,
                "matches": [
                    {
                        "date_ymd": "2026-12-19",
                        "project": "qs",
                        "major_mode": "python-mode",
                        "duration_sec": 120.0,
                        "buffer": "EmacsCli.py",
                    }
                ],
            }
        )
        self.assertTrue("EmacsCli.py" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_runCli(self) -> None:
        """Run ingest/stats/search across v1+v2 multi-host logs with 0 Gmail dirs."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = Path(tmp).resolve() / "ext_hosts"
            (ext / "peridot" / "emacs").mkdir(parents=True)
            (ext / "amethyst2").mkdir(parents=True)
            (ext / "peridot" / "emacs.log").write_text(
                "20261219-100000.000000\x0cE\x0cEmacsCli.py\x0c/Users/alice/projects/qs/EmacsCli.py\n"
                "20261219-100200.000000\x0cE\x0cCarolyn\x0c%/Users/alice/projects/qs/\n",
                encoding="utf-8",
            )
            (ext / "peridot" / "emacs" / "2026-12.jsonl").write_text(
                '{"v":2,"event":"buffer_switch","ts":1797694200.0,"iso":"2026-12-19T08:30:00-0700",'
                '"host":"peridot","pid":501,"buffer":"v2.py","major_mode":"python-mode",'
                '"file_path":"/src/qs/v2.py","edit_ticks":0}\n'
                '{"v":2,"event":"focus_out","ts":1797694260.0,"iso":"2026-12-19T08:31:00-0700",'
                '"host":"peridot","pid":501,"buffer":"v2.py","major_mode":"python-mode",'
                '"file_path":"/src/qs/v2.py","edit_ticks":5}\n',
                encoding="utf-8",
            )
            (ext / "amethyst2" / "emacs.log").write_text(
                "20261219-100000.000000\x0cE\x0cnotes.org\x0c/Users/alice/projects/hcip/notes.org\n"
                "20261219-100100.000000\x0cE\x0c*Help*\x0c?\n",
                encoding="utf-8",
            )
            raw_dir = paths.rawDir()
            raw_dir.mkdir(parents=True, exist_ok=True)
            (raw_dir / "host").symlink_to(ext)

            rc1, out1, err1 = self._runCmd(
                paths,
                [
                    "emacs",
                    "ingest",
                    "--tz",
                    "America/New_York",
                    "--idle-cap",
                    "180",
                    "--day-format",
                    "pbl.gz",
                ],
            )
            self.assertEqual(rc1, 0)
            self.assertTrue("Output: qs/data/stream/emacs/peridot/index.json" in out1, out1)
            self.assertTrue("[PROGRESS emacs]" in err1, err1)
            self.assertFalse(paths.streamDir("emacs", "operator@example.com").exists())

            rc2, out2, err2 = self._runCmd(
                paths, ["emacs", "stats", "--host", "peridot", "--tz", "America/New_York"]
            )
            self.assertEqual(rc2, 0)
            self.assertEqual(err2, "")
            self.assertTrue("host=peridot" in out2, out2)

            rc3, out3, err3 = self._runCmd(
                paths,
                [
                    "emacs",
                    "search",
                    "EmacsCli",
                    "--host",
                    "peridot",
                    "--tz",
                    "America/New_York",
                    "--intervals",
                    "--json",
                ],
            )
            self.assertEqual(rc3, 0)
            self.assertEqual(err3, "")
            parsed = json.loads(out3)
            self.assertEqual(parsed["total_matched"], 1)
            self.assertEqual(parsed["matches"][0]["tz_assumed"], "America/New_York")
            self.assertEqual(parsed["matches"][0]["duration_sec"], 120.0)

            rc4, out4, err4 = self._runCmd(
                paths, ["emacs", "ingest", "--dry-run", "--json"]
            )
            self.assertEqual(rc4, 0)
            self.assertEqual(err4, "")
            self.assertTrue(json.loads(out4)["dry_run"])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps EmacsCli and blocks account resolve."""
        importlib.import_module("mxy.qs.streams.emacs.EmacsCli")
        self.assertTrue(isinstance(emacs.EmacsCli, type))
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            with self.assertRaises(ValueError):
                emacs.EmacsCli.resolveAccount(paths)


if __name__ == "__main__":
    unittest.main()
