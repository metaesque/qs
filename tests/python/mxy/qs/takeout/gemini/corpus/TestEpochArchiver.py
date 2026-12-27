#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.corpus.EpochArchiver."""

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

from mxy.qs.takeout.gemini import corpus  # noqa: E402  # EpochArchiver


class TestEpochArchiver(unittest.TestCase):
    """Verify epoch headers, legacy promotion, paired rotation, and baselines."""

    def test_promptSha12(self) -> None:
        """Compute identical 12-hex SHA-256 across CRLF/LF and validate epochs."""
        ea = corpus.EpochArchiver
        sha_lf = ea.promptSha12("Line 1\nLine 2\n")
        sha_crlf = ea.compute_prompt_sha12("Line 1\r\nLine 2")
        self.assertEqual(sha_lf, sha_crlf)
        self.assertEqual(len(sha_lf), 12)
        self.assertEqual(ea.normEpoch(None), 1)
        self.assertIsNone(ea.normReanalyzeMin(None))
        for bad in (0, -2, True):
            with self.assertRaises(ValueError):
                ea.normEpoch(bad)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                ea.normReanalyzeMin(bad)  # type: ignore[arg-type]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "p.md").write_text("Line 1\nLine 2\n", encoding="utf-8")
            self.assertEqual(ea.promptSha12File(root, "p.md"), sha_lf)
            self.assertEqual(len(ea.promptSha12File(root, "missing.md")), 12)

    def test_parseSummaryEpoch(self) -> None:
        """Parse Layer-A summary and Layer-B details metadata headers."""
        ea = corpus.EpochArchiver
        leg = ea.parseSummaryEpoch("# Summary\nNo header.\n")
        self.assertEqual(leg["layer_a_epoch"], 0)
        self.assertFalse(leg["has_epoch_header"])

        lines = ["# Summary", *ea.formatEpochLines(3, "abcdef012345")]
        parsed = ea.parseSummaryEpoch("\n".join(lines))
        self.assertEqual(parsed["layer_a_epoch"], 3)
        self.assertEqual(parsed["prompt_sha12"], "abcdef012345")
        directive = ea.formatEpochPrompt(3, "abcdef012345")
        self.assertTrue("\x60" not in directive, directive)

        det = ea.parseDetailsEpoch(
            "# Details v12\n- **project_version:** 12\n- **layer_b_epoch:** 2\n- **prompt_sha12:** 112233445566\n"
        )
        self.assertEqual(det["project_version"], 12)
        self.assertEqual(det["layer_b_epoch"], 2)
        self.assertEqual(det["prompt_sha12"], "112233445566")

    def test_promoteSummary(self) -> None:
        """Promote legacy Layer-A summary.md atomically to analysis.md."""
        ea = corpus.EpochArchiver
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            a_dir = root / "qs" / "data" / "analysis" / "c_prom"
            a_dir.mkdir(parents=True, exist_ok=True)
            (a_dir / "summary.md").write_text(
                "# Summary\n- **layer_a_epoch:** 1\n\n[RECORDS_JSONL]\n{}\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            res = ea.promoteSummary(a_dir, projects_root=root)
            self.assertIsNotNone(res)
            self.assertTrue((a_dir / "analysis.md").is_file())
            self.assertFalse((a_dir / "summary.md").exists())
            self.assertIsNone(ea.promote_legacy_summary(a_dir, projects_root=root))

    def test_archiveOldSummary(self) -> None:
        """Rotate superseded legacy summary.md and 5-file analysis.md."""
        ea = corpus.EpochArchiver
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            a_dir = root / "qs" / "data" / "analysis" / "c01"
            a_dir.mkdir(parents=True, exist_ok=True)
            sum_p = a_dir / "summary.md"
            sum_p.write_text("# Old Summary\n", encoding="utf-8")

            r_sum = ea.archiveOldSummary(a_dir, min_epoch=1, projects_root=root)
            self.assertIsNotNone(r_sum)
            assert r_sum is not None
            self.assertFalse(sum_p.exists())
            self.assertTrue((root / r_sum["archived_rel"]).is_file())

            ana_p = a_dir / "analysis.md"
            ana_p.write_text(
                "# Analysis\n- **layer_a_epoch:** 1\n- **prompt_sha12:** fedcba987654\n",
                encoding="utf-8",
            )
            (a_dir / "summary.md").write_text(
                "# Brief\n- **project_version:** 12\n- **layer_b_epoch:** 1\n",
                encoding="utf-8",
            )
            r_ana = ea.archiveOldSummary(a_dir, min_epoch=2, projects_root=root)
            self.assertIsNotNone(r_ana)
            assert r_ana is not None
            self.assertFalse(ana_p.exists())
            self.assertTrue((a_dir / "summary.md").is_file())
            self.assertTrue("analysis_epoch1_fedcba987654.md" in r_ana["archived_rel"])

    def test_archiveOldDetails(self) -> None:
        """Rotate paired Layer-B1 summary.md and details.md on version bump."""
        ea = corpus.EpochArchiver
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            a_dir = root / "qs" / "data" / "analysis" / "c_pair"
            a_dir.mkdir(parents=True, exist_ok=True)
            (a_dir / "analysis.md").write_text(
                "# Analysis\n- **layer_a_epoch:** 1\n\n[RECORDS_JSONL]\n{}\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            (a_dir / "summary.md").write_text(
                "# Brief\n- **project_version:** 11\n- **layer_b_epoch:** 1\n- **prompt_sha12:** aabbccddeeff\n\n"
                + ("Brief text. " * 10),
                encoding="utf-8",
            )
            (a_dir / "details.md").write_text(
                "# Details\n- **project_version:** 11\n- **layer_b_epoch:** 1\n- **prompt_sha12:** aabbccddeeff\n\n"
                + ("Body text. " * 10),
                encoding="utf-8",
            )
            self.assertFalse(ea.hasTargetDetails(a_dir, 12))
            r_det = ea.archiveOldDetails(a_dir, target_version=12, projects_root=root)
            self.assertIsNotNone(r_det)
            assert r_det is not None
            self.assertFalse((a_dir / "details.md").exists())
            self.assertFalse((a_dir / "summary.md").exists())
            self.assertTrue((a_dir / "analysis.md").is_file())
            self.assertTrue((root / r_det["archived_rel"]).is_file())
            self.assertTrue((root / r_det["archived_summary_rel"]).is_file())

    def test_evalCandidateNeeds(self) -> None:
        """Verify 5-file, details_only, and legacy evaluation plus pilot pick."""
        ea = corpus.EpochArchiver
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            a_dir = root / "qs" / "data" / "analysis" / "c_dry"
            a_dir.mkdir(parents=True, exist_ok=True)
            sum_p = a_dir / "summary.md"
            sum_p.write_text(
                "# Summary\n- **layer_a_epoch:** 1\n\n[RECORDS_JSONL]\n{}\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            self.assertTrue(ea.hasRecordsSummary(sum_p))
            needs, arch = ea.evalCandidateNeeds(
                a_dir, ver_int=12, eligible_hcip=True, force_reanalyze=False,
                mode="summaries_only", reanalyze_below_epoch=2, dry_run=True, projects_root=root,
            )
            self.assertEqual(needs, (True, False))
            self.assertIsNotNone(arch)
            self.assertTrue(sum_p.is_file())

            d5 = root / "qs" / "data" / "analysis" / "c_5file"
            d5.mkdir(parents=True, exist_ok=True)
            (d5 / "analysis.md").write_text(
                "# Analysis\n- **layer_a_epoch:** 1\n\n[RECORDS_JSONL]\n{}\n[/RECORDS_JSONL]\n" + ("A" * 220),
                encoding="utf-8",
            )
            (d5 / "details.md").write_text(
                "# Details\n- **project_version:** 12\n- **layer_b_epoch:** 1\n\n" + ("D" * 120),
                encoding="utf-8",
            )
            needs_det_only, _ = ea.evalCandidateNeeds(
                d5, ver_int=12, eligible_hcip=True, force_reanalyze=False, mode="details_only", projects_root=root
            )
            self.assertEqual(needs_det_only, (False, True))
            needs_b, _ = ea.evalCandidateNeeds(
                d5, ver_int=12, eligible_hcip=True, force_reanalyze=False, mode="both", projects_root=root
            )
            self.assertEqual(needs_b, (False, True))
            (d5 / "summary.md").write_text("# Brief\n" + ("B" * 120), encoding="utf-8")
            done_b, _ = ea.evalCandidateNeeds(
                d5, ver_int=12, eligible_hcip=True, force_reanalyze=False, mode="both", projects_root=root
            )
            self.assertIsNone(done_b)

        cands = [
            {"chat_id": "c_old", "date_ymd": "2026-11-20", "sort_epoch": 100.0},
            {"chat_id": "c_new", "date_ymd": "2026-12-06", "sort_epoch": 500.0},
        ]
        self.assertEqual(ea.selectPilotItems(cands, limit=1)[0]["chat_id"], "c_new")

    def test_resolveBaseFiles(self) -> None:
        """Resolve declarative v12 and legacy v11 baselines excluding backlog."""
        ea = corpus.EpochArchiver
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
            (root / "config").mkdir(parents=True, exist_ok=True)
            (root / "config" / "SPRINTS_BACKLOG.md").write_text("# B\n", encoding="utf-8")
            h_data = root / "hcip" / "data"
            for sub in ("spec/compiled", "finance", "audio", "releases/_legacy/v11"):
                (h_data / sub).mkdir(parents=True, exist_ok=True)
            (h_data / "project.json").write_text(
                json.dumps({
                    "major_version": 12,
                    "canonical_paths": {"llm_md": "spec/compiled/llm.md", "bom_json": "finance/bom.json"},
                }),
                encoding="utf-8",
            )
            (h_data / "spec" / "compiled" / "llm.md").write_text("# v12\n", encoding="utf-8")
            (h_data / "finance" / "bom.json").write_text("{}\n", encoding="utf-8")
            (h_data / "releases" / "_legacy" / "v11" / "hcip_llm_v11.md").write_text("# v11\n", encoding="utf-8")

            v12 = ea.resolveBaseFiles(root, "hcip")
            self.assertTrue("hcip/data/spec/compiled/llm.md" in v12, v12)
            self.assertTrue("config/SPRINTS_BACKLOG.md" not in v12, v12)
            v11 = ea.resolveBaseFiles(root, "hcip", version=11)
            self.assertTrue("hcip/data/releases/_legacy/v11/hcip_llm_v11.md" in v11, v11)

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify EpochArchiver honors AST <=650L class, <=65L methods, <=16m."""
        for cls_obj in (corpus.EpochArchiver, corpus.LegacyMigrator):
            src = Path(inspect.getsourcefile(cls_obj) or "").read_text(encoding="utf-8")
            self.assertTrue("rmtree" not in src)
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
            self.assertLessEqual(pub_methods, 16)


if __name__ == "__main__":
    unittest.main()
