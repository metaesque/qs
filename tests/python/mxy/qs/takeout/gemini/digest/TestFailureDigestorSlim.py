"""Regression tests for FailureDigestor 25-sprint compaction and tier backfill."""

from types import SimpleNamespace
import unittest

from mxy.qs.takeout.gemini import digest  # FailureDigestor, TierAuditAnalyzer


def _mkTurn(
    prompt_md: str,
    response_md: str,
    channels: tuple = ("PATCH",),
    files: tuple = (),
    gear: str = "MED",
    wall_ms: int = 12400,
    model_slug: str = "gemini-unverified",
) -> SimpleNamespace:
    """Build a Turn stub matching TierAuditAnalyzer and CostCalibrator."""
    return SimpleNamespace(
        turn_index=1,
        timestamp_epoch=1765584000.0,
        model_slug=model_slug,
        prompt_tokens=40,
        response_tokens=150,
        thinking_tokens=0,
        thought_duration_sec=0.0,
        prompt=SimpleNamespace(
            markdown=prompt_md,
            prompt_gear=gear,
            tokens=40,
            prompt_tokens=40,
            attachment_tokens=0,
            attachments=(),
        ),
        response=SimpleNamespace(
            markdown=response_md,
            capture_channels=channels,
            emitted_files=files,
            telemetry={},
            tokens=150,
            response_tokens=150,
            thinking_markdown="",
            thinking_tokens=0,
        ),
        turn_wall_ms=wall_ms,
        turnWallMs=wall_ms,
        ttft_ms=2100,
        ttftMs=2100,
        stream_ms=2000,
        streamMs=2000,
        staged_at_ms=1000,
        sent_at_ms=1100,
        first_chunk_at_ms=3200,
        completed_at_ms=13500,
    )


