#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.store.ActivityParser."""

import ast
import inspect
import json
from pathlib import Path
import sys
import tempfile
from typing import Any
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import takeout  # noqa: E402  # ActivityCell, Attachment
from mxy.qs.takeout.gemini import store  # noqa: E402  # ActivityParser

_LT = "\x3c"
_GT = "\x3e"


def _mkHtmlCell(body_html: str, right_html: str = "", url: str = "") -> Any:
    """Construct a 4-child MDL HTML ActivityCell fixture."""
    det = (
        f"{_LT}b{_GT}Details:{_LT}/b{_GT}{_LT}br{_GT}"
        f'&emsp;{url}: {_LT}a href="{url}"{_GT}{url}{_LT}/a{_GT}{_LT}br{_GT}'
        if url
        else ""
    )
    frag = (
        f'{_LT}div class="mdl-grid"{_GT}'
        f'{_LT}div class="header-cell mdl-cell mdl-cell--12-col"{_GT}'
        f'{_LT}p class="mdl-typography--title"{_GT}Gemini Apps{_LT}br{_GT}'
        f"{_LT}/p{_GT}{_LT}/div{_GT}"
        f'{_LT}div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1"{_GT}'
        f"{body_html}{_LT}/div{_GT}"
        f'{_LT}div class="content-cell mdl-cell mdl-cell--6-col '
        f'mdl-typography--body-1 mdl-typography--text-right"{_GT}'
        f"{right_html}{_LT}/div{_GT}"
        f'{_LT}div class="content-cell mdl-cell mdl-cell--12-col mdl-typography--caption"{_GT}'
        f"{_LT}b{_GT}Products:{_LT}/b{_GT}{_LT}br{_GT}&emsp;Gemini Apps{_LT}br{_GT}"
        f"{det}"
        f"{_LT}b{_GT}Why is this here?{_LT}/b{_GT}{_LT}br{_GT}Saved."
        f"{_LT}/div{_GT}{_LT}/div{_GT}{_LT}/div{_GT}"
    )
    return takeout.ActivityCell.fromHtmlFragment(frag, cell_index=0)


