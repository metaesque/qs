#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.model.Response."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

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
from mxy.qs.takeout.gemini import model  # noqa: E402  # Response


class TestResponse(unittest.TestCase):
    """Verify Response Option 1B methods, telemetry parsing, and aliases."""

    def test_countCodeBlocks(self) -> None:
        """Verify Mode B channel/file extraction, nested fences, and tokens."""
        five_ticks = chr(96) * 5
        three_ticks = chr(96) * 3
        md = (
            "### Batch Summary\n\n"
            f"{five_ticks}text\n"
            "[FILE:qs/lib/python/mxy/qs/Stream.py PART=1/2]\n"
            "def f():\n"
            f"    return '''{three_ticks}python\nnested\n{three_ticks}'''\n"
            "[/FILE:qs/lib/python/mxy/qs/Stream.py]\n\n"
            "[TODO]\n"
            "- [ ] **[GEMX-PROBE-CAP]** Raise 8-step probe limit.\n"
            "[/TODO]\n"
            f"{five_ticks}\n\n"
            "\U0001f4ca Context Telemetry: Turn: #21 | Model: Gemini UI | "
            "Prompt Gear: [HIGH] | Runtime Effort: HIGH (1.00) | "
            "Context: ~850,000 / 1,048,576 tok (81.1% ceiling - RED - TOMBSTONE)"
        )
        resp = model.Response(markdown=md)
        self.assertEqual(resp.char_count, len(md))
        self.assertEqual(resp.code_block_count, 1)
        self.assertEqual(model.Response.count_fenced_code_blocks(md), 1)
        self.assertEqual(resp.capture_channels, ["FILE", "TODO"])
        self.assertEqual(resp.emitted_files, ["qs/lib/python/mxy/qs/Stream.py"])
        self.assertGreater(resp.token_count, 0)
        self.assertIsNotNone(resp.telemetry)
        assert resp.telemetry is not None
        self.assertEqual(resp.telemetry["turn_number"], 21)
        self.assertEqual(resp.telemetry["model_slug"], "gemini-unverified")
        self.assertEqual(resp.telemetry["prompt_gear"], "HIGH")
        self.assertEqual(resp.telemetry["context_tokens_est"], 850000)
        self.assertEqual(resp.telemetry["context_ceiling_tokens"], 1048576)
        self.assertEqual(resp.telemetry["context_band"], "RED")
        self.assertTrue(resp.telemetry["tombstoned"])
        self.assertFalse(resp.telemetry["compacted"])

    def test_parseTelemetry_models(self) -> None:
        """Extract canonical model_slug across Gemini 4, farm, and UI footers."""
        cases = (
            (
                "Context Telemetry: Turn: #1 | Model: Gemini 4 Carbon | "
                "Prompt Gear: [XHIGH] | Context: ~40,000 / 1,048,576 tok (GREEN)",
                "gemini-4-carbon",
            ),
            (
                "Context Telemetry: Turn: #2 | Model: gemini-4-neon | "
                "Prompt Gear: [MED] | Context: ~60,000 / 1,048,576 tok (GREEN)",
                "gemini-4-neon",
            ),
            (
                "Context Telemetry: Turn: #3 | Model: Llama 4 Scout 109B | "
                "Prompt Gear: [LOW] | Context: ~12,000 / 131,072 tok (GREEN)",
                "llama-4-scout-109b",
            ),
            (
                "Context Telemetry: Turn: #4 | Model: Gemini UI (unverified) | "
                "Prompt Gear: [HIGH] | Context: ~90,000 / 1,048,576 tok (GREEN)",
                "gemini-unverified",
            ),
            (
                "Context Telemetry: Turn: #5 | Prompt Gear: [MED] | "
                "Context: ~25,000 / 1,048,576 tok (GREEN)",
                "gemini-unverified",
            ),
        )
        for footer, expected_slug in cases:
            parsed = model.Response.parseTelemetry(footer)
            self.assertIsNotNone(parsed)
            assert parsed is not None
            self.assertEqual(parsed["model_slug"], expected_slug, footer)

    def test_parseTelemetry_tail(self) -> None:
        """Scan trailing 2048 chars first on large responses unless needed."""
        plain_tel = model.Response.parseTelemetry(
            "Context Telemetry: Turn: #3 | Context: ~140,000 / 1,048,576 tok (GREEN)"
        )
        self.assertIsNotNone(plain_tel)
        assert plain_tel is not None
        self.assertEqual(plain_tel["context_tokens_est"], 140000)

        bold_tel = model.Response.parse_telemetry_footer(
            "**Context Telemetry:** Turn: #4 | COMPACTED! | ~840,000 / 1,048,576 tok (RED)"
        )
        self.assertIsNotNone(bold_tel)
        assert bold_tel is not None
        self.assertTrue(bold_tel["compacted"])

        scanned_lengths = []
        orig_re = model.Response.TELEMETRY_LINE_RE

        class _SpyRegex:
            def finditer(self, s: str):  # type: ignore[no-untyped-def]
                scanned_lengths.append(len(s))
                return orig_re.finditer(s)

        huge_code = "x = 1234567890\n" * 8000
        footer = (
            "Context Telemetry: Turn: #9 | Prompt Gear: [MED] | "
            "Runtime Effort: MED (~0.25) | Context: ~210,000 / 1,048,576 tok (GREEN)"
        )
        with patch.object(model.Response, "TELEMETRY_LINE_RE", _SpyRegex()):
            parsed = model.Response.parseTelemetry(huge_code + "\n" + footer)
            self.assertIsNotNone(parsed)
            assert parsed is not None
            self.assertEqual(parsed["turn_number"], 9)
            self.assertEqual(
                scanned_lengths, [model.Response.TELEMETRY_TAIL_CHARS]
            )

            scanned_lengths.clear()
            self.assertIsNone(model.Response.parseTelemetry(huge_code))
            self.assertEqual(
                scanned_lengths, [model.Response.TELEMETRY_TAIL_CHARS]
            )

            scanned_lengths.clear()
            early_footer = footer + "\n" + ("trailing note\n" * 300)
            parsed_early = model.Response.parseTelemetry(early_footer)
            self.assertIsNotNone(parsed_early)
            assert parsed_early is not None
            self.assertEqual(parsed_early["prompt_gear"], "MED")
            self.assertEqual(len(scanned_lengths), 2)

    def test_toDict(self) -> None:
        """Verify media roundtrip, snake_case aliases, and injected counter."""
        media = takeout.Attachment(href="plot.png", logical_name="plot.png")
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
            resp = model.Response(
                "one two three four",
                media_attachments=[media],
                token_counter=counter,
            )
            self.assertEqual(resp.token_count, 4)
            self.assertEqual(
                resp.token_count_source,
                workspace.GeminiTokenCounter.SOURCE_RUST_TOKENIZER,
            )
            reloaded = model.Response.fromDict(resp.toDict())
            self.assertEqual(reloaded.toDict(), resp.to_dict())
            self.assertEqual(
                model.Response.extract_response_metadata(resp.markdown),
                model.Response.extractMeta(resp.markdown),
            )


if __name__ == "__main__":
    unittest.main()
