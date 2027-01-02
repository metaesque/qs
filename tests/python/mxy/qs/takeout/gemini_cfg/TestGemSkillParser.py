#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini_cfg.GemSkillParser."""

import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs.takeout import gemini_cfg  # noqa: E402  # GemSkillParser


class TestGemSkillParser(unittest.TestCase):
    """Verify Gem, Skill, and Saved Info normalization and directory parsing."""

    def test_normId(self) -> None:
        """Build deterministic lowercase entity_id slugs and hash fallbacks."""
        p = gemini_cfg.GemSkillParser
        self.assertEqual(p.normId("Gem-01", "gem", "My Gem"), "gem:gem_01")
        self.assertEqual(p.normId("", "skill", "Code Review!"), "skill:code_review")
        self.assertEqual(len(p.contentHash("hello")), 64)
        self.assertEqual(p.contentHash("a\r\nb "), p.contentHash("a\nb"))

    def test_parseGem(self) -> None:
        """Normalize Gem JSON fields, knowledge refs, and SHA-256 fingerprint."""
        p = gemini_cfg.GemSkillParser
        gem = p.parseGem(
            {
                "gemId": "hcip-arch",
                "displayName": "HCIP Architect",
                "description": "Power and greenhouse engineering",
                "systemInstructions": "Verify thermodynamics first.\r\n",
                "knowledge": [{"name": "hcip_spec.md"}, "tariffs.pdf"],
                "updateTime": "2026-12-20T10:00:00Z",
            },
            source_rel="Gems/hcip_arch.json",
        )
        self.assertEqual(gem["entity_id"], "gem:hcip_arch")
        self.assertEqual(gem["kind"], "gem")
        self.assertEqual(gem["name"], "HCIP Architect")
        self.assertEqual(gem["instructions"], "Verify thermodynamics first.")
        self.assertEqual(gem["knowledge_refs"], ["hcip_spec.md", "tariffs.pdf"])
        self.assertEqual(gem["updated_at"], "2026-12-20T10:00:00Z")
        self.assertEqual(gem["content_sha256"], p.contentHash("Verify thermodynamics first."))

    def test_parseSkill(self) -> None:
        """Normalize Skill triggers, instructions, and timestamps."""
        p = gemini_cfg.GemSkillParser
        sk = p.parseSkill(
            {
                "id": "sprint_plan",
                "name": "Sprint Planner",
                "triggers": "plan sprint, blueprint",
                "instructions": "Emit RFC 8259 SPRINT manifest.",
                "updated_at": "2026-12-21T08:00:00Z",
            },
            source_rel="Skills/sprint_plan.json",
        )
        self.assertEqual(sk["entity_id"], "skill:sprint_plan")
        self.assertEqual(sk["kind"], "skill")
        self.assertEqual(sk["triggers"], ["plan sprint", "blueprint"])
        self.assertEqual(sk["instructions"], "Emit RFC 8259 SPRINT manifest.")

    def test_parseSavedInfo(self) -> None:
        """Parse Saved Info from wrapped JSON lists and bulleted text."""
        p = gemini_cfg.GemSkillParser
        from_json = p.parseSavedInfo(
            {
                "savedInfo": [
                    {"id": "r1", "text": "Always be candid.", "category": "style"},
                    {"text": "Prefer Python 3.14 on macOS."},
                ]
            },
            source_rel="Saved Info/saved_info.json",
        )
        self.assertEqual(len(from_json), 2)
        self.assertEqual(from_json[0]["entity_id"], "saved_info:r1")
        self.assertEqual(from_json[0]["category"], "style")

        from_txt = p.parseSavedInfo(
            "- Avoid coffee.\n- Use email over phone.\n",
            source_rel="Saved Info/prefs.txt",
        )
        self.assertEqual(len(from_txt), 2)
        self.assertEqual(from_txt[0]["instructions"], "Avoid coffee.")

    def test_parseFile(self) -> None:
        """Parse Markdown frontmatter Gems and reject malformed JSON cleanly."""
        p = gemini_cfg.GemSkillParser
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            md_p = root / "coder.md"
            md_p.write_text(
                "---\nname: Refactor Peer\nupdated_at: 2026-12-22T00:00:00Z\n---\n"
                "# Refactor Peer\nKeep methods under 65 lines.\n",
                encoding="utf-8",
            )
            ents = p.parseFile(md_p, rel_path="Gems/coder.md")
            self.assertEqual(len(ents), 1)
            self.assertEqual(ents[0]["name"], "Refactor Peer")
            self.assertEqual(ents[0]["instructions"], "Keep methods under 65 lines.")

            bad_p = root / "broken.json"
            bad_p.write_text("{not-json", encoding="utf-8")
            self.assertEqual(p.parseFile(bad_p, rel_path="Gems/broken.json"), [])

    def test_parseDir(self) -> None:
        """Walk Takeout/Gemini tree, collect Gems/Skills/Saved Info, skip schedules."""
        p = gemini_cfg.GemSkillParser
        with tempfile.TemporaryDirectory() as tmp:
            g_dir = Path(tmp).resolve() / "Takeout" / "Gemini"
            (g_dir / "Gems").mkdir(parents=True)
            (g_dir / "Skills").mkdir(parents=True)
            (g_dir / "Saved Info").mkdir(parents=True)
            (g_dir / "Scheduled Actions").mkdir(parents=True)

            (g_dir / "Gems" / "gems.json").write_text(
                json.dumps({"gems": [{"id": "g1", "name": "Advisor", "instructions": "Be direct."}]}),
                encoding="utf-8",
            )
            (g_dir / "Skills" / "review.md").write_text(
                "# Code Reviewer\nCheck Option 1B naming.\n", encoding="utf-8"
            )
            (g_dir / "Saved Info" / "saved_info.json").write_text(
                json.dumps(["Live in Alberta."]), encoding="utf-8"
            )
            (g_dir / "Scheduled Actions" / "actions.json").write_text(
                json.dumps([{"title": "Daily Digest", "cadence": "daily", "prompt": "Summarize."}]),
                encoding="utf-8",
            )

            found = p.parseDir(g_dir)
            kinds = [e["kind"] for e in found]
            self.assertEqual(sorted(kinds), ["gem", "saved_info", "skill"])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps GemSkillParser cleanly."""
        importlib.import_module("mxy.qs.takeout.gemini_cfg.GemSkillParser")
        self.assertTrue(isinstance(gemini_cfg.GemSkillParser, type))


if __name__ == "__main__":
    unittest.main()
