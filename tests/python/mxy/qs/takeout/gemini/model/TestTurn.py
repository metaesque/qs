#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.model.Turn."""

import ast
import importlib
import inspect
import json
from pathlib import Path
import re
import sys
import tempfile
from typing import Any
import unittest
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.core import workspace  # noqa: E402  # GeminiTokenCounter
from mxy.qs import takeout  # noqa: E402  # Attachment
from mxy.qs.takeout.gemini import model  # noqa: E402  # Prompt, Response, Turn


class TestTurn(unittest.TestCase):
    """Verify Turn Option 1B surface, aliases, dates, and cross-source merges."""

    @classmethod
    def setUpClass(cls) -> None:
        """Bind a fast offline GeminiTokenCounter to avoid 3.6s Rust load."""
        cls._tok_tmp = tempfile.TemporaryDirectory()
        root = Path(cls._tok_tmp.name).resolve()
        cls._fast_counter = workspace.GeminiTokenCounter(
            projects_root=root,
            tokenizer_path=root / "offline_none.json",
            home_dir=root,
            environ={},
        )
        cls._tok_patchers = []
        for attr in ("getDefault", "get_default"):
            if hasattr(workspace.GeminiTokenCounter, attr):
                patcher = mock.patch.object(
                    workspace.GeminiTokenCounter,
                    attr,
                    return_value=cls._fast_counter,
                )
                patcher.start()
                cls._tok_patchers.append(patcher)

    @classmethod
    def tearDownClass(cls) -> None:
        """Restore GeminiTokenCounter singleton hooks and clean temp dir."""
        for patcher in reversed(getattr(cls, "_tok_patchers", ())):
            patcher.stop()
        cls._tok_patchers = []
        tok_tmp = getattr(cls, "_tok_tmp", None)
        if tok_tmp is not None:
            tok_tmp.cleanup()
            cls._tok_tmp = None

    @staticmethod
    def _mkTurn(
        chat_id: str = "c1",
        prompt_md: str = "hi",
        resp_md: str = "ok",
        iso: str = "2026-12-06T12:00:00Z",
        utc: str = "2026-12-06T12:00:00Z",
        epoch: float = 1796625600.0,
        ymd: str = "2026-12-06",
        **kw: Any,
    ) -> Any:
        """Build a deterministic Turn fixture with optional overrides."""
        p_obj = kw.pop("prompt", None) or model.Prompt(prompt_md)
        r_obj = kw.pop("response", None) or model.Response(resp_md)
        return model.Turn(
            chat_id=chat_id,
            timestamp_iso=iso,
            timestamp_utc=utc,
            timestamp_epoch=epoch,
            date_ymd=ymd,
            prompt=p_obj,
            response=r_obj,
            **kw,
        )

    def test_mergeFrom(self) -> None:
        """Verify thinking traces and identity survive Takeout union merges."""
        ticks = chr(96) * 3
        att_live = takeout.Attachment(href="a.md", size_bytes=2048)
        t_live = self._mkTurn(
            chat_id="chat_abc",
            iso="2026-11-27T06:00:00Z",
            utc="2026-11-27T06:00:00Z",
            epoch=1795759200.0,
            ymd="2026-11-27",
            prompt=model.Prompt("[HIGH]\nDesign archiver", attachments=[att_live]),
            response=model.Response(f"{ticks}python\nx = 1\n{ticks}"),
            turn_index=1,
            thinking_markdown="- Check invariants\n- Verify bounds",
            thought_duration_sec=12.5,
            step_headings=["Check invariants"],
            capture_source="gemx_live",
            sprint_id="sprint-3b",
            account_email="wade@hq.example.com",
            gaia_user_id="100200300",
            url_user_slot="0",
        )
        restored = model.Turn.fromDict(t_live.toDict())
        self.assertEqual(
            restored.thinking_markdown, "- Check invariants\n- Verify bounds"
        )
        self.assertEqual(restored.thought_duration_sec, 12.5)
        self.assertEqual(restored.step_headings, ["Check invariants"])
        self.assertEqual(restored.capture_source, "gemx_live")
        self.assertEqual(restored.account_email, "wade@hq.example.com")

        att_to = takeout.Attachment(href="a.md", sha256="ab" * 32)
        t_to = self._mkTurn(
            chat_id="chat_abc",
            iso="2026-11-27T06:00:00Z",
            utc="2026-11-27T06:00:00Z",
            epoch=1795759200.0,
            ymd="2026-11-27",
            prompt=model.Prompt("[HIGH]\nDesign archiver", attachments=[att_to]),
            resp_md="mangled takeout response longer than code block",
            turn_id=restored.turn_id,
            snapshot_ids=["20261127"],
            capture_source="google_takeout",
        )
        self.assertTrue(restored.mergeFrom(t_to))
        self.assertEqual(
            restored.response.markdown, f"{ticks}python\nx = 1\n{ticks}"
        )
        self.assertEqual(restored.prompt.attachments[0].sha256, "ab" * 32)
        self.assertEqual(restored.snapshot_ids, ["20261127"])

    def test_backfillFrom_dates(self) -> None:
        """Verify epoch<=0 harvest date_ymd upgrades when Takeout has epoch>0."""
        ticks = chr(96) * 3
        t_harv = self._mkTurn(
            chat_id="c_date",
            iso="",
            utc="",
            epoch=0.0,
            ymd="2026-12-01",
            prompt_md="[HIGH]\nEvaluate 800 VDC busway",
            resp_md="Clean GemX DOM table",
            turn_index=1,
            thinking_markdown="- Step 1",
            capture_source="gemx_harvest",
        )
        t_to = self._mkTurn(
            chat_id="c_date",
            iso="2026-11-24T14:22:10-07:00",
            utc="2026-11-24T21:22:10Z",
            epoch=1795555330.0,
            ymd="2026-11-24",
            timestamp_raw="Nov 24, 2026, 2:22:10 PM MST",
            prompt_md="[HIGH]\nEvaluate 800 VDC busway",
            resp_md="Lossier Takeout HTML text that is longer than DOM",
            turn_index=1,
            snapshot_ids=["20261201-074356"],
            capture_source="google_takeout",
        )
        self.assertTrue(t_harv.backfillFrom(t_to))
        self.assertEqual(t_harv.date_ymd, "2026-11-24")
        self.assertEqual(t_harv.timestamp_epoch, 1795555330.0)
        self.assertEqual(t_harv.timestamp_raw, "Nov 24, 2026, 2:22:10 PM MST")

        t_to_first = model.Turn.from_dict(t_to.to_dict())
        t_gx_second = self._mkTurn(
            chat_id="c_date",
            iso="",
            utc="",
            epoch=0.0,
            ymd="2026-12-01",
            prompt_md="[HIGH]\nEvaluate 800 VDC busway",
            resp_md=f"{ticks}python\nv_dc = 800\n{ticks}",
            turn_id=t_to_first.turn_id,
            turn_index=1,
            thinking_markdown="- Recovered thought",
            capture_source="gemx_harvest",
        )
        self.assertTrue(t_to_first.merge_from(t_gx_second))
        self.assertEqual(t_to_first.date_ymd, "2026-11-24")
        self.assertEqual(t_to_first.capture_source, "gemx_harvest")
        self.assertEqual(t_to_first.thinking_markdown, "- Recovered thought")

    def test_detectDivergence(self) -> None:
        """Verify protocol stamps normalize cleanly while real conflicts fire."""
        stamped = (
            "[HIGH]\n\nFirst question about SBD\nSecond question about BRID\n\n"
            "[WMC-KV-PAD v1 chat=abc: 01=2e0140 02=c2b632]\n"
            "[WMC-KV t=1 pin=cfdfeb]"
        )
        takeout_md = (
            "[HIGH]\n1. First question about SBD\n2. Second question about BRID"
        )
        self.assertEqual(
            model.Turn.normPrompt(stamped),
            model.Turn.normalize_prompt_for_matching(takeout_md),
        )
        t_a = self._mkTurn(
            chat_id="c_div",
            prompt_md=takeout_md,
            resp_md="Draft one analyzes solar tracker wind stow speeds at 70 km/h.",
            turn_index=2,
            capture_source="google_takeout",
        )
        t_b = self._mkTurn(
            chat_id="c_div",
            iso="",
            utc="",
            epoch=0.0,
            prompt_md=stamped,
            resp_md="Regenerated draft two computes corporate tax deferral across holds.",
            turn_index=2,
            capture_source="gemx_harvest",
        )
        conflict = model.Turn.detectDivergence(t_a, t_b)
        self.assertIsNotNone(conflict)
        assert conflict is not None
        self.assertEqual(conflict["kind"], "response_divergence")
        self.assertEqual(conflict["turn_index"], 2)

    def test_normSource(self) -> None:
        """Verify unknown capture_source values raise ValueError."""
        self.assertEqual(model.Turn.normSource("gemx_live"), "gemx_live")
        self.assertEqual(
            model.Turn.normalize_capture_source("GEMX_HARVEST"), "gemx_harvest"
        )
        with self.assertRaises(ValueError):
            self._mkTurn(capture_source="unknown_source")

    def test_normProvider(self) -> None:
        """Validate lowercase providers, default URLs, and rejections."""
        t_def = self._mkTurn(chat_id="c_prov_def")
        self.assertEqual(t_def.provider, "gemini")
        self.assertEqual(
            t_def.details_url, "https://gemini.google.com/app/c_prov_def"
        )

        t_cld = self._mkTurn(chat_id="c_claude_1", provider="Claude")
        self.assertEqual(t_cld.provider, "claude")
        self.assertEqual(
            t_cld.details_url, "https://claude.ai/chat/c_claude_1"
        )
        self.assertEqual(model.Turn.normalize_provider("GROK"), "grok")

        with self.assertRaises(ValueError):
            self._mkTurn(provider="anthropic")

    def test_matchPrompts(self) -> None:
        """Verify LEADING_GEAR_RE preserves prose and matches clipped heads."""
        samples = [
            (
                "i like the idea of slicing the schema into modular shards for Wade Holst",
                "ke the idea of slicing the schema into modular shards for Wade Holst",
            ),
            (
                "why does selected text disappear when stamping the composer block",
                "y does selected text disappear when stamping the composer block",
            ),
            (
                "I have attached part01 of the transcript for Paige Holst review",
                "ave attached part01 of the transcript for Paige Holst review",
            ),
            (
                "houston we have a problem with cascading index shifts in sync-audit",
                "ston we have a problem with cascading index shifts in sync-audit",
            ),
        ]
        for full_txt, clip_txt in samples:
            self.assertTrue(
                model.Turn.stripStamps(full_txt).startswith(full_txt[:12])
            )
            res = model.Turn.matchPrompts(clip_txt, full_txt)
            self.assertTrue(res["matched"], full_txt)
            self.assertEqual(res["clipped_side"], "a")

        broken = model.Turn.prompts_match_with_clipping(
            "IGH]\nEvaluate thermal storage sizing across winter wind lulls",
            "[HIGH]\nEvaluate thermal storage sizing across winter wind lulls",
        )
        self.assertTrue(broken["matched"])
        self.assertTrue(
            model.Turn.matchPrompts("y does build fail", "why does build fail")[
                "matched"
            ]
        )
        self.assertFalse(
            model.Turn.matchPrompts(
                "Check batch 1 status now", "Check batch 2 status now"
            )["matched"]
        )

    def test_backfillFrom_tokens(self) -> None:
        """Verify thinking token counts refresh total_tokens on backfill."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            tok_file = root / "tok.json"
            tok_file.write_text('{"ok": true}', encoding="utf-8")

            class _StubTok:
                def encode(
                    self, txt: str, add_special_tokens: bool = False
                ) -> object:
                    return type("_E", (), {"ids": [w for w in txt.split() if w]})()

            cnt = workspace.GeminiTokenCounter(
                projects_root=root,
                tokenizer_path=tok_file,
                tokenizer_loader=lambda _p: _StubTok(),
            )
            t_base = self._mkTurn(
                prompt=model.Prompt("one two", token_counter=cnt),
                response=model.Response("three four five", token_counter=cnt),
                token_counter=cnt,
            )
            self.assertEqual(t_base.total_tokens, 5)
            t_th = self._mkTurn(
                prompt=model.Prompt("one two", token_counter=cnt),
                response=model.Response("three four five", token_counter=cnt),
                turn_id=t_base.turn_id,
                thinking_markdown="step alpha beta gamma",
                token_counter=cnt,
            )
            self.assertTrue(t_base.backfillFrom(t_th))
            self.assertEqual(
                t_base.total_tokens,
                t_base.prompt_tokens
                + t_base.thinking_tokens
                + t_base.response_tokens,
            )

    def test_flow_stripStamps_tail_anchored(self) -> None:
        """Keep mid-sentence protocol references while stripping tail stamps."""
        raw = "\n".join(
            [
                "[HIGH]",
                "Ensure mid-sentence [WMC-KV] and [KV-ACK: COMPACTED] stay intact.",
                "",
                "[WMC-KV-PAD v1 chat=abc: 01=2e0140 02=c2b632]",
                "[WMC-KV t=2 pin=cfdfeb]",
            ]
        )
        stripped = model.Turn.stripStamps(raw)
        self.assertTrue(
            "mid-sentence [WMC-KV] and [KV-ACK: COMPACTED]" in stripped,
            stripped,
        )
        self.assertTrue("01=2e0140" not in stripped, stripped)

        tail = (
            "Final paragraph keeps [WMC-KV] intact. [KV-ACK: T1=cfdfeb]\n"
            "\U0001f4ca Context Telemetry: Turn: #2 | Model: Gemini UI | "
            "Prompt Gear: [HIGH]"
        )
        self.assertEqual(
            model.Turn.strip_protocol_stamps(tail),
            "Final paragraph keeps [WMC-KV] intact.",
        )

    def test_upgradePrompt(self) -> None:
        """Restore clipped GemX prompts from Takeout while keeping DOM tables."""
        t_clip = self._mkTurn(
            chat_id="c_unclip",
            iso="",
            utc="",
            epoch=0.0,
            ymd="2026-12-01",
            prompt=model.Prompt(
                "ston we have a problem with cascading index shifts in sync-audit",
                attachments=[takeout.Attachment(href="pack.txt", size_bytes=4096)],
            ),
            resp_md="| Col | Val |\n| --- | --- |\n| Bus | 800 VDC |",
            turn_index=3,
            thinking_markdown="- Step 1: check alignment",
            capture_source="gemx_harvest",
        )
        t_full = self._mkTurn(
            chat_id="c_unclip",
            iso="2026-11-28T15:00:00Z",
            utc="2026-11-28T15:00:00Z",
            epoch=1795878000.0,
            ymd="2026-11-28",
            prompt=model.Prompt(
                "[HIGH]\nhouston we have a problem with cascading index shifts in sync-audit",
                attachments=[takeout.Attachment(href="pack.txt", sha256="cd" * 32)],
            ),
            resp_md="Col Val Bus 800 VDC flattened takeout html",
            turn_index=3,
            snapshot_ids=["20261201-074356"],
            capture_source="google_takeout",
        )
        self.assertIsNone(model.Turn.detectDivergence(t_clip, t_full))
        self.assertTrue(t_clip.upgradePrompt(t_full))
        self.assertFalse(t_clip.upgradeResponse(t_full))
        self.assertTrue(t_clip.backfillFrom(t_full))
        self.assertEqual(t_clip.prompt.prompt_gear, "HIGH")
        self.assertTrue(
            "| Bus | 800 VDC |" in t_clip.response.markdown,
            t_clip.response.markdown,
        )
        self.assertEqual(t_clip.date_ymd, "2026-11-28")

        t_copy = model.Turn.fromDict(t_full.toDict())
        t_raw = self._mkTurn(
            chat_id="c_unclip",
            iso="",
            utc="",
            epoch=0.0,
            prompt_md="ston we have a problem with cascading index shifts in sync-audit",
            resp_md="| Col | Val |\n| --- | --- |\n| Bus | 800 VDC |",
            turn_index=3,
            thinking_markdown="- Step 1: check alignment",
            capture_source="gemx_harvest",
        )
        self.assertFalse(t_copy.upgrade_clipped_prompt_from(t_raw))
        self.assertTrue(t_copy.upgrade_takeout_response_from(t_raw))
        self.assertTrue(t_copy.prompt.markdown.startswith("[HIGH]\nhouston"))

    def test_ttftMs(self) -> None:
        """Verify stopwatch fields round-trip and compute both properties."""
        turn = self._mkTurn(
            chat_id="c_sw",
            capture_source="gemx_live",
            staged_at_ms=1796385600100,
            sent_at_ms=1796385600450,
            first_chunk_at_ms=1796385602450,
            completed_at_ms=1796385607950,
        )
        self.assertEqual(turn.ttftMs, 2000)
        self.assertEqual(turn.ttft_ms, 2000)
        self.assertEqual(turn.streamMs, 5500)
        self.assertEqual(turn.stream_ms, 5500)
        self.assertEqual(turn.turnWallMs, 7850)
        self.assertEqual(turn.turn_wall_ms, 7850)

        no_stage = model.Turn.fromDict({**turn.toDict(), "staged_at_ms": None})
        self.assertEqual(no_stage.turnWallMs, 7500)

        inv = model.Turn.fromDict(
            {**turn.toDict(), "sent_at_ms": 5000, "first_chunk_at_ms": 4000}
        )
        self.assertIsNone(inv.ttftMs)

    def test_backfillFrom_stopwatch(self) -> None:
        """Verify backfillFrom merges missing stopwatch marks cleanly."""
        t_harv = self._mkTurn(capture_source="gemx_harvest", staged_at_ms=1000)
        t_live = self._mkTurn(
            capture_source="gemx_live",
            staged_at_ms=9999,
            sent_at_ms=1300,
            first_chunk_at_ms=2800,
            completed_at_ms=6300,
        )
        self.assertTrue(t_harv.backfillFrom(t_live))
        self.assertEqual(t_harv.staged_at_ms, 1000)
        self.assertEqual(t_harv.ttftMs, 1500)
        self.assertEqual(t_harv.streamMs, 3500)
        self.assertEqual(t_harv.turnWallMs, 5300)
        self.assertFalse(t_harv.backfill_optional_from(t_live))

    def test_backfillFrom_timings(self) -> None:
        """Preserve positive timings against 0.0 replays and upgrade 0.0 slots."""
        t_pos = self._mkTurn(
            capture_source="gemx_live",
            thought_duration_sec=14.2,
            staged_at_ms=1000,
            sent_at_ms=1200,
            first_chunk_at_ms=2600,
            completed_at_ms=7100,
        )
        t_ghost = self._mkTurn(
            capture_source="gemx_live",
            thought_duration_sec=0.0,
            staged_at_ms=None,
            sent_at_ms=None,
            first_chunk_at_ms=None,
            completed_at_ms=None,
        )
        self.assertFalse(t_pos.backfillFrom(t_ghost))
        self.assertEqual(t_pos.thought_duration_sec, 14.2)
        self.assertEqual(t_pos.sent_at_ms, 1200)
        self.assertEqual(t_pos.completed_at_ms, 7100)

        t_zero = self._mkTurn(
            capture_source="gemx_live",
            thought_duration_sec=0.0,
        )
        self.assertTrue(t_zero.backfillFrom(t_pos))
        self.assertEqual(t_zero.thought_duration_sec, 14.2)
        self.assertEqual(t_zero.sent_at_ms, 1200)
        self.assertEqual(t_zero.completed_at_ms, 7100)

    def test_upgradeResponse(self) -> None:
        """Verify Takeout citation-redacted dots never overwrite clean prose."""
        t_dom = self._mkTurn(
            chat_id="c_red",
            prompt_md="[HIGH]\nAudit citations",
            resp_md=(
                "Key findings:\n\n- Bow River Gas meets specs.\n- Venlo roof sized."
            ),
            capture_source="gemx_live",
        )
        t_red = self._mkTurn(
            chat_id="c_red",
            iso="2026-12-06T12:00:00.750+00:00",
            utc="2026-12-06T12:00:00.750Z",
            epoch=1796625600.75,
            prompt_md="[HIGH]\nAudit citations",
            resp_md="Key findings:\n\n- .\n- .\n\nAdditional ungrounded footer text.",
            turn_id=t_dom.turn_id,
            snapshot_ids=["20261206-215946"],
            capture_source="google_takeout",
        )
        self.assertTrue(t_dom.mergeFrom(t_red))
        self.assertTrue(
            "Bow River Gas" in t_dom.response.markdown,
            t_dom.response.markdown,
        )
        self.assertAlmostEqual(t_dom.timestamp_epoch, 1796625600.75, places=3)

    def test_fromDict(self) -> None:
        """Default legacy Turn JSON lacking provider to gemini."""
        with tempfile.TemporaryDirectory() as tmp:
            legacy_p = Path(tmp).resolve() / "legacy_turn.json"
            raw = self._mkTurn(chat_id="c_leg").toDict()
            raw.pop("provider", None)
            legacy_p.write_text(json.dumps(raw), encoding="utf-8")
            hydrated = model.Turn.fromDict(
                json.loads(legacy_p.read_text(encoding="utf-8"))
            )
            self.assertEqual(hydrated.provider, "gemini")
            t_gpt = model.Turn.from_dict({**raw, "provider": "chatgpt"})
            self.assertEqual(t_gpt.provider, "chatgpt")

    def test_backfillFrom_epoch(self) -> None:
        """Upgrade 1s HTML epoch in place to float ms UTC without downgrade."""
        t_html = self._mkTurn(
            iso="2026-12-06T14:58:18-07:00",
            utc="2026-12-06T21:58:18Z",
            epoch=1796661498.0,
            snapshot_ids=["20261201"],
        )
        t_json = self._mkTurn(
            iso="2026-12-06T21:58:18.994+00:00",
            utc="2026-12-06T21:58:18.994Z",
            epoch=1796661498.994,
            snapshot_ids=["20261206"],
        )
        self.assertTrue(t_html.backfillFrom(t_json))
        self.assertAlmostEqual(t_html.timestamp_epoch, 1796661498.994, places=3)
        t_json.backfillFrom(self._mkTurn(epoch=1796661498.0))
        self.assertAlmostEqual(t_json.timestamp_epoch, 1796661498.994, places=3)

    def test_backfillFrom_provider(self) -> None:
        """Upgrade default gemini provider without overwriting explicit grok."""
        t_base = self._mkTurn(chat_id="c_bf_p")
        t_grok = self._mkTurn(
            chat_id="c_bf_p", turn_id=t_base.turn_id, provider="grok"
        )
        self.assertTrue(t_base.backfillFrom(t_grok))
        self.assertEqual(t_base.provider, "grok")
        t_cld = self._mkTurn(
            chat_id="c_bf_p", turn_id=t_base.turn_id, provider="claude"
        )
        self.assertFalse(t_base.backfillFrom(t_cld))
        self.assertEqual(t_base.provider, "grok")

    def test_backfillFrom_slug(self) -> None:
        """Infer model_slug from telemetry, roundtrip JSON, and backfill."""
        t_unv = self._mkTurn(chat_id="c_ms_1")
        self.assertEqual(t_unv.model_slug, "gemini-unverified")

        footer = (
            "Result ready.\n\n"
            "Context Telemetry: Turn: #1 | Model: Gemini 4 Carbon | "
            "Prompt Gear: [XHIGH] | Context: ~22,000 / 1,048,576 tok (GREEN)"
        )
        t_tel = self._mkTurn(
            chat_id="c_ms_1",
            turn_id=t_unv.turn_id,
            prompt_md="[XHIGH]\nAnalyze grid",
            resp_md=footer,
        )
        self.assertEqual(t_tel.prompt.prompt_gear, "XHIGH")
        self.assertEqual(t_tel.model_slug, "gemini-4-carbon")

        reloaded = model.Turn.fromDict(t_tel.toDict())
        self.assertEqual(reloaded.model_slug, "gemini-4-carbon")

        self.assertTrue(t_unv.backfillFrom(t_tel))
        self.assertEqual(t_unv.model_slug, "gemini-4-carbon")

        t_neon = self._mkTurn(
            chat_id="c_ms_1",
            turn_id=t_unv.turn_id,
            model_slug="gemini-4-neon",
        )
        self.assertFalse(t_unv.backfillFrom(t_neon))
        self.assertEqual(t_unv.model_slug, "gemini-4-carbon")

    def test_computeId(self) -> None:
        """Verify computeId parity, descriptors, allAttachments, and regexes."""
        self.assertIsInstance(ast.parse("x = 1"), ast.Module)
        self.assertTrue(inspect.isdatadescriptor(model.Turn.__dict__["ttftMs"]))
        tid = model.Turn.computeId("c1", "2026-12-06T00:00:00Z", "ab" * 32)
        self.assertEqual(
            tid,
            model.Turn.compute_turn_id("c1", "2026-12-06T00:00:00Z", "ab" * 32),
        )
        a1 = takeout.Attachment(href="p.txt")
        a2 = takeout.Attachment(href="r.png")
        turn = self._mkTurn(
            prompt=model.Prompt("hi", attachments=[a1]),
            response=model.Response("ok", media_attachments=[a2]),
        )
        self.assertEqual(len(turn.allAttachments()), 2)
        self.assertEqual(len(turn.all_attachments()), 2)
        pkg = importlib.import_module("mxy.qs")
        self.assertTrue(hasattr(pkg, "ProviderSpec"))
        for attr in (
            "LEADING_GEAR_RE",
            "PROTOCOL_LINE_RE",
            "TRAILING_PROTOCOL_RE",
        ):
            self.assertIsInstance(getattr(model.Turn, attr), re.Pattern)


if __name__ == "__main__":
    unittest.main()
