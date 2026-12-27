#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.store.MirrorHygieneRepairer."""

import ast
import hashlib
import inspect
import json
import os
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
from mxy.qs.takeout.gemini import catalog, model, store  # noqa: E402  # SyncAuditor, Chat, Prompt, Response, Turn, ChatMirrorStore, IntermediaryStore, MirrorHygieneRepairer, MirrorStore


class TestMirrorHygieneRepairer(unittest.TestCase):
    """Verify O(1) turn lookups, slot-shift repair, chip stripping, and dunders."""

    @classmethod
    def setUpClass(cls) -> None:
        """Bind an offline byte-estimate token counter to avoid 4s tokenizer load."""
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
        """Create isolated Paths inside a canonical resolved temporary root."""
        root = Path(tmp_dir).resolve() / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char diagnostic string for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[ : 120]!r})"

    def test_archivedTurnNums(self) -> None:
        """Verify stat-cached O(1) turn lookups invalidate on os.utime and skip hydration."""
        rep = store.MirrorHygieneRepairer
        rep.clearTurnCache()
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            m_store = store.ChatMirrorStore(paths=paths, account="wade")
            m_store.archiveTurn(
                {
                    "chat_id": "c_fast01", "turn_index": 1,
                    "prompt_markdown": "Turn 1 prompt", "response_markdown": "Turn 1 reply",
                }
            )
            m_store.archiveTurn(
                {
                    "chat_id": "c_fast01", "turn_index": 3,
                    "prompt_markdown": "Turn 3 prompt", "response_markdown": "Turn 3 reply",
                }
            )
            istore = store.IntermediaryStore(paths, "wade")
            to_turns = [
                model.Turn(
                    chat_id="c_to_only", timestamp_iso=f"2026-12-10T10:0{i}:00Z",
                    timestamp_utc=f"2026-12-10T10:0{i}:00Z",
                    timestamp_epoch=1796896800.0 + i * 60, date_ymd="2026-12-10",
                    prompt=model.Prompt(f"Takeout prompt {i}"),
                    response=model.Response(f"Takeout reply {i}"), turn_index=i,
                )
                for i in (1, 2)
            ]
            istore.upsertChats([model.Chat("c_to_only", account="wade", turns=to_turns)])
            with (
                mock.patch.object(model.Chat, "fromDict", side_effect=AssertionError("hydrated Chat")),
                mock.patch.object(model.Turn, "fromDict", side_effect=AssertionError("hydrated Turn")),
            ):
                self.assertEqual(rep.archivedTurnNums(paths, "c_fast01"), [1, 3])
                self.assertEqual(rep.archived_turn_nums(paths, "c_fast01", account="wade"), [1, 3])
                t_dir = m_store.chatMirrorDir("c_fast01") / "turns"
                (t_dir / "004").mkdir()
                st = t_dir.stat()
                os.utime(t_dir, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000))
                self.assertEqual(rep.archivedTurnNums(paths, "c_fast01", account="wade"), [1, 3, 4])
                self.assertEqual(rep.archivedTurnNums(paths, "c_to_only", account="wade"), [1, 2])
                self.assertEqual(rep.archivedTurnNums(paths, "missing_chat"), [])

    def test_hudTurnStatus(self) -> None:
        """Verify HUD T{k}/{N} status badges, gap detection, and completion."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            m_store = store.MirrorStore(paths=paths, account="wade")
            for idx in (1, 3):
                m_store.archiveTurn(
                    {
                        "chat_id": "c_hud", "turn_index": idx,
                        "prompt_markdown": f"Prompt {idx}", "response_markdown": f"Reply {idx}",
                    }
                )
            gapped = m_store.hudTurnStatus("c_hud", expected_total=4)
            self.assertEqual(gapped["badge"], "T2/4")
            self.assertEqual(gapped["missing_turns"], [2, 4])
            self.assertTrue(gapped["has_gaps"])
            self.assertFalse(gapped["complete"])
            for idx in (2, 4):
                m_store.archiveTurn(
                    {
                        "chat_id": "c_hud", "turn_index": idx,
                        "prompt_markdown": f"Prompt {idx}", "response_markdown": f"Reply {idx}",
                    }
                )
            full = m_store.hud_turn_status("c_hud")
            self.assertEqual(full["badge"], "T4/4")
            self.assertEqual(full["missing_turns"], [])
            self.assertTrue(full["complete"])

    def test_stripChipLines(self) -> None:
        """Strip standalone leaked attachment chips while preserving code fences."""
        rep = store.MirrorHygieneRepairer
        raw_md = "\n".join([
            "seed_qs_pack.txt", "TXT", "AGENTS (1).md", "",
            "Clean intro paragraph.", "```text", "seed_qs_pack.txt",
            "AGENTS (1).md", "```", "bundle_notes.pdf", "24.5 KB", "Closing line.",
        ])
        cleaned, removed = rep.stripChipLines(
            raw_md, chip_names=("seed_qs_pack.txt", "AGENTS.md")
        )
        self.assertEqual(removed, ["seed_qs_pack.txt", "AGENTS (1).md", "bundle_notes.pdf"])
        self.assertTrue(cleaned.startswith("Clean intro paragraph.\n"), self._diag(cleaned, "Clean intro paragraph."))
        fenced = "```text\nseed_qs_pack.txt\nAGENTS (1).md\n```"
        self.assertTrue(fenced in cleaned, self._diag(cleaned, fenced))
        self.assertTrue("24.5 KB" not in cleaned, self._diag(cleaned, "24.5 KB", want=False))

    def test_restoreDunders(self) -> None:
        """Restore corrupted dunders without corrupting ordinary English bold."""
        rep = store.MirrorHygieneRepairer
        sample = "\n".join([
            "We checked **all** items and **new** metrics in **main** prose.",
            "Restored (**init**, **all**, **getattr**) and pkg.**all** = ['A'].",
            "Check '**name**' == '**main**' and `obj.**dict**` inline.",
            "```python", "class Box:", "    **all** = ['Box']",
            "    def **init**(self) -> None:", "        pass", "```",
        ])
        fixed, tokens = rep.restoreDunders(sample)
        self.assertTrue(
            "We checked **all** items and **new** metrics in **main** prose." in fixed,
            self._diag(fixed, "We checked **all** items"),
        )
        for expected in (
            "(__init__, __all__, __getattr__)", "pkg.__all__ = ['A']",
            "'__name__' == '__main__'", "`obj.__dict__`",
            "    __all__ = ['Box']", "    def __init__(self) -> None:",
        ):
            self.assertTrue(expected in fixed, self._diag(fixed, expected))
        self.assertGreaterEqual(len(tokens), 8)

    def test_repairChatDir_shifts(self) -> None:
        """Detect virtual-scroll shifted live slots, heal, and prove idempotence."""
        rep = store.MirrorHygieneRepairer
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            t1 = model.Turn(
                chat_id="c_vs", timestamp_iso="2026-12-12T10:00:00Z",
                timestamp_utc="2026-12-12T10:00:00Z", timestamp_epoch=1797069600.0,
                date_ymd="2026-12-12", prompt=model.Prompt("Establish baseline microgrid busbar spec"),
                response=model.Response("Turn 1 baseline spec."), turn_index=1,
                capture_source="google_takeout",
            )
            t2 = model.Turn(
                chat_id="c_vs", timestamp_iso="2026-12-12T10:05:00Z",
                timestamp_utc="2026-12-12T10:05:00Z", timestamp_epoch=1797069900.0,
                date_ymd="2026-12-12",
                prompt=model.Prompt(
                    "Audit class init exports",
                    attachments=[takeout.Attachment(href="seed.txt", logical_name="seed.txt")],
                ),
                response=model.Response("Flattened takeout turn 2."), turn_index=2,
                capture_source="google_takeout",
            )
            inter_chat = model.Chat("c_vs", account="wade", turns=[t1, t2])
            istore.upsertChats([inter_chat])
            m_dir = paths.chatMirrorsDir("wade") / "c_vs"
            live_t2 = model.Turn(
                chat_id="c_vs", timestamp_iso="2026-12-12T10:05:00Z",
                timestamp_utc="2026-12-12T10:05:00Z", timestamp_epoch=1797069900.0,
                date_ymd="2026-12-12", prompt=t2.prompt,
                response=model.Response("seed.txt\nTXT\nDefine **init** and '**all**'."),
                turn_index=1, capture_source="gemx_live",
            )
            live_t3 = model.Turn(
                chat_id="c_vs", timestamp_iso="2026-12-12T10:10:00Z",
                timestamp_utc="2026-12-12T10:10:00Z", timestamp_epoch=1797070200.0,
                date_ymd="2026-12-12", prompt=model.Prompt("Verify **getattr** loader"),
                response=model.Response("Implemented **getattr** cleanly."),
                turn_index=3, capture_source="gemx_live",
            )
            for slot_num, turn_item in ((1, live_t2), (3, live_t3)):
                s_dir = m_dir / "turns" / f"{slot_num :03d}"
                s_dir.mkdir(parents=True, exist_ok=True)
                (s_dir / "prompt.md").write_text(turn_item.prompt.markdown + "\n", encoding="utf-8")
                (s_dir / "response.md").write_text(turn_item.response.markdown + "\n", encoding="utf-8")
                (s_dir / "turn.json").write_text(json.dumps(turn_item.toDict()), encoding="utf-8")
            (m_dir / "chat.json").write_text(
                json.dumps({"chat_id": "c_vs", "account": "wade", "turns": [live_t2.toDict(), live_t3.toDict()]}),
                encoding="utf-8",
            )
            shifts = rep.detectSlotShifts(m_dir, inter_chat=inter_chat)
            reasons = {s["reason"] for s in shifts}
            self.assertTrue("non_contiguous_turn_dirs" in reasons, str(reasons))
            self.assertTrue("virtual_scroll_inter_shift" in reasons, str(reasons))
            dry = rep.repairChatDir(m_dir, inter_chat=inter_chat, dry_run=True)
            self.assertTrue(dry["needs_repair"] and not dry["repaired"])
            fixed = rep.repairChatDir(m_dir, inter_chat=inter_chat, dry_run=False)
            self.assertTrue(fixed["repaired"] and fixed["repaired_turn_count"] == 3)
            self.assertEqual(rep.archivedTurnNums(paths, "c_vs", account="wade"), [1, 2, 3])
            self.assertEqual((m_dir / "turns" / "002" / "response.md").read_text(encoding="utf-8").strip(), "Define __init__ and '__all__'.")
            self.assertFalse(rep.repair_chat_dir(m_dir, inter_chat=fixed["chat"], dry_run=False)["needs_repair"])

    def test_repairAccount_cas(self) -> None:
        """Ensure repairAccount honors dry_run and never mutates Tier-1 CAS."""
        rep = store.MirrorHygieneRepairer
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            cas_dir = paths.streamCasDir(qs.Paths.STREAM_GEMINI)
            cas_dir.mkdir(parents=True, exist_ok=True)
            cas_blob = cas_dir / "cells.jsonl.gz"
            cas_blob.write_bytes(b"immutable-raw-cas-stream-bytes")
            cas_sha_before = hashlib.sha256(cas_blob.read_bytes()).hexdigest()
            m_store = store.ChatMirrorStore(paths=paths, account="wade")
            m_store.archiveTurn(
                {
                    "chat_id": "c_cas", "turn_index": 1, "attached_chips": ["pack.txt"],
                    "prompt_markdown": "Inspect dunders",
                    "response_markdown": "pack.txt\nRestored **init** and **getattr**.",
                }
            )
            dry_res = rep.repairAccount(paths, "wade", dry_run=True)
            self.assertEqual(dry_res["dirty_chat_count"], 1)
            self.assertEqual(dry_res["repaired_chat_count"], 0)
            live_res = rep.repair_account(paths, "wade", dry_run=False)
            self.assertEqual(live_res["repaired_chat_count"], 1)
            self.assertEqual(live_res["stripped_chip_line_count"], 1)
            self.assertEqual(live_res["restored_dunder_count"], 2)
            self.assertEqual(rep.repairAccount(paths, "wade", dry_run=False)["dirty_chat_count"], 0)
            self.assertEqual(hashlib.sha256(cas_blob.read_bytes()).hexdigest(), cas_sha_before)

    def test_repairAccount_table(self) -> None:
        """Emit columnar ProgressTable rows at bounded cadence with local clock."""
        import io

        rep = store.MirrorHygieneRepairer
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            m_root = paths.chatMirrorsDir("wade")
            for idx in range(1, 56):
                c_dir = m_root / f"c_prog_{idx :03d}"
                t_dir = c_dir / "turns" / "001"
                t_dir.mkdir(parents=True, exist_ok=True)
                (t_dir / "prompt.md").write_text("Check progress\n", encoding="utf-8")
                (t_dir / "response.md").write_text("Clean reply\n", encoding="utf-8")
                (c_dir / "chat.json").write_text(
                    json.dumps({"chat_id": c_dir.name, "turns": []}),
                    encoding="utf-8",
                )
            now = [436.0]
            out_buf = io.StringIO()
            prog = takeout.ProgressReporter.forStderr(
                stage="hygiene",
                min_interval_sec=0.0,
                stream=out_buf,
                clock_fn=lambda: now[0],
            )
            res = rep.repairAccount(
                paths, "wade", dry_run=True, inter_by_id={},
                progress=prog, progress_every=50,
            )
            self.assertEqual(res["scanned_mirror_count"], 55)
            log_txt = out_buf.getvalue()
            for expected in ("Hygiene dry-run mirrors (55 total)", "c_prog_0", "---"):
                self.assertTrue(expected in log_txt, self._diag(log_txt, expected))
            self.assertTrue(
                "[PROGRESS " not in log_txt,
                self._diag(log_txt, "[PROGRESS ", want=False),
            )
            row_lines = [
                ln for ln in log_txt.splitlines()
                if "c_prog_" in ln
            ]
            self.assertEqual(len(row_lines), 3)
            self.assertTrue(row_lines[0].lstrip().startswith("1 "), row_lines[0])
            self.assertTrue(row_lines[1].lstrip().startswith("50 "), row_lines[1])
            self.assertTrue(row_lines[2].lstrip().startswith("55 "), row_lines[2])
            self.assertTrue(row_lines[0].endswith("   0"), row_lines[0])

    def test_repairAccount_stream(self) -> None:
        """Flush header before disk reads, avoid iterChats(), and stream per chat."""
        import io

        rep = store.MirrorHygieneRepairer
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            m_root = paths.chatMirrorsDir("wade")
            for idx in (1, 2):
                cid = f"c_strm_{idx :02d}"
                t_obj = model.Turn(
                    chat_id=cid,
                    timestamp_iso="2026-12-16T10:00:00Z",
                    timestamp_utc="2026-12-16T10:00:00Z",
                    timestamp_epoch=1797415200.0 + idx,
                    date_ymd="2026-12-16",
                    prompt=model.Prompt(f"Stream prompt {idx}"),
                    response=model.Response(f"Stream reply {idx}"),
                    turn_index=1,
                )
                istore.upsertChats([model.Chat(cid, account="wade", turns=[t_obj])])
                c_dir = m_root / cid
                t_dir = c_dir / "turns" / "001"
                t_dir.mkdir(parents=True, exist_ok=True)
                (t_dir / "prompt.md").write_text(f"Stream prompt {idx}\n", encoding="utf-8")
                (t_dir / "response.md").write_text(f"Stream reply {idx}\n", encoding="utf-8")
                (t_dir / "turn.json").write_text(json.dumps(t_obj.toDict()), encoding="utf-8")
                (c_dir / "chat.json").write_text(
                    json.dumps({"chat_id": cid, "turns": [t_obj.toDict()]}),
                    encoding="utf-8",
                )
            out_buf = io.StringIO()
            prog = takeout.ProgressReporter.forStdout(
                stage="hygiene", min_interval_sec=0.0, stream=out_buf
            )
            seen_before_load: list[tuple[str, str]] = []
            orig_load = store.IntermediaryStore.loadChat

            def _spyLoad(self_store: Any, cid: str) -> Any:
                seen_before_load.append((cid, out_buf.getvalue()))
                return orig_load(self_store, cid)

            with (
                mock.patch.object(
                    store.IntermediaryStore,
                    "iterChats",
                    side_effect=AssertionError("eager iterChats called"),
                ),
                mock.patch.object(store.IntermediaryStore, "loadChat", _spyLoad),
            ):
                res = rep.repairAccount(
                    paths, "wade", dry_run=True, progress=prog, progress_every=1
                )
            self.assertEqual(res["scanned_mirror_count"], 2)
            self.assertEqual([c for c, _ in seen_before_load], ["c_strm_01", "c_strm_02"])
            self.assertTrue("Hygiene dry-run mirrors (2 total)" in seen_before_load[0][1])
            self.assertTrue("c_strm_0" in seen_before_load[1][1])

    def test_dedupKeepSlots(self) -> None:
        """Preserve non-colliding sparse slots while compacting twin turns."""
        rep = store.MirrorHygieneRepairer
        t1 = model.Turn(
            chat_id="c_sp", timestamp_iso="2026-12-10T10:00:00Z",
            timestamp_utc="2026-12-10T10:00:00Z", timestamp_epoch=1796896800.0,
            date_ymd="2026-12-10",
            prompt=model.Prompt("Analyze 800 VDC solid-state feeder breaker curve"),
            response=model.Response("First reply"), turn_index=1,
        )
        t3 = model.Turn(
            chat_id="c_sp", timestamp_iso="2026-12-10T10:05:00Z",
            timestamp_utc="2026-12-10T10:05:00Z", timestamp_epoch=1796897100.0,
            date_ymd="2026-12-10",
            prompt=model.Prompt("Distinct third prompt on busbar protection"),
            response=model.Response("Third reply"), turn_index=3,
        )
        raw_turns = [t1.toDict(), t3.toDict()]
        sparse_chat = model.Chat.fromDict({"chat_id": "c_sp", "turns": raw_turns})
        res = rep.dedupKeepSlots(sparse_chat, slot_map=rep.captureSlotMap(raw_turns))
        self.assertEqual(res["removed"], 0)
        self.assertEqual([t.turn_index for t in sparse_chat.turns], [1, 3])
        t1_harv = model.Turn(
            chat_id="c_sp", timestamp_iso="", timestamp_utc="",
            timestamp_epoch=0.0, date_ymd="2026-12-12",
            prompt=model.Prompt("Analyze 800 VDC solid-state feeder breaker curve"),
            response=model.Response("Rich DOM reply"), turn_index=2,
            capture_source="gemx_harvest",
        )
        twin_raw = [t1_harv.toDict(), t1.toDict()]
        twin_chat = model.Chat.fromDict({"chat_id": "c_sp", "turns": twin_raw})
        twin_res = rep.dedup_keep_slots(twin_chat, slot_map=rep.capture_slot_map(twin_raw))
        self.assertEqual(twin_res["removed"], 1)
        self.assertEqual([t.turn_index for t in twin_chat.turns], [1])

    def test_repairAccount_shadows(self) -> None:
        """Simulate repaired Chat in RAM on dry_run and heal date shadows."""
        rep = store.MirrorHygieneRepairer
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            to_t1 = model.Turn(
                chat_id="c_sim_ds", timestamp_iso="2026-12-02T09:00:00Z",
                timestamp_utc="2026-12-02T09:00:00Z", timestamp_epoch=1796202000.0,
                date_ymd="2026-12-02", prompt=model.Prompt("Inspect **init** fallback harvest shadow"),
                response=model.Response("Flattened takeout reply"), turn_index=1,
                capture_source="google_takeout",
            )
            istore.upsertChats([model.Chat("c_sim_ds", account="wade", turns=[to_t1])])
            m_dir = paths.chatMirrorsDir("wade") / "c_sim_ds"
            harv_t1 = model.Turn(
                chat_id="c_sim_ds", timestamp_iso="", timestamp_utc="",
                timestamp_epoch=0.0, date_ymd="2026-12-16",
                prompt=model.Prompt("Inspect **init** fallback harvest shadow"),
                response=model.Response("pack.txt\nTXT\nFixed **init** method."),
                turn_index=1, capture_source="gemx_harvest",
            )
            s_dir = m_dir / "turns" / "001"
            s_dir.mkdir(parents=True, exist_ok=True)
            (s_dir / "prompt.md").write_text(harv_t1.prompt.markdown + "\n", encoding="utf-8")
            (s_dir / "response.md").write_text(harv_t1.response.markdown + "\n", encoding="utf-8")
            (s_dir / "turn.json").write_text(json.dumps(harv_t1.toDict()), encoding="utf-8")
            (m_dir / "chat.json").write_text(
                json.dumps({"chat_id": "c_sim_ds", "account": "wade", "turns": [harv_t1.toDict()]}),
                encoding="utf-8",
            )
            sim_out: dict = {}
            dry_res = rep.repairAccount(paths, "wade", dry_run=True, simulated_out=sim_out)
            self.assertEqual(dry_res["simulated_chat_count"], 1)
            self.assertEqual(dry_res["healed_date_shadow_count"], 1)
            self.assertEqual(sim_out["c_sim_ds"]["mirror_chat"].turns[0].date_ymd, "2026-12-02")
            live_res = rep.repairAccount(paths, "wade", dry_run=False)
            self.assertEqual(live_res["repaired_chat_count"], 1)
            inter_reloaded = istore.loadChat("c_sim_ds")
            assert inter_reloaded is not None
            self.assertEqual(inter_reloaded.turns[0].date_ymd, "2026-12-02")
            self.assertEqual(inter_reloaded.turns[0].response.markdown, "Fixed __init__ method.")

    def test_repairChatDir_ghosts(self) -> None:
        """Archive trailing verbatim ghost duplicates non-destructively."""
        rep = store.MirrorHygieneRepairer
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            m_dir = paths.chatMirrorsDir("wade") / "c_ghost"
            t1 = model.Turn(
                chat_id="c_ghost",
                timestamp_iso="2026-12-16T10:00:00Z",
                timestamp_utc="2026-12-16T10:00:00Z",
                timestamp_epoch=1797415200.0,
                date_ymd="2026-12-16",
                prompt=model.Prompt("[MED]\nCheck manifold pressure"),
                response=model.Response("Manifold holds 4.2 bar."),
                turn_index=1,
                thought_duration_sec=11.3,
                sent_at_ms=1000,
                completed_at_ms=7200,
                capture_source="gemx_live",
            )
            t2 = model.Turn(
                chat_id="c_ghost",
                timestamp_iso="2026-12-16T10:02:00Z",
                timestamp_utc="2026-12-16T10:02:00Z",
                timestamp_epoch=1797415320.0,
                date_ymd="2026-12-16",
                prompt=model.Prompt("[MED]\nConfirm relief valve"),
                response=model.Response("Relief set at 5.0 bar."),
                turn_index=2,
                capture_source="gemx_live",
            )
            t3_ghost = model.Turn(
                chat_id="c_ghost",
                timestamp_iso="2026-12-16T10:05:00Z",
                timestamp_utc="2026-12-16T10:05:00Z",
                timestamp_epoch=1797415500.0,
                date_ymd="2026-12-16",
                prompt=model.Prompt("[MED]\nCheck manifold pressure"),
                response=model.Response("Manifold holds 4.2 bar."),
                turn_index=3,
                thought_duration_sec=0.0,
                capture_source="gemx_live",
            )
            for slot_num, t_obj in ((1, t1), (2, t2), (3, t3_ghost)):
                s_dir = m_dir / "turns" / f"{slot_num :03d}"
                s_dir.mkdir(parents=True, exist_ok=True)
                (s_dir / "prompt.md").write_text(t_obj.prompt.markdown + "\n", encoding="utf-8")
                (s_dir / "response.md").write_text(t_obj.response.markdown + "\n", encoding="utf-8")
                (s_dir / "turn.json").write_text(json.dumps(t_obj.toDict()), encoding="utf-8")
            (m_dir / "chat.json").write_text(
                json.dumps({"chat_id": "c_ghost", "account": "wade", "turns": [t1.toDict(), t2.toDict(), t3_ghost.toDict()]}),
                encoding="utf-8",
            )

            dry = rep.repairChatDir(m_dir, dry_run=True)
            self.assertTrue(dry["needs_repair"])
            self.assertEqual(dry["ghost_duplicate_count"], 1)
            self.assertEqual(dry["repaired_turn_count"], 2)
            self.assertTrue((m_dir / "turns" / "003").is_dir())
            self.assertFalse((m_dir / "_ghost_archive").exists())

            fixed = rep.repairChatDir(m_dir, dry_run=False)
            self.assertTrue(fixed["repaired"])
            self.assertEqual(fixed["archived_ghost_count"], 1)
            self.assertEqual(fixed["repaired_turn_count"], 2)
            self.assertFalse((m_dir / "turns" / "003").exists())
            arch_dir = m_dir / "_ghost_archive" / "turn_003_dup_of_001"
            self.assertTrue((arch_dir / "turn.json").is_file())
            kept_t1 = json.loads((m_dir / "turns" / "001" / "turn.json").read_text(encoding="utf-8"))
            self.assertEqual(kept_t1["thought_duration_sec"], 11.3)
            self.assertEqual(kept_t1["sent_at_ms"], 1000)

            again = rep.repairChatDir(m_dir, dry_run=False)
            self.assertFalse(again["needs_repair"])

    def test_repairChatDir_inflation(self) -> None:
        """Collapse partial-harvest shifted suffix-duplicates and prune provenance."""
        rep = store.MirrorHygieneRepairer
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            m_dir = paths.chatMirrorsDir("wade") / "c_inflated"
            turns = [
                model.Turn(
                    chat_id="c_inflated", timestamp_iso=f"2026-12-17T19:{i:02d}:00Z",
                    timestamp_utc=f"2026-12-17T19:{i:02d}:00Z",
                    timestamp_epoch=1797534000.0 + i * 60, date_ymd="2026-12-17",
                    prompt=model.Prompt(f"Execute batch {i:02d} migration plan"),
                    response=model.Response(f"Completed batch {i:02d} cleanly."),
                    turn_index=i, sent_at_ms=1000 + i, completed_at_ms=5000 + i,
                    capture_source="gemx_live",
                )
                for i in range(1, 6)
            ]
            dups = [
                model.Turn(
                    chat_id="c_inflated", timestamp_iso="", timestamp_utc="",
                    timestamp_epoch=0.0, date_ymd="2026-12-17",
                    prompt=model.Prompt(f"Execute batch {i:02d} migration plan with full details"),
                    response=model.Response(f"Completed batch {i:02d} cleanly."),
                    turn_index=5 + (i - 2), thinking_markdown=f"- Thought {i}",
                    thought_duration_sec=6.5, capture_source="gemx_harvest",
                )
                for i in (3, 4, 5)
            ]
            all_turns = [*turns, *dups]
            for slot_num, t_obj in enumerate(all_turns, start=1):
                s_dir = m_dir / "turns" / f"{slot_num:03d}"
                s_dir.mkdir(parents=True, exist_ok=True)
                (s_dir / "prompt.md").write_text(t_obj.prompt.markdown + "\n", encoding="utf-8")
                (s_dir / "response.md").write_text(t_obj.response.markdown + "\n", encoding="utf-8")
                (s_dir / "turn.json").write_text(json.dumps(t_obj.toDict()), encoding="utf-8")
            (m_dir / "chat.json").write_text(
                json.dumps({"chat_id": "c_inflated", "account": "wade", "turns": [t.toDict() for t in all_turns]}),
                encoding="utf-8",
            )
            pstore = store.ProvenanceStore(paths, "wade")
            pstore.recordTurns("c_inflated", all_turns)
            fixed = rep.repairChatDir(m_dir, prov_doc=pstore.loadProv("c_inflated"), dry_run=False)
            self.assertTrue(fixed["repaired"])
            self.assertEqual(fixed["suffix_duplicate_count"], 3)
            self.assertEqual(fixed["repaired_turn_count"], 5)
            self.assertEqual(rep.archivedTurnNums(paths, "c_inflated", account="wade"), [1, 2, 3, 4, 5])
            t3_json = json.loads((m_dir / "turns" / "003" / "turn.json").read_text(encoding="utf-8"))
            self.assertTrue("with full details" in t3_json["prompt"]["markdown"])
            self.assertEqual(t3_json["thinking_markdown"], "- Thought 3")
            self.assertEqual(t3_json["sent_at_ms"], 1003)
            prov_after = pstore.loadProv("c_inflated")
            assert prov_after is not None
            prov_slots = (
                [int(t["turn_index"]) for t in prov_after["turns"]]
                if isinstance(prov_after["turns"], list)
                else sorted(int(k) for k in prov_after["turns"].keys())
            )
            self.assertEqual(prov_slots, [1, 2, 3, 4, 5])
            self.assertFalse(rep.repairChatDir(m_dir, prov_doc=prov_after, dry_run=False)["needs_repair"])

    def test_repairAccount_ghosts(self) -> None:
        """Tally ghost_duplicate_count across repairAccount dry-run and apply."""
        rep = store.MirrorHygieneRepairer
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            m_dir = paths.chatMirrorsDir("wade") / "c_gh_acct"
            t1 = model.Turn(
                chat_id="c_gh_acct",
                timestamp_iso="2026-12-16T11:00:00Z",
                timestamp_utc="2026-12-16T11:00:00Z",
                timestamp_epoch=1797418800.0,
                date_ymd="2026-12-16",
                prompt=model.Prompt("Inspect glycol loop"),
                response=model.Response("Glycol 35% verified."),
                turn_index=1,
                capture_source="gemx_live",
            )
            t2_dup = model.Turn(
                chat_id="c_gh_acct",
                timestamp_iso="2026-12-16T11:01:00Z",
                timestamp_utc="2026-12-16T11:01:00Z",
                timestamp_epoch=1797418860.0,
                date_ymd="2026-12-16",
                prompt=model.Prompt("Inspect glycol loop"),
                response=model.Response("Glycol 35% verified."),
                turn_index=2,
                capture_source="gemx_live",
            )
            for slot_num, t_obj in ((1, t1), (2, t2_dup)):
                s_dir = m_dir / "turns" / f"{slot_num :03d}"
                s_dir.mkdir(parents=True, exist_ok=True)
                (s_dir / "prompt.md").write_text(t_obj.prompt.markdown + "\n", encoding="utf-8")
                (s_dir / "response.md").write_text(t_obj.response.markdown + "\n", encoding="utf-8")
                (s_dir / "turn.json").write_text(json.dumps(t_obj.toDict()), encoding="utf-8")
            (m_dir / "chat.json").write_text(
                json.dumps({"chat_id": "c_gh_acct", "account": "wade", "turns": [t1.toDict(), t2_dup.toDict()]}),
                encoding="utf-8",
            )
            istore = store.IntermediaryStore(paths, "wade")
            istore.upsertChats([model.Chat("c_gh_acct", account="wade", turns=[t1, t2_dup])])

            dry = rep.repairAccount(paths, "wade", dry_run=True)
            self.assertEqual(dry["ghost_duplicate_count"], 1)
            self.assertEqual(dry["repaired_chat_count"], 0)

            applied = rep.repairAccount(paths, "wade", dry_run=False)
            self.assertEqual(applied["ghost_duplicate_count"], 1)
            self.assertEqual(applied["repaired_chat_count"], 1)
            reloaded = istore.loadChat("c_gh_acct")
            assert reloaded is not None
            self.assertEqual(len(reloaded.turns), 1)

    def test_flow_exports_ast_bounds(self) -> None:
        """Verify store.MirrorStore, catalog.SyncAuditor, and AST granularity."""
        self.assertIs(store.MirrorStore, store.ChatMirrorStore)
        self.assertIs(catalog.SyncAuditor, store.ChatSyncAuditor)
        self.assertTrue("MirrorStore" in getattr(store, "__all__", ()))
        self.assertTrue("SyncAuditor" in getattr(catalog, "__all__", ()))
        src = Path(inspect.getsourcefile(store.MirrorHygieneRepairer) or "").read_text(encoding="utf-8")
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
