#!/usr/bin/env python3
"""Unit tests for mxy.qs.cli.StreamRegistry dynamic plugin discovery."""

import importlib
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

from mxy import qs  # noqa: E402  # Paths, Stream
from mxy.qs import cli  # noqa: E402  # StreamRegistry


class TestStreamRegistry(unittest.TestCase):
    """Verify dynamic Stream discovery, fault isolation, and synthetic plugins."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths inside a resolved temporary directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _writeSyntheticPkg(base: Path, pkg_name: str, broken: bool = False) -> None:
        """Write a synthetic host Stream plugin (and optional broken sibling)."""
        pkg_dir = base / pkg_name
        good_dir = pkg_dir / "synth"
        good_dir.mkdir(parents=True, exist_ok=True)
        (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
        (good_dir / "__init__.py").write_text("", encoding="utf-8")
        (good_dir / "SynthStream.py").write_text(
            "from mxy import qs\n"
            "class SynthStream(qs.Stream):\n"
            "    '''Synthetic dynamic host plugin for registry tests.'''\n"
            "    STREAM_NAME = 'synth'\n"
            "    SCOPE_KIND = qs.Stream.SCOPE_HOST\n"
            "    def getRaw(self, **kw): return {'ok': True}\n"
            "    def splitRaw(self, **kw): return {'ok': True}\n"
            "    def cleanRaw(self, **kw): return {'ready': True}\n",
            encoding="utf-8",
        )
        (good_dir / "SynthCli.py").write_text(
            "class SynthCli:\n"
            "    '''Synthetic companion CLI.'''\n"
            "    @classmethod\n"
            "    def configureParser(cls, sub): return sub.add_parser('synth')\n"
            "    @classmethod\n"
            "    def runCli(cls, paths, args): return 0\n",
            encoding="utf-8",
        )
        if broken:
            bad_dir = pkg_dir / "broken"
            bad_dir.mkdir(parents=True, exist_ok=True)
            (bad_dir / "__init__.py").write_text("", encoding="utf-8")
            (bad_dir / "BrokenStream.py").write_text(
                "raise RuntimeError('simulated broken plugin')\n"
                "class BrokenStream:\n    pass\n",
                encoding="utf-8",
            )

    def test_discover(self) -> None:
        """Discover active built-in account and host streams without shims."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            reg = cli.StreamRegistry(paths=paths)
            found = reg.discover()
            for slug in (
                "bash",
                "emacs",
                "gchat",
                "gemini",
                "gmail",
                "hostmon",
                "journal",
            ):
                self.assertIn(slug, found, sorted(found.keys()))
            self.assertEqual(found["bash"]["scope_kind"], "host")
            self.assertEqual(found["emacs"]["scope_kind"], "host")
            self.assertEqual(found["hostmon"]["scope_kind"], "host")
            self.assertEqual(found["hostmon"]["class_name"], "HostmonStream")
            self.assertEqual(found["gmail"]["scope_kind"], "account")
            self.assertEqual(found["gchat"]["scope_kind"], "account")
            self.assertEqual(found["gemini"]["scope_kind"], "account")
            self.assertEqual(found["journal"]["scope_kind"], "account")
            self.assertEqual(found["journal"]["class_name"], "JournalStream")
            self.assertEqual(found["journal"]["cli_name"], "JournalCli")
            self.assertNotIn("base", found)
            self.assertNotIn("host", found)

    def test_discover_dynamic(self) -> None:
        """Slot in a synthetic third-party Stream + Cli plugin dynamically."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            pkg_name = "qs_dyn_plug_ok"
            self._writeSyntheticPkg(base, pkg_name, broken=False)
            sys.path.insert(0, str(base))
            try:
                importlib.invalidate_caches()
                reg = cli.StreamRegistry(
                    paths=self._makePaths(tmp), scan_packages=(pkg_name,)
                )
                found = reg.discover(refresh=True)
                self.assertEqual(list(found.keys()), ["synth"])
                self.assertEqual(found["synth"]["class_name"], "SynthStream")
                self.assertEqual(found["synth"]["cli_name"], "SynthCli")
                self.assertEqual(reg.errors(), [])
            finally:
                sys.path.remove(str(base))
                for k in [m for m in list(sys.modules) if m.startswith(pkg_name)]:
                    sys.modules.pop(k, None)

    def test_discover_fault(self) -> None:
        """Isolate broken plugin import errors without failing healthy plugins."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            pkg_name = "qs_dyn_plug_err"
            self._writeSyntheticPkg(base, pkg_name, broken=True)
            sys.path.insert(0, str(base))
            try:
                importlib.invalidate_caches()
                reg = cli.StreamRegistry(
                    paths=self._makePaths(tmp), scan_packages=(pkg_name,)
                )
                found = reg.discover(refresh=True)
                self.assertIn("synth", found)
                errs = reg.errors()
                self.assertEqual(len(errs), 1)
                self.assertTrue("BrokenStream" in errs[0]["module"], errs)
            finally:
                sys.path.remove(str(base))
                for k in [m for m in list(sys.modules) if m.startswith(pkg_name)]:
                    sys.modules.pop(k, None)

    def test_listStreams(self) -> None:
        """Filter discovered streams cleanly by host vs account scope_kind."""
        with tempfile.TemporaryDirectory() as tmp:
            reg = cli.StreamRegistry(paths=self._makePaths(tmp))
            hosts = [e["slug"] for e in reg.listStreams(scope_kind="host")]
            accts = [e["slug"] for e in reg.listStreams(scope_kind="account")]
            self.assertIn("bash", hosts)
            self.assertIn("emacs", hosts)
            self.assertIn("hostmon", hosts)
            self.assertIn("gmail", accts)
            self.assertIn("gchat", accts)
            self.assertIn("journal", accts)
            self.assertNotIn("gmail", hosts)
            self.assertNotIn("journal", hosts)

    def test_get(self) -> None:
        """Resolve canonical aliases and return None for unknown/invalid slugs."""
        with tempfile.TemporaryDirectory() as tmp:
            reg = cli.StreamRegistry(paths=self._makePaths(tmp))
            self.assertEqual(reg.get("gemini")["slug"], "gemini")
            self.assertIsNone(reg.get("nonexistent_stream"))
            self.assertIsNone(reg.get("../escape"))

    def test_require(self) -> None:
        """Return entry for registered slug and raise ValueError when absent."""
        with tempfile.TemporaryDirectory() as tmp:
            reg = cli.StreamRegistry(paths=self._makePaths(tmp))
            self.assertEqual(reg.require("bash")["class_name"], "BashStream")
            with self.assertRaises(ValueError):
                reg.require("missing_xyz")

    def test_hostCliMap(self) -> None:
        """Expose discovered host and all companion CLI handler classes."""
        with tempfile.TemporaryDirectory() as tmp:
            reg = cli.StreamRegistry(paths=self._makePaths(tmp))
            hmap = reg.hostCliMap()
            self.assertIn("bash", hmap)
            self.assertIn("emacs", hmap)
            self.assertNotIn("gmail", hmap)
            self.assertNotIn("journal", hmap)
            amap = reg.allCliMap()
            self.assertIn("gmail", amap)
            self.assertIn("gchat", amap)
            self.assertIn("journal", amap)

    def test_instantiate(self) -> None:
        """Instantiate a concrete Stream subclass bound to registry paths."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            reg = cli.StreamRegistry(paths=paths)
            inst = reg.instantiate("bash")
            self.assertIsInstance(inst, qs.Stream)
            self.assertEqual(inst.streamName(), "bash")
            self.assertIs(inst.paths, paths)

    def test_formatTable(self) -> None:
        """Render <=80-column TextTable with zero inline backticks."""
        with tempfile.TemporaryDirectory() as tmp:
            reg = cli.StreamRegistry(paths=self._makePaths(tmp))
            txt = cli.StreamRegistry.formatTable(reg.listStreams())
            self.assertTrue("[QS STREAMS]" in txt, txt[:120])
            self.assertTrue("bash" in txt, txt)
            self.assertFalse("`" in txt)
            for line in txt.splitlines():
                self.assertLessEqual(len(line), 80, line)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps StreamRegistry cleanly."""
        importlib.import_module("mxy.qs.cli.StreamRegistry")
        self.assertTrue(isinstance(cli.StreamRegistry, type))


if __name__ == "__main__":
    unittest.main()
