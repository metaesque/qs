#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.quota.TurnExtractor."""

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
from mxy.qs.takeout.gemini import model, quota, store  # noqa: E402  # Chat, Prompt, Response, Turn, TurnExtractor, ChatMirrorStore, IntermediaryStore


class TestTurnExtractor(unittest.TestCase):
    """Verify TurnExtractor mirror-first lookup, fallback, fencing, and CLI."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[ : 120]!r})"

    @staticmethod
    def _makePaths(tmp_dir: str) -> Any:
        """Create isolated Paths rooted in a resolved temporary workspace."""
        root = Path(tmp_dir).resolve() / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _seedChats(paths: Any) -> None:
        """Seed one intermediary-only chat and one newer mirror-backed chat."""
        t3, t5 = chr(96) * 3, chr(96) * 5
        inter_a = store.IntermediaryStore(paths, "alpha")
        t_json = model.Turn(
            chat_id="jsononly11112222",
            timestamp_iso="2026-12-05T10:00:00Z",
            timestamp_utc="2026-12-05T10:00:00Z",
            timestamp_epoch=1796464800.0,
            date_ymd="2026-12-05",
            prompt=model.Prompt(
                "[MED]\nJSON fallback prompt",
                token_count=10,
                token_count_source="bytes_estimate",
            ),
            response=model.Response(
                f"Fallback code:\n\n{t3}python\nx = 1\n{t3}",
                code_block_count=1,
                capture_channels=[],
                emitted_files=[],
                token_count=16,
                token_count_source="bytes_estimate",
            ),
            turn_index=1,
            thinking_markdown="- JSON thought bullet",
            prompt_tokens=10,
            thinking_tokens=6,
            response_tokens=16,
            total_tokens=32,
            token_count_source="bytes_estimate",
        )
        inter_a.upsertChats(
            [
                model.Chat(
                    chat_id="jsononly11112222",
                    account="alpha",
                    title="qs: JSON Fallback Chat",
                    turns=[t_json],
                )
            ],
            record_provenance=False,
        )

        mirror_b = store.ChatMirrorStore(paths=paths, account="beta")
        mirror_b.archiveTurn(
            {
                "chat_id": "9d966e791258f272",
                "turn_index": 1,
                "timestamp_epoch": 1796650000.0,
                "prompt_markdown": "[HIGH]\nTurn 1 mirror prompt",
                "thinking_markdown": "- Turn 1 mirror thinking",
                "response_markdown": "Turn 1 mirror response.",
            }
        )
        mirror_b.archiveTurn(
            {
                "chat_id": "9d966e791258f272",
                "turn_index": 2,
                "timestamp_epoch": 1796650600.0,
                "prompt_markdown": "[HIGH]\nTurn 2 mirror prompt",
                "thinking_markdown": "- Turn 2 mirror thinking",
                "response_markdown": (
                    f"Mirror Turn 2 prose.\n\n{t5}text\n[PROBE]\ncmd: ls\n[/PROBE]\n{t5}"
                ),
            }
        )
        resp_md_path = (
            paths.chatMirrorsDir("beta")
            / "9d966e791258f272"
            / "turns"
            / "002"
            / "response.md"
        )
        resp_md_path.write_text(
            f"Mirror-priority Turn 2.\n\n{t5}text\n[PROBE]\ncmd: pwd\n[/PROBE]\n{t5}\n",
            encoding="utf-8",
        )

    def test_splitAnchor(self) -> None:
        """Split trailing #TurnK anchor from a normalized chat selector."""
        self.assertEqual(
            quota.TurnExtractor.splitAnchor("@chat:9d966e79#Turn19"),
            ("9d966e79", "19"),
        )

    def test_parseTurnSpec(self) -> None:
        """Resolve 1-based, last, negative, and invalid turn specifiers."""
        te = quota.TurnExtractor
        self.assertEqual(te.parseTurnSpec(None, 5), 5)
        self.assertEqual(te.parseTurnSpec("last", 5), 5)
        self.assertEqual(te.parseTurnSpec("2", 5), 2)
        self.assertEqual(te.parseTurnSpec("Turn3", 5), 3)
        self.assertEqual(te.parseTurnSpec("-2", 5), 4)
        for invalid in ("0", "6", "abc"):
            with self.assertRaises(ValueError):
                te.parseTurnSpec(invalid, 5)
        with self.assertRaises(ValueError):
            te.parseTurnSpec("1", 0)

    def test_chooseFence(self) -> None:
        """Size backtick fence strictly longer than inner 3-tick runs."""
        te = quota.TurnExtractor
        t3 = chr(96) * 3
        self.assertEqual(len(te.chooseFence("plain text")), 4)
        self.assertEqual(len(te.chooseFence(f"{t3}py\npass\n{t3}")), 4)

    def test_wrapFence(self) -> None:
        """Wrap Markdown with collision-safe N+1 backtick fences."""
        te = quota.TurnExtractor
        t5 = chr(96) * 5
        fenced_five = te.wrapFence(f"Header\n\n{t5}text\ninner\n{t5}")
        lines = fenced_five.splitlines()
        self.assertEqual(lines[0], chr(96) * 6 + "markdown")
        self.assertEqual(lines[-1], chr(96) * 6)
        self.assertEqual(te.wrapFence(""), chr(96) * 4 + "markdown\n" + chr(96) * 4)

    def test_extractTurn(self) -> None:
        """Verify mirror turns/{NNN}/response.md priority and JSON fallback."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedChats(paths)
            ext = quota.TurnExtractor(paths=paths, clock_fn=lambda: 1796660000.0)

            latest = ext.extractTurn("latest")
            self.assertEqual(latest["account"], "beta")
            self.assertEqual(latest["chat_id"], "9d966e791258f272")
            self.assertEqual(latest["turn_index"], 2)
            resp_md = latest["response_markdown"]
            self.assertTrue(
                "Mirror-priority Turn 2." in resp_md,
                self._diag(resp_md, "Mirror-priority Turn 2."),
            )
            self.assertNotEqual(latest["part_sources"]["response"], "chat_json")

            anchored = ext.extractTurn("@chat:9d966e79#Turn1")
            self.assertEqual(anchored["turn_index"], 1)
            self.assertEqual(
                anchored["response_markdown"].strip(), "Turn 1 mirror response."
            )

            fb = ext.extractTurn("jsononly")
            self.assertEqual(fb["account"], "alpha")
            self.assertEqual(fb["part_sources"]["response"], "chat_json")
            fb_md = fb["response_markdown"]
            self.assertTrue(
                "Fallback code:" in fb_md, self._diag(fb_md, "Fallback code:")
            )

    def test_resolveChat(self) -> None:
        """Resolve >=6-hex suffix, /u/N/app/ scope, and PAUSED sprint_id."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedChats(paths)
            sp_dir = paths.projects_root / "tasks" / "data" / "sprints"
            sp_dir.mkdir(parents=True, exist_ok=True)
            (sp_dir / "BRIDGE-HARDEN.json").write_text(
                json.dumps(
                    {
                        "sprint_id": "BRIDGE-HARDEN",
                        "status": "PAUSED",
                        "chat_scope": "/u/0/app/9d966e791258f272",
                    }
                ),
                encoding="utf-8",
            )
            ext = quota.TurnExtractor(paths=paths)
            self.assertEqual(
                ext.resolveChat("1258f272"), ("beta", "9d966e791258f272")
            )
            by_sfx = ext.extractTurn("/u/1/app/1258f272#Turn1")
            self.assertEqual(by_sfx["chat_id"], "9d966e791258f272")
            self.assertEqual(by_sfx["turn_index"], 1)
            by_sid = ext.extractTurn("BRIDGE-HARDEN#Turn2")
            self.assertEqual(by_sid["chat_id"], "9d966e791258f272")
            self.assertEqual(by_sid["turn_index"], 2)

    def test_formatOutput(self) -> None:
        """Verify --prompt, --thinking, --all-parts, and --fence rendering."""
        te = quota.TurnExtractor
        sample = {
            "chat_id": "9d966e791258f272",
            "turn_index": 2,
            "prompt_markdown": "Prompt body\n",
            "thinking_markdown": "Thought body\n",
            "response_markdown": "Response body\n",
        }
        self.assertEqual(te.formatOutput(sample), "Response body")
        self.assertEqual(
            te.formatOutput(sample, include_prompt=True), "Prompt body"
        )
        self.assertEqual(
            te.formatOutput(sample, include_thinking=True), "Thought body"
        )
        combo = te.formatOutput(sample, all_parts=True, fence=True)
        self.assertTrue(combo.startswith(chr(96) * 4 + "markdown\n"))
        for req in (
            "## Turn 2 Prompt (9d966e79)",
            "## Turn 2 Thinking (9d966e79)",
            "## Turn 2 Response (9d966e79)",
        ):
            self.assertTrue(req in combo, self._diag(combo, req))

    def test_configureParser(self) -> None:
        """Register zero-backtick turn subcommand on ArgumentParser."""
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="subcommand")
        quota.TurnExtractor.configureParser(sub)
        self.assertTrue("\x60" not in parser.format_help())

    def test_runCli(self) -> None:
        """Verify runCli stdout fencing, -o receipt via alias, and errors."""
        te = quota.TurnExtractor
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedChats(paths)
            parser = argparse.ArgumentParser()
            te.configureParser(parser.add_subparsers(dest="subcommand"))

            args_stdout = parser.parse_args(["turn", "1258f272", "last", "--fence"])
            out_buf = io.StringIO()
            with contextlib.redirect_stdout(out_buf):
                rc = te.runCli(paths, args_stdout)
            self.assertEqual(rc, 0)
            self.assertTrue(
                out_buf.getvalue().startswith(chr(96) * 6 + "markdown\n")
            )

            dest = paths.dataDir() / "bundles" / "turn_out.md"
            args_file = parser.parse_args(
                ["turn", "jsononly", "1", "--prompt", "-o", str(dest)]
            )
            file_buf = io.StringIO()
            with contextlib.redirect_stdout(file_buf):
                rc_f = te.run_cli(paths, args_file)
            self.assertEqual(rc_f, 0)
            self.assertTrue(dest.is_file())
            saved = dest.read_text("utf-8")
            self.assertTrue(
                "[MED]\nJSON fallback prompt" in saved,
                self._diag(saved, "[MED]\nJSON fallback prompt"),
            )
            f_out = file_buf.getvalue()
            self.assertTrue(
                "  Output: qs/data/bundles/turn_out.md" in f_out,
                self._diag(f_out, "  Output: qs/data/bundles/turn_out.md"),
            )

            args_bad = parser.parse_args(["turn", "missing_id"])
            err_buf = io.StringIO()
            with contextlib.redirect_stderr(err_buf):
                rc_err = te.runCli(paths, args_bad)
            self.assertEqual(rc_err, 1)
            self.assertTrue("Error:" in err_buf.getvalue())

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify TurnExtractor honors <=650L class and <=65L method caps."""
        te = quota.TurnExtractor
        src = Path(inspect.getsourcefile(te) or "").read_text(encoding="utf-8")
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
