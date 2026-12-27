#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.model.TurnMergePolicy."""

from pathlib import Path
import sys
import unittest

_QS_ROOT = Path(__file__).resolve().parents[6]
_PROJECTS_ROOT = _QS_ROOT.parent
for _p in (
    _QS_ROOT / "lib" / "python",
    _PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from mxy.qs.takeout.gemini import model  # noqa: E402  # Prompt, Response, Turn, TurnMergePolicy

_LT = "\x3c"
_GT = "\x3e"


class TestTurnMergePolicy(unittest.TestCase):
    """Verify 1.5s cross-format timestamp matching, ms upgrades, and guards."""

    def test_hasSubsecPrecision(self) -> None:
        """Verify sub-second detection and abs(dt) <= 1.5s boundary."""
        pol = model.TurnMergePolicy
        self.assertTrue(
            pol.hasSubsecPrecision("2026-12-06T21:58:18.994Z", 1796661498.994)
        )
        self.assertFalse(
            pol.hasSubsecPrecision("2026-12-06T21:58:18Z", 1796661498.0)
        )
        self.assertTrue(pol.tsMatchCrossFmt(1796661498.0, 1796661498.994))
        self.assertTrue(pol.tsMatchCrossFmt(1796661498.0, 1796661499.5))
        self.assertFalse(pol.tsMatchCrossFmt(1796661498.0, 1796661499.51))
        self.assertFalse(pol.tsMatchCrossFmt(0.0, 1796661498.0))

    def test_upgradeTsPrecision(self) -> None:
        """Upgrade 1s local HTML Turn epoch to float ms UTC keeping offset."""
        t_html = model.Turn(
            chat_id="c_ms",
            timestamp_iso="2026-12-06T14:58:18-07:00",
            timestamp_utc="2026-12-06T21:58:18Z",
            timestamp_epoch=1796661498.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt("[HIGH] Check microgrid"),
            response=model.Response("Verified."),
            cell_sha256="11" * 32,
            snapshot_ids=["20261201-074356"],
        )
        t_json = model.Turn(
            chat_id="c_ms",
            timestamp_iso="2026-12-06T21:58:18.994+00:00",
            timestamp_utc="2026-12-06T21:58:18.994Z",
            timestamp_epoch=1796661498.994,
            date_ymd="2026-12-06",
            prompt=model.Prompt("[HIGH] Check microgrid"),
            response=model.Response("Verified."),
            cell_sha256="22" * 32,
            snapshot_ids=["20261206-215946"],
        )
        self.assertTrue(
            model.TurnMergePolicy.upgradeTsPrecision(t_html, t_json)
        )
        self.assertAlmostEqual(t_html.timestamp_epoch, 1796661498.994, places=3)
        self.assertEqual(t_html.timestamp_utc, "2026-12-06T21:58:18.994Z")
        self.assertEqual(t_html.timestamp_iso, "2026-12-06T14:58:18-07:00")
        self.assertFalse(
            model.TurnMergePolicy.upgradeTsPrecision(t_html, t_json)
        )

    def test_hasCitationRedact(self) -> None:
        """Detect standalone-dot items while ignoring fenced code blocks."""
        pol = model.TurnMergePolicy
        self.assertTrue(
            pol.hasCitationRedact("Summary:\n\n- .\n- Valid point")
        )
        self.assertTrue(pol.hasCitationRedact("1. .\n2. Second item"))
        self.assertTrue(
            pol.hasCitationRedact("Intro paragraph.\n\n.\n\nOutro.")
        )
        self.assertTrue(
            pol.hasCitationRedact(
                f"{_LT}ul{_GT}{_LT}li{_GT}.{_LT}/li{_GT}{_LT}/ul{_GT}"
            )
        )
        self.assertTrue(pol.hasCitationRedact(f"{_LT}p{_GT}.{_LT}/p{_GT}"))
        code_only_dot = "Clean prose.\n\n```text\n.\n- .\n```\n\nAll good."
        self.assertFalse(pol.hasCitationRedact(code_only_dot))

    def test_shouldUpgradeResp(self) -> None:
        """Block redacted Takeout responses from overwriting clean prose."""
        pol = model.TurnMergePolicy
        t_dom = model.Turn(
            chat_id="c_red",
            timestamp_iso="2026-12-06T21:00:00Z",
            timestamp_utc="2026-12-06T21:00:00Z",
            timestamp_epoch=1796658000.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt("Summarize quote"),
            response=model.Response(
                "- Simson-Maxwell quoted 2.5 MW CHP units."
            ),
            capture_source="gemx_harvest",
        )
        t_redacted = model.Turn(
            chat_id="c_red",
            timestamp_iso="2026-12-06T21:00:00.500Z",
            timestamp_utc="2026-12-06T21:00:00.500Z",
            timestamp_epoch=1796658000.5,
            date_ymd="2026-12-06",
            prompt=model.Prompt("Summarize quote"),
            response=model.Response(
                "- .\n\nExtra trailing boilerplate making string longer than DOM."
            ),
            capture_source="google_takeout",
        )
        self.assertTrue(pol.isRedactedPair(t_dom, t_redacted))
        self.assertFalse(pol.shouldUpgradeResp(t_dom, t_redacted))
        self.assertTrue(pol.shouldUpgradeResp(t_redacted, t_dom))

        t_clean = model.Turn(
            chat_id="c_red",
            timestamp_iso="2026-12-06T21:00:00Z",
            timestamp_utc="2026-12-06T21:00:00Z",
            timestamp_epoch=1796658000.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt("Summarize quote"),
            response=model.Response(
                "- Simson-Maxwell quoted 2.5 MW CHP units."
            ),
            capture_source="google_takeout",
        )
        self.assertFalse(pol.shouldUpgradeResp(t_clean, t_redacted))
        self.assertTrue(pol.shouldUpgradeResp(t_redacted, t_clean))

    def test_canPairAsTwins(self) -> None:
        """Pair HTML and JSON turns with distinct cell_sha256 iff dt <= 1.5s."""
        pol = model.TurnMergePolicy
        t_html = model.Turn(
            chat_id="c_pair",
            timestamp_iso="2026-12-06T14:00:00-07:00",
            timestamp_utc="2026-12-06T21:00:00Z",
            timestamp_epoch=1796658000.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt("Proceed"),
            response=model.Response("Completed batch one."),
            cell_sha256="aa" * 32,
            snapshot_ids=["snap_html"],
        )
        t_json_same = model.Turn(
            chat_id="c_pair",
            timestamp_iso="2026-12-06T21:00:00.875+00:00",
            timestamp_utc="2026-12-06T21:00:00.875Z",
            timestamp_epoch=1796658000.875,
            date_ymd="2026-12-06",
            prompt=model.Prompt("Proceed"),
            response=model.Response("Completed batch one."),
            cell_sha256="bb" * 32,
            snapshot_ids=["snap_json"],
        )
        t_json_later = model.Turn(
            chat_id="c_pair",
            timestamp_iso="2026-12-06T21:00:03.000+00:00",
            timestamp_utc="2026-12-06T21:00:03.000Z",
            timestamp_epoch=1796658003.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt("Proceed"),
            response=model.Response("Completed batch one."),
            cell_sha256="cc" * 32,
            snapshot_ids=["snap_json"],
        )
        self.assertIsNotNone(
            pol.canPairAsTwins(t_html, t_json_same, allow_index_shift=True)
        )
        self.assertIsNone(
            pol.canPairAsTwins(t_html, t_json_later, allow_index_shift=True)
        )
        best, _ = pol.selectBestTwin([t_json_later, t_html], t_json_same)
        self.assertIs(best, t_html)

    def test_matchClippedPrompt(self) -> None:
        """Match clipped prefixes and reject numeric mismatches."""
        pol = model.TurnMergePolicy
        clipped = pol.matchClippedPrompt(
            "IGH]\nEvaluate thermal storage sizing across winter wind lulls",
            "[HIGH]\nEvaluate thermal storage sizing across winter wind lulls",
        )
        self.assertTrue(clipped["matched"])
        self.assertEqual(clipped["clipped_side"], "a")

        mismatch = pol.matchClippedPrompt(
            "Check batch 1 status now",
            "Check batch 2 status now",
        )
        self.assertFalse(mismatch["matched"])

    def test_detectDivergence(self) -> None:
        """Flag divergent same-slot responses cleanly."""
        t_one = model.Turn(
            chat_id="c_div_pol",
            timestamp_iso="2026-12-06T12:00:00Z",
            timestamp_utc="2026-12-06T12:00:00Z",
            timestamp_epoch=1796625600.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt("Analyze busway sizing for the greenhouse"),
            response=model.Response(
                "Option alpha routes eight hundred volt direct current feeders underground."
            ),
            turn_index=1,
            capture_source="google_takeout",
        )
        t_two = model.Turn(
            chat_id="c_div_pol",
            timestamp_iso="2026-12-06T12:00:00Z",
            timestamp_utc="2026-12-06T12:00:00Z",
            timestamp_epoch=1796625600.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt("Analyze busway sizing for the greenhouse"),
            response=model.Response(
                "Corporate holding structure defers dividend taxation across family branches."
            ),
            turn_index=1,
            capture_source="gemx_harvest",
        )
        div = model.TurnMergePolicy.detectDivergence(t_one, t_two)
        self.assertIsNotNone(div)
        assert div is not None
        self.assertEqual(div["kind"], "response_divergence")

    def test_stripStamps(self) -> None:
        """Verify PROMPT_MATCH_RES patterns match Turn regexes and XHIGH."""
        pol = model.TurnMergePolicy
        self.assertEqual(
            pol.PROMPT_MATCH_RES["leading_gear"].pattern,
            model.Turn.LEADING_GEAR_RE.pattern,
        )
        self.assertEqual(
            pol.PROMPT_MATCH_RES["broken_gear"].pattern,
            model.Turn.BROKEN_LEADING_GEAR_RE.pattern,
        )
        self.assertEqual(
            pol.PROMPT_MATCH_RES["protocol_line"].pattern,
            model.Turn.PROTOCOL_LINE_RE.pattern,
        )
        self.assertEqual(
            pol.PROMPT_MATCH_RES["trailing_protocol"].pattern,
            model.Turn.TRAILING_PROTOCOL_RE.pattern,
        )
        self.assertEqual(
            pol.PROMPT_MATCH_RES["list_or_quote"].pattern,
            model.Turn.LINE_LIST_OR_QUOTE_RE.pattern,
        )
        self.assertEqual(
            pol.PROMPT_MATCH_RES["alnum_words"].pattern,
            model.Turn.ALNUM_WORDS_RE.pattern,
        )
        self.assertEqual(
            pol.PROMPT_MATCH_RES["digits"].pattern,
            model.Turn.DIGITS_RE.pattern,
        )
        for sample in (
            "i like the idea of slicing the schema into clean topic modules",
            "I have attached part01 of the meeting transcript for review",
        ):
            self.assertEqual(pol.stripStamps(sample), sample)
        self.assertEqual(pol.stripStamps("[XHIGH]\nDeep audit"), "Deep audit")


if __name__ == "__main__":
    unittest.main()
