#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.store.IntermediaryStore."""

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

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import proto  # noqa: E402  # DayLedgerAdapter
from mxy.qs.takeout.gemini import model  # noqa: E402  # Chat, Prompt, Response, Turn
from mxy.qs.takeout.gemini import store  # noqa: E402  # ChatSyncAuditor, IntermediaryStore


class TestIntermediaryStore(unittest.TestCase):
    """Verify IntermediaryStore union merges, day ledgers, and paths."""

    @staticmethod
    def _makePaths(tmp_dir: str) -> Any:
        """Create isolated Paths inside a resolved temporary workspace."""
        root = Path(tmp_dir).resolve() / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _mkTurn(
        chat_id: str,
        prompt_md: str,
        resp_md: str,
        ymd: str = "2026-12-01",
        epoch: float = 1796166000.0,
        source: str = "google_takeout",
        idx: int = 1,
    ) -> Any:
        """Build a deterministic Turn fixture for IntermediaryStore tests."""
        iso = f"{ymd}T12:00:00Z" if epoch > 0 else ""
        return model.Turn(
            chat_id=chat_id,
            timestamp_iso=iso,
            timestamp_utc=iso,
            timestamp_epoch=epoch,
            date_ymd=ymd,
            prompt=model.Prompt(prompt_md),
            response=model.Response(resp_md),
            turn_index=idx,
            capture_source=source,
        )

    def test_isValidYmd(self) -> None:
        """Validate YYYY-MM-DD checks, sharding, and path guards."""
        cls = store.IntermediaryStore
        self.assertTrue(cls.isValidYmd("2026-12-08"))
        self.assertFalse(cls.isValidYmd("0000-00-00"))
        self.assertFalse(cls.is_valid_ymd("2026/12/08"))
        self.assertEqual(cls.chatShard("X"), "x_")
        self.assertEqual(cls.chat_shard("AbCd12"), "ab")
        self.assertTrue(cls.utcNowIso().endswith("Z"))

        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            with self.assertRaises(ValueError):
                cls(paths, "   ")
            istore = cls(paths, "wade")
            self.assertEqual(istore.chatsDir(), istore.chats_dir())
            self.assertEqual(istore.daysDir(), istore.days_dir())
            self.assertEqual(istore.indexPath(), istore.index_path())
            self.assertTrue(
                istore.chatPath("Ab12").as_posix().endswith("chats/ab/ab12.json")
            )
            self.assertTrue(
                istore.dayPath("2026-12-01")
                .as_posix()
                .endswith("days/2026/2026-12-01.jsonl")
            )
            for bad_cid in ("", "../escape", "nested/id"):
                with self.assertRaises(ValueError):
                    istore.chatPath(bad_cid)
            with self.assertRaises(ValueError):
                istore.dayPath("bad-date")

    def test_upsertChats(self) -> None:
        """Verify monotonic chat merge, date migration pruning, and index."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            t_harv = self._mkTurn(
                "c_mig",
                "[HIGH]\nDesign 800 VDC busway",
                "Rich DOM table response",
                ymd="2026-12-05",
                epoch=0.0,
                source="gemx_harvest",
            )
            c_harv = model.Chat(
                "c_mig", turns=[t_harv], capture_source="gemx_harvest"
            )
            r1 = istore.upsertChats([c_harv], snapshot_id="harv_1")
            self.assertEqual(r1["chats_created"], 1)
            self.assertEqual(len(istore.loadDayRecords("2026-12-05")), 1)

            t_to = self._mkTurn(
                "c_mig",
                "[HIGH]\nDesign 800 VDC busway",
                "Flattened takeout response",
                ymd="2026-12-01",
                epoch=1796166000.0,
                source="google_takeout",
            )
            r2 = istore.upsert_chats_and_events(
                [model.Chat("c_mig", turns=[t_to])], snapshot_id="snap_1"
            )
            self.assertEqual(r2["chats_updated"], 1)
            self.assertEqual(r2["days_pruned"], 1)
            self.assertEqual(istore.loadDayRecords("2026-12-05"), [])
            self.assertEqual(len(istore.loadDayRecords("2026-12-01")), 1)

            loaded = istore.loadChat("c_mig")
            assert loaded is not None
            self.assertEqual(loaded.account, "wade")
            self.assertEqual(len(list(istore.iterChats())), 1)
            idx = istore.loadIndex()
            assert idx is not None
            self.assertEqual(idx["ingested_snapshots"], ["harv_1", "snap_1"])

    def test_upsertSnapshot(self) -> None:
        """Verify upsertSnapshot union-merges canvas events and upgrades text."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            ev_short = {
                "event_id": "ev_1",
                "event_type": "canvas_created",
                "date_ymd": "2026-12-02",
                "timestamp_epoch": 1796250000.0,
                "timestamp_utc": "2026-12-02T12:00:00Z",
                "content_markdown": "Short",
            }
            istore.upsertSnapshot(
                {"snapshot_id": "s1", "chats": [], "events": [ev_short]}
            )
            ev_long = {**ev_short, "content_markdown": "Expanded canvas body"}
            istore.upsert_snapshot_result(
                {"snapshot_id": "s2", "chats": [], "events": [ev_long]}
            )
            evs = istore.loadEvents()
            self.assertEqual(len(evs), 1)
            self.assertEqual(evs[0]["content_markdown"], "Expanded canvas body")
            self.assertEqual(evs[0]["snapshot_ids"], ["s1", "s2"])
            idx = istore.loadIndex()
            assert idx is not None
            self.assertEqual(idx["totals"]["canvas_count"], 1)

    def test_rebuildIndex(self) -> None:
        """Verify rebuildIndex regenerates deleted days and clearStore wipes."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            c1 = model.Chat(
                "c_reb",
                account="wade",
                turns=[self._mkTurn("c_reb", "Ping", "Pong", ymd="2026-12-03")],
            )
            istore.upsertChats([c1], snapshot_id="s_reb")
            (istore.dayPath("2026-12-03")).unlink()
            self.assertEqual(istore.loadDayRecords("2026-12-03"), [])

            rebuilt = istore.rebuildIndex()
            self.assertEqual(rebuilt["totals"]["chat_count"], 1)
            self.assertEqual(len(istore.loadDayRecords("2026-12-03")), 1)

            istore.clearStore()
            self.assertIsNone(istore.loadIndex())
            self.assertIsNone(istore.loadChat("c_reb"))
            self.assertEqual(istore.loadEvents(), [])

    def test_auditConflicts(self) -> None:
        """Verify auditConflicts repairs mirror-only chats and renders report."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            m_dir = paths.chatMirrorsDir("wade") / "c_m1"
            m_chat = model.Chat(
                "c_m1",
                account="wade",
                turns=[self._mkTurn("c_m1", "Hello", "World", source="gemx_live")],
                capture_source="gemx_live",
            )
            store.ChatSyncAuditor.syncMirrorDir(m_dir, m_chat)
            rep_res = istore.auditConflicts(repair=True)
            self.assertEqual(rep_res["repaired_chat_count"], 1)
            self.assertIsNotNone(istore.loadChat("c_m1"))
            report = istore.formatAuditReport(rep_res)
            self.assertTrue(
                "Account=wade" in report,
                f"Unexpected report head: {report[:120]!r}",
            )

    def test_loadDayRecords_pbl(self) -> None:
        """Verify IntermediaryStore dual-reads and counts .pbl.gz day ledgers."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            turn = self._mkTurn("c_pb", "Binary prompt", "Binary resp", ymd="2026-12-09")
            chat = model.Chat("c_pb", account="wade", turns=[turn])
            rec = istore._turnToDayRecord(chat, turn.toDict())
            adapter = proto.DayLedgerAdapter(
                istore.daysDir(), stream=qs.Paths.STREAM_GEMINI, account="wade"
            )
            adapter.writeDay("2026-12-09", [rec], fmt="pbl.gz")
            loaded = istore.loadDayRecords("2026-12-09")
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0]["chat_id"], "c_pb")
            self.assertEqual(istore._countDayFiles(), 1)


if __name__ == "__main__":
    unittest.main()
