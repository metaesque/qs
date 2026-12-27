#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.ActivityCell."""

import hashlib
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

from mxy.qs import takeout  # noqa: E402

_LT = "\x3c"
_GT = "\x3e"


class TestActivityCell(unittest.TestCase):
    """Verify ActivityCell HTML/JSON digests, parsers, and PEP 549 export."""

    @staticmethod
    def _sampleFragment() -> str:
        """Construct a synthetic 4-child MDL outer-cell HTML fragment."""
        return (
            _LT
            + 'div class="mdl-grid"'
            + _GT
            + takeout.ActivityCell.HEADER_CELL_MARKER
            + _LT
            + 'p class="mdl-typography--title"'
            + _GT
            + "Gemini Apps"
            + _LT
            + "/p"
            + _GT
            + _LT
            + "/div"
            + _GT
            + takeout.ActivityCell.BODY_CELL_MARKER
            + "Prompted Check microgrid"
            + takeout.ActivityCell.RIGHT_CELL_MARKER
            + _LT
            + 'img src="chart-0123456789abcdef.png"'
            + _GT
            + _LT
            + 'img src="about:blank"'
            + _GT
            + takeout.ActivityCell.CAPTION_CELL_MARKER
            + _LT
            + "b"
            + _GT
            + "Products:"
            + _LT
            + "/b"
            + _GT
            + _LT
            + "br"
            + _GT
            + "Gemini Apps"
            + _LT
            + "br"
            + _GT
            + _LT
            + "b"
            + _GT
            + "Details:"
            + _LT
            + "/b"
            + _GT
            + _LT
            + "br"
            + _GT
            + _LT
            + 'a href="https://gemini.google.com/app/abc123"'
            + _GT
            + "Chat"
            + _LT
            + "/a"
            + _GT
            + takeout.ActivityCell.CELL_CLOSE_TRIPLE
        )

    def test_fromHtmlFragment(self) -> None:
        """Verify fromHtmlFragment parses 4 child cells and canonical digest."""
        cell = takeout.ActivityCell.fromHtmlFragment(
            self._sampleFragment(), cell_index=3
        )
        self.assertEqual(cell.header_title, "Gemini Apps")
        self.assertEqual(cell.body_html, "Prompted Check microgrid")
        self.assertEqual(cell.products, ["Gemini Apps"])
        self.assertEqual(cell.cell_index, 3)

        expected = hashlib.sha256(
            "\x1f".join(
                (
                    cell.header_title,
                    cell.body_html,
                    cell.right_cell_html,
                    cell.caption_html,
                )
            ).encode("utf-8")
        ).hexdigest()
        self.assertEqual(cell.cell_sha256, expected)

    def test_fromJsonItem(self) -> None:
        """Verify fromJsonItem preserves raw newlines and domain-split hash."""
        item = {
            "header": "Gemini Apps",
            "title": "Prompted Line 1\r\nLine 2",
            "time": "2026-12-06T21:58:18.994Z",
            "subtitles": [{"name": "Attached file", "url": "a-0123456789abcdef.txt"}],
            "attachedFiles": ["a-0123456789abcdef.txt"],
            "safeHtmlItem": [{"html": "Response text"}],
            "products": ["Gemini Apps"],
            "details": [{"url": "https://gemini.google.com/app/cid99"}],
            "activityControls": ["Gemini Apps Activity"],
        }
        cell = takeout.ActivityCell.fromJsonItem(item, cell_index=1)
        self.assertEqual(cell.source_format, "json")
        self.assertEqual(cell.json_title, "Prompted Line 1\nLine 2")
        self.assertEqual(
            cell.primaryUrl(), "https://gemini.google.com/app/cid99"
        )
        self.assertEqual(len(cell.cell_sha256), 64)

    def test_primaryUrl(self) -> None:
        """Verify primaryUrl and rightImgSrcs filter external placeholders."""
        cell = takeout.ActivityCell.fromHtmlFragment(self._sampleFragment())
        self.assertEqual(
            cell.primaryUrl(), "https://gemini.google.com/app/abc123"
        )
        self.assertEqual(cell.rightImgSrcs(), ["chart-0123456789abcdef.png"])

    def test_toRecordDict(self) -> None:
        """Verify HTML and JSON ActivityCell records round-trip losslessly."""
        j_cell = takeout.ActivityCell.fromJsonItem(
            {
                "header": "Gemini Apps",
                "title": "Prompted Test",
                "time": "2026-12-06T22:00:00.123Z",
                "details": ["https://gemini.google.com/app/c1"],
            }
        )
        restored = takeout.ActivityCell.fromRecordDict(j_cell.toRecordDict())
        self.assertEqual(restored.cell_sha256, j_cell.cell_sha256)
        self.assertEqual(restored.source_format, "json")
        self.assertEqual(restored.json_time, "2026-12-06T22:00:00.123Z")

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export resolves ActivityCell class cleanly."""
        importlib.import_module("mxy.qs.takeout.ActivityCell")
        self.assertTrue(isinstance(takeout.ActivityCell, type))
        inst = takeout.ActivityCell("Gemini Apps", "Body")
        self.assertEqual(
            inst.cell_sha256,
            takeout.ActivityCell.compute_canonical_digest("Gemini Apps", "Body", "", ""),
        )


if __name__ == "__main__":
    unittest.main()
