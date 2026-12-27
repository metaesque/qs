#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.corpus.LegacyMigrator."""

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

from mxy.qs.takeout.gemini import corpus  # noqa: E402  # LegacyMigrator


class TestLegacyMigrator(unittest.TestCase):
    """Verify legacy summary.md promotion and paired 5-file epoch rotation."""

    def test_isLegacySummary(self) -> None:
        """Detect [RECORDS_JSONL] and layer_a_epoch while skipping briefs."""
        lm = corpus.LegacyMigrator
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            d_rec = root / "rec_only"
            d_ep = root / "epoch_only"
            d_b1 = root / "brief_b1"
            d_5f = root / "already_5file"
            for d in (d_rec, d_ep, d_b1, d_5f):
                d.mkdir(parents=True, exist_ok=True)

            (d_rec / "summary.md").write_text(
                "# Digest\n\n[RECORDS_JSONL]\n{\"kind\":\"FACT\"}\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            (d_ep / "summary.md").write_text(
                "# Digest\n- **layer_a_epoch:** 1\n- **prompt_sha12:** abcdef012345\n",
                encoding="utf-8",
            )
            (d_b1 / "summary.md").write_text(
                "# Brief\n- **project_version:** 12\n- **layer_b_epoch:** 1\n\nHuman brief.\n",
                encoding="utf-8",
            )
            (d_5f / "analysis.md").write_text("# Analysis\n[RECORDS_JSONL]\n[/RECORDS_JSONL]\n", "utf-8")
            (d_5f / "summary.md").write_text("# Brief\nShort brief.\n", "utf-8")

            self.assertTrue(lm.isLegacySummary(d_rec))
            self.assertTrue(lm.isLegacySummary(d_ep))
            self.assertFalse(lm.isLegacySummary(d_b1))
            self.assertFalse(lm.isLegacySummary(d_5f))

    def test_promoteSummary(self) -> None:
        """Promote legacy summary.md atomically via rename and stay idempotent."""
        lm = corpus.LegacyMigrator
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            a_dir = root / "qs" / "data" / "analysis" / "chat_01"
            a_dir.mkdir(parents=True, exist_ok=True)
            body = (
                "# Summary\n- **layer_a_epoch:** 1\n- **prompt_sha12:** 112233445566\n\n"
                "[RECORDS_JSONL]\n{\"kind\":\"MEM\"}\n[/RECORDS_JSONL]\n"
            )
            (a_dir / "summary.md").write_text(body, encoding="utf-8")

            dry = lm.promoteSummary(a_dir, dry_run=True, projects_root=root)
            self.assertIsNotNone(dry)
            assert dry is not None
            self.assertTrue(dry["dry_run"])
            self.assertTrue((a_dir / "summary.md").is_file())
            self.assertFalse((a_dir / "analysis.md").exists())

            live = lm.promoteSummary(a_dir, dry_run=False, projects_root=root)
            self.assertIsNotNone(live)
            assert live is not None
            self.assertEqual(live["target_rel"], "qs/data/analysis/chat_01/analysis.md")
            self.assertFalse((a_dir / "summary.md").exists())
            self.assertEqual((a_dir / "analysis.md").read_text(encoding="utf-8"), body)

            # Second invocation is a clean no-op even after Layer-B1 summary.md arrives.
            (a_dir / "summary.md").write_text("# 5-Min Executive Brief\nClean.\n", encoding="utf-8")
            self.assertIsNone(lm.promoteSummary(a_dir, dry_run=False, projects_root=root))
            self.assertEqual((a_dir / "analysis.md").read_text(encoding="utf-8"), body)

    def test_promoteTree(self) -> None:
        """Promote nested collection items while skipping _legacy_archive."""
        lm = corpus.LegacyMigrator
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ax = root / "hcip" / "data" / "audio"
            m1 = ax / "meetings" / "20261129-call"
            arch = m1 / "_legacy_archive"
            arch.mkdir(parents=True, exist_ok=True)
            (m1 / "summary.md").write_text("# Forensic\n- **layer_a_epoch:** 1\n", "utf-8")
            (arch / "summary.md").write_text("# Archived\n- **layer_a_epoch:** 1\n", "utf-8")

            res = lm.promoteTree(ax, dry_run=False, projects_root=root)
            self.assertEqual(len(res), 1)
            self.assertTrue((m1 / "analysis.md").is_file())
            self.assertTrue((arch / "summary.md").is_file())

    def test_rotateAnalysis(self) -> None:
        """Rotate analysis.md into _legacy_archive/ on layer_a_epoch upgrade."""
        lm = corpus.LegacyMigrator
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            a_dir = root / "qs" / "data" / "analysis" / "c_ep"
            a_dir.mkdir(parents=True, exist_ok=True)
            (a_dir / "analysis.md").write_text(
                "# Analysis\n- **layer_a_epoch:** 1\n- **prompt_sha12:** aabbcc112233\n",
                encoding="utf-8",
            )
            self.assertIsNone(lm.rotateAnalysis(a_dir, min_epoch=1, projects_root=root))

            rot = lm.rotateAnalysis(a_dir, min_epoch=2, projects_root=root)
            self.assertIsNotNone(rot)
            assert rot is not None
            self.assertFalse((a_dir / "analysis.md").exists())
            self.assertTrue(
                rot["archived_rel"].endswith("_legacy_archive/analysis_epoch1_aabbcc112233.md"),
                rot["archived_rel"],
            )
            self.assertTrue((root / rot["archived_rel"]).is_file())

    def test_rotateLayerBPair(self) -> None:
        """Rotate paired summary.md + details.md while promoting legacy Layer-A."""
        lm = corpus.LegacyMigrator
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            # Case 1: Legacy Layer-A summary.md + stale v11 details.md -> promotes summary, rotates details.
            d_leg = root / "qs" / "data" / "analysis" / "c_leg"
            d_leg.mkdir(parents=True, exist_ok=True)
            (d_leg / "summary.md").write_text(
                "# Legacy Layer A\n- **layer_a_epoch:** 1\n\n[RECORDS_JSONL]\n{}\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            (d_leg / "details.md").write_text(
                "# Details\n- **project_version:** 11\n- **layer_b_epoch:** 1\n- **prompt_sha12:** 111122223333\n",
                encoding="utf-8",
            )
            r1 = lm.rotateLayerBPair(d_leg, target_version=12, projects_root=root)
            self.assertIsNotNone(r1)
            assert r1 is not None
            self.assertTrue((d_leg / "analysis.md").is_file())
            self.assertFalse((d_leg / "summary.md").exists())
            self.assertFalse((d_leg / "details.md").exists())
            self.assertEqual(r1["archived_summary_rel"], "")

            # Case 2: 5-file item with v12 epoch-1 summary.md + details.md -> rotates both on epoch 2.
            (d_leg / "summary.md").write_text(
                "# Brief\n- **project_version:** 12\n- **layer_b_epoch:** 1\n- **prompt_sha12:** 444455556666\n",
                encoding="utf-8",
            )
            (d_leg / "details.md").write_text(
                "# Details\n- **project_version:** 12\n- **layer_b_epoch:** 1\n- **prompt_sha12:** 444455556666\n",
                encoding="utf-8",
            )
            r2 = lm.rotateLayerBPair(d_leg, target_version=12, min_epoch=2, projects_root=root)
            self.assertIsNotNone(r2)
            assert r2 is not None
            self.assertTrue((d_leg / "analysis.md").is_file())
            self.assertFalse((d_leg / "summary.md").exists())
            self.assertFalse((d_leg / "details.md").exists())
            self.assertTrue((root / r2["archived_rel"]).is_file())
            self.assertTrue((root / r2["archived_summary_rel"]).is_file())

    def test_hasRecordsLayerA(self) -> None:
        """Prefer analysis.md over zero-JSONL summary.md for RECORDS_JSONL."""
        lm = corpus.LegacyMigrator
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp).resolve() / "item"
            d.mkdir()
            (d / "analysis.md").write_text("# A\n[RECORDS_JSONL]\n{}\n[/RECORDS_JSONL]\n", "utf-8")
            (d / "summary.md").write_text("# Brief without JSONL\n", "utf-8")
            self.assertTrue(lm.hasRecordsLayerA(d))
            self.assertTrue(lm.hasValidLayerA(d))


if __name__ == "__main__":
    unittest.main()
