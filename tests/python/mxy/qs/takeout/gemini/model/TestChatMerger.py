#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.model.ChatMerger."""

from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.core import workspace  # noqa: E402  # GeminiTokenCounter
from mxy.qs import takeout  # noqa: E402  # Attachment
from mxy.qs.takeout.gemini import model  # noqa: E402  # Chat, ChatMerger, Prompt, Response, Turn


class TestChatMerger(unittest.TestCase):
    """Verify ChatMerger dedup, DP alignment, conflict audit, and stats."""

    def test_dedupTurns(self) -> None:
        """Verify dedupTurns merges clipped twin turns and restores prompts."""
        t_clip = model.Turn(
            chat_id="cm1",
            timestamp_iso="",
            timestamp_utc="",
            timestamp_epoch=0.0,
            date_ymd="2026-12-01",
            prompt=model.Prompt(
                "ke the idea of slicing the schema into clean topic modules"
            ),
            response=model.Response("| Col | Val |\n| --- | --- |\n| A | 1 |"),
            turn_index=1,
            thinking_markdown="- Topic shard step",
            capture_source="gemx_harvest",
        )
        t_full = model.Turn(
            chat_id="cm1",
            timestamp_iso="2026-11-28T10:05:00Z",
            timestamp_utc="2026-11-28T10:05:00Z",
            timestamp_epoch=1795860300.0,
            date_ymd="2026-11-28",
            prompt=model.Prompt(
                "i like the idea of slicing the schema into clean topic modules"
            ),
            response=model.Response("Col Val A 1 flattened html"),
            turn_index=2,
            capture_source="google_takeout",
        )
        res = model.ChatMerger.dedupTurns([t_clip, t_full])
        self.assertEqual(res["removed"], 1)
        self.assertEqual(res["unclipped"], 1)
        self.assertEqual(len(res["survivors"]), 1)
        self.assertTrue(
            res["survivors"][0].prompt.markdown.startswith("i like")
        )

    def test_dpAlignAnchors(self) -> None:
        """Verify DP content alignment and harvest_date_shadow detection."""
        t_a = model.Turn(
            chat_id="cm2",
            timestamp_iso="",
            timestamp_utc="",
            timestamp_epoch=0.0,
            date_ymd="2026-12-01",
            prompt=model.Prompt("Analyze 800 VDC feeder breaker trip curves"),
            response=model.Response("Solid-state breaker verified at 4us."),
            turn_index=1,
            capture_source="gemx_harvest",
        )
        t_b = model.Turn(
            chat_id="cm2",
            timestamp_iso="2026-11-25T12:00:00Z",
            timestamp_utc="2026-11-25T12:00:00Z",
            timestamp_epoch=1795608000.0,
            date_ymd="2026-11-25",
            prompt=model.Prompt("Analyze 800 VDC feeder breaker trip curves"),
            response=model.Response("Solid-state breaker verified at 4us."),
            turn_index=1,
            capture_source="google_takeout",
        )
        anchors = model.ChatMerger.dpAlignAnchors([t_a], [t_b])
        self.assertEqual(len(anchors), 1)

        c_a = model.Chat("cm2", turns=[t_a], capture_source="gemx_harvest")
        c_b = model.Chat("cm2", turns=[t_b])
        aligned = model.ChatMerger.alignTurns(c_a, c_b)
        self.assertEqual(len(aligned["paired"]), 1)
        issues = model.ChatMerger.auditConflicts(c_a, c_b)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["kind"], "harvest_date_shadow")

    def test_inferTitle(self) -> None:
        """Verify Turn-1 title inference fallback and token summaryStats."""
        self.assertEqual(model.ChatMerger.inferTitle([]), "Untitled Chat")
        att = takeout.Attachment(href="spec.md", logical_name="spec.md")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            tok_file = root / "tok.json"
            tok_file.write_text('{"ok": true}', encoding="utf-8")

            class _StubTok:
                def encode(
                    self, txt: str, add_special_tokens: bool = False
                ) -> object:
                    return type("_E", (), {"ids": [w for w in txt.split() if w]})()

            cnt = workspace.GeminiTokenCounter(
                projects_root=root,
                tokenizer_path=tok_file,
                tokenizer_loader=lambda _p: _StubTok(),
            )
            t1 = model.Turn(
                chat_id="cm3",
                timestamp_iso="2026-12-01T00:00:00Z",
                timestamp_utc="2026-12-01T00:00:00Z",
                timestamp_epoch=100.0,
                date_ymd="2026-12-01",
                prompt=model.Prompt("", attachments=[att], token_counter=cnt),
                response=model.Response("one two", token_counter=cnt),
                thinking_markdown="three",
                token_counter=cnt,
            )
            self.assertEqual(
                model.ChatMerger.inferTitle([t1]), "Attachments: spec.md"
            )
            chat = model.Chat("cm3", turns=[t1])
            stats = model.ChatMerger.summaryStats(chat)
            self.assertEqual(stats["total_tokens"], 3)
            self.assertEqual(stats["attachment_count"], 1)


if __name__ == "__main__":
    unittest.main()
