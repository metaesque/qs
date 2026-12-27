#!/usr/bin/env python3
"""Unit tests for mxy.qs.ProviderSpec provider, model slug, and URL helpers."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[4]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # ProviderSpec


class TestProviderSpec(unittest.TestCase):
    """Verify provider normalization, canonical model slugs, and URL helpers."""

    def test_normalize(self) -> None:
        """Default blank values to gemini and reject unknown providers."""
        spec = qs.ProviderSpec
        self.assertEqual(spec.normalize(None), "gemini")
        self.assertEqual(spec.normalize(""), "gemini")
        self.assertEqual(spec.normalize("  "), "gemini")
        self.assertEqual(spec.normalize("GEMINI"), "gemini")
        self.assertEqual(spec.normalize(" Claude "), "claude")
        self.assertEqual(spec.normalize("ChatGPT"), "chatgpt")
        self.assertEqual(spec.normalize("grok"), "grok")
        for invalid in ("openai", "anthropic", "gemini-pro", "claude_3", "all"):
            with self.assertRaises(ValueError):
                spec.normalize(invalid)

    def test_normFilter(self) -> None:
        """Normalize blank or all filter values and verify snake_case alias."""
        spec = qs.ProviderSpec
        self.assertEqual(spec.normFilter(None), "all")
        self.assertEqual(spec.normFilter(""), "all")
        self.assertEqual(spec.normFilter(" ALL "), "all")
        self.assertEqual(spec.normalize_filter(" ALL "), "all")
        for prov in ("gemini", "claude", "chatgpt", "grok"):
            self.assertEqual(spec.normFilter(prov.upper()), prov)
        with self.assertRaises(ValueError):
            spec.normFilter("perplexity")

    def test_normModelSlug(self) -> None:
        """Normalize Gemini 4, local farm, and unverified model identifiers."""
        spec = qs.ProviderSpec
        self.assertEqual(spec.normModelSlug("Gemini 4 Carbon"), "gemini-4-carbon")
        self.assertEqual(spec.normModelSlug("gemini-4-neon"), "gemini-4-neon")
        self.assertEqual(spec.normModelSlug("ARGON"), "gemini-4-argon")
        self.assertEqual(spec.normModelSlug("Gemini 4 Hydrogen"), "gemini-4-hydrogen")
        self.assertEqual(
            spec.normModelSlug("gemini-4-hydrogen-thinking"),
            "gemini-4-hydrogen-thinking",
        )
        self.assertEqual(
            spec.norm_model_slug("Llama 4 Scout 109B"), "llama-4-scout-109b"
        )
        self.assertEqual(spec.normModelSlug("qwen-coder-32b"), "qwen-coder-32b")
        self.assertEqual(spec.normModelSlug("Gemma 3 27B"), "gemma-3-27b")
        self.assertEqual(
            spec.normModelSlug("Gemini UI (unverified)"), "gemini-unverified"
        )
        self.assertEqual(spec.normModelSlug(None), "gemini-unverified")

        self.assertTrue(spec.isLocalFarmModel("llama-4-scout-109b"))
        self.assertTrue(spec.is_local_farm_model("Qwen Coder 32B"))
        self.assertFalse(spec.isLocalFarmModel("gemini-4-carbon"))
        self.assertFalse(spec.isLocalFarmModel(None))

    def test_inferModelFromText(self) -> None:
        """Extract normalized model_slug from telemetry footers and headers."""
        spec = qs.ProviderSpec
        footer = (
            "Context Telemetry: Turn: #4 | Model: Gemini 4 Neon | "
            "Prompt Gear: [XHIGH] | Context: ~42,000 / 1,048,576 tok (GREEN)"
        )
        self.assertEqual(spec.inferModelFromText(footer), "gemini-4-neon")
        self.assertEqual(
            spec.infer_model_from_text("Model: Gemini UI (unverified)"),
            "gemini-unverified",
        )
        self.assertEqual(
            spec.inferModelFromText("Executed via local llama-4-scout-109b"),
            "llama-4-scout-109b",
        )
        self.assertEqual(spec.inferModelFromText(""), "gemini-unverified")

    def test_inferFromUrl(self) -> None:
        """Infer canonical provider slugs from supported chat URLs."""
        spec = qs.ProviderSpec
        self.assertEqual(
            spec.inferFromUrl("https://gemini.google.com/u/0/app/abc12345"),
            "gemini",
        )
        self.assertEqual(
            spec.inferFromUrl("https://claude.ai/chat/uuid-1234"),
            "claude",
        )
        self.assertEqual(
            spec.inferFromUrl("https://chatgpt.com/c/6789abcd"),
            "chatgpt",
        )
        self.assertEqual(
            spec.infer_from_url("https://chat.openai.com/c/legacy123"),
            "chatgpt",
        )
        self.assertEqual(
            spec.inferFromUrl("https://grok.com/chat/grok-99"),
            "grok",
        )
        self.assertEqual(
            spec.inferFromUrl("https://x.com/i/grok?conversation=42"),
            "grok",
        )
        self.assertIsNone(spec.inferFromUrl(""))
        self.assertIsNone(spec.inferFromUrl("https://example.org/chat/1"))

    def test_defaultChatUrl(self) -> None:
        """Build deterministic chat URLs and 3-char codes per provider."""
        spec = qs.ProviderSpec
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp).resolve() / "providers.json"
            payload = {
                prov: {
                    "url": spec.defaultChatUrl("chat_42", prov),
                    "code": spec.shortCode(prov),
                }
                for prov in spec.VALID_PROVIDERS
            }
            cfg_path.write_text(json.dumps(payload), encoding="utf-8")
            loaded = json.loads(cfg_path.read_text(encoding="utf-8"))

        self.assertEqual(
            loaded["gemini"]["url"], "https://gemini.google.com/app/chat_42"
        )
        self.assertEqual(
            loaded["claude"]["url"], "https://claude.ai/chat/chat_42"
        )
        self.assertEqual(
            loaded["chatgpt"]["url"], "https://chatgpt.com/c/chat_42"
        )
        self.assertEqual(loaded["grok"]["url"], "https://grok.com/chat/chat_42")
        self.assertEqual(loaded["gemini"]["code"], "GEM")
        self.assertEqual(loaded["claude"]["code"], "CLD")
        self.assertEqual(loaded["chatgpt"]["code"], "GPT")
        self.assertEqual(loaded["grok"]["code"], "GRK")
        self.assertEqual(
            spec.default_chat_url("chat_42", "gemini"),
            "https://gemini.google.com/app/chat_42",
        )
        self.assertEqual(spec.short_code("claude"), "CLD")
        with self.assertRaises(ValueError):
            spec.defaultChatUrl("   ", "gemini")


if __name__ == "__main__":
    unittest.main()
