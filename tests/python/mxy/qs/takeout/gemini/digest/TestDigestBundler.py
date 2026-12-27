#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.digest.DigestBundler."""

import ast
import inspect
from pathlib import Path
import sys
import tempfile
from typing import Any
from unittest import mock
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
from mxy.core import workspace  # noqa: E402  # GeminiTokenCounter
from mxy.qs import takeout  # noqa: E402  # Attachment
from mxy.qs.takeout import gemini  # noqa: E402  # ChatDigestBundler
from mxy.qs.takeout.gemini import digest, model, store  # noqa: E402  # DigestBundler, Chat, Prompt, Response, Turn, IntermediaryStore


class TestDigestBundler(unittest.TestCase):
    """Verify DigestBundler validation, selection, part splitting, and bounds."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[:120]!r})"

    @staticmethod
    def _buildChat() -> Any:
        """Build a 5-turn Chat fixture with attachments and thinking traces."""
        turns = []
        for idx in range(1, 6):
            att = takeout.Attachment(
                href=f"pack_{idx}.txt",
                logical_name=f"pack_{idx}.txt",
                size_bytes=512 * 1024,
            )
            turns.append(
                model.Turn(
                    chat_id="chat_dig_01",
                    timestamp_iso=f"2026-11-27T0{idx}:00:00Z",
                    timestamp_utc=f"2026-11-27T0{idx}:00:00Z",
                    timestamp_epoch=1795740000.0 + idx * 60,
                    date_ymd="2026-11-27",
                    prompt=model.Prompt(
                        f"[HIGH]\nPrompt body for turn {idx} " + ("P" * 140),
                        attachments=[att],
                    ),
                    response=model.Response(
                        f"Response body for turn {idx}\n" + ("R" * 300)
                    ),
                    turn_index=idx,
                    thinking_markdown=f"- Thought bullet for turn {idx}",
                    thought_duration_sec=4.0 + idx,
                    capture_source="gemx_harvest",
                )
            )
        return model.Chat(
            chat_id="chat_dig_01",
            account="wade",
            turns=turns,
            capture_source="gemx_harvest",
        )

    def test_validateMode(self) -> None:
        """Validate mode, YYYY-MM-DD bounds, turn filters, and shim subclass."""
        db = digest.DigestBundler
        self.assertTrue(issubclass(gemini.ChatDigestBundler, db))
        self.assertEqual(db.validateMode(" PROSE "), "prose")
        with self.assertRaises(ValueError):
            db.validateMode("bad_mode")

        self.assertIsNone(db.normYmdBound(" "))
        self.assertEqual(db.normYmdBound("20261209"), "2026-12-09")
        self.assertEqual(db.normalize_ymd_bound("2026-12-09"), "2026-12-09")
        with self.assertRaises(ValueError):
            db.normYmdBound("2026/12/09")

        self.assertEqual(
            db.parseTurnsFilter("1-3, 5, 8-"), [(1, 3), (5, 5), (8, None)]
        )
        for invalid in ("0", "5-2", "abc"):
            with self.assertRaises(ValueError):
                db.parseTurnsFilter(invalid)
        self.assertEqual(
            db.defaultFilename("prose", "HCIP v12!", "2026-11-01", "2026-11-30", 2, 4),
            "gemini_prose_hcip_v12_20261101_to_20261130_part02_of_04.md",
        )

    def test_estimateTokens(self) -> None:
        """Delegate estimateTokens to GeminiTokenCounter and format files."""
        db = digest.DigestBundler
        self.assertEqual(db.estimateTokens(""), 0)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            tok_file = root / "tok.json"
            tok_file.write_text('{"ok": true}', encoding="utf-8")

            class _StubTok:
                def encode(
                    self, txt: str, add_special_tokens: bool = False
                ) -> object:
                    return type(
                        "_E", (), {"ids": [w for w in txt.split() if w]}
                    )()

            stub = workspace.GeminiTokenCounter(
                projects_root=root,
                tokenizer_path=tok_file,
                tokenizer_loader=lambda _p: _StubTok(),
            )
            with mock.patch.object(
                workspace.GeminiTokenCounter, "get_default", return_value=stub
            ):
                self.assertEqual(db.estimateTokens("alpha beta gamma delta"), 4)

        chat = self._buildChat()
        line = db.formatTurnFiles(chat.turns[0])
        self.assertEqual(line, "- **Turn Files:** pack_1.txt (512.0 KB)")
        self.assertTrue("\x60" not in line, line)

    def test_selectChats(self) -> None:
        """Filter turns by span/query and render prose section with stubs."""
        db = digest.DigestBundler
        chat = self._buildChat()
        selected = db.selectChats(
            [chat],
            chat_ids=["chat_dig"],
            start_ymd="2026-11-27",
            end_ymd="2026-11-27",
            query_regex="pack_2",
            turns_spec="2-3",
        )
        self.assertEqual(len(selected), 1)
        self.assertEqual([t.turn_index for t in selected[0][1]], [2, 3])

        f5 = "\x60" * 5
        mode_b_turn = model.Turn(
            chat_id="chat_dig_01",
            timestamp_iso="2026-11-27T09:00:00Z",
            timestamp_utc="2026-11-27T09:00:00Z",
            timestamp_epoch=1795750000.0,
            date_ymd="2026-11-27",
            prompt=model.Prompt(
                "Lead note.\n### [PROBE] Execution Results\nout\n## NOTES\nKeep."
            ),
            response=model.Response(
                f"Verdict ok.\n\n{f5}text\n[FILE:qs/a.py]\nx=1\n[/FILE:qs/a.py]\n{f5}"
            ),
            turn_index=1,
            thinking_markdown="- Hidden trace",
        )
        sec = db.renderChatSection(
            chat,
            [mode_b_turn],
            ordinal=1,
            total_chats=1,
            mode=db.MODE_PROSE,
            collapse_probe_results=True,
            include_thoughts=False,
        )
        for needle in (
            "Lead note.",
            "Keep.",
            "Verdict ok.",
            "[OMITTED MODE B BLOCK: FILE qs/a.py",
        ):
            self.assertTrue(needle in sec, self._diag(sec, needle))
        self.assertTrue(
            "Hidden trace" not in sec, self._diag(sec, "Hidden trace", False)
        )

    def test_bundleFromStore(self) -> None:
        """Split multi-turn chats on whole-turn boundaries and write to disk."""
        db = digest.DigestBundler
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
            paths = qs.Paths(projectsRoot=root, environ={})
            istore = store.IntermediaryStore(paths, "wade")
            istore.upsertChats([self._buildChat()])

            meta_one = db.bundleFromStore(
                store=istore,
                mode="full",
                chat_ids=["chat_dig_01"],
                turns_spec="2-4",
                include_thoughts=True,
            )
            self.assertEqual(meta_one["turn_count"], 3)
            doc_one = meta_one["output_paths"][0].read_text(encoding="utf-8")
            self.assertTrue("### Turn #2" in doc_one, self._diag(doc_one, "T2"))
            self.assertTrue(
                "**Thinking (Gemini" in doc_one, self._diag(doc_one, "Thinking")
            )

            out_explicit = paths.bundlesDir() / "split_out.md"
            meta_split = db.bundleFromStore(
                store=istore,
                output_dir_or_file=out_explicit,
                mode="full",
                chat_ids=["chat_dig_01"],
                max_tokens=520,
            )
            self.assertGreaterEqual(meta_split["part_count"], 2)
            combined = "\n".join(
                p.read_text(encoding="utf-8") for p in meta_split["output_paths"]
            )
            for idx in range(1, 6):
                self.assertTrue(
                    f"### Turn #{idx}" in combined,
                    self._diag(combined, f"Turn #{idx}"),
                )

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify DigestBundler honors AST class <=650L and method <=65L caps."""
        src = Path(
            inspect.getsourcefile(digest.DigestBundler) or ""
        ).read_text(encoding="utf-8")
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
        self.assertLessEqual(pub_methods, 16)


if __name__ == "__main__":
    unittest.main()
