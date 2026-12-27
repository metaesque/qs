#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gchat.ThreadStore."""

import importlib
import json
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

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import proto  # noqa: E402  # EventFrameStore
from mxy.qs.takeout import gchat  # noqa: E402  # ThreadStore


class TestThreadStore(unittest.TestCase):
    """Verify Tier-2 Google Chat groups, stitched threads, and QsEvent days."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths root inside a resolved temp directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _sampleMsgs() -> list:
        """Build 3 DM messages spanning two 90-min bursts across two days."""
        base = 1797600000000
        return [
            {
                "logical_id": "gchat:dm_alice:m1",
                "content_sha256": "a" * 64,
                "message_id": "m1",
                "topic_id": "",
                "group_id": "DM alice",
                "group_slug": "dm_alice",
                "group_name": "",
                "group_kind": "dm",
                "sender_email": "alice@example.com",
                "sender_name": "Alice",
                "sender_type": "Human",
                "timestamp_epoch_ms": base,
                "date_ymd": "2026-12-18",
                "message_state": "ACTIVE",
                "is_deleted": False,
                "text": "Coffee at 3?",
                "attached_files": [],
                "reactions": [],
                "raw_message": {"text": "Coffee at 3?"},
            },
            {
                "logical_id": "gchat:dm_alice:m2",
                "content_sha256": "b" * 64,
                "message_id": "m2",
                "topic_id": "",
                "group_id": "DM alice",
                "group_slug": "dm_alice",
                "group_name": "",
                "group_kind": "dm",
                "sender_email": "operator@example.com",
                "sender_name": "Wade",
                "sender_type": "Human",
                "timestamp_epoch_ms": base + 20 * 60_000,
                "date_ymd": "2026-12-18",
                "message_state": "ACTIVE",
                "is_deleted": False,
                "text": "Tea instead, see you at 3!",
                "attached_files": [],
                "reactions": [],
                "raw_message": {"text": "Tea instead, see you at 3!"},
            },
            {
                "logical_id": "gchat:dm_alice:m3",
                "content_sha256": "c" * 64,
                "message_id": "m3",
                "topic_id": "",
                "group_id": "DM alice",
                "group_slug": "dm_alice",
                "group_name": "",
                "group_kind": "dm",
                "sender_email": "alice@example.com",
                "sender_name": "Alice",
                "sender_type": "Human",
                "timestamp_epoch_ms": base + 86_400_000,
                "date_ymd": "2026-12-19",
                "message_state": "ACTIVE",
                "is_deleted": False,
                "text": "Great catching up!",
                "attached_files": [],
                "reactions": [],
                "raw_message": {"text": "Great catching up!"},
            },
        ]

    def test_threadPath(self) -> None:
        """Verify threadPath shards by last two characters of thread_id."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            st = gchat.ThreadStore(paths, account="operator@example.com")
            tp = st.threadPath("gcd_0123456789abcdef")
            self.assertTrue(
                tp.as_posix().endswith("threads/ef/gcd_0123456789abcdef.json")
            )

    def test_messageToEvent(self) -> None:
        """Verify messageToEvent emits duration-0 17-field QsEvent."""
        m = self._sampleMsgs()[1]
        m["tier"] = "S"
        m["significance"] = 100
        ev = gchat.ThreadStore.messageToEvent(
            m,
            "gcd_0123456789abcdef",
            account="operator@example.com",
            stitch_mode="gap_heuristic",
            gap_minutes=90.0,
        )
        self.assertEqual(ev["stream"], "gchat")
        self.assertEqual(ev["event_kind"], "gchat_message")
        self.assertEqual(ev["entity_ref"], "gcd_0123456789abcdef")
        self.assertEqual(ev["start_epoch_ms"], ev["end_epoch_ms"])
        self.assertEqual(ev["significance"], 100)
        self.assertEqual(ev["attrs"]["stitch_mode"], "gap_heuristic")
        self.assertIn("stitch:gap_heuristic", ev["tags"])
        payload = json.loads(ev["payload_json"])
        self.assertEqual(payload["content_sha256"], "b" * 64)

    def test_upsertGroup(self) -> None:
        """Verify union-merge, out-of-order backfill, and .pbl.gz day ledgers."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            st = gchat.ThreadStore(paths, account="operator@example.com")
            msgs = self._sampleMsgs()
            g_info = {"group_id": "DM alice", "group_slug": "dm_alice", "name": ""}

            r1 = st.upsertGroup(g_info, [msgs[2]], snapshot_id="s2")
            self.assertEqual(r1["threads_updated"], 1)
            self.assertEqual(r1["messages_added"], 1)

            r2 = st.upsertGroup(g_info, [msgs[0], msgs[1]], snapshot_id="s1")
            self.assertEqual(r2["messages_added"], 2)
            self.assertEqual(r2["index"]["group_count"], 1)
            self.assertEqual(r2["index"]["thread_count"], 2)
            self.assertEqual(r2["index"]["message_count"], 3)
            self.assertEqual(r2["index"]["day_count"], 2)

            pbl_p = st.day_ledger.dayPath("2026-12-18", "pbl.gz")
            self.assertTrue(pbl_p.is_file())
            ver = proto.EventFrameStore.verifyFile(pbl_p)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["frame_count"], 2)
            loaded = st.day_ledger.loadDay("2026-12-18", as_day_record=False)
            self.assertEqual(loaded[0]["start_epoch_ms"], loaded[0]["end_epoch_ms"])

    def test_upsertGroup_jsonl(self) -> None:
        """Verify optional day_format='jsonl' writes JSONL daily ledgers."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            st = gchat.ThreadStore(
                paths, account="operator@example.com", day_format="jsonl"
            )
            g_info = {"group_id": "DM alice", "group_slug": "dm_alice", "name": ""}
            st.upsertGroup(g_info, self._sampleMsgs()[:1], snapshot_id="s1")
            jl_p = st.day_ledger.dayPath("2026-12-18", "jsonl")
            self.assertTrue(jl_p.is_file())
            rows = st.day_ledger.loadDay("2026-12-18", as_day_record=False)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["stream"], "gchat")

    def test_rebuildIndex(self) -> None:
        """Verify rebuildIndex regenerates daily ledgers and index from threads."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            st = gchat.ThreadStore(paths, account="operator@example.com")
            g_info = {"group_id": "DM alice", "group_slug": "dm_alice", "name": ""}
            st.upsertGroup(g_info, self._sampleMsgs(), snapshot_id="s1")
            st.day_ledger.pruneDay("2026-12-18")
            st.indexPath().unlink()

            rebuilt = st.rebuildIndex()
            self.assertEqual(rebuilt["thread_count"], 2)
            self.assertEqual(rebuilt["message_count"], 3)
            self.assertEqual(rebuilt["day_count"], 2)
            self.assertEqual(
                len(st.day_ledger.loadDay("2026-12-18", as_day_record=False)), 2
            )

    def test_iterThreads(self) -> None:
        """Verify iterThreads yields all persisted stitched thread documents."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            st = gchat.ThreadStore(paths, account="operator@example.com")
            g_info = {"group_id": "DM alice", "group_slug": "dm_alice", "name": ""}
            st.upsertGroup(g_info, self._sampleMsgs(), snapshot_id="s1")
            threads = list(st.iterThreads())
            self.assertEqual(len(threads), 2)
            self.assertIsNotNone(st.loadThread(threads[0]["thread_id"]))

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps ThreadStore cleanly."""
        importlib.import_module("mxy.qs.takeout.gchat.ThreadStore")
        self.assertTrue(isinstance(gchat.ThreadStore, type))


if __name__ == "__main__":
    unittest.main()
