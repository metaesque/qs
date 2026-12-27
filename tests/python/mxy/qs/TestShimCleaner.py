#!/usr/bin/env python3
"""Unit tests for mxy.qs.ShimCleaner."""

import argparse
import ast
import contextlib
import inspect
import io
import json
from pathlib import Path
import sys
import tempfile
from typing import Any
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[4]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths, ShimCleaner


class TestShimCleaner(unittest.TestCase):
    """Verify external-boundary protection and idempotent shim/.bak purging."""

    @staticmethod
    def _makeWorkspace(tmp_dir: str) -> Any:
        """Create an isolated temporary projects root with qs and sibling dirs."""
        root = Path(tmp_dir).resolve() / "projects"
        for sub in ("bin", "data", "docs", "lib/python/mxy/qs/takeout/gemini", "tests/python/mxy/qs/takeout/gemini"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        (root / "tasks" / "lib" / "python" / "mxy" / "tasks").mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    def test_isShimFile(self) -> None:
        """Identify short compatibility shims while skipping real modules."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            shim_p = base / "OldShim.py"
            shim_p.write_text(
                '"""Backward-compatible subclass shim."""\nclass OldShim: pass\n',
                encoding="utf-8",
            )
            real_p = base / "RealClass.py"
            real_p.write_text("\n".join(f"x_{i} = {i}" for i in range(40)), encoding="utf-8")
            init_p = base / "__init__.py"
            init_p.write_text('"""Backward-compatible init."""\n', encoding="utf-8")
            self.assertTrue(qs.ShimCleaner.isShimFile(shim_p))
            self.assertFalse(qs.ShimCleaner.isShimFile(real_p))
            self.assertFalse(qs.ShimCleaner.isShimFile(init_p))

    def test_scanExternalImports(self) -> None:
        """Detect external mxy.qs imports across sibling projects ignoring .bak."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makeWorkspace(tmp)
            todo_mod = paths.projects_root / "tasks" / "lib" / "python" / "mxy" / "tasks" / "Bridge.py"
            todo_mod.write_text(
                "from mxy.qs.takeout.gemini.Chat import Chat\n"
                "from mxy.qs.takeout.gemini import CustomKeep\n",
                encoding="utf-8",
            )
            bak_mod = paths.projects_root / "tasks" / "lib" / "python" / "mxy" / "tasks" / "Old.py.bak"
            bak_mod.write_text("from mxy.qs.takeout.gemini.IgnoredShim import IgnoredShim\n", encoding="utf-8")
            refs = qs.ShimCleaner.scanExternalImports(paths.projects_root)
            self.assertTrue("mxy.qs.takeout.gemini.Chat" in refs)
            self.assertTrue("mxy.qs.takeout.gemini.CustomKeep" in refs)
            self.assertFalse("mxy.qs.takeout.gemini.IgnoredShim" in refs)

    def test_findTargets(self) -> None:
        """Protect allowlisted and external shims while flagging unreferenced ones."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makeWorkspace(tmp)
            gem_lib = paths.projects_root / "qs" / "lib" / "python" / "mxy" / "qs" / "takeout" / "gemini"
            gem_tst = paths.projects_root / "qs" / "tests" / "python" / "mxy" / "qs" / "takeout" / "gemini"
            (gem_lib / "Chat.py").write_text('"""Backward-compatible shim."""\n', encoding="utf-8")
            (gem_lib / "DeadShim.py").write_text('"""Backward-compatible shim."""\n', encoding="utf-8")
            (gem_tst / "TestDeadShim.py").write_text('"""Shim test."""\n', encoding="utf-8")
            (gem_lib / "DeadShim.py.bak").write_text("backup\n", encoding="utf-8")
            (paths.projects_root / "qs" / "data" / "keep.bak").write_text("data\n", encoding="utf-8")

            plan = qs.ShimCleaner.findTargets(paths)
            self.assertEqual(plan["kept_shims"], ["qs/lib/python/mxy/qs/takeout/gemini/Chat.py"])
            self.assertEqual(plan["purge_shims"], ["qs/lib/python/mxy/qs/takeout/gemini/DeadShim.py"])
            self.assertEqual(plan["purge_tests"], ["qs/tests/python/mxy/qs/takeout/gemini/TestDeadShim.py"])
            self.assertEqual(plan["purge_baks"], ["qs/lib/python/mxy/qs/takeout/gemini/DeadShim.py.bak"])

    def test_clean_dryrun(self) -> None:
        """Leave disk untouched when apply is False."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makeWorkspace(tmp)
            dead = paths.projects_root / "qs" / "lib" / "python" / "mxy" / "qs" / "takeout" / "gemini" / "DeadShim.py"
            dead.write_text('"""Backward-compatible shim."""\n', encoding="utf-8")
            res = qs.ShimCleaner.clean(paths, apply=False)
            self.assertTrue(res["dry_run"] and not res["applied"])
            self.assertEqual(res["removed_count"], 0)
            self.assertTrue(dead.is_file())

    def test_clean_apply(self) -> None:
        """Purge unreferenced shims, tests, and .bak files idempotently."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makeWorkspace(tmp)
            gem_lib = paths.projects_root / "qs" / "lib" / "python" / "mxy" / "qs" / "takeout" / "gemini"
            gem_tst = paths.projects_root / "qs" / "tests" / "python" / "mxy" / "qs" / "takeout" / "gemini"
            kept = gem_lib / "Chat.py"
            dead = gem_lib / "UnusedShim.py"
            dead_t = gem_tst / "TestUnusedShim.py"
            bak = gem_lib / "UnusedShim.py.bak"
            for f_p in (kept, dead, dead_t, bak):
                f_p.write_text('"""Backward-compatible shim."""\n', encoding="utf-8")
            first = qs.ShimCleaner.clean(paths, apply=True)
            self.assertTrue(first["applied"])
            self.assertEqual(first["removed_count"], 3)
            self.assertTrue(kept.is_file())
            self.assertFalse(dead.exists() or dead_t.exists() or bak.exists())
            second = qs.ShimCleaner.clean(paths, apply=True)
            self.assertEqual(second["removed_count"], 0)

    def test_runCli(self) -> None:
        """Verify clean-shims parser, JSON output, and AST granularity bounds."""
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="subcommand")
        qs.ShimCleaner.configureParser(sub)
        args = parser.parse_args(["clean-shims", "--dry-run", "--json"])
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makeWorkspace(tmp)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = qs.ShimCleaner.runCli(paths, args)
            self.assertEqual(rc, 0)
            doc = json.loads(buf.getvalue())
            self.assertTrue(doc["dry_run"])
        src = Path(inspect.getsourcefile(qs.ShimCleaner) or "").read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 65, node.name)


if __name__ == "__main__":
    unittest.main()
