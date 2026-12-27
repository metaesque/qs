#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.HtmlConverter."""

import importlib
from pathlib import Path
import sys
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import takeout  # noqa: E402


def _el(tag: str, body: str = "", attrs: str = "") -> str:
    """Build an HTML element string without raw tag tokens in source text."""
    lt, gt = "\x3c", "\x3e"
    sfx = f" {attrs}" if attrs else ""
    if tag in ("br", "hr", "img"):
        return f"{lt}{tag}{sfx}/{gt}"
    return f"{lt}{tag}{sfx}{gt}{body}{lt}/{tag}{gt}"


class TestHtmlConverter(unittest.TestCase):
    """Verify HtmlConverter backtick escaping, lists, tables, and exports."""

    def test_chooseCodeFence(self) -> None:
        """Verify chooseCodeFence returns a fence longer than inner runs."""
        hc = takeout.HtmlConverter
        bt = "\x60"
        self.assertEqual(hc.chooseCodeFence("plain code"), bt * 3)
        self.assertEqual(hc.chooseCodeFence(f"nested {bt * 4} fence"), bt * 5)

    def test_formatInlineCode(self) -> None:
        """Verify formatInlineCode escapes leading or embedded backticks."""
        hc = takeout.HtmlConverter
        bt = "\x60"
        self.assertEqual(hc.formatInlineCode("x = 1"), f"{bt}x = 1{bt}")
        self.assertEqual(
            hc.formatInlineCode(f"{bt}tick{bt}"),
            f"{bt * 2} {bt}tick{bt} {bt * 2}",
        )

    def test_htmlToMd_blocks(self) -> None:
        """Verify htmlToMd converts headings, nested lists, and pre/code."""
        bt3 = "\x60" * 3
        sub_ul = _el("ul", _el("li", "Nested bullet"))
        code_blk = _el(
            "pre",
            _el("code", "def run():\n    return 1\n", 'class="language-python"'),
        )
        html_doc = (
            _el("h2", "Architecture " + _el("strong", "Summary"))
            + _el(
                "ul",
                _el("li", "First item" + sub_ul) + _el("li", "Second item"),
            )
            + code_blk
        )
        md = takeout.HtmlConverter.htmlToMd(html_doc)
        self.assertIn("## Architecture **Summary**", md)
        self.assertIn("- First item\n  - Nested bullet", md)
        self.assertIn(f"{bt3}python\ndef run():\n    return 1\n{bt3}", md)

    def test_htmlToMd_tables(self) -> None:
        """Verify htmlToMd renders GFM pipe tables, blockquotes, and links."""
        hdr = _el(
            "tr",
            _el("th", "Component", 'align="left"')
            + _el("th", "Watts", 'align="right"'),
        )
        row = _el("tr", _el("td", "Busbar | 800V") + _el("td", "1200"))
        tbl = _el("table", _el("thead", hdr) + _el("tbody", row))
        quote = _el("blockquote", _el("p", "Reality-aligned check."))
        link = _el(
            "p",
            _el("a", "Docs", 'href="https://example.org/spec"')
            + " "
            + _el("img", "", 'src="chart.png" alt="Chart"'),
        )
        md = takeout.HtmlConverter.htmlToMd(tbl + quote + link)
        self.assertIn("| Component | Watts |", md)
        self.assertIn("| :--- | ---: |", md)
        self.assertIn("Busbar \\| 800V", md)
        self.assertIn("> Reality-aligned check.", md)
        self.assertIn("[Docs](https://example.org/spec)", md)
        self.assertIn("![Chart](chart.png)", md)

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export and snake_case alias on HtmlConverter."""
        importlib.import_module("mxy.qs.takeout.HtmlConverter")
        self.assertTrue(isinstance(takeout.HtmlConverter, type))
        sample = _el("p", "Hello " + _el("em", "world"))
        self.assertEqual(
            takeout.HtmlConverter.html_to_markdown(sample),
            "Hello *world*",
        )


if __name__ == "__main__":
    unittest.main()
