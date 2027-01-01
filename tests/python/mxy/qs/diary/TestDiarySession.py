#!/usr/bin/env python3
"""Unit tests for mxy.qs.diary.DiarySession."""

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
from mxy.qs import diary  # noqa: E402

importlib.import_module("mxy.qs.diary.DiarySession")
_DiarySession = getattr(diary.DiarySession, "DiarySession", diary.DiarySession)


class TestDiarySession(unittest.TestCase):
    """Verify LAN-only fail-closed checks and turn persistence on DiarySession."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside a resolved temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    def test_sendTurn(self) -> None:
        """Post to LAN endpoint, capture reasoning/reply, and persist SENSITIVE."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            paths = self._makePaths(tmp)
            local_qs = base / "local_qs"
            local_qs.mkdir(parents=True, exist_ok=True)
            (local_qs / "MEMORY.md").write_text("Prefers tea.", encoding="utf-8")
            seen = []

            def fake_http(url, payload, headers, timeout):
                seen.append((url, payload, headers, timeout))
                return {
                    "choices": [
                        {
                            "message": {
                                "content": "Thoughtful local reflection.",
                                "reasoning_content": "Considered five pillars.",
                            }
                        }
                    ]
                }

            sess = _DiarySession(
                paths=paths,
                api_base="http://100.64.0.10:4000/v1",
                model="complex-model",
                persona="coach",
                local_qs_dir=local_qs,
                http_fn=fake_http,
                clock_fn=lambda: datetime.datetime(
                    2027, 1, 1, 19, 0, 0, tzinfo=datetime.timezone.utc
                ),
            )
            self.assertTrue("Prefers tea." in sess.systemPrompt())
            res = sess.sendTurn("Checking in on energy today.")
            self.assertEqual(res["response"], "Thoughtful local reflection.")
            self.assertEqual(res["reasoning"], "Considered five pillars.")
            self.assertEqual(res["privacy_tier"], "sensitive")
            self.assertEqual(seen[0][0], "http://100.64.0.10:4000/v1/chat/completions")
            self.assertEqual(len(sess.history()), 3)

    def test_routeInfo_failclosed(self) -> None:
        """Reject public cloud URLs and cloud model prefixes fail-closed."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            with self.assertRaises(ValueError):
                _DiarySession(
                    paths=paths,
                    api_base="https://api.openai.com/v1",
                    model="complex-model",
                )
            with self.assertRaises(ValueError):
                _DiarySession(
                    paths=paths,
                    api_base="http://127.0.0.1:4000/v1",
                    model="gemini/gemini-2.5-pro",
                )


if __name__ == "__main__":
    unittest.main()
