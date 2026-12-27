#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.JsonReader."""

import importlib
import io
import json
from pathlib import Path
import sys
import tempfile
from typing import List
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import takeout  # noqa: E402


class TestJsonReader(unittest.TestCase):
    """Verify JsonReader chunked brace framing, BOM handling, and exports."""

    @staticmethod
    def _sampleJsonText() -> str:
        """Build a 2-item JSON array containing nested braces and quotes."""
        payload = [
            {
                "header": "Gemini Apps",
                "title": 'Prompted Parse {"nested": [1, 2]} \\"escaped\\"',
                "time": "2026-12-06T10:00:00.250Z",
                "details": [{"url": "https://gemini.google.com/app/chat_a"}],
            },
            {
                "header": "Gemini Apps",
                "title": "Prompted Second turn with } brace in string",
                "time": "2026-12-06T10:05:00.750Z",
                "details": [{"url": "https://gemini.google.com/app/chat_b"}],
            },
        ]
        return "\ufeff" + json.dumps(payload, indent=2)

    def test_iterText(self) -> None:
        """Verify iterText frames nested braces across tiny 7-char chunks."""
        cells = list(
            takeout.JsonReader.iterText(self._sampleJsonText(), chunk_chars=7)
        )
        self.assertEqual(len(cells), 2)
        self.assertEqual(cells[0].cell_index, 0)
        self.assertIn('{"nested": [1, 2]}', cells[0].json_title)
        self.assertEqual(
            cells[1].primaryUrl(), "https://gemini.google.com/app/chat_b"
        )

    def test_iterFile(self) -> None:
        """Verify iterFile streams from disk and notifies progress sinks."""
        lines: List[str] = []
        rep = takeout.ProgressReporter(
            sink_fn=lines.append,
            clock_fn=lambda: 100.0,
            every_entries=1,
            min_interval_sec=0.0,
        )
        with tempfile.TemporaryDirectory() as tmp:
            j_path = Path(tmp).resolve() / "MyActivity.json"
            j_path.write_text(self._sampleJsonText(), encoding="utf-8")
            cells = list(
                takeout.JsonReader.iterFile(
                    j_path, chunk_chars=32, progress=rep
                )
            )
            self.assertEqual(len(cells), 2)
            self.assertGreaterEqual(len(lines), 2)

            missing = Path(tmp).resolve() / "absent.json"
            with self.assertRaises(FileNotFoundError):
                list(takeout.JsonReader.iterFile(missing))

    def test_iterStream(self) -> None:
        """Verify iterStream fails closed on non-arrays, truncation, and tails."""
        for bad_payload in (
            "",
            '{"not": "an_array"}',
            '[{"header": "unclosed"}',
            '[{"header": "ok"}] trailing',
        ):
            with self.assertRaises(ValueError):
                list(takeout.JsonReader.iterStream(io.StringIO(bad_payload)))

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export and snake_case alias on JsonReader."""
        importlib.import_module("mxy.qs.takeout.JsonReader")
        self.assertTrue(isinstance(takeout.JsonReader, type))
        cells = list(takeout.JsonReader.iter_json_text("[]"))
        self.assertEqual(cells, [])


if __name__ == "__main__":
    unittest.main()
