#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gmail.EmailClassifier."""

import importlib
from pathlib import Path
import sys
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs.takeout import gmail  # noqa: E402  # EmailClassifier


class TestEmailClassifier(unittest.TestCase):
    """Verify 4-tier email classification and sub-email discourse pairing."""

    def test_extractAddrs(self) -> None:
        """Verify extractAddrs parses RFC 2822 lists and deduplicates."""
        raw = 'Wade Holst <Operator@Example.com>, "Alice" <alice@x.com>, operator@example.com'
        self.assertEqual(
            gmail.EmailClassifier.extractAddrs(raw),
            ["operator@example.com", "alice@x.com"],
        )
        self.assertEqual(gmail.EmailClassifier.extractAddrs(""), [])

    def test_normOwnerEmails(self) -> None:
        """Verify normOwnerEmails merges explicit list, account, and default."""
        cls = gmail.EmailClassifier
        self.assertEqual(
            cls.normOwnerEmails(["Wade <wade@hq.example.com>"], account="a@b.com"),
            {"wade@hq.example.com", "a@b.com"},
        )
        self.assertEqual(
            cls.normOwnerEmails(None, account="not-an-email"),
            {"operator@example.com"},
        )

    def test_isBulk(self) -> None:
        """Verify isBulk detects List-Id, Unsubscribe, Precedence, Auto, Feedback."""
        cls = gmail.EmailClassifier
        hit1, r1 = cls.isBulk({"List-Id": "<news.example.com>"})
        self.assertTrue(hit1)
        self.assertIn("list-id", r1)

        hit2, r2 = cls.isBulk({"Precedence": "bulk", "List-Unsubscribe": "<mailto:u@x>"})
        self.assertTrue(hit2)
        self.assertIn("precedence:bulk", r2)

        hit3, _ = cls.isBulk({"Auto-Submitted": "no", "Precedence": "first-class"})
        self.assertFalse(hit3)

        hit4, r4 = cls.isBulk({"Auto-Submitted": "auto-generated", "Feedback-ID": "123"})
        self.assertTrue(hit4)
        self.assertIn("auto-submitted:auto-generated", r4)
        self.assertIn("feedback-id", r4)

    def test_isTransactional(self) -> None:
        """Verify isTransactional matches noreply senders and receipt subjects."""
        cls = gmail.EmailClassifier
        t1, r1 = cls.isTransactional("no-reply@bank.ca", "Monthly statement ready")
        self.assertTrue(t1)
        self.assertIn("sender:no-reply", r1)
        self.assertIn("subject:transactional", r1)

        t2, _ = cls.isTransactional("alice@example.com", "Lunch tomorrow?")
        self.assertFalse(t2)

    def test_classify(self) -> None:
        """Verify classify maps messages accurately across Tiers S, A, B, and C."""
        cls = gmail.EmailClassifier
        tier_s = cls.classify({
            "from_header": "Wade Holst <operator@example.com>",
            "to_header": "alice@example.com",
            "gm_labels": ["[Gmail]/Sent Mail"],
            "subject": "Re: Site plan",
            "headers": {},
        })
        self.assertEqual(tier_s["tier"], "S")
        self.assertEqual(tier_s["tier_label"], "authored_human")
        self.assertEqual(tier_s["significance"], 100)
        self.assertTrue(tier_s["is_owner"])

        tier_a = cls.classify({
            "from_header": "Alice <alice@example.com>",
            "to_header": "operator@example.com",
            "gm_labels": ["Inbox"],
            "subject": "Site plan thoughts",
            "headers": {},
        })
        self.assertEqual(tier_a["tier"], "A")
        self.assertEqual(tier_a["tier_label"], "direct_human_inbound")
        self.assertEqual(tier_a["significance"], 80)

        tier_b = cls.classify({
            "from_header": "billing@vendor.com",
            "subject": "Your invoice #4421",
            "headers": {},
        })
        self.assertEqual(tier_b["tier"], "B")
        self.assertEqual(tier_b["tier_label"], "transactional_record")
        self.assertEqual(tier_b["significance"], 50)

        tier_c = cls.classify({
            "from_header": "digest@newsletter.com",
            "subject": "Weekly digest",
            "headers": {"list-unsubscribe": "<https://unsub.example>"},
        })
        self.assertEqual(tier_c["tier"], "C")
        self.assertEqual(tier_c["tier_label"], "bulk_or_automated")
        self.assertEqual(tier_c["significance"], 20)

    def test_classify_auto(self) -> None:
        """Verify owner auto-responder is classified as Tier C, not Tier S."""
        res = gmail.EmailClassifier.classify({
            "from_header": "operator@example.com",
            "gm_labels": ["[Gmail]/Sent Mail"],
            "subject": "Out of office",
            "headers": {"auto-submitted": "auto-replied"},
        })
        self.assertEqual(res["tier"], "C")
        self.assertFalse(res["is_owner"])

    def test_buildExchanges(self) -> None:
        """Verify buildExchanges emits one unit per interleaved inline quote."""
        msg = {
            "message_id": "<m2@ex.com>",
            "in_reply_to": "<m1@ex.com>",
            "gm_thrid": "t100",
            "from_header": "operator@example.com",
            "gm_labels": ["[Gmail]/Sent Mail"],
            "text_body": (
                "> Q1: Target coolant supply?\n"
                "45 C closed-loop.\n\n"
                "> Q2: Peak load?\n"
                "Under 2 MW.\n"
            ),
            "headers": {},
        }
        units = gmail.EmailClassifier.buildExchanges(msg)
        self.assertEqual(len(units), 2)
        self.assertEqual(units[0]["kind"], "inline_quote_reply")
        self.assertEqual(units[0]["stimulus_text"], "Q1: Target coolant supply?")
        self.assertEqual(units[0]["response_text"], "45 C closed-loop.")
        self.assertTrue(units[0]["response_is_owner"])
        self.assertEqual(units[1]["stimulus_text"], "Q2: Peak load?")
        self.assertEqual(units[1]["response_text"], "Under 2 MW.")

    def test_buildExchanges_parent(self) -> None:
        """Verify non-inlined replies pair with parent fresh text via ID/thrid."""
        parent = {
            "message_id": "<p1@ex.com>",
            "gm_thrid": "t200",
            "sender_email": "alice@example.com",
            "fresh_body": "Can we move the Tuesday council briefing to 10 AM?",
        }
        reply_by_id = {
            "message_id": "<r1@ex.com>",
            "in_reply_to": "<p1@ex.com>",
            "gm_thrid": "t200",
            "from_header": "operator@example.com",
            "text_body": (
                "Yes, 10 AM works well.\n\n"
                "On Fri Alice wrote:\n"
                "> Can we move the Tuesday council briefing to 10 AM?\n"
            ),
            "headers": {},
        }
        u1 = gmail.EmailClassifier.buildExchanges(
            reply_by_id, parent_map={"<p1@ex.com>": parent}
        )
        self.assertEqual(len(u1), 1)
        self.assertEqual(u1[0]["kind"], "parent_reply")
        self.assertEqual(u1[0]["link_source"], "in_reply_to")
        self.assertEqual(u1[0]["stimulus_text"], parent["fresh_body"])
        self.assertEqual(u1[0]["response_text"], "Yes, 10 AM works well.")

        reply_by_thrid = dict(reply_by_id)
        reply_by_thrid["in_reply_to"] = ""
        u2 = gmail.EmailClassifier.buildExchanges(
            reply_by_thrid, parent_map={}, prev_msg=parent
        )
        self.assertEqual(len(u2), 1)
        self.assertEqual(u2[0]["link_source"], "gm_thrid")

    def test_enrichThread(self) -> None:
        """Verify enrichThread sorts chronologically and builds both pair types."""
        msgs = [
            {
                "message_id": "<m2@ex.com>",
                "in_reply_to": "<m1@ex.com>",
                "gm_thrid": "t300",
                "timestamp_epoch_ms": 2000,
                "from_header": "operator@example.com",
                "text_body": (
                    "Confirmed for Friday.\n\n"
                    "On Thu Alice wrote:\n> Does Friday work?\n"
                ),
                "headers": {},
            },
            {
                "message_id": "<m1@ex.com>",
                "gm_thrid": "t300",
                "timestamp_epoch_ms": 1000,
                "from_header": "alice@example.com",
                "text_body": "Does Friday work?",
                "headers": {},
            },
            {
                "message_id": "<m3@ex.com>",
                "in_reply_to": "<m2@ex.com>",
                "gm_thrid": "t300",
                "timestamp_epoch_ms": 3000,
                "from_header": "alice@example.com",
                "text_body": "> Confirmed for Friday.\nGreat, see you then!",
                "headers": {},
            },
        ]
        enriched = gmail.EmailClassifier.enrichThread(msgs)
        self.assertEqual(
            [m["message_id"] for m in enriched],
            ["<m1@ex.com>", "<m2@ex.com>", "<m3@ex.com>"],
        )
        self.assertEqual(enriched[0]["exchange_units"], [])
        self.assertEqual(enriched[1]["tier"], "S")
        self.assertEqual(enriched[1]["exchange_units"][0]["kind"], "parent_reply")
        self.assertEqual(
            enriched[1]["exchange_units"][0]["stimulus_text"],
            "Does Friday work?",
        )
        self.assertEqual(
            enriched[2]["exchange_units"][0]["kind"], "inline_quote_reply"
        )
        self.assertEqual(
            enriched[2]["exchange_units"][0]["response_text"],
            "Great, see you then!",
        )

    def test_summarizeTiers(self) -> None:
        """Verify summarizeTiers aggregates S/A/B/C and exchange unit counts."""
        rows = [
            {"tier": "S", "exchange_units": [{"kind": "inline_quote_reply"}]},
            {"tier": "A", "exchange_units": [{"kind": "parent_reply"}]},
            {"tier": "B", "exchange_units": []},
            {"tier": "C", "exchange_units": []},
        ]
        summary = gmail.EmailClassifier.summarizeTiers(rows)
        self.assertEqual(summary["total_messages"], 4)
        self.assertEqual(
            summary["tier_counts"], {"S": 1, "A": 1, "B": 1, "C": 1}
        )
        self.assertEqual(summary["exchange_units_total"], 2)
        self.assertEqual(summary["inline_exchange_units"], 1)
        self.assertEqual(summary["parent_exchange_units"], 1)

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps EmailClassifier cleanly."""
        importlib.import_module("mxy.qs.takeout.gmail.EmailClassifier")
        self.assertTrue(isinstance(gmail.EmailClassifier, type))


if __name__ == "__main__":
    unittest.main()
