#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.quota.WorkImpactScorer."""

import ast
import inspect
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
from mxy.qs.takeout.gemini import catalog, digest, model, quota, store  # noqa: E402


class TestWorkImpactScorer(unittest.TestCase):
    """Verify AST/Mode-B symbol extraction, self-churn ratio, and <=80-col output."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[ : 120]!r})"

    @staticmethod
    def _makeTurn(
        cid: str,
        idx: int,
        p_md: str,
        r_md: str,
        p_tok: int = 10_000,
        r_tok: int = 800,
        epoch: float = 1797200000.0,
    ) -> Any:
        """Build a deterministic Turn with explicit token counts and epoch."""
        return model.Turn(
            chat_id=cid,
            timestamp_iso="2026-12-15T10:00:00Z",
            timestamp_utc="2026-12-15T10:00:00Z",
            timestamp_epoch=epoch + idx * 60.0,
            date_ymd="2026-12-15",
            prompt=model.Prompt(p_md, token_count=p_tok, token_count_source="rust_tokenizer"),
            response=model.Response(r_md, token_count=r_tok, token_count_source="rust_tokenizer"),
            turn_index=idx,
            model_slug="gemini-4-neon",
            prompt_tokens=p_tok,
            response_tokens=r_tok,
            total_tokens=p_tok + r_tok,
            token_count_source="rust_tokenizer",
        )

    @classmethod
    def _seedImpactWorkspace(cls, root: Path) -> Any:
        """Seed one sprint with repair self-churn and one zero-symbol doc sprint."""
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        sp_dir = root / "tasks" / "data" / "sprints"
        sp_dir.mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, environ={})
        istore = store.IntermediaryStore(paths, "wade")
        f5 = "\x60" * 5
        manifest = json.dumps({
            "sprint_id": "WI-1",
            "batches": [
                {"id": "B1", "title": "Core", "expected_files": ["qs/lib/Foo.py", "qs/lib/Bar.js"]},
                {"id": "B2", "title": "Wire", "expected_files": ["qs/lib/Existing.py"]},
            ],
        })
        py_v1 = (
            "class Foo:\n" "    \"\"\"Foo service.\"\"\"\n\n" "    def run(self) -> int:\n"
            "        \"\"\"Run v1.\"\"\"\n" "        return 1\n"
        )
        js_v1 = (
            "export class Bar {\n"
            "  compute(x) {\n"
            "    return x + 1;\n"
            "  }\n"
            "}\n"
        )
        patch_fix = (
            "@@ replace Foo.run\n"
            "    def run(self) -> int:\n"
            "        \"\"\"Run fixed.\"\"\"\n"
            "        return 2\n"
        )
        patch_ext = (
            "@@ replace Existing.load\n"
            "    def load(self) -> bool:\n"
            "        \"\"\"Load updated.\"\"\"\n"
            "        return True\n\n"
            "@@ insert_after Existing.load\n"
            "    def refresh(self) -> int:\n"
            "        \"\"\"Added sibling method.\"\"\"\n"
            "        return 7\n"
        )
        c_code = model.Chat(
            chat_id="impact11aaaa0001",
            account="wade",
            title="Sprint WI-1 Work Impact",
            sprint_id="WI-1",
            turns=[
                cls._makeTurn(
                    "impact11aaaa0001", 1, "# Sprint WI-1: Plan",
                    f"Plan.\n\n{f5}text\n[SPRINT]\n{manifest}\n[/SPRINT]\n{f5}",
                ),
                cls._makeTurn(
                    "impact11aaaa0001", 2, "[MED]\n### AUTO-SPRINT BATCH B1 (1/2): Core",
                    f"Emit B1.\n\n{f5}text\n[FILE:qs/lib/Foo.py]\n{py_v1}[/FILE:qs/lib/Foo.py]\n"
                    f"[FILE:qs/lib/Bar.js]\n{js_v1}[/FILE:qs/lib/Bar.js]\n{f5}",
                ),
                cls._makeTurn(
                    "impact11aaaa0001", 3,
                    "### SPRINT AUTOMATED 1-ROUND TRACEBACK REPAIR - Batch B1\nFAIL: TestFoo.test_run\n",
                    f"Repair Foo.run.\n\n{f5}text\n[PATCH:qs/lib/Foo.py]\n{patch_fix}[/PATCH:qs/lib/Foo.py]\n{f5}",
                ),
                cls._makeTurn(
                    "impact11aaaa0001", 4, "[MED]\n### AUTO-SPRINT BATCH B2 (2/2): Wire",
                    f"Patch Existing.\n\n{f5}text\n[PATCH:qs/lib/Existing.py]\n{patch_ext}[/PATCH:qs/lib/Existing.py]\n{f5}",
                ),
            ],
        )
        c_docs = model.Chat(
            chat_id="impact22bbbb0002", account="wade", title="Sprint WI-2 Docs Only",
            sprint_id="WI-2", turns=[ cls._makeTurn(
            "impact22bbbb0002", 1, "[LOW]\n### AUTO-SPRINT BATCH B1 (1/1): Docs",
            f"Docs.\n\n{f5}text\n[PATCH:qs/docs/NOTES.md]\n@@ replace Notes >> Intro\nClean line.\n[/PATCH:qs/docs/NOTES.md]\n{f5}",
            ) ]
        )
        istore.upsertChats([c_code, c_docs])
        (sp_dir / "WI-1.json").write_text(
            json.dumps({
                "sprint_id": "WI-1",
                "status": "COMPLETED",
                "chat_scope": "/app/impact11aaaa0001",
                "batches": [
                    {
                        "id": "B1",
                        "created_files": ["qs/lib/Foo.py", "qs/lib/Bar.js"],
                        "external_writes": [
                            {"rel_path": "qs/lib/Foo.py"},
                            {"rel_path": "qs/lib/Bar.js"},
                        ],
                    },
                    {
                        "id": "B2",
                        "created_files": [],
                        "external_writes": [{"rel_path": "qs/lib/Existing.py"}],
                    },
                ],
            }),
            encoding="utf-8",
        )
        (sp_dir / "WI-2.json").write_text(
            json.dumps({ "sprint_id": "WI-2", "status": "COMPLETED",
            "chat_scope": "/app/impact22bbbb0002",
            "batches": [{"id": "B1", "external_writes": [{"rel_path": "qs/docs/NOTES.md"}]}], }),
            encoding="utf-8"
        )
        return paths

    def test_extractBlocks(self) -> None:
        """Coalesce FILE PART=k/N chunks and ignore unclosed aborted blocks."""
        ws = quota.WorkImpactScorer
        md = (
            "[FILE:qs/lib/Multi.py PART=2/2]\n    return 2\n[/FILE:qs/lib/Multi.py]\n"
            "[FILE:qs/lib/Multi.py PART=1/2]\ndef two():\n[/FILE:qs/lib/Multi.py]\n"
            "[PATCH:qs/lib/Other.py]\n@@ replace Other.fn\ndef fn():\n    return 1\n[/PATCH:qs/lib/Other.py]\n"
            "[FILE:qs/lib/Aborted.py]\ntruncated = True\n"
        )
        blocks = ws.extractBlocks(md)
        self.assertEqual(
            [b["rel_path"] for b in blocks],
            ["qs/lib/Other.py", "qs/lib/Multi.py"],
        )
        self.assertEqual(blocks[0]["channel"], "PATCH")
        self.assertEqual(blocks[1]["channel"], "FILE")
        self.assertEqual(blocks[1]["body"], "def two():\n    return 2")
        self.assertEqual(blocks[1]["line_count"], 2)

    def test_parseSymbols(self) -> None:
        """Extract Python AST, broken-syntax regex fallback, and JS symbols."""
        ws = quota.WorkImpactScorer
        py_ok = (
            "class Alpha:\n    def one(self):\n        return 1\n\n"
            "def top_fn():\n    return 2\n"
        )
        syms_py = ws.parseSymbols("qs/lib/Alpha.py", py_ok)
        self.assertEqual(set(syms_py.keys()), {"Alpha", "Alpha.one", "top_fn"})

        py_broken = "class Broken:\n    def half(self\n        return 0\n"
        syms_fb = ws.parseSymbols("qs/lib/Broken.py", py_broken)
        self.assertEqual(set(syms_fb.keys()), {"Broken", "Broken.half"})

        js_src = (
            "export class Widget {\n"
            "  render(ctx) {\n"
            "    if (ctx) {\n"
            "      return 1;\n"
            "    }\n"
            "    return 0;\n"
            "  }\n"
            "}\n"
            "export const makeWidget = (x) => {\n"
            "  return new Widget(x);\n"
            "};\n"
        )
        syms_js = ws.parseSymbols("chatx/lib/Widget.js", js_src)
        self.assertEqual(
            set(syms_js.keys()), {"Widget", "Widget.render", "makeWidget"}
        )

    def test_parsePatchUnits(self) -> None:
        """Resolve insert_after method bodies under their enclosing class."""
        ws = quota.WorkImpactScorer
        patch_body = (
            "@@ replace QuotaReporter.configureParser\n"
            "    def configureParser(cls, sub):\n"
            "        return sub\n\n"
            "@@ insert_after QuotaReporter.configureParser\n"
            "    def extraMode(cls) -> bool:\n"
            "        return True\n"
        )
        units = ws.parsePatchUnits("qs/lib/QuotaReporter.py", patch_body)
        self.assertEqual(
            [u["symbol"] for u in units],
            [
                "QuotaReporter.configureParser",
                "QuotaReporter.extraMode",
            ],
        )

    def test_scoreChat(self) -> None:
        """Correlate created vs patched files, repair churn, and dual KV USD."""
        ws = quota.WorkImpactScorer
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedImpactWorkspace(root)
            istore = store.IntermediaryStore(paths, "wade")
            chat = istore.loadChat("impact11aaaa0001")
            assert chat is not None
            ledger = json.loads(
                (root / "tasks" / "data" / "sprints" / "WI-1.json").read_text(
                    encoding="utf-8"
                )
            )
            row = ws.scoreChat(chat, ledger=ledger, source_sig="sig-wi1")
            self.assertEqual(row["files_created"], 2)
            self.assertEqual(row["files_patched"], 1)
            self.assertEqual(row["classes_added"], 2)
            self.assertEqual(row["classes_modified"], 0)
            self.assertEqual(row["methods_added"], 3)
            self.assertEqual(row["methods_modified"], 1)
            self.assertEqual(row["net_symbols"], 6)
            self.assertGreater(row["gross_lines"], 0)
            self.assertLessEqual(row["net_lines"], row["gross_lines"])
            self.assertEqual(row["self_churn_lines"], 3)
            self.assertEqual(row["self_churn_units"], 1)
            self.assertGreater(row["self_churn_ratio"], 0.0)
            self.assertGreater(row["verified_visible_usd"], 0.0)
            self.assertGreaterEqual(
                row["calibrated_thinking_usd"], row["verified_visible_usd"]
            )
            self.assertGreater(row["implicit_kv_discount_usd"], 0.0)
            self.assertIsNotNone(row["visible_usd_per_symbol"])
            self.assertIsNotNone(row["usd_per_symbol"])
            self.assertIsNotNone(row["tokens_per_symbol"])

            doc_chat = istore.loadChat("impact22bbbb0002")
            assert doc_chat is not None
            doc_row = ws.scoreChat(doc_chat, ledger={"sprint_id": "WI-2"})
            self.assertEqual(doc_row["net_symbols"], 0)
            self.assertIsNone(doc_row["visible_usd_per_symbol"])
            self.assertIsNone(doc_row["usd_per_symbol"])
            self.assertIsNone(doc_row["tokens_per_symbol"])

    def test_scoreEpisode_ast(self) -> None:
        """Compute per-episode net AST methods, classes, LOC, and active hours."""
        ws = quota.WorkImpactScorer
        f5 = "\x60" * 5
        py_body = (
            "class Calc:\n"
            "    def add(self, a, b):\n"
            "        return a + b\n\n"
            "    def sub(self, a, b):\n"
            "        return a - b\n"
        )
        t1 = model.Turn(
            chat_id="ep_ast_01",
            timestamp_iso="2026-12-15T10:00:00Z",
            timestamp_utc="2026-12-15T10:00:00Z",
            timestamp_epoch=1797200000.0,
            date_ymd="2026-12-15",
            prompt=model.Prompt("[MED]\nBuild Calc", token_count=5_000, token_count_source="rust_tokenizer"),
            response=model.Response(
                f"Done.\n\n{f5}text\n[FILE:qs/lib/Calc.py]\n{py_body}[/FILE:qs/lib/Calc.py]\n{f5}",
                token_count=400,
                token_count_source="rust_tokenizer",
            ),
            turn_index=1,
            model_slug="gemini-4-neon",
            prompt_tokens=5_000,
            response_tokens=400,
            total_tokens=5_400,
            token_count_source="rust_tokenizer",
            staged_at_ms=1_000,
            sent_at_ms=1_100,
            first_chunk_at_ms=2_100,
            completed_at_ms=19_000,
        )
        res = ws.score_episode({"batch_id": "B1", "turns": [(1, t1)]})
        self.assertEqual(res["net_classes"], 1)
        self.assertEqual(res["net_methods"], 2)
        self.assertEqual(res["net_symbols"], 3)
        self.assertGreater(res["net_lines"], 0)
        self.assertAlmostEqual(res["active_sec"] or 0.0, 18.0, places=2)
        self.assertAlmostEqual(res["active_hours"] or 0.0, 0.005, places=4)

    def test_syncLedger(self) -> None:
        """Persist sprint_work_impact.jsonl and perform zero warm hydrations."""
        ws = quota.WorkImpactScorer
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedImpactWorkspace(Path(tmp).resolve() / "projects")
            cold = ws.syncLedger(paths)
            self.assertEqual(cold["sprint_count"], 2)
            self.assertEqual(cold["hydrated_sprints"], 2)
            self.assertEqual(cold["reused_sprints"], 0)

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
                warm = ws.syncLedger(paths)
            self.assertEqual(warm["reused_sprints"], 2)
            self.assertEqual(warm["hydrated_sprints"], 0)
            self.assertLess(warm["elapsed_ms"], 500.0)
            self.assertEqual(len(ws.loadLedger(paths)), 2)

    def test_renderTable(self) -> None:
        """Render empty placeholder row cleanly from summarizeImpact([])."""
        ws = quota.WorkImpactScorer
        empty_md = ws.renderTable(ws.summarizeImpact([]))
        self.assertTrue(
            "(no sprints)" in empty_md, self._diag(empty_md, "(no sprints)")
        )

    def test_runAudit(self) -> None:
        """Render <=80-col zero-backtick dual-cost Impact table and changelog."""
        ws = quota.WorkImpactScorer
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedImpactWorkspace(Path(tmp).resolve() / "projects")
            res = ws.runAudit(paths)
            self.assertTrue(Path(res["output_path"]).is_file())
            md = res["impact_markdown"]
            for req in (
                "# Sprint Work-Output Impact vs. Self-Repair Churn",
                "Files: +2 new / ~2 patched",
                "Symbols: 6 (2 cls, 4 mth)",
                "Verified Visible-Token Cost:",
                "Calibrated Thinking-Adjusted API Cost:",
                "VisKV",
                "CalKV",
                "WI-1",
                "WI-2",
                "n/a",
            ):
                self.assertTrue(req in md, self._diag(md, req))
            for ln in md.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue(
                    "\x60" not in ln and "\x24" not in ln and "\u2014" not in ln, ln
                )

        clog = (PROJECT_ROOT / "docs" / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertTrue("## v0.8.8 (" in clog, self._diag(clog, "## v0.8.8 ("))
        for ln in clog.splitlines():
            self.assertLessEqual(len(ln), 80, ln)
            self.assertTrue("\x60" not in ln and "\u2014" not in ln, ln)

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify digest.WorkImpactScorer re-export, aliases, and AST bounds."""
        self.assertIs(digest.WorkImpactScorer, quota.WorkImpactScorer)
        self.assertIn("WorkImpactScorer", getattr(digest, "__all__", ()))
        self.assertIn("WorkImpactScorer", dir(digest))

        ws = quota.WorkImpactScorer
        for alias in (
            "ledger_path", "report_path", "extract_blocks", "parse_symbols",
            "parse_patch_units", "score_chat", "load_ledger", "sync_ledger",
            "summarize_impact", "render_table", "run_audit",
        ):
            self.assertTrue(callable(getattr(ws, alias)), alias)

        src = Path(inspect.getsourcefile(ws) or "").read_text(encoding="utf-8")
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
