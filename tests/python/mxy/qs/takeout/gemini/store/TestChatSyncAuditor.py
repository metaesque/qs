#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.store.ChatSyncAuditor."""

import ast
import contextlib
import hashlib
import importlib.util
import inspect
import io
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
from mxy.qs.takeout.gemini import catalog, model, store  # noqa: E402  # SyncAuditor, Chat, Prompt, Response, Turn, ChatMirrorStore, ChatSyncAuditor, IntermediaryStore


class TestChatSyncAuditor(unittest.TestCase):
    """Verify content-aligned chat auditing, mirror hydration, and repairs."""

    _cli_mod: Any = None

    @classmethod
    def setUpClass(cls) -> None:
        """Bind offline token counter and cache qs_takeout CLI module once."""
        fast = workspace.GeminiTokenCounter(
            projects_root=Path("/nonexistent"), home_dir=Path("/nonexistent"), environ={}
        )
        cls._tok_patches = [
            mock.patch.object(workspace.GeminiTokenCounter, attr, return_value=fast)
            for attr in ("getDefault", "get_default")
            if hasattr(workspace.GeminiTokenCounter, attr)
        ]
        for p in cls._tok_patches:
            p.start()
        cli_path = PROJECT_ROOT / "bin" / "qs_takeout.py"
        spec = importlib.util.spec_from_file_location("qs_takeout_sync_test", cli_path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        cls._cli_mod = mod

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
        ymd: str = "2026-12-01",
        epoch: float = 1796166000.0,
        source: str = "google_takeout",
        idx: int = 1,
        thinking: Any = None,
    ) -> Any:
        """Build a deterministic Turn fixture for ChatSyncAuditor tests."""
        iso = f"{ymd}T10:00:00Z" if epoch > 0 else ""
        return model.Turn(
            chat_id=chat_id,
            timestamp_iso=iso,
            timestamp_utc=iso,
            timestamp_epoch=epoch,
            date_ymd=ymd,
            prompt=model.Prompt(prompt_md),
            response=model.Response(resp_md),
            turn_index=idx,
            thinking_markdown=thinking,
            capture_source=source,
        )

    def test_hydrateMirrorTurns(self) -> None:
        """Verify thinking.md hydration, token refresh, and orphan dir pruning."""
        aud = store.ChatSyncAuditor
        with tempfile.TemporaryDirectory() as tmp:
            m_dir = Path(tmp).resolve() / "mirror_c1"
            t1 = self._mkTurn("c1", "Prompt one", "Resp one", source="gemx_live")
            chat = model.Chat("c1", account="wade", turns=[t1])
            aud.syncMirrorDir(m_dir, chat)
            (m_dir / "turns" / "001" / "thinking.md").write_text("- Step one\n- Step two\n", encoding="utf-8")
            orphan = m_dir / "turns" / "003"
            orphan.mkdir(parents=True)
            (orphan / "prompt.md").write_text("stale\n", encoding="utf-8")
            self.assertEqual(len(aud.findOrphanTurnDirs(m_dir, 1)), 1)
            self.assertTrue(aud.hydrateMirrorTurns(m_dir, chat))
            self.assertEqual(chat.turns[0].thinking_markdown, "- Step one\n- Step two")
            self.assertGreater(chat.turns[0].thinking_tokens or 0, 0)
            res = aud.sync_mirror_directory(m_dir, chat)
            self.assertEqual(res["turns_synced"], 1)
            self.assertEqual(res["orphan_dirs_pruned"], 1)
            self.assertFalse(orphan.exists())

    def test_inspectSingleChat(self) -> None:
        """Detect twin turns and disk orphans on standalone chats."""
        aud = store.ChatSyncAuditor
        t_harv = self._mkTurn("c_solo", "Analyze 800 VDC feeder breaker curve", "Rich table", ymd="2026-12-04", epoch=0.0, source="gemx_harvest", idx=1)
        t_to = self._mkTurn("c_solo", "Analyze 800 VDC feeder breaker curve", "Flattened table", ymd="2026-12-01", epoch=1796166000.0, source="google_takeout", idx=2)
        twin_chat = model.Chat.fromDict({"chat_id": "c_solo", "turns": [t_harv.toDict(), t_to.toDict()]})
        issues = aud.inspectSingleChat(twin_chat, store_side="intermediary")
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["kind"], "duplicate_twin_turns")
        with tempfile.TemporaryDirectory() as tmp:
            m_dir = Path(tmp).resolve() / "solo_m"
            clean = model.Chat("c_clean", turns=[self._mkTurn("c_clean", "Single clean prompt", "Single clean response")])
            aud.syncMirrorDir(m_dir, clean)
            (m_dir / "turns" / "002").mkdir(parents=True)
            self.assertEqual(aud.inspect_single_chat(clean, store_side="mirror", mirror_dir=m_dir)[0]["kind"], "orphan_mirror_turn_dirs")

    def test_compareChatPair(self) -> None:
        """Detect clipped prompts, date shadows, and DOM upgrades, then heal."""
        aud, cid = store.ChatSyncAuditor, "c_pair"
        m_t = self._mkTurn(cid, "alyze 800 VDC microgrid feeder protection", "| Bus | kV |\n| --- | --- |\n| DC | 0.8 |", ymd="2026-12-05", epoch=0.0, source="gemx_harvest", thinking="- Check DC bus")
        i_t = self._mkTurn(cid, "Analyze 800 VDC microgrid feeder protection", "Bus kV DC 0.8 flattened", ymd="2026-12-01", epoch=1796166000.0, source="google_takeout")
        m_chat, i_chat = model.Chat(cid, turns=[m_t], capture_source="gemx_harvest"), model.Chat(cid, turns=[i_t], capture_source="google_takeout")
        kinds = {item["kind"] for item in aud.compareChatPair(m_chat, i_chat)}
        for expected in ("clipped_prompt_recoverable", "harvest_date_shadow", "takeout_response_unupgraded"):
            self.assertTrue(expected in kinds, f"Missing {expected}: {kinds}")
        with tempfile.TemporaryDirectory() as tmp:
            repaired, stats = aud.reconcileChatPair("wade", Path(tmp).resolve() / "pair_m", m_chat, i_chat)
            self.assertGreaterEqual(stats["prompts_unclipped"], 0)
            self.assertEqual(len(repaired.turns), 1)
            self.assertEqual(repaired.turns[0].prompt.markdown, "Analyze 800 VDC microgrid feeder protection")
            self.assertEqual(repaired.turns[0].date_ymd, "2026-12-01")
            self.assertTrue("| DC | 0.8 |" in repaired.turns[0].response.markdown, repaired.turns[0].response.markdown)
            self.assertEqual(aud.compareChatPair(repaired, repaired), [])

    def test_findStaleDayRows(self) -> None:
        """Detect stale day JSONL rows and repair full store + mirror pair."""
        aud = store.ChatSyncAuditor
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            istore.upsertChats([model.Chat("c_st", account="wade", turns=[self._mkTurn("c_st", "Prompt A", "Takeout A")])], snapshot_id="s1")
            stale_file = istore.dayPath("2026-12-09")
            stale_file.parent.mkdir(parents=True, exist_ok=True)
            stale_file.write_text(json.dumps({"record_kind": "gemini_turn", "record_id": "ghost_t1", "chat_id": "c_st"}) + "\n", encoding="utf-8")
            m_chat = model.Chat("c_st", account="wade", turns=[self._mkTurn("c_st", "Prompt A", "Rich DOM A", source="gemx_live", thinking="- Thought A")], capture_source="gemx_live")
            aud.syncMirrorDir(paths.chatMirrorsDir("wade") / "c_st", m_chat)
            self.assertTrue("stale_day_ledger_rows" in aud.auditStore(istore, repair=False)["conflicts_by_kind"])
            fixed = aud.audit_store(istore, repair=True)
            self.assertEqual(fixed["repaired_chat_count"], 1)
            self.assertTrue(fixed["days_rebuilt"] and not stale_file.exists())

    def test_formatAuditReport_clean(self) -> None:
        """Ensure formatAuditReport strips inline backticks cleanly."""
        raw_audit = {
            "account": "wade", "intermediary_chat_count": 1, "mirror_chat_count": 1,
            "shared_chat_count": 1, "mirror_only_count": 0, "conflict_count": 1, "repaired_chat_count": 0,
            "conflicts": [{"kind": "mirror_extra_turns", "chat_id": "c_rep", "turn_index": 2, "detail": "Extra turn with \x60code\x60 token"}],
        }
        report = store.ChatSyncAuditor.formatAuditReport(raw_audit)
        self.assertTrue("\x60" not in report, report)
        self.assertTrue("@chat:c_rep (T2): Extra turn with 'code' token" in report, report)

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char diagnostic string for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[ : 120]!r})"

    @classmethod
    def _loadCliModule(cls) -> Any:
        """Return cached qs/bin/qs_takeout.py module loaded once in setUpClass."""
        return cls._cli_mod

    def test_runCli_hygiene(self) -> None:
        """Verify sync-audit --fix-hygiene [--dry-run], idempotence, and CAS guard."""
        self.assertIs(catalog.SyncAuditor, store.ChatSyncAuditor)
        cli_mod = self._loadCliModule()
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            root = paths.projects_root
            cas_blob = paths.streamCasDir(qs.Paths.STREAM_GEMINI) / "cells.jsonl.gz"
            cas_blob.parent.mkdir(parents=True, exist_ok=True)
            cas_blob.write_bytes(b"immutable-cas-cells-v1")
            cas_hash = hashlib.sha256(cas_blob.read_bytes()).hexdigest()
            istore = store.IntermediaryStore(paths, "wade")
            t1 = self._mkTurn("c_hyg", "Baseline prompt 1", "Baseline reply 1", idx=1)
            t2 = model.Turn(
                chat_id="c_hyg", timestamp_iso="2026-12-01T10:05:00Z", timestamp_utc="2026-12-01T10:05:00Z",
                timestamp_epoch=1796166300.0, date_ymd="2026-12-01",
                prompt=model.Prompt("Audit dunders", attachments=[takeout.Attachment(href="seed.txt", logical_name="seed.txt")]),
                response=model.Response("Takeout reply 2"), turn_index=2, capture_source="google_takeout",
            )
            istore.upsertChats([model.Chat("c_hyg", account="wade", turns=[t1, t2])])
            m_dir = paths.chatMirrorsDir("wade") / "c_hyg"
            live_shifted = model.Turn(
                chat_id="c_hyg", timestamp_iso="2026-12-01T10:05:00Z", timestamp_utc="2026-12-01T10:05:00Z",
                timestamp_epoch=1796166300.0, date_ymd="2026-12-01", prompt=t2.prompt,
                response=model.Response("seed.txt\nTXT\nFix **init**, '**all**', and **getattr**."),
                turn_index=1, capture_source="gemx_live",
            )
            s_dir = m_dir / "turns" / "001"
            s_dir.mkdir(parents=True, exist_ok=True)
            (s_dir / "prompt.md").write_text(live_shifted.prompt.markdown + "\n", encoding="utf-8")
            (s_dir / "response.md").write_text(live_shifted.response.markdown + "\n", encoding="utf-8")
            (s_dir / "turn.json").write_text(json.dumps(live_shifted.toDict()), encoding="utf-8")
            (m_dir / "chat.json").write_text(json.dumps({"chat_id": "c_hyg", "account": "wade", "turns": [live_shifted.toDict()]}), encoding="utf-8")
            dry_out, fix_out, idem_out = io.StringIO(), io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(dry_out), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli_mod.main(["--projects-root", str(root), "sync-audit", "--fix-hygiene", "--dry-run"]), 0)
            for needle in ("[HYGIENE DRY-RUN]", "ChipsStripped=1", "DundersRestored=3"):
                self.assertTrue(needle in dry_out.getvalue(), self._diag(dry_out.getvalue(), needle))
            self.assertFalse((m_dir / "turns" / "002").exists())
            with contextlib.redirect_stdout(fix_out), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli_mod.main(["--projects-root", str(root), "sync-audit", "--fix-hygiene", "--json"]), 0)
            fix_doc = json.loads(fix_out.getvalue())
            self.assertEqual((fix_doc["hygiene_repaired_chat_count"], fix_doc["stripped_chip_line_count"], fix_doc["restored_dunder_count"]), (1, 1, 3))
            self.assertEqual((m_dir / "turns" / "002" / "response.md").read_text(encoding="utf-8").strip(), "Fix __init__, '__all__', and __getattr__.")
            with contextlib.redirect_stdout(idem_out), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli_mod.main(["--projects-root", str(root), "sync-audit", "--fix-hygiene", "--json"]), 0)
            self.assertEqual(json.loads(idem_out.getvalue())["hygiene_dirty_chat_count"], 0)
            self.assertEqual(hashlib.sha256(cas_blob.read_bytes()).hexdigest(), cas_hash)

    def test_runCli_table(self) -> None:
        """Emit columnar ProgressTable sections on stdout and suppress on --quiet."""
        cli_mod = self._loadCliModule()
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            root = paths.projects_root
            istore = store.IntermediaryStore(paths, "wade")
            chats = [
                model.Chat(
                    f"c_p{idx}",
                    account="wade",
                    turns=[self._mkTurn(f"c_p{idx}", f"Prompt {idx}", f"Reply {idx}")],
                )
                for idx in range(1, 6)
            ]
            istore.upsertChats(chats)
            for c_obj in chats:
                store.ChatSyncAuditor.syncMirrorDir(
                    paths.chatMirrorsDir("wade") / c_obj.chat_id, c_obj
                )

            p_out, p_err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(p_out), contextlib.redirect_stderr(p_err):
                rc_p = cli_mod.main([
                    "--projects-root", str(root), "sync-audit",
                    "--fix-hygiene", "--dry-run", "--progress-every", "2",
                ])
            self.assertEqual(rc_p, 0)
            out_txt = p_out.getvalue()
            for needle in (
                "Loading Tier-2 chats (5 total)",
                "Hygiene dry-run mirrors (5 total)",
                "Loading mirror chats (5 total)",
                "Auditing chats (5 total)",
                "---  --------",
            ):
                self.assertTrue(needle in out_txt, self._diag(out_txt, needle))
            self.assertTrue(
                "[PROGRESS " not in out_txt,
                self._diag(out_txt, "[PROGRESS ", want=False),
            )
            self.assertTrue(
                "c_p3" not in out_txt,
                self._diag(out_txt, "c_p3", want=False),
            )
            self.assertEqual(p_err.getvalue(), "")

            q_out, q_err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(q_out), contextlib.redirect_stderr(q_err):
                rc_q = cli_mod.main([
                    "--projects-root", str(root), "sync-audit",
                    "--fix-hygiene", "--dry-run", "--quiet",
                ])
            self.assertEqual(rc_q, 0)
            self.assertEqual(q_err.getvalue(), "")
            self.assertTrue(
                "Loading Tier-2 chats" not in q_out.getvalue(),
                self._diag(q_out.getvalue(), "Loading Tier-2 chats", want=False),
            )

    def test_auditStore_stream(self) -> None:
        """Flush Loading Tier-2 header before reading chat 1 and stream per chat."""
        from unittest import mock

        aud = store.ChatSyncAuditor
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            chats = [
                model.Chat(
                    f"c_st{idx}",
                    account="wade",
                    turns=[self._mkTurn(f"c_st{idx}", f"Prompt {idx}", f"Reply {idx}")],
                )
                for idx in (1, 2)
            ]
            istore.upsertChats(chats)
            out_buf = io.StringIO()
            prog = takeout.ProgressReporter.forStdout(
                stage="sync-audit", min_interval_sec=0.0, stream=out_buf
            )
            seen_before_hydrate: list[tuple[str, str]] = []
            orig_from_dict = model.Chat.fromDict

            def _spyFromDict(raw: Any) -> Any:
                cid = str(raw.get("chat_id") or "")
                if cid.startswith("c_st"):
                    seen_before_hydrate.append((cid, out_buf.getvalue()))
                return orig_from_dict(raw)

            with (
                mock.patch.object(
                    store.IntermediaryStore,
                    "iterChats",
                    side_effect=AssertionError("eager iterChats called"),
                ),
                mock.patch.object(model.Chat, "fromDict", side_effect=_spyFromDict),
            ):
                res = aud.auditStore(istore, progress=prog, progress_every=1)
            self.assertEqual(res["intermediary_chat_count"], 2)
            self.assertGreaterEqual(len(seen_before_hydrate), 2)
            self.assertTrue(
                "Loading Tier-2 chats (2 total)" in seen_before_hydrate[0][1],
                self._diag(seen_before_hydrate[0][1], "Loading Tier-2 chats (2 total)"),
            )
            self.assertTrue(
                "  1  " in seen_before_hydrate[1][1],
                self._diag(seen_before_hydrate[1][1], "  1  "),
            )

    def test_runCli_json(self) -> None:
        """Route ProgressTable sections to sys.stderr when --json is passed."""
        cli_mod = self._loadCliModule()
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            root = paths.projects_root
            istore = store.IntermediaryStore(paths, "wade")
            chat = model.Chat(
                "c_j1",
                account="wade",
                turns=[self._mkTurn("c_j1", "Prompt 1", "Reply 1")],
            )
            istore.upsertChats([chat])
            store.ChatSyncAuditor.syncMirrorDir(
                paths.chatMirrorsDir("wade") / "c_j1", chat
            )

            j_out, j_err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(j_out), contextlib.redirect_stderr(j_err):
                rc = cli_mod.main([
                    "--projects-root", str(root), "sync-audit", "--json",
                ])
            self.assertEqual(rc, 0)
            parsed = json.loads(j_out.getvalue())
            self.assertEqual(parsed["intermediary_chat_count"], 1)
            err_txt = j_err.getvalue()
            self.assertTrue(
                "Loading Tier-2 chats (1 total)" in err_txt,
                self._diag(err_txt, "Loading Tier-2 chats (1 total)"),
            )
            self.assertTrue(
                "Auditing chats (1 total)" in err_txt,
                self._diag(err_txt, "Auditing chats (1 total)"),
            )

    def test_auditStore_shadows(self) -> None:
        """Simulate post-hygiene conflicts in RAM and heal date shadows."""
        cli_mod = self._loadCliModule()
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            root = paths.projects_root
            cas_blob = paths.streamCasDir(qs.Paths.STREAM_GEMINI) / "cells.jsonl.gz"
            cas_blob.parent.mkdir(parents=True, exist_ok=True)
            cas_blob.write_bytes(b"immutable-cas-stream-v2")
            cas_sha = hashlib.sha256(cas_blob.read_bytes()).hexdigest()
            istore = store.IntermediaryStore(paths, "wade")
            t1 = self._mkTurn("c_sim", "Baseline 800 VDC busbar spec", "Reply 1", ymd="2026-12-01", idx=1)
            t2 = model.Turn(
                chat_id="c_sim", timestamp_iso="2026-12-01T10:05:00Z", timestamp_utc="2026-12-01T10:05:00Z",
                timestamp_epoch=1796166300.0, date_ymd="2026-12-01",
                prompt=model.Prompt("Verify breaker coordination curve", attachments=[takeout.Attachment(href="pack.txt", logical_name="pack.txt")]),
                response=model.Response("Flattened takeout reply 2"), turn_index=2, capture_source="google_takeout",
            )
            istore.upsertChats([model.Chat("c_sim", account="wade", turns=[t1, t2])])
            m_dir = paths.chatMirrorsDir("wade") / "c_sim"
            harv_shifted = model.Turn(
                chat_id="c_sim", timestamp_iso="", timestamp_utc="", timestamp_epoch=0.0,
                date_ymd="2026-12-16", prompt=t2.prompt, response=model.Response("pack.txt\nTXT\nHealed **init** table."),
                turn_index=1, capture_source="gemx_harvest",
            )
            s_dir = m_dir / "turns" / "001"
            s_dir.mkdir(parents=True, exist_ok=True)
            (s_dir / "prompt.md").write_text(harv_shifted.prompt.markdown + "\n", encoding="utf-8")
            (s_dir / "response.md").write_text(harv_shifted.response.markdown + "\n", encoding="utf-8")
            (s_dir / "turn.json").write_text(json.dumps(harv_shifted.toDict()), encoding="utf-8")
            (m_dir / "chat.json").write_text(json.dumps({"chat_id": "c_sim", "account": "wade", "turns": [harv_shifted.toDict()]}), encoding="utf-8")
            m_before, i_before = (m_dir / "chat.json").read_bytes(), istore.chatPath("c_sim").read_bytes()
            dry_buf = io.StringIO()
            with contextlib.redirect_stdout(dry_buf), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli_mod.main(["--projects-root", str(root), "sync-audit", "--fix-hygiene", "--dry-run", "--json"]), 0)
            dry_doc = json.loads(dry_buf.getvalue())
            self.assertGreaterEqual(dry_doc["pre_hygiene_conflict_count"], 3)
            self.assertTrue("harvest_date_shadow" in dry_doc["pre_hygiene_conflicts_by_kind"])
            self.assertTrue("intermediary_extra_turns" in dry_doc["pre_hygiene_conflicts_by_kind"])
            self.assertEqual((dry_doc["post_hygiene_conflict_count"], dry_doc["conflict_count"], dry_doc["healed_date_shadow_count"]), (0, 0, 1))
            self.assertEqual(((m_dir / "chat.json").read_bytes(), istore.chatPath("c_sim").read_bytes()), (m_before, i_before))
            rep_txt = store.ChatSyncAuditor.formatAuditReport(dry_doc)
            self.assertTrue("DateShadowsHealed=1" in rep_txt and "PostHygiene=0" in rep_txt, rep_txt)
            self.assertEqual(hashlib.sha256(cas_blob.read_bytes()).hexdigest(), cas_sha)

    def test_reconcileChatPair(self) -> None:
        """Verify sync-audit --repair heals shifted harvest_date_shadow turns."""
        aud = store.ChatSyncAuditor
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            cas_blob = paths.streamCasDir(qs.Paths.STREAM_GEMINI) / "cells.jsonl.gz"
            cas_blob.parent.mkdir(parents=True, exist_ok=True)
            cas_blob.write_bytes(b"immutable-cas-repair")
            cas_sha = hashlib.sha256(cas_blob.read_bytes()).hexdigest()
            istore = store.IntermediaryStore(paths, "wade")
            to_t1 = self._mkTurn("c_rep_ds", "First takeout prompt", "Takeout 1", ymd="2026-11-20", epoch=1795183200.0, idx=1)
            to_t2 = self._mkTurn("c_rep_ds", "Second aligned prompt", "Takeout 2", ymd="2026-11-21", epoch=1795269600.0, idx=2)
            istore.upsertChats([model.Chat("c_rep_ds", account="wade", turns=[to_t1, to_t2])])
            m_dir = paths.chatMirrorsDir("wade") / "c_rep_ds"
            harv_t2 = self._mkTurn("c_rep_ds", "Second aligned prompt", "Rich DOM 2", ymd="2026-12-16", epoch=0.0, source="gemx_harvest", idx=1)
            aud.syncMirrorDir(m_dir, model.Chat("c_rep_ds", account="wade", turns=[harv_t2]))
            fixed = aud.auditStore(istore, repair=True)
            self.assertEqual(fixed["repaired_chat_count"], 1)
            self.assertGreaterEqual(fixed["date_shadows_healed"], 1)
            reloaded = istore.loadChat("c_rep_ds")
            assert reloaded is not None
            self.assertEqual([t.date_ymd for t in reloaded.turns], ["2026-11-20", "2026-11-21"])
            self.assertEqual(aud.auditStore(istore, repair=False)["conflict_count"], 0)
            self.assertEqual(hashlib.sha256(cas_blob.read_bytes()).hexdigest(), cas_sha)

    def test_auditStore_ghosts(self) -> None:
        """Preview and apply retroactive ghost-turn archival via sync-audit."""
        cli_mod = self._loadCliModule()
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            root = paths.projects_root
            cas_dir = paths.streamCasDir(qs.Paths.STREAM_GEMINI)
            cas_dir.mkdir(parents=True, exist_ok=True)
            cas_blob = cas_dir / "cells.jsonl.gz"
            cas_blob.write_bytes(b"immutable-cas-ghost-test")
            cas_sha = hashlib.sha256(cas_blob.read_bytes()).hexdigest()

            t1 = self._mkTurn(
                "c_sa_gh", "Verify condenser flow", "Flow is 18 L/min.",
                ymd="2026-12-16", epoch=1797415200.0, source="gemx_live", idx=1,
            )
            t1.thought_duration_sec = 6.5
            t2 = self._mkTurn(
                "c_sa_gh", "Verify condenser flow", "Flow is 18 L/min.",
                ymd="2026-12-16", epoch=1797415320.0, source="gemx_live", idx=2,
            )
            t2.thought_duration_sec = 0.0
            istore = store.IntermediaryStore(paths, "wade")
            istore.upsertChats([model.Chat("c_sa_gh", account="wade", turns=[t1, t2])])

            m_dir = paths.chatMirrorsDir("wade") / "c_sa_gh"
            for slot_num, t_obj in ((1, t1), (2, t2)):
                s_dir = m_dir / "turns" / f"{slot_num :03d}"
                s_dir.mkdir(parents=True, exist_ok=True)
                (s_dir / "prompt.md").write_text(t_obj.prompt.markdown + "\n", encoding="utf-8")
                (s_dir / "response.md").write_text(t_obj.response.markdown + "\n", encoding="utf-8")
                (s_dir / "turn.json").write_text(json.dumps(t_obj.toDict()), encoding="utf-8")
            (m_dir / "chat.json").write_text(
                json.dumps({"chat_id": "c_sa_gh", "account": "wade", "turns": [t1.toDict(), t2.toDict()]}),
                encoding="utf-8",
            )

            dry_out = io.StringIO()
            with contextlib.redirect_stdout(dry_out), contextlib.redirect_stderr(io.StringIO()):
                rc_dry = cli_mod.main([
                    "--projects-root", str(root), "sync-audit", "--fix-hygiene", "--dry-run"
                ])
            self.assertEqual(rc_dry, 0)
            dry_txt = dry_out.getvalue()
            self.assertTrue("GhostsPruned=1" in dry_txt, self._diag(dry_txt, "GhostsPruned=1"))
            self.assertTrue((m_dir / "turns" / "002").is_dir())

            fix_out = io.StringIO()
            with contextlib.redirect_stdout(fix_out), contextlib.redirect_stderr(io.StringIO()):
                rc_fix = cli_mod.main([
                    "--projects-root", str(root), "sync-audit", "--fix-hygiene", "--json"
                ])
            self.assertEqual(rc_fix, 0)
            fix_doc = json.loads(fix_out.getvalue())
            self.assertEqual(fix_doc["ghost_duplicate_count"], 1)
            self.assertEqual(fix_doc["conflict_count"], 0)
            self.assertFalse((m_dir / "turns" / "002").exists())
            self.assertTrue((m_dir / "_ghost_archive" / "turn_002_dup_of_001").is_dir())
            self.assertEqual(hashlib.sha256(cas_blob.read_bytes()).hexdigest(), cas_sha)

    def test_auditStore_inflation(self) -> None:
        """Report and collapse shifted suffix-duplicate inflation idempotently."""
        aud = store.ChatSyncAuditor
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            live_turns = [
                self._mkTurn(
                    "c_inf_sa", f"Sprint step {i:02d} design spec", f"Step {i:02d} verified.",
                    ymd="2026-12-17", epoch=1797534000.0 + i * 60, source="gemx_live", idx=i,
                )
                for i in range(1, 6)
            ]
            istore.upsertChats([model.Chat("c_inf_sa", account="wade", turns=live_turns)])
            dups = [
                self._mkTurn(
                    "c_inf_sa", f"Sprint step {i:02d} design spec expanded", f"Step {i:02d} verified.",
                    ymd="2026-12-17", epoch=0.0, source="gemx_harvest", idx=5 + (i - 2), thinking=f"- Trace {i}",
                )
                for i in (3, 4, 5)
            ]
            m_dir = paths.chatMirrorsDir("wade") / "c_inf_sa"
            inflated = model.Chat("c_inf_sa", account="wade", turns=[*live_turns, *dups])
            aud.syncMirrorDir(m_dir, inflated)
            dry = aud.auditStore(istore, fix_hygiene=True, dry_run=True)
            self.assertEqual(dry["suffix_duplicate_count"], 3)
            self.assertEqual(dry["post_hygiene_conflict_count"], 0)
            self.assertTrue("SuffixCollapsed=3" in aud.formatAuditReport(dry))
            fixed = aud.auditStore(istore, fix_hygiene=True, dry_run=False)
            self.assertEqual(
                (fixed["suffix_duplicate_count"], fixed["conflict_count"], fixed["hygiene_repaired_chat_count"]),
                (3, 0, 1),
            )
            m_after = model.Chat.fromDict(json.loads((m_dir / "chat.json").read_text(encoding="utf-8")))
            self.assertEqual(len(m_after.turns), 5)
            self.assertEqual(m_after.turns[2].thinking_markdown, "- Trace 3")
            self.assertTrue("expanded" in m_after.turns[2].prompt.markdown)
            self.assertGreater(m_after.turns[2].total_tokens or 0, 0)
            rec_dir = Path(tmp).resolve() / "rec_inf"
            aud.syncMirrorDir(rec_dir, inflated)
            repaired, rec_meta = aud.reconcileChatPair("wade", rec_dir, inflated, istore.loadChat("c_inf_sa"))
            self.assertEqual(len(repaired.turns), 5)
            self.assertGreaterEqual(rec_meta["duplicate_turns_removed"], 3)
            self.assertGreater(repaired.turns[2].total_tokens or 0, 0)
            again = aud.auditStore(istore, fix_hygiene=True, dry_run=False)
            self.assertEqual(
                (again["hygiene_dirty_chat_count"], again["suffix_duplicate_count"], again["conflict_count"]),
                (0, 0, 0),
            )

    def test_formatAuditReport_ghosts(self) -> None:
        """Render GhostsPruned summary and per-chat ghosts without backticks."""
        raw_audit = {
            "account": "wade",
            "intermediary_chat_count": 1,
            "mirror_chat_count": 1,
            "shared_chat_count": 1,
            "mirror_only_count": 0,
            "conflict_count": 0,
            "repaired_chat_count": 0,
            "hygiene": {
                "dry_run": True,
                "scanned_mirror_count": 1,
                "dirty_chat_count": 1,
                "repaired_chat_count": 0,
                "shifted_slot_count": 0,
                "stripped_chip_line_count": 0,
                "restored_dunder_count": 0,
                "healed_date_shadow_count": 0,
                "ghost_duplicate_count": 2,
                "chats": [{"chat_id": "c_gh", "ghost_duplicate_count": 2}],
            },
            "conflicts": [],
        }
        report = store.ChatSyncAuditor.formatAuditReport(raw_audit)
        self.assertTrue("\x60" not in report, self._diag(report, "\x60", want=False))
        self.assertTrue("GhostsPruned=2" in report, self._diag(report, "GhostsPruned=2"))
        self.assertTrue("ghosts=2" in report, self._diag(report, "ghosts=2"))

    def test_configureParser(self) -> None:
        """Verify cycle-free exports, zero-backtick help, and AST bounds."""
        aud = store.ChatSyncAuditor
        self.assertIs(catalog.SyncAuditor, aud)
        self.assertIs(store.MirrorStore, store.ChatMirrorStore)
        self.assertTrue(callable(getattr(aud, "configure_parser", None)))
        self.assertTrue(callable(getattr(aud, "run_cli", None)))
        help_txt = self._loadCliModule().buildParser().format_help()
        self.assertTrue("\x60" not in help_txt, self._diag(help_txt, "\x60", want=False))
        src = Path(inspect.getsourcefile(aud) or "").read_text(encoding="utf-8")
        tree = ast.parse(src)
        pub_methods = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 645, node.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 80, node.name)
                if not node.name.startswith("_"):
                    pub_methods += 1
        self.assertLessEqual(pub_methods, 12)


if __name__ == "__main__":
    unittest.main()
