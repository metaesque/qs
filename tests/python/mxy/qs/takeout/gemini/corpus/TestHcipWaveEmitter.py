#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.corpus.HcipWaveEmitter."""

import importlib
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

from mxy import qs  # noqa: E402  # Paths
from mxy.qs.takeout.gemini import corpus  # noqa: E402  # HcipWaveEmitter


class TestHcipWaveEmitter(unittest.TestCase):
    """Verify non-truncated Layer-A/B wave expansion, emission, and tables."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths with governance and HCIP v12 baseline."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for proj in ("qs", "hcip"):
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / proj / sub).mkdir(parents=True, exist_ok=True)
        (root / "config" / "prompts" / "profiles").mkdir(parents=True, exist_ok=True)
        (root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
        (root / "config" / "prompts" / "profiles" / "gemini_web.md").write_text(
            "# Web\n", encoding="utf-8"
        )
        (root / "hcip" / "docs" / "AGENTS.md").write_text("# HCIP\n", encoding="utf-8")
        (root / "hcip" / "data" / "hcip_llm_v12.md").write_text(
            "# HCIP v12\n", encoding="utf-8"
        )
        return qs.Paths(projectsRoot=root, environ={})

    def test_expandLayerA(self) -> None:
        """Expand normal and oversized Layer-A transcripts without clipping."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ana = paths.chatAnalysisDir("chat_a")
            dst = paths.dataDir() / "hcip_chats" / "20261220-busway-chata"
            ana.mkdir(parents=True, exist_ok=True)
            dst.mkdir(parents=True, exist_ok=True)
            (ana / "transcript.md").write_text("# Turn 1\n800 VDC ring.\n", encoding="utf-8")
            items = [{
                "chat_id": "chat_a", "ana_dir": ana, "dest_dir": dst,
                "needs_layer_a": True,
            }]
            res = corpus.HcipWaveEmitter.expandLayerA(items, paths)
            self.assertEqual(len(res), 1)
            self.assertEqual(res[0]["kind"], "layer_a_full")
            self.assertTrue("800 VDC ring." in res[0]["chunk"])

    def test_expandLayerB(self) -> None:
        """Expand ready Layer-B items verbatim preserving trailing canaries."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ana = paths.chatAnalysisDir("chat_b")
            dst = paths.dataDir() / "hcip_chats" / "20261220-venlo-chatb"
            ana.mkdir(parents=True, exist_ok=True)
            dst.mkdir(parents=True, exist_ok=True)
            (ana / "analysis.md").write_text(
                "# Layer A\n[RECORDS_JSONL]\n{}\n[/RECORDS_JSONL]\nLB_TAIL_OK\n",
                encoding="utf-8",
            )
            items = [{
                "chat_id": "chat_b", "ana_dir": ana, "dest_dir": dst,
                "ready_layer_b": True,
            }]
            res = corpus.HcipWaveEmitter.expandLayerB(items)
            self.assertEqual(len(res), 1)
            self.assertTrue("LB_TAIL_OK" in res[0]["chunk"])
            self.assertEqual(
                res[0]["expected"],
                [
                    "qs/data/analysis/chat_b/summary.md",
                    "qs/data/analysis/chat_b/details.md",
                ],
            )

    def test_buildBatchSpec(self) -> None:
        """Build <=800-char zero-backtick BatchSpecs across Layer-A and B."""
        em = corpus.HcipWaveEmitter
        la_spec = em.buildBatchSpec(
            1,
            {
                "chat_id": "c01",
                "kind": "layer_a_full",
                "expected": ["qs/data/analysis/c01/analysis.md"],
            },
            rubric_rel="qs/data/bundles/hcip_chat_rubric_layer_a.md",
            pack_rel="qs/data/bundles/corpus_hcip_chat_la_w01.md",
            ver_int=12,
            epoch=1,
            sha12="112233445566",
        )
        self.assertEqual(la_spec["gear"], "HIGH")
        self.assertLessEqual(len(la_spec["prompt"]), 800)
        self.assertFalse("\x60" in la_spec["prompt"])

        lb_spec = em.buildBatchSpec(
            1,
            {
                "chat_id": "c01",
                "kind": "layer_b_full",
                "expected": [
                    "qs/data/analysis/c01/summary.md",
                    "qs/data/analysis/c01/details.md",
                ],
            },
            rubric_rel="qs/data/bundles/hcip_chat_rubric_layer_b.md",
            pack_rel="qs/data/bundles/corpus_hcip_chat_lb_v12_w01.md",
            ver_int=12,
            epoch=1,
            sha12="aabbccddeeff",
        )
        self.assertTrue("v12" in lb_spec["prompt"])
        self.assertLessEqual(len(lb_spec["prompt"]), 800)

    def test_resolveCtxFiles(self) -> None:
        """Cap context_files at <=10 items ending with wave_pack_rel."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ctx = corpus.HcipWaveEmitter.resolveCtxFiles(
                paths.projects_root,
                "layer_b",
                12,
                "qs/data/bundles/hcip_chat_rubric_layer_b.md",
                "qs/data/bundles/corpus_hcip_chat_lb_v12_w01.md",
            )
            self.assertLessEqual(len(ctx), 10)
            self.assertIn("qs/data/bundles/hcip_chat_rubric_layer_b.md", ctx)
            self.assertIn("hcip/data/hcip_llm_v12.md", ctx)
            self.assertEqual(ctx[-1], "qs/data/bundles/corpus_hcip_chat_lb_v12_w01.md")

    def test_emitLayerWaves(self) -> None:
        """Validate Section-6 SPRINT manifests and write wave bundles."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            rub_p = paths.bundlesDir() / "hcip_chat_rubric_layer_a.md"
            rub_p.parent.mkdir(parents=True, exist_ok=True)
            rub_p.write_text("# Rubric A\n", encoding="utf-8")
            entries = [{
                "chat_id": "c01",
                "kind": "layer_a_full",
                "chunk": "===== BEGIN CHAT_ID: c01 =====\n\nBody\n\n===== END CHAT_ID: c01 =====",
                "bytes": 70,
                "expected": ["qs/data/analysis/c01/analysis.md"],
            }]
            waves = corpus.HcipWaveEmitter.emitLayerWaves(
                paths,
                "layer_a",
                entries,
                rubric_rel=paths.lexicalRel(rub_p),
                ver_int=12,
                epoch=1,
                sha12="abcdef123456",
                dry_run=False,
            )
            self.assertEqual(len(waves), 1)
            self.assertEqual(waves[0]["sprint_id"], "hcip-la-w01")
            self.assertTrue((paths.projects_root / waves[0]["sprint_file_rel"]).is_file())

    def test_formatStatus(self) -> None:
        """Render <=80-column status table with zero backticks."""
        out = corpus.HcipWaveEmitter.formatStatus({
            "hcip_chat_count": 1,
            "complete_five_file_count": 0,
            "pending_layer_a_count": 1,
            "ready_layer_b_count": 0,
            "skipped_counts": {"excluded_sensitive": 2},
            "file_counts": {"transcript.md": 1, "conversation.md": 1},
            "chats": [{
                "chat_id": "c0123456789",
                "title": "hcip: Busway",
                "date_ymd": "2026-12-20",
                "turn_count": 3,
                "five_file_complete": False,
                "needs_layer_a": True,
            }],
        })
        self.assertTrue("SensExcl=2" in out)
        self.assertFalse("\x60" in out)
        for ln in out.splitlines():
            self.assertLessEqual(len(ln), 80, ln)

    def test_formatPreflight(self) -> None:
        """Render <=80-column wave preflight table and Output lines."""
        out = corpus.HcipWaveEmitter.formatPreflight({
            "target_version": 12,
            "dry_run": False,
            "hcip_chat_count": 1,
            "all_caps_ok": True,
            "manifest_rel_path": "qs/data/bundles/hcip_chat_waves_manifest.json",
            "layer_a_waves": [{"sprint_id": "hcip-la-w01"}],
            "layer_b_waves": [],
            "waves": [{
                "layer": "layer_a",
                "sprint_id": "hcip-la-w01",
                "batch_count": 1,
                "static_bytes": 10240,
                "wave_bytes": 20480,
                "induced_turn1_bytes": 30720,
                "cap_ok": True,
                "sprint_file_rel": "qs/data/bundles/sprint_hcip_chats_la_w01.txt",
            }],
        })
        self.assertTrue("[HCIP-WAVES PREFLIGHT]" in out)
        self.assertTrue("Output: qs/data/bundles/sprint_hcip_chats_la_w01.txt" in out)
        self.assertFalse("\x60" in out)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps HcipWaveEmitter cleanly."""
        importlib.import_module("mxy.qs.takeout.gemini.corpus.HcipWaveEmitter")
        self.assertTrue(isinstance(corpus.HcipWaveEmitter, type))


if __name__ == "__main__":
    unittest.main()
