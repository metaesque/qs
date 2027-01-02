#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.corpus.HcipWaveChainer."""

import argparse
import contextlib
import importlib
import io
import json
from pathlib import Path
import sys
import tempfile
from typing import Any, Sequence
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
from mxy.qs.takeout.gemini import corpus, model, store  # noqa: E402  # HcipRubricPacker, HcipWaveChainer, Chat, Prompt, Response, Turn, IntermediaryStore

_HCIP_PROMPT = (
    "Evaluate behind-the-meter 800 VDC microgrid busway sizing and Venlo "
    "50C waste-heat rejection margins across Phase 1 pods."
)
_HCIP_RESP = (
    "Verified dual-ring 800 VDC busway dispatch at 2.5 MW per hall with "
    "closed-loop Venlo thermal buffer balance and N+1 feeder isolation."
)


class _FakeHttpResp:
    """Minimal context-manager HTTP response stub for urlopen_fn tests."""

    def __init__(self, body: str = '{"ok": true}') -> None:
        """Bind encoded UTF-8 response payload."""
        self._raw = body.encode("utf-8")
        self.status = 200

    def read(self) -> bytes:
        """Return response body bytes."""
        return self._raw

    def __enter__(self) -> "_FakeHttpResp":
        """Enter context manager."""
        return self

    def __exit__(self, *_exc: object) -> None:
        """Exit context manager."""
        return None


