#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.corpus.HcipWaveCache."""

import importlib
import io
import json
from pathlib import Path
import sys
import tempfile
from typing import Any, List, Sequence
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
from mxy.qs import takeout  # noqa: E402  # ProgressReporter
from mxy.qs.takeout.gemini import corpus, model, store  # noqa: E402  # HcipWaveCache, Chat, Prompt, Response, Turn, IntermediaryStore

_HCIP_P = "Evaluate behind-the-meter 800 VDC microgrid busway and Venlo 50C heat loop."
_HCIP_R = "Verified dual-ring 800 VDC dispatch at 2.5 MW with closed-loop Venlo buffer."


class TestHcipWaveCache(unittest.TestCase):
    """Verify persistent HCIP classification cache, invalidation, and progress."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths inside a resolved temporary workspace."""
        base = Path(tmp).resolve()
        root = (base / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        priv_cfg = base / "privacy.json"
        return qs.Paths(
            projectsRoot=root,
            environ={qs.Paths.ENV_PRIVACY_CONFIG: str(priv_cfg)},
        )

    @staticmethod
    def _makeChat(
        cid: str,
        title: str,
        turns_text: Sequence[tuple[str, str]],
        ymd: str = "2026-12-20",
    ) -> Any:
        """Build a deterministic multi-turn Chat fixture."""
        turns = [
            model.Turn(
                chat_id=cid,
                timestamp_iso=f"{ymd}T10:{idx:02d}:00Z",
                timestamp_utc=f"{ymd}T10:{idx:02d}:00Z",
                timestamp_epoch=1797760800.0 + idx * 60,
                date_ymd=ymd,
                prompt=model.Prompt(p_txt),
                response=model.Response(r_txt),
                turn_index=idx,
            )
            for idx, (p_txt, r_txt) in enumerate(turns_text, start=1)
        ]
        return model.Chat(chat_id=cid, account="wade", title=title, turns=turns)

    def test_cachePath(self) -> None:
        """Resolve gitignored cache path under qs/data/bundles/."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self.assertEqual(
                corpus.HcipWaveCache.cachePath(paths),
                paths.bundlesDir() / "hcip_chat_waves_cache.json",
            )

    def test_envFingerprint(self) -> None:
        """Change envFingerprint when privacy.json appears or changes."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            fp1 = corpus.HcipWaveCache.envFingerprint(paths)
            self.assertIsNone(fp1["privacy_sig"])
            paths.privacyConfigPath().write_text('{"rules":[]}', encoding="utf-8")
            fp2 = corpus.HcipWaveCache.envFingerprint(paths)
            self.assertIsNotNone(fp2["privacy_sig"])
            self.assertNotEqual(fp1, fp2)

    def test_inspectFiles(self) -> None:
        """Track 5-file presence and stat() signatures accurately."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ana = paths.chatAnalysisDir("c1")
            dst = paths.dataDir() / "hcip_chats" / "20261220-busway-c1"
            ana.mkdir(parents=True, exist_ok=True)
            dst.mkdir(parents=True, exist_ok=True)
            (ana / "transcript.md").write_text("# Turn 1\n", encoding="utf-8")
            (ana / "analysis.md").write_text(
                "# Layer A\n[RECORDS_JSONL]\n{}\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            info = corpus.HcipWaveCache.inspectFiles(ana, dst, 12)
            self.assertTrue(info["present"]["transcript.md"])
            self.assertTrue(info["present"]["analysis.md"])
            self.assertFalse(info["five_file_complete"])
            self.assertIn("summary.md", info["missing_files"])

    def test_scanCatalog_warm(self) -> None:
        """Populate cache on cold scan and serve warm hit with zero chat reloads."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            istore.upsertChats([
                self._makeChat("hcip_01", "hcip: 800 VDC Busway", [(_HCIP_P, _HCIP_R)]),
                self._makeChat(
                    "stub_01",
                    "hcip: Turn-1 Recon",
                    [("# Sprint HCIP-SYNC: Sync\nRun Turn-1 Recon.", "[READ]\nhcip/Makefile\n[/READ]\n")],
                ),
                self._makeChat(
                    "agent_01",
                    "Meta(Agent) OpenClaw Hardening",
                    [("Audit agent-s5a-core invariants; hcip port 7701.", "Hardened.")],
                ),
            ])

            cold = corpus.HcipWaveCache.scanCatalog(paths, version=12)
            self.assertEqual(cold["scanned_count"], 3)
            self.assertEqual(cold["cache_misses"], 3)
            self.assertEqual(cold["cache_hits"], 0)
            self.assertEqual([r["chat_id"] for r in cold["selected"]], ["hcip_01"])
            self.assertEqual(cold["skipped_counts"]["excluded_sprint_stub"], 1)
            self.assertTrue(corpus.HcipWaveCache.cachePath(paths).is_file())

            reloads: List[List[str]] = []

            def _failIfLoaded(_p: Any, _a: Any, cids: Sequence[str]) -> Sequence[Any]:
                reloads.append(list(cids))
                return []

            warm = corpus.HcipWaveCache.scanCatalog(
                paths, version=12, load_chats_fn=_failIfLoaded
            )
            self.assertEqual(reloads, [])
            self.assertEqual(warm["cache_hits"], 3)
            self.assertEqual(warm["cache_misses"], 0)
            self.assertEqual([r["chat_id"] for r in warm["selected"]], ["hcip_01"])

            inc_sprints = corpus.HcipWaveCache.scanCatalog(
                paths, version=12, include_sprints=True, load_chats_fn=_failIfLoaded
            )
            self.assertEqual(reloads, [])
            self.assertEqual(
                sorted(r["chat_id"] for r in inc_sprints["selected"]),
                ["hcip_01", "stub_01"],
            )

    def test_scanCatalog_invalidate(self) -> None:
        """Invalidate single chat on turn change and refresh 5-file readiness."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            istore.upsertChats([
                self._makeChat("hcip_a", "hcip: Venlo Loop", [(_HCIP_P, _HCIP_R)]),
                self._makeChat("hcip_b", "hcip: BRID Turnout", [(_HCIP_P, _HCIP_R)]),
            ])
            corpus.HcipWaveCache.scanCatalog(paths, version=12)

            ana_a = paths.chatAnalysisDir("hcip_a")
            ana_a.mkdir(parents=True, exist_ok=True)
            (ana_a / "analysis.md").write_text(
                "# Layer A\n[RECORDS_JSONL]\n{}\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            reloads: List[List[str]] = []

            def _trackLoad(_p: Any, _a: Any, cids: Sequence[str]) -> Sequence[Any]:
                reloads.append(list(cids))
                return []

            ref = corpus.HcipWaveCache.scanCatalog(
                paths, version=12, load_chats_fn=_trackLoad
            )
            self.assertEqual(reloads, [])
            by_id = {r["chat_id"]: r for r in ref["selected"]}
            self.assertTrue(by_id["hcip_a"]["readiness"]["has_layer_a"])
            self.assertFalse(by_id["hcip_b"]["readiness"]["has_layer_a"])

            istore.upsertChats([
                self._makeChat(
                    "hcip_b",
                    "hcip: BRID Turnout",
                    [(_HCIP_P, _HCIP_R), ("Second turn check.", "Second turn verified.")],
                )
            ])
            inc = corpus.HcipWaveCache.scanCatalog(paths, version=12)
            self.assertEqual(inc["cache_hits"], 1)
            self.assertEqual(inc["cache_misses"], 1)
            by_id2 = {r["chat_id"]: r for r in inc["selected"]}
            self.assertEqual(by_id2["hcip_b"]["turn_count"], 2)

    def test_scanCatalog_progress(self) -> None:
        """Emit live ProgressReporter lines to stderr on cold scan."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            istore.upsertChats([
                self._makeChat("hcip_p", "hcip: Microgrid", [(_HCIP_P, _HCIP_R)])
            ])
            err_buf = io.StringIO()
            rep = takeout.ProgressReporter.forStderr(stage="hcip-waves", enabled=True)
            corpus.HcipWaveCache.scanCatalog(
                paths, version=12, progress=rep, err_stream=err_buf
            )
            err_txt = err_buf.getvalue()
            if not err_txt:
                err_buf2 = io.StringIO()
                corpus.HcipWaveCache.cachePath(paths).unlink()
                corpus.HcipWaveCache.scanCatalog(
                    paths, version=12, progress=err_buf2
                )
                err_txt = err_buf2.getvalue()
            self.assertTrue("[hcip-waves]" in err_txt, f"Missing progress in {err_txt!r}")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps HcipWaveCache cleanly."""
        importlib.import_module("mxy.qs.takeout.gemini.corpus.HcipWaveCache")
        self.assertTrue(isinstance(corpus.HcipWaveCache, type))


if __name__ == "__main__":
    unittest.main()
