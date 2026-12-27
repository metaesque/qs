#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.digest.ForensicPacker."""

import ast
import contextlib
import importlib.util
import inspect
import io
import json
from pathlib import Path
import sys
import tempfile
from typing import Any
from unittest.mock import patch
import unittest
import urllib.error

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
from mxy.qs import takeout  # noqa: E402  # ProgressReporter
from mxy.qs.takeout.gemini import catalog, digest, model, store  # noqa: E402  # HeaderCache, ForensicPacker, Chat, Prompt, Response, Turn, IntermediaryStore


class TestForensicPacker(unittest.TestCase):
    """Verify sprint packing, velocity scorecards, audit state, and dispatch."""

    _cli_mod: Any = None

    @classmethod
    def setUpClass(cls) -> None:
        """Bind offline token counter and cache qs_takeout CLI module once."""
        fast = workspace.GeminiTokenCounter(
            projects_root=Path("/nonexistent"), home_dir=Path("/nonexistent"), environ={}
        )
        cls._tok_patches = [
            patch.object(workspace.GeminiTokenCounter, attr, return_value=fast)
            for attr in ("getDefault", "get_default")
            if hasattr(workspace.GeminiTokenCounter, attr)
        ]
        for p in cls._tok_patches:
            p.start()
        spec = importlib.util.spec_from_file_location(
            "qs_takeout_packer_suite", PROJECT_ROOT / "bin" / "qs_takeout.py"
        )
        assert spec is not None and spec.loader is not None
        cls._cli_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls._cli_mod)

    @classmethod
    def tearDownClass(cls) -> None:
        """Restore the default GeminiTokenCounter singleton seam."""
        for p in getattr(cls, "_tok_patches", ()):
            p.stop()

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[:120]!r})"

    @staticmethod
    def _seedWorkspace(root: Path) -> Any:
        """Seed sprint ledgers, sprint chats, and Mission Control chat."""
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        sprints_dir = root / "tasks" / "data" / "sprints"
        sprints_dir.mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, environ={})
        istore = store.IntermediaryStore(paths, "wade")
        f5 = "\x60" * 5
        sp_json = json.dumps({"sprint_id": "FP-1", "batches": [{"id": "B1"}, {"id": "B2"}]})
        upd_json = json.dumps({"op": "split_current", "current_batch": {"id": "B1"}})
        c1 = model.Chat(
            chat_id="1111aaaa2222bbbb", account="wade", title="Sprint FP-1 Pack", sprint_id="FP-1",
            turns=[
                model.Turn(
                    chat_id="1111aaaa2222bbbb", timestamp_iso="2026-12-01T10:00:00Z",
                    timestamp_utc="2026-12-01T10:00:00Z", timestamp_epoch=1796119200.0,
                    date_ymd="2026-12-01", prompt=model.Prompt("# Sprint FP-1: Pack"),
                    response=model.Response(f"Plan.\n\n{f5}text\n[SPRINT]\n{sp_json}\n[/SPRINT]\n{f5}"),
                    turn_index=1, staged_at_ms=1000, sent_at_ms=1400, first_chunk_at_ms=2400, completed_at_ms=6400,
                ),
                model.Turn(
                    chat_id="1111aaaa2222bbbb", timestamp_iso="2026-12-01T10:03:00Z",
                    timestamp_utc="2026-12-01T10:03:00Z", timestamp_epoch=1796119380.0,
                    date_ymd="2026-12-01", prompt=model.Prompt("### AUTO-SPRINT BATCH B1 (1/2)"),
                    response=model.Response(f"Split.\n\n{f5}text\n[SPRINT_UPDATE]\n{upd_json}\n[/SPRINT_UPDATE]\n{f5}"),
                    turn_index=2,
                ),
                model.Turn(
                    chat_id="1111aaaa2222bbbb", timestamp_iso="2026-12-01T10:06:00Z",
                    timestamp_utc="2026-12-01T10:06:00Z", timestamp_epoch=1796119560.0,
                    date_ymd="2026-12-01", prompt=model.Prompt("### SPRINT AUTOMATED 1-ROUND TRACEBACK REPAIR - Batch B1"),
                    response=model.Response("Fixed."), turn_index=3,
                ),
            ],
        )
        c2 = model.Chat(
            chat_id="3333cccc4444dddd", account="wade", title="Sprint FP-2 Clean", sprint_id="FP-2",
            turns=[
                model.Turn(
                    chat_id="3333cccc4444dddd", timestamp_iso="2026-12-02T12:00:00Z",
                    timestamp_utc="2026-12-02T12:00:00Z", timestamp_epoch=1796212800.0,
                    date_ymd="2026-12-02", prompt=model.Prompt("### AUTO-SPRINT BATCH B1 (1/1)"),
                    response=model.Response(f"Done.\n\n{f5}text\n[FILE:qs/lib/X.py]\nx = 1\n[/FILE:qs/lib/X.py]\n{f5}"),
                    turn_index=1,
                )
            ],
        )
        mc = model.Chat(
            chat_id="9999aaaa0000bbbb", account="wade", url="https://gemini.google.com/u/1/app/9999aaaa0000bbbb",
            title="Sprint Mission Control Part 9",
            turns=[
                model.Turn(
                    chat_id="9999aaaa0000bbbb", timestamp_iso="2026-12-03T19:00:00Z",
                    timestamp_utc="2026-12-03T19:00:00Z", timestamp_epoch=1796324400.0,
                    date_ymd="2026-12-03", prompt=model.Prompt("Review pack."), response=model.Response("Ready."), turn_index=1,
                )
            ],
        )
        istore.upsertChats([c1, c2, mc])
        (sprints_dir / "FP-1.json").write_text(
            json.dumps({"sprint_id": "FP-1", "status": "COMPLETED", "chat_scope": "/app/1111aaaa2222bbbb", "started_at": "2026-12-01T10:00:00Z", "completed_at": "2026-12-01T10:08:00Z", "batches": [{"id": "B1"}, {"id": "B2"}]}),
            encoding="utf-8",
        )
        (sprints_dir / "FP-2.json").write_text(
            json.dumps({"sprint_id": "FP-2", "status": "COMPLETED", "chat_scope": "/u/1/app/3333cccc4444dddd", "started_at": "2026-12-02T12:00:00Z", "completed_at": "2026-12-02T12:03:00Z", "batches": [{"id": "B1"}]}),
            encoding="utf-8",
        )
        return paths

    def test_parseSelectors(self) -> None:
        """Normalize URL/@chat selectors and persist reviewed sprint IDs."""
        fp = digest.ForensicPacker
        sels = fp.parseSelectors([
            "1111aaaa, @chat:3333CCCC#Turn2",
            "https://gemini.google.com/u/1/app/9999aaaa0000bbbb 1111aaaa",
        ])
        self.assertEqual(sels, ["1111aaaa", "3333cccc", "9999aaaa0000bbbb"])

        with tempfile.TemporaryDirectory() as tmp:
            paths = qs.Paths(projectsRoot=Path(tmp).resolve() / "projects", environ={})
            self.assertEqual(fp.loadAuditState(paths)["reviewed_chat_ids"], [])
            fp.saveAuditState(paths, ["C1"], ["S1"])
            fp.save_audit_state(paths, ["c1", "C2"], ["S1", "S2"])
            st = fp.loadAuditState(paths)
            self.assertEqual(st["reviewed_chat_ids"], ["c1", "c2"])
            self.assertEqual(st["reviewed_sprint_ids"], ["S1", "S2"])

    def test_computeMetrics(self) -> None:
        """Compute active-exec vs wall-clock minutes, stopwatches, splits, repairs."""
        fp = digest.ForensicPacker
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(Path(tmp).resolve() / "projects")
            res = fp.packSprints(paths=paths, chat_selectors=["1111aaaa"], tier_audit=True)
            self.assertEqual(res["packed_count"], 1)
            self.assertIsNotNone(res["tier_audit"])
            audit_md = str(res["tier_audit_md"] or "")
            self.assertTrue(
                "Empirical Batch Tier-Efficiency" in audit_md,
                self._diag(audit_md, "Empirical Batch Tier-Efficiency"),
            )
            m = res["metrics"][0]
            self.assertEqual(m["sprint_id"], "FP-1")
            self.assertEqual(m["wall_clock_min"], 8.0)
            self.assertEqual(m["avg_batch_sec"], 240.0)
            self.assertAlmostEqual(m["active_exec_sec"], 365.4, places=1)
            self.assertAlmostEqual(m["active_exec_min"], 6.09, places=2)
            self.assertEqual(m["post_sprint_turns"], 0)
            self.assertEqual(m["setup_turns"], 1)
            self.assertEqual(m["exec_turns"], 2)
            self.assertEqual(m["sprint_update_splits"], 1)
            self.assertEqual(m["repair_turns"], 1)
            self.assertEqual(m["stopwatch_turns"], 1)

            card = fp.renderScorecard([m])
            self.assertTrue("Active Exec Min" in card, self._diag(card, "Active Exec Min"))
            self.assertTrue("6.09m" in card, self._diag(card, "6.09m"))
            self.assertTrue("8.00m" in card, self._diag(card, "8.00m"))
            self.assertTrue("\x60" not in card, self._diag(card, "\x60", False))

    def test_computeMetrics_idle(self) -> None:
        """Cap >15m idle gaps and exclude post-sprint Q&A turns from metrics."""
        fp = digest.ForensicPacker
        f5 = "\x60" * 5
        sp_json = json.dumps({"sprint_id": "FP-OVN", "batches": [{"id": "B1"}, {"id": "B2"}]})
        overnight_chat = model.Chat(
            chat_id="4444eeee5555ffff", account="wade", title="Sprint FP-OVN Overnight", sprint_id="FP-OVN",
            turns=[
                model.Turn(
                    chat_id="4444eeee5555ffff", timestamp_iso="2026-12-08T22:00:00Z",
                    timestamp_utc="2026-12-08T22:00:00Z", timestamp_epoch=1796767200.0,
                    date_ymd="2026-12-08", prompt=model.Prompt("# Sprint FP-OVN: Plan"),
                    response=model.Response(f"Plan.\n\n{f5}text\n[SPRINT]\n{sp_json}\n[/SPRINT]\n{f5}"), turn_index=1,
                ),
                model.Turn(
                    chat_id="4444eeee5555ffff", timestamp_iso="2026-12-08T22:02:00Z",
                    timestamp_utc="2026-12-08T22:02:00Z", timestamp_epoch=1796767320.0,
                    date_ymd="2026-12-08", prompt=model.Prompt("### AUTO-SPRINT BATCH B1 (1/2)"),
                    response=model.Response(f"B1.\n\n{f5}text\n[FILE:qs/lib/B1.py]\nx = 1\n[/FILE:qs/lib/B1.py]\n{f5}"), turn_index=2,
                ),
                model.Turn(
                    chat_id="4444eeee5555ffff", timestamp_iso="2026-12-09T06:02:00Z",
                    timestamp_utc="2026-12-09T06:02:00Z", timestamp_epoch=1796796120.0,
                    date_ymd="2026-12-09", prompt=model.Prompt("### AUTO-SPRINT BATCH B2 (2/2)"),
                    response=model.Response(f"B2.\n\n{f5}text\n[FILE:qs/lib/B2.py]\ny = 2\n[/FILE:qs/lib/B2.py]\n{f5}"), turn_index=3,
                ),
                model.Turn(
                    chat_id="4444eeee5555ffff", timestamp_iso="2026-12-09T08:00:00Z",
                    timestamp_utc="2026-12-09T08:00:00Z", timestamp_epoch=1796803200.0,
                    date_ymd="2026-12-09", prompt=model.Prompt("Why did we split B1 and B2 this way?"),
                    response=model.Response("To isolate modules cleanly."), turn_index=4,
                ),
                model.Turn(
                    chat_id="4444eeee5555ffff", timestamp_iso="2026-12-09T08:05:00Z",
                    timestamp_utc="2026-12-09T08:05:00Z", timestamp_epoch=1796803500.0,
                    date_ymd="2026-12-09", prompt=model.Prompt("What follow-up sprints make sense next?"),
                    response=model.Response("Layer-1 audit waves."), turn_index=5,
                ),
            ],
        )
        ledger = {
            "sprint_id": "FP-OVN", "status": "COMPLETED", "planned_batches": 2,
            "started_at": "2026-12-08T22:00:00Z", "completed_at": "2026-12-09T06:04:00Z",
        }
        metrics = fp.computeMetrics(overnight_chat, ledger)
        self.assertEqual(metrics["wall_clock_min"], 484.0)
        self.assertEqual(metrics["active_exec_sec"], 1020.0)
        self.assertEqual(metrics["active_exec_min"], 17.0)
        self.assertEqual(metrics["setup_turns"], 1)
        self.assertEqual(metrics["exec_turns"], 2)
        self.assertEqual(metrics["exec_turn_multiplier"], 1.0)
        self.assertEqual(metrics["post_sprint_turns"], 2)
        self.assertEqual(metrics["ghost_turns"], 0)
        self.assertEqual(metrics["raw_turns"], 5)
        self.assertEqual(metrics["actual_turns"], 3)
        self.assertEqual(metrics["chat_base_batches"], 2)
        self.assertEqual(metrics["expected_min_turns"], 3)
        self.assertEqual(metrics["overhead_turns"], 0)
        self.assertEqual(metrics["repair_turns"], 0)

    def test_computeMetrics_continuation(self) -> None:
        """Use B_chat denominator on continuation chats and strip ghost/Q&A turns."""
        fp, f5, cid = digest.ForensicPacker, "\x60" * 5, "5555aaaa6666bbbb"
        b5_resp = f"B5.\n\n{f5}text\n[FILE:qs/a.py]\na=1\n[/FILE:qs/a.py]\n{f5}"
        b6_resp = f"B6.\n\n{f5}text\n[FILE:qs/b.py]\nb=2\n[/FILE:qs/b.py]\n{f5}"
        cont_chat = model.Chat(
            chat_id=cid, account="wade", title="Sprint FP-CONT",
            sprint_id="FP-CONT", parent_chat_id="0000aaaa1111bbbb",
            turns=[
                model.Turn(
                    chat_id=cid, timestamp_iso="2026-12-12T10:00:00Z",
                    timestamp_utc="2026-12-12T10:00:00Z", timestamp_epoch=1797069600.0,
                    date_ymd="2026-12-12", prompt=model.Prompt("### AUTO-SPRINT BATCH B5 (5/6)"),
                    response=model.Response(b5_resp), turn_index=1,
                ),
                model.Turn(
                    chat_id=cid, timestamp_iso="2026-12-12T10:01:00Z",
                    timestamp_utc="2026-12-12T10:01:00Z", timestamp_epoch=1797069660.0,
                    date_ymd="2026-12-12", prompt=model.Prompt("### AUTO-SPRINT BATCH B5 (5/6)"),
                    response=model.Response(b5_resp), turn_index=2, sent_at_ms=5000, completed_at_ms=5000,
                ),
                model.Turn(
                    chat_id=cid, timestamp_iso="2026-12-12T10:02:00Z",
                    timestamp_utc="2026-12-12T10:02:00Z", timestamp_epoch=1797069720.0,
                    date_ymd="2026-12-12", prompt=model.Prompt("### AUTO-SPRINT BATCH B6 (6/6)"),
                    response=model.Response(b6_resp), turn_index=3,
                ),
                model.Turn(
                    chat_id=cid, timestamp_iso="2026-12-12T10:05:00Z",
                    timestamp_utc="2026-12-12T10:05:00Z", timestamp_epoch=1797069900.0,
                    date_ymd="2026-12-12", prompt=model.Prompt("Quick post-sprint check?"),
                    response=model.Response("All green."), turn_index=4,
                ),
            ],
        )
        m = fp.computeMetrics(cont_chat, {"sprint_id": "FP-CONT", "status": "COMPLETED", "planned_batches": 6})
        self.assertTrue(m["is_continuation"])
        self.assertEqual(m["planned_batches"], 6)
        self.assertEqual(m["chat_base_batches"], 2)
        self.assertEqual(m["actual_turns"], 2)
        self.assertEqual(m["raw_turns"], 4)
        self.assertEqual(m["ghost_turns"], 1)
        self.assertEqual(m["post_sprint_turns"], 1)
        self.assertEqual(m["expected_min_turns"], 2)
        self.assertEqual(m["overhead_turns"], 0)
        self.assertEqual(m["exec_turn_multiplier"], 1.0)
        self.assertEqual(m["turn_multiplier"], 1.0)

    def test_selectTargetIds(self) -> None:
        """Select --last N and --unreviewed sprints and compare compact vs full."""
        fp = digest.ForensicPacker
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            with self.assertRaises(ValueError):
                fp.selectTargetIds(paths)

            r1 = fp.packSprints(paths=paths, last_n=1, unreviewed=True)
            self.assertEqual(r1["chat_ids"], ["3333cccc4444dddd"])
            r2 = fp.packSprints(paths=paths, unreviewed=True)
            self.assertEqual(r2["chat_ids"], ["1111aaaa2222bbbb"])
            r3 = fp.packSprints(paths=paths, unreviewed=True)
            self.assertEqual(r3["chat_ids"], [])

            full_out = paths.bundlesDir() / "full_pack.txt"
            r_full = fp.packSprints(
                paths=paths, chat_selectors=["3333cccc"], output_path=full_out, compact=False
            )
            self.assertEqual(r_full["mode"], "full")
            self.assertEqual(r_full["saved_bytes"], 0)
            self.assertTrue(
                "transcript.md" in r_full["transcript_rel_paths"][0],
                r_full["transcript_rel_paths"][0],
            )

    def test_selectTargetIds_warm(self) -> None:
        """Match warm HeaderCache and batch scopes with zero Chat hydration."""
        fp = digest.ForensicPacker
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            (root / "tasks" / "data" / "sprints" / "FP-2.json").write_text(
                json.dumps({
                    "sprint_id": "FP-2", "status": "COMPLETED",
                    "started_at": "2026-12-02T12:00:00Z", "completed_at": "2026-12-02T12:03:00Z",
                    "batches": [{"id": "B1", "chat_scope": "/u/1/app/3333cccc4444dddd"}],
                }),
                encoding="utf-8",
            )
            catalog.HeaderCache.loadHeaders(paths, ["wade"])

            warm_buf = io.StringIO()
            warm_rep = takeout.ProgressReporter.forStdout(
                stage="pack", stream=warm_buf, clock_fn=lambda: 5.0
            )
            with (
                patch.object(catalog.HeaderCache, "hydrateChat", side_effect=AssertionError("hydrateChat forbidden")),
                patch.object(model.Chat, "fromDict", side_effect=AssertionError("Chat.fromDict forbidden")),
            ):
                ids, ledgers = fp.selectTargetIds(paths=paths, unreviewed=True, progress=warm_rep)
            self.assertEqual(ids, ["3333cccc4444dddd", "1111aaaa2222bbbb"])
            self.assertEqual(ledgers["3333cccc4444dddd"]["sprint_id"], "FP-2")
            self.assertEqual(warm_buf.getvalue(), "")

    def test_selectTargetIds_suffix(self) -> None:
        """Resolve >=6-hex suffix and RUNNING/PAUSED sprint_ids in sprint-pack."""
        fp = digest.ForensicPacker
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            sp_dir = root / "tasks" / "data" / "sprints"
            (sp_dir / "BRIDGE-HARDEN.json").write_text(
                json.dumps({"sprint_id": "BRIDGE-HARDEN", "status": "RUNNING", "chat_scope": "/u/1/app/2222bbbb", "batches": [{"id": "b1"}]}),
                encoding="utf-8",
            )
            (sp_dir / "PAUSED-OPS.json").write_text(
                json.dumps({"sprint_id": "PAUSED-OPS", "status": "PAUSED", "batches": [{"id": "b1", "chat_scope": "/app/4444dddd"}]}),
                encoding="utf-8",
            )
            ids_sfx, _ = fp.selectTargetIds(paths=paths, chat_selectors=["2222bbbb"])
            self.assertEqual(ids_sfx, ["1111aaaa2222bbbb"])
            ids_run, led_run = fp.selectTargetIds(paths=paths, chat_selectors=["BRIDGE-HARDEN"])
            self.assertEqual(ids_run, ["1111aaaa2222bbbb"])
            self.assertEqual(led_run["1111aaaa2222bbbb"]["status"], "RUNNING")
            ids_psd, led_psd = fp.selectTargetIds(paths=paths, chat_selectors=["paused-ops"])
            self.assertEqual(ids_psd, ["3333cccc4444dddd"])
            self.assertEqual(led_psd["3333cccc4444dddd"]["status"], "PAUSED")

    def test_packSprints_warm(self) -> None:
        """Skip full-archive hydration and hydrate strictly missing/stale targets."""
        fp = digest.ForensicPacker
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            catalog.HeaderCache.loadHeaders(paths, ["wade"])

            orig_hydrate = catalog.HeaderCache.hydrateChat
            hydrated_cids: list[str] = []

            def _spyHydrate(p_arg: Any, acct: str, cid: str) -> Any:
                hydrated_cids.append(cid)
                return orig_hydrate(p_arg, acct, cid)

            with (
                patch.object(catalog.HeaderCache, "hydrateChat", side_effect=_spyHydrate),
                patch.object(digest.TranscriptExporter, "exportCatalog", side_effect=AssertionError("exportCatalog forbidden")),
            ):
                cold = fp.packSprints(paths=paths, chat_selectors=["1111aaaa", "3333cccc"])
            self.assertEqual(cold["packed_count"], 2)
            self.assertEqual(hydrated_cids, ["1111aaaa2222bbbb", "3333cccc4444dddd"])
            self.assertNotIn("9999aaaa0000bbbb", hydrated_cids)
            self.assertTrue((paths.bundlesDir() / fp.DIGEST_CACHE_FILENAME).is_file())

            with (
                patch.object(catalog.HeaderCache, "hydrateChat", side_effect=AssertionError("Warm pack must not hydrate")),
                patch.object(model.Chat, "fromDict", side_effect=AssertionError("Warm pack must not fromDict")),
            ):
                warm = fp.packSprints(paths=paths, chat_selectors=["1111aaaa", "3333cccc"])
            self.assertEqual(warm["metrics"], cold["metrics"])

            hydrated_cids.clear()
            (root / "tasks" / "data" / "sprints" / "FP-2.json").write_text(
                json.dumps({
                    "sprint_id": "FP-2", "status": "COMPLETED",
                    "chat_scope": "/u/1/app/3333cccc4444dddd",
                    "started_at": "2026-12-02T12:00:00Z", "completed_at": "2026-12-02T12:05:00Z",
                    "batches": [{"id": "B1"}],
                }),
                encoding="utf-8",
            )
            with patch.object(catalog.HeaderCache, "hydrateChat", side_effect=_spyHydrate):
                stale = fp.packSprints(paths=paths, chat_selectors=["1111aaaa", "3333cccc"])
            self.assertEqual(hydrated_cids, ["3333cccc4444dddd"])
            by_sid = {r["sprint_id"]: r for r in stale["metrics"]}
            self.assertEqual(by_sid["FP-2"]["wall_clock_min"], 5.0)

    def test_packSprints_tier(self) -> None:
        """Embed tier_audit_report.md in sprint_pack.txt only when tier_audit=True."""
        fp = digest.ForensicPacker
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(Path(tmp).resolve() / "projects")
            res_off = fp.packSprints(paths=paths, chat_selectors=["1111aaaa", "3333cccc"], tier_audit=False)
            self.assertIsNone(res_off["tier_audit"])
            self.assertIsNone(res_off["tier_audit_md"])
            self.assertNotIn("qs/data/bundles/tier_audit_report.md", res_off["transcript_rel_paths"])

            res_on = fp.packSprints(paths=paths, chat_selectors=["1111aaaa", "3333cccc"], tier_audit=True)
            self.assertEqual(res_on["packed_count"], 2)
            self.assertEqual(res_on["tier_audit"]["episode_count"], 2)
            self.assertEqual(res_on["tier_audit"]["bucket_count"], 2)
            self.assertIn("qs/data/bundles/tier_audit_report.md", res_on["transcript_rel_paths"])
            self.assertIn("qs/data/bundles/tier_audit_report.md", res_on["digest_rel_paths"])
            pack_txt = Path(res_on["output_path"]).read_text(encoding="utf-8")
            self.assertTrue("FILE: qs/data/bundles/tier_audit_report.md" in pack_txt, self._diag(pack_txt, "tier_audit_report.md"))

    def test_flow_cli_tier_audit(self) -> None:
        """Verify qs_takeout.py sprint-pack --tier-audit text and --json CLI output."""
        cli_mod = self._cli_mod
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seedWorkspace(root)

            buf_txt = io.StringIO()
            with contextlib.redirect_stdout(buf_txt):
                rc_txt = cli_mod.main([
                    "--projects-root", str(root),
                    "sprint-pack", "1111aaaa", "3333cccc", "--tier-audit",
                ])
            self.assertEqual(rc_txt, 0)
            out_txt = buf_txt.getvalue()
            for needle in (
                "[SPRINT-PACK] Mode=COMPACT",
                "Digest: qs/data/bundles/tier_audit_report.md",
                "Empirical Batch Tier-Efficiency & Repair-Tax Audit",
                "Tuning Recommendations (config/model_tiers.json):",
            ):
                self.assertTrue(needle in out_txt, self._diag(out_txt, needle))
            report_start = out_txt.index("# Empirical Batch Tier-Efficiency")
            for ln in out_txt[report_start:].splitlines():
                if ln.startswith("  Output:"):
                    continue
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue("\x60" not in ln and "\x24" not in ln, ln)

            buf_json = io.StringIO()
            with contextlib.redirect_stdout(buf_json):
                rc_json = cli_mod.main([
                    "--projects-root", str(root),
                    "sprint-pack", "3333cccc", "--tier-audit", "--json",
                ])
            self.assertEqual(rc_json, 0)
            payload = json.loads(buf_json.getvalue())
            self.assertEqual(payload["tier_audit"]["episode_count"], 1)
            self.assertTrue(
                "Empirical Batch Tier-Efficiency" in payload["tier_audit_md"],
                self._diag(payload["tier_audit_md"], "Empirical Batch Tier-Efficiency"),
            )

    def test_resolveMcScope(self) -> None:
        """Verify X-WMC-Hodo-Client header and non-fatal 403/URLError fallback."""
        fp = digest.ForensicPacker
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            self.assertEqual(fp.resolveMcScope(paths), "/u/1/app/9999aaaa0000bbbb")
            with self.assertRaises(ValueError):
                fp.dispatchToMc("qs/data/bundles/p.txt", "invalid", "prompt")

            captured: list = []

            def _fakeOpen(req: Any, timeout: int = 10) -> io.BytesIO:
                hdrs = {k.lower(): v for k, v in req.header_items()}
                captured.append(
                    (req.full_url, timeout, hdrs, json.loads(req.data.decode("utf-8")))
                )
                return io.BytesIO(b'{"ok": true}')

            res = fp.packSprints(
                paths=paths, chat_selectors=["4444dddd"],
                dispatch_mode="stage", urlopen_fn=_fakeOpen,
            )
            self.assertTrue(res["dispatch"]["ok"])
            self.assertEqual(captured[0][0], "http://127.0.0.1:8766/composer-queue")
            self.assertEqual(captured[0][2].get("x-wmc-hodo-client"), "hodo-emacs-cli")
            self.assertEqual(captured[0][3]["chat_scope"], "/u/1/app/9999aaaa0000bbbb")
            self.assertTrue("\x60" not in captured[0][3]["prompt"])

            def _raise403(req: Any, timeout: int = 10) -> Any:
                err_fp = io.BytesIO(b'{"error": "missing X-WMC-Hodo-Client"}')
                raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", None, err_fp)

            res_403 = fp.packSprints(
                paths=paths, chat_selectors=["4444dddd"],
                dispatch_mode="stage", urlopen_fn=_raise403,
            )
            self.assertTrue(Path(res_403["output_path"]).is_file())
            self.assertFalse(res_403["dispatch"]["ok"])
            self.assertEqual(res_403["dispatch"]["status"], 403)

            cli_mod = self._cli_mod
            out_buf = io.StringIO()
            with (
                patch("urllib.request.urlopen", side_effect=urllib.error.URLError("down")),
                contextlib.redirect_stdout(out_buf),
            ):
                rc_cli = cli_mod.main(
                    ["--projects-root", str(root), "sprint-pack", "4444dddd", "--stage", "-q"]
                )
            self.assertEqual(rc_cli, 0)
            cli_txt = out_buf.getvalue()
            self.assertTrue("[WARN]" in cli_txt, self._diag(cli_txt, "[WARN]"))
            self.assertTrue(
                "  Output: qs/data/bundles/sprint_pack.txt" in cli_txt,
                self._diag(cli_txt, "Output: qs/data/bundles/sprint_pack.txt"),
            )
            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                rc_bad = cli_mod.main(
                    ["--projects-root", str(root), "transcript", "-c", "no_such_chat"]
                )
            self.assertEqual(rc_bad, 1)
            self.assertTrue("Error:" in err_buf.getvalue())

    def test_renderMultiPack(self) -> None:
        """Verify multi-file pack headers, audit prompt hygiene, and aliases."""
        fp = digest.ForensicPacker
        pack = fp.render_multi_file_pack(
            "# Scorecard\n",
            [("qs/data/analysis/c1/failure_digest.md", "# Digest\n")],
            generated_at="2026-12-09 16:00:00",
        )
        self.assertTrue(
            "# METACLAW MULTI-FILE PACK" in pack,
            self._diag(pack, "METACLAW MULTI-FILE PACK"),
        )
        self.assertTrue(
            "FILE: qs/data/analysis/c1/failure_digest.md" in pack,
            self._diag(pack, "failure_digest.md"),
        )
        prompt = fp.build_forensic_audit_prompt(
            "qs/data/bundles/sprint_pack.txt", 2
        )
        self.assertTrue("10-minute one-shot sprints" in prompt, prompt)
        self.assertTrue("\x60" not in prompt, prompt)

    def test_packSprints_progress(self) -> None:
        """Emit <=80-col [k/N] per-sprint digest milestones and suppress quiet."""
        fp = digest.ForensicPacker
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(Path(tmp).resolve() / "projects")
            prog_buf = io.StringIO()
            rep = takeout.ProgressReporter.forStdout(stage="pack", stream=prog_buf)
            fp.packSprints(
                paths=paths,
                chat_selectors=["1111aaaa", "3333cccc"],
                progress=rep,
            )
            prog_out = prog_buf.getvalue()
            for needle in (
                "[PROGRESS pack] Scanning sprint ledgers",
                "[1/2] Exporting sprint digest (FP-1)",
                "[2/2] Exporting sprint digest (FP-2)",
                "Writing qs/data/bundles/sprint_pack.txt",
            ):
                self.assertTrue(needle in prog_out, self._diag(prog_out, needle))
            for ln in prog_out.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue("\x60" not in ln, ln)

            quiet_buf = io.StringIO()
            quiet_rep = takeout.ProgressReporter.forStdout(
                stage="pack", enabled=False, stream=quiet_buf
            )
            fp.packSprints(
                paths=paths, chat_selectors=["3333cccc"], progress=quiet_rep
            )
            self.assertEqual(quiet_buf.getvalue(), "")

    def test_flow_cli_progress(self) -> None:
        """Verify sprint-pack CLI flushed stdout progress and -q/--json quiet."""
        cli_mod = self._cli_mod
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seedWorkspace(root)

            buf_prog = io.StringIO()
            with contextlib.redirect_stdout(buf_prog):
                rc = cli_mod.main([
                    "--projects-root", str(root), "sprint-pack", "--unreviewed"
                ])
            self.assertEqual(rc, 0)
            out_prog = buf_prog.getvalue()
            for needle in (
                "[PROGRESS pack] Scanning sprint ledgers",
                "[1/2] Exporting sprint digest",
                "[2/2] Exporting sprint digest",
                "[SPRINT-PACK] Mode=COMPACT",
            ):
                self.assertTrue(needle in out_prog, self._diag(out_prog, needle))
            self.assertLess(
                out_prog.index("[PROGRESS pack]"), out_prog.index("[SPRINT-PACK]")
            )
            for ln in out_prog.splitlines():
                if ln.startswith("[PROGRESS "):
                    self.assertLessEqual(len(ln), 80, ln)
                    self.assertTrue("\x60" not in ln, ln)

            buf_q = io.StringIO()
            with contextlib.redirect_stdout(buf_q):
                rc_q = cli_mod.main([
                    "--projects-root", str(root),
                    "sprint-pack", "1111aaaa", "--quiet",
                ])
            self.assertEqual(rc_q, 0)
            q_txt = buf_q.getvalue()
            self.assertTrue(
                "[PROGRESS " not in q_txt, self._diag(q_txt, "[PROGRESS ", False)
            )
            self.assertTrue(
                "[SPRINT-PACK]" in q_txt, self._diag(q_txt, "[SPRINT-PACK]")
            )

            buf_j = io.StringIO()
            with contextlib.redirect_stdout(buf_j):
                rc_j = cli_mod.main([
                    "--projects-root", str(root),
                    "sprint-pack", "3333cccc", "--json",
                ])
            self.assertEqual(rc_j, 0)
            parsed = json.loads(buf_j.getvalue())
            self.assertEqual(parsed["packed_count"], 1)

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify ForensicPacker honors AST <=650L class and <=65L methods."""
        self.assertEqual(digest.ForensicPacker.BRIDGE_CLIENT_HEADER, "hodo-emacs-cli")
        src = Path(inspect.getsourcefile(digest.ForensicPacker) or "").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(src)
        pub_methods = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 650, node.name
                )
        for node in ast.walk(tree):
            if (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.end_lineno
            ):
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 65, node.name
                )
                if not node.name.startswith("_"):
                    pub_methods += 1
        self.assertLessEqual(pub_methods, 12)


if __name__ == "__main__":
    unittest.main()
