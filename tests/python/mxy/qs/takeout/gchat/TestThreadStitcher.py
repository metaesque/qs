#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gchat.ThreadStitcher."""

import importlib
from pathlib import Path
import sys
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs.takeout import gchat  # noqa: E402  # ThreadStitcher


class TestThreadStitcher(unittest.TestCase):
    """Verify native Space topic_id stitching and 90-min DM gap heuristics."""

    @staticmethod
    def _msg(
        mid: str,
        minute_offset: int,
        sender: str = "alice@example.com",
        topic_id: str = "",
        sender_type: str = "Human",
        is_deleted: bool = False,
    ) -> dict:
        """Build a normalized Google Chat message fixture at minute_offset."""
        base_ms = 1797600000000
        ts_ms = base_ms + (minute_offset * 60_000)
        return {
            "logical_id": f"gchat:dm_test:{mid}",
            "content_sha256": f"{mid:0>64}"[:64],
            "message_id": mid,
            "topic_id": topic_id,
            "group_id": "DM test",
            "group_slug": "dm_test",
            "group_name": "",
            "group_kind": "dm",
            "sender_email": sender,
            "sender_name": sender.split("@")[0],
            "sender_type": sender_type,
            "timestamp_epoch_ms": ts_ms,
            "date_ymd": "2026-12-18",
            "is_deleted": is_deleted,
            "text": f"Message {mid}",
        }

    def test_normOwnerEmails(self) -> None:
        """Verify normOwnerEmails lowercases and includes account email."""
        owners = gchat.ThreadStitcher.normOwnerEmails(
            owner_emails=["Wade@Example.com", ""], account="Operator@example.com"
        )
        self.assertEqual(owners, {"wade@example.com", "operator@example.com"})

    def test_scoreMessage(self) -> None:
        """Verify S/A/C significance scoring for owner, human, bot, and deleted."""
        cls = gchat.ThreadStitcher
        s_row = cls.scoreMessage(
            self._msg("m1", 0, sender="operator@example.com"),
            account="operator@example.com",
        )
        a_row = cls.scoreMessage(
            self._msg("m2", 1, sender="alice@example.com"),
            account="operator@example.com",
        )
        bot_row = cls.scoreMessage(
            self._msg("m3", 2, sender="bot@ex.com", sender_type="Bot"),
            account="operator@example.com",
        )
        del_row = cls.scoreMessage(
            self._msg("m4", 3, sender="operator@example.com", is_deleted=True),
            account="operator@example.com",
        )
        self.assertEqual((s_row["tier"], s_row["significance"]), ("S", 100))
        self.assertEqual((a_row["tier"], a_row["significance"]), ("A", 80))
        self.assertEqual((bot_row["tier"], bot_row["significance"]), ("C", 30))
        self.assertEqual((del_row["tier"], del_row["significance"]), ("C", 20))

    def test_nativeThreadId(self) -> None:
        """Verify nativeThreadId is deterministic and prefixed with gct_."""
        t1 = gchat.ThreadStitcher.nativeThreadId("Space Ops", "topic_42")
        t2 = gchat.ThreadStitcher.nativeThreadId("space_ops", "topic_42")
        self.assertEqual(t1, t2)
        self.assertTrue(t1.startswith("gct_"))
        self.assertEqual(len(t1), 20)

    def test_gapThreadId(self) -> None:
        """Verify gapThreadId is deterministic and prefixed with gcd_."""
        m1 = self._msg("m1", 0)
        t1 = gchat.ThreadStitcher.gapThreadId("DM test", m1)
        t2 = gchat.ThreadStitcher.gapThreadId("dm_test", m1)
        self.assertEqual(t1, t2)
        self.assertTrue(t1.startswith("gcd_"))
        self.assertEqual(len(t1), 20)

    def test_stitchGroup(self) -> None:
        """Verify 90-minute boundary stays merged and >90 minutes splits DM."""
        msgs = [
            self._msg("m3", 181, sender="operator@example.com"),
            self._msg("m1", 0, sender="alice@example.com"),
            self._msg("m2", 90, sender="operator@example.com"),
            self._msg("m4", 200, sender="alice@example.com"),
        ]
        threads = gchat.ThreadStitcher.stitchGroup(
            msgs, gap_minutes=90.0, account="operator@example.com"
        )
        self.assertEqual(len(threads), 2)
        self.assertEqual(threads[0]["stitch_mode"], "gap_heuristic")
        self.assertEqual(
            [m["message_id"] for m in threads[0]["messages"]], ["m1", "m2"]
        )
        self.assertEqual(
            [m["message_id"] for m in threads[1]["messages"]], ["m3", "m4"]
        )

    def test_stitchGroup_native(self) -> None:
        """Verify native Space topic_id groups messages regardless of time gap."""
        msgs = [
            self._msg("s1", 0, topic_id="topA"),
            self._msg("s2", 300, topic_id="topA"),
            self._msg("s3", 10, topic_id="topB"),
            self._msg("f1", 5, topic_id=""),
        ]
        threads = gchat.ThreadStitcher.stitchGroup(
            msgs,
            group_info={"group_id": "Space Eng", "group_slug": "space_eng", "name": "Eng"},
            gap_minutes=30.0,
        )
        self.assertEqual(len(threads), 3)
        by_topic = {t["topic_id"]: t for t in threads}
        self.assertEqual(by_topic["topA"]["stitch_mode"], "native_topic")
        self.assertEqual(by_topic["topA"]["message_count"], 2)
        self.assertEqual(by_topic[""]["stitch_mode"], "gap_heuristic")

    def test_summarizeThreads(self) -> None:
        """Verify summarizeThreads aggregates native, gap, and tier counts."""
        msgs = [
            self._msg("s1", 0, sender="operator@example.com", topic_id="t1"),
            self._msg("f1", 5, sender="alice@example.com", topic_id=""),
        ]
        threads = gchat.ThreadStitcher.stitchGroup(
            msgs, account="operator@example.com"
        )
        summary = gchat.ThreadStitcher.summarizeThreads(threads)
        self.assertEqual(summary["thread_count"], 2)
        self.assertEqual(summary["native_topic_threads"], 1)
        self.assertEqual(summary["gap_heuristic_threads"], 1)
        self.assertEqual(summary["message_count"], 2)
        self.assertEqual(summary["tier_counts"]["S"], 1)
        self.assertEqual(summary["tier_counts"]["A"], 1)

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps ThreadStitcher cleanly."""
        importlib.import_module("mxy.qs.takeout.gchat.ThreadStitcher")
        self.assertTrue(isinstance(gchat.ThreadStitcher, type))


if __name__ == "__main__":
    unittest.main()
