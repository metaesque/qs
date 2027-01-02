#!/usr/bin/env python3
"""Unit tests for mxy.qs.cli.HelpFormatter."""

import importlib
from pathlib import Path
import sys
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import cli  # noqa: E402  # HelpFormatter


class TestHelpFormatter(unittest.TestCase):
    """Verify dnd-style col-28 help layout, zero tree glyphs, and aliases."""

    def test_categories(self) -> None:
        """Expose all 7 canonical mqs categories in deterministic order."""
        self.assertEqual(
            cli.HelpFormatter.categories(),
            ("get", "stream", "daily", "chat", "memory", "quota", "maint"),
        )

    def test_resolveCat(self) -> None:
        """Resolve full category names and 2-char pipe aliases."""
        fmt = cli.HelpFormatter
        for alias, expected in (
            ("gt", "get"),
            ("st", "stream"),
            ("dl", "daily"),
            ("ch", "chat"),
            ("mm", "memory"),
            ("qt", "quota"),
            ("mt", "maint"),
            ("CHAT", "chat"),
        ):
            self.assertEqual(fmt.resolveCat(alias), expected, alias)
        self.assertIsNone(fmt.resolveCat("unknown"))

    def test_resolveVerb(self) -> None:
        """Resolve verb names and short aliases inside each category."""
        fmt = cli.HelpFormatter
        self.assertEqual(fmt.resolveVerb("get", "ac"), "accounts")
        self.assertEqual(fmt.resolveVerb("gt", "rq"), "request")
        self.assertEqual(fmt.resolveVerb("chat", "hw"), "hcip-waves")
        self.assertEqual(fmt.resolveVerb("ch", "eh"), "export-hcip")
        self.assertEqual(fmt.resolveVerb("ch", "cl"), "classify")
        self.assertEqual(fmt.resolveVerb("st", "ls"), "list")
        self.assertEqual(fmt.resolveVerb("mt", "ap"), "audit-privacy")
        self.assertEqual(fmt.resolveVerb("qt", "cb"), "calibrate")
        self.assertEqual(fmt.resolveVerb("mm", "sw"), "story-weaver")
        self.assertIsNone(fmt.resolveVerb("chat", "bogus"))
        self.assertIsNone(fmt.resolveVerb("bogus", "ls"))

    def test_defaultExecPath(self) -> None:
        """Anchor default executable path under qs/bin without consulting CWD."""
        exe = Path(cli.HelpFormatter.defaultExecPath())
        self.assertIn(exe.name, ("mqs", "qs.py"))
        self.assertEqual(exe.parent.name, "bin")

    def test_renderHelpsh(self) -> None:
        """Render canonical dnd layout aligned at col 28 with zero tree glyphs."""
        exe = "/opt/metaxy/qs/bin/mqs"
        out = cli.HelpFormatter.renderHelpsh(exec_path=exe)
        lines = out.splitlines()
        self.assertEqual(
            lines[0],
            f"{exe} The CLI for Metaxy Quantified Self & Digital Twin.",
        )
        self.assertTrue(lines[1].startswith("  shell|sh "))
        self.assertEqual(lines[1].index("Start an interactive shell"), 28)

        for cat_tok in (
            "  get|gt ",
            "  stream|st ",
            "  daily|dl ",
            "  chat|ch ",
            "  memory|mm ",
            "  quota|qt ",
            "  maint|mt ",
            "    accounts|ac ",
            "    request|rq ",
            "    hcip-waves|hw ",
            "    export-hcip|eh ",
            "    classify|cl ",
        ):
            matched = [ln for ln in lines[1:] if ln.startswith(cat_tok)]
            self.assertEqual(len(matched), 1, f"Missing row {cat_tok!r}")
            row = matched[0]
            self.assertEqual(len(row) - len(row[28:]), 28, row)
            self.assertNotEqual(row[28], " ", row)

        for glyph in ("|--", "+--", "`--", "\u251c", "\u2514", "\u2502", "`"):
            self.assertFalse(glyph in out, f"Forbidden glyph {glyph!r} in help")

        for ln in lines[1:]:
            self.assertLessEqual(len(ln), 80, ln)

    def test_renderCatHelp(self) -> None:
        """Render <=80-col dnd-style help for a single category or alias."""
        txt = cli.HelpFormatter.renderCatHelp("ch")
        lines = txt.splitlines()
        self.assertTrue(lines[0].startswith("chat|ch "))
        self.assertEqual(lines[0].index("Inspect"), 28)
        self.assertTrue(any(ln.startswith("  hcip-waves|hw ") for ln in lines[1:]))
        for ln in lines:
            self.assertLessEqual(len(ln), 80, ln)
        self.assertEqual(
            cli.HelpFormatter.renderCatHelp("nope"),
            "Unknown category: nope\n",
        )

    def test_inspectHelp(self) -> None:
        """Classify top-level and category help requests while skipping subcommands."""
        ins = cli.HelpFormatter.inspectHelp
        self.assertEqual(ins([]), ("top", ""))
        self.assertEqual(ins(["--help"]), ("top", ""))
        self.assertEqual(ins(["-h"]), ("top", ""))
        self.assertEqual(ins(["helpsh"]), ("top", ""))
        self.assertEqual(ins(["--projects-root", "/tmp/p", "helpsh"]), ("top", ""))
        self.assertEqual(ins(["help", "ch"]), ("category", "chat"))
        self.assertEqual(ins(["ch", "--help"]), ("category", "chat"))
        self.assertEqual(ins(["mt"]), ("category", "maint"))
        self.assertEqual(ins(["st"]), ("category", "stream"))
        self.assertIsNone(ins(["daily"]))
        self.assertIsNone(ins(["ch", "hw", "--help"]))
        self.assertIsNone(ins(["ch", "ls"]))

    def test_expandArgv(self) -> None:
        """Expand category and verb pipe aliases without altering legacy calls."""
        exp = cli.HelpFormatter.expandArgv
        self.assertEqual(
            exp(["ch", "hw", "--status"]),
            ["chat", "hcip-waves", "--status"],
        )
        self.assertEqual(
            exp(["--projects-root", "/tmp/p", "st", "ls", "--json"]),
            ["--projects-root", "/tmp/p", "stream", "list", "--json"],
        )
        self.assertEqual(exp(["gt", "gd", "gmail"]), ["get", "gmail"])
        self.assertEqual(exp(["gt", "ct", "--tier", "A"]), ["get", "catalog", "--tier", "A"])
        self.assertEqual(exp(["gt", "ac", "--json"]), ["get", "accounts", "--json"])
        self.assertEqual(
            exp(["gt", "rq", "-a", "wade@holst.ca", "-s", "A"]),
            ["get", "request", "-a", "wade@holst.ca", "-s", "A"],
        )
        self.assertEqual(exp(["dl", "bd", "--json"]), ["daily", "--json"])
        self.assertEqual(exp(["dl", "al"]), ["daily", "--max-tier", "all"])
        self.assertEqual(exp(["mm", "sw"]), ["memory", "story-weaver"])
        self.assertEqual(exp(["qt", "st", "--days", "7"]), ["quota", "status", "--days", "7"])
        self.assertEqual(exp(["memory", "--add", "note"]), ["memory", "--add", "note"])
        self.assertEqual(exp(["list", "--sources"]), ["list", "--sources"])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps HelpFormatter cleanly."""
        importlib.import_module("mxy.qs.cli.HelpFormatter")
        self.assertTrue(isinstance(cli.HelpFormatter, type))


if __name__ == "__main__":
    unittest.main()
