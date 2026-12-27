#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.model.Prompt."""

from pathlib import Path
import sys
import tempfile
import unittest

_QS_ROOT = Path(__file__).resolve().parents[6]
_PROJECTS_ROOT = _QS_ROOT.parent
for _p in (
    _QS_ROOT / "lib" / "python",
    _PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from mxy.core import workspace  # noqa: E402  # GeminiTokenCounter
from mxy.qs import takeout  # noqa: E402  # Attachment
from mxy.qs.takeout.gemini import model  # noqa: E402  # Prompt


class TestPrompt(unittest.TestCase):
    """Verify Prompt Option 1B methods, XHIGH gear, aliases, and token counts."""

    def test_normGear(self) -> None:
        """Verify normGear, leadingGear, XHIGH support, and snake_case aliases."""
        self.assertEqual(model.Prompt.normGear("[xhigh]"), "XHIGH")
        self.assertEqual(model.Prompt.normGear("XHIGH"), "XHIGH")
        self.assertEqual(model.Prompt.normGear("[medium]"), "MED")
        self.assertEqual(model.Prompt.normalize_gear("low"), "LOW")
        self.assertIsNone(model.Prompt.normGear("turbo"))
        self.assertEqual(model.Prompt.leadingGear("  [XHIGH]\nDeep audit"), "XHIGH")
        self.assertEqual(model.Prompt.leadingGear("  [medium] go"), "MED")
        self.assertEqual(
            model.Prompt.extract_leading_gear("[HIGH]\nRun"), "HIGH"
        )
        self.assertIsNone(model.Prompt.leadingGear("plain prompt"))

        p_xhigh = model.Prompt("[XHIGH]\nSynthesize microgrid invariants")
        self.assertEqual(p_xhigh.prompt_gear, "XHIGH")

    def test_attachmentNames(self) -> None:
        """Verify attachmentNames, sprint/probe flags, tokens, and roundtrip."""
        att = takeout.Attachment(
            href="last_test_output-f915628e5d8b876a.txt",
            display_name="last_test_output.txt",
            resolved_filename="last_test_output-f915628e5d8b876a.txt",
        )
        tick = chr(96)
        prompt = model.Prompt(
            markdown=(
                f"[HIGH]\n### {tick}[PROBE]{tick} Execution Results\n"
                "Execute Sprint Batch 1A"
            ),
            attachments=[att],
            declared_attachment_count=1,
            declared_generated_media_count=1,
        )
        self.assertEqual(prompt.prompt_gear, "HIGH")
        self.assertTrue(prompt.has_probe_results)
        self.assertTrue(prompt.is_auto_sprint)
        self.assertEqual(prompt.char_count, len(prompt.markdown))
        self.assertEqual(prompt.attachmentNames(), ["last_test_output.txt"])
        self.assertEqual(prompt.attachment_names(), ["last_test_output.txt"])
        self.assertEqual(prompt.declared_generated_media_count, 1)
        self.assertGreater(prompt.token_count, 0)
        valid_srcs = (
            workspace.GeminiTokenCounter.SOURCE_RUST_TOKENIZER,
            workspace.GeminiTokenCounter.SOURCE_BYTES_ESTIMATE,
        )
        self.assertTrue(
            prompt.token_count_source in valid_srcs,
            prompt.token_count_source,
        )

        reloaded = model.Prompt.fromDict(prompt.toDict())
        self.assertEqual(reloaded.toDict(), prompt.to_dict())
        self.assertEqual(
            model.Prompt.from_dict(prompt.to_dict()).toDict(),
            prompt.toDict(),
        )

    def test_fromDict(self) -> None:
        """Verify injected GeminiTokenCounter stamps exact Rust token counts."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            tok_file = root / "tok.json"
            tok_file.write_text('{"ok": true}', encoding="utf-8")

            class _StubTok:
                def encode(
                    self, txt: str, add_special_tokens: bool = False
                ) -> object:
                    return type("_E", (), {"ids": txt.split()})()

            counter = workspace.GeminiTokenCounter(
                projects_root=root,
                tokenizer_path=tok_file,
                tokenizer_loader=lambda _p: _StubTok(),
            )
            exact_p = model.Prompt("alpha beta gamma", token_counter=counter)
            self.assertEqual(exact_p.token_count, 3)
            self.assertEqual(
                exact_p.token_count_source,
                workspace.GeminiTokenCounter.SOURCE_RUST_TOKENIZER,
            )


if __name__ == "__main__":
    unittest.main()
