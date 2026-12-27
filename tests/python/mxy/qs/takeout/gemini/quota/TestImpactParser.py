#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.quota.ImpactParser."""

import ast
import inspect
from pathlib import Path
import sys
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[7]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs.takeout.gemini import quota  # noqa: E402  # ImpactParser


class TestImpactParser(unittest.TestCase):
    """Verify Mode-B block extraction, Python/JS symbol scans, and hunk tallying."""

    def test_normRelPath(self) -> None:
        """Normalize workspace-relative POSIX path separators and leading dot."""
        self.assertEqual(
            quota.ImpactParser.normRelPath("./qs\\lib/A.py"), "qs/lib/A.py"
        )

    def test_isClassSymbol(self) -> None:
        """Distinguish PascalCase class symbols from methods and functions."""
        ip = quota.ImpactParser
        self.assertTrue(ip.isClassSymbol("Alpha"))
        self.assertFalse(ip.isClassSymbol("Alpha.run"))
        self.assertFalse(ip.isClassSymbol("helper_fn"))

    def test_extractBlocks(self) -> None:
        """Coalesce FILE PART=k/N chunks and skip unclosed streaming blocks."""
        md = (
            "[FILE:./qs/lib/M.py PART=2/2]\n    return 9\n[/FILE:qs/lib/M.py]\n"
            "[FILE:qs/lib/M.py PART=1/2]\ndef nine():\n[/FILE:qs/lib/M.py]\n"
            "[PATCH:qs/lib/P.py]\n@@ delete P.old\n[/PATCH:qs/lib/P.py]\n"
            "[FILE:qs/lib/Open.py]\nx = 1\n"
        )
        blocks = quota.ImpactParser.extractBlocks(md)
        self.assertEqual(len(blocks), 2)
        self.assertEqual(blocks[0]["channel"], "PATCH")
        self.assertEqual(blocks[1]["body"], "def nine():\n    return 9")

    def test_parseSymbols(self) -> None:
        """Parse Python AST and JS classes while skipping Markdown docs."""
        ip = quota.ImpactParser
        py_syms = ip.parseSymbols(
            "qs/lib/Demo.py",
            "class Demo:\n    async def fetch(self):\n        return 1\n",
        )
        self.assertEqual(set(py_syms.keys()), {"Demo", "Demo.fetch"})

        js_syms = ip.parseSymbols(
            "chatx/lib/Card.js",
            "/* header\n comment */\nclass Card {\n  mount() {\n    return true;\n  }\n}\n",
        )
        self.assertEqual(set(js_syms.keys()), {"Card", "Card.mount"})
        self.assertEqual(ip.parseSymbols("qs/docs/README.md", "# Title\n"), {})

    def test_parsePatchUnits(self) -> None:
        """Split Mode-B PATCH hunks into symbol-attributed unit dicts."""
        units = quota.ImpactParser.parsePatchUnits(
            "qs/lib/Demo.py",
            "@@ insert_before Demo.fetch\n    def prep(self):\n        return 0\n"
            "@@ delete Demo.legacy\n",
        )
        self.assertEqual(units[0]["symbol"], "Demo.prep")
        self.assertEqual(units[1]["op"], "delete")
        self.assertEqual(units[1]["lines"], 0)

    def test_extractLedgerSets(self) -> None:
        """Extract normalized created_files and external_writes from ledger."""
        created, writes, has_meta = quota.ImpactParser.extractLedgerSets(
            {
                "batches": [
                    {
                        "created_files": ["./qs/lib/New.py"],
                        "external_writes": [{"rel_path": "qs/lib/Old.py"}],
                    }
                ]
            }
        )
        self.assertTrue(has_meta)
        self.assertEqual(created, {"qs/lib/New.py"})
        self.assertEqual(writes, {"qs/lib/Old.py"})

    def test_tallyImpact(self) -> None:
        """Reconcile created vs patched files, repair churn, and net symbols."""
        ip = quota.ImpactParser
        state = {
            "first_chan": {},
            "file_gross": {},
            "file_base": {},
            "patch_units": {},
            "seen_units": set(),
            "churn_units": set(),
            "sym_ops": {},
        }
        b_file = {
            "channel": "FILE",
            "rel_path": "qs/lib/New.py",
            "line_count": 3,
            "body": "class New:\n    def go(self):\n        return 1",
        }
        c1 = ip.applyFileBlock("qs/lib/New.py", b_file, False, state)
        c2 = ip.applyFileBlock("qs/lib/New.py", b_file, True, state)
        self.assertEqual(c1, 0)
        self.assertGreater(c2, 0)

        b_patch = {
            "channel": "PATCH",
            "rel_path": "qs/lib/Old.py",
            "line_count": 3,
            "body": "@@ replace Old.run\n    def run(self):\n        return 2",
        }
        g_p, c_p = ip.applyPatchBlock("qs/lib/Old.py", b_patch, False, state)
        self.assertEqual((g_p, c_p), (2, 0))
        tally = ip.tallyImpact(
            state, {"qs/lib/New.py"}, {"qs/lib/Old.py"}, True
        )
        self.assertEqual(tally["files_created"], 1)
        self.assertEqual(tally["files_patched"], 1)
        self.assertEqual(tally["classes_added"], 1)
        self.assertEqual(tally["methods_added"], 1)
        self.assertEqual(tally["methods_modified"], 1)

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify ImpactParser snake_case aliases and AST granularity limits."""
        ip = quota.ImpactParser
        for alias in (
            "norm_rel_path",
            "is_class_symbol",
            "extract_blocks",
            "parse_symbols",
            "parse_patch_units",
            "extract_ledger_sets",
            "apply_file_block",
            "apply_patch_block",
            "tally_impact",
        ):
            self.assertTrue(callable(getattr(ip, alias)), alias)
        src = Path(inspect.getsourcefile(ip) or "").read_text(encoding="utf-8")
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
