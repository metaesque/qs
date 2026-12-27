#!/usr/bin/env python3
"""Unit tests for mxy.qs.cli.QsCli clean 7-command router and legacy dispatch."""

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
from mxy.qs import cli  # noqa: E402  # QsCli


class TestQsCli(unittest.TestCase):
    """Verify clean 7-command top-level help and hidden legacy compatibility."""

    @staticmethod
    def _makeWorkspace(tmp: str) -> Path:
        """Create isolated projects_root with standard qs subdirectories."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return root

    def test_buildParser(self) -> None:
        """Expose strictly the 7 clean noun/verb commands in top-level help."""
        parser = cli.QsCli.buildParser()
        help_txt = parser.format_help()
        for cmd in ("get", "stream", "daily", "chat", "memory", "quota", "maint"):
            self.assertTrue(cmd in help_txt, f"Missing {cmd!r} in help")
        for legacy in ("import-downloads", "inspect-chat", "debloat", "clean-shims"):
            self.assertFalse(legacy in help_txt, f"Leaked legacy {legacy!r} in help")

    def test_normalizeArgv(self) -> None:
        """Classify clean commands, rewrite aliases, and route legacy flags."""
        norm = cli.QsCli.normalizeArgv
        self.assertEqual(norm(["stream", "list"]), ("clean", ["stream", "list"]))
        self.assertEqual(
            norm(["--projects-root", "/tmp/p", "takeout", "get", "--dry-run"]),
            ("clean", ["--projects-root", "/tmp/p", "get", "takeout", "--dry-run"]),
        )
        self.assertEqual(
            norm(["quota", "--days", "7", "--by-chat"]),
            ("clean", ["quota", "status", "--days", "7", "--by-chat"]),
        )
        self.assertEqual(
            norm(["memory", "--add", "note"]),
            ("legacy", ["memory", "--add", "note"]),
        )
        self.assertEqual(
            norm(["memory"]),
            ("clean", ["memory", "compile"]),
        )
        self.assertEqual(
            norm(["list", "--sources"]),
            ("legacy", ["list", "--sources"]),
        )

    def test_buildLegacyParser(self) -> None:
        """Preserve legacy parser compatibility for existing unit-test callers."""
        parser = cli.QsCli.buildLegacyParser()
        b_args = parser.parse_args(["bundle", "--mode", "prose", "--no-include-thoughts"])
        self.assertEqual(b_args.mode, "prose")
        self.assertFalse(b_args.include_thoughts)
        l_args = parser.parse_args(["list", "--sources", "--json"])
        self.assertTrue(l_args.sources and l_args.as_json)
        h_args = parser.parse_args(["bash", "stats"])
        self.assertEqual(h_args.subcommand, "bash")

    def test_main_clean(self) -> None:
        """Execute clean 7-command invocations end-to-end via QsCli.main."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeWorkspace(tmp)
            root_s = str(root)
            for argv, expected_key in (
                (["--projects-root", root_s, "get", "catalog", "--tier", "A", "--json"], "count"),
                (["--projects-root", root_s, "stream", "list", "--json"], "streams"),
                (["--projects-root", root_s, "daily", "--json"], "max_tier"),
                (["--projects-root", root_s, "quota", "status", "--days", "7", "--json"], "window_hours"),
                (["--projects-root", root_s, "maint", "audit-privacy", "--json"], "events_scanned"),
            ):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = cli.QsCli.main(argv)
                self.assertEqual(rc, 0, argv)
                self.assertIn(expected_key, json.loads(buf.getvalue()), argv)

    def test_main_legacy(self) -> None:
        """Execute deprecated flat commands and 'takeout get' alias cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeWorkspace(tmp)
            root_s = str(root)
            dl_dir = Path(tmp).resolve() / "Downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
            tgz = dl_dir / "takeout-20261219T140000Z-001.tgz"
            data = b'{"title":"Alias"}'
            with tarfile.open(tgz, mode="w:gz") as tf:
                ti = tarfile.TarInfo("Takeout/Keep/Note.json")
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))

            buf_tk = io.StringIO()
            with contextlib.redirect_stdout(buf_tk):
                rc_tk = cli.QsCli.main(
                    [
                        "--projects-root",
                        root_s,
                        "takeout",
                        "get",
                        "--account",
                        "operator@example.com",
                        "--downloads-dir",
                        str(dl_dir),
                        "--no-ingest",
                        "--json",
                    ]
                )
            self.assertEqual(rc_tk, 0)
            self.assertEqual(json.loads(buf_tk.getvalue())["archive_groups_found"], 1)

            buf_mem = io.StringIO()
            with contextlib.redirect_stdout(buf_mem):
                rc_mem = cli.QsCli.main(
                    [
                        "--projects-root",
                        root_s,
                        "memory",
                        "--add",
                        "Legacy memory flag check",
                        "--slug",
                        "leg_mem",
                    ]
                )
            self.assertEqual(rc_mem, 0)
            self.assertTrue("memories.jsonl" in buf_mem.getvalue())

            buf_mig = io.StringIO()
            with contextlib.redirect_stdout(buf_mig):
                rc_mig = cli.QsCli.main(
                    ["--projects-root", root_s, "migrate-paths", "--dry-run", "--json"]
                )
            self.assertEqual(rc_mig, 0)
            self.assertTrue(json.loads(buf_mig.getvalue())["dry_run"])

    def test_main_help(self) -> None:
        """Return 0 and print clean 7-command help when invoked with no args."""
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli.QsCli.main([])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertTrue("daily" in out and "maint" in out, out[:160])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps QsCli cleanly."""
        importlib.import_module("mxy.qs.cli.QsCli")
        self.assertTrue(isinstance(cli.QsCli, type))


if __name__ == "__main__":
    unittest.main()
