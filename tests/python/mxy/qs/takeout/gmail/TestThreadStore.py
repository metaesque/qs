#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gmail.ThreadStore."""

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
from mxy.qs.takeout import gmail  # noqa: E402  # ThreadStore


class TestThreadStore(unittest.TestCase):
    """Verify Tier-2 Gmail thread union-merging and .pbl.gz QsEvent ledgers."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths root inside a resolved temp directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _sampleMsgs() -> list:
        """Build a 2-message human thread across two days."""
        return [
            {
                "content_sha256": "a" * 64,
                "message_id": "<m1@example.com>",
                "in_reply_to": "",
                "gm_thrid": "1800001234",
                "gm_labels": ["Inbox", "Work"],
                "subject": "Greenhouse loop",
                "from_header": "Alice <alice@example.com>",
                "to_header": "operator@example.com",
                "timestamp_epoch_ms": 1797600000000,
                "date_ymd": "2026-12-18",
                "text_body": "Should we size the loop for 1.8 MW?",
                "headers": {},
                "attachments": [],
                "extracted_count": 0,
                "extracted_bytes": 0,
            },
            {
                "content_sha256": "b" * 64,
                "message_id": "<m2@example.com>",
                "in_reply_to": "<m1@example.com>",
                "gm_thrid": "1800001234",
                "gm_labels": ["[Gmail]/Sent Mail"],
                "subject": "Re: Greenhouse loop",
                "from_header": "Wade Holst <operator@example.com>",
                "to_header": "alice@example.com",
                "timestamp_epoch_ms": 1797686400000,
                "date_ymd": "2026-12-19",
                "text_body": (
                    "Yes, 1.8 MW keeps us cleanly under the 2 MW cap.\n\n"
                    "On Fri Alice wrote:\n"
                    "> Should we size the loop for 1.8 MW?\n"
                ),
                "headers": {},
                "attachments": [{"filename": "loop.pdf", "size_bytes": 8192}],
                "extracted_count": 1,
                "extracted_bytes": 8192,
            },
        ]

    def test_resolveThreadId(self) -> None:
        """Verify resolveThreadId prefers X-GM-THRID and hashes fallback."""
        cls = gmail.ThreadStore
        self.assertEqual(cls.resolveThreadId({"gm_thrid": "1800099"}), "1800099")
        fb = cls.resolveThreadId({"message_id": "<solo@example.com>"})
        self.assertTrue(fb.startswith("thr_"))
        self.assertEqual(len(fb), 20)

    def test_threadPath(self) -> None:
        """Verify threadPath shards by last 2 characters of thread_id."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            st = gmail.ThreadStore(paths, account="operator@example.com")
            tp = st.threadPath("1800001234")
            self.assertTrue(
                tp.as_posix().endswith("threads/34/1800001234.json")
            )

    def test_messageToEvent(self) -> None:
        """Verify messageToEvent maps enriched message to 17-field QsEvent."""
        enriched = gmail.EmailClassifier.enrichThread(self._sampleMsgs())
        ev = gmail.ThreadStore.messageToEvent(
            enriched[1], "1800001234", account="operator@example.com"
        )
        self.assertEqual(ev["stream"], "gmail")
        self.assertEqual(ev["event_kind"], "gmail_message")
        self.assertEqual(ev["entity_ref"], "1800001234")
        self.assertEqual(ev["significance"], 100)
        self.assertEqual(ev["actor"], "operator@example.com")
        self.assertEqual(ev["start_epoch_ms"], ev["end_epoch_ms"])
        self.assertEqual(ev["attrs"]["tier"], "S")
        self.assertEqual(ev["attrs"]["tier_label"], "authored_human")
        self.assertEqual(ev["attrs"]["exchange_count"], "1")
        payload = json.loads(ev["payload_json"])
        self.assertEqual(len(payload["exchange_units"]), 1)
        self.assertEqual(
            payload["exchange_units"][0]["stimulus_text"],
            "Should we size the loop for 1.8 MW?",
        )

    def test_upsertMessages(self) -> None:
        """Verify upsertMessages persists threads, .pbl.gz days, and index."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            st = gmail.ThreadStore(paths, account="operator@example.com")
            msgs = self._sampleMsgs()

            # Snapshot 1 ingests reply first; Snapshot 2 backfills parent.
            r1 = st.upsertMessages([msgs[1]], snapshot_id="20261219-000000")
            self.assertEqual(r1["threads_updated"], 1)
            self.assertEqual(r1["messages_added"], 1)

            r2 = st.upsertMessages([msgs[0]], snapshot_id="20261218-000000")
            self.assertEqual(r2["messages_added"], 1)
            self.assertEqual(r2["index"]["thread_count"], 1)
            self.assertEqual(r2["index"]["message_count"], 2)
            self.assertEqual(r2["index"]["day_count"], 2)
            self.assertEqual(r2["index"]["exchange_units_total"], 1)

            thread = st.loadThread("1800001234")
            assert thread is not None
            self.assertEqual(thread["message_count"], 2)
            self.assertEqual(
                thread["snapshot_ids"], ["20261218-000000", "20261219-000000"]
            )
            self.assertEqual(
                len(thread["messages"][1]["exchange_units"]), 1
            )

            pbl_p = st.day_ledger.dayPath("2026-12-19", "pbl.gz")
            self.assertTrue(pbl_p.is_file())
            ver = proto.EventFrameStore.verifyFile(pbl_p)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["frame_count"], 1)

    def test_rebuildIndex(self) -> None:
        """Verify rebuildIndex regenerates .pbl.gz days and index from disk."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            st = gmail.ThreadStore(paths, account="operator@example.com")
            st.upsertMessages(self._sampleMsgs(), snapshot_id="s1")
            st.day_ledger.pruneDay("2026-12-18")
            st.indexPath().unlink()

            rebuilt = st.rebuildIndex()
            self.assertEqual(rebuilt["thread_count"], 1)
            self.assertEqual(rebuilt["message_count"], 2)
            self.assertEqual(rebuilt["day_count"], 2)
            loaded = st.day_ledger.loadDay("2026-12-18", as_day_record=False)
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0]["attrs"]["tier"], "A")

    def test_iterThreads(self) -> None:
        """Verify iterThreads yields all persisted thread documents."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            st = gmail.ThreadStore(paths, account="operator@example.com")
            st.upsertMessages(self._sampleMsgs(), snapshot_id="s1")
            all_threads = list(st.iterThreads())
            self.assertEqual(len(all_threads), 1)
            self.assertEqual(all_threads[0]["thread_id"], "1800001234")

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps ThreadStore cleanly."""
        importlib.import_module("mxy.qs.takeout.gmail.ThreadStore")
        self.assertTrue(isinstance(gmail.ThreadStore, type))


if __name__ == "__main__":
    unittest.main()
