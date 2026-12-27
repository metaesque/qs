#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.store.JsonTurnBuilder."""

from pathlib import Path
import sys
import unittest

_QS_ROOT = Path(__file__).resolve().parents[6]
_PROJECTS_ROOT = _QS_ROOT.parent
for _p in (
    _QS_ROOT / "lib" / "python",
    _PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from mxy.qs import takeout  # noqa: E402  # ActivityCell, Attachment
from mxy.qs.takeout.gemini import store  # noqa: E402  # JsonTurnBuilder

_LT = "\x3c"
_GT = "\x3e"


class TestJsonTurnBuilder(unittest.TestCase):
    """Verify structured JSON turn extraction, ms UTC epochs, and events."""

    def test_parseIsoUtcTs(self) -> None:
        """Verify millisecond ISO-8601 UTC timestamps keep float precision."""
        bldr = store.JsonTurnBuilder
        self.assertTrue(bldr.isIsoTs("2026-12-06T21:58:18.994Z"))
        self.assertFalse(bldr.isIsoTs("Nov 21, 2026, 9:00:00 AM MST"))
        ts = bldr.parseIsoUtcTs("2026-12-06T21:58:18.994Z")
        self.assertEqual(ts["timestamp_utc"], "2026-12-06T21:58:18.994Z")
        self.assertEqual(ts["date_ymd"], "2026-12-06")
        self.assertAlmostEqual(ts["timestamp_epoch"] % 1.0, 0.994, places=3)

    def test_parseJsonCell(self) -> None:
        """Verify prompt text, subtitle/fallback attachments, and thoughts."""
        dir_idx = takeout.Attachment.buildNameIndex(
            [
                "AGENTS-02b9dde3185eed63",
                "notes-1111222233334444.txt",
                "watermarked_img_99-02b9dde3185eed63.png",
            ]
        )
        cell = takeout.ActivityCell.fromJsonItem(
            {
                "header": "Gemini Apps",
                "title": "Prompted [HIGH]\nKeep <raw> & newline intact",
                "time": "2026-12-06T21:58:18.994Z",
                "subtitles": [
                    {"name": "-  AGENTS.md", "url": "AGENTS-02b9dde3185eed63"},
                    {"name": "1 generated image."},
                ],
                "attachedFiles": [
                    "AGENTS-02b9dde3185eed63",
                    "notes-1111222233334444.txt",
                ],
                "details": [{"url": "/app/60c09532273eadca"}],
                "safeHtmlItem": [
                    {
                        "html": (
                            f"{_LT}p{_GT}###thought\nStep 1: check invariants.{_LT}/p{_GT}"
                            f"{_LT}p{_GT}Final answer.{_LT}/p{_GT}"
                        )
                    }
                ],
            }
        )
        turn, ev = store.JsonTurnBuilder.parseJsonCell(
            cell, dir_index=dir_idx, snapshot_id="20261206-215946"
        )
        self.assertIsNone(ev)
        assert turn is not None
        self.assertEqual(turn.chat_id, "60c09532273eadca")
        self.assertEqual(
            turn.details_url, "https://gemini.google.com/app/60c09532273eadca"
        )
        self.assertEqual(
            turn.prompt.markdown, "[HIGH]\nKeep <raw> & newline intact"
        )
        self.assertEqual(turn.prompt.declared_generated_media_count, 1)
        self.assertEqual(len(turn.prompt.attachments), 2)
        self.assertEqual(turn.prompt.attachments[0].display_name, "AGENTS.md")
        self.assertEqual(
            turn.prompt.attachments[0].resolved_filename,
            "AGENTS-02b9dde3185eed63",
        )
        self.assertEqual(
            turn.prompt.attachments[1].resolved_filename,
            "notes-1111222233334444.txt",
        )
        self.assertEqual(len(turn.response.media_attachments), 1)
        self.assertEqual(
            turn.response.media_attachments[0].resolved_filename,
            "watermarked_img_99-02b9dde3185eed63.png",
        )
        self.assertEqual(turn.thinking_markdown, "Step 1: check invariants.")
        self.assertEqual(turn.response.markdown.strip(), "Final answer.")
        self.assertTrue(
            "###thought" not in turn.response.markdown, turn.response.markdown
        )

    def test_parseEventJsonCell(self) -> None:
        """Verify Canvas events, feedback events, and orphan Prompted cells."""
        canvas_cell = takeout.ActivityCell.fromJsonItem(
            {
                "header": "Gemini Apps",
                "title": (
                    "Created Gemini Canvas titled HCIP Blueprint\n"
                    "# Section 1\nBody"
                ),
                "time": "2026-12-06T20:10:00.250Z",
            }
        )
        t_can, ev_can = store.JsonTurnBuilder.parseJsonCell(
            canvas_cell, snapshot_id="20261206-215946"
        )
        self.assertIsNone(t_can)
        assert ev_can is not None
        self.assertEqual(ev_can["event_type"], "canvas_created")
        self.assertEqual(ev_can["title"], "HCIP Blueprint")
        self.assertTrue(
            "# Section 1" in ev_can["content_markdown"],
            ev_can["content_markdown"],
        )

        orphan_cell = takeout.ActivityCell.fromJsonItem(
            {
                "header": "Gemini Apps",
                "title": "Prompted Orphan query",
                "time": "2026-12-06T19:00:00.000Z",
            }
        )
        t_orph, ev_orph = store.JsonTurnBuilder.parseJsonCell(orphan_cell)
        self.assertIsNone(t_orph)
        assert ev_orph is not None
        self.assertEqual(ev_orph["event_type"], "orphan_prompted_no_url")


if __name__ == "__main__":
    unittest.main()
