#!/usr/bin/env python3
"""Unit tests for mxy.qs.cli.MaintCmd (qs maint and qs get)."""

import argparse
import contextlib
import importlib
import io
import json
from pathlib import Path
import sys
import tarfile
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
from mxy.qs import cli  # noqa: E402  # MaintCmd


class TestMaintCmd(unittest.TestCase):
    """Verify qs maint and qs get subcommand parsing, routing, and execution."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths and local CAS root in a temp directory."""
        base = Path(tmp).resolve()
        root = base / "projects"
        cas = base / "cas"
        cas.mkdir(parents=True, exist_ok=True)
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(
            projectsRoot=root,
            archiveRoot=cas,
            environ={"HOME": str(base / "home")},
        )

    def test_configMaint(self) -> None:
        """Register all 10 qs maint subcommands cleanly."""
        parser = argparse.ArgumentParser()
        cli.MaintCmd.configMaint(parser.add_subparsers(dest="cmd"))
        for argv, expected in (
            (["maint", "pb", "verify"], "pb"),
            (["maint", "migrate-paths", "--dry-run"], "migrate-paths"),
            (["maint", "migrate-tier1", "--dry-run"], "migrate-tier1"),
            (["maint", "sync-audit"], "sync-audit"),
            (["maint", "clean-shims", "--dry-run"], "clean-shims"),
            (["maint", "export-queue", "--preflight"], "export-queue"),
            (["maint", "sprint-pack", "--last", "2"], "sprint-pack"),
            (["maint", "sprint-audit"], "sprint-audit"),
            (["maint", "reconstruct-takeout", "--snapshot", "latest"], "reconstruct-takeout"),
            (["maint", "audit-privacy", "--json"], "audit-privacy"),
        ):
            ns = parser.parse_args(argv)
            self.assertEqual(ns.maint_action, expected, argv)

    def test_configGet(self) -> None:
        """Parse qs get targets and -V / -V 2 / --verbosity forms cleanly."""
        parser = argparse.ArgumentParser()
        cli.MaintCmd.configGet(parser.add_subparsers(dest="cmd"))

        ns1 = parser.parse_args(["get", "gchat", "-V"])
        self.assertEqual(ns1.targets, ["gchat"])
        self.assertEqual(ns1.verbosity, 1)

        ns2 = parser.parse_args(["get", "-V", "2", "gmail"])
        self.assertEqual(ns2.targets, ["gmail"])
        self.assertEqual(ns2.verbosity, 2)

        ns3 = parser.parse_args(["get", "-V", "gchat"])
        self.assertEqual(ns3.verbosity, 1)
        self.assertEqual(getattr(ns3, "_extra_targets", []), ["gchat"])

    def test_runMigratePaths(self) -> None:
        """Run qs maint migrate-paths --dry-run --json without mutating disk."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            parser = argparse.ArgumentParser()
            cli.MaintCmd.configMaint(parser.add_subparsers(dest="cmd"))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.MaintCmd.runMigratePaths(
                    paths, parser.parse_args(["maint", "migrate-paths", "--dry-run", "--json"])
                )
            self.assertEqual(rc, 0)
            self.assertIn("dry_run", json.loads(buf.getvalue()))

    def test_runMaint(self) -> None:
        """Dispatch audit-privacy and reject unknown maint actions."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            parser = argparse.ArgumentParser()
            cli.MaintCmd.configMaint(parser.add_subparsers(dest="cmd"))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.MaintCmd.runMaint(
                    paths, parser.parse_args(["maint", "audit-privacy", "--json"])
                )
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(buf.getvalue())["events_scanned"], 0)
            with self.assertRaises(ValueError):
                cli.MaintCmd.runMaint(paths, argparse.Namespace(maint_action="bogus"))

    def test_runGet_guide(self) -> None:
        """Render concise and verbose acquisition checklists via qs get."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            parser = argparse.ArgumentParser()
            cli.MaintCmd.configGet(parser.add_subparsers(dest="cmd"))

            buf_ov = io.StringIO()
            with contextlib.redirect_stdout(buf_ov):
                rc_ov = cli.MaintCmd.runGet(paths, parser.parse_args(["get"]))
            self.assertEqual(rc_ov, 0)
            self.assertTrue("qs get takeout" in buf_ov.getvalue())

            buf_v = io.StringIO()
            with contextlib.redirect_stdout(buf_v):
                rc_v = cli.MaintCmd.runGet(
                    paths,
                    parser.parse_args(
                        ["get", "-V", "gchat", "--account", "operator@example.com"]
                    ),
                )
            self.assertEqual(rc_v, 0)
            out = buf_v.getvalue()
            self.assertTrue("Google Chat" in out, out[:160])
            self.assertTrue("data-id=hangouts_chat" in out, out[:160])

    def test_runGet_catalog(self) -> None:
        """Render 60-service catalog and tier-filtered JSON via qs get catalog."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            parser = argparse.ArgumentParser()
            cli.MaintCmd.configGet(parser.add_subparsers(dest="cmd"))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.MaintCmd.runGet(
                    paths, parser.parse_args(["get", "catalog", "--tier", "A", "--json"])
                )
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(buf.getvalue())["count"], 7)

    def test_runGet_takeout(self) -> None:
        """Route qs get takeout to TakeoutExtractor and unpack Downloads."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            dl_dir = Path(tmp).resolve() / "Downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
            tgz = dl_dir / "takeout-20261219T120000Z-001.tgz"
            data = b'{"title":"Note"}'
            with tarfile.open(tgz, mode="w:gz") as tf:
                ti = tarfile.TarInfo("Takeout/Keep/Note.json")
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))

            parser = argparse.ArgumentParser()
            cli.MaintCmd.configGet(parser.add_subparsers(dest="cmd"))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.MaintCmd.runGet(
                    paths,
                    parser.parse_args(
                        [
                            "get",
                            "takeout",
                            "--account",
                            "operator@example.com",
                            "--downloads-dir",
                            str(dl_dir),
                            "--no-ingest",
                            "--json",
                        ]
                    ),
                )
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["archive_groups_found"], 1)
            self.assertEqual(payload["services"][0]["stream"], "keep")

    def test_runGet_chrome(self) -> None:
        """Invoke 'qchrome history all' on qs get chrome --run via injectable seams."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            parser = argparse.ArgumentParser()
            cli.MaintCmd.configGet(parser.add_subparsers(dest="cmd"))

            seen_cmds: list = []

            def _fakeRun(cmd: list, **_kw: object) -> argparse.Namespace:
                seen_cmds.append(list(cmd))
                return argparse.Namespace(returncode=0)

            buf_ok = io.StringIO()
            with contextlib.redirect_stdout(buf_ok):
                rc_ok = cli.MaintCmd.runGet(
                    paths,
                    parser.parse_args(["get", "chrome", "--run", "--json"]),
                    which_fn=lambda name: "/usr/local/bin/qchrome" if name == "qchrome" else None,
                    runner_fn=_fakeRun,
                )
            self.assertEqual(rc_ok, 0)
            self.assertEqual(seen_cmds, [["/usr/local/bin/qchrome", "history", "all"]])
            p_ok = json.loads(buf_ok.getvalue())
            self.assertTrue(p_ok["qchrome"]["invoked"])
            self.assertTrue("qchrome history all" in p_ok["guide"])

            buf_dry = io.StringIO()
            with contextlib.redirect_stdout(buf_dry):
                rc_dry = cli.MaintCmd.runGet(
                    paths,
                    parser.parse_args(["get", "chrome", "--run", "--dry-run", "--json"]),
                    which_fn=lambda _n: "/usr/local/bin/qchrome",
                    runner_fn=_fakeRun,
                )
            self.assertEqual(rc_dry, 0)
            self.assertFalse(json.loads(buf_dry.getvalue())["qchrome"]["invoked"])

            buf_miss = io.StringIO()
            with contextlib.redirect_stdout(buf_miss):
                rc_miss = cli.MaintCmd.runGet(
                    paths,
                    parser.parse_args(["get", "chrome", "--run", "--json"]),
                    which_fn=lambda _n: None,
                    runner_fn=_fakeRun,
                )
            self.assertEqual(rc_miss, 1)
            self.assertFalse(json.loads(buf_miss.getvalue())["qchrome"]["available"])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps MaintCmd cleanly."""
        importlib.import_module("mxy.qs.cli.MaintCmd")
        self.assertTrue(isinstance(cli.MaintCmd, type))


if __name__ == "__main__":
    unittest.main()
