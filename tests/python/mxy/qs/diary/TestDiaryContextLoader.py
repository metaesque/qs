#!/usr/bin/env python3
"""Unit tests for mxy.qs.diary.DiaryContextLoader."""

import importlib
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
from mxy.qs import diary  # noqa: E402  # DiaryContextLoader


class TestDiaryContextLoader(unittest.TestCase):
    """Verify local-overlay persona loading and longitudinal context trimming."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside a resolved temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    def test_localQsDir(self) -> None:
        """Prefer METAXY_ROOT/local/qs and fall back to qs/data/local."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            paths = self._makePaths(tmp)
            ldr_def = diary.DiaryContextLoader(paths=paths, environ={})
            self.assertEqual(ldr_def.localQsDir(), (paths.dataDir() / "local").resolve())

            mxy_root = base / "metaxy_root"
            ldr_mxy = diary.DiaryContextLoader(
                paths=paths, environ={"METAXY_ROOT": str(mxy_root)}
            )
            self.assertEqual(
                ldr_mxy.localQsDir(), (mxy_root / "local" / "qs").resolve()
            )

    def test_loadPersona(self) -> None:
        """Load built-in personas, custom overlay overrides, and reject unknown."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            paths = self._makePaths(tmp)
            local_dir = base / "local_qs"
            p_dir = local_dir / "diary" / "personas"
            p_dir.mkdir(parents=True, exist_ok=True)
            (p_dir / "mentor.md").write_text(
                "Act as a direct strategic mentor.", encoding="utf-8"
            )
            (p_dir / "coach.md").write_text(
                "Custom local coaching prompt.", encoding="utf-8"
            )
            ldr = diary.DiaryContextLoader(paths=paths, local_qs_dir=local_dir)
            self.assertIn("mentor", ldr.listPersonas())
            self.assertIn("supportive", ldr.listPersonas())
            self.assertEqual(ldr.loadPersona("mentor")["prompt"], "Act as a direct strategic mentor.")
            self.assertEqual(ldr.loadPersona("coach")["prompt"], "Custom local coaching prompt.")
            self.assertEqual(ldr.loadPersona("supportive")["source"], "builtin")
            with self.assertRaises(ValueError):
                ldr.loadPersona("nonexistent_persona")

    def test_loadContext(self) -> None:
        """Assemble profile, MEMORY.md, and recent diary sessions under budget."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            paths = self._makePaths(tmp)
            local_dir = base / "local_qs"
            (local_dir / "diary" / "sessions").mkdir(parents=True, exist_ok=True)
            (local_dir / "diary" / "profile.md").write_text(
                "Five pillars: Eudaimonia, Hedonia, Health, Community, Spirituality.",
                encoding="utf-8",
            )
            (local_dir / "MEMORY.md").write_text(
                "# Local Memory\n- Avoids coffee.\n", encoding="utf-8"
            )
            (local_dir / "diary" / "sessions" / "diary-20270101-abcd1234.json").write_text(
                json.dumps(
                    {
                        "session_id": "diary-20270101-abcd1234",
                        "title": "Evening reflection",
                        "turns": [{"prompt": "Reflecting on travel plans."}],
                    }
                ),
                encoding="utf-8",
            )
            ldr = diary.DiaryContextLoader(paths=paths, local_qs_dir=local_dir)
            ctx = ldr.loadContext(max_chars=4000, max_sessions=3)
            txt = ctx["context_text"]
            self.assertFalse(ctx["truncated"])
            self.assertTrue("Eudaimonia" in txt, txt[:120])
            self.assertTrue("Avoids coffee." in txt, txt[:120])
            self.assertTrue("diary-20270101-abcd1234" in txt, txt[:120])

            trimmed = ldr.loadContext(max_chars=260, max_sessions=3)
            self.assertLessEqual(len(trimmed["context_text"]), 265)

    def test_buildSystemPrompt(self) -> None:
        """Combine persona instructions, SENSITIVE contract, and local context."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            paths = self._makePaths(tmp)
            local_dir = base / "local_qs"
            local_dir.mkdir(parents=True, exist_ok=True)
            (local_dir / "MEMORY.md").write_text("Longitudinal fact alpha.", encoding="utf-8")
            ldr = diary.DiaryContextLoader(paths=paths, local_qs_dir=local_dir)
            res = ldr.buildSystemPrompt("philosopher")
            prompt = res["system_prompt"]
            self.assertEqual(res["persona"], "philosopher")
            self.assertTrue("SENSITIVE" in prompt, prompt[:120])
            self.assertTrue("Longitudinal fact alpha." in prompt, prompt[:120])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps DiaryContextLoader cleanly."""
        importlib.import_module("mxy.qs.diary.DiaryContextLoader")
        self.assertTrue(isinstance(diary.DiaryContextLoader, type))


if __name__ == "__main__":
    unittest.main()
