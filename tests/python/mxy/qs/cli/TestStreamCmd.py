#!/usr/bin/env python3
"""Unit tests for mxy.qs.cli.StreamCmd."""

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
from mxy.qs import cli, proto  # noqa: E402  # StreamCmd, DayLedgerAdapter


class TestStreamCmd(unittest.TestCase):
    """Verify qs stream build, stats, search, list, and <=80-col tables."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths inside a resolved temporary directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _seedBashLog(paths: qs.Paths) -> None:
        """Seed one v2 MetaQS Bash monthly JSONL log under raw/host/peridot."""
        log_dir = paths.rawHostDir("peridot") / "bash" / "main"
        log_dir.mkdir(parents=True, exist_ok=True)
        rec = {
            "v": 2,
            "ts": 1797681600.25,
            "iso": "2026-12-19T05:00:00-07:00",
            "host": "peridot",
            "shell": "main",
            "user": "wmh",
            "pid": 1234,
            "rc": 0,
            "dur_ms": 150,
            "pwd": "/tmp/work",
            "cmd": "pytest -q test_alpha",
            "inside_emacs": False,
            "ssh": False,
        }
        (log_dir / "2026-12.jsonl").write_text(
            json.dumps(rec) + "\n", encoding="utf-8"
        )

    @staticmethod
    def _seedVlcLog(paths: qs.Paths) -> Path:
        """Seed one vlc.log fixture under qs/data/raw/vlc/."""
        vlc_dir = paths.rawDir("vlc")
        vlc_dir.mkdir(parents=True, exist_ok=True)
        log_p = vlc_dir / "vlc.log"
        log_p.write_text(
            "20261219.140000Z pid=42 started watching "
            "file:///Users/alice/Movies/Castle/S01E01.mp4 with duration 2600\n"
            "20261219.144000Z pid=42 simple q quit\n",
            encoding="utf-8",
        )
        return log_p

    def test_configureParser(self) -> None:
        """Register stream build, stats, search, and list subparsers cleanly."""
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="cmd")
        cli.StreamCmd.configureParser(sub)
        ns_b = parser.parse_args(["stream", "build", "bash", "--dry-run"])
        self.assertEqual(ns_b.stream_action, "build")
        self.assertEqual(ns_b.streams, ["bash"])
        self.assertTrue(ns_b.dry_run)

        ns_s = parser.parse_args(["stream", "search", "pytest", "bash", "-n", "10"])
        self.assertEqual(ns_s.stream_action, "search")
        self.assertEqual(ns_s.pattern, "pytest")
        self.assertEqual(ns_s.limit, 10)

    def test_listStreams(self) -> None:
        """List dynamically discovered plugins including vlc and chrome."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            all_res = cli.StreamCmd.listStreams(paths)
            slugs = [r["slug"] for r in all_res["streams"]]
            for expected in ("bash", "chrome", "gmail", "vlc"):
                self.assertIn(expected, slugs)
            host_res = cli.StreamCmd.listStreams(paths, scope_kind="host")
            host_slugs = [r["slug"] for r in host_res["streams"]]
            for expected in ("bash", "chrome", "vlc"):
                self.assertIn(expected, host_slugs)
            self.assertNotIn("gmail", host_slugs)

    def test_buildStreams(self) -> None:
        """Build bash Tier-2 ledger from raw v2 log and reject unknown streams."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedBashLog(paths)
            dry = cli.StreamCmd.buildStreams(paths, ["bash"], dry_run=True)
            self.assertEqual(dry["errors"], 0)
            self.assertEqual(dry["results"][0]["status"], "dry-run")
            self.assertFalse(paths.streamDir("bash", "peridot").exists())

            live = cli.StreamCmd.buildStreams(paths, ["bash"])
            self.assertEqual(live["errors"], 0)
            self.assertEqual(live["results"][0]["status"], "ok")
            self.assertEqual(live["results"][0]["scopes"], ["peridot"])
            self.assertTrue((paths.streamDir("bash", "peridot") / "index.json").is_file())
            self.assertGreaterEqual(len(live["output_rel_paths"]), 1)

            with self.assertRaises(ValueError):
                cli.StreamCmd.buildStreams(paths, ["unknown_stream_xyz"])

    def test_collectStats(self) -> None:
        """Aggregate Tier-2 day and event counts across built stream scopes."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedBashLog(paths)
            cli.StreamCmd.buildStreams(paths, ["bash"])
            st = cli.StreamCmd.collectStats(paths, ["bash"])
            self.assertEqual(st["stream_count"], 1)
            row = st["streams"][0]
            self.assertEqual(row["stream"], "bash")
            self.assertEqual(row["scopes"], ["peridot"])
            self.assertEqual(row["days"], 1)
            self.assertGreaterEqual(row["events"], 1)

    def test_searchStreams(self) -> None:
        """Search Tier-2 daily ledgers by regex with date and case filters."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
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
                        "end_epoch_ms": 1797681601000,
                        "date_ymd": "2026-12-19",
                        "title": "pytest",
                        "text_body": "pytest -q TestAlpha",
                    }
                ],
                fmt="pbl.gz",
            )
            hits = cli.StreamCmd.searchStreams(paths, "testalpha", streams_arg=["bash"])
            self.assertEqual(hits["match_count"], 1)
            self.assertEqual(hits["matches"][0]["stream"], "bash")

            miss = cli.StreamCmd.searchStreams(
                paths, "testalpha", streams_arg=["bash"], case_sensitive=True
            )
            self.assertEqual(miss["match_count"], 0)

            with self.assertRaises(ValueError):
                cli.StreamCmd.searchStreams(paths, "[bad-regex")

    def test_formatBuild(self) -> None:
        """Render <=80-column build TextTable with verbatim Output receipts."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedBashLog(paths)
            res = cli.StreamCmd.buildStreams(paths, ["bash"])
            txt = cli.StreamCmd.formatBuild(res)
            self.assertTrue("[STREAM BUILD]" in txt, txt[:120])
            self.assertTrue("  Output:" in txt, txt)
            self.assertFalse("`" in txt)
            for line in txt.splitlines():
                if not line.startswith("  Output:"):
                    self.assertLessEqual(len(line), 80, line)

    def test_formatStats(self) -> None:
        """Render <=80-column stats TextTable with zero inline backticks."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedBashLog(paths)
            cli.StreamCmd.buildStreams(paths, ["bash"])
            txt = cli.StreamCmd.formatStats(cli.StreamCmd.collectStats(paths, ["bash"]))
            self.assertTrue("[STREAM STATS]" in txt, txt[:120])
            self.assertFalse("`" in txt)
            for line in txt.splitlines():
                self.assertLessEqual(len(line), 80, line)

    def test_formatSearch(self) -> None:
        """Render <=80-column search TextTable with zero inline backticks."""
        txt = cli.StreamCmd.formatSearch(
            {
                "match_count": 1,
                "scanned_days": 1,
                "matches": [
                    {
                        "date_ymd": "2026-12-19",
                        "stream": "bash",
                        "scope": "peridot",
                        "snippet": "pytest -q",
                    }
                ],
            }
        )
        self.assertTrue("[STREAM SEARCH]" in txt, txt[:120])
        self.assertFalse("`" in txt)
        for line in txt.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_runCli(self) -> None:
        """Execute qs stream list, build, stats, and search via CLI runner."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedBashLog(paths)
            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="cmd")
            cli.StreamCmd.configureParser(sub)

            for argv in (
                ["stream", "list", "--json"],
                ["stream", "build", "bash", "--json"],
                ["stream", "stats", "bash", "--json"],
                ["stream", "search", "pytest", "bash", "--json"],
            ):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = cli.StreamCmd.runCli(paths, parser.parse_args(argv))
                self.assertEqual(rc, 0, argv)
                payload = json.loads(buf.getvalue())
                self.assertIn("action", payload)

    def test_flow_vlc(self) -> None:
        """Execute qs stream build, stats, and search for vlc end-to-end."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedVlcLog(paths)
            parser = argparse.ArgumentParser()
            cli.StreamCmd.configureParser(parser.add_subparsers(dest="cmd"))

            buf_b = io.StringIO()
            with contextlib.redirect_stdout(buf_b):
                rc_b = cli.StreamCmd.runCli(
                    paths, parser.parse_args(["stream", "build", "vlc", "--json"])
                )
            self.assertEqual(rc_b, 0)
            built = json.loads(buf_b.getvalue())
            self.assertEqual(built["errors"], 0)
            self.assertEqual(built["results"][0]["status"], "ok")
            self.assertEqual(built["results"][0]["scopes"], ["default"])

            buf_st = io.StringIO()
            with contextlib.redirect_stdout(buf_st):
                rc_st = cli.StreamCmd.runCli(
                    paths, parser.parse_args(["stream", "stats", "vlc", "--json"])
                )
            self.assertEqual(rc_st, 0)
            st = json.loads(buf_st.getvalue())
            self.assertEqual(st["streams"][0]["days"], 1)
            self.assertGreaterEqual(st["streams"][0]["events"], 1)

            buf_s = io.StringIO()
            with contextlib.redirect_stdout(buf_s):
                rc_s = cli.StreamCmd.runCli(
                    paths, parser.parse_args(["stream", "search", "Castle", "vlc", "--json"])
                )
            self.assertEqual(rc_s, 0)
            hits = json.loads(buf_s.getvalue())
            self.assertGreaterEqual(hits["match_count"], 1)
            self.assertEqual(hits["matches"][0]["stream"], "vlc")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps StreamCmd cleanly."""
        importlib.import_module("mxy.qs.cli.StreamCmd")
        self.assertTrue(isinstance(cli.StreamCmd, type))


if __name__ == "__main__":
    unittest.main()
