#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.digest.SprintEpisodeLedger."""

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

PROJECT_ROOT = Path(__file__).resolve().parents[7]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import takeout  # noqa: E402  # ProgressReporter
from mxy.qs.takeout.gemini import catalog, digest, model, store  # noqa: E402  # HeaderCache, SprintEpisodeLedger, Chat, Prompt, Response, Turn, IntermediaryStore


class TestSprintEpisodeLedger(unittest.TestCase):
    """Verify incremental sprint_episodes.jsonl upserts and <=80-col Era Pareto."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[:120]!r})"

    @staticmethod
    def _seedSprints(root: Path) -> Any:
        """Seed multi-era sprint chats with 1-shot, 422, 409, and verifier logs."""
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        sprints_dir = root / "tasks" / "data" / "sprints"
        sprints_dir.mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, environ={})
        istore = store.IntermediaryStore(paths, "wade")

        f5 = "\x60" * 5
        sp1 = json.dumps({
            "sprint_id": "ER-1",
            "batches": [
                {"id": "B1", "title": "Core", "gear": "MED", "expected_files": ["qs/lib/A.py"]},
                {"id": "B2", "title": "Gate", "gear": "HIGH", "expected_files": ["qs/lib/B.py", "qs/lib/C.py"]},
            ],
        })
        upd = json.dumps({"op": "split_current", "current_batch": {"id": "B2"}, "insert_batches": [{"id": "B2B"}]})
        c1 = model.Chat(
            chat_id="era11111aaaa2222",
            account="wade",
            title="Sprint ER-1 Telemetry",
            sprint_id="ER-1",
            turns=[
                model.Turn(
                    chat_id="era11111aaaa2222", timestamp_iso="2026-12-10T10:00:00Z",
                    timestamp_utc="2026-12-10T10:00:00Z", timestamp_epoch=1796896800.0,
                    date_ymd="2026-12-10", prompt=model.Prompt("# Sprint ER-1: Plan"),
                    response=model.Response(f"Plan.\n\n{f5}text\n[SPRINT]\n{sp1}\n[/SPRINT]\n{f5}"),
                    turn_index=1, staged_at_ms=1000, sent_at_ms=1200, first_chunk_at_ms=2200, completed_at_ms=5200,
                ),
                model.Turn(
                    chat_id="era11111aaaa2222", timestamp_iso="2026-12-10T10:02:00Z",
                    timestamp_utc="2026-12-10T10:02:00Z", timestamp_epoch=1796896920.0,
                    date_ymd="2026-12-10", prompt=model.Prompt("[MED]\n### AUTO-SPRINT BATCH B1 (1/2): Core"),
                    response=model.Response(f"Done.\n\n{f5}text\n[FILE:qs/lib/A.py]\na = 1\n[/FILE:qs/lib/A.py]\n{f5}"),
                    turn_index=2, model_slug="gemini-4-neon",
                    staged_at_ms=1000, sent_at_ms=1300, first_chunk_at_ms=2300, completed_at_ms=8300,
                ),
                model.Turn(
                    chat_id="era11111aaaa2222", timestamp_iso="2026-12-10T10:04:00Z",
                    timestamp_utc="2026-12-10T10:04:00Z", timestamp_epoch=1796897040.0,
                    date_ymd="2026-12-10", prompt=model.Prompt("[HIGH]\n### AUTO-SPRINT BATCH B2 (2/2): Gate"),
                    response=model.Response(f"Split.\n\n{f5}text\n[SPRINT_UPDATE]\n{upd}\n[/SPRINT_UPDATE]\n{f5}"),
                    turn_index=3, model_slug="gemini-4-carbon",
                    staged_at_ms=1000, sent_at_ms=1200, first_chunk_at_ms=2000, completed_at_ms=6000,
                ),
                model.Turn(
                    chat_id="era11111aaaa2222", timestamp_iso="2026-12-10T10:06:00Z",
                    timestamp_utc="2026-12-10T10:06:00Z", timestamp_epoch=1796897160.0,
                    date_ymd="2026-12-10", prompt=model.Prompt(
                    "### SPRINT SYNTAX / SCHEMA QUARANTINE SELF-HEAL - BATCH B2\n"
                    "[FILE_LINE_CEILING_EXCEEDED] qs/lib/B.py has 812 lines (max 750).\n"
                    "Disk conflict on qs/lib/C.py: HTTP 409 Conflict.\n"
                    "=== Static verifier oo_granularity (OoGranularityVerifier.py qs) ===\n"
                    "[FAIL] OoGranularityVerifier failed on B.py\n"
                    "=== Static verifier check_gemx (chatx/bin/check_chatx.js) ===\n"
                    "[check-gemx OK] MetaClaw GemX HUD v1.13.29\n"
                    "FAIL: TestGate.test_ceiling_check\n" ),
                    response=model.Response(f"Fixed.\n\n{f5}text\n[PATCH:qs/lib/B.py]\n@@ replace B.run\ndef run():\n    return 1\n[/PATCH:qs/lib/B.py]\n{f5}"),
                    turn_index=4, model_slug="gemini-4-carbon",
                    staged_at_ms=2000, sent_at_ms=2200, first_chunk_at_ms=3200, completed_at_ms=9200
                ),
            ],
        )

        chats = [c1]
        for idx in range(2, 10):
            cid = f"era22222bbbb{idx :04d}"
            sid = f"ER-{idx}"
            chats.append(
                model.Chat(
                    chat_id=cid, account="wade", title=f"Sprint {sid} Clean", sprint_id=sid, turns=[
                    model.Turn( chat_id=cid, timestamp_iso="2026-12-11T12:00:00Z",
                    timestamp_utc="2026-12-11T12:00:00Z", timestamp_epoch=1796990400.0 + idx,
                    date_ymd="2026-12-11",
                    prompt=model.Prompt("[MED]\n### AUTO-SPRINT BATCH B1 (1/1): Fast"),
                    response=model.Response(f"Ok.\n\n{f5}text\n[PATCH:qs/lib/X.py]\n@@ replace X.f\ndef f():\n    return {idx}\n[/PATCH:qs/lib/X.py]\n{f5}"),
                    turn_index=1, model_slug="gemini-4-carbon",
                    staged_at_ms=1000, sent_at_ms=1100, first_chunk_at_ms=1900, completed_at_ms=4900,
                    ) ]
                )
            )
            (sprints_dir / f"{sid}.json").write_text(
                json.dumps({
                    "sprint_id": sid,
                    "status": "COMPLETED",
                    "chat_scope": f"/app/{cid}",
                    "started_at": "2026-12-11T12:00:00Z",
                    "completed_at": "2026-12-11T12:02:00Z",
                    "batches": [{"id": "B1"}],
                }),
                encoding="utf-8",
            )

        (sprints_dir / "ER-1.json").write_text(
            json.dumps({
                "sprint_id": "ER-1",
                "status": "COMPLETED",
                "chat_scope": "/app/era11111aaaa2222",
                "started_at": "2026-12-10T10:00:00Z",
                "completed_at": "2026-12-10T10:07:00Z",
                "batches": [{"id": "B1"}, {"id": "B2"}],
            }),
            encoding="utf-8",
        )
        istore.upsertChats(chats)
        return paths

    def test_inferEngineVersion(self) -> None:
        """Extract GemX HUD era version, 422 tags, 409 conflicts, and verifiers."""
        sel = digest.SprintEpisodeLedger
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedSprints(Path(tmp).resolve() / "projects")
            istore = store.IntermediaryStore(paths, "wade")
            chat = istore.loadChat("era11111aaaa2222")
            assert chat is not None
            self.assertEqual(sel.inferEngineVersion(chat), "v1.13.29")

            rows = sel.buildChatEpisodes(chat, source_sig="sig1")
            self.assertEqual(len(rows), 2)
            ep1, ep2 = rows[0], rows[1]
            self.assertTrue(ep1["one_shot"])
            self.assertEqual(ep1["model_slug"], "gemini-4-neon")
            self.assertEqual(ep1["patch_vs_file"], "FILE")
            self.assertEqual(ep1["active_exec_sec"], 7.3)
            self.assertEqual(ep1["tags_422"], [])

            self.assertFalse(ep2["one_shot"])
            self.assertEqual(ep2["split_count"], 1)
            self.assertEqual(ep2["repair_turns"], 1)
            self.assertEqual(ep2["tags_422"], ["FILE_LINE_CEILING_EXCEEDED"])
            self.assertEqual(ep2["http_409_count"], 1)
            self.assertEqual(ep2["failing_verifiers"], ["OoGranularityVerifier"])
            self.assertEqual(ep2["failing_tests"], ["TestGate.test_ceiling_check"])

    def test_syncLedger_cache(self) -> None:
        """Upsert sprint_episodes.jsonl and reuse unchanged sprints in <300ms."""
        sel = digest.SprintEpisodeLedger
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedSprints(Path(tmp).resolve() / "projects")
            cold = sel.syncLedger(paths)
            self.assertEqual(cold["sprint_count"], 9)
            self.assertEqual(cold["episode_count"], 10)
            self.assertEqual(cold["hydrated_sprints"], 9)
            self.assertEqual(cold["reused_sprints"], 0)

            warm = sel.syncLedger(paths)
            self.assertEqual(warm["sprint_count"], 9)
            self.assertEqual(warm["episode_count"], 10)
            self.assertEqual(warm["reused_sprints"], 9)
            self.assertEqual(warm["hydrated_sprints"], 0)
            self.assertLess(warm["elapsed_ms"], 300.0)

            loaded = sel.loadEpisodes(paths)
            self.assertEqual(len(loaded), 10)

    def test_syncLedger_warm(self) -> None:
        """Load HeaderCache once on cold chunks, zero-hydrate warm, indent slow."""
        sel = digest.SprintEpisodeLedger
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedSprints(Path(tmp).resolve() / "projects")
            orig_load = catalog.HeaderCache.loadHeaders
            load_calls: list[int] = []

            def _spyLoad(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
                load_calls.append(1)
                return orig_load(*args, **kwargs)

            slow_ticks = iter([0.0, 0.0, 0.0, 1.8, 2.0, 2.2, 4.3, 4.5, 4.6, 4.7, 4.8, 4.9, 5.0])
            slow_buf = io.StringIO()
            slow_rep = takeout.ProgressReporter.forStdout(
                stage="pareto",
                stream=slow_buf,
                clock_fn=lambda: next(slow_ticks, 5.0),
            )
            with patch.object(
                catalog.HeaderCache, "loadHeaders", side_effect=_spyLoad
            ):
                cold = sel.syncLedger(paths, progress=slow_rep)
            self.assertEqual(cold["hydrated_sprints"], 9)
            self.assertEqual(len(load_calls), 1)
            slow_out = slow_buf.getvalue()
            self.assertTrue("  - [" in slow_out, self._diag(slow_out, "  - ["))
            for ln in slow_out.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue("\x60" not in ln, ln)

            warm_buf = io.StringIO()
            warm_rep = takeout.ProgressReporter.forStdout(
                stage="pareto", stream=warm_buf, clock_fn=lambda: 10.0
            )
            with (
                patch.object(
                    catalog.HeaderCache,
                    "hydrateChat",
                    side_effect=AssertionError("Warm sync must not hydrateChat"),
                ),
                patch.object(
                    model.Chat,
                    "fromDict",
                    side_effect=AssertionError("Warm sync must not fromDict"),
                ),
            ):
                warm = sel.syncLedger(paths, progress=warm_rep)
            self.assertEqual(warm["reused_sprints"], 9)
            self.assertEqual(warm["hydrated_sprints"], 0)
            warm_out = warm_buf.getvalue()
            self.assertTrue(
                "  - [" not in warm_out, self._diag(warm_out, "  - [", False)
            )

    def test_summarizeEras(self) -> None:
        """Render <=80-column zero-backtick Era Pareto tables across eras."""
        sel = digest.SprintEpisodeLedger
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedSprints(Path(tmp).resolve() / "projects")
            res = sel.runEraPareto(paths)
            md = res["pareto_markdown"]
            for needle in (
                "# Layer-0 Sprint Episode Ledger & Era Pareto",
                "v1.13.29",
                "era4-telem",
                "FILE_LINE_CEILING_EXCEEDED",
                "HTTP_409_DISK_CONFLICT",
                "OoGranularityVerifier",
                "TestGate.test_ceiling_check",
            ):
                self.assertTrue(needle in md, self._diag(md, needle))
            for ln in md.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue("\x60" not in ln and "\x24" not in ln and "\u2014" not in ln, ln)

    def test_flow_cli_era_pareto(self) -> None:
        """Verify sprint-pack --era-pareto progress, -q/--quiet, and --json."""
        cli_path = PROJECT_ROOT / "bin" / "qs_takeout.py"
        spec = importlib.util.spec_from_file_location("qs_takeout_pareto_cli", cli_path)
        assert spec is not None and spec.loader is not None
        cli_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli_mod)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seedSprints(root)

            buf_txt = io.StringIO()
            with contextlib.redirect_stdout(buf_txt):
                rc = cli_mod.main(["--projects-root", str(root), "sprint-pack", "--era-pareto"])
            self.assertEqual(rc, 0)
            out_txt = buf_txt.getvalue()
            for needle in (
                "[PROGRESS pareto] Scanning sprint ledgers",
                "Hydrating chat mirrors",
                "Output: qs/data/bundles/sprint_episodes.jsonl",
                "Output: qs/data/bundles/sprint_era_pareto.md",
            ):
                self.assertTrue(needle in out_txt, self._diag(out_txt, needle))
            self.assertLess(
                out_txt.index("[PROGRESS pareto]"),
                out_txt.index("# Layer-0 Sprint Episode Ledger"),
            )
            for ln in out_txt.splitlines():
                if ln.startswith("[PROGRESS "):
                    self.assertLessEqual(len(ln), 80, ln)
                    self.assertTrue("\x60" not in ln, ln)

            buf_q = io.StringIO()
            with contextlib.redirect_stdout(buf_q):
                rc_q = cli_mod.main([
                    "--projects-root", str(root), "sprint-pack", "--era-pareto", "-q"
                ])
            self.assertEqual(rc_q, 0)
            q_txt = buf_q.getvalue()
            self.assertTrue(
                "[PROGRESS " not in q_txt, self._diag(q_txt, "[PROGRESS ", False)
            )

            buf_json = io.StringIO()
            with contextlib.redirect_stdout(buf_json):
                rc_j = cli_mod.main([
                    "--projects-root", str(root), "sprint-pack", "--era-pareto", "--json"
                ])
            self.assertEqual(rc_j, 0)
            parsed = json.loads(buf_json.getvalue())
            self.assertEqual(parsed["sprint_count"], 9)
            self.assertEqual(parsed["episode_count"], 10)

    def test_syncLedger_progress(self) -> None:
        """Emit <=80-col zero-backtick progress milestones and suppress quiet."""
        sel = digest.SprintEpisodeLedger
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedSprints(Path(tmp).resolve() / "projects")
            cold_buf = io.StringIO()
            rep = takeout.ProgressReporter.forStdout(stage="pareto", stream=cold_buf)
            sel.runEraPareto(paths, progress=rep)
            cold_out = cold_buf.getvalue()
            for needle in (
                "[PROGRESS pareto] Scanning sprint ledgers",
                "Hydrating chat mirrors",
                "/9]",
                "sprint_episodes.jsonl",
            ):
                self.assertTrue(needle in cold_out, self._diag(cold_out, needle))
            for ln in cold_out.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue("\x60" not in ln, ln)

            warm_buf = io.StringIO()
            warm_rep = takeout.ProgressReporter.forStdout(
                stage="pareto", stream=warm_buf
            )
            sel.syncLedger(paths, progress=warm_rep)
            warm_out = warm_buf.getvalue()
            self.assertTrue("[0/0]" in warm_out, self._diag(warm_out, "[0/0]"))

            quiet_buf = io.StringIO()
            quiet_rep = takeout.ProgressReporter.forStdout(
                stage="pareto", enabled=False, stream=quiet_buf
            )
            sel.runEraPareto(paths, progress=quiet_rep)
            self.assertEqual(quiet_buf.getvalue(), "")

    def test_buildChatEpisodes_inferred(self) -> None:
        """Infer unverified turns via slash header and active ledger batch specs."""
        sel, f5 = digest.SprintEpisodeLedger, "\x60" * 5
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            (root / "config").mkdir(parents=True, exist_ok=True)
            (root / "tasks" / "data" / "sprints").mkdir(parents=True, exist_ok=True)
            (root / "config" / "model_tiers.json").write_text(
                json.dumps({
                    "tier_defaults": {
                        "mechanical": {"model": "4 Neon", "slug": "4-neon"},
                        "frontier": {"model": "4 Carbon", "slug": "4-carbon"},
                    },
                    "routine_defaults": {"impl": {"batch_tier": "mechanical"}},
                }),
                encoding="utf-8",
            )
            (root / "tasks" / "data" / "sprints" / "INF-1.json").write_text(
                json.dumps({
                    "sprint_id": "INF-1", "status": "COMPLETED", "kind": "impl",
                    "engine_version": "v1.13.40",
                    "batches": [
                        {"id": "B1", "tier": "mechanical"},
                        {"id": "B2", "model": "4 Carbon"},
                    ],
                }),
                encoding="utf-8",
            )
            chat = model.Chat(
                chat_id="inf11111aaaa0001", account="wade", sprint_id="INF-1",
                turns=[
                    model.Turn(
                        chat_id="inf11111aaaa0001", timestamp_iso="2026-12-16T10:00:00Z",
                        timestamp_utc="2026-12-16T10:00:00Z", timestamp_epoch=1797415200.0,
                        date_ymd="2026-12-16",
                        prompt=model.Prompt("/neon med\n### AUTO-SPRINT BATCH B1 (1/2): Core"),
                        response=model.Response(f"Ok.\n\n{f5}text\n[FILE:qs/a.py]\na=1\n[/FILE:qs/a.py]\n{f5}"),
                        turn_index=1, model_slug="gemini-unverified",
                    ),
                    model.Turn(
                        chat_id="inf11111aaaa0001", timestamp_iso="2026-12-16T10:02:00Z",
                        timestamp_utc="2026-12-16T10:02:00Z", timestamp_epoch=1797415320.0,
                        date_ymd="2026-12-16",
                        prompt=model.Prompt("[HIGH]\n### AUTO-SPRINT BATCH B2 (2/2): Gate"),
                        response=model.Response(f"Ok.\n\n{f5}text\n[PATCH:qs/b.py]\n@@ replace f\ndef f(): return 1\n[/PATCH:qs/b.py]\n{f5}"),
                        turn_index=2, model_slug="gemini-unverified",
                    ),
                ],
            )
            rows = sel.buildChatEpisodes(
                chat,
                ledger={"sprint_id": "INF-1", "status": "COMPLETED", "ledger_rel": "tasks/data/sprints/INF-1.json"},
                projects_root=root,
            )
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["model_slug"], "gemini-4-neon")
            self.assertEqual(rows[0]["provenance_source"], "ledger_inferred")
            self.assertEqual(rows[1]["model_slug"], "gemini-4-carbon")
            self.assertEqual(rows[1]["provenance_source"], "ledger_inferred")

    def test_buildChatEpisodes_escalation(self) -> None:
        """Apply post-v1.13.37 routine defaults and 2-strike escalation on unverified rows."""
        sel, f5 = digest.SprintEpisodeLedger, "\x60" * 5
        cfg = {
            "tier_defaults": {
                "mechanical": {"slug": "4-neon"},
                "frontier": {"slug": "4-carbon"},
            },
            "routine_defaults": {"impl": {"batch_tier": "mechanical"}},
            "repair_escalation": {"consecutive_strikes": 2, "target_slug": "4-carbon"},
        }
        chat = model.Chat(
            chat_id="esc11111aaaa0002", account="wade", sprint_id="ESC-1",
            turns=[
                model.Turn(
                    chat_id="esc11111aaaa0002", timestamp_iso="2026-12-16T11:00:00Z",
                    timestamp_utc="2026-12-16T11:00:00Z", timestamp_epoch=1797418800.0,
                    date_ymd="2026-12-16",
                    prompt=model.Prompt("[MED]\n### AUTO-SPRINT BATCH B1 (1/1): Fix"),
                    response=model.Response("Draft."), turn_index=1, model_slug="gemini-unverified",
                ),
                model.Turn(
                    chat_id="esc11111aaaa0002", timestamp_iso="2026-12-16T11:01:00Z",
                    timestamp_utc="2026-12-16T11:01:00Z", timestamp_epoch=1797418860.0,
                    date_ymd="2026-12-16",
                    prompt=model.Prompt("### SPRINT AUTOMATED 1-ROUND TRACEBACK REPAIR - Batch B1\nFAIL: test_a"),
                    response=model.Response("Retry 1."), turn_index=2, model_slug="gemini-unverified",
                ),
                model.Turn(
                    chat_id="esc11111aaaa0002", timestamp_iso="2026-12-16T11:02:00Z",
                    timestamp_utc="2026-12-16T11:02:00Z", timestamp_epoch=1797418920.0,
                    date_ymd="2026-12-16",
                    prompt=model.Prompt("### SPRINT SYNTAX / SCHEMA QUARANTINE SELF-HEAL - Batch B1\n[SCHEMA_INVALID_422]"),
                    response=model.Response(f"Fixed.\n\n{f5}text\n[FILE:qs/a.py]\na=2\n[/FILE:qs/a.py]\n{f5}"),
                    turn_index=3, model_slug="gemini-unverified",
                ),
            ],
        )
        rows = sel.buildChatEpisodes(
            chat, ledger={"sprint_id": "ESC-1", "engine_version": "v1.13.40"}, tier_cfg=cfg
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["schema_version"], 2)
        self.assertEqual(rows[0]["model_slug"], "gemini-4-neon")
        self.assertEqual(rows[0]["provenance_source"], "ledger_inferred")

    def test_syncLedger_upgrade(self) -> None:
        """Re-hydrate cached schema v1 gemini-unverified rows to schema v2."""
        sel = digest.SprintEpisodeLedger
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedSprints(root)
            first = sel.syncLedger(paths)
            l_path = Path(first["ledger_path"])
            stale_rows = sel.loadEpisodes(paths, l_path)
            for r in stale_rows:
                r["schema_version"] = 1
                r["model_slug"] = "gemini-unverified"
                r.pop("provenance_source", None)
            l_path.write_text(
                "".join(json.dumps(r) + "\n" for r in stale_rows), encoding="utf-8"
            )
            refreshed = sel.syncLedger(paths)
            self.assertEqual(refreshed["hydrated_sprints"], 9)
            self.assertEqual(refreshed["reused_sprints"], 0)
            reloaded = sel.loadEpisodes(paths, l_path)
            self.assertTrue(all(r.get("schema_version") == 2 for r in reloaded))
            self.assertTrue(all("provenance_source" in r for r in reloaded))

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify SprintEpisodeLedger AST bounds and snake_case aliases."""
        sel = digest.SprintEpisodeLedger
        for alias in (
            "ledger_path", "pareto_path", "infer_engine_version",
            "extract_failure_signals", "build_chat_episodes", "load_episodes",
            "sync_ledger", "summarize_eras", "render_era_pareto", "run_era_pareto",
        ):
            self.assertTrue(callable(getattr(sel, alias)), alias)
        src = Path(inspect.getsourcefile(sel) or "").read_text(encoding="utf-8")
        tree = ast.parse(src)
        pub_methods = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 645, node.name)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 65, node.name)
                if not node.name.startswith("_"):
                    pub_methods += 1
        self.assertLessEqual(pub_methods, 12)


if __name__ == "__main__":
    unittest.main()
