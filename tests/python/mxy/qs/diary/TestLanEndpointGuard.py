#!/usr/bin/env python3
"""Unit tests for mxy.qs.diary.LanEndpointGuard."""

import importlib
from pathlib import Path
import sys
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import diary  # noqa: E402  # LanEndpointGuard


class TestLanEndpointGuard(unittest.TestCase):
    """Verify fail-closed LAN/Tailscale host and local-model validation."""

    def test_isLocalHost(self) -> None:
        """Accept loopback, RFC1918, Tailscale CGNAT, and reject public hosts."""
        g = diary.LanEndpointGuard
        for ok_host in (
            "127.0.0.1",
            "localhost",
            "::1",
            "[::1]",
            "10.0.0.42",
            "172.16.5.9",
            "192.168.1.50",
            "100.64.12.34",
            "100.127.255.1",
            "spark1.tailnet.ts.net",
            "control.local",
        ):
            self.assertTrue(g.isLocalHost(ok_host), ok_host)
        for bad_host in (
            "",
            "8.8.8.8",
            "1.1.1.1",
            "api.openai.com",
            "generativelanguage.googleapis.com",
            "api.anthropic.com",
            "example.com",
        ):
            self.assertFalse(g.isLocalHost(bad_host), bad_host)

    def test_isCloudModel(self) -> None:
        """Detect cloud provider prefixes while allowing local farm model aliases."""
        g = diary.LanEndpointGuard
        for bad_m in (
            "gemini/gemini-2.5-pro",
            "openai/gpt-4o",
            "anthropic/claude-3-7-sonnet",
            "gpt-5",
            "claude-sonnet-4",
            "grok-3",
        ):
            self.assertTrue(g.isCloudModel(bad_m), bad_m)
        for ok_m in (
            "complex-model",
            "medium-model",
            "deepseek-r1-70b",
            "local/deepseek-v3",
            "ollama/qwen3",
        ):
            self.assertFalse(g.isCloudModel(ok_m), ok_m)

    def test_validateEndpoint(self) -> None:
        """Reject public URLs and bad schemes unless allow_cloud=True."""
        g = diary.LanEndpointGuard
        res = g.validateEndpoint("http://100.64.0.10:4000/v1/")
        self.assertEqual(res["url"], "http://100.64.0.10:4000/v1")
        self.assertTrue(res["is_local"])
        with self.assertRaises(ValueError):
            g.validateEndpoint("https://api.openai.com/v1")
        with self.assertRaises(ValueError):
            g.validateEndpoint("ftp://127.0.0.1:4000/v1")
        ov = g.validateEndpoint("https://api.openai.com/v1", allow_cloud=True)
        self.assertFalse(ov["is_local"])

    def test_validateRoute(self) -> None:
        """Fail closed when either endpoint or model targets cloud infrastructure."""
        g = diary.LanEndpointGuard
        ok = g.validateRoute("http://127.0.0.1:4000/v1", "complex-model")
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["model"], "complex-model")
        with self.assertRaises(ValueError):
            g.validateRoute("http://127.0.0.1:4000/v1", "openai/gpt-4o")
        with self.assertRaises(ValueError):
            g.validateRoute("https://api.anthropic.com/v1", "complex-model")

    def test_resolveUrl(self) -> None:
        """Resolve local URL from env vars and enforce LAN guard."""
        g = diary.LanEndpointGuard
        self.assertEqual(
            g.resolveUrl(environ={}), "http://127.0.0.1:4000/v1"
        )
        self.assertEqual(
            g.resolveUrl(environ={"MESH_BIND_IP": "100.64.1.5", "LITELLM_PORT": "4010"}),
            "http://100.64.1.5:4010/v1",
        )
        with self.assertRaises(ValueError):
            g.resolveUrl(environ={"QS_DIARY_API_BASE": "https://api.openai.com/v1"})

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps LanEndpointGuard cleanly."""
        importlib.import_module("mxy.qs.diary.LanEndpointGuard")
        self.assertTrue(isinstance(diary.LanEndpointGuard, type))


if __name__ == "__main__":
    unittest.main()
