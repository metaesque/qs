#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.digest.ChatHtmlRenderer."""

import argparse
import contextlib
import importlib
import io
import json
from pathlib import Path
import sys
import tempfile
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
from mxy.qs.takeout.gemini import digest  # noqa: E402  # ChatHtmlRenderer


class TestChatHtmlRenderer(unittest.TestCase):
    """Verify zero-CDN collapsible JSON tree, Markdown rendering, and CLI."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside resolved temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _sampleChat() -> dict:
        """Build realistic multi-turn chat.json payload with badges and Markdown."""
        f3 = chr(96) * 3
        f5 = chr(96) * 5
        return {
            "chat_id": "abc12345",
            "account": "wade",
            "provider": "gemini",
            "title": "qs: Collapsible Viewer <Test>",
            "turns": [
                {
                    "turn_index": 1,
                    "timestamp_utc": "2026-12-19T18:00:00Z",
                    "model_slug": "gemini-4-carbon",
                    "capture_source": "gemx_live",
                    "total_tokens": 1240,
                    "thought_duration_sec": 4.2,
                    "thinking_markdown": "- Step 1: check **schema**\n- Step 2: render HTML",
                    "stopwatch": {
                        "sent_at_ms": 1000,
                        "first_chunk_at_ms": 2500,
                        "completed_at_ms": 6000,
                    },
                    "prompt": {
                        "markdown": "# Heading\n\nInspect `alpha` and <script>alert(1)</script>.",
                        "prompt_gear": "HIGH",
                        "attachments": [{"filename": "seed.txt"}],
                    },
                    "response": {
                        "markdown": (
                            "## Summary\n\n"
                            "| Col A | Col B |\n| --- | --- |\n| 1 | **ok** |\n\n"
                            "> Quoted note\n\n"
                            f"{f3}python\nprint(1)\n{f3}\n\n"
                            f"{f5}text\n[FILE:qs/demo.py]\nx = 1\n[/FILE:qs/demo.py]\n{f5}"
                        ),
                        "emitted_files": ["qs/demo.py"],
                    },
                }
            ],
        }

    def test_renderMarkdown(self) -> None:
        """Render headings, lists, pipe tables, quotes, code fences, and escape XSS."""
        f3 = chr(96) * 3
        md = (
            "# Title\n\n"
            "- item **one**\n- item *two*\n\n"
            "1. first\n2. second\n\n"
            "| K | V |\n| --- | --- |\n| a | [ok](https://example.org) |\n\n"
            "> quote <script>bad()</script>\n\n"
            f"{f3}text\n[PATCH:qs/a.py]\n{f3}\n"
        )
        out = digest.ChatHtmlRenderer.renderMarkdown(md)
        for needle in (
            "<h1>Title</h1>",
            "<ul><li>item <strong>one</strong></li>",
            "<ol><li>first</li>",
            "<table><thead><tr><th>K</th><th>V</th></tr></thead>",
            'href="https://example.org"',
            "&lt;script&gt;bad()&lt;/script&gt;",
            'class="code-dir"',
        ):
            self.assertTrue(needle in out, f"Missing {needle!r} in {len(out)}B")
        self.assertFalse("<script>bad()</script>" in out)

    def test_renderJsonNode(self) -> None:
        """Emit recursive <details data-depth='N'> nodes for nested dicts and lists."""
        node_html = digest.ChatHtmlRenderer.renderJsonNode(
            {"a": {"b": [1, True, None, "hello"]}, "empty": []},
            key="root",
            depth=1,
            open_depth=1,
        )
        for needle in (
            'data-depth="1" open',
            'data-depth="2"',
            'data-depth="3"',
            "{2 keys}",
            "[4 items]",
            "j-bool",
            "j-null",
            "j-empty",
        ):
            self.assertTrue(needle in node_html, f"Missing {needle!r}")

    def test_renderHtml(self) -> None:
        """Render zero-CDN HTML with depth controls, badges, thinking, and toggles."""
        buf = digest.ChatHtmlRenderer.renderHtml(self._sampleChat(), source_label="chat.json")
        for needle in (
            "<!doctype html>",
            "Turn 1",
            "gemini-4-carbon",
            "HIGH",
            "TTFT 1.5s",
            "Stream 3.5s",
            "Thought 4.2s",
            "gemx_live",
            "1 att",
            "1 files",
            "Thinking Trace (4.2s)",
            'data-global-view="wysiwyg"',
            'data-global-view="raw"',
            'data-turn-toggle="1"',
            "Collapse All",
            "Expand All",
            "Depth 1",
            "Depth 2",
            "Depth 3",
            "&lt;script&gt;alert(1)&lt;/script&gt;",
        ):
            self.assertTrue(needle in buf, f"Missing {needle!r} in {len(buf)}B")
        self.assertFalse("<script>alert(1)</script>" in buf)
        self.assertFalse("cdn." in buf.lower())
        self.assertFalse('<link rel="stylesheet"' in buf)

    def test_resolveSource(self) -> None:
        """Resolve direct chat.json paths, @chat:id, prefix match, and latest."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            m_dir = paths.chatMirrorsDir("wade") / "abc12345"
            m_dir.mkdir(parents=True)
            cj = m_dir / "chat.json"
            cj.write_text(json.dumps(self._sampleChat()), encoding="utf-8")

            r_file = digest.ChatHtmlRenderer.resolveSource(paths, str(cj))
            self.assertEqual(r_file["path"], cj.resolve())
            r_at = digest.ChatHtmlRenderer.resolveSource(paths, "@chat:abc12345")
            self.assertEqual(r_at["chat_id"], "abc12345")
            r_pref = digest.ChatHtmlRenderer.resolveSource(paths, "abc1")
            self.assertEqual(r_pref["path"], cj.resolve())
            r_lat = digest.ChatHtmlRenderer.resolveSource(paths, "latest")
            self.assertEqual(r_lat["chat_id"], "abc12345")
            with self.assertRaises(ValueError):
                digest.ChatHtmlRenderer.resolveSource(paths, "missing_xyz")

    def test_renderToFile(self) -> None:
        """Write HTML atomically under bundles/chat_html and invoke opener seam."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            src = Path(tmp).resolve() / "my_chat.json"
            src.write_text(json.dumps(self._sampleChat()), encoding="utf-8")
            opened_uris: list[str] = []
            res = digest.ChatHtmlRenderer.renderToFile(
                paths,
                str(src),
                open_browser=True,
                opener_fn=lambda u: opened_uris.append(u) or True,
            )
            out_p = Path(res["output_path"])
            self.assertTrue(out_p.is_file())
            self.assertTrue(res["opened"])
            self.assertEqual(len(opened_uris), 1)
            self.assertTrue(opened_uris[0].startswith("file://"))
            self.assertEqual(res["output_rel"], "qs/data/bundles/chat_html/abc12345.html")

    def test_runCli(self) -> None:
        """Parse and execute qs chat html with -o and --json output receipt."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            src = Path(tmp).resolve() / "chat.json"
            src.write_text(json.dumps(self._sampleChat()), encoding="utf-8")
            out_p = Path(tmp).resolve() / "custom.html"
            parser = argparse.ArgumentParser()
            digest.ChatHtmlRenderer.configureParser(parser.add_subparsers(dest="cmd"))
            ns = parser.parse_args(["html", str(src), "-o", str(out_p), "--json"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = digest.ChatHtmlRenderer.runCli(paths, ns)
            self.assertEqual(rc, 0)
            self.assertTrue(out_p.is_file())
            self.assertEqual(json.loads(buf.getvalue())["chat_id"], "abc12345")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps ChatHtmlRenderer cleanly."""
        importlib.import_module("mxy.qs.takeout.gemini.digest.ChatHtmlRenderer")
        self.assertTrue(isinstance(digest.ChatHtmlRenderer, type))


if __name__ == "__main__":
    unittest.main()
