"""Unit tests for mxy.qs.takeout.myactivity.MyActivityCli."""

import argparse
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from mxy import qs  # Paths
from mxy.qs.takeout import myactivity  # MyActivityCli


class TestMyActivityCli(unittest.TestCase):
    """Single-SUT tests for MyActivityCli."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace with one seeded Takeout snapshot."""
        base = Path(tmp).resolve()
        root = (base / "projects").resolve()
        cas_root = (base / "cas_root").resolve()
        cas_root.mkdir(parents=True, exist_ok=True)
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, archiveRoot=cas_root, environ={})
        s_dir = paths.takeoutDir("u@e.com", "20261223-100000") / "My Activity" / "YouTube"
        s_dir.mkdir(parents=True)
        (s_dir / "MyActivity.json").write_text(
            json.dumps([{
                "header": "YouTube",
                "title": "Watched Rocket Test",
                "time": "2026-12-20T18:00:00.250Z",
                "details": [{"url": "https://www.youtube.com/watch?v=r1"}],
                "products": ["YouTube"],
            }]),
            encoding="utf-8",
        )
        return paths

    @staticmethod
    def _run(paths: qs.Paths, argv: list) -> tuple[int, str]:
        """Parse argv through MyActivityCli and capture stdout."""
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="cmd")
        myactivity.MyActivityCli.configureParser(sub)
        ns = parser.parse_args(argv)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = myactivity.MyActivityCli.runCli(paths, ns)
        return rc, buf.getvalue()

    def test_configureParser(self) -> None:
        """Verify configureParser registers gactivity subcommands cleanly."""
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="cmd")
        myactivity.MyActivityCli.configureParser(sub)
        ns = parser.parse_args(["gactivity", "ingest", "--dry-run", "--json"])
        self.assertEqual(ns.gactivity_cmd, "ingest")
        self.assertTrue(ns.dry_run)
        self.assertTrue(ns.json)

    def test_runCli_ingest(self) -> None:
        """Verify ingest, stats, products, search, and reconstruct CLI flows."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            rc, out = self._run(paths, ["gactivity", "ingest", "--json"])
            self.assertEqual(rc, 0)
            data = json.loads(out)
            self.assertEqual(data["tier2"]["total_events"], 1)

            rc_st, out_st = self._run(paths, ["gactivity", "stats"])
            self.assertEqual(rc_st, 0)
            self.assertTrue("[MY ACTIVITY STATS]" in out_st)

            rc_pr, out_pr = self._run(paths, ["gactivity", "products", "--json"])
            self.assertEqual(rc_pr, 0)
            pr_data = json.loads(out_pr)
            self.assertEqual(pr_data["products"][0]["slug"], "youtube")

            rc_sr, out_sr = self._run(paths, ["gactivity", "search", "Rocket"])
            self.assertEqual(rc_sr, 0)
            self.assertTrue("Rocket Test" in out_sr)

            rc_rc, out_rc = self._run(paths, ["gactivity", "reconstruct", "--verify-only", "--json"])
            self.assertEqual(rc_rc, 0)
            rc_data = json.loads(out_rc)
            self.assertTrue(rc_data["parity_ok"])
            self.assertEqual(rc_data["emitted_count"], 1)

    def test_runCli_missing(self) -> None:
        """Verify bare gactivity invocation without subcommand returns exit 2."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            rc, out = self._run(paths, ["gactivity"])
            self.assertEqual(rc, 2)
            self.assertTrue("Specify a gactivity subcommand" in out)

    def test_formatIngest(self) -> None:
        """Verify formatters stay strictly within <=80 columns per line."""
        txt = myactivity.MyActivityCli.formatIngest({
            "account": "u@e.com",
            "raw": {"products_compacted": 2, "total_cells": 5, "novel_cells": 5, "deleted_monoliths": 2, "sidecars_archived": 1},
            "tier2": {"total_events": 4, "twins_collapsed": 1, "json_upgrades": 1, "days_updated": 1, "written_paths": []},
        })
        self.assertTrue(all(len(line) <= 80 for line in txt.splitlines()))


if __name__ == "__main__":
    unittest.main()