class TestFailureDigestorSlim(unittest.TestCase):
    """Verifies high-ratio FailureDigestor compaction without signal loss."""

    def test_partitionEpisodes_checklist(self) -> None:
        """Verifier names and exception specs in AUTO-SPRINT stay 1-shot."""
        p_md = (
            "### AUTO-SPRINT BATCH B1 (1/6): Harden parser\n"
            "- Enforce OoGranularityVerifier, OrwStyleVerifier, and "
            "TestMethodAnchorVerifier; raise AssertionError on bad input.\n"
            "### MANDATORY EMISSION & DYNAMIC-SPLIT RULES:\n"
            "1. Emit surgical PATCH blocks."
        )
        r_md = (
            "- Patched Foo.parse cleanly.\n````text\n[PATCH:qs/lib/Foo.py]\n"
            "@@ replace Foo.parse\ndef parse(self):\n    return 1\n"
            "[/PATCH:qs/lib/Foo.py]\n````\n"
            "\U0001f4ca Context Telemetry | Turn: 3 | Model: Gemini 4 Neon | "
            "Runtime Effort: Medium (0.15) | Context: ~85k (GREEN)"
        )
        t1 = _mkTurn(p_md, r_md)
        specs = [{"id": "B1", "title": "Harden parser", "gear": "MED"}]
        eps = digest.FailureDigestor.partitionEpisodes([t1], 0, specs)
        self.assertEqual(len(eps), 1)
        self.assertTrue(eps[0]["one_shot"], "Expected clean batch to be 1-shot")
        self.assertTrue(
            "neon" in eps[0]["model_slug"],
            f"Expected neon model slug, got {eps[0]['model_slug']!r}",
        )
        receipt = digest.FailureDigestor.formatOneShot(eps[0])
        self.assertTrue(
            "qs/lib/Foo.py" in receipt,
            f"Expected PATCH target in 1-shot receipt: {receipt!r}",
        )

    def test_partitionEpisodes_retries(self) -> None:
        """Same-batch retries and Round-2 repairs merge into one episode."""
        t1 = _mkTurn("### AUTO-SPRINT BATCH B2: Build X\nImpl X.", "Draft")
        t2 = _mkTurn("### AUTO-SPRINT BATCH B2: Build X\nRETRYING ABORTED", "Try 2")
        t3 = _mkTurn(
            "### SPRINT AUTOMATED 2-ROUND TRACEBACK REPAIR\nE| FAIL: test_x",
            "Fixed",
        )
        eps = digest.FailureDigestor.partitionEpisodes([t1, t2, t3], 0, [{"id": "B2"}])
        self.assertEqual(len(eps), 1)
        self.assertEqual(len(eps[0]["turns"]), 3)
        self.assertFalse(eps[0]["one_shot"])

    def test_cleanDiagPrompt_slices(self) -> None:
        """Slices, pre-wipe drafts, emission rules, and repair rules collapse."""
        code_body = "\n".join(
            [
                f"def fn_{i}(x):\n    try:\n        return int(x)\n"
                f"    except ValueError:\n        return {i}"
                for i in range(12)
            ]
        )
        draft_body = (
            "[FILE:qs/lib/Big.py]\nclass Big:\n"
            + ("    x = 1\n" * 60)
            + "[/FILE:qs/lib/Big.py]"
        )
        raw_p = (
            "### SPRINT SYNTAX / SCHEMA QUARANTINE SELF-HEAL\n"
            "- Required expected_files for Batch B2:\n"
            "- qs/lib/Big.py\n"
            "- Quarantine Error: [FILE_LINE_CEILING_EXCEEDED] 810L > 750L\n"
            "#### Extracted Failing Slice - qs/lib/Foo.py#fn_0 (L1-L40)\n"
            f"```python\n{code_body}\n```\n"
            "````text\n"
            f"{draft_body}\n"
            "````\n"
            "### MANDATORY EMISSION & DYNAMIC-SPLIT RULES:\n"
            "1. Long boilerplate emission paragraph.\n"
            "### SPRINT 1-ROUND REPAIR RULES:\n"
            "1. Long boilerplate repair paragraph.\n"
            "probe_t1_83f42a.txt"
        )
        seen: dict = {}
        cleaned = digest.FailureDigestor.cleanDiagPrompt(raw_p, seen, 4)
        cleaned2 = digest.FailureDigestor.cleanDiagPrompt(raw_p, seen, 5)
        self.assertTrue(
            "Quarantine Error:" in cleaned,
            f"Expected Quarantine Error in {cleaned!r}",
        )
        self.assertTrue("[Hydrated slice body omitted:" in cleaned)
        self.assertTrue("[FILE RECEIPT] qs/lib/Big.py" in cleaned)
        self.assertFalse("qs/lib/Big.py\n- Quarantine" in cleaned)
        self.assertFalse("Long boilerplate emission" in cleaned)
        self.assertFalse("Long boilerplate repair" in cleaned)
        self.assertFalse("Extracted Failing Slice" in cleaned2)

    def test_cleanDiagPrompt_dedup(self) -> None:
        """Tracebacks shifted only by line numbers deduplicate across turns."""
        tb1 = (
            "```text\nTraceback (most recent call last):\n"
            '  File "/tmp/run_1/Foo.py", line 42, in parse\n'
            "ValueError: bad token\n```"
        )
        tb2 = (
            "```text\nTraceback (most recent call last):\n"
            '  File "/tmp/run_2/Foo.py", line 49, in parse\n'
            "ValueError: bad token\n```"
        )
        seen: dict = {}
        first = digest.FailureDigestor.cleanDiagPrompt(tb1, seen, 5)
        second = digest.FailureDigestor.cleanDiagPrompt(tb2, seen, 6)
        self.assertTrue("ValueError: bad token" in first)
        self.assertTrue("Duplicate error log omitted - identical to Turn 5" in second)

    def test_summarizeModeB_aborted(self) -> None:
        """Nested fences, long prose, and unclosed Mode B blocks compact."""
        prose = "\n".join([f"- Triage bullet {i}" for i in range(18)])
        aborted_md = (
            f"{prose}\n"
            "hcip_v11_po_e69a.txt\n"
            "`````text\n"
            "[FILE:qs/lib/DocGen.py]\n"
            "class DocGen:\n"
            "    sample = '''\n"
            "`````\n"
            "'''\n"
            "[/FILE:qs/lib/DocGen.py]\n"
            "[PATCH:qs/lib/Cut.py]\n"
            "@@ replace Cut.run\n"
            "def run(self):\n"
            "    return 42\n"
        )
        out = digest.FailureDigestor.summarizeModeB(aborted_md)
        self.assertTrue("[FILE RECEIPT] qs/lib/DocGen.py" in out)
        self.assertTrue("[PATCH RECEIPT [UNCLOSED/ABORTED]] qs/lib/Cut.py" in out)
        self.assertTrue("triage prose lines omitted" in out)
        self.assertFalse("return 42" in out)

    def test_renderChatDigest(self) -> None:
        """PATCH-only repair turns report exact target paths in outcome diff."""
        t1 = _mkTurn(
            "### AUTO-SPRINT BATCH B1: Fix A",
            "````text\n[PATCH:qs/lib/A.py]\n@@ replace A.f\ndef f(): pass\n[/PATCH:qs/lib/A.py]\n````\n"
            "\U0001f4ca Context Telemetry | Turn: 3 | Model: Gemini 4 Carbon | Runtime Effort: High (1.00) | Context: ~90k (GREEN)",
        )
        t2 = _mkTurn(
            "### SPRINT AUTOMATED TRACEBACK REPAIR\nAssertionError: 1 != 2",
            "````text\n[PATCH:qs/tests/TestA.py]\n@@ replace TestA.t\ndef t(): pass\n[/PATCH:qs/tests/TestA.py]\n````",
        )
        chat = SimpleNamespace(
            chat_id="deadbeef12345678",
            account="operator@example.com",
            turns=[t1, t2],
            title=lambda: "qs: Sprint TEST",
            dateSpanYmd=lambda: ("2026-12-12", "2026-12-12"),
        )
        metrics = {
            "sprint_id": "TEST-1", "status": "COMPLETED", "planned_batches": 1,
            "setup_turns": 0, "exec_turns": 2, "exec_turn_multiplier": 2.0,
            "actual_turns": 2, "turn_multiplier": 2.0,
            "sprint_update_splits": 0, "repair_turns": 1,
        }
        md, meta = digest.FailureDigestor.renderChatDigest(chat, metrics, 40000)
        self.assertEqual(meta["diagnostic_batches"], 1)
        self.assertTrue(
            "Repair Outcome Diff: Turn 1 (qs/lib/A.py) -> Turn 2 (qs/tests/TestA.py)" in md,
            f"Expected PATCH target paths in diff: {md[ : 400]!r}",
        )
