#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.TakeoutCatalog."""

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

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import takeout  # noqa: E402  # TakeoutCatalog


class TestTakeoutCatalog(unittest.TestCase):
    """Verify 60-service Google Takeout catalog, data-id mappings, and tiers."""

    def test_allServices(self) -> None:
        """Contain exactly 60 unique Google Takeout services across tiers A..F."""
        svcs = takeout.TakeoutCatalog.allServices()
        self.assertEqual(len(svcs), 60)
        ids = [s["data_id"] for s in svcs]
        names = [s["name"] for s in svcs]
        self.assertEqual(len(set(ids)), 60)
        self.assertEqual(len(set(names)), 60)

    def test_byDataId(self) -> None:
        """Verify exact data-id to service and stream mappings."""
        cat = takeout.TakeoutCatalog
        expected = {
            "hangouts_chat": ("Google Chat", "gchat"),
            "gmail": ("Mail", "gmail"),
            "fitbit": ("Google Health", "health"),
            "my_activity": ("My Activity", "gactivity"),
            "location_history": ("Timeline", "location"),
            "corto": ("Gemini in Workspace", "gemini_workspace"),
            "gemini": ("Gemini", "gemini"),
            "youtube": ("YouTube and YouTube Music", "youtube"),
            "chrome": ("Chrome", "chrome"),
            "photos": ("Google Photos", "photos"),
            "drive": ("Drive", "drive"),
            "keep": ("Keep", "keep"),
            "voice": ("Voice", "phone"),
            "fi": ("Google Fi Wireless", "phone"),
            "bond": ("Google Finance", "finance"),
        }
        for did, (exp_name, exp_stream) in expected.items():
            row = cat.byDataId(did)
            self.assertIsNotNone(row, did)
            assert row is not None
            self.assertEqual(row["name"], exp_name, did)
            self.assertEqual(row["stream"], exp_stream, did)
        self.assertIsNone(cat.byDataId("nonexistent_service"))

    def test_byFolder(self) -> None:
        """Match primary and alternate Takeout folder names case-insensitively."""
        cat = takeout.TakeoutCatalog
        self.assertEqual(cat.byFolder("Google Chat")["data_id"], "hangouts_chat")
        self.assertEqual(cat.byFolder("Location History")["data_id"], "location_history")
        self.assertEqual(cat.byFolder("Timeline")["data_id"], "location_history")
        self.assertEqual(cat.byFolder("Fitbit")["data_id"], "fitbit")
        self.assertIsNone(cat.byFolder("Unknown Folder"))

    def test_byStream(self) -> None:
        """Map canonical stream slugs and legacy aliases to Takeout services."""
        cat = takeout.TakeoutCatalog
        gem_ids = [s["data_id"] for s in cat.byStream(qs.Paths.STREAM_GEMINI)]
        self.assertEqual(gem_ids, ["my_activity", "gemini"])
        leg_ids = [s["data_id"] for s in cat.byStream(qs.Paths.LEGACY_STREAM_GEMINI)]
        self.assertEqual(leg_ids, ["my_activity", "gemini"])
        phone_ids = sorted(s["data_id"] for s in cat.byStream("phone"))
        self.assertEqual(phone_ids, ["fi", "voice"])
        self.assertEqual([s["data_id"] for s in cat.byStream("health")], ["fitbit"])
        self.assertEqual([s["data_id"] for s in cat.byStream("fit")], ["fitbit"])

    def test_byTier(self) -> None:
        """Verify exact WMH priority tier counts (7+15+4+5+12+17=60)."""
        cat = takeout.TakeoutCatalog
        counts = {t: len(cat.byTier(t)) for t in ("A", "B", "C", "D", "E", "F")}
        self.assertEqual(
            counts, {"A": 7, "B": 15, "C": 4, "D": 5, "E": 12, "F": 17}
        )
        self.assertEqual(len(cat.activeServices()), 26)
        with self.assertRaises(ValueError):
            cat.byTier("Z")

    def test_resolve(self) -> None:
        """Resolve tokens across data-id, stream slug, alias, and folder name."""
        cat = takeout.TakeoutCatalog
        self.assertEqual(cat.resolve("hangouts_chat")[0]["stream"], "gchat")
        self.assertEqual(cat.resolve("gchat")[0]["data_id"], "hangouts_chat")
        self.assertEqual(cat.resolve("Mail")[0]["data_id"], "gmail")
        self.assertEqual(cat.resolve("fitbit")[0]["stream"], "health")
        self.assertEqual(cat.resolve("health")[0]["data_id"], "fitbit")
        self.assertEqual(cat.resolve("fit")[0]["stream"], "health")
        self.assertEqual(cat.resolve("missing_xyz"), [])

    def test_formatTable(self) -> None:
        """Render <=80-column TextTable with zero inline backticks."""
        out = takeout.TakeoutCatalog.formatTable(
            takeout.TakeoutCatalog.byTier("A")
        )
        self.assertTrue("Access Log Activity" in out, out[:120])
        self.assertTrue("location_history" in out, out[:120])
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps TakeoutCatalog cleanly."""
        importlib.import_module("mxy.qs.takeout.TakeoutCatalog")
        self.assertTrue(isinstance(takeout.TakeoutCatalog, type))


if __name__ == "__main__":
    unittest.main()
