#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.Prompt."""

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
from mxy.qs.takeout import gemini  # noqa: E402  # Prompt


class TestPrompt(unittest.TestCase):
    """Verify Prompt Option 1B methods, legacy aliases, and token counts."""

    def test_normGear(self) -> None:
        """Normalize valid gear tokens via normGear and snake_case alias."""
        self.assertEqual(gemini.Prompt.normGear("[medium]"), "MED")
        self.assertEqual(gemini.Prompt.normalize_gear("low"), "LOW")
        self.assertIsNone(gemini.Prompt.normGear("turbo"))

    def test_leadingGear(self) -> None:
        """Extract leading gear tags via leadingGear and snake_case alias."""
        self.assertEqual(gemini.Prompt.leadingGear("  [medium] go"), "MED")
        self.assertEqual(
            gemini.Prompt.extract_leading_gear("[HIGH]\nRun"), "HIGH"
        )
        self.assertIsNone(gemini.Prompt.leadingGear("plain prompt"))

    def test_attachmentNames(self) -> None:
        """Verify attachmentNames, workflow flags, and default token count."""
        att = takeout.Attachment(
            href="last_test_output-f915628e5d8b876a.txt",
            display_name="last_test_output.txt",
            resolved_filename="last_test_output-f915628e5d8b876a.txt",
        )
        tick = chr(96)
        prompt = gemini.Prompt(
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
        self.assertEqual(prompt.attachmentNames(), ["last_test_output.txt"])
        self.assertEqual(prompt.attachment_names(), ["last_test_output.txt"])
        self.assertEqual(prompt.declared_generated_media_count, 1)
        self.assertGreater(prompt.token_count, 0)
        self.assertIn(
            prompt.token_count_source,
            (
                workspace.GeminiTokenCounter.SOURCE_RUST_TOKENIZER,
                workspace.GeminiTokenCounter.SOURCE_BYTES_ESTIMATE,
            ),
        )

    def test_toDict(self) -> None:
        """Serialize and reload Prompt cleanly via toDict and snake_case aliases."""
        att = takeout.Attachment(
            href="last_test_output-f915628e5d8b876a.txt",
            display_name="last_test_output.txt",
            resolved_filename="last_test_output-f915628e5d8b876a.txt",
        )
        prompt = gemini.Prompt(
            markdown="[HIGH]\nExecute Sprint Batch 1A",
            attachments=[att],
            declared_attachment_count=1,
            declared_generated_media_count=1,
        )
        reloaded = gemini.Prompt.fromDict(prompt.toDict())
        self.assertEqual(reloaded.toDict(), prompt.to_dict())
        self.assertEqual(
            gemini.Prompt.from_dict(prompt.to_dict()).toDict(),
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
            exact_p = gemini.Prompt("alpha beta gamma", token_counter=counter)
            self.assertEqual(exact_p.token_count, 3)
            self.assertEqual(
                exact_p.token_count_source,
                workspace.GeminiTokenCounter.SOURCE_RUST_TOKENIZER,
            )


if __name__ == "__main__":
    unittest.main()
