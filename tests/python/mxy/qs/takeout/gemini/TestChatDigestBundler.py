#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.ChatDigestBundler and qs_takeout CLI flags."""

import ast
import importlib.util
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

from mxy import qs  # noqa: E402  # WorkspacePaths
from mxy.core import workspace  # noqa: E402  # GeminiTokenCounter
from mxy.qs import takeout  # noqa: E402  # Attachment
from mxy.qs.takeout import gemini  # noqa: E402  # Chat, ChatDigestBundler, Prompt
from mxy.qs.takeout.gemini import digest, model, store  # noqa: E402  # DigestBundler, Response, Turn, IntermediaryStore


class TestChatDigestBundler(unittest.TestCase):
    """Verify MODE_PROSE, thoughts toggle, turn files, and AST OO bounds."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[:120]!r})"

    @staticmethod
    def _build_sample_chat() -> Any:
        """Build a 6-turn Chat fixture with attachments and thinking traces."""
        turns = []
        for idx in range(1, 7):
            att = [
                takeout.Attachment(
                    href=f"workspace_bundle_{idx}.txt",
                    logical_name=f"workspace_bundle_{idx}.txt",
                    size_bytes=512 * 1024,
                )
            ]
            turns.append(
                model.Turn(
                    chat_id="compacted_850k",
                    timestamp_iso=f"2026-11-27T0{idx}:00:00Z",
                    timestamp_utc=f"2026-11-27T0{idx}:00:00Z",
                    timestamp_epoch=1795740000.0 + idx * 60,
                    date_ymd="2026-11-27",
                    prompt=gemini.Prompt(
                        f"[HIGH]\nPrompt body for turn {idx} " + ("P" * 180),
                        attachments=att,
                    ),
                    response=model.Response(
                        f"Response body for turn {idx}\n" + ("R" * 400)
                    ),
                    turn_index=idx,
                    thinking_markdown=f"- Thought bullet for turn {idx}",
                    thought_duration_sec=5.0 + idx,
                    capture_source="gemx_harvest",
                )
            )
        return gemini.Chat(
            chat_id="compacted_850k",
            account="wade",
            turns=turns,
            capture_source="gemx_harvest",
        )

    @classmethod
    def _seedStore(cls, root: Path) -> Any:
        """Seed isolated workspace and Tier-2 store with sample 6-turn chat."""
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True)
        paths = qs.WorkspacePaths(projects_root=root, environ={})
        istore = store.IntermediaryStore(paths, "wade")
        istore.upsertChats([cls._build_sample_chat()])
        return istore

    def test_bundleFromStore_thoughts(self) -> None:
        """Verify shim parity, turns_spec filtering, attachments, and thoughts."""
        self.assertTrue(
            issubclass(gemini.ChatDigestBundler, digest.DigestBundler)
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = (Path(tmp).resolve() / "projects").resolve()
            istore = self._seedStore(root)

            meta_filtered = gemini.ChatDigestBundler.bundle_from_store(
                store=istore,
                mode="full",
                chat_ids=["compacted_850k"],
                turns_spec="2-4",
                include_thoughts=True,
            )
            self.assertEqual(meta_filtered["turn_count"], 3)
            doc_text = meta_filtered["output_paths"][0].read_text(
                encoding="utf-8"
            )
            for needle in (
                "### Turn #2",
                "### Turn #4",
                "**Thinking (Gemini \u2014 7.0s):**",
                "- **Turn Files:** workspace_bundle_2.txt (512.0 KB)",
            ):
                self.assertTrue(
                    needle in doc_text, self._diag(doc_text, needle)
                )
            for bad in (
                "### Turn #1",
                "### Turn #5",
                "\x60workspace_bundle_2.txt\x60",
            ):
                self.assertTrue(
                    bad not in doc_text, self._diag(doc_text, bad, want=False)
                )

            meta_no_th = gemini.ChatDigestBundler.bundle_from_store(
                store=istore,
                mode="full",
                chat_ids=["compacted_850k"],
                turns_spec="2",
                include_thoughts=False,
            )
            no_th_txt = meta_no_th["output_paths"][0].read_text(
                encoding="utf-8"
            )
            self.assertTrue(
                "**Thinking (Gemini" not in no_th_txt,
                self._diag(no_th_txt, "**Thinking (Gemini", want=False),
            )

    def test_bundleFromStore_splits(self) -> None:
        """Split full digest across >=3 token-bounded parts without turn loss."""
        with tempfile.TemporaryDirectory() as tmp:
            root = (Path(tmp).resolve() / "projects").resolve()
            istore = self._seedStore(root)
            out_explicit = root / "qs" / "data" / "bundles" / "split_test.md"
            meta_split = gemini.ChatDigestBundler.bundle_from_store(
                store=istore,
                output_dir_or_file=out_explicit,
                mode="full",
                chat_ids=["compacted_850k"],
                max_tokens=650,
            )
            self.assertGreaterEqual(meta_split["part_count"], 3)
            combined = "\n".join(
                p.read_text(encoding="utf-8")
                for p in meta_split["output_paths"]
            )
            for idx in range(1, 7):
                for needle in (
                    f"### Turn #{idx}",
                    f"Response body for turn {idx}",
                ):
                    self.assertTrue(
                        needle in combined, self._diag(combined, needle)
                    )

    @staticmethod
    def _buildModeProseBlocks() -> str:
        """Build response Markdown with prose, tables, snippets, and Mode B."""
        fence3, fence5 = "\x60" * 3, "\x60" * 5
        prose_150 = [
            f"Detailed engineering derivation line {i}: "
            + ("X" * (290 if i == 145 else 40))
            for i in range(1, 151)
        ]
        md_table = [
            "| Zone | Footprint_m2 | Exhaust_ACH | Notes |",
            "| --- | ---: | ---: | --- |",
            "| Kiln Bay | 140 | 12.0 | Canopy hood |",
            "| Raw Silo | 60 | 8.0 | Baghouse filter |",
        ]
        short_snippet = [
            f"{fence3}python",
            *[f"step_{i} = {i} * 2" for i in range(1, 26)],
            fence3,
        ]
        mode_b_fenced = [
            f"{fence5}text",
            "[FILE:path/a.py]",
            *[f"def fn_{i}(): return {i}" for i in range(1, 210)],
            "[/FILE:path/a.py]",
            "[PATCH:path/b.py]",
            *[f"replace_line_{i} = True" for i in range(1, 206)],
            "[/PATCH:path/b.py]",
            "[TODO]",
            "- Validate pressure drop across baghouse manifold",
            "[/TODO]",
            fence5,
        ]
        probe_fenced = [f"{fence5}text", "[PROBE]", "cmd: ls -la", "[/PROBE]", fence5]
        top_blocks = [
            "[RFQ:hcip]", '{"vendor": "PyroKiln"}', "[/RFQ:hcip]",
            "[JSON]", '{"legacy": true}', "[/JSON]",
            "[REM]", "- Keep makeup air heat recovery modular", "[/REM]",
            "[ADD]", "- Bay 4 slab thickness set to 200 mm", "[/ADD]",
        ]
        long_code = [
            f"{fence3}python",
            *[f"matrix_row_{i} = [{i}, {i + 1}]" for i in range(1, 85)],
            fence3,
        ]
        return "\n\n".join(
            [
                "## Thermal & Airflow Derivation\n\n- Bullet alpha\n1. Numbered step one",
                "\n".join(prose_150),
                "\n".join(md_table),
                "\n".join(short_snippet),
                "\n".join(mode_b_fenced),
                "\n".join(probe_fenced),
                "\n".join(top_blocks),
                "\n".join(long_code),
            ]
        )

    @classmethod
    def _build_mode_prose_fixture_turn(cls) -> Any:
        """Build a Turn exercising 150L prose, tables, snippets, and Mode B."""
        fence3 = "\x60" * 3
        prompt_md = "\n".join(
            [
                "[HIGH]",
                "Keep all architectural notes verbatim.",
                "### [PROBE] Execution Results",
                f"{fence3}text",
                *[f"stdout_dump_line_{i}" for i in range(1, 45)],
                fence3,
                "## NOTES",
                "Human follow-up steering after probe dump must survive verbatim.",
            ]
        )
        att = [
            takeout.Attachment(
                href="site_layout.pdf",
                logical_name="site_layout.pdf",
                size_bytes=2048,
            )
        ]
        return model.Turn(
            chat_id="design_chat_1",
            timestamp_iso="2026-11-27T08:00:00Z",
            timestamp_utc="2026-11-27T08:00:00Z",
            timestamp_epoch=1795766400.0,
            date_ymd="2026-11-27",
            prompt=gemini.Prompt(prompt_md, attachments=att),
            response=model.Response(cls._buildModeProseBlocks()),
            turn_index=1,
            thinking_markdown="- Internal reasoning trace",
            thought_duration_sec=8.4,
            capture_source="gemx_harvest",
        )

    def test_renderDigestParts_prose(self) -> None:
        """Verify MODE_PROSE keeps prose/tables/snippets and 1-line stubs."""
        turn = self._build_mode_prose_fixture_turn()
        chat = gemini.Chat(
            chat_id="design_chat_1",
            account="wade",
            turns=[turn],
            capture_source="gemx_harvest",
        )
        parts, meta = gemini.ChatDigestBundler.render_digest_parts(
            [(chat, [turn])],
            account="wade",
            mode=gemini.ChatDigestBundler.MODE_PROSE,
            collapse_probe_results=True,
            include_thoughts=False,
        )
        self.assertEqual(meta["mode"], "prose")
        self.assertFalse(meta["include_thoughts"])
        doc = parts[0]

        for needle in (
            "# GEMINI COLLABORATION DIGEST \u2014 \x60PROSE\x60",
            "- **Turn Files:** site_layout.pdf (2.0 KB)",
            "Human follow-up steering after probe dump must survive verbatim.",
            "Detailed engineering derivation line 145: " + ("X" * 290),
            "| Kiln Bay | 140 | 12.0 | Canopy hood |",
            "step_25 = 25 * 2",
            "- Validate pressure drop across baghouse manifold",
            "- Keep makeup air heat recovery modular",
            "- Bay 4 slab thickness set to 200 mm",
            "[OMITTED MODE B BLOCK: FILE path/a.py, PATCH path/b.py (418 lines,",
            "[OMITTED MODE B BLOCK: PROBE (3 lines,",
            "[OMITTED MODE B BLOCK: RFQ hcip (3 lines,",
            "[OMITTED MODE B BLOCK: JSON (3 lines,",
            "[OMITTED CODE BLOCK: python (84 lines,",
        ):
            self.assertTrue(needle in doc, self._diag(doc, needle))
        for bad in (
            "\x60site_layout.pdf\x60",
            "\x60path/a.py\x60",
            "stdout_dump_line_20",
            "**Thinking (Gemini",
            "Table Elided",
            "def fn_100():",
            "replace_line_50",
            "cmd: ls -la",
            "PyroKiln",
            "matrix_row_40",
        ):
            self.assertTrue(bad not in doc, self._diag(doc, bad, want=False))
        for ln in doc.splitlines():
            if ln.startswith("[OMITTED "):
                self.assertTrue("\x60" not in ln, ln)

    def test_estimateTokens(self) -> None:
        """Confirm ChatDigestBundler.estimate_tokens uses GeminiTokenCounter."""
        self.assertEqual(gemini.ChatDigestBundler.estimate_tokens(""), 0)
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
                self.assertEqual(
                    gemini.ChatDigestBundler.estimate_tokens(
                        "one two three four five"
                    ),
                    5,
                )

    def test_collapseReadMd(self) -> None:
        """Collapse multi-file READ dumps and stop before PROBE receipts."""
        fence4 = "\x60" * 4
        fence3 = "\x60" * 3
        prompt_with_read = "\n".join(
            [
                "[HIGH]",
                "Lead-in note from Wade Holst.",
                "",
                "### [READ] Workspace File Results (2 requested)",
                "",
                "#### qs/lib/python/mxy/qs/WorkspacePaths.py (214 lines, 8,934 bytes, sha256:c157d1)",
                f"{fence4}text",
                "class WorkspacePaths:",
                f"{fence3}python",
                "nested_fence_line = 42",
                fence3,
                fence4,
                "",
                "#### config/SPRINTS_BACKLOG.md (1337 lines, 88,272 bytes, sha256:b103e0)",
                f"{fence4}text",
                "# Backlog dump line 1",
                fence4,
                "",
                "> *[Automated [PROBE] Execution Output Collapsed: 4 lines, 77 B \u2014 human steering preserved]*",
                "",
                "Now emit the complete payload and answer whether BOM 6.4A stays 215,000 USD.",
            ]
        )
        collapsed = gemini.ChatDigestBundler.collapse_read_markdown(
            prompt_with_read
        )
        for needle in (
            "Lead-in note from Wade Holst.",
            "Automated [READ] Workspace File Dump Collapsed: 2 file(s),",
            "Automated [PROBE] Execution Output Collapsed: 4 lines,",
            "Now emit the complete payload and answer whether BOM 6.4A stays 215,000 USD.",
        ):
            self.assertTrue(
                needle in collapsed, self._diag(collapsed, needle)
            )
        for bad in ("nested_fence_line = 42", "# Backlog dump line 1", "\x60"):
            self.assertTrue(
                bad not in collapsed, self._diag(collapsed, bad, want=False)
            )

    def test_flow_cli_prose(self) -> None:
        """Verify qs_takeout.py --mode prose and --no-include-thoughts flags."""
        cli_path = PROJECT_ROOT / "bin" / "qs_takeout.py"
        spec = importlib.util.spec_from_file_location(
            "qs_takeout_cli", cli_path
        )
        self.assertIsNotNone(spec)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        parser = mod.build_parser()
        b_args = parser.parse_args(
            ["bundle", "--mode", "prose", "--no-include-thoughts"]
        )
        self.assertEqual(b_args.mode, "prose")
        self.assertFalse(b_args.include_thoughts)

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify DigestBundler honors <=650L class and <=90L method caps."""
        src_path = Path(inspect.getsourcefile(digest.DigestBundler) or "")
        tree = ast.parse(src_path.read_text(encoding="utf-8"))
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
                    node.end_lineno - node.lineno + 1, 90, node.name
                )
                if not node.name.startswith("_"):
                    pub_methods += 1
        self.assertLessEqual(pub_methods, 16)


if __name__ == "__main__":
    unittest.main()
