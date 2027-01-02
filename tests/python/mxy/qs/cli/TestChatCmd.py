#!/usr/bin/env python3
"""Unit tests for mxy.qs.cli.ChatCmd."""

import argparse
import contextlib
import importlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import cli  # noqa: E402  # ChatCmd, QsCli
from mxy.qs.takeout.gemini import corpus, model, store  # noqa: E402  # HcipRubricPacker, Chat, Prompt, Response, Turn, GeminiStream, IntermediaryStore


class TestChatCmd(unittest.TestCase):
    """Verify qs chat subcommand parsing, listing, stats, search, bundle, html."""

    @staticmethod
    def _seedWorkspace(tmp: str) -> qs.Paths:
        """Seed one isolated 2-turn Gemini snapshot and ingest into Tier-2 chats/."""
        base = Path(tmp).resolve()
        root = base / "projects"
        cas = base / "cas"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, archiveRoot=cas, environ={})
        act_dir = paths.geminiDir("wade", "20261219-100000")
        act_dir.mkdir(parents=True, exist_ok=True)
        (act_dir / "MyActivity.json").write_text(
            json.dumps(
                [
                    {
                        "header": "Gemini Apps",
                        "title": "Prompted Inspect turbine telemetry and thermal efficiency across both units",
                        "time": "2026-12-19T10:00:00.000Z",
                        "safeHtmlItem": [
                            {
                                "html": (
                                    "<p>Turbine metrics verified across primary heat exchangers "
                                    "with nominal exhaust recovery and pressure drop margins.</p>"
                                )
                            }
                        ],
                        "details": [{"url": "https://gemini.google.com/app/chat01"}],
                    },
                    {
                        "header": "Gemini Apps",
                        "title": "Prompted Summarize the next commissioning milestone for the turbine loop",
                        "time": "2026-12-19T10:05:00.000Z",
                        "safeHtmlItem": [
                            {
                                "html": (
                                    "<p>Commissioning continues with full-load thermal balancing "
                                    "and sensor calibration checks across the secondary loop.</p>"
                                )
                            }
                        ],
                        "details": [{"url": "https://gemini.google.com/app/chat01"}],
                    },
                ]
            ),
            encoding="utf-8",
        )
        store.GeminiStream(paths=paths, account="wade").ingest(
            snapshot_ids=["20261219-100000"], archive_files=False
        )
        return paths

    def test_configureParser(self) -> None:
        """Register all 16 qs chat subcommands including hcip-waves."""
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="cmd")
        cli.ChatCmd.configureParser(sub)
        for argv, expected in (
            (["chat", "list", "--json"], "list"),
            (["chat", "ls"], "ls"),
            (["chat", "stats", "--top", "5"], "stats"),
            (["chat", "search", "turbine"], "search"),
            (["chat", "inspect", "latest"], "inspect"),
            (["chat", "turn", "latest", "last"], "turn"),
            (["chat", "transcript", "--json"], "transcript"),
            (["chat", "html", "latest", "-o", "out.html", "--open", "--json"], "html"),
            (["chat", "digest", "chat01"], "digest"),
            (["chat", "bundle", "--mode", "compressed"], "bundle"),
            (["chat", "index", "--json"], "index"),
            (["chat", "rename", "chat01", "New", "Title"], "rename"),
            (["chat", "audit-titles"], "audit-titles"),
            (["chat", "classify", "--json"], "classify"),
            (["chat", "export-hcip"], "export-hcip"),
            (["chat", "hcip-waves", "--status"], "hcip-waves"),
        ):
            ns = parser.parse_args(argv)
            self.assertEqual(ns.chat_action, expected, argv)

    def test_runList(self) -> None:
        """List ingested chats in JSON mode via qs chat list."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            parser = argparse.ArgumentParser()
            cli.ChatCmd.configureParser(parser.add_subparsers(dest="cmd"))
            ns = parser.parse_args(["chat", "list", "--json"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.ChatCmd.runList(paths, ns)
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(len(payload["chats"]), 1)

    def test_runStats(self) -> None:
        """Print JSON and text stats summary for discovered account."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            parser = argparse.ArgumentParser()
            cli.ChatCmd.configureParser(parser.add_subparsers(dest="cmd"))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.ChatCmd.runStats(
                    paths, parser.parse_args(["chat", "stats", "--json"])
                )
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(buf.getvalue())["totals"]["chat_count"], 1)

    def test_runSearch(self) -> None:
        """Find matching chat turns via qs chat search regex."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            parser = argparse.ArgumentParser()
            cli.ChatCmd.configureParser(parser.add_subparsers(dest="cmd"))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.ChatCmd.runSearch(
                    paths, parser.parse_args(["chat", "search", "-i", "turbine", "--json"])
                )
            self.assertEqual(rc, 0)
            self.assertGreaterEqual(len(json.loads(buf.getvalue())["matches"]), 1)

    def test_runBundle(self) -> None:
        """Generate compressed chat bundle via qs chat bundle."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            out_file = paths.bundlesDir() / "test_bundle.md"
            parser = argparse.ArgumentParser()
            cli.ChatCmd.configureParser(parser.add_subparsers(dest="cmd"))
            ns = parser.parse_args(["chat", "bundle", "-o", str(out_file)])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.ChatCmd.runBundle(paths, ns, is_digest=False)
            self.assertEqual(rc, 0)
            self.assertTrue(out_file.is_file())

    def test_runTranscript(self) -> None:
        """Export transcript.md files via qs chat transcript --json."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            parser = argparse.ArgumentParser()
            cli.ChatCmd.configureParser(parser.add_subparsers(dest="cmd"))
            ns = parser.parse_args(["chat", "transcript", "--include-duds", "--json"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.ChatCmd.runTranscript(paths, ns)
            self.assertEqual(rc, 0)
            self.assertGreaterEqual(json.loads(buf.getvalue())["exported_count"], 1)

    def test_runIndex(self) -> None:
        """Compile WORKSPACE_CHATS.md and monthly shards via qs chat index."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            parser = argparse.ArgumentParser()
            cli.ChatCmd.configureParser(parser.add_subparsers(dest="cmd"))
            ns = parser.parse_args(["chat", "index", "--json"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.ChatCmd.runIndex(paths, ns)
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(buf.getvalue())["indexed_chat_count"], 1)

    def test_runIndex_shadow(self) -> None:
        """Route WORKSPACE_CHATS.md and turn shards into local shadow dirs."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            cfg_local = paths.projects_root / "config" / "local"
            qs_local = paths.dataDir() / "local"
            cfg_local.mkdir(parents=True, exist_ok=True)
            qs_local.mkdir(parents=True, exist_ok=True)
            parser = argparse.ArgumentParser()
            cli.ChatCmd.configureParser(parser.add_subparsers(dest="cmd"))
            ns = parser.parse_args(["chat", "index", "--json"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.ChatCmd.runIndex(paths, ns)
            self.assertEqual(rc, 0)
            res = json.loads(buf.getvalue())
            self.assertEqual(
                Path(res["root_path"]), cfg_local / "WORKSPACE_CHATS.md"
            )
            self.assertTrue(
                all(
                    Path(p).parent == qs_local for p in res["shard_paths"]
                )
            )

    def test_runRename(self) -> None:
        """Rename a chat in place across mirror, Tier-2, and HeaderCache via CLI."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            parser = argparse.ArgumentParser()
            cli.ChatCmd.configureParser(parser.add_subparsers(dest="cmd"))
            m_store = store.ChatMirrorStore(paths=paths, account="wade")
            m_store.archiveChat(
                {
                    "chat_id": "chat01",
                    "title": "Old Turbine Chat",
                    "turns": [],
                }
            )
            t_dir = m_store.turnMirrorDir("chat01", 1)
            turn_mt = (t_dir / "turn.json").stat().st_mtime_ns
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.ChatCmd.runCli(
                    paths,
                    parser.parse_args(
                        ["chat", "rename", "chat01", "hcip:", "Turbine", "Loop", "--json"]
                    ),
                )
            self.assertEqual(rc, 0)
            res = json.loads(buf.getvalue())
            self.assertTrue(res["ok"])
            self.assertTrue(res["updated"])
            self.assertTrue(res["header_cache_updated"])
            self.assertEqual(res["title"], "hcip: Turbine Loop")
            self.assertGreaterEqual(res["elapsed_ms"], 0.0)
            self.assertEqual((t_dir / "turn.json").stat().st_mtime_ns, turn_mt)

            txt_buf = io.StringIO()
            with contextlib.redirect_stdout(txt_buf):
                rc2 = cli.ChatCmd.runCli(
                    paths,
                    parser.parse_args(["chat", "rename", "chat01", "hcip: Turbine Loop"]),
                )
            self.assertEqual(rc2, 0)
            out = txt_buf.getvalue()
            self.assertTrue("[CHAT-RENAME] UNCHANGED chat01" in out, out[:120])
            self.assertTrue("Output:" in out, out[:120])

    def test_runCli(self) -> None:
        """Dispatch qs chat list and reject unknown chat actions."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            parser = argparse.ArgumentParser()
            cli.ChatCmd.configureParser(parser.add_subparsers(dest="cmd"))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.ChatCmd.runCli(paths, parser.parse_args(["chat", "ls", "--json"]))
            self.assertEqual(rc, 0)
            with self.assertRaises(ValueError):
                cli.ChatCmd.runCli(paths, argparse.Namespace(chat_action="bogus"))

    def test_runCli_html(self) -> None:
        """Render HTML via qs chat html for both chat selectors and JSON paths."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            parser = argparse.ArgumentParser()
            cli.ChatCmd.configureParser(parser.add_subparsers(dest="cmd"))

            buf1 = io.StringIO()
            with contextlib.redirect_stdout(buf1):
                rc1 = cli.ChatCmd.runCli(
                    paths, parser.parse_args(["chat", "html", "chat01", "--json"])
                )
            self.assertEqual(rc1, 0)
            res1 = json.loads(buf1.getvalue())
            out1 = Path(res1["output_path"])
            self.assertTrue(out1.is_file())
            html1 = out1.read_text(encoding="utf-8")
            self.assertTrue("<!doctype html>" in html1, f"Missing doctype in {len(html1)}B")
            self.assertTrue("Turn 1" in html1, f"Missing Turn 1 in {len(html1)}B")

            direct_json = Path(tmp).resolve() / "direct_chat.json"
            direct_json.write_text(
                json.dumps(
                    {
                        "chat_id": "direct01",
                        "title": "Direct JSON Test",
                        "turns": [{"turn_index": 1, "prompt_markdown": "Hi", "response_markdown": "Hello"}],
                    }
                ),
                encoding="utf-8",
            )
            custom_out = Path(tmp).resolve() / "direct.html"
            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = cli.ChatCmd.runCli(
                    paths,
                    parser.parse_args(
                        ["chat", "html", str(direct_json), "-o", str(custom_out), "--json"]
                    ),
                )
            self.assertEqual(rc2, 0)
            self.assertTrue(custom_out.is_file())
            self.assertEqual(json.loads(buf2.getvalue())["chat_id"], "direct01")

    def test_runCli_classify(self) -> None:
        """Dispatch qs chat classify audit and emit 4-bucket JSON summary."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            parser = argparse.ArgumentParser()
            cli.ChatCmd.configureParser(parser.add_subparsers(dest="cmd"))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.ChatCmd.runCli(
                    paths,
                    parser.parse_args(
                        ["chat", "classify", "--account", "wade", "--json"]
                    ),
                )
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["total_chats"], 1)
            self.assertIn("primary_counts", payload)

    @staticmethod
    def _seedWaveWorkspace(tmp: str) -> qs.Paths:
        """Seed clean and [X]/'/x'-tainted HCIP chats plus rubric prompts."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for proj in ("qs", "hcip"):
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / proj / sub).mkdir(parents=True, exist_ok=True)
        p_dir = root / "config" / "prompts"
        (p_dir / "profiles").mkdir(parents=True, exist_ok=True)
        (p_dir / "snippets").mkdir(parents=True, exist_ok=True)
        (root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
        (p_dir / "profiles" / "gemini_web.md").write_text("# Web\n", encoding="utf-8")
        (root / "hcip" / "data" / "hcip_llm_v12.md").write_text("# HCIP v12\n", encoding="utf-8")
        (p_dir / "corpus_chat_summary_turn1_v11.md").write_text("Layer A\n", encoding="utf-8")
        (p_dir / "corpus_chat_details_turn2_v11.md").write_text("Layer B\n", encoding="utf-8")
        for rel in corpus.HcipRubricPacker.SNIPPET_RELS:
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(f"Snippet {dst.name}\n", encoding="utf-8")
        paths = qs.Paths(projectsRoot=root, environ={})
        p_ok = "Evaluate 800 VDC microgrid busway sizing and Venlo 50C heat rejection."
        r_ok = "Verified dual-ring 800 VDC dispatch at 2.5 MW with closed-loop Venlo buffer."
        chats = [
            model.Chat(
                chat_id="hcip_ok",
                account="wade",
                title="hcip: 800 VDC Microgrid",
                turns=[model.Turn("hcip_ok", "2026-12-20T10:00:00Z", "2026-12-20T10:00:00Z", 1797760800.0, "2026-12-20", model.Prompt(p_ok), model.Response(r_ok), turn_index=1)],
            ),
            model.Chat(
                chat_id="hcip_tx",
                account="wade",
                title="hcip: Mixed Taint X",
                turns=[model.Turn("hcip_tx", "2026-12-20T10:05:00Z", "2026-12-20T10:05:00Z", 1797761100.0, "2026-12-20", model.Prompt("[X] Private note"), model.Response(r_ok), turn_index=1)],
            ),
            model.Chat(
                chat_id="hcip_ts",
                account="wade",
                title="hcip: Mixed Taint Slash",
                turns=[model.Turn("hcip_ts", "2026-12-20T10:10:00Z", "2026-12-20T10:10:00Z", 1797761400.0, "2026-12-20", model.Prompt(p_ok), model.Response("/x Private reply"), turn_index=1)],
            ),
        ]
        store.IntermediaryStore(paths, "wade").upsertChats(chats)
        return paths

    def test_runCli_waves(self) -> None:
        """Dispatch mqs chat hcip-waves and ch hw excluding [X]/'/x' chats."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWaveWorkspace(tmp)
            parser = argparse.ArgumentParser()
            cli.ChatCmd.configureParser(parser.add_subparsers(dest="cmd"))

            st_buf = io.StringIO()
            with contextlib.redirect_stdout(st_buf):
                rc_st = cli.ChatCmd.runCli(
                    paths, parser.parse_args(["chat", "hcip-waves", "--status"])
                )
            self.assertEqual(rc_st, 0)
            st_txt = st_buf.getvalue()
            self.assertTrue("[HCIP-WAVES STATUS]" in st_txt, st_txt[:120])
            self.assertTrue("SensExcl=2" in st_txt, st_txt[:160])

            pf_buf = io.StringIO()
            rc_pf = cli.QsCli.main(
                [
                    "--projects-root",
                    str(paths.projects_root),
                    "ch",
                    "hw",
                    "--preflight",
                    "--target-version",
                    "12",
                    "--json",
                ],
                out_stream=pf_buf,
            )
            self.assertEqual(rc_pf, 0)
            pf_doc = json.loads(pf_buf.getvalue())
            self.assertEqual(pf_doc["hcip_chat_count"], 1)
            self.assertEqual(pf_doc["excluded_sensitive_ids"], ["hcip_ts", "hcip_tx"])
            self.assertEqual(len(pf_doc["layer_a_waves"]), 1)
            self.assertTrue((paths.chatAnalysisDir("hcip_ok") / "transcript.md").is_file())
            self.assertTrue((paths.chatAnalysisDir("hcip_ok") / "conversation.md").is_file())

            sg_buf = io.StringIO()
            with contextlib.redirect_stdout(sg_buf):
                rc_sg = cli.ChatCmd.runCli(
                    paths,
                    parser.parse_args(
                        ["chat", "hcip-waves", "--stage-next", "--dry-run", "--target-version", "12"]
                    ),
                )
            self.assertEqual(rc_sg, 0)
            self.assertTrue("[STAGE-NEXT] Queued hcip-la-w01" in sg_buf.getvalue())

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps ChatCmd cleanly."""
        importlib.import_module("mxy.qs.cli.ChatCmd")
        self.assertTrue(isinstance(cli.ChatCmd, type))


if __name__ == "__main__":
    unittest.main()
