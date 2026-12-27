#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.chrome.ChromeMetaParser."""

import importlib
import io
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

from mxy.qs.takeout import chrome  # noqa: E402  # ChromeMetaParser


class TestChromeMetaParser(unittest.TestCase):
    """Verify Chrome Extensions.json and SyncSettings.json parsing and redaction."""

    def test_findMetaFiles(self) -> None:
        """Locate Extensions.json and SyncSettings.json inside Chrome dir."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "Chrome"
            root.mkdir()
            empty = chrome.ChromeMetaParser.findMetaFiles(root)
            self.assertIsNone(empty["extensions"])
            self.assertIsNone(empty["sync_settings"])

            ext_p = root / "Extensions.json"
            sync_p = root / "SyncSettings.json"
            ext_p.write_text('{"Extensions": []}', encoding="utf-8")
            sync_p.write_text("{}", encoding="utf-8")
            found = chrome.ChromeMetaParser.findMetaFiles(root)
            self.assertEqual(found["extensions"], ext_p)
            self.assertEqual(found["sync_settings"], sync_p)

    def test_isSensitiveKey(self) -> None:
        """Identify secret, token, cookie, and credential setting keys."""
        cls = chrome.ChromeMetaParser
        for key in (
            "google.auth_token",
            "sync.oauth_refresh",
            "profile.password_manager_secret",
            "session_cookie_jar",
            "custom.api_key",
            "csrf_state",
        ):
            self.assertTrue(cls.isSensitiveKey(key), key)
        for safe in ("browser.theme.color", "intl.accept_languages", ""):
            self.assertFalse(cls.isSensitiveKey(safe), safe)

    def test_scrubValue(self) -> None:
        """Recursively redact sensitive keys and scrub embedded URLs."""
        cls = chrome.ChromeMetaParser
        raw = {
            "homepage": "https://user:pw@example.com/start?access_token=tok1&q=news",
            "oauth_token": "super_secret_token",
            "nested": [
                {"session_id": "sid_999", "label": "ok"},
                "https://docs.python.org/3/?api_key=k123",
            ],
        }
        clean, cnt = cls.scrubValue(raw)
        self.assertEqual(clean["homepage"], "https://example.com/start?q=news")
        self.assertEqual(clean["oauth_token"], cls.REDACTED_VALUE)
        self.assertEqual(clean["nested"][0]["session_id"], cls.REDACTED_VALUE)
        self.assertEqual(clean["nested"][0]["label"], "ok")
        self.assertEqual(clean["nested"][1], "https://docs.python.org/3/")
        self.assertEqual(cnt, 5)

    def test_normExtension(self) -> None:
        """Scrub update_url before hashing and produce deterministic digests."""
        cls = chrome.ChromeMetaParser
        raw_a = {
            "id": "cjpalhdlnbpafiamejdnhcphjbkeiagm",
            "name": "  uBlock   Origin ",
            "version": "1.60.0",
            "enabled": True,
            "incognito_enabled": True,
            "update_url": "https://clients2.google.com/service/update2/crx?token=t1",
            "disable_reasons": [],
        }
        raw_b = dict(raw_a)
        raw_b["update_url"] = (
            "https://clients2.google.com/service/update2/crx?token=t2"
        )
        rec_a = cls.normExtension(raw_a, account="wade")
        rec_b = cls.normExtension(raw_b, account="wade")
        self.assertIsNotNone(rec_a)
        self.assertIsNotNone(rec_b)
        assert rec_a is not None and rec_b is not None
        self.assertEqual(rec_a["name"], "uBlock Origin")
        self.assertEqual(
            rec_a["update_url"],
            "https://clients2.google.com/service/update2/crx",
        )
        self.assertEqual(rec_a["redacted_count"], 1)
        self.assertEqual(rec_a["content_sha256"], rec_b["content_sha256"])
        self.assertTrue(rec_a["event_id"].startswith("tko_che_"))
        self.assertIsNone(cls.normExtension({}))

    def test_normSetting(self) -> None:
        """Redact sensitive SyncSettings keys and scrub search engine URLs."""
        cls = chrome.ChromeMetaParser
        sec = cls.normSetting(
            "Preferences",
            {"name": "account.refresh_token", "value": "secret_val"},
            account="wade",
        )
        self.assertIsNotNone(sec)
        assert sec is not None
        self.assertEqual(sec["value"], cls.REDACTED_VALUE)
        self.assertEqual(sec["redacted_count"], 1)
        self.assertTrue(sec["event_id"].startswith("tko_chs_"))

        eng = cls.normSetting(
            "Search Engines",
            {
                "short_name": "Kagi",
                "keyword": "kagi",
                "url": "https://kagi.com/search?q={searchTerms}&token=k_secret",
            },
            account="wade",
        )
        self.assertIsNotNone(eng)
        assert eng is not None
        self.assertEqual(eng["setting_key"], "Kagi")
        self.assertFalse("k_secret" in eng["value"]["url"])
        self.assertEqual(eng["redacted_count"], 1)

    def test_parseExtensions(self) -> None:
        """Parse Extensions.json from disk and enforce max_bytes ceiling."""
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp).resolve() / "Extensions.json"
            payload = {
                "Extensions": [
                    {
                        "id": "ext1",
                        "name": "GemX",
                        "version": "2.0.0",
                        "enabled": True,
                    }
                ]
            }
            p.write_text("\ufeff" + json.dumps(payload), encoding="utf-8")
            recs = chrome.ChromeMetaParser.parseExtensions(p, account="acct1")
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0]["extension_id"], "ext1")
            self.assertEqual(recs[0]["account"], "acct1")

            with self.assertRaises(ValueError):
                chrome.ChromeMetaParser.parseExtensions(p, max_bytes=10)
            with self.assertRaises(FileNotFoundError):
                chrome.ChromeMetaParser.parseExtensions(
                    Path(tmp).resolve() / "absent.json"
                )

    def test_parseSyncSettings(self) -> None:
        """Parse multi-section SyncSettings.json with secret redaction."""
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp).resolve() / "SyncSettings.json"
            payload = {
                "Preferences": [
                    {"name": "browser.show_home_button", "value": "true"},
                    {"name": "sync.oauth_token", "value": "raw_tok_123"},
                ],
                "Themes": {"use_system_theme": True},
            }
            p.write_text("\ufeff" + json.dumps(payload), encoding="utf-8")
            recs = chrome.ChromeMetaParser.parseSyncSettings(p, account="acct1")
            self.assertEqual(len(recs), 3)
            by_key = {r["setting_key"]: r for r in recs}
            self.assertEqual(
                by_key["sync.oauth_token"]["value"],
                chrome.ChromeMetaParser.REDACTED_VALUE,
            )
            self.assertEqual(by_key["browser.show_home_button"]["value"], "true")
            self.assertTrue(by_key["use_system_theme"]["value"])

    def test_iterExtensions(self) -> None:
        """Support bare JSON lists and fail closed on invalid root types."""
        cls = chrome.ChromeMetaParser
        bare = json.dumps([{"id": "a1", "name": "Alpha", "version": "1.0"}])
        recs = list(cls.iterExtensions(io.StringIO(bare)))
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["extension_id"], "a1")
        with self.assertRaises(ValueError):
            list(cls.iterExtensions(io.StringIO('"invalid"')))

    def test_iterSyncSettings(self) -> None:
        """Support bare JSON lists and fail closed on invalid root types."""
        cls = chrome.ChromeMetaParser
        bare = json.dumps([{"name": "intl.lang", "value": "en-CA"}])
        recs = list(cls.iterSyncSettings(io.StringIO(bare)))
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["setting_key"], "intl.lang")
        with self.assertRaises(ValueError):
            list(cls.iterSyncSettings(io.StringIO("42")))

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps ChromeMetaParser cleanly."""
        importlib.import_module("mxy.qs.takeout.chrome.ChromeMetaParser")
        self.assertTrue(isinstance(chrome.ChromeMetaParser, type))


if __name__ == "__main__":
    unittest.main()
