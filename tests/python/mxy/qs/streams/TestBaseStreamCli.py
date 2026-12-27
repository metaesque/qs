#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.BaseStreamCli."""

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

from mxy import qs  # noqa: E402  # Paths, Stream
from mxy.qs import streams  # noqa: E402  # BaseStreamCli


class _HostOnlyCli(streams.BaseStreamCli):
    """Test host-scoped CLI subclass verifying account fallback prohibition."""

    SCOPE_KIND = qs.Stream.SCOPE_HOST


class TestBaseStreamCli(unittest.TestCase):
    """Verify BaseStreamCli tables, duration, timezone, args, and account guard."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside a resolved temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    def test_emitOutput(self) -> None:
        """Emit JSON payload or plain-text formatted output cleanly."""
        buf_txt = io.StringIO()
        with contextlib.redirect_stdout(buf_txt):
            streams.BaseStreamCli.emitOutput(
                {"count": 3}, lambda p: f"count={p['count']}", as_json=False
            )
        self.assertEqual(buf_txt.getvalue().strip(), "count=3")

        buf_json = io.StringIO()
        with contextlib.redirect_stdout(buf_json):
            streams.BaseStreamCli.emitOutput(
                {"count": 3}, lambda p: "ignored", as_json=True
            )
        self.assertEqual(json.loads(buf_json.getvalue()), {"count": 3})

    def test_renderKvTable(self) -> None:
        """Render <=80-col TextTable with Output receipts and zero backticks."""
        out = streams.BaseStreamCli.renderKvTable(
            "[SAMPLE] host=peridot",
            [
                {"metric": "Sources", "value": "found=2 scan=2 skip=0"},
                {"metric": "Tier-2", "value": "days=1 events=5"},
            ],
            receipts=["qs/data/stream/sample/peridot/index.json"],
        )
        self.assertTrue("[SAMPLE] host=peridot" in out)
        self.assertTrue("Output: qs/data/stream/sample/peridot/index.json" in out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatDuration(self) -> None:
        """Format seconds, minutes, and hours compactly without negatives."""
        fmt = streams.BaseStreamCli.formatDuration
        self.assertEqual(fmt(-5.0), "0.0s")
        self.assertEqual(fmt(12.34), "12.3s")
        self.assertEqual(fmt(150.0), "2.5m (150s)")
        self.assertEqual(fmt(5400.0), "1.50h (5400s)")

    def test_resolveTz(self) -> None:
        """Validate valid IANA timezones and reject unknown zone strings."""
        ns_ok = argparse.Namespace(tz="America/New_York")
        self.assertEqual(streams.BaseStreamCli.resolveTz(ns_ok), "America/New_York")
        ns_def = argparse.Namespace(tz="")
        self.assertEqual(
            streams.BaseStreamCli.resolveTz(ns_def),
            streams.HostLayout.DEFAULT_TZ,
        )
        with self.assertRaises(ValueError):
            streams.BaseStreamCli.resolveTz(argparse.Namespace(tz="Bad/Zone"))

    def test_formatHostScope(self) -> None:
        """Render single, multi, compact count, and explicit host scope labels."""
        fmt = streams.BaseStreamCli.formatHostScope
        self.assertEqual(fmt([], ""), "hosts=none")
        self.assertEqual(fmt(["peridot"], ""), "host=peridot")
        self.assertEqual(fmt(["peridot", "spark1"], ""), "hosts=peridot,spark1")
        self.assertEqual(fmt(["a", "b", "c", "d"], ""), "hosts=4")
        self.assertEqual(fmt(["peridot", "spark1"], "spark1"), "host=spark1")

    def test_addHostIngestArgs(self) -> None:
        """Register host-scoped ingest, stats, and search flags without --account."""
        p_ing = argparse.ArgumentParser()
        streams.BaseStreamCli.addHostIngestArgs(p_ing)
        ns_ing = p_ing.parse_args(
            ["--source", "/tmp/h", "--host", "peridot", "--dry-run", "--json"]
        )
        self.assertEqual(ns_ing.sources, ["/tmp/h"])
        self.assertEqual(ns_ing.host, "peridot")
        self.assertTrue(ns_ing.dry_run and ns_ing.as_json)
        self.assertFalse(hasattr(ns_ing, "account"))

        p_st = argparse.ArgumentParser()
        streams.BaseStreamCli.addHostStatsArgs(p_st)
        ns_st = p_st.parse_args(["--host", "spark1"])
        self.assertEqual(ns_st.host, "spark1")
        self.assertFalse(hasattr(ns_st, "account"))

        p_srch = argparse.ArgumentParser()
        streams.BaseStreamCli.addHostSearchArgs(p_srch)
        ns_srch = p_srch.parse_args(["pytest", "--host", "peridot", "-n", "10", "-s"])
        self.assertEqual(ns_srch.pattern, "pytest")
        self.assertEqual(ns_srch.limit, 10)
        self.assertTrue(ns_srch.case_sensitive)

    def test_resolveAccount(self) -> None:
        """Resolve account strictly for account-scoped CLIs and block host CLIs."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            with self.assertRaises(ValueError):
                streams.BaseStreamCli.resolveAccount(paths)
            paths.accountDir("operator@example.com").mkdir(parents=True)
            self.assertEqual(
                streams.BaseStreamCli.resolveAccount(paths), "operator@example.com"
            )
            self.assertEqual(
                streams.BaseStreamCli.resolveAccount(paths, "custom"), "custom"
            )
            with self.assertRaises(ValueError):
                _HostOnlyCli.resolveAccount(paths)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps BaseStreamCli cleanly."""
        importlib.import_module("mxy.qs.streams.BaseStreamCli")
        self.assertTrue(isinstance(streams.BaseStreamCli, type))


if __name__ == "__main__":
    unittest.main()