class TestActivityParser(unittest.TestCase):
    """Verify HTML/JSON Takeout parsing, attachment matching, and bounds."""

    def test_parseTimestamp(self) -> None:
        """Parse localized Takeout timestamps, offsets, and ISO-8601 UTC."""
        ap = store.ActivityParser
        mst = ap.parseTimestamp("Nov 21, 2026, 9:00:00\u202fAM MST")
        self.assertEqual(mst["date_ymd"], "2026-11-21")
        self.assertEqual(mst["timestamp_utc"], "2026-11-21T16:00:00Z")

        off = ap.parse_takeout_timestamp("Nov 21, 2026, 21:15:00 GMT+02:00")
        self.assertEqual(off["timestamp_utc"], "2026-11-21T19:15:00Z")

        iso = ap.parseTimestamp("2026-12-06T21:58:18.994Z")
        self.assertEqual(iso["date_ymd"], "2026-12-06")
        for bad in ("Nov 21, 2026", "2026/99/99 99:00:00 MST"):
            with self.assertRaises(ValueError):
                ap.parseTimestamp(bad)

    def test_splitPromptedHtml(self) -> None:
        """Extract chat IDs across user slots and split Prompted HTML bodies."""
        ap = store.ActivityParser
        self.assertEqual(
            ap.extractChatId("https://gemini.google.com/u/2/app/AbCd_12"),
            "abcd_12",
        )
        self.assertIsNone(ap.extractChatId(""))
        self.assertIsNone(ap.extract_chat_id("https://example.org/other"))

        body = (
            f"Prompted\xa0[HIGH]{_LT}br{_GT}Check &amp; verify"
            f"{_LT}br{_GT}Attached 1 file."
            f'{_LT}br{_GT}- {_LT}a href="doc-0123456789abcdef.txt"{_GT}doc.txt{_LT}/a{_GT}'
            f"{_LT}br{_GT}1 generated image."
            f"{_LT}br{_GT}Nov 21, 2026, 9:00:00 AM MST{_LT}br{_GT}"
            f"{_LT}p{_GT}Verified.{_LT}/p{_GT}{_LT}br{_GT}"
        )
        split = ap.splitPromptedHtml(body)
        self.assertEqual(split["prompt_markdown"], "[HIGH]\nCheck & verify")
        self.assertEqual(split["declared_attachment_count"], 1)
        self.assertEqual(split["declared_generated_media_count"], 1)
        self.assertEqual(
            split["raw_attachments"], [("doc-0123456789abcdef.txt", "doc.txt")]
        )
        with self.assertRaises(ValueError):
            ap.splitPromptedHtml("Prompted missing timestamp")

    def test_parseEventCell(self) -> None:
        """Classify Canvas creation and feedback cells deterministically."""
        ap = store.ActivityParser
        c_cell = _mkHtmlCell(
            f"Created Gemini Canvas titled\xa0Bus Spec"
            f"{_LT}br{_GT}Nov 21, 2026, 9:10:00 AM MST{_LT}br{_GT}"
            f"{_LT}p{_GT}800 VDC{_LT}/p{_GT}"
        )
        ev = ap.parseEventCell(c_cell, snapshot_id="s1")
        self.assertEqual(ev["event_type"], "canvas_created")
        self.assertEqual(ev["title"], "Bus Spec")
        self.assertTrue("800 VDC" in ev["content_markdown"])

        f_cell = _mkHtmlCell(
            f"Cleared previous feedback{_LT}br{_GT}"
            f"Nov 21, 2026, 9:12:00 AM MST{_LT}br{_GT}"
        )
        fev = ap.parse_non_prompted_cell(f_cell)
        self.assertEqual(fev["event_type"], "feedback_cleared")

    def test_parseCellsToChats(self) -> None:
        """Stitch multi-turn chats, orphan prompts, and sibling media files."""
        ap = store.ActivityParser
        disk = ["doc-0123456789abcdef.txt", "gen-0123456789abcdef.png"]
        idx = takeout.Attachment.build_filename_index(disk)

        c_turn = _mkHtmlCell(
            f"Prompted\xa0Turn 1{_LT}br{_GT}"
            f'- {_LT}a href="doc-0123456789abcdef.txt"{_GT}doc.txt{_LT}/a{_GT}'
            f"{_LT}br{_GT}Nov 21, 2026, 9:00:00 AM MST{_LT}br{_GT}"
            f"{_LT}p{_GT}Answer 1{_LT}/p{_GT}",
            url="https://gemini.google.com/app/chat01",
        )
        c_orphan = _mkHtmlCell(
            f"Prompted\xa0No URL{_LT}br{_GT}Nov 21, 2026, 9:05:00 AM MST{_LT}br{_GT}Resp"
        )
        res = ap.parseCellsToChats(
            [c_orphan, c_turn], account="wade", snapshot_id="s1", dir_index=idx
        )
        self.assertEqual(res["chat_count"], 1)
        self.assertEqual(res["orphan_prompted_count"], 1)
        turn = res["chats"][0].turns[0]
        self.assertEqual(len(turn.prompt.attachments), 1)
        self.assertEqual(
            turn.response.media_attachments[0].resolved_filename,
            "gen-0123456789abcdef.png",
        )

    def test_parseSnapshotDir(self) -> None:
        """Parse a JSON snapshot directory and enforce <600L AST class span."""
        ap = store.ActivityParser
        with tempfile.TemporaryDirectory() as tmp:
            snap = Path(tmp).resolve() / "snap"
            cas_dir = Path(tmp).resolve() / "stream_cas"
            snap.mkdir(parents=True)
            (snap / "MyActivity.json").write_text(
                json.dumps(
                    [
                        {
                            "header": "Gemini Apps",
                            "title": "Prompted Hello JSON",
                            "time": "2026-12-06T12:00:00.000Z",
                            "details": [
                                {"url": "https://gemini.google.com/app/cjson1"}
                            ],
                            "safeHtmlItem": [
                                {"html": f"{_LT}p{_GT}World{_LT}/p{_GT}"}
                            ],
                        }
                    ]
                ),
                encoding="utf-8",
            )
            parsed = ap.parseSnapshotDir(
                snap,
                account="wade",
                snapshot_id="s_json",
                compact_html=True,
                stream_cas_dir=cas_dir,
            )
            self.assertEqual(parsed["stats"]["chat_count"], 1)
            self.assertIsNotNone(parsed["stats"]["html_compaction"])

        src_text = Path(inspect.getsourcefile(ap) or "").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(src_text)
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLess(
                    node.end_lineno - node.lineno + 1, 600, node.name
                )
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.end_lineno:
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 65, node.name
                )

    def test_parseSnapshotDir_delta(self) -> None:
        """Verify parseSnapshotDir delta_shas skips unchanged historical cells."""
        ap = store.ActivityParser
        with tempfile.TemporaryDirectory() as tmp:
            snap = Path(tmp).resolve() / "snap"
            snap.mkdir(parents=True)
            items = [
                {
                    "header": "Gemini Apps",
                    "title": "Prompted Keep me",
                    "time": "2026-12-06T12:00:00.000Z",
                    "details": [{"url": "https://gemini.google.com/app/c1"}],
                    "safeHtmlItem": [{"html": f"{_LT}p{_GT}A{_LT}/p{_GT}"}],
                },
                {
                    "header": "Gemini Apps",
                    "title": "Prompted Skip me",
                    "time": "2026-12-06T12:05:00.000Z",
                    "details": [{"url": "https://gemini.google.com/app/c2"}],
                    "safeHtmlItem": [{"html": f"{_LT}p{_GT}B{_LT}/p{_GT}"}],
                },
            ]
            (snap / "MyActivity.json").write_text(
                json.dumps(items), encoding="utf-8"
            )
            keep_sha = takeout.ActivityCell.fromJsonItem(items[0]).cell_sha256
            parsed = ap.parseSnapshotDir(
                snap,
                account="wade",
                snapshot_id="s_delta",
                delta_shas={keep_sha},
            )
            self.assertEqual(parsed["stats"]["total_cells"], 1)
            self.assertEqual(parsed["stats"]["skipped_unchanged_cells"], 1)
            self.assertEqual(parsed["stats"]["chat_count"], 1)
            self.assertEqual(parsed["chats"][0].chat_id, "c1")


if __name__ == "__main__":
    unittest.main()
