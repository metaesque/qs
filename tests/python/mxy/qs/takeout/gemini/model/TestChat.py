#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.model.Chat."""

import json
from pathlib import Path
import sys
import tempfile
from typing import Any
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.core import workspace  # noqa: E402  # GeminiTokenCounter
from mxy.qs.takeout.gemini import model  # noqa: E402  # Chat, Prompt, Response, Turn


class TestChat(unittest.TestCase):
    """Verify Chat Option 1B surface, cross-source merging, and aliases."""

    @staticmethod
    def _mkTurn(
        chat_id: str,
        prompt_md: str,
        resp_md: str,
        iso: str = "2026-11-28T10:00:00Z",
        utc: str = "2026-11-28T10:00:00Z",
        epoch: float = 1795860000.0,
        ymd: str = "2026-11-28",
        **kw: Any,
    ) -> Any:
        """Construct a deterministic Turn fixture for Chat tests."""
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

    def test_mergeChat_harvest(self) -> None:
        """Verify epoch-0 harvest turns merge losslessly with Takeout dates."""
        ticks = chr(96) * 3
        t_harv = self._mkTurn(
            "c_830k",
            "[HIGH]\nBuild microgrid",
            f"{ticks}js\nconst ok = true;\n{ticks}",
            iso="",
            utc="",
            epoch=0.0,
            ymd="2026-12-01",
            turn_index=1,
            thinking_markdown="- Outline step 1",
            capture_source="gemx_harvest",
        )
        c_harv = model.Chat(
            chat_id="c_830k",
            account="wade",
            turns=[t_harv],
            capture_source="gemx_harvest",
            sprint_id="sprint-3b",
            parent_chat_id="c_seed_0",
            account_email="wade@hq.example.com",
            gaia_user_id="gaia_1",
            url_user_slot="0",
        )
        t_to = self._mkTurn(
            "c_830k",
            "[HIGH]\nBuild microgrid",
            "Build microgrid stripped html",
            iso="2026-11-26T18:00:00Z",
            utc="2026-11-26T18:00:00Z",
            epoch=1795716000.0,
            ymd="2026-11-26",
            turn_index=1,
            snapshot_ids=["snap1"],
            capture_source="google_takeout",
        )
        res = c_harv.mergeChat(
            model.Chat("c_830k", turns=[t_to], snapshot_ids=["snap1"])
        )
        self.assertEqual(res["added"], 0)
        self.assertEqual(len(c_harv.turns), 1)
        self.assertEqual(c_harv.turns[0].date_ymd, "2026-11-26")
        self.assertEqual(c_harv.dateSpanYmd(), ("2026-11-26", "2026-11-26"))

        rt = model.Chat.fromDict(c_harv.toDict())
        self.assertEqual(rt.sprint_id, "sprint-3b")
        self.assertEqual(rt.summaryStats()["thinking_turn_count"], 1)

    def test_mergeChat_stamped(self) -> None:
        """Verify HTML vs DOM stamps and lists avoid duplicates across merges."""
        gx_t1 = self._mkTurn(
            "c_stamps",
            (
                "[HIGH]\n\nCheck ITA s. 256 small business deduction firewall\n"
                "Verify 780m MASL continuous generator rating\n\n"
                "[WMC-KV-PAD v1 chat=c_stamps: 01=2e0140]\n[WMC-KV t=1 pin=cfdfeb]"
            ),
            "| Metric | Value |\n| --- | --- |\n| SBD | < 25% |\n",
            iso="",
            utc="",
            epoch=0.0,
            ymd="2026-12-01",
            turn_index=1,
            thinking_markdown="- Verify s. 256",
            capture_source="gemx_harvest",
        )
        to_s1 = self._mkTurn(
            "c_stamps",
            (
                "[HIGH]\n1. Check ITA s. 256 small business deduction firewall\n"
                "2. Verify 780m MASL continuous generator rating"
            ),
            "Metric Value SBD flattened html table with extra trailing text",
            iso="2026-11-29T10:15:00-07:00",
            utc="2026-11-29T17:15:00Z",
            epoch=1795972500.0,
            ymd="2026-11-29",
            turn_index=1,
            snapshot_ids=["snap_nov30"],
            capture_source="google_takeout",
        )
        to_s2 = model.Turn.fromDict(
            {**to_s1.toDict(), "snapshot_ids": ["snap_dec01"]}
        )

        c_to = model.Chat("c_stamps", turns=[to_s1])
        c_to.mergeChat(
            model.Chat("c_stamps", turns=[gx_t1], capture_source="gemx_harvest")
        )
        c_to.merge_chat(model.Chat("c_stamps", turns=[to_s2]))
        self.assertEqual(len(c_to.turns), 1)
        resp_md = c_to.turns[0].response.markdown
        self.assertTrue(
            "| SBD | < 25% |" in resp_md,
            f"Missing SBD row in {len(resp_md)}B (head={resp_md[:120]!r})",
        )
        self.assertEqual(c_to.snapshot_ids, ["snap_dec01", "snap_nov30"])

        c_gx = model.Chat(
            "c_stamps", turns=[gx_t1], capture_source="gemx_harvest"
        )
        c_gx.mergeChat(model.Chat("c_stamps", turns=[to_s1]))
        c_gx.mergeChat(model.Chat("c_stamps", turns=[to_s2]))
        self.assertEqual(len(c_gx.turns), 1)
        self.assertEqual(c_gx.date_span_ymd(), ("2026-11-29", "2026-11-29"))

    def test_dedupTurns(self) -> None:
        """Verify dedupTurns collapses persisted twins while keeping distincts."""
        cid = "0a696a75bd052b92"
        turns = [
            self._mkTurn(cid, "Proceed", "Step one solar.", turn_index=1),
            self._mkTurn(
                cid,
                "ke the idea of slicing the schema into clean topic modules",
                "| Shard | Scope |\n| --- | --- |\n| 01 | Power |",
                iso="",
                utc="",
                epoch=0.0,
                ymd="2026-12-01",
                turn_index=2,
                thinking_markdown="- Slice shards",
                capture_source="gemx_harvest",
            ),
            self._mkTurn(
                cid,
                "i like the idea of slicing the schema into clean topic modules",
                "Shard Scope 01 Power flattened",
                iso="2026-11-28T10:05:00Z",
                utc="2026-11-28T10:05:00Z",
                epoch=1795860300.0,
                turn_index=3,
            ),
            self._mkTurn(
                cid,
                "Proceed",
                "Step three rainwater.",
                iso="2026-11-28T10:25:00Z",
                utc="2026-11-28T10:25:00Z",
                epoch=1795861500.0,
                turn_index=4,
            ),
            self._mkTurn(
                cid,
                "[HIGH]\nPost-Takeout trailing turn",
                "Trailing response.",
                iso="",
                utc="",
                epoch=0.0,
                ymd="2026-12-01",
                turn_index=5,
                capture_source="gemx_harvest",
            ),
        ]
        chat = model.Chat.fromDict(
            {"chat_id": cid, "turns": [t.toDict() for t in turns]}
        )
        self.assertEqual(len(chat.turns), 5)
        res = chat.dedupTurns()
        self.assertEqual(res["removed"], 1)
        self.assertEqual(res["unclipped"], 1)
        self.assertEqual(len(chat.turns), 4)
        self.assertEqual([t.turn_index for t in chat.turns], [1, 2, 3, 4])
        t1_resp = chat.turns[1].response.markdown
        self.assertTrue(
            "| 01 | Power |" in t1_resp,
            f"Missing table row in {len(t1_resp)}B (head={t1_resp[:120]!r})",
        )
        self.assertEqual(chat.turns[1].date_ymd, "2026-11-28")
        self.assertEqual(chat.turns[0].prompt.markdown, "Proceed")
        self.assertEqual(chat.turns[2].prompt.markdown, "Proceed")

    def test_auditConflicts(self) -> None:
        """Verify auditConflicts avoids shifted-index false-positive cascades."""
        m_turns, i_turns = [], []
        cid = "de55c397e2c87958"
        for idx in range(1, 7):
            full_p = f"Analyze subsystem {idx} thermal balance and 800 VDC busway"
            resp_t = f"Verified subsystem {idx} thermal balance and breakers."
            m_p = full_p[4:] if idx == 3 else full_p
            m_turns.append(
                self._mkTurn(
                    cid,
                    m_p,
                    resp_t,
                    epoch=1795953600.0 + idx * 60,
                    ymd="2026-11-29",
                    turn_index=idx,
                    capture_source="gemx_harvest",
                )
            )
            if idx == 3:
                i_turns.append(
                    self._mkTurn(
                        cid,
                        m_p,
                        resp_t,
                        iso="",
                        utc="",
                        epoch=0.0,
                        ymd="2026-12-01",
                        turn_index=len(i_turns) + 1,
                        capture_source="gemx_harvest",
                    )
                )
            i_turns.append(
                self._mkTurn(
                    cid,
                    full_p,
                    resp_t,
                    epoch=1795953600.0 + idx * 60,
                    ymd="2026-11-29",
                    turn_index=len(i_turns) + 1,
                )
            )
        c_m = model.Chat.fromDict(
            {"chat_id": cid, "turns": [t.toDict() for t in m_turns]}
        )
        c_i = model.Chat.fromDict(
            {"chat_id": cid, "turns": [t.toDict() for t in i_turns]}
        )
        aligned = c_m.alignTurns(c_i)
        self.assertEqual(len(aligned["paired"]), 6)
        kinds = [it["kind"] for it in c_m.auditConflicts(c_i)]
        self.assertTrue("prompt_divergence" not in kinds, f"Unexpected: {kinds}")
        self.assertTrue("duplicate_twin_turns" in kinds, f"Missing: {kinds}")
        self.assertTrue(
            "clipped_prompt_recoverable" in kinds, f"Missing: {kinds}"
        )

    def test_summaryStats(self) -> None:
        """Verify summaryStats token totals and Turn-1 inferTitle."""
        self.assertEqual(model.Chat.inferTitle([]), "Untitled Chat")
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
            t1 = self._mkTurn(
                "c_stats",
                "alpha beta",
                "gamma delta epsilon",
                prompt=model.Prompt("alpha beta", token_counter=cnt),
                response=model.Response(
                    "gamma delta epsilon", token_counter=cnt
                ),
                thinking_markdown="think one",
                token_counter=cnt,
            )
            chat = model.Chat("c_stats", account="wade", turns=[t1])
            self.assertEqual(chat.summaryStats()["total_tokens"], 7)

    def test_applyTitle(self) -> None:
        """Verify applyTitle appends title_history and survives merges."""
        t1 = self._mkTurn("c_th", "[HIGH] Sprint P2.9: Gate", "Hardened.")
        chat = model.Chat(
            "c_th", account="wade", title="HCIP: Gate", turns=[t1]
        )
        self.assertTrue(
            chat.applyTitle(
                "chatx: Sprint P2.9 Gate",
                reason="mislabeled_scope",
                updated_at="2026-12-06T20:00:00Z",
            )
        )
        self.assertFalse(chat.apply_title("chatx: Sprint P2.9 Gate"))
        self.assertEqual(chat.title_history[0]["previous_title"], "HCIP: Gate")

        restored = model.Chat.fromDict(chat.toDict())
        target = model.Chat("c_th", account="wade", turns=[t1])
        target.mergeChat(restored)
        self.assertEqual(target.title(), "chatx: Sprint P2.9 Gate")

    def test_mergeChat_json(self) -> None:
        """Deduplicate HTML 1s and JSON ms turns while guarding redactions."""
        cid = "60c09532273eadca"
        h1 = self._mkTurn(
            cid,
            "[HIGH]\nSummarize vendor quotes",
            "Vendor quotes:\n\n- Simson-Maxwell 2.5 MW genset.\n- Dell racks.",
            epoch=1796166605.0,
            turn_index=1,
            capture_source="gemx_harvest",
        )
        j1_red = self._mkTurn(
            cid,
            "[HIGH]\nSummarize vendor quotes",
            "Vendor quotes:\n\n- .\n- .",
            iso="2026-12-01T07:10:05.912+00:00",
            utc="2026-12-01T07:10:05.912Z",
            epoch=1796166605.912,
            turn_index=1,
            capture_source="google_takeout",
        )
        j2_new = self._mkTurn(
            cid, "New turn", "Fresh.", epoch=1796661498.994, turn_index=2
        )
        base = model.Chat(cid, turns=[h1])
        orig_id = base.turns[0].turn_id
        res = base.mergeChat(model.Chat(cid, turns=[j1_red, j2_new]))
        self.assertEqual(res["added"], 1)
        self.assertEqual(len(base.turns), 2)
        self.assertEqual(base.turns[0].turn_id, orig_id)
        self.assertAlmostEqual(
            base.turns[0].timestamp_epoch, 1796166605.912, places=3
        )
        r0 = base.turns[0].response.markdown
        self.assertTrue(
            "Simson-Maxwell" in r0,
            f"Missing unredacted vendor in {len(r0)}B (head={r0[:120]!r})",
        )

    def test_backfillMeta(self) -> None:
        """Validate provider inference, legacy JSON compat, and upsertTurn."""
        t_cld = self._mkTurn("c_p", "Review SSA", "OK", provider="claude")
        inferred = model.Chat("c_p", account="wade", turns=[t_cld])
        self.assertEqual(inferred.provider, "claude")
        self.assertEqual(inferred.url, "https://claude.ai/chat/c_p")

        t2 = self._mkTurn("c_p", "Turn 2", "Done", epoch=1795860600.0)
        self.assertTrue(inferred.upsertTurn(t2))
        self.assertEqual(len(inferred.turns), 2)
        self.assertIsNotNone(inferred.firstTurnAt())
        self.assertIsNotNone(inferred.lastTurnAt())

        with tempfile.TemporaryDirectory() as tmp:
            leg_p = Path(tmp).resolve() / "legacy_chat.json"
            raw = model.Chat("c_leg", account="wade").toDict()
            raw.pop("provider", None)
            leg_p.write_text(json.dumps(raw), encoding="utf-8")
            hyd = model.Chat.from_dict(
                json.loads(leg_p.read_text(encoding="utf-8"))
            )
            self.assertEqual(hyd.provider, "gemini")

        base = model.Chat("c_bf", account="wade")
        self.assertTrue(
            base.backfillMeta(model.Chat("c_bf", provider="chatgpt"))
        )
        self.assertEqual(base.provider, "chatgpt")
        self.assertFalse(
            base.backfill_metadata_from(model.Chat("c_bf", provider="grok"))
        )


if __name__ == "__main__":
    unittest.main()
