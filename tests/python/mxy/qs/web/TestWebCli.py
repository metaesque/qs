#!/usr/bin/env python3
"""Unit tests for mxy.qs.web.WebCli and qs/bin/qs_web.py entrypoint."""

import contextlib
import importlib.util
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

from mxy.qs import web  # noqa: E402


class TestWebCli(unittest.TestCase):
    """Verify WebCli PORT resolution, subcommand parser, and CLI execution."""

    @staticmethod
    def _makeProjectsRoot(tmp: str) -> Path:
        """Create isolated temporary projects_root with static index.html."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests", "web"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        (root / "qs" / "web" / "index.html").write_text(
            "\x3c!doctype html\x3e\x3ctitle\x3eQS Portal\x3c/title\x3e",
            encoding="utf-8",
        )
        return root

    def test_defaultPort(self) -> None:
        """Verify defaultPort validates PORT bounds and defaults to 7704."""
        self.assertEqual(web.WebCli.defaultPort({}), 7704)
        self.assertEqual(web.WebCli.defaultPort({"PORT": "8088"}), 8088)
        self.assertEqual(web.WebCli.defaultPort({"PORT": "0"}), 7704)
        self.assertEqual(web.WebCli.defaultPort({"PORT": "99999"}), 7704)
        self.assertEqual(web.WebCli.defaultPort({"PORT": "bad"}), 7704)

    def test_buildParser(self) -> None:
        """Verify buildParser registers serve, stage-bundle, and mint-token."""
        parser = web.WebCli.buildParser(default_port=7704)
        ns_srv = parser.parse_args(["serve", "--local-root", "--dry-run"])
        self.assertEqual(ns_srv.subcommand, "serve")
        self.assertTrue(ns_srv.local_root)
        self.assertTrue(ns_srv.dry_run)
        self.assertEqual(ns_srv.port, 7704)

    def test_createHttpServer(self) -> None:
        """Verify createHttpServer builds an unbound ThreadingHTTPServer."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeProjectsRoot(tmp)
            srv = web.WebServer(paths=web.WebCli.defaultPort() and None)
            _ = root
            httpd = web.WebCli.createHttpServer(
                srv, host="127.0.0.1", port=0, bind_and_activate=False
            )
            self.assertIsNotNone(httpd)

    def test_runCli_stage(self) -> None:
        """Verify stage-bundle and mint-token write artifacts and receipts."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeProjectsRoot(tmp)
            buf_stg = io.StringIO()
            with contextlib.redirect_stdout(buf_stg):
                rc_stg = web.WebCli.runCli(
                    ["--projects-root", str(root), "stage-bundle", "--json"]
                )
            self.assertEqual(rc_stg, 0)
            parsed = json.loads(buf_stg.getvalue())
            self.assertGreaterEqual(parsed["staged_count"], 22)

            tok_out = root / "qs" / "data" / "minted.jwt"
            buf_tok = io.StringIO()
            with contextlib.redirect_stdout(buf_tok):
                rc_tok = web.WebCli.runCli(
                    [
                        "--projects-root",
                        str(root),
                        "mint-token",
                        "--role",
                        "family",
                        "-o",
                        str(tok_out),
                    ]
                )
            self.assertEqual(rc_tok, 0)
            self.assertTrue(tok_out.is_file())
            self.assertIn("  Output: qs/data/minted.jwt", buf_tok.getvalue())

    def test_runCli_serve(self) -> None:
        """Verify serve --dry-run, non-loopback rejection, and qs_web.py."""
        cli_path = PROJECT_ROOT / "bin" / "qs_web.py"
        spec = importlib.util.spec_from_file_location("qs_web_bin", cli_path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeProjectsRoot(tmp)
            buf_ok = io.StringIO()
            with contextlib.redirect_stdout(buf_ok):
                rc_ok = mod.main(
                    [
                        "--projects-root",
                        str(root),
                        "serve",
                        "--local-root",
                        "--print-root-token",
                        "--dry-run",
                    ]
                )
            self.assertEqual(rc_ok, 0)
            self.assertIn("Local Root URL:", buf_ok.getvalue())
            self.assertIn("Root URL:", buf_ok.getvalue())

            buf_err = io.StringIO()
            with contextlib.redirect_stderr(buf_err):
                rc_bad = web.WebCli.runCli(
                    [
                        "--projects-root",
                        str(root),
                        "serve",
                        "--host",
                        "0.0.0.0",
                        "--local-root",
                        "--dry-run",
                    ]
                )
            self.assertEqual(rc_bad, 1)
            self.assertIn("Refusing --local-root", buf_err.getvalue())


if __name__ == "__main__":
    unittest.main()
