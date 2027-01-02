#!/usr/bin/env python3
"""Offline unit tests for mxy.qs.takeout.TakeoutRequestPlanner."""

import importlib
import json
from pathlib import Path
import struct
import sys
import tempfile
from typing import Any, Dict, List, Tuple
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
from mxy.qs import takeout  # noqa: E402  # ChromeAccountResolver, TakeoutRequestPlanner


class _FakeSocket:
    """In-memory RFC 6455 server stub for deterministic offline CDP tests."""

    def __init__(self, reply_obj: Dict[str, Any]) -> None:
        """Prepare 101 WebSocket handshake and unmasked JSON text frame."""
        handshake = (
            b"HTTP/1.1 101 Switching Protocols\r\n"
            b"Upgrade: websocket\r\n"
            b"Connection: Upgrade\r\n\r\n"
        )
        body = json.dumps(reply_obj).encode("utf-8")
        if len(body) < 126:
            frame_head = bytes([0x81, len(body)])
        else:
            frame_head = bytes([0x81, 126]) + struct.pack(">H", len(body))
        self._rx = bytearray(handshake + frame_head + body)
        self.tx = bytearray()

    def __enter__(self) -> "_FakeSocket":
        """Enter context manager returning self."""
        return self

    def __exit__(self, *_args: Any) -> None:
        """Close no-op in-memory socket context."""

    def sendall(self, data: bytes) -> None:
        """Capture outbound HTTP upgrade and masked WebSocket client bytes."""
        self.tx.extend(data)

    def recv(self, max_bytes: int) -> bytes:
        """Pop up to max_bytes from staged server handshake and frame stream."""
        chunk = bytes(self._rx[:max_bytes])
        del self._rx[:max_bytes]
        return chunk