class TestHcipWaveChainer(unittest.TestCase):
    """Verify HCIP sensitivity filtering, non-truncated waves, and stage-next."""

    @staticmethod
    def _seedWorkspace(tmp: str) -> qs.Paths:
        """Create isolated workspace with governance, HCIP baseline, and rubrics."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for proj in ("qs", "hcip"):
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / proj / sub).mkdir(parents=True, exist_ok=True)
        p_dir = root / "config" / "prompts"
        (p_dir / "profiles").mkdir(parents=True, exist_ok=True)
        (p_dir / "snippets").mkdir(parents=True, exist_ok=True)
        (root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
        (p_dir / "profiles" / "gemini_web.md").write_text("# Web\n", encoding="utf-8")
        (root / "hcip" / "docs" / "AGENTS.md").write_text("# HCIP\n", encoding="utf-8")
        (root / "hcip" / "data" / "hcip_llm_v12.md").write_text("# Baseline v12\n", encoding="utf-8")
        (p_dir / "corpus_chat_summary_turn1_v11.md").write_text("Layer A Rubric\n", encoding="utf-8")
        (p_dir / "corpus_chat_details_turn2_v11.md").write_text("Layer B Rubric\n", encoding="utf-8")
        for rel in corpus.HcipRubricPacker.SNIPPET_RELS:
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(f"Rubric {dst.name}\n", encoding="utf-8")
        return qs.Paths(projectsRoot=root, environ={})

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

    def test_isTainted(self) -> None:
        """Detect [X] and /x markers across prompt, response, and title."""
        wc = corpus.HcipWaveChainer
        clean = self._makeChat("c_ok", "hcip: 800 VDC Busway", [(_HCIP_PROMPT, _HCIP_RESP)])
        self.assertEqual(wc.isTainted(clean), (False, []))

        t_x = self._makeChat("c_x", "hcip: Note", [("Plan loop.\n[X] Private note", _HCIP_RESP)])
        self.assertTrue(wc.isTainted(t_x)[0])

        t_s = self._makeChat("c_s", "hcip: Note", [(_HCIP_PROMPT, "/x Candid reply")])
        self.assertTrue(wc.isTainted(t_s)[0])

    def test_filterHcipChats(self) -> None:
        """Keep clean HCIP chats, exclude duds/non-hcip, and quarantine [X]/'/x'."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            istore.upsertChats([
                self._makeChat("hcip_clean", "hcip: Venlo Loop", [(_HCIP_PROMPT, _HCIP_RESP)]),
                self._makeChat("hcip_dud", "hcip: Aborted Stub", [("800 VDC.", "OK.")]),
                self._makeChat("hcip_x", "hcip: Mixed", [("[X] Private note", _HCIP_RESP)]),
                self._makeChat("hcip_slash", "hcip: Reflection", [("/x Secret note", _HCIP_RESP)]),
                self._makeChat(
                    "qs_dev",
                    "qs: Parser fix",
                    [("Fix mxy.qs takeout parser watermarks.", "Updated Tier1Store watermarks cleanly.")],
                ),
                self._makeChat(
                    "personal_1",
                    "Trail Hike",
                    [("Recommend a canyon waterfall hike.", "Silver Falls Trail of Ten Falls.")],
                ),
            ])
            res = corpus.HcipWaveChainer.filterHcipChats(paths)
            self.assertEqual([c.chat_id for c, _ in res["selected"]], ["hcip_clean"])
            self.assertEqual(res["skipped_counts"]["excluded_sensitive"], 2)
            self.assertEqual(res["skipped_counts"]["excluded_dud"], 1)
            self.assertEqual(res["excluded_sensitive_ids"], ["hcip_slash", "hcip_x"])

            with_duds = corpus.HcipWaveChainer.filterHcipChats(paths, include_duds=True)
            self.assertEqual(
                sorted(c.chat_id for c, _ in with_duds["selected"]),
                ["hcip_clean", "hcip_dud"],
            )

            forced = corpus.HcipWaveChainer.filterHcipChats(
                paths, chat_ids=["hcip_x"], include_duds=True
            )
            self.assertEqual(forced["selected"], [])
            self.assertEqual(forced["skipped_counts"]["excluded_sensitive"], 1)

    def test_buildWaves_layers(self) -> None:
        """Export transcript/conversation, attach rubrics, and chain Layer A -> B."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            istore.upsertChats([
                self._makeChat("hcip_a", "hcip: 800 VDC Ring", [(_HCIP_PROMPT, _HCIP_RESP)]),
                self._makeChat("hcip_b", "hcip: BRID Turnout", [(_HCIP_PROMPT, _HCIP_RESP)]),
            ])
            b_dir = paths.chatAnalysisDir("hcip_b")
            b_dir.mkdir(parents=True, exist_ok=True)
            (b_dir / "analysis.md").write_text(
                "# Layer A\n- layer_a_epoch: 1\n[RECORDS_JSONL]\n{\"kind\":\"MEM\"}\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )

            rep = corpus.HcipWaveChainer.buildWaves(paths, version=12)
            self.assertEqual(rep["hcip_chat_count"], 2)
            self.assertEqual(rep["pending_layer_a_count"], 1)
            self.assertEqual(rep["ready_layer_b_count"], 1)
            self.assertEqual(len(rep["layer_a_waves"]), 1)
            self.assertEqual(len(rep["layer_b_waves"]), 1)
            self.assertTrue(rep["all_caps_ok"])

            la_w = rep["layer_a_waves"][0]
            lb_w = rep["layer_b_waves"][0]
            self.assertIn("qs/data/bundles/hcip_chat_rubric_layer_a.md", la_w["context_files"])
            self.assertIn("qs/data/bundles/hcip_chat_rubric_layer_b.md", lb_w["context_files"])
            self.assertIn("hcip/data/hcip_llm_v12.md", lb_w["context_files"])
            self.assertTrue((paths.chatAnalysisDir("hcip_a") / "transcript.md").is_file())
            self.assertTrue((paths.chatAnalysisDir("hcip_a") / "conversation.md").is_file())

    def test_buildWaves_megachat(self) -> None:
        """Split >185 KB transcripts losslessly and keep >180 KB Layer-B verbatim."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            big_turns = [
                (
                    f"hcip 800 VDC turn {i} " + ("busway " * 1800),
                    f"CANARY_T{i:02d}_END " + ("thermal " * 1800),
                )
                for i in range(1, 10)
            ]
            istore.upsertChats([
                self._makeChat("mega_la", "hcip: Mega Transcript", big_turns),
                self._makeChat("mega_lb", "hcip: Mega Layer-B", [(_HCIP_PROMPT, _HCIP_RESP)]),
            ])
            lb_dir = paths.chatAnalysisDir("mega_lb")
            lb_dir.mkdir(parents=True, exist_ok=True)
            big_ana = (
                "# Layer A\n"
                + ("Detailed forensic analysis paragraph with exact figures.\n" * 3400)
                + "[RECORDS_JSONL]\n{\"kind\":\"MEM\"}\n[/RECORDS_JSONL]\nTAIL_CANARY_LB\n"
            )
            (lb_dir / "analysis.md").write_text(big_ana, encoding="utf-8")

            rep = corpus.HcipWaveChainer.buildWaves(paths, version=12)
            la_packs = "".join(
                (paths.projects_root / w["wave_pack_rel"]).read_text(encoding="utf-8")
                for w in rep["layer_a_waves"]
            )
            for i in range(1, 10):
                needle = f"CANARY_T{i:02d}_END"
                self.assertTrue(needle in la_packs, f"Missing {needle} in split parts")

            lb_w = rep["layer_b_waves"][0]
            lb_pack = (paths.projects_root / lb_w["wave_pack_rel"]).read_text(encoding="utf-8")
            self.assertTrue("TAIL_CANARY_LB" in lb_pack, "Truncated Layer-B analysis.md")
            self.assertTrue(rep["all_caps_ok"])

    def test_buildWaves_cached(self) -> None:
        """Serve warm --status from cache with zero reloads and filter stubs."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            istore.upsertChats([
                self._makeChat("hcip_hum", "hcip: Venlo Heat", [(_HCIP_PROMPT, _HCIP_RESP)]),
                self._makeChat(
                    "hcip_stub",
                    "hcip: Turn-1 Recon",
                    [("# Sprint HCIP-SYNC: Sync\nRun Turn-1 Recon.", "[READ]\nhcip/Makefile\n[/READ]\n")],
                ),
            ])
            cold = corpus.HcipWaveChainer.buildWaves(
                paths, version=12, materialize=False, dry_run=True
            )
            self.assertEqual(cold["hcip_chat_count"], 1)
            self.assertEqual(cold["cache_misses"], 2)
            self.assertEqual(cold["skipped_counts"]["excluded_sprint_stub"], 1)
            self.assertEqual([c["chat_id"] for c in cold["chats"]], ["hcip_hum"])

            reloads: list[list[str]] = []

            def _noLoad(_p: Any, _a: Any, cids: Sequence[str]) -> Sequence[Any]:
                reloads.append(list(cids))
                return []

            warm = corpus.HcipWaveChainer.buildWaves(
                paths, version=12, materialize=False, dry_run=True, load_chats_fn=_noLoad
            )
            self.assertEqual(reloads, [])
            self.assertEqual(warm["cache_hits"], 2)
            self.assertEqual(warm["cache_misses"], 0)
            self.assertEqual([c["chat_id"] for c in warm["chats"]], ["hcip_hum"])

            with_stubs = corpus.HcipWaveChainer.buildWaves(
                paths, version=12, include_sprints=True, materialize=False,
                dry_run=True, load_chats_fn=_noLoad,
            )
            self.assertEqual(reloads, [])
            self.assertEqual(
                sorted(c["chat_id"] for c in with_stubs["chats"]),
                ["hcip_hum", "hcip_stub"],
            )

    def test_stageNext(self) -> None:
        """Advance wave cursor across online dispatches and retry when offline."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            istore.upsertChats([
                self._makeChat("c_la", "hcip: Solar Array", [(_HCIP_PROMPT, _HCIP_RESP)]),
                self._makeChat("c_lb", "hcip: Venlo Heat", [(_HCIP_PROMPT, _HCIP_RESP)]),
            ])
            lb_dir = paths.chatAnalysisDir("c_lb")
            lb_dir.mkdir(parents=True, exist_ok=True)
            (lb_dir / "analysis.md").write_text(
                "# Layer A\n[RECORDS_JSONL]\n{\"kind\":\"MEM\"}\n[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )

            def _offline(*_a: object, **_k: object) -> object:
                raise OSError("connection refused")

            r_off = corpus.HcipWaveChainer.stageNext(paths, version=12, urlopen_fn=_offline)
            self.assertFalse(r_off["staged"])
            self.assertFalse(r_off["dispatch"]["ok"])
            self.assertTrue("connection refused" in r_off["dispatch"]["error"])
            self.assertEqual(r_off["selected_wave"]["sprint_id"], "hcip-la-w01")

            seen_reqs: list[object] = []

            def _online(req: object, **_k: object) -> _FakeHttpResp:
                seen_reqs.append(req)
                return _FakeHttpResp('{"ok": true, "queued": 1}')

            r1 = corpus.HcipWaveChainer.stageNext(paths, version=12, urlopen_fn=_online)
            self.assertTrue(r1["staged"])
            self.assertEqual(r1["selected_wave"]["sprint_id"], "hcip-la-w01")

            r2 = corpus.HcipWaveChainer.stageNext(paths, version=12, urlopen_fn=_online)
            self.assertTrue(r2["staged"])
            self.assertEqual(r2["selected_wave"]["sprint_id"], "hcip-lb-v12-w01")
            self.assertEqual(len(seen_reqs), 2)

    def test_runCli(self) -> None:
        """Execute --status (read-only), --preflight, and --stage-next via CLI."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            istore.upsertChats([
                self._makeChat("cli_hcip", "hcip: Microgrid", [(_HCIP_PROMPT, _HCIP_RESP)]),
                self._makeChat("cli_sens", "hcip: Tainted", [("[X] Private", _HCIP_RESP)]),
            ])
            parser = argparse.ArgumentParser()
            corpus.HcipWaveChainer.configureParser(parser.add_subparsers(dest="cmd"))

            st_buf = io.StringIO()
            with contextlib.redirect_stdout(st_buf):
                rc_s = corpus.HcipWaveChainer.runCli(
                    paths, parser.parse_args(["hcip-waves", "--status"])
                )
            self.assertEqual(rc_s, 0)
            st_out = st_buf.getvalue()
            self.assertTrue("[HCIP-WAVES STATUS]" in st_out)
            self.assertTrue("SensExcl=1" in st_out)
            self.assertFalse((paths.chatAnalysisDir("cli_hcip") / "transcript.md").exists())

            pf_buf = io.StringIO()
            with contextlib.redirect_stdout(pf_buf):
                rc_p = corpus.HcipWaveChainer.runCli(
                    paths,
                    parser.parse_args(["hcip-waves", "--preflight", "--target-version", "12", "--json"]),
                )
            self.assertEqual(rc_p, 0)
            pf_doc = json.loads(pf_buf.getvalue())
            self.assertEqual(pf_doc["hcip_chat_count"], 1)
            self.assertEqual(len(pf_doc["layer_a_waves"]), 1)

            sg_buf = io.StringIO()
            with contextlib.redirect_stdout(sg_buf):
                rc_g = corpus.HcipWaveChainer.runCli(
                    paths,
                    parser.parse_args(["hcip-waves", "--stage-next", "--target-version", "12"]),
                    urlopen_fn=lambda *_a, **_k: _FakeHttpResp('{"ok": true}'),
                )
            self.assertEqual(rc_g, 0)
            self.assertTrue("[STAGE-NEXT] Queued hcip-la-w01" in sg_buf.getvalue())

    def test_runCli_progress(self) -> None:
        """Emit live ProgressReporter lines to stderr on cold --status only."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            istore = store.IntermediaryStore(paths, "wade")
            istore.upsertChats([
                self._makeChat("prog_hcip", "hcip: Microgrid", [(_HCIP_PROMPT, _HCIP_RESP)]),
            ])
            parser = argparse.ArgumentParser()
            corpus.HcipWaveChainer.configureParser(parser.add_subparsers(dest="cmd"))

            out_c, err_c = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out_c), contextlib.redirect_stderr(err_c):
                rc_c = corpus.HcipWaveChainer.runCli(
                    paths, parser.parse_args(["hcip-waves", "--status"])
                )
            self.assertEqual(rc_c, 0)
            self.assertTrue(len(err_c.getvalue()) > 0, "Expected cold stderr progress")

            out_j, err_j = io.StringIO(), io.StringIO()
            corpus.HcipWaveCache.cachePath(paths).unlink()
            with contextlib.redirect_stdout(out_j), contextlib.redirect_stderr(err_j):
                rc_j = corpus.HcipWaveChainer.runCli(
                    paths, parser.parse_args(["hcip-waves", "--status", "--json"])
                )
            self.assertEqual(rc_j, 0)
            self.assertEqual(err_j.getvalue(), "")
            self.assertEqual(json.loads(out_j.getvalue())["hcip_chat_count"], 1)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps HcipWaveChainer cleanly."""
        importlib.import_module("mxy.qs.takeout.gemini.corpus.HcipWaveChainer")
        self.assertTrue(isinstance(corpus.HcipWaveChainer, type))


if __name__ == "__main__":
    unittest.main()
