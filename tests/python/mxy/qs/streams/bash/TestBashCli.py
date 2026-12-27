#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.bash.BashCli."""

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
from mxy.qs.streams import bash  # noqa: E402  # BashCli


class TestBashCli(unittest.TestCase):
    """Verify host-scoped bash CLI flags, zero Gmail fallback, and <=80-col tables."""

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
        """Parse and execute bash CLI argv capturing stdout, stderr, and rc."""
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="subcommand")
        bash.BashCli.configureParser(sub)
        args = parser.parse_args(argv)
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            rc = bash.BashCli.runCli(paths, args)
        return rc, out_buf.getvalue(), err_buf.getvalue()

    def test_formatIngest(self) -> None:
        """Render <=80-col TextTable with host scope and stream/ Output receipts."""
        self.assertTrue(issubclass(bash.BashCli, streams.BaseStreamCli))
        out = bash.BashCli.formatIngest(
            {
                "hosts": ["peridot"],
                "dry_run": False,
                "raw": {
                    "files_discovered": 2,
                    "files_scanned": 2,
                    "files_skipped": 0,
                    "resumed_files": 1,
                    "rotated_files": 0,
                    "records_parsed": 10,
                    "novel": 8,
                    "deduplicated": 2,
                    "redacted_commands": 1,
                    "redacted_secrets": 2,
                    "tier1_stats": {"shard_count": 1},
                },
                "intermediary": {
                    "hosts": ["peridot"],
                    "days_updated": 1,
                    "commands_added": 8,
                    "sessions_written": 2,
                    "per_host": {"peridot": {"index": {"command_count": 8}}},
                },
                "output_rel_paths": ["qs/data/stream/bash/peridot/index.json"],
            }
        )
        self.assertTrue("[BASH-INGEST] host=peridot" in out, out)
        self.assertTrue("Output: qs/data/stream/bash/peridot/index.json" in out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatStats(self) -> None:
        """Render <=80-col TextTable including host and shell scope filters."""
        out = bash.BashCli.formatStats(
            {
                "hosts": ["peridot"],
                "host_filter": "peridot",
                "shell_filter": "Carolyn",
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
                    "command_count": 12,
                    "session_count": 3,
                    "failed_count": 1,
                    "redacted_commands": 1,
                    "day_formats": {"pbl.gz": 1, "jsonl": 1},
                    "top_verbs": [{"verb": "git", "count": 5}],
                    "top_shells": [{"shell": "peridot:Carolyn", "count": 12}],
                },
            }
        )
        self.assertTrue("host=peridot" in out and "shell=Carolyn" in out, out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatSearch(self) -> None:
        """Render empty and populated <=80-col search tables."""
        empty = bash.BashCli.formatSearch(
            {"hosts": ["peridot"], "scanned_days": 1, "matches": []}
        )
        self.assertTrue("0 matches" in empty)
        out = bash.BashCli.formatSearch(
            {
                "hosts": ["peridot"],
                "returned": 1,
                "total_matched": 1,
                "matches": [
                    {
                        "date_ymd": "2026-12-19",
                        "host": "peridot",
                        "shell": "Carolyn",
                        "primary_verb": "pytest",
                        "exit_code": 1,
                        "command": "pytest -q qs/tests",
                    }
                ],
            }
        )
        self.assertTrue("pytest" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_runCli(self) -> None:
        """Run ingest/stats/search across v1+v2 multi-host logs with 0 Gmail dirs."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = Path(tmp).resolve() / "ext_hosts"
            (ext / "peridot" / "bash" / "Carolyn").mkdir(parents=True)
            (ext / "amethyst2" / "bash").mkdir(parents=True)
            (ext / "peridot" / "bash" / "Carolyn.log").write_text(
                "# HOST: peridot USER: wmh PID: 4100 SHELL: Carolyn DATE: 20261219-100000 PWD: /src/qs\n"
                "20261219-100000\x0cB\x0c0\x0cgit status -sb\n"
                "20261219-100500\x0cB\x0c1\x0cpytest -q\n",
                encoding="utf-8",
            )
            (ext / "peridot" / "bash" / "Carolyn" / "2026-12.jsonl").write_text(
                '{"v":2,"event":"cmd","ts":1797694205.0,"iso":"2026-12-19T08:30:05-0700",'
                '"host":"peridot","shell":"Carolyn","user":"wmh","pid":4100,"rc":0,'
                '"dur_ms":90,"pwd":"/src/qs","cmd":"git diff --stat"}\n',
                encoding="utf-8",
            )
            (ext / "amethyst2" / "bash" / "Default.log").write_text(
                "# HOST: amethyst2 USER: wmh PID: 9100 SHELL: Default DATE: 20261219-100000 PWD: /srv\n"
                "20261219-100010\x0cB\x0c0\x0cuptime\n",
                encoding="utf-8",
            )
            raw_dir = paths.rawDir()
            raw_dir.mkdir(parents=True, exist_ok=True)
            (raw_dir / "host").symlink_to(ext)

            rc1, out1, err1 = self._runCmd(
                paths, ["bash", "ingest", "--tz", "America/New_York"]
            )
            self.assertEqual(rc1, 0)
            self.assertTrue("Output: qs/data/stream/bash/peridot/index.json" in out1, out1)
            self.assertTrue("[PROGRESS bash]" in err1, err1)
            self.assertFalse(paths.streamDir("bash", "operator@example.com").exists())

            rc2, out2, err2 = self._runCmd(
                paths,
                ["bash", "stats", "--host", "peridot", "--shell", "Carolyn"],
            )
            self.assertEqual(rc2, 0)
            self.assertEqual(err2, "")
            self.assertTrue("host=peridot" in out2 and "shell=Carolyn" in out2, out2)

            rc3, out3, err3 = self._runCmd(
                paths,
                [
                    "bash",
                    "search",
                    "pytest",
                    "--host",
                    "peridot",
                    "--shell",
                    "Carolyn",
                    "--failed",
                    "--json",
                ],
            )
            self.assertEqual(rc3, 0)
            self.assertEqual(err3, "")
            parsed = json.loads(out3)
            self.assertEqual(parsed["total_matched"], 1)
            self.assertEqual(parsed["matches"][0]["session_pid"], 4100)

            rc4, out4, err4 = self._runCmd(
                paths, ["bash", "ingest", "--dry-run", "--json"]
            )
            self.assertEqual(rc4, 0)
            self.assertEqual(err4, "")
            self.assertTrue(json.loads(out4)["dry_run"])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps BashCli and blocks account resolve."""
        importlib.import_module("mxy.qs.streams.bash.BashCli")
        self.assertTrue(isinstance(bash.BashCli, type))
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            with self.assertRaises(ValueError):
                bash.BashCli.resolveAccount(paths)


if __name__ == "__main__":
    unittest.main()
