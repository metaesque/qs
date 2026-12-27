#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.quota.ChatInspector."""

import argparse
import ast
import contextlib
import inspect
import io
import json
from pathlib import Path
import sys
import tempfile
from typing import Any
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
from mxy.qs.takeout.gemini import model, quota, store  # noqa: E402  # Chat, Prompt, Response, Turn, ChatInspector, ChatMirrorStore, IntermediaryStore


class TestChatInspector(unittest.TestCase):
    """Verify 4-way turn provenance, cost replay, <=80-col output, and CLI."""

    FIXED_EPOCH = 1796670000.0

    @staticmethod
    def _makePaths(tmp_dir: str) -> Any:
        """Create isolated Paths inside a resolved temporary workspace."""
        root = Path(tmp_dir).resolve() / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @classmethod
    def _seedMultiSourceChat(cls, paths: Any) -> str:
        """Seed a 2-turn chat across Takeout, GemX Live, and GemX Harvest."""
        cid = "abcd1234ef567890"
        istore = store.IntermediaryStore(paths, "wade")
        t1_to = model.Turn(
            chat_id=cid,
            timestamp_iso="2026-12-06T12:00:00Z",
            timestamp_utc="2026-12-06T12:00:00Z",
            timestamp_epoch=1796625600.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt(
                "[HIGH]\nVerify 4-way provenance and AI Studio cost replay",
                token_count=120_000,
                token_count_source="rust_tokenizer",
            ),
            response=model.Response(
                "Summary:\n\n- .\n- Grounded finding.",
                token_count=2_000,
                token_count_source="rust_tokenizer",
            ),
            turn_index=1,
            snapshot_ids=["20261206"],
            capture_source="google_takeout",
            prompt_tokens=120_000,
            thinking_tokens=0,
            response_tokens=2_000,
            total_tokens=122_000,
            token_count_source="rust_tokenizer",
        )
        t2_to = model.Turn(
            chat_id=cid,
            timestamp_iso="2026-12-06T12:05:00Z",
            timestamp_utc="2026-12-06T12:05:00Z",
            timestamp_epoch=1796625900.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt(
                "[MED]\nConfirm Turn 2 crosses 200k long-context tier",
                token_count=90_000,
                token_count_source="rust_tokenizer",
            ),
            response=model.Response(
                "Confirmed 2x tier transition.",
                token_count=1_500,
                token_count_source="rust_tokenizer",
            ),
            turn_index=2,
            snapshot_ids=["20261206"],
            capture_source="google_takeout",
            prompt_tokens=90_000,
            thinking_tokens=0,
            response_tokens=1_500,
            total_tokens=91_500,
            token_count_source="rust_tokenizer",
        )
        istore.upsertChats(
            [
                model.Chat(
                    chat_id=cid,
                    account="wade",
                    title="qs: 4-Way Cost Drilldown",
                    turns=[t1_to, t2_to],
                )
            ],
            snapshot_id="20261206",
        )
        m_store = store.ChatMirrorStore(paths=paths, account="wade")
        m_store.archiveTurn(
            {
                "chat_id": cid,
                "turn_index": 1,
                "prompt_markdown": "[HIGH]\nVerify 4-way provenance and AI Studio cost replay",
                "thinking_markdown": "- Check Takeout redaction\n- Replay prefix",
                "response_markdown": "Summary:\n\n- Unredacted DOM line.\n- Grounded finding.",
                "stopwatch": {
                    "sent_at_ms": 1_000,
                    "first_chunk_at_ms": 2_200,
                    "completed_at_ms": 6_200,
                },
            }
        )
        m_store.archiveChat(
            {
                "chat_id": cid,
                "capture_source": "gemx_harvest",
                "turns": [
                    {
                        "turn_index": 1,
                        "prompt_markdown": "erify 4-way provenance and AI Studio cost replay",
                        "thinking_markdown": "- Check Takeout redaction\n- Replay prefix",
                        "response_markdown": "Summary:\n\n- Unredacted DOM line.\n- Grounded finding.",
                    }
                ],
            }
        )
        return cid

    def test_resolveChat_exact(self) -> None:
        """Resolve latest, @chat:id, unique prefix, and reject ambiguity."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            inspector = quota.ChatInspector(
                paths=paths, clock_fn=lambda: self.FIXED_EPOCH
            )
            with self.assertRaises(ValueError):
                inspector.resolveChat("latest")

            cid = self._seedMultiSourceChat(paths)
            store.IntermediaryStore(paths, "wade").upsertChats(
                [
                    model.Chat(
                        chat_id="abcd999900001111",
                        account="wade",
                        turns=[
                            model.Turn(
                                chat_id="abcd999900001111",
                                timestamp_iso="2026-12-05T10:00:00Z",
                                timestamp_utc="2026-12-05T10:00:00Z",
                                timestamp_epoch=1796532000.0,
                                date_ymd="2026-12-05",
                                prompt=model.Prompt("Older chat"),
                                response=model.Response("Older reply"),
                                turn_index=1,
                            )
                        ],
                    )
                ]
            )
            self.assertEqual(inspector.resolveChat("latest"), ("wade", cid))
            self.assertEqual(
                inspector.resolveChat(f"@chat:{cid}#Turn1"), ("wade", cid)
            )
            self.assertEqual(
                inspector.resolve_target_chat("abcd1234"), ("wade", cid)
            )
            with self.assertRaises(ValueError):
                inspector.resolveChat("abcd")
            with self.assertRaises(ValueError):
                inspector.resolveChat("missing_id")

    def test_resolveChat_suffix(self) -> None:
        """Resolve >=6-hex suffix, /u/N/app/ scope, sprint_id, and 404 text."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            cid = self._seedMultiSourceChat(paths)
            sp_dir = paths.projects_root / "tasks" / "data" / "sprints"
            sp_dir.mkdir(parents=True, exist_ok=True)
            (sp_dir / "BRIDGE-HARDEN.json").write_text(
                json.dumps(
                    {
                        "sprint_id": "BRIDGE-HARDEN",
                        "status": "RUNNING",
                        "chat_scope": f"/u/1/app/{cid}",
                        "batches": [{"id": "b1"}],
                    }
                ),
                encoding="utf-8",
            )
            inspector = quota.ChatInspector(
                paths=paths, clock_fn=lambda: self.FIXED_EPOCH
            )
            self.assertEqual(inspector.resolveChat("ef567890"), ("wade", cid))
            self.assertEqual(inspector.resolveChat("567890"), ("wade", cid))
            self.assertEqual(
                inspector.resolveChat(f"/u/2/app/{cid[-8:] }#Turn2".replace(" ", "")),
                ("wade", cid),
            )
            self.assertEqual(
                inspector.resolveChat("BRIDGE-HARDEN"), ("wade", cid)
            )
            rep = inspector.inspectChat("ef567890", turn_index=1)
            self.assertEqual(rep["chat_id"], cid)
            self.assertEqual(rep["shown_turns"], 1)
            with self.assertRaises(ValueError) as cm_nf:
                inspector.inspectChat("missing_chat")
            err_msg = str(cm_nf.exception)
            self.assertTrue("Unknown archived chat selector" in err_msg, err_msg)
            self.assertTrue("not found" in err_msg.lower(), err_msg)

    def test_sourceMatrix_ledger(self) -> None:
        """Align 3-source provenance slots against the canonical Chat."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            cid = self._seedMultiSourceChat(paths)
            inspector = quota.ChatInspector(
                paths=paths, clock_fn=lambda: self.FIXED_EPOCH
            )
            canonical = inspector.loadCanonical("wade", cid)
            self.assertIsNotNone(canonical)
            rows, meta = inspector.sourceMatrix("wade", cid, canonical)
            self.assertTrue(meta["has_provenance_file"])
            self.assertEqual(len(rows), 2)
            self.assertTrue(rows[0]["has_divergence"])
            self.assertEqual(
                rows[0]["columns"]["gemx_live"]["ttft_ms"], 1200
            )
            self.assertIsNotNone(rows[0]["columns"]["google_takeout"])
            self.assertIsNotNone(rows[0]["columns"]["gemx_harvest"])
            self.assertIsNotNone(rows[0]["columns"]["canonical"])

    def test_sourceMatrix_fallback(self) -> None:
        """Fall back to legacy disk turns when provenance ledger is absent."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            cid = self._seedMultiSourceChat(paths)
            inspector = quota.ChatInspector(
                paths=paths, clock_fn=lambda: self.FIXED_EPOCH
            )
            canonical = inspector.loadCanonical("wade", cid)
            self.assertIsNotNone(canonical)
            prov_file = store.ProvenanceStore(paths, "wade").provPath(cid)
            prov_file.unlink()
            fb_rows, fb_meta = inspector.collect_source_matrix(
                "wade", cid, canonical
            )
            self.assertFalse(fb_meta["has_provenance_file"])
            self.assertTrue(fb_meta["used_legacy_fallback"])
            self.assertEqual(len(fb_rows), 2)
            self.assertIsNotNone(fb_rows[0]["columns"]["canonical"])

    def test_inspectChat_costs(self) -> None:
        """Replay Turn 1..N AI Studio costs, >200k tier, and sub shares."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            cid = self._seedMultiSourceChat(paths)
            inspector = quota.ChatInspector(
                paths=paths, clock_fn=lambda: self.FIXED_EPOCH
            )
            full = inspector.inspectChat("latest")
            self.assertEqual(full["chat_id"], cid)
            self.assertEqual(full["provider_short"], "GEM")
            self.assertEqual(full["total_turns"], 2)
            self.assertEqual(full["shown_turns"], 2)
            self.assertEqual(full["divergent_turns"], 2)
            self.assertGreater(
                full["cost_summary"]["peak_input_tokens"], 200_000
            )
            self.assertEqual(full["turns"][1]["cost"]["tier_slug"], ">200k")
            self.assertEqual(
                [s["tier_monthly_usd"] for s in full["subscription_shares"]],
                [20.0, 100.0, 200.0],
            )

    def test_inspectChat_filters(self) -> None:
        """Filter inspectChat by turn_index, diff_only, and reject <=0."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            cid = self._seedMultiSourceChat(paths)
            inspector = quota.ChatInspector(
                paths=paths, clock_fn=lambda: self.FIXED_EPOCH
            )
            t1_diff = inspector.inspect_chat(cid, turn_index=1, diff_only=True)
            self.assertEqual(t1_diff["shown_turns"], 1)
            self.assertEqual(t1_diff["turns"][0]["turn_index"], 1)

            t2_only = inspector.inspectChat(cid, turn_index=2)
            self.assertEqual(t2_only["shown_turns"], 1)
            self.assertEqual(t2_only["turns"][0]["turn_index"], 2)
            self.assertEqual(
                inspector.inspectChat(cid, turn_index=9)["shown_turns"], 0
            )

            for bad_turn in (0, -1):
                with self.assertRaises(ValueError):
                    inspector.inspectChat(cid, turn_index=bad_turn)

    def test_configureParser(self) -> None:
        """Register zero-backtick inspect-chat subparser on ArgumentParser."""
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="subcommand")
        quota.ChatInspector.configureParser(sub)
        self.assertTrue("\x60" not in parser.format_help())

    def test_runCli_text(self) -> None:
        """Verify <=80-col zero-backtick report and -o Output receipt."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            cid = self._seedMultiSourceChat(paths)
            parser = argparse.ArgumentParser()
            quota.ChatInspector.configureParser(
                parser.add_subparsers(dest="subcommand")
            )
            out_file = paths.bundlesDir() / "inspect_out.txt"
            args_txt = parser.parse_args(
                ["inspect-chat", cid[:8], "--diff-only", "-o", str(out_file)]
            )
            buf_txt = io.StringIO()
            with contextlib.redirect_stdout(buf_txt):
                rc_txt = quota.ChatInspector.runCli(
                    paths, args_txt, clock_fn=lambda: self.FIXED_EPOCH
                )
            self.assertEqual(rc_txt, 0)
            txt = buf_txt.getvalue()
            self.assertTrue(
                "=== QS 4-Way Chat:" in txt,
                f"Missing banner in {len(txt)}B (head={txt[:120]!r})",
            )
            self.assertTrue(
                "  Output: qs/data/bundles/inspect_out.txt" in txt,
                f"Missing receipt in {len(txt)}B (head={txt[:120]!r})",
            )
            self.assertTrue(out_file.is_file())
            saved = out_file.read_text(encoding="utf-8")
            for bad in ("\x60", "\u2014", "$"):
                self.assertTrue(bad not in saved, f"Unexpected {bad!r}")
            for line in saved.splitlines():
                self.assertLessEqual(len(line), 80, line)

    def test_runCli_json(self) -> None:
        """Verify --json output via run_cli alias and unknown selector error."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            cid = self._seedMultiSourceChat(paths)
            parser = argparse.ArgumentParser()
            quota.ChatInspector.configureParser(
                parser.add_subparsers(dest="subcommand")
            )
            args_json = parser.parse_args(["inspect-chat", "latest", "--json"])
            buf_json = io.StringIO()
            with contextlib.redirect_stdout(buf_json):
                rc_json = quota.ChatInspector.run_cli(
                    paths, args_json, clock_fn=lambda: self.FIXED_EPOCH
                )
            self.assertEqual(rc_json, 0)
            parsed = json.loads(buf_json.getvalue())
            self.assertEqual(parsed["chat_id"], cid)

            args_err = parser.parse_args(["inspect-chat", "unknown_xyz"])
            with self.assertRaises(ValueError):
                quota.ChatInspector.runCli(paths, args_err)

    def test_flow_ast_granularity_bounds(self) -> None:
        """Enforce aliases, module imports, <=645L class, and <=65L methods."""
        for alias in (
            "resolve_target_chat",
            "load_canonical_chat",
            "collect_source_matrix",
            "inspect_chat",
            "format_report",
            "configure_subparser",
            "run_cli",
            "_format_column_cells",
        ):
            self.assertTrue(callable(getattr(quota.ChatInspector, alias)), alias)
        src_path = Path(inspect.getsourcefile(quota.ChatInspector) or "")
        src_text = src_path.read_text(encoding="utf-8")
        tree = ast.parse(src_text)
        pub_methods = 0
        class_nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)]
        self.assertEqual(len(class_nodes), 1)
        for node in class_nodes:
            if node.end_lineno:
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 645, node.name
                )
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                "wmc"
            ):
                for alias in node.names:
                    self.assertFalse(
                        alias.name[:1].isupper(),
                        f"Direct class import forbidden: {node.module}.{alias.name}",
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
