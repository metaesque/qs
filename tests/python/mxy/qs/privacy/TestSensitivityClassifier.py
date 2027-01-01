#!/usr/bin/env python3
"""Unit tests for mxy.qs.privacy.SensitivityClassifier."""

import copy
import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import privacy  # noqa: E402  # SensitivityClassifier


class TestSensitivityClassifier(unittest.TestCase):
    """Verify ordered sensitivity tiers, defaults, JSON overrides, and gating."""

    def test_normalizeTier(self) -> None:
        """Normalize canonical tiers, legacy aliases, and reject invalid labels."""
        cls = privacy.SensitivityClassifier
        self.assertEqual(cls.normalizeTier("PUBLIC"), "public")
        self.assertEqual(cls.normalizeTier("private"), "personal")
        self.assertEqual(cls.normalizeTier("opsec"), "confidential")
        self.assertEqual(cls.normalizeTier("nsfw"), "sensitive")
        self.assertLess(cls.tierRank("public"), cls.tierRank("personal"))
        self.assertLess(cls.tierRank("personal"), cls.tierRank("confidential"))
        self.assertLess(cls.tierRank("confidential"), cls.tierRank("sensitive"))
        with self.assertRaises(ValueError):
            cls.normalizeTier("top_secret")

    def test_normalizeFilter(self) -> None:
        """Normalize max-tier filters including 'all' and reject unknown values."""
        cls = privacy.SensitivityClassifier
        self.assertEqual(cls.normalizeFilter("ALL"), "all")
        self.assertEqual(cls.normalizeFilter("personal"), "personal")
        with self.assertRaises(ValueError):
            cls.normalizeFilter("everything")

    def test_isAllowed(self) -> None:
        """Enforce tier ordering, orthogonal facet gating, and audience presets."""
        cls = privacy.SensitivityClassifier
        self.assertTrue(cls.isAllowed("public", "personal"))
        self.assertTrue(cls.isAllowed("personal", "personal"))
        self.assertFalse(cls.isAllowed("confidential", "personal"))
        self.assertFalse(cls.isAllowed("sensitive", "confidential"))
        self.assertTrue(cls.isAllowed("sensitive", "sensitive"))
        self.assertTrue(cls.isAllowed("sensitive", "all"))
        self.assertTrue(
            cls.isAllowed(
                "confidential",
                "confidential",
                facets=["hedonia_reflective"],
                allowed_facets=["hedonia_reflective", "relationships"],
            )
        )
        self.assertFalse(
            cls.isAllowed(
                "confidential",
                "confidential",
                facets=["finance"],
                allowed_facets=["hedonia_reflective", "relationships"],
            )
        )
        self.assertTrue(
            cls.isAllowed("sensitive", "all", facets=["hedonia_explicit"], allowed_facets=())
        )
        trusted = cls.resolveAudience("trusted")
        self.assertEqual(trusted["max_tier"], "confidential")
        self.assertTrue(trusted["zero_tombstone"])
        self.assertIn("hedonia_reflective", trusted["allowed_facets"])
        self.assertFalse(cls.resolveAudience("root")["zero_tombstone"])
        with self.assertRaises(ValueError):
            cls.resolveAudience("unknown_audience")

    def test_classify_defaults(self) -> None:
        """Apply built-in 27-profile Chrome and account sensitivity defaults."""
        clf = privacy.SensitivityClassifier()
        for sc in ("sensitive@example.com", "ryder", "adult_sub", "xweb", "xweb2"):
            self.assertEqual(clf.classifyTier({"stream": "chrome"}, scope=sc), "sensitive")
        for sc in ("anastasia", "ccs", "sunlife", "vanguard"):
            self.assertEqual(clf.classifyTier({"stream": "chrome"}, scope=sc), "confidential")
        for sc in ("wade@hq.example.com", "operator@example.com", "primary", "blockpower", "peridot"):
            self.assertEqual(clf.classifyTier({"stream": "chrome"}, scope=sc), "personal")
        hist = clf.classify({"stream": "chrome"}, scope="historical_profile_27")
        self.assertEqual(hist["tier"], "personal")
        self.assertIn("stream:chrome=personal", hist["reasons"])
        self.assertFalse(hist["scope_known"])
        self.assertEqual(clf.classifyTier({"stream": "bash"}, scope="unknown"), "personal")

    def test_classify_config(self) -> None:
        """Load optional user rules from external JSON without mutating defaults."""
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp).resolve() / "privacy.json"
            cfg.write_text(
                json.dumps(
                    {
                        "scope_tiers": {"public_blog": "public", "peridot": "confidential"},
                        "stream_defaults": {"weather": "public"},
                    }
                ),
                encoding="utf-8",
            )
            clf = privacy.SensitivityClassifier(config_path=cfg)
            self.assertTrue(clf.config_loaded)
            self.assertEqual(clf.classifyTier({"privacy_tier": "private"}, scope="public_blog"), "public")
            self.assertEqual(clf.classifyTier({}, scope="peridot"), "confidential")
            self.assertEqual(clf.classifyTier({}, stream="weather", scope="unknown"), "public")
            self.assertEqual(clf.classifyTier({}, scope="ryder"), "sensitive")

            bad = Path(tmp).resolve() / "bad.json"
            bad.write_text("{not-json", encoding="utf-8")
            with self.assertRaises(ValueError):
                privacy.SensitivityClassifier(config_path=bad)

    def test_classify_domains(self) -> None:
        """Elevate events matching exact or subdomain URL/domain rules."""
        clf = privacy.SensitivityClassifier(
            rules={"domain_tiers": {"bank.example": "confidential", "adult.invalid": "sensitive"}}
        )
        ev1 = {"stream": "chrome", "attrs": {"url": "https://sub.bank.example/acct"}}
        self.assertEqual(clf.classifyTier(ev1, scope="primary"), "confidential")
        ev2 = {"stream": "chrome", "text_body": "Visited https://www.adult.invalid/v/1"}
        self.assertEqual(clf.classifyTier(ev2, scope="primary"), "sensitive")
        self.assertTrue(clf.isDomainKnown("sub.bank.example"))
        self.assertFalse(clf.isDomainKnown("docs.python.org"))

    def test_classify_paths(self) -> None:
        """Elevate events whose media path or cwd matches configured prefixes."""
        clf = privacy.SensitivityClassifier(
            rules={"path_prefixes": {"/Volumes/Media/NSFW": "sensitive"}}
        )
        ev = {"stream": "vlc", "attrs": {"file_path": "/Volumes/Media/NSFW/clip.mp4"}}
        self.assertEqual(clf.classifyTier(ev, scope="peridot"), "sensitive")
        self.assertTrue(clf.isPathKnown("/Volumes/Media/NSFW/sub/clip.mp4"))
        self.assertFalse(clf.isPathKnown("/Volumes/Media/Documentaries/doc.mp4"))

    def test_classify_keywords(self) -> None:
        """Elevate events matching regex keyword rules and reject broken regex."""
        clf = privacy.SensitivityClassifier(
            rules={"keyword_patterns": [{"pattern": r"\bnda-secret\b", "tier": "confidential"}]}
        )
        ev = {"stream": "emacs", "title": "Drafting NDA-SECRET memo"}
        self.assertEqual(clf.classifyTier(ev, scope="peridot"), "confidential")
        with self.assertRaises(ValueError):
            privacy.SensitivityClassifier(
                rules={"keyword_patterns": [{"pattern": "[unclosed", "tier": "sensitive"}]}
            )

    def test_classify_immutable(self) -> None:
        """Verify classify never mutates verbatim Tier-2 event dictionaries."""
        clf = privacy.SensitivityClassifier()
        ev = {
            "event_id": "e1",
            "stream": "chrome",
            "account": "ryder",
            "privacy_tier": "private",
            "attrs": {"url": "https://example.com/page"},
        }
        snapshot = copy.deepcopy(ev)
        res = clf.classify(ev)
        self.assertEqual(res["tier"], "sensitive")
        self.assertEqual(ev, snapshot)

    def test_filterEvents(self) -> None:
        """Filter events by max_tier and tally redacted counts per stream."""
        clf = privacy.SensitivityClassifier()
        events = [
            {"event_id": "1", "stream": "bash", "account": "peridot"},
            {"event_id": "2", "stream": "gmail", "account": "ccs"},
            {"event_id": "3", "stream": "chrome", "account": "ryder"},
        ]
        res = clf.filterEvents(events, max_tier="personal")
        self.assertEqual(len(res["allowed"]), 1)
        self.assertEqual(res["allowed"][0]["event"]["event_id"], "1")
        self.assertEqual(res["redacted_count"], 2)
        self.assertEqual(res["redacted_by_stream"], {"gmail": 1, "chrome": 1})
        self.assertEqual(res["tier_counts"]["sensitive"], 1)

        res_all = clf.filterEvents(events, max_tier="all")
        self.assertEqual(len(res_all["allowed"]), 3)
        self.assertEqual(res_all["redacted_count"], 0)

    def test_isScopeKnown(self) -> None:
        """Report whether a scope has an explicit built-in or user tier rule."""
        clf = privacy.SensitivityClassifier()
        self.assertTrue(clf.isScopeKnown("operator@example.com"))
        self.assertTrue(clf.isScopeKnown("RYDER"))
        self.assertFalse(clf.isScopeKnown("unclassified_profile"))

    def test_fromPaths(self) -> None:
        """Resolve ~/.config/wmc/qs/privacy.json via Paths.privacyConfigPath()."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            root = base / "projects"
            (root / "qs" / "data").mkdir(parents=True)
            cfg = base / "ext_privacy.json"
            cfg.write_text(
                json.dumps({"scope_tiers": {"custom_box": "sensitive"}}),
                encoding="utf-8",
            )
            paths = qs.Paths(
                projectsRoot=root,
                environ={qs.Paths.ENV_PRIVACY_CONFIG: str(cfg)},
            )
            clf = privacy.SensitivityClassifier.fromPaths(paths)
            self.assertTrue(clf.config_loaded)
            self.assertEqual(clf.classifyTier({}, scope="custom_box"), "sensitive")

    def test_templateConfig(self) -> None:
        """Return starter JSON template containing all 5 rule sections."""
        tpl = privacy.SensitivityClassifier.templateConfig()
        for key in (
            "scope_tiers",
            "domain_tiers",
            "path_prefixes",
            "keyword_patterns",
            "stream_defaults",
        ):
            self.assertIn(key, tpl)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps SensitivityClassifier cleanly."""
        importlib.import_module("mxy.qs.privacy.SensitivityClassifier")
        self.assertTrue(isinstance(privacy.SensitivityClassifier, type))

    def test_classifyChat(self) -> None:
        """Propagate [X], /x, [REFLECT], and [QS-TIER] turn floors up to chat."""
        clf = privacy.SensitivityClassifier()
        chat_x = {
            "chat_id": "c_mix",
            "title": "Routine planning chat",
            "account": "primary",
            "turns": [
                {"prompt_markdown": "Outline weekly schedule", "response_markdown": "Done"},
                {"prompt_markdown": "/x Private candid detail", "response_markdown": "Reply"},
            ],
        }
        verdict = clf.classifyChat(chat_x)
        self.assertEqual(verdict["tier"], "sensitive")
        self.assertIn("hedonia_explicit", verdict["facets"])
        self.assertEqual(verdict["tainted_turn_count"], 1)
        self.assertEqual(verdict["turn_count"], 2)

        chat_ref = {
            "chat_id": "c_ref",
            "title": "[REFLECT] Relationship check-in",
            "account": "primary",
            "turns": [],
        }
        v_ref = clf.classifyChat(chat_ref)
        self.assertEqual(v_ref["tier"], "confidential")
        self.assertIn("hedonia_reflective", v_ref["facets"])

        chat_marker = {
            "chat_id": "c_tag",
            "title": "Vendor notes [QS-TIER: confidential]",
            "account": "primary",
            "turns": [],
        }
        self.assertEqual(clf.classifyChat(chat_marker)["tier"], "confidential")

    def test_filterTurns(self) -> None:
        """Quarantine [X] turns and enforce trusted-friend facet capabilities."""
        clf = privacy.SensitivityClassifier()
        turns = [
            {"prompt_markdown": "Normal day log", "response_markdown": "Logged"},
            {"prompt_markdown": "[REFLECT] Feelings note", "response_markdown": "Noted"},
            {"prompt_markdown": "[X] Explicit turn", "response_markdown": "Kept private"},
            {
                "prompt_markdown": "Tax ledger review",
                "response_markdown": "Summary",
                "privacy_tier": "confidential",
                "facets": ["finance"],
            },
        ]
        fam = clf.filterTurns(turns, audience="family")
        self.assertEqual(len(fam["allowed"]), 1)
        self.assertEqual(fam["redacted_count"], 3)
        self.assertEqual(fam["tainted_tier"], "sensitive")
        self.assertIn("hedonia_explicit", fam["tainted_facets"])

        trusted = clf.filterTurns(turns, audience="trusted")
        self.assertEqual(len(trusted["allowed"]), 2)
        self.assertEqual(trusted["redacted_count"], 2)

        root = clf.filterTurns(turns, audience="root")
        self.assertEqual(len(root["allowed"]), 4)
        self.assertEqual(root["redacted_count"], 0)


if __name__ == "__main__":
    unittest.main()
