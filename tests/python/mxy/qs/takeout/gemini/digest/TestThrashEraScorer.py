#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.digest.ThrashEraScorer."""

import ast
import inspect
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
from mxy.qs.takeout.gemini import digest, model  # noqa: E402  # ThrashEraScorer, Chat, Prompt, Response, Turn


class TestThrashEraScorer(unittest.TestCase):
    """Verify v1.13.33 semver classification, cohort deltas, and <=80-col output."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[ : 120]!r})"

    @staticmethod
    def _row(
        sid: str,
        ver: str,
        turns: int,
        tot_tok: int,
        gh_t: int = 0,
        gh_tok: int = 0,
        ch_t: int = 0,
        ch_f: int = 0,
        ch_tok: int = 0,
        rep_t: int = 0,
        rep_tok: int = 0,
    ) -> dict[str, Any]:
        """Build a synthetic per-sprint thrash ledger row for cohort tests."""
        pure_t = gh_t + ch_t
        pure_tok = gh_tok + ch_tok
        waste_t = pure_t + rep_t
        waste_tok = pure_tok + rep_tok
        causes = []
        if gh_t:
            causes.append({"category": "GHOST_REPAIR", "signal": "STALE_BATCH_GHOST", "turns": gh_t, "tokens": gh_tok})
        if ch_t:
            causes.append({"category": "DUP_CHIP", "signal": "DUP_CHIP_RETRY", "turns": ch_t, "tokens": ch_tok})
        if rep_t:
            causes.append({"category": "STD_REPAIR", "signal": "TRACEBACK_OR_422_REPAIR", "turns": rep_t, "tokens": rep_tok})
        return {
            "schema_version": 2,
            "engine_version": ver,
            "sprint_id": sid,
            "chat_id": f"{sid.lower()}00001111",
            "active_turns": turns,
            "total_tokens": tot_tok,
            "ghost_repair_turns": gh_t,
            "ghost_repair_tokens": gh_tok,
            "dup_chip_turns": ch_t,
            "dup_chip_count": ch_f,
            "dup_chip_tokens": ch_tok,
            "canned_error_turns": 0,
            "canned_error_tokens": 0,
            "std_repair_turns": rep_t,
            "std_repair_tokens": rep_tok,
            "pure_thrash_turns": pure_t,
            "pure_thrash_tokens": pure_tok,
            "wasted_repair_turns": waste_t,
            "wasted_repair_tokens": waste_tok,
            "wasted_token_pct": round((waste_tok * 100.0) / max(1, tot_tok), 2),
            "causes": causes,
        }

    def test_parseSemver(self) -> None:
        """Verify semver parsing and strict v1.13.33 pre/post boundary."""
        sc = digest.ThrashEraScorer
        self.assertEqual(sc.parseSemver("v1.13.32"), (1, 13, 32))
        self.assertEqual(sc.parseSemver("1.13.33"), (1, 13, 33))
        self.assertEqual(sc.parseSemver("v1.6"), (1, 6, 0))
        self.assertIsNone(sc.parseSemver("era4-telem"))
        self.assertIsNone(sc.parseSemver(""))

        self.assertEqual(sc.classifyEra("v1.13.32"), "pre-v1.13.33")
        self.assertEqual(sc.classifyEra("era3-patch"), "pre-v1.13.33")
        self.assertEqual(sc.classifyEra(""), "pre-v1.13.33")
        self.assertEqual(sc.classifyEra("v1.13.33"), "post-v1.13.33")
        self.assertEqual(sc.classifyEra("v1.13.34"), "post-v1.13.33")
        self.assertEqual(sc.classifyEra("v1.14.0"), "post-v1.13.33")

    def test_resolveVersion(self) -> None:
        """Prefer explicit ledger engine_version and enrich target maps."""
        sc = digest.ThrashEraScorer
        chat = model.Chat(
            "ver1111122223333",
            turns=[
                model.Turn(
                    chat_id="ver1111122223333",
                    timestamp_iso="2026-12-15T01:00:00Z",
                    timestamp_utc="2026-12-15T01:00:00Z",
                    timestamp_epoch=1797296400.0,
                    date_ymd="2026-12-15",
                    prompt=model.Prompt("[check-gemx OK] MetaClaw GemX HUD v1.13.34"),
                    response=model.Response("All checks green."),
                    turn_index=1,
                )
            ],
        )
        self.assertEqual(sc.resolveVersion(chat, {"gemx_version": "1.13.33"}), "v1.13.33")
        self.assertEqual(sc.resolveVersion(chat, {}), "v1.13.34")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
            sp_dir = root / "tasks" / "data" / "sprints"
            sp_dir.mkdir(parents=True, exist_ok=True)
            (sp_dir / "EN-1.json").write_text(
                json.dumps({
                    "sprint_id": "EN-1",
                    "gemx_version": "1.13.35",
                    "chat_scope": "/u/1/app/ver1111122223333",
                }),
                encoding="utf-8",
            )
            paths = qs.Paths(projectsRoot=root, environ={})
            ledgers = {"ver1111122223333": {"sprint_id": "EN-1"}}
            sigs = {"ver1111122223333": "base:sig"}
            sc.enrichTargets(paths, ledgers, sigs)
            self.assertEqual(ledgers["ver1111122223333"]["engine_version"], "v1.13.35")
            self.assertTrue(sigs["ver1111122223333"].endswith("|v1.13.35"))

    def test_compareEras(self) -> None:
        """Compute ghost-draft and dup-chip rate drops across v1.13.33."""
        sc = digest.ThrashEraScorer
        rows = [
            self._row("PRE-1", "v1.13.29", turns=10, tot_tok=100_000, gh_t=2, gh_tok=20_000, ch_t=1, ch_f=2, ch_tok=10_000),
            self._row("PRE-2", "era4-telem", turns=10, tot_tok=100_000, gh_t=2, gh_tok=20_000, rep_t=1, rep_tok=10_000),
            self._row("POST-1", "v1.13.33", turns=10, tot_tok=100_000, rep_t=1, rep_tok=5_000),
            self._row("POST-2", "v1.13.34", turns=10, tot_tok=100_000),
        ]
        comp = sc.compareEras(rows)
        self.assertEqual(comp["cutoff_version"], "v1.13.33")
        self.assertEqual(comp["pre"]["sprint_count"], 2)
        self.assertEqual(comp["post"]["sprint_count"], 2)
        self.assertAlmostEqual(comp["pre"]["ghost_turn_rate_pct"], 20.0, places=2)
        self.assertAlmostEqual(comp["post"]["ghost_turn_rate_pct"], 0.0, places=2)
        self.assertAlmostEqual(comp["pre"]["dup_chip_turn_rate_pct"], 5.0, places=2)
        self.assertAlmostEqual(comp["post"]["dup_chip_turn_rate_pct"], 0.0, places=2)
        self.assertAlmostEqual(comp["deltas"]["ghost_turn_rate_delta_pct"], -20.0, places=2)
        self.assertAlmostEqual(comp["deltas"]["dup_chip_turn_rate_delta_pct"], -5.0, places=2)
        self.assertAlmostEqual(comp["deltas"]["ghost_reduction_pct"], 100.0, places=1)
        self.assertAlmostEqual(comp["deltas"]["dup_chip_reduction_pct"], 100.0, places=1)

    def test_summarizeThrash(self) -> None:
        """Render <=80-col zero-backtick Pareto and Era Thrash Scorecard."""
        sc = digest.ThrashEraScorer
        rows = [
            self._row("PRE-1", "v1.13.31", turns=8, tot_tok=80_000, gh_t=2, gh_tok=16_000, ch_t=1, ch_f=1, ch_tok=8_000),
            self._row("POST-1", "v1.13.34", turns=6, tot_tok=60_000),
        ]
        summary = sc.summarizeThrash(rows)
        md = sc.renderPareto(summary, elapsed_ms=12.4)
        for req in (
            "# Sprint Thrash & Wasted Repair Pareto",
            "Pre- vs. Post-v1.13.33 Era Thrash Scorecard:",
            "pre-v1.13.33",
            "post-v1.13.33",
            "Delta (Post)",
            "-25.0pp",
            "-12.5pp",
        ):
            self.assertTrue(req in md, self._diag(md, req))
        for ln in md.splitlines():
            self.assertLessEqual(len(ln), 80, ln)
            self.assertTrue(
                "\x60" not in ln and "\x24" not in ln and "\u2014" not in ln, ln
            )

    def test_flow_ast_bounds(self) -> None:
        """Verify ThrashEraScorer snake_case aliases and AST size bounds."""
        sc = digest.ThrashEraScorer
        for alias in (
            "fmt_tok", "parse_semver", "classify_era", "resolve_version",
            "enrich_targets", "score_cohort", "compare_eras",
            "build_cause_rows", "summarize_thrash", "render_era_scorecard",
            "render_top_sprints", "render_pareto",
        ):
            self.assertTrue(callable(getattr(sc, alias)), alias)

        src = Path(inspect.getsourcefile(sc) or "").read_text(encoding="utf-8")
        tree = ast.parse(src)
        pub_methods = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 650, node.name)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 65, node.name)
                if not node.name.startswith("_"):
                    pub_methods += 1
        self.assertLessEqual(pub_methods, 12)


if __name__ == "__main__":
    unittest.main()
