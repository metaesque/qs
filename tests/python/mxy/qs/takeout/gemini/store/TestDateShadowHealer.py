#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.store.DateShadowHealer."""

import ast
import hashlib
import inspect
import json
from pathlib import Path
import sys
import tempfile
from typing import Any
from unittest import mock
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[7]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths
from mxy.core import workspace  # noqa: E402  # GeminiTokenCounter
from mxy.qs import takeout  # noqa: E402  # Attachment
from mxy.qs.takeout.gemini import model, store  # noqa: E402  # Chat, Prompt, Response, Turn, DateShadowHealer, ProvenanceStore


class TestDateShadowHealer(unittest.TestCase):
    """Verify content-aligned harvest date-shadow detection, healing, and sims."""

    @classmethod
    def setUpClass(cls) -> None:
        """Bind an offline byte-estimate token counter for sub-ms fixtures."""
        fast = workspace.GeminiTokenCounter(
            projects_root=Path("/nonexistent"),
            home_dir=Path("/nonexistent"),
            environ={},
        )
        cls._tok_patches = [
            mock.patch.object(workspace.GeminiTokenCounter, attr, return_value=fast)
            for attr in ("getDefault", "get_default")
            if hasattr(workspace.GeminiTokenCounter, attr)
        ]
        for p in cls._tok_patches:
            p.start()

    @classmethod
    def tearDownClass(cls) -> None:
        """Restore the default GeminiTokenCounter singleton seam."""
        for p in cls._tok_patches:
            p.stop()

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
        ymd: str,
        epoch: float,
        source: str,
        idx: int = 1,
    ) -> Any:
        """Build a deterministic Turn fixture for DateShadowHealer tests."""
        iso = f"{ymd}T14:30:00Z" if epoch > 0.0 else ""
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

    def test_healTurns_shifted(self) -> None:
        """Heal harvest fallback dates across shifted Takeout turn indices."""
        healer = store.DateShadowHealer
        cid = "c_shadow_01"
        to_t1 = self._mkTurn(
            cid, "Establish baseline 800 VDC busbar ampacity limits",
            "Takeout reply 1", ymd="2026-12-01", epoch=1796135400.0,
            source="google_takeout", idx=1,
        )
        to_t2 = self._mkTurn(
            cid, "Verify solid-state breaker trip coordination curve",
            "Takeout reply 2", ymd="2026-12-02", epoch=1796221800.0,
            source="google_takeout", idx=2,
        )
        inter_chat = model.Chat(cid, account="wade", turns=[to_t1, to_t2])
        harv_shifted = self._mkTurn(
            cid, "erify solid-state breaker trip coordination curve",
            "Rich DOM breaker table", ymd="2026-12-16", epoch=0.0,
            source="gemx_harvest", idx=1,
        )
        old_tid = harv_shifted.turn_id
        shadows = healer.findShadows([harv_shifted], inter_chat=inter_chat)
        self.assertEqual(len(shadows), 1)
        self.assertEqual(shadows[0]["shadow_ymd"], "2026-12-16")
        self.assertEqual(shadows[0]["healed_ymd"], "2026-12-02")
        healed_turns, receipts = healer.heal_turns(
            [harv_shifted], inter_chat=inter_chat
        )
        self.assertEqual(len(receipts), 1)
        healed = healed_turns[0]
        self.assertEqual(healed.date_ymd, "2026-12-02")
        self.assertEqual(healed.timestamp_utc, "2026-12-02T14:30:00Z")
        self.assertEqual(healed.timestamp_epoch, 1796221800.0)
        self.assertNotEqual(healed.turn_id, old_tid)
        self.assertEqual(healer.find_shadows(healed_turns, inter_chat=inter_chat), [])

    def test_healTurns_provenance(self) -> None:
        """Heal harvest fallback dates from ProvenanceStore without CAS touch."""
        healer = store.DateShadowHealer
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            cas_dir = paths.streamCasDir(qs.Paths.STREAM_GEMINI)
            cas_dir.mkdir(parents=True, exist_ok=True)
            cas_file = cas_dir / "cells.jsonl.gz"
            cas_file.write_bytes(b"immutable-cas-payload")
            cas_sha = hashlib.sha256(cas_file.read_bytes()).hexdigest()
            pstore = store.ProvenanceStore(paths=paths, account="wade")
            to_turn = self._mkTurn(
                "c_prov", "Calculate Venlo greenhouse CHP heat recovery",
                "Flattened Takeout prose", ymd="2026-11-28",
                epoch=1795876200.0, source="google_takeout", idx=1,
            )
            pstore.recordTurns("c_prov", [to_turn], snapshot_id="snap_nov")
            prov_doc = pstore.loadProv("c_prov")
            harv_turn = self._mkTurn(
                "c_prov", "Calculate Venlo greenhouse CHP heat recovery",
                "Rich harvested Markdown table", ymd="2026-12-16",
                epoch=0.0, source="gemx_harvest", idx=1,
            )
            healed_turns, receipts = healer.healTurns(
                [harv_turn], inter_chat=None, prov_doc=prov_doc
            )
            self.assertEqual(len(receipts), 1)
            self.assertEqual(receipts[0]["source"], "provenance_takeout")
            self.assertEqual(healed_turns[0].date_ymd, "2026-11-28")
            self.assertEqual(hashlib.sha256(cas_file.read_bytes()).hexdigest(), cas_sha)

    def test_syncInterChat(self) -> None:
        """Preserve extra Takeout turns and replace cleaned DOM responses."""
        healer = store.DateShadowHealer
        cid = "c_sync_pair"
        to_t1 = self._mkTurn(
            cid, "Turn one prompt architecture", "Takeout T1",
            ymd="2026-12-03", epoch=1796308200.0, source="google_takeout", idx=1,
        )
        to_t2 = self._mkTurn(
            cid, "Turn two prompt dunder check", "seed.txt\nFix **init**.",
            ymd="2026-12-03", epoch=1796308500.0, source="gemx_live", idx=2,
        )
        inter_chat = model.Chat(cid, account="wade", turns=[to_t1, to_t2])
        rep_t2 = self._mkTurn(
            cid, "Turn two prompt dunder check", "Fix __init__.",
            ymd="2026-12-16", epoch=0.0, source="gemx_harvest", idx=1,
        )
        rep_mirror = model.Chat(cid, account="wade", turns=[rep_t2])
        merged = healer.syncInterChat(
            "wade", rep_mirror, inter_chat,
            clean_turn_fn=store.MirrorHygieneRepairer._cleanTurnHygiene,
        )
        self.assertEqual(len(merged.turns), 2)
        self.assertEqual(merged.turns[0].date_ymd, "2026-12-03")
        self.assertEqual(merged.turns[1].date_ymd, "2026-12-03")
        self.assertEqual(merged.turns[1].response.markdown, "Fix __init__.")

    def test_buildSimState(self) -> None:
        """Overlay simulated mirror and intermediary chats without disk paths."""
        healer = store.DateShadowHealer
        c_orig = model.Chat("c_sim", account="wade", turns=[])
        c_sim_m = model.Chat("c_sim", account="wade", title="Sim M", turns=[])
        c_sim_i = model.Chat("c_sim", account="wade", title="Sim I", turns=[])
        sim_i, sim_m = healer.build_sim_state(
            {"c_sim": c_orig}, {"c_sim": (Path("/tmp/c_sim"), c_orig)},
            {"c_sim": {"mirror_chat": c_sim_m, "inter_chat": c_sim_i, "simulated": True}},
        )
        self.assertIs(sim_i["c_sim"], c_sim_i)
        self.assertIsNone(sim_m["c_sim"][0])
        self.assertIs(sim_m["c_sim"][1], c_sim_m)

    def test_normTurnHashes_replay(self) -> None:
        """Match normalized prompt and response hashes across gear and CRLF."""
        healer = store.DateShadowHealer
        t_a = self._mkTurn(
            "c_h",
            "[HIGH]\nAudit feeder breaker",
            "Line 1\r\nLine 2\n",
            ymd="2026-12-16",
            epoch=1797400000.0,
            source="gemx_live",
            idx=1,
        )
        t_b = self._mkTurn(
            "c_h",
            "Audit feeder breaker\n[WMC-KV t=1 pin=abcdef]",
            "Line 1\nLine 2",
            ymd="2026-12-16",
            epoch=1797400300.0,
            source="gemx_live",
            idx=2,
        )
        self.assertEqual(healer.normTurnHashes(t_a), healer.norm_turn_hashes(t_b))
        self.assertTrue(healer.normTurnHashes(t_a)[0])

    def test_findContentMatch_replay(self) -> None:
        """Find existing turn by normalized hashes regardless of turn_id."""
        healer = store.DateShadowHealer
        t1 = self._mkTurn(
            "c_m", "Prompt alpha", "Resp alpha", ymd="2026-12-16",
            epoch=1797400000.0, source="gemx_live", idx=1,
        )
        t_dup = self._mkTurn(
            "c_m", "Prompt alpha", "Resp alpha", ymd="2026-12-16",
            epoch=1797400900.0, source="gemx_live", idx=5,
        )
        t_other = self._mkTurn(
            "c_m", "Prompt beta", "Resp beta", ymd="2026-12-16",
            epoch=1797400950.0, source="gemx_live", idx=6,
        )
        self.assertIs(healer.findContentMatch([t1], t_dup), t1)
        self.assertIsNone(healer.find_content_match([t1], t_other))

    def test_findGhostDuplicates_trailing(self) -> None:
        """Detect adjacent and trailing ghosts while keeping richer timings."""
        healer = store.DateShadowHealer
        t1 = self._mkTurn(
            "c_g", "Prompt one", "Resp one", ymd="2026-12-16",
            epoch=1797400000.0, source="gemx_live", idx=1,
        )
        t1.thought_duration_sec = 9.5
        t1.sent_at_ms, t1.completed_at_ms = 1000, 6000
        t2 = self._mkTurn(
            "c_g", "Prompt two", "Resp two", ymd="2026-12-16",
            epoch=1797400100.0, source="gemx_live", idx=2,
        )
        t3_ghost = self._mkTurn(
            "c_g", "Prompt one", "Resp one", ymd="2026-12-16",
            epoch=1797400200.0, source="gemx_live", idx=3,
        )
        t3_ghost.thought_duration_sec = 0.0
        slots = [
            {"dir_slot": 1, "dir_name": "001", "turn": t1},
            {"dir_slot": 2, "dir_name": "002", "turn": t2},
            {"dir_slot": 3, "dir_name": "003", "turn": t3_ghost},
        ]
        dups = healer.findGhostDuplicates(slots)
        self.assertEqual(len(dups), 1)
        self.assertEqual(dups[0]["dup_slot"], 3)
        self.assertEqual(dups[0]["kept_slot"], 1)
        self.assertEqual(dups[0]["reason"], "trailing_ghost_duplicate")

    def test_collapseTurns_suffix(self) -> None:
        """Collapse leading and trailing shifted suffix-duplicates without loss."""
        healer = store.DateShadowHealer
        base = [
            self._mkTurn(
                "c_inf", f"Design step {i:02d} thermal loop specification",
                f"Verified step {i:02d} response payload.", ymd="2026-12-17",
                epoch=1797500000.0 + i * 60, source="gemx_live", idx=i,
            )
            for i in range(1, 7)
        ]
        base[3].thought_duration_sec = 0.0
        dup_tail = [
            self._mkTurn(
                "c_inf", f"Design step {i:02d} thermal loop specification with expanded detail",
                f"Verified step {i:02d} response payload.", ymd="2026-12-17",
                epoch=0.0, source="gemx_harvest", idx=i + 3,
            )
            for i in (4, 5, 6)
        ]
        dup_tail[0].thinking_markdown = "- Full reasoning trace"
        dup_tail[0].thought_duration_sec = 14.5
        dup_tail[0].sent_at_ms, dup_tail[0].completed_at_ms = 2000, 9500
        dup_tail[0].prompt.attachments.append(
            takeout.Attachment(href="spec.pdf", logical_name="spec.pdf")
        )
        collapsed, dups = healer.collapseTurns([*base, *dup_tail])
        self.assertEqual(len(collapsed), 6)
        self.assertEqual(len(dups), 3)
        self.assertTrue(all(d["reason"] == "shifted_suffix_duplicate" for d in dups))
        self.assertTrue("expanded detail" in collapsed[3].prompt.markdown)
        self.assertEqual(collapsed[3].thinking_markdown, "- Full reasoning trace")
        self.assertEqual(collapsed[3].thought_duration_sec, 14.5)
        self.assertEqual(collapsed[3].sent_at_ms, 2000)
        self.assertEqual(collapsed[3].prompt.attachmentNames(), ["spec.pdf"])

        lead_collapsed, lead_dups = healer.collapse_turns([*dup_tail, *base])
        self.assertEqual(len(lead_collapsed), 6)
        self.assertEqual(len(lead_dups), 3)
        self.assertTrue("step 01" in lead_collapsed[0].prompt.markdown)
        self.assertEqual(lead_collapsed[3].thought_duration_sec, 14.5)

    def test_archiveGhostSlots_dryrun(self) -> None:
        """Preview ghost archival on dry_run and move folders on apply."""
        healer = store.DateShadowHealer
        with tempfile.TemporaryDirectory() as tmp:
            m_dir = Path(tmp).resolve() / "c_arch"
            d2 = m_dir / "turns" / "002"
            d2.mkdir(parents=True)
            (d2 / "prompt.md").write_text("Prompt\n", encoding="utf-8")
            ghosts = [{"dup_slot": 2, "kept_slot": 1, "dup_dir_name": "002"}]

            dry = healer.archiveGhostSlots(m_dir, ghosts, dry_run=True)
            self.assertEqual(len(dry), 1)
            self.assertFalse(dry[0]["archived"])
            self.assertTrue(d2.is_dir())
            self.assertFalse((m_dir / "_ghost_archive").exists())

            applied = healer.archive_ghost_slots(m_dir, ghosts, dry_run=False)
            self.assertEqual(len(applied), 1)
            self.assertTrue(applied[0]["archived"])
            self.assertFalse(d2.exists())
            arch_p = Path(applied[0]["archive_dir"])
            self.assertTrue((arch_p / "prompt.md").is_file())

    def test_archiveGhostSlots_provenance(self) -> None:
        """Prune stale shifted provenance/turns.json slots while keeping sources."""
        healer = store.DateShadowHealer
        with tempfile.TemporaryDirectory() as tmp:
            m_dir = Path(tmp).resolve() / "c_prov_prune"
            (m_dir / "turns" / "003").mkdir(parents=True)
            prov_p = m_dir / "provenance" / "turns.json"
            prov_p.parent.mkdir(parents=True)
            prov_p.write_text(
                json.dumps({
                    "chat_id": "c_prov_prune",
                    "turns": {
                        "1": {"turn_index": 1, "sources": {"gemx_live": {"prompt_sha256": "a"}}},
                        "2": {"turn_index": 2, "sources": {"gemx_live": {"prompt_sha256": "b"}}},
                        "3": {"turn_index": 3, "sources": {"gemx_harvest": {"prompt_sha256": "b"}}},
                    },
                }),
                encoding="utf-8",
            )
            ghosts = [{"dup_slot": 3, "kept_slot": 2, "dup_dir_name": "003", "reason": "shifted_suffix_duplicate"}]
            healer.archiveGhostSlots(m_dir, ghosts, dry_run=False, valid_turn_count=2)
            pruned_doc = json.loads(prov_p.read_text(encoding="utf-8"))
            self.assertEqual(sorted(pruned_doc["turns"].keys()), ["1", "2"])
            self.assertTrue("gemx_harvest" in pruned_doc["turns"]["2"]["sources"])

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify DateShadowHealer respects <=650L class and <=65L method caps."""
        src = Path(
            inspect.getsourcefile(store.DateShadowHealer) or ""
        ).read_text(encoding="utf-8")
        tree = ast.parse(src)
        pub_methods = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 650, node.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 65, node.name)
                if not node.name.startswith("_"):
                    pub_methods += 1
        self.assertLessEqual(pub_methods, 12)


if __name__ == "__main__":
    unittest.main()
