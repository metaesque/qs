#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.digest.ProseStubber."""

import ast
import inspect
from pathlib import Path
import sys
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs.takeout.gemini import digest, model  # noqa: E402  # ProseStubber, Response


class TestProseStubber(unittest.TestCase):
    """Verify byte formatting, READ/PROBE collapsing, compression, and stubs."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[:120]!r})"

    def test_formatBytes(self) -> None:
        """Verify B, KB, and MB byte formatting and snake_case alias."""
        ps = digest.ProseStubber
        self.assertEqual(ps.formatBytes(512), "512 B")
        self.assertEqual(ps.format_compact_bytes(2048), "2.0 KB")
        self.assertEqual(ps.formatBytes(3 * 1024 * 1024), "3.00 MB")

    def test_collapseProbeMd(self) -> None:
        """Collapse pasted PROBE and READ dumps while preserving human notes."""
        ps = digest.ProseStubber
        f4 = "\x60" * 4
        f3 = "\x60" * 3
        raw_prompt = "\n".join(
            [
                "[HIGH]",
                "Lead-in note from Wade Holst.",
                "",
                "### [READ] Workspace File Results (2 requested)",
                "#### qs/lib/python/mxy/qs/Paths.py (352 lines, 14,017 bytes)",
                f"{f4}text",
                "class Paths:",
                f"{f3}python",
                "nested_code = 42",
                f3,
                f4,
                "#### qs/Makefile (128 lines, 6,398 bytes)",
                f"{f4}text",
                "PROJECT_DESC := Quantified Self",
                f4,
                "",
                "### [PROBE] Execution Results",
                f"{f3}text",
                "probe_stdout_line_1",
                "probe_stdout_line_2",
                f3,
                "## NOTES",
                "Human follow-up steering after probe dump stays intact.",
            ]
        )
        after_probe = ps.collapseProbeMd(raw_prompt)
        collapsed = ps.collapseReadMd(after_probe)

        for needle in (
            "Lead-in note from Wade Holst.",
            "Automated [READ] Workspace File Dump Collapsed: 2 file(s),",
            "Automated [PROBE] Execution Output Collapsed:",
            "Human follow-up steering after probe dump stays intact.",
        ):
            self.assertTrue(needle in collapsed, self._diag(collapsed, needle))
        for bad in ("nested_code = 42", "probe_stdout_line_1"):
            self.assertTrue(
                bad not in collapsed, self._diag(collapsed, bad, want=False)
            )
        self.assertEqual(ps.collapseProbeMd("Plain prompt."), "Plain prompt.")
        self.assertEqual(
            ps.collapse_read_markdown("Plain prompt."), "Plain prompt."
        )

    def test_compressRespMd(self) -> None:
        """Distill responses into headings, bounded prose, and 1-line receipts."""
        ps = digest.ProseStubber
        f5 = "\x60" * 5
        f3 = "\x60" * 3
        long_bullet = "- Overlong bullet " + ("z" * 90)
        resp_md = "\n\n".join(
            [
                "## Section Heading",
                long_bullet,
                "\n".join(f"- Bullet item {i}" for i in range(2, 10)),
                "---",
                "\n".join(
                    [
                        "| ColA | ColB | ColC |",
                        "| --- | ---: | --- |",
                        "| r1 | 10 | ok |",
                        "| r2 | 20 | ok |",
                    ]
                ),
                f"{f5}text\n[FILE:qs/lib/A.py]\nx = 1\n[/FILE:qs/lib/A.py]\n{f5}",
                f"{f3}python\nval = 99\n{f3}",
                "Context Telemetry: Turn: #2 | Prompt Gear: [MED] | Context: ~120,000 / 1,048,576 tok (GREEN)",
            ]
        )
        comp = ps.compressRespMd(
            model.Response(resp_md), max_prose_lines=4, max_line_chars=40
        )
        for needle in (
            "## Section Heading",
            "- Overlong bullet zzzzzzzzzzzzzzzzzzz...",
            "- Bullet item 4",
            "5 additional prose lines elided",
            "Table Elided: 2 data rows x 3 cols (ColA | ColB | ColC)",
            "Channels: FILE | Files: qs/lib/A.py",
            "Code Block (python) Elided: 1 lines",
        ):
            self.assertTrue(needle in comp, self._diag(comp, needle))
        for bad in ("- Bullet item 7", "Context Telemetry:"):
            self.assertTrue(
                bad not in comp, self._diag(comp, bad, want=False)
            )

    def test_stubResponse(self) -> None:
        """Stub Mode B channels and >25L code blocks while keeping decisions."""
        ps = digest.ProseStubber
        self.assertEqual(ps.stubMd("   "), "")
        f6 = "\x60" * 6
        f3 = "\x60" * 3
        raw = "\n\n".join(
            [
                "Introductory engineering prose.",
                (
                    f"{f6}text\n"
                    "[READ]\nqs/docs/INTERFACE.md\n[/READ]\n"
                    '[SPRINT]\n{"sprint_id": "s1"}\n[/SPRINT]\n'
                    '[SPRINT_UPDATE]\n{"op": "append"}\n[/SPRINT_UPDATE]\n'
                    '[ATTACH]\n{"files": ["AGENTS.md"]}\n[/ATTACH]\n'
                    "[APPEND:qs/docs/NOTES.md]\n+ line\n[/APPEND:qs/docs/NOTES.md]\n"
                    "[TODO]\n- Retain decision checklist\n[/TODO]\n"
                    f"{f6}"
                ),
                f"{f3}text\n[REM]\n- Decision-only fence survives\n[/REM]\n{f3}",
                "[FILE:demo/mod.py PART=1/2]\nx = 1\n[/FILE:demo/mod.py]",
                f"{f3}bash\n"
                + "\n".join(f"echo {i}" for i in range(1, 10))
                + f"\n{f3}",
                f"{f3}sql\n"
                + "\n".join(f"SELECT {i};" for i in range(1, 30))
                + f"\n{f3}",
            ]
        )
        out = ps.stubResponse(model.Response(raw))
        for needle in (
            "Introductory engineering prose.",
            "[OMITTED MODE B BLOCK: READ, SPRINT, SPRINT_UPDATE, ATTACH, APPEND qs/docs/NOTES.md (15 lines,",
            "[OMITTED MODE B BLOCK: FILE demo/mod.py PART=1/2 (3 lines,",
            "- Retain decision checklist",
            "- Decision-only fence survives",
            "echo 9",
            "[OMITTED CODE BLOCK: sql (29 lines,",
        ):
            self.assertTrue(needle in out, self._diag(out, needle))
        self.assertTrue(
            "SELECT 15;" not in out, self._diag(out, "SELECT 15;", want=False)
        )
        for line in out.splitlines():
            if line.startswith("[OMITTED "):
                self.assertTrue("\x60" not in line, line)

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify ProseStubber honors AST class <=650L and method <=65L caps."""
        src = Path(inspect.getsourcefile(digest.ProseStubber) or "").read_text(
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
