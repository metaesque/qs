#!/usr/bin/env python3
"""Unit tests for mxy.qs.diary.DiaryStore."""

import datetime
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

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import daily, diary  # noqa: E402  # DayTimelineLoader

importlib.import_module("mxy.qs.diary.DiaryStore")
_DiaryStore = getattr(diary.DiaryStore, "DiaryStore", diary.DiaryStore)


class TestDiaryStore(unittest.TestCase):
    """Verify deterministic diary IDs, SENSITIVE persistence, and Tier-2 gating."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside a resolved temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={"HOME": str(Path(tmp).resolve() / "home")})

    @staticmethod
    def _fixedClock() -> datetime.datetime:
        """Return fixed UTC timestamp for deterministic test assertions."""
        return datetime.datetime(2027, 1, 1, 18, 30, 0, tzinfo=datetime.timezone.utc)

    def test_mintSessionId(self) -> None:
        """Mint deterministic diary-YYYYMMDD-<hex8> identifiers."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            st = _DiaryStore(paths=paths, clock_fn=self._fixedClock)
            id1 = st.mintSessionId("seed-alpha")
            id2 = st.mintSessionId("seed-alpha")
            self.assertEqual(id1, id2)
            self.assertTrue(id1.startswith("diary-20270101-"), id1)
            self.assertEqual(len(id1), len("diary-20270101-12345678"))
            with self.assertRaises(ValueError):
                st.sessionPath("../escape")

    def test_appendTurn(self) -> None:
        """Persist SENSITIVE session JSON and Tier-2 ledger hidden from family."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            paths = self._makePaths(tmp)
            local_qs = base / "local_qs"
            st = _DiaryStore(
                paths=paths, local_qs_dir=local_qs, clock_fn=self._fixedClock
            )
            sid = st.mintSessionId("evening")
            res = st.appendTurn(
                sid,
                "[X] Candid evening note",
                "Grounded reply.",
                reasoning="Internal reasoning trace",
                persona="supportive",
                facets=["hedonia_reflective"],
            )
            self.assertEqual(res["privacy_tier"], "sensitive")
            self.assertIn("hedonia_reflective", res["facets"])
            self.assertIn("hedonia_explicit", res["facets"])
            loaded = st.loadSession(sid)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded["privacy_tier"], "sensitive")
            self.assertEqual(len(loaded["turns"]), 1)
            self.assertEqual(len(st.listSessions()), 1)

            loader = daily.DayTimelineLoader(paths=paths)
            fam = loader.loadDay("2027-01-01", audience="family")
            self.assertEqual(fam["visible_count"], 0)
            root_day = loader.loadDay("2027-01-01", audience="root")
            self.assertEqual(root_day["visible_count"], 1)
            self.assertEqual(root_day["events"][0]["privacy_tier"], "sensitive")


if __name__ == "__main__":
    unittest.main()
