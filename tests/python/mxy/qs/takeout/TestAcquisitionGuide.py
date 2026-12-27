#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.AcquisitionGuide."""

import importlib
from pathlib import Path
import sys
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import takeout  # noqa: E402  # AcquisitionGuide


class TestAcquisitionGuide(unittest.TestCase):
    """Verify concise and detailed (-V) acquisition checklists for qs get."""

    def test_renderOverview(self) -> None:
        """Render overview with tier summary and active table when verbose."""
        brief = takeout.AcquisitionGuide.renderOverview(verbosity=0)
        self.assertTrue("qs get takeout" in brief, brief[:120])
        self.assertTrue("Tier A" in brief, brief[:120])
        self.assertFalse("`" in brief)

        detailed = takeout.AcquisitionGuide.renderOverview(verbosity=1)
        self.assertTrue("[ACTIVE TAKEOUT SERVICES]" in detailed, detailed[:120])
        self.assertGreater(len(detailed), len(brief))

    def test_renderGuide_takeout(self) -> None:
        """Render Takeout steps with /u/N, Deselect all, .tgz, 50 GB, and -V."""
        brief = takeout.AcquisitionGuide.renderGuide(
            ["gchat", "gmail"], verbosity=0, account="operator@example.com"
        )
        for needle in (
            "takeout.google.com",
            "/u/N",
            "Deselect all",
            "Google Chat",
            "Mail",
            "Export once",
            ".tgz",
            "50 GB",
            "qs get takeout --account operator@example.com",
        ):
            self.assertTrue(needle in brief, f"Missing {needle!r}")
        self.assertFalse("`" in brief)

        verbose = takeout.AcquisitionGuide.renderGuide(
            ["gchat", "health"], verbosity=1, account="operator@example.com"
        )
        self.assertTrue("data-id=hangouts_chat" in verbose, verbose[:160])
        self.assertTrue("data-id=fitbit" in verbose, verbose[:160])
        self.assertTrue("maps to stream health" in verbose, verbose[:200])
        self.assertTrue("Detailed Notes:" in verbose, verbose[:160])
        self.assertTrue("qs stream build" in verbose, verbose[:160])

    def test_renderGuide_host(self) -> None:
        """Render local host collector guides (bash, emacs, chrome, vlc)."""
        out = takeout.AcquisitionGuide.renderGuide(
            ["bash", "emacs", "chrome", "vlc"], verbosity=1
        )
        for needle in (
            "qs/lib/bash/metaqs.sh",
            "qs/lib/emacs/metaqs.el",
            "qchrome history all",
            "qs/data/raw/chrome/<profile>/log-<YYYYMMDD>T<HHMMSS>Z.txt",
            "qs/data/raw/vlc",
            "qs stream build bash",
            "qs stream build chrome",
            "qs stream build vlc",
        ):
            self.assertTrue(needle in out, f"Missing {needle!r}")

        with self.assertRaises(ValueError):
            takeout.AcquisitionGuide.renderGuide(["no_such_stream_xyz"])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps AcquisitionGuide cleanly."""
        importlib.import_module("mxy.qs.takeout.AcquisitionGuide")
        self.assertTrue(isinstance(takeout.AcquisitionGuide, type))


if __name__ == "__main__":
    unittest.main()
