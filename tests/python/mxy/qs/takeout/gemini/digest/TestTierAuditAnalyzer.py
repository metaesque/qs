#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.digest.TierAuditAnalyzer."""

import ast
import inspect
import json
from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs.takeout.gemini import digest, model  # noqa: E402  # TierAuditAnalyzer, Prompt, Response, Turn


class TestTierAuditAnalyzer(unittest.TestCase):
    """Verify TierAuditAnalyzer bucketing, attribution cascade, and guards."""

    @staticmethod
    def _mkTurn(
        idx: int,
        gear: str,
        model_slug: str,
        channel_tag: str,
        files: list[str],
        p_tok: int = 10_000,
        r_tok: int = 1_500,
        first_ms: int = 1_500,
        done_ms: int = 11_500,
        prompt_prefix: str = "",
        py_body: str = "",
        raw_prompt: str = "",
    ) -> model.Turn:
        """Build a deterministic Turn fixture with stopwatch, AST body, and slug."""
        f5 = "\x60" * 5
        body_txt = py_body or "class Sample:\n    def run(self):\n        return 1\n"
        blocks = "\n".join(
            f"[{channel_tag}:{f}]\n{body_txt}\n[/{channel_tag}:{f}]" for f in files
        )
        p_txt = raw_prompt if raw_prompt else f"[{gear}]\n{prompt_prefix}Batch step {idx}"
        return model.Turn(
            chat_id="ta_chat_01",
            timestamp_iso="2026-12-06T12:00:00Z",
            timestamp_utc="2026-12-06T12:00:00Z",
            timestamp_epoch=1796558400.0 + idx * 60.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt(p_txt, token_count=p_tok, token_count_source="rust_tokenizer"),
            response=model.Response(
                f"Done.\n\n{f5}text\n{blocks}\n{f5}",
                token_count=r_tok,
                token_count_source="rust_tokenizer",
            ),
            turn_index=idx,
            model_slug=model_slug,
            prompt_tokens=p_tok,
            response_tokens=r_tok,
            total_tokens=p_tok + r_tok,
            token_count_source="rust_tokenizer",
            staged_at_ms=1_000,
            sent_at_ms=1_100,
            first_chunk_at_ms=first_ms,
            completed_at_ms=done_ms,
        )

    def test_fileCountBucket(self) -> None:
        """Verify file-count buckets and PATCH vs FILE vs MIXED classification."""
        ta = digest.TierAuditAnalyzer
        self.assertEqual(ta.fileCountBucket(1), "1-2")
        self.assertEqual(ta.fileCountBucket(2), "1-2")
        self.assertEqual(ta.fileCountBucket(4), "3-4")
        self.assertEqual(ta.fileCountBucket(6), "5+")
        self.assertEqual(ta.classifyPatchVsFile(["PATCH"]), "PATCH")
        self.assertEqual(ta.classifyPatchVsFile(["FILE"]), "FILE")
        self.assertEqual(ta.classifyPatchVsFile(["FILE", "PATCH"]), "MIXED")
        self.assertEqual(ta.classifyPatchVsFile(["READ"]), "NONE")

    def test_inferTurnModel_slash(self) -> None:
        """Infer model_slug from line-1 /{model} headers while ignoring POSIX paths."""
        ta = digest.TierAuditAnalyzer
        t_ver = self._mkTurn(1, "MED", "gemini-4-neon", "FILE", ["a.py"])
        self.assertEqual(ta.inferTurnModel(t_ver), ("gemini-4-neon", "verified"))

        t_neon = self._mkTurn(
            2, "MED", "gemini-unverified", "FILE", ["a.py"],
            raw_prompt="/neon med\n### AUTO-SPRINT BATCH B1",
        )
        self.assertEqual(ta.inferTurnModel(t_neon), ("gemini-4-neon", "ledger_inferred"))

        t_carb = self._mkTurn(
            3, "HIGH", "gemini-unverified", "PATCH", ["a.py"],
            raw_prompt="/carbon high\n### AUTO-SPRINT BATCH B2",
        )
        self.assertEqual(ta.inferTurnModel(t_carb), ("gemini-4-carbon", "ledger_inferred"))

        t_posix = self._mkTurn(
            4, "MED", "gemini-unverified", "FILE", ["a.py"],
            raw_prompt="/auto/dir/file.py is missing\nCheck path",
        )
        self.assertEqual(ta.inferTurnModel(t_posix), ("gemini-unverified", "unverified"))

    def test_inferTurnModel_ledger(self) -> None:
        """Infer model_slug from batch_spec model/tier and post-v1.13.37 defaults."""
        ta = digest.TierAuditAnalyzer
        cfg = {
            "tier_defaults": {
                "mechanical": {"model": "4 Neon", "slug": "4-neon", "gear": "MED"},
                "frontier": {"model": "4 Carbon", "slug": "4-carbon", "gear": "HIGH"},
                "fast": {"model": "4 Hydrogen", "slug": "4-hydrogen", "gear": "LOW"},
            },
            "routine_defaults": {"impl": {"batch_tier": "mechanical"}},
            "gear_to_tier": {"LOW": "fast"},
        }
        t_unv = self._mkTurn(1, "MED", "gemini-unverified", "FILE", ["a.py"])
        self.assertEqual(
            ta.inferTurnModel(t_unv, batch_spec={"model": "4 Neon"}, tier_cfg=cfg),
            ("gemini-4-neon", "ledger_inferred"),
        )
        self.assertEqual(
            ta.inferTurnModel(t_unv, batch_spec={"tier": "frontier"}, tier_cfg=cfg),
            ("gemini-4-carbon", "ledger_inferred"),
        )
        self.assertEqual(
            ta.inferTurnModel(t_unv, tier_cfg=cfg, engine_version="v1.13.37", sprint_kind="impl"),
            ("gemini-4-neon", "ledger_inferred"),
        )
        self.assertEqual(
            ta.inferTurnModel(t_unv, tier_cfg=cfg, engine_version="v1.13.36", sprint_kind="impl"),
            ("gemini-unverified", "unverified"),
        )

    def test_inferTurnModel_escalation(self) -> None:
        """Apply post-v1.13.37 2-strike repair escalation to gemini-4-carbon."""
        ta = digest.TierAuditAnalyzer
        cfg = {
            "tier_defaults": {"mechanical": {"slug": "4-neon"}},
            "routine_defaults": {"impl": {"batch_tier": "mechanical"}},
            "repair_escalation": {"consecutive_strikes": 2, "target_slug": "4-carbon"},
        }
        t1 = self._mkTurn(1, "MED", "gemini-unverified", "PATCH", ["a.py"])
        t2 = self._mkTurn(
            2, "MED", "gemini-unverified", "PATCH", ["a.py"],
            prompt_prefix="SPRINT AUTOMATED 1-ROUND TRACEBACK REPAIR\n",
        )
        t3 = self._mkTurn(
            3, "HIGH", "gemini-unverified", "PATCH", ["a.py"],
            prompt_prefix="SPRINT SYNTAX / SCHEMA QUARANTINE SELF-HEAL\n",
        )
        ep = ta.enrichEpisode(
            {"batch_id": "B1", "gear": "MED", "one_shot": False, "turns": [(1, t1), (2, t2), (3, t3)]},
            batch_spec={"tier": "mechanical"},
            tier_cfg=cfg,
            engine_version="v1.13.40",
        )
        self.assertEqual(ep["model_slug"], "gemini-4-neon")
        self.assertEqual(ep["provenance_source"], "ledger_inferred")
        self.assertEqual(
            ep["turn_model_slugs"],
            ["gemini-4-neon", "gemini-4-neon", "gemini-4-carbon"],
        )
        self.assertTrue(ep["escalated_to_frontier"])

    def test_recommendTiers_guard(self) -> None:
        """Guard 4-neon MED with >=65% 1-shot or <=0.50 repairs against promotion."""
        ta = digest.TierAuditAnalyzer
        rows = [
            {
                "model_slug": "gemini-4-neon", "gear": "MED",
                "file_count_bucket": "1-2", "patch_vs_file": "PATCH",
                "episode_count": 4, "one_shot_rate": 0.65, "mean_repair_turns": 0.60,
            },
            {
                "model_slug": "gemini-4-neon", "gear": "MED",
                "file_count_bucket": "3-4", "patch_vs_file": "FILE",
                "episode_count": 4, "one_shot_rate": 0.50, "mean_repair_turns": 0.50,
            },
            {
                "model_slug": "gemini-4-carbon", "gear": "HIGH",
                "file_count_bucket": "3-4", "patch_vs_file": "PATCH",
                "episode_count": 2, "one_shot_rate": 0.50, "mean_repair_turns": 1.0,
            },
        ]
        recs = ta.recommendTiers(rows, current_config={"schema_version": 1})
        joined = "\n".join(recs)
        self.assertTrue("Promote" not in joined, f"Unexpected Promote in {joined[:120]!r}")

        bad_neon = [{
            "model_slug": "gemini-4-neon", "gear": "MED",
            "file_count_bucket": "5+", "patch_vs_file": "PATCH",
            "episode_count": 3, "one_shot_rate": 0.50, "mean_repair_turns": 0.75,
        }]
        bad_recs = "\n".join(ta.recommendTiers(bad_neon))
        self.assertTrue("Promote gemini-4-neon MED" in bad_recs, bad_recs)

    def test_auditEpisodes_summary(self) -> None:
        """Aggregate 1-shot pass rate, repair turns, tok/s, wall, and USD."""
        ta = digest.TierAuditAnalyzer
        t_c1 = self._mkTurn(1, "HIGH", "gemini-4-carbon", "FILE", ["a.py", "b.py"])
        t_c2 = self._mkTurn(2, "HIGH", "gemini-4-carbon", "FILE", ["c.py"])
        t_n1 = self._mkTurn(3, "MED", "gemini-4-neon", "PATCH", ["d.py", "e.py", "f.py", "g.py", "h.py"])
        t_n2 = self._mkTurn(4, "MED", "gemini-4-neon", "PATCH", ["d.py"])

        ep_patch = ta.enrichEpisode({"batch_id": "B3", "gear": "MED", "one_shot": False, "turns": [(3, t_n1), (4, t_n2)]})
        self.assertEqual(ep_patch["file_count"], 5)
        self.assertEqual(ep_patch["file_count_bucket"], "5+")
        self.assertEqual(ep_patch["patch_vs_file"], "PATCH")

        episodes = [
            {"batch_id": "B1", "gear": "HIGH", "one_shot": True, "turns": [(1, t_c1)]},
            {"batch_id": "B2", "gear": "HIGH", "one_shot": True, "turns": [(2, t_c2)]},
            {"batch_id": "B3", "gear": "MED", "one_shot": False, "turns": [(3, t_n1), (4, t_n2)]},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "config").mkdir(parents=True, exist_ok=True)
            (root / "config" / "model_tiers.json").write_text(
                json.dumps({"tiers": {"HIGH": "gemini-4-carbon"}}), encoding="utf-8"
            )
            rep = ta.auditEpisodes(episodes, projects_root=root)

        self.assertEqual(rep["episode_count"], 3)
        self.assertEqual(rep["bucket_count"], 2)
        by_key = {(r["model_slug"], r["gear"], r["file_count_bucket"], r["patch_vs_file"]): r for r in rep["buckets"]}

        carb = by_key[("gemini-4-carbon", "HIGH", "1-2", "FILE")]
        self.assertEqual(carb["episode_count"], 2)
        self.assertAlmostEqual(carb["one_shot_rate"], 1.0)
        self.assertAlmostEqual(carb["mean_repair_turns"], 0.0)
        self.assertAlmostEqual(carb["median_tok_per_sec"], 150.0, places=1)
        self.assertGreater(carb["mean_kv_usd"], 0.0)

        rendered = ta.renderAuditTable(rep)
        for needle in (
            "Empirical Batch Tier-Efficiency & Repair-Tax Audit",
            "4-Neon vs. 4-Carbon Worker Velocity & Compliance Scorecard",
            "gemini-4-carbon",
            "gemini-4-neon",
            "Promote gemini-4-neon MED",
            "Downshift gemini-4-carbon HIGH",
        ):
            self.assertTrue(
                needle in rendered,
                f"Missing {needle!r} in {len(rendered)}B (head={rendered[:120]!r})",
            )
        for line in rendered.splitlines():
            self.assertLessEqual(len(line), 80, line)
            self.assertTrue(chr(96) not in line and chr(36) not in line, line)

    def test_auditEpisodes_cohorts(self) -> None:
        """Compare all 5 worker cohorts on TTFT, 422 rate, AST methods/hr, and burn."""
        ta = digest.TierAuditAnalyzer
        py_two = "class Worker:\n    def one(self):\n        return 1\n    def two(self):\n        return 2\n"
        t_nm = self._mkTurn(1, "MED", "gemini-4-neon", "FILE", ["nm.py"], first_ms=2_100, done_ms=12_100, py_body=py_two)
        t_nh = self._mkTurn(2, "HIGH", "gemini-4-neon", "FILE", ["nh.py"], first_ms=3_100, done_ms=23_100, py_body=py_two)
        t_cm = self._mkTurn(3, "MED", "gemini-4-carbon", "FILE", ["cm.py"], first_ms=4_100, done_ms=24_100, prompt_prefix="HTTP 422 QUARANTINE\n", py_body=py_two)
        t_ch = self._mkTurn(4, "HIGH", "gemini-4-carbon", "FILE", ["ch.py"], first_ms=5_100, done_ms=25_100, py_body=py_two)
        t_hl = self._mkTurn(5, "LOW", "gemini-4-hydrogen", "FILE", ["hl.py"], first_ms=1_600, done_ms=6_600, py_body=py_two)

        episodes = [
            {"batch_id": "B1", "gear": "MED", "one_shot": True, "turns": [(1, t_nm)]},
            {"batch_id": "B2", "gear": "HIGH", "one_shot": True, "turns": [(2, t_nh)]},
            {"batch_id": "B3", "gear": "MED", "one_shot": False, "turns": [(3, t_cm)]},
            {"batch_id": "B4", "gear": "HIGH", "one_shot": True, "turns": [(4, t_ch)]},
            {"batch_id": "B5", "gear": "LOW", "one_shot": True, "turns": [(5, t_hl)]},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cal_p = root / "qs" / "data" / "quota_calibration.json"
            cal_p.parent.mkdir(parents=True, exist_ok=True)
            cal_p.write_text(
                json.dumps({"by_slug_gear": {"4-neon:MED": {"usage_pct_per_batch": 1.2}}}),
                encoding="utf-8",
            )
            rep = ta.auditEpisodes(episodes, projects_root=root)

        self.assertEqual(rep["quota_burn_source"], "qs/data/quota_calibration.json")
        by_c = {row["cohort"]: row for row in rep["worker_scorecard"]}
        self.assertEqual(len(by_c), 5)
        self.assertAlmostEqual(by_c["4-neon MED"]["median_ttft_sec"] or 0.0, 1.0, places=2)
        self.assertEqual(by_c["4-neon MED"]["net_methods"], 2)
        self.assertGreater(by_c["4-neon MED"]["methods_per_active_hr"] or 0.0, 0.0)
        self.assertAlmostEqual(by_c["4-neon MED"]["quota_burn_per_method"] or 0.0, 0.6, places=2)
        self.assertAlmostEqual(by_c["4-carbon MED"]["violation_rate"] or 0.0, 1.0, places=2)
        self.assertAlmostEqual(by_c["4-carbon HIGH"]["violation_rate"] or 0.0, 0.0, places=2)
        self.assertEqual(by_c["4-hydrogen LOW"]["episode_count"], 1)

    def test_renderWorkerCard(self) -> None:
        """Render <=80-col zero-backtick 5-cohort worker scorecard."""
        ta = digest.TierAuditAnalyzer
        rep = ta.auditEpisodes([
            {"batch_id": "B1", "model_slug": "gemini-4-neon", "gear": "MED", "one_shot": True, "ttft_sec": 1.4, "tok_per_sec": 120.0, "net_methods": 4, "active_hours": 0.1, "kv_cached_calibrated_usd": 0.24},
            {"batch_id": "B2", "model_slug": "gemini-4-carbon", "gear": "HIGH", "one_shot": True, "ttft_sec": 4.2, "tok_per_sec": 85.0, "net_methods": 3, "active_hours": 0.2, "kv_cached_calibrated_usd": 0.60, "rule_violation": True},
        ])
        card = ta.render_worker_card(rep)
        for req in (
            "4-Neon vs. 4-Carbon Worker Velocity & Compliance Scorecard",
            "4-neon MED",
            "4-neon HIGH",
            "4-carbon MED",
            "4-carbon HIGH",
            "4-hydrogen LOW",
        ):
            self.assertTrue(req in card, f"Missing {req!r} in {len(card)}B (head={card[:120]!r})")
        for ln in card.splitlines():
            self.assertLessEqual(len(ln), 80, ln)
            self.assertTrue(chr(96) not in ln and chr(36) not in ln and "\u2014" not in ln, ln)

    def test_flow_ast_bounds(self) -> None:
        """Verify TierAuditAnalyzer AST bounds and snake_case aliases."""
        ta = digest.TierAuditAnalyzer
        for alias in (
            "file_count_bucket",
            "classify_patch_vs_file",
            "infer_turn_model",
            "enrich_episode",
            "load_tier_config",
            "recommend_tiers",
            "audit_episodes",
            "render_worker_card",
            "render_audit_table",
        ):
            self.assertTrue(callable(getattr(ta, alias)), alias)

        src = Path(inspect.getsourcefile(ta) or "").read_text(encoding="utf-8")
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
