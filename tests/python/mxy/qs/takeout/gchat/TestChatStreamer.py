#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gchat.ChatStreamer."""

import importlib
import io
import json
from pathlib import Path
import sys
import tempfile
from typing import List
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import takeout  # noqa: E402  # ProgressReporter
from mxy.qs.takeout import gchat  # noqa: E402  # ChatStreamer


class TestChatStreamer(unittest.TestCase):
    """Verify O(1)-RAM Google Chat streaming, date parsing, and normalization."""

    @staticmethod
    def _samplePayload() -> str:
        """Build a wrapped Google Chat messages.json with nested braces/quotes."""
        payload = {
            "meta": {"ignored": [1, 2, {"nested": "ok"}]},
            "messages": [
                {
                    "creator": {
                        "name": "Alice Smith",
                        "email": "Alice@Example.com",
                        "user_type": "Human",
                    },
                    "created_date": "Friday, December 18, 2026 at 4:15:22\u202fPM UTC",
                    "text": 'Check {"k": "v"} and \\"quotes\\" } here',
                    "topic_id": "t_space_01",
                    "message_id": "msg/001",
                    "attached_files": [
                        {
                            "original_name": "diagram.png",
                            "export_name": "File-diagram.png",
                        }
                    ],
                },
                {
                    "creator": {
                        "name": "Wade Holst",
                        "email": "operator@example.com",
                        "user_type": "Human",
                    },
                    "created_date": "2026-12-18T16:20:00.500Z",
                    "text": "",
                    "message_state": "DELETED",
                    "message_id": "msg/002",
                },
            ],
            "trailing": True,
        }
        return "\ufeff" + json.dumps(payload, indent=2)

    def test_groupSlug(self) -> None:
        """Verify groupSlug sanitizes spaces and rejects empty names."""
        self.assertEqual(gchat.ChatStreamer.groupSlug("DM abc-123"), "dm_abc-123")
        self.assertEqual(
            gchat.ChatStreamer.groupSlug("Space AAAA_99"), "space_aaaa_99"
        )
        with self.assertRaises(ValueError):
            gchat.ChatStreamer.groupSlug("   ")

    def test_parseTimestamp(self) -> None:
        """Verify localized Google Chat and ISO-8601 UTC date parsing."""
        p1 = gchat.ChatStreamer.parseTimestamp(
            "Friday, December 18, 2026 at 4:15:22\u202fPM UTC"
        )
        self.assertEqual(p1["date_ymd"], "2026-12-18")
        self.assertEqual(p1["timestamp_utc"], "2026-12-18T16:15:22Z")
        self.assertGreater(p1["timestamp_epoch_ms"], 0)

        p2 = gchat.ChatStreamer.parseTimestamp("2026-12-18T16:20:00.500Z")
        self.assertEqual(p2["timestamp_utc"], "2026-12-18T16:20:00.500Z")
        self.assertEqual(p2["timestamp_epoch_ms"] % 1000, 500)

        p3 = gchat.ChatStreamer.parseTimestamp(
            "Dec 18, 2026 at 9:15:22 AM MST"
        )
        self.assertEqual(p3["timestamp_utc"], "2026-12-18T16:15:22Z")

        empty = gchat.ChatStreamer.parseTimestamp("")
        self.assertEqual(empty["timestamp_epoch_ms"], 0)

    def test_readGroupInfo(self) -> None:
        """Verify readGroupInfo parses members, emails, and dm vs space kind."""
        with tempfile.TemporaryDirectory() as tmp:
            g_dir = Path(tmp).resolve() / "DM abc123"
            g_dir.mkdir(parents=True)
            (g_dir / "group_info.json").write_text(
                json.dumps(
                    {
                        "members": [
                            {
                                "name": "Alice",
                                "email": "ALICE@example.com",
                                "user_type": "Human",
                            },
                            {
                                "name": "Wade",
                                "email": "operator@example.com",
                                "user_type": "Human",
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )
            info = gchat.ChatStreamer.readGroupInfo(g_dir)
            self.assertEqual(info["group_id"], "DM abc123")
            self.assertEqual(info["group_slug"], "dm_abc123")
            self.assertEqual(info["group_kind"], "dm")
            self.assertEqual(
                info["member_emails"], ["alice@example.com", "operator@example.com"]
            )

    def test_normalizeMessage(self) -> None:
        """Verify normalizeMessage stamps logical_id, SHA-256, and deleted state."""
        raw = {
            "creator": {"name": "Alice", "email": "Alice@Ex.com"},
            "created_date": "2026-12-18T10:00:00Z",
            "text": "Hello",
            "message_id": "m/42",
            "message_state": "deleted",
        }
        msg = gchat.ChatStreamer.normalizeMessage(
            raw, group_info={"group_id": "DM x1", "group_slug": "dm_x1"}
        )
        self.assertEqual(msg["logical_id"], "gchat:dm_x1:m/42")
        self.assertEqual(len(msg["content_sha256"]), 64)
        self.assertEqual(msg["sender_email"], "alice@ex.com")
        self.assertTrue(msg["is_deleted"])

    def test_iterText(self) -> None:
        """Verify iterText frames wrapped messages across tiny 7-char chunks."""
        msgs = list(
            gchat.ChatStreamer.iterText(
                self._samplePayload(),
                group_info={"group_id": "Space Core", "group_slug": "space_core"},
                chunk_chars=7,
            )
        )
        self.assertEqual(len(msgs), 2)
        self.assertEqual(msgs[0]["topic_id"], "t_space_01")
        self.assertEqual(msgs[0]["attached_files"][0]["export_name"], "File-diagram.png")
        self.assertTrue(msgs[1]["is_deleted"])

    def test_iterStream(self) -> None:
        """Verify iterStream rejects empty or truncated payloads cleanly."""
        for bad in ("", '{"messages": [{"text": "cut"}', "123"):
            with self.assertRaises(ValueError):
                list(gchat.ChatStreamer.iterStream(io.StringIO(bad)))
        empty_obj = list(gchat.ChatStreamer.iterStream(io.StringIO("{}")))
        self.assertEqual(empty_obj, [])

    def test_iterFile(self) -> None:
        """Verify iterFile streams from disk and invokes ProgressReporter."""
        lines: List[str] = []
        rep = takeout.ProgressReporter(
            sink_fn=lines.append,
            clock_fn=lambda: 100.0,
            every_entries=1,
            min_interval_sec=0.0,
        )
        with tempfile.TemporaryDirectory() as tmp:
            g_dir = Path(tmp).resolve() / "Space Ops"
            g_dir.mkdir(parents=True)
            m_path = g_dir / "messages.json"
            m_path.write_text(self._samplePayload(), encoding="utf-8")
            msgs = list(
                gchat.ChatStreamer.iterFile(m_path, chunk_chars=24, progress=rep)
            )
            self.assertEqual(len(msgs), 2)
            self.assertGreaterEqual(len(lines), 2)
            with self.assertRaises(FileNotFoundError):
                list(gchat.ChatStreamer.iterFile(g_dir / "missing.json"))

    def test_iterGroupDir(self) -> None:
        """Verify iterGroupDir pairs group_info.json and messages.json."""
        with tempfile.TemporaryDirectory() as tmp:
            g_dir = Path(tmp).resolve() / "DM partner1"
            g_dir.mkdir(parents=True)
            (g_dir / "group_info.json").write_text(
                json.dumps({"name": "", "members": []}), encoding="utf-8"
            )
            (g_dir / "messages.json").write_text(
                json.dumps({"messages": [{"text": "Hi", "created_date": "2026-12-18T12:00:00Z"}]}),
                encoding="utf-8",
            )
            msgs = list(gchat.ChatStreamer.iterGroupDir(g_dir))
            self.assertEqual(len(msgs), 1)
            self.assertEqual(msgs[0]["group_slug"], "dm_partner1")

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps ChatStreamer cleanly."""
        importlib.import_module("mxy.qs.takeout.gchat.ChatStreamer")
        self.assertTrue(isinstance(gchat.ChatStreamer, type))


if __name__ == "__main__":
    unittest.main()
