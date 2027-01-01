#!/usr/bin/env python3
"""Unit tests for mxy.qs.diary.DiaryCli."""

import contextlib
import importlib
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from urllib import request as url_request

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import diary  # noqa: E402

importlib.import_module("mxy.qs.diary.DiaryCli")
importlib.import_module("mxy.qs.diary.DiarySession")
_DiaryCli = getattr(diary.DiaryCli, "DiaryCli", diary.DiaryCli)
_DiarySession = getattr(diary.DiarySession, "DiarySession", diary.DiarySession)


class TestDiaryCli(unittest.TestCase):
    """Verify diary CLI commands, fail-closed cloud errors, and loopback web."""

    @staticmethod
    def _makeRoot(tmp: str) -> Path:
        """Create isolated projects_root with standard qs subdirectories."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return root

    @staticmethod
    def _fakeHttp(url, payload, headers, timeout):
        """Return deterministic OpenAI-compatible completion payload."""
        _ = (url, payload, headers, timeout)
        return {"choices": [{"message": {"content": "Local companion reply."}}]}

    def test_main_turn(self) -> None:
        """Execute single-turn CLI and personas listing in JSON mode."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            local_qs = Path(tmp).resolve() / "local_qs"
            buf_p = io.StringIO()
            with contextlib.redirect_stdout(buf_p):
                rc_p = _DiaryCli.main(
                    [
                        "--projects-root", str(root),
                        "--local-qs-dir", str(local_qs),
                        "personas", "--json",
                    ],
                    environ={},
                )
            self.assertEqual(rc_p, 0)
            self.assertIn("supportive", json.loads(buf_p.getvalue())["personas"])

            buf_t = io.StringIO()
            with contextlib.redirect_stdout(buf_t):
                rc_t = _DiaryCli.main(
                    [
                        "--projects-root", str(root),
                        "--local-qs-dir", str(local_qs),
                        "--api-base", "http://127.0.0.1:4000/v1",
                        "turn", "Quiet evening reflection.", "--json",
                    ],
                    environ={},
                    http_fn=self._fakeHttp,
                )
            self.assertEqual(rc_t, 0)
            doc = json.loads(buf_t.getvalue())
            self.assertEqual(doc["privacy_tier"], "sensitive")
            self.assertEqual(doc["response"], "Local companion reply.")

    def test_main_cloud_blocked(self) -> None:
        """Return exit 1 when a cloud endpoint is requested without override."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = _DiaryCli.main(
                    [
                        "--projects-root", str(root),
                        "--api-base", "https://api.openai.com/v1",
                        "turn", "Should fail closed.",
                    ],
                    environ={},
                    http_fn=self._fakeHttp,
                )
            self.assertEqual(rc, 1)
            self.assertTrue("Refused non-LAN" in err.getvalue(), err.getvalue()[:120])

    def test_makeWebServer(self) -> None:
        """Enforce loopback-only bind and serve zero-CDN HTML + /api/turn."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeRoot(tmp)
            paths = qs.Paths(projectsRoot=root, environ={})
            sess = _DiarySession(
                paths=paths,
                api_base="http://127.0.0.1:4000/v1",
                local_qs_dir=Path(tmp).resolve() / "local_qs",
                http_fn=self._fakeHttp,
            )
            with self.assertRaises(ValueError):
                _DiaryCli.makeWebServer(sess, host="0.0.0.0", port=0)

            srv = _DiaryCli.makeWebServer(sess, host="127.0.0.1", port=0)
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                with url_request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r1:
                    html_txt = r1.read().decode("utf-8")
                self.assertTrue("QS Private Local-Farm Diary" in html_txt)
                self.assertFalse("https://" in html_txt, "Zero-CDN violated")

                req = url_request.Request(
                    f"http://127.0.0.1:{port}/api/turn",
                    data=json.dumps({"prompt": "Hello local UI"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with url_request.urlopen(req, timeout=5) as r2:
                    payload = json.loads(r2.read().decode("utf-8"))
                self.assertEqual(payload["privacy_tier"], "sensitive")
                self.assertEqual(payload["response"], "Local companion reply.")
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