class TestTakeoutRequestPlanner(unittest.TestCase):
    """Verify service/tier validation, Chrome argv, CDP, and JS fallbacks."""

    @staticmethod
    def _makeResolver(base: Path) -> takeout.ChromeAccountResolver:
        """Seed an offline Chrome User Data tree with two profiles."""
        ws_root = (base / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (ws_root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        chrome_dir = (base / "Chrome").resolve()
        (chrome_dir / "Default").mkdir(parents=True, exist_ok=True)
        (chrome_dir / "Profile 3").mkdir(parents=True, exist_ok=True)
        (chrome_dir / "Local State").write_text(
            json.dumps(
                {
                    "profile": {
                        "info_cache": {
                            "Default": {
                                "name": "Main",
                                "user_name": "metawade@gmail.com",
                            },
                            "Profile 3": {
                                "name": "Holst",
                                "user_name": "primary@holst.ca",
                            },
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        (chrome_dir / "Profile 3" / "Preferences").write_text(
            json.dumps(
                {
                    "account_info": [
                        {"email": "primary@holst.ca"},
                        {"email": "wade@holst.ca"},
                    ]
                }
            ),
            encoding="utf-8",
        )
        paths = qs.Paths(projectsRoot=ws_root, environ={})
        return takeout.ChromeAccountResolver(
            paths=paths, chrome_dir=chrome_dir, environ={}
        )

    def test_parseServices_tiers(self) -> None:
        """Resolve tiers A..F, active, all, and stream aliases without dups."""
        planner_cls = takeout.TakeoutRequestPlanner
        tier_ab = planner_cls.parseServices("A,B,gmail")
        self.assertEqual(len(tier_ab), 22)
        self.assertEqual(
            len(planner_cls.parseServices(["active"])), 26
        )
        self.assertEqual(
            len(planner_cls.parseServices("all")), 60
        )
        gem_chat = planner_cls.parseServices(["gemini", "gchat", "tier:C"])
        ids = [s["data_id"] for s in gem_chat]
        self.assertIn("my_activity", ids)
        self.assertIn("gemini", ids)
        self.assertIn("hangouts_chat", ids)
        self.assertIn("contacts", ids)

    def test_parseServices_invalid(self) -> None:
        """Reject empty or unregistered Takeout service tokens."""
        planner_cls = takeout.TakeoutRequestPlanner
        with self.assertRaises(ValueError):
            planner_cls.parseServices("")
        with self.assertRaises(ValueError):
            planner_cls.parseServices(["gmail", "not_a_google_service"])

    def test_validateOptions(self) -> None:
        """Normalize tgz/zip formats and enforce 1/2/4/10/50 GB split caps."""
        planner_cls = takeout.TakeoutRequestPlanner
        self.assertEqual(planner_cls.validateOptions(".tar.gz", 50), ("tgz", 50))
        self.assertEqual(planner_cls.validateOptions("ZIP", 10), ("zip", 10))
        with self.assertRaises(ValueError):
            planner_cls.validateOptions("rar", 50)
        with self.assertRaises(ValueError):
            planner_cls.validateOptions("tgz", 25)

    def test_buildSelectionJs(self) -> None:
        """Synthesize data-id checkbox JS and reject unknown data_ids."""
        js = takeout.TakeoutRequestPlanner.buildSelectionJs(
            ["gmail", "hangouts_chat"], fmt="tgz", max_size_gb=50
        )
        for needle in ("gmail", "hangouts_chat", "[data-id]", "max_size_gb:50"):
            self.assertTrue(
                needle in js,
                f"Missing {needle!r} in {len(js)}B (head={js[:100]!r})",
            )
        with self.assertRaises(ValueError):
            takeout.TakeoutRequestPlanner.buildSelectionJs(["bogus_id"])

    def test_buildBookmarklet(self) -> None:
        """Wrap checkbox selector JS into a one-click javascript:void URI."""
        bm = takeout.TakeoutRequestPlanner.buildBookmarklet(["gmail", "gemini"])
        self.assertTrue(bm.startswith("javascript:void("), bm[:80])
        self.assertTrue("gmail" in bm, f"Missing gmail in {len(bm)}B")

    def test_chromeCommand(self) -> None:
        """Construct Chrome launch argv with --profile-directory and /u/N URL."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            resolver = self._makeResolver(base)
            planner = takeout.TakeoutRequestPlanner(
                resolver=resolver,
                environ={"WMC_CHROME_BIN": "/opt/chrome/google-chrome"},
            )
            cmd = planner.chromeCommand(
                "Profile 3", "https://takeout.google.com/u/1/", cdp_port=9222
            )
            self.assertEqual(
                cmd,
                [
                    "/opt/chrome/google-chrome",
                    "--profile-directory=Profile 3",
                    "--remote-debugging-port=9222",
                    "https://takeout.google.com/u/1/",
                ],
            )

    def test_planRequest(self) -> None:
        """Build complete Takeout request plan for a multi-account profile."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            planner = takeout.TakeoutRequestPlanner(
                resolver=self._makeResolver(base),
                environ={"WMC_CHROME_BIN": "/usr/bin/google-chrome"},
            )
            plan = planner.planRequest(
                "wade@holst.ca", ["gmail", "contacts"], fmt="tgz", max_size_gb=50
            )
            self.assertEqual(plan["profile_directory"], "Profile 3")
            self.assertEqual(plan["authuser_slot"], 1)
            self.assertEqual(
                plan["takeout_url"], "https://takeout.google.com/u/1/"
            )
            self.assertEqual(plan["data_ids"], ["gmail", "contacts"])

    def test_openBrowser(self) -> None:
        """Invoke injected popen_fn without spawning a real host browser."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            calls: List[List[str]] = []

            class _StubProc:
                pid = 4242

            def _fakePopen(cmd: List[str], **_kw: Any) -> _StubProc:
                calls.append(list(cmd))
                return _StubProc()

            planner = takeout.TakeoutRequestPlanner(
                resolver=self._makeResolver(base),
                popen_fn=_fakePopen,
                environ={"WMC_CHROME_BIN": "/usr/bin/google-chrome"},
            )
            plan = planner.planRequest("wade@holst.ca", "gmail")
            res = planner.openBrowser(plan)
            self.assertTrue(res["launched"])
            self.assertEqual(res["pid"], 4242)
            self.assertEqual(len(calls), 1)
            self.assertIn("--profile-directory=Profile 3", calls[0])

    def test_driveCdp_success(self) -> None:
        """Select matching Takeout page target and evaluate checkbox JS via CDP."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            eval_calls: List[Tuple[str, str]] = []

            def _fakeHttp(url: str, _method: str, _t: float) -> Any:
                self.assertIn("/json/list", url)
                return [
                    {
                        "type": "page",
                        "url": "https://takeout.google.com/u/1/",
                        "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/T1",
                    }
                ]

            def _fakeWs(ws_url: str, expr: str, _t: float) -> Any:
                eval_calls.append((ws_url, expr))
                return {"ok": True, "checked": ["gmail"], "missing": []}

            planner = takeout.TakeoutRequestPlanner(
                resolver=self._makeResolver(base),
                http_fn=_fakeHttp,
                ws_eval_fn=_fakeWs,
            )
            plan = planner.planRequest("wade@holst.ca", "gmail")
            cdp_res = planner.driveCdp(plan, cdp_port=9222)
            self.assertTrue(cdp_res["ok"])
            self.assertEqual(cdp_res["mode"], "cdp")
            self.assertEqual(len(eval_calls), 1)

    def test_driveCdp_fallback(self) -> None:
        """Fall back cleanly when CDP port is unreachable or refused."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()

            def _failingHttp(_u: str, _m: str, _t: float) -> Any:
                raise ConnectionRefusedError("connection refused")

            planner = takeout.TakeoutRequestPlanner(
                resolver=self._makeResolver(base),
                http_fn=_failingHttp,
            )
            res = planner.executeRequest(
                "wade@holst.ca", "gmail", open_browser=False, cdp_port=9222
            )
            self.assertFalse(res["automation"]["ok"])
            self.assertEqual(res["automation"]["mode"], "fallback")
            report = planner.formatReport(res)
            self.assertTrue(
                "DevTools Console Snippet" in report, report[:120]
            )
            self.assertTrue(
                "One-Click Bookmarklet URL:" in report, report[:120]
            )

    def test_flow_ws_protocol(self) -> None:
        """Verify stdlib RFC 6455 handshake and Runtime.evaluate framing."""
        fake_sock = _FakeSocket(
            {
                "id": 1,
                "result": {
                    "result": {
                        "type": "object",
                        "value": {"ok": True, "checked": ["gmail"]},
                    }
                },
            }
        )
        val = takeout.TakeoutRequestPlanner._wsEval(
            "ws://127.0.0.1:9222/devtools/page/ABC",
            "(function(){return 1;})()",
            sock_factory=lambda *_a, **_kw: fake_sock,
        )
        self.assertEqual(val, {"ok": True, "checked": ["gmail"]})
        self.assertTrue(b"Upgrade: websocket" in bytes(fake_sock.tx))

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps TakeoutRequestPlanner."""
        importlib.import_module("mxy.qs.takeout.TakeoutRequestPlanner")
        self.assertTrue(isinstance(takeout.TakeoutRequestPlanner, type))


if __name__ == "__main__":
    unittest.main()
