#!/usr/bin/env python3
"""Unit tests for mxy.qs.cli.MemoryQuotaCmd."""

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
from mxy.qs import cli  # noqa: E402  # MemoryQuotaCmd


class TestMemoryQuotaCmd(unittest.TestCase):
    """Verify qs memory and qs quota noun/verb command parsing and execution."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths inside a resolved temporary directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    def test_configMemory(self) -> None:
        """Register qs memory query, add, compile, harvest, and story-weaver."""
        parser = argparse.ArgumentParser()
        cli.MemoryQuotaCmd.configMemory(parser.add_subparsers(dest="cmd"))
        for argv, expected in (
            (["memory", "query", "kodiak", "--json"], "query"),
            (["memory", "add", "No coffee", "--slug", "no_coffee"], "add"),
            (["memory", "compile", "--json"], "compile"),
            (["memory", "harvest"], "harvest"),
            (["memory", "story-weaver"], "story-weaver"),
        ):
            ns = parser.parse_args(argv)
            self.assertEqual(ns.memory_action, expected, argv)

    def test_configQuota(self) -> None:
        """Register qs quota status and calibrate with full reporter flags."""
        parser = argparse.ArgumentParser()
        cli.MemoryQuotaCmd.configQuota(parser.add_subparsers(dest="cmd"))
        ns_st = parser.parse_args(["quota", "status", "--days", "7", "--json"])
        self.assertEqual(ns_st.quota_action, "status")
        self.assertEqual(ns_st.days, 7)
        ns_cal = parser.parse_args(["quota", "calibrate"])
        self.assertEqual(ns_cal.quota_action, "calibrate")

    def test_runMemory_add(self) -> None:
        """Upsert a memory via qs memory add and query it back via query."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            parser = argparse.ArgumentParser()
            cli.MemoryQuotaCmd.configMemory(parser.add_subparsers(dest="cmd"))

            buf_add = io.StringIO()
            with contextlib.redirect_stdout(buf_add):
                rc_add = cli.MemoryQuotaCmd.runMemory(
                    paths,
                    parser.parse_args(
                        [
                            "memory",
                            "add",
                            "Prefers Kodiak canvas tent on road trips.",
                            "--slug",
                            "kodiak_pref",
                            "--privacy-tier",
                            "public",
                        ]
                    ),
                )
            self.assertEqual(rc_add, 0)
            self.assertTrue("memories.jsonl" in buf_add.getvalue())

            buf_q = io.StringIO()
            with contextlib.redirect_stdout(buf_q):
                rc_q = cli.MemoryQuotaCmd.runMemory(
                    paths,
                    parser.parse_args(["memory", "query", "Kodiak", "--json"]),
                )
            self.assertEqual(rc_q, 0)
            self.assertEqual(json.loads(buf_q.getvalue())["count"], 1)

    def test_runMemory_compile(self) -> None:
        """Compile MEMORY.md and STORIES_INDEX.md via qs memory compile."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            parser = argparse.ArgumentParser()
            cli.MemoryQuotaCmd.configMemory(parser.add_subparsers(dest="cmd"))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.MemoryQuotaCmd.runMemory(
                    paths, parser.parse_args(["memory", "compile"])
                )
            self.assertEqual(rc, 0)
            self.assertTrue(paths.memoryMdPath().is_file())
            self.assertTrue(paths.storiesMdPath().is_file())

    def test_runQuota_status(self) -> None:
        """Execute qs quota status --json cleanly on an empty workspace."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            parser = argparse.ArgumentParser()
            cli.MemoryQuotaCmd.configQuota(parser.add_subparsers(dest="cmd"))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.MemoryQuotaCmd.runQuota(
                    paths, parser.parse_args(["quota", "status", "--days", "7", "--json"])
                )
            self.assertEqual(rc, 0)
            self.assertIn("window_hours", json.loads(buf.getvalue()))
            with self.assertRaises(ValueError):
                cli.MemoryQuotaCmd.runQuota(
                    paths, argparse.Namespace(quota_action="bogus")
                )

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps MemoryQuotaCmd cleanly."""
        importlib.import_module("mxy.qs.cli.MemoryQuotaCmd")
        self.assertTrue(isinstance(cli.MemoryQuotaCmd, type))


if __name__ == "__main__":
    unittest.main()
