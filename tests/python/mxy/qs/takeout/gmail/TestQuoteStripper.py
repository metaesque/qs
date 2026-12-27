#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gmail.QuoteStripper."""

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

from mxy.qs.takeout import gmail  # noqa: E402  # QuoteStripper


class TestQuoteStripper(unittest.TestCase):
    """Verify strictly terminal footer stripping and inline quote pairing."""

    def test_isQuoteLine(self) -> None:
        """Verify isQuoteLine detects leading '>' markers accurately."""
        cls = gmail.QuoteStripper
        self.assertTrue(cls.isQuoteLine("> Quoted line"))
        self.assertTrue(cls.isQuoteLine("  >> Nested quote"))
        self.assertFalse(cls.isQuoteLine("Fresh text > not a quote"))
        self.assertFalse(cls.isQuoteLine(""))

    def test_isMobileSig(self) -> None:
        """Verify isMobileSig matches common mobile footer signatures."""
        cls = gmail.QuoteStripper
        self.assertTrue(cls.isMobileSig("Sent from my iPhone"))
        self.assertTrue(cls.isMobileSig("Sent from my Pixel 10"))
        self.assertTrue(cls.isMobileSig("Get Outlook for iOS"))
        self.assertFalse(cls.isMobileSig("I sent the file from my office."))

    def test_isAttribution(self) -> None:
        """Verify isAttribution detects 1-line and wrapped 2-line headers."""
        cls = gmail.QuoteStripper
        single = ["On Fri, Dec 18, 2026 at 10:00 AM Alice <a@x.com> wrote:"]
        self.assertEqual(cls.isAttribution(single, 0), 1)

        wrapped = [
            "On Fri, Dec 18, 2026 at 10:00 AM Alice Example",
            "<alice@example.com> wrote:",
        ]
        self.assertEqual(cls.isAttribution(wrapped, 0), 2)
        self.assertEqual(cls.isAttribution(["> On Fri Alice wrote:"], 0), 0)
        self.assertEqual(cls.isAttribution(["Regular sentence."], 0), 0)

    def test_isFooterMarker(self) -> None:
        """Verify isFooterMarker detects Original Message and Outlook headers."""
        cls = gmail.QuoteStripper
        self.assertTrue(
            cls.isFooterMarker(["-----Original Message-----"], 0)
        )
        outlook = [
            "From: Alice <alice@example.com>",
            "Sent: Friday, December 18, 2026 9:00 AM",
            "To: Wade <wade@example.com>",
            "Subject: Site visit",
        ]
        self.assertTrue(cls.isFooterMarker(outlook, 0))
        self.assertFalse(cls.isFooterMarker(["From: solo line", "Body"], 0))

    def test_stripFooter(self) -> None:
        """Verify stripFooter removes terminal quoted thread footer + bytes."""
        body = (
            "Sounds great, let us meet at 2 PM.\n\n"
            "On Fri, Dec 18, 2026 at 9:00 AM Alice <a@example.com> wrote:\n"
            "> Are you free at 2 PM?\n"
            "> We can review the thermal loop.\n\n"
            "Sent from my iPhone\n"
        )
        res = gmail.QuoteStripper.stripFooter(body)
        self.assertTrue(res["had_footer"])
        self.assertFalse(res["had_inline_quotes"])
        self.assertEqual(res["stripped_body"], "Sounds great, let us meet at 2 PM.")
        self.assertTrue("Are you free at 2 PM?" in res["footer_text"])
        self.assertGreater(res["footer_stripped_bytes"], 40)

    def test_stripFooter_outlook(self) -> None:
        """Verify stripFooter trims unquoted Outlook Original Message blocks."""
        body = (
            "Approved.\n\n"
            "-----Original Message-----\n"
            "From: Bob <bob@example.com>\n"
            "Sent: Fri, Dec 18, 2026 8:00 AM\n"
            "To: Wade <wade@example.com>\n"
            "Subject: Pump quote\n\n"
            "Please approve the pump quote.\n"
        )
        res = gmail.QuoteStripper.stripFooter(body)
        self.assertTrue(res["had_footer"])
        self.assertEqual(res["stripped_body"], "Approved.")
        self.assertTrue("Original Message" in res["footer_text"])

    def test_stripFooter_inline(self) -> None:
        """Verify stripFooter NEVER strips interleaved inline quotes."""
        body = (
            "On Fri, Dec 18, 2026 Alice wrote:\n"
            "> Question 1: Power budget?\n"
            "Under 2 MW closed-loop.\n\n"
            "> Question 2: Coolant temp?\n"
            "Target 45 C supply.\n\n"
            "On Thu, Dec 17, 2026 Bob wrote:\n"
            "> Old unrelated footer line.\n"
        )
        res = gmail.QuoteStripper.stripFooter(body)
        self.assertTrue(res["had_inline_quotes"])
        self.assertTrue(res["had_footer"])
        self.assertTrue("> Question 1: Power budget?" in res["stripped_body"])
        self.assertTrue("> Question 2: Coolant temp?" in res["stripped_body"])
        self.assertTrue("Target 45 C supply." in res["stripped_body"])
        self.assertFalse("Old unrelated footer line." in res["stripped_body"])
        self.assertTrue("Old unrelated footer line." in res["footer_text"])

    def test_splitDiscourse(self) -> None:
        """Verify splitDiscourse extracts ordered inline pairs and fresh_body."""
        body = (
            "Hi Alice, answers inline:\n\n"
            "> Question 1: Power budget?\n"
            "Under 2 MW closed-loop.\n\n"
            "> Question 2: Coolant temp?\n"
            "Target 45 C supply.\n\n"
            "On Thu, Dec 17, 2026 Bob wrote:\n"
            "> Terminal thread history.\n"
        )
        res = gmail.QuoteStripper.splitDiscourse(body)
        self.assertTrue(res["has_inline_quotes"])
        self.assertEqual(len(res["inline_pairs"]), 2)
        self.assertEqual(
            res["inline_pairs"][0],
            {
                "quote_text": "Question 1: Power budget?",
                "reply_text": "Under 2 MW closed-loop.",
            },
        )
        self.assertEqual(
            res["inline_pairs"][1],
            {
                "quote_text": "Question 2: Coolant temp?",
                "reply_text": "Target 45 C supply.",
            },
        )
        self.assertTrue("Hi Alice, answers inline:" in res["fresh_body"])
        self.assertTrue("Target 45 C supply." in res["fresh_body"])
        self.assertFalse("Question 1" in res["fresh_body"])
        self.assertFalse("Terminal thread history." in res["fresh_body"])

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps QuoteStripper cleanly."""
        importlib.import_module("mxy.qs.takeout.gmail.QuoteStripper")
        self.assertTrue(isinstance(gmail.QuoteStripper, type))


if __name__ == "__main__":
    unittest.main()
