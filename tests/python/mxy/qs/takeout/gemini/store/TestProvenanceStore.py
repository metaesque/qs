#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.store.ProvenanceStore."""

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
from mxy.qs import takeout  # noqa: E402  # Attachment
from mxy.qs.takeout.gemini import model  # noqa: E402  # Chat, Prompt, Response, Turn
from mxy.qs.takeout.gemini import store  # noqa: E402  # ProvenanceStore


class TestProvenanceStore(unittest.TestCase):
    """Verify ProvenanceStore Option 1B methods, anomalies, and coverage."""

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
        idx: int,
        prompt_md: str,
        resp_md: str,
        source: str = "google_takeout",
        epoch: float = 1796654400.25,
        thinking: Any = None,
        **kw: Any,
    ) -> Any:
        """Build a deterministic Turn fixture for ProvenanceStore tests."""
        atts = kw.pop("attachments", None)
        return model.Turn(
            chat_id=chat_id,
            timestamp_iso="2026-12-06T20:00:00.250Z" if epoch > 0 else "",
            timestamp_utc="2026-12-06T20:00:00.250Z" if epoch > 0 else "",
            timestamp_epoch=epoch,
            date_ymd="2026-12-06",
            prompt=model.Prompt(prompt_md, attachments=atts),
            response=model.Response(resp_md),
            turn_index=idx,
            thinking_markdown=thinking,
            capture_source=source,
            **kw,
        )

    def test_cleanChatId(self) -> None:
        """Verify chat_id sanitization, path traversal rejection, and aliases."""
        cls = store.ProvenanceStore
        self.assertEqual(cls.cleanChatId("  Chat_01  "), "chat_01")
        self.assertEqual(cls.sanitize_chat_id("AB-12"), "ab-12")
        for invalid in ("", "../escape", "bad/slash", "a..b"):
            with self.assertRaises(ValueError):
                cls.cleanChatId(invalid)

        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            p_store = cls(paths=paths, account="wade")
            p_path = p_store.provPath("Chat_01")
            self.assertTrue(
                p_path.as_posix().endswith("chat_01/provenance/turns.json"),
                p_path.as_posix(),
            )
            self.assertEqual(p_path, p_store.provenance_path("Chat_01"))

    def test_intrinsicFlags(self) -> None:
        """Verify redaction, broken gear, stopwatch flags, and zero-blob snap."""
        att = takeout.Attachment(
            href="spec.txt", logical_name="spec.txt", size_bytes=1024
        )
        t_red = self._mkTurn(
            "c_f1",
            1,
            "IGH]\nAnalyze feeder protection curve across cold starts",
            "Summary:\n\n- .\n- Breaker verified.",
            source="google_takeout",
            attachments=[att],
        )
        flags = store.ProvenanceStore.intrinsicFlags(t_red, "google_takeout")
        for expected in (
            "broken_leading_gear",
            "takeout_citation_redacted",
            "missing_thinking",
        ):
            self.assertTrue(expected in flags, f"Missing {expected}: {flags}")

        snap = store.ProvenanceStore.buildSnapshot(
            t_red, recorded_at="2026-12-07T00:00:00Z", snapshot_id="snap_dec07"
        )
        self.assertTrue(snap["has_subsecond"])
        self.assertEqual(snap["attachment_count"], 1)
        self.assertTrue(
            "snap_dec07" in snap["snapshot_ids"], snap["snapshot_ids"]
        )

    def test_recordTurns(self) -> None:
        """Verify 3-source slot pairing, clipping detection, and revisions."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            p_store = store.ProvenanceStore(
                paths=paths,
                account="wade",
                clock_fn=lambda: "2026-12-07T08:00:00Z",
            )
            t_to = self._mkTurn(
                "c_3src",
                1,
                "[HIGH]\nVerify 800 VDC microgrid feeder protection",
                "Summary:\n\n- .\n- Solid-state breaker verified.",
                source="google_takeout",
            )
            t_live = self._mkTurn(
                "c_3src",
                1,
                "[HIGH]\nVerify 800 VDC microgrid feeder protection",
                "Summary:\n\n- ABB Infinitus 4us.\n- Solid-state breaker verified.",
                source="gemx_live",
                thinking="- Check breaker curve",
                sent_at_ms=1000,
                first_chunk_at_ms=2500,
                completed_at_ms=6500,
            )
            t_harv = self._mkTurn(
                "c_3src",
                1,
                "erify 800 VDC microgrid feeder protection",
                "Summary:\n\n- ABB Infinitus 4us.\n- Solid-state breaker verified.",
                source="gemx_harvest",
                epoch=0.0,
                thinking="- Check breaker curve",
            )
            p_store.recordTurns("c_3src", [t_to], snapshot_id="snap_1")
            p_store.recordTurns("c_3src", [t_live])
            res = p_store.recordTurns("c_3src", [t_harv])
            self.assertEqual(res["turn_count"], 1)
            self.assertEqual(len(res["sources_present"]), 3)

            doc = p_store.loadProv("c_3src")
            assert doc is not None
            slot = doc["turns"][0]
            self.assertTrue(
                "clipped_prompt_restored" in slot["anomaly_flags"],
                slot["anomaly_flags"],
            )
            self.assertTrue(
                "takeout_redaction_protected" in slot["anomaly_flags"],
                slot["anomaly_flags"],
            )
            harv_flags = slot["sources"]["gemx_harvest"]["anomaly_flags"]
            self.assertTrue("clipped_prompt" in harv_flags, harv_flags)

            t_live_v2 = self._mkTurn(
                "c_3src",
                1,
                "[HIGH]\nVerify 800 VDC microgrid feeder protection",
                "Updated live response revision.",
                source="gemx_live",
                thinking="- Revised step",
                sent_at_ms=1000,
                first_chunk_at_ms=2200,
                completed_at_ms=5200,
            )
            p_store.record_turns("c_3src", [t_live_v2])
            doc_v2 = p_store.load_chat_provenance("c_3src")
            assert doc_v2 is not None
            live_snap = doc_v2["turns"][0]["sources"]["gemx_live"]
            self.assertEqual(len(live_snap["prior_revisions"]), 1)
            self.assertTrue(
                "intra_source_revision" in live_snap["anomaly_flags"],
                live_snap["anomaly_flags"],
            )

    def test_accountCoverage(self) -> None:
        """Verify recordChat, recordBatch, and accountCoverage aggregation."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            p_store = store.ProvenanceStore(paths=paths, account="wade")
            c1 = model.Chat(
                "cov_1",
                account="wade",
                turns=[
                    self._mkTurn(
                        "cov_1", 1, "Prompt 1", "Resp 1", "google_takeout"
                    )
                ],
            )
            c2 = model.Chat(
                "cov_2",
                account="wade",
                turns=[
                    self._mkTurn("cov_2", 1, "Prompt 2", "Resp 2", "gemx_live")
                ],
            )
            self.assertEqual(p_store.recordBatch([c1, c2]), 2)
            p_store.recordTurns(
                "cov_1",
                [self._mkTurn("cov_1", 1, "Prompt 1", "Resp 1", "gemx_harvest")],
            )
            cov = p_store.accountCoverage()
            self.assertEqual(cov["tracked_chats"], 2)
            self.assertEqual(cov["multi_source_chats"], 1)
            self.assertEqual(cov["multi_source_turns"], 1)
            self.assertTrue((paths.dataDir() / ".gitignore").is_file())

    def test_loadProv(self) -> None:
        """Verify legacy helper aliases and Option 1B method caps."""
        t1 = self._mkTurn(
            "c_slot_alias",
            1,
            "[HIGH]\nVerify 800 VDC breaker curve",
            "Verified.",
            source="google_takeout",
        )
        snap = store.ProvenanceStore.build_source_snapshot(t1)
        slots = [
            {
                "turn_index": 1,
                "turn_id": t1.turn_id,
                "sources": {"google_takeout": snap},
                "anomaly_flags": [],
            }
        ]
        matched = store.ProvenanceStore._find_matching_slot(
            slots, set(), t1, 1, "gemx_live"
        )
        self.assertEqual(matched, 0)
        self.assertGreater(
            store.ProvenanceStore._best_slot_epoch(slots[0]), 0.0
        )
        ordered = store.ProvenanceStore._sort_and_index_slots(slots)
        self.assertEqual(len(ordered), 1)

        with tempfile.TemporaryDirectory() as tmp:
            p_store = store.ProvenanceStore(paths=self._makePaths(tmp))
            self.assertIsNone(p_store.loadProv("missing_chat"))


if __name__ == "__main__":
    unittest.main()
