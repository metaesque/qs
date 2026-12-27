#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.chrome.UrlScrubber."""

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

from mxy.qs.streams import chrome  # noqa: E402  # UrlScrubber


class TestUrlScrubber(unittest.TestCase):
    """Verify URL credential stripping, OAuth param redaction, and search terms."""

    def test_isSensitiveParam(self) -> None:
        """Recognize sensitive Google auth/session params and keep search keys."""
        sc = chrome.UrlScrubber
        for name in (
            "rapt",
            "RART",
            "TL",
            "sidt",
            "osidt",
            "dsh",
            "token",
            "ACCESS_TOKEN",
            "id_token",
            "code",
            "state",
            "session",
            "sig",
            "X-Goog-Signature",
            "api_key",
            "key",
            "password",
            "refresh_token",
            "client_secret",
        ):
            self.assertTrue(sc.isSensitiveParam(name), name)
        for safe in ("q", "query", "p", "search_query", "page", "tab", ""):
            self.assertFalse(sc.isSensitiveParam(safe), safe)

    def test_isAuthRedirect(self) -> None:
        """Match accounts.google.com auth chain steps and ignore normal URLs."""
        sc = chrome.UrlScrubber
        for url in (
            "https://accounts.google.com/ServiceLogin?service=mail",
            "https://accounts.google.com/InteractiveLogin?TL=abc",
            "https://accounts.google.com/signin/challenge/pwd",
            "https://accounts.google.com/v3/signin/challenge/totp",
            "https://accounts.google.com/SetOSID?osidt=xyz",
            "https://accounts.google.com/SetSID?sidt=xyz",
            "https://accounts.google.com/v3/signin?continue=https://mail.google.com",
            "https://accounts.google.com/AccountChooser?hl=en",
            "https://accounts.google.com/CheckCookie?chtml=LoginDoneHtml",
        ):
            self.assertTrue(sc.isAuthRedirect(url), url)
        for non_auth in (
            "",
            "https://accounts.google.com/",
            "https://accounts.google.com/ManageAccount",
            "https://example.com/ServiceLogin",
            "https://mail.google.com/mail/u/0/#inbox",
        ):
            self.assertFalse(sc.isAuthRedirect(non_auth), non_auth)

    def test_normalizeDomain(self) -> None:
        """Normalize full URLs and bare hosts to lowercase domains without www."""
        sc = chrome.UrlScrubber
        self.assertEqual(
            sc.normalizeDomain("https://WWW.Google.com:443/search?q=qs"),
            "google.com",
        )
        self.assertEqual(
            sc.normalizeDomain("https://user:pass@docs.python.org/3/"),
            "docs.python.org",
        )
        self.assertEqual(sc.normalizeDomain("www.Example.org."), "example.org")
        self.assertEqual(sc.normalizeDomain("http://localhost:7704/api"), "localhost")
        self.assertEqual(sc.normalizeDomain(""), "")

    def test_extractSearch_url(self) -> None:
        """Extract genuine search query terms across q, query, p, and search_query."""
        sc = chrome.UrlScrubber
        g = sc.extractSearch("https://www.google.com/search?q=sqlite+wal+mode&hl=en")
        self.assertEqual(
            g, {"query": "sqlite wal mode", "param": "q", "engine": "google"}
        )
        yt = sc.extractSearch(
            "https://www.youtube.com/results?search_query=dgx+spark"
        )
        self.assertEqual(
            yt,
            {"query": "dgx spark", "param": "search_query", "engine": "youtube"},
        )
        yh = sc.extractSearch("https://search.yahoo.com/search?p=alberta+solar")
        self.assertEqual(
            yh, {"query": "alberta solar", "param": "p", "engine": "yahoo"}
        )
        custom = sc.extractSearch("https://kagi.com/search?query=protobuf+varint")
        self.assertEqual(
            custom,
            {"query": "protobuf varint", "param": "query", "engine": "kagi"},
        )

    def test_extractSearch_keyword(self) -> None:
        """Prefer explicit keyword_search_terms over URL parameters when present."""
        res = chrome.UrlScrubber.extractSearch(
            "https://www.google.com/search?q=fallback",
            keyword_term="  exact   chrome   search  ",
        )
        self.assertEqual(
            res,
            {
                "query": "exact chrome search",
                "param": "keyword_search_terms",
                "engine": "google",
            },
        )

    def test_scrubUrl_params(self) -> None:
        """Strip all sensitive OAuth/session query parameters and record telemetry."""
        raw = (
            "https://api.example.com/callback?"
            "code=abc123&state=xyz&access_token=tok1&id_token=idt1&"
            "X-Goog-Signature=deadbeef&api_key=k99&key=k1&password=pw&"
            "session=s1&sig=sg&token=t1&refresh_token=rt&client_secret=cs&"
            "tab=overview"
        )
        res = chrome.UrlScrubber.scrubUrl(raw)
        self.assertEqual(res["url"], "https://api.example.com/callback?tab=overview")
        self.assertEqual(res["domain"], "api.example.com")
        self.assertEqual(res["path"], "/callback")
        self.assertEqual(res["redacted_count"], 13)
        self.assertIn("x-goog-signature", res["redacted_params"])
        self.assertIn("access_token", res["redacted_params"])
        self.assertIn("client_secret", res["redacted_params"])
        self.assertFalse("deadbeef" in res["url"])
        self.assertFalse("abc123" in res["url"])

    def test_scrubUrl_userinfo(self) -> None:
        """Strip username and password userinfo while preserving host and port."""
        res = chrome.UrlScrubber.scrubUrl(
            "https://wade:supersecret@intranet.local:8443/admin/status"
        )
        self.assertEqual(
            res["url"], "https://intranet.local:8443/admin/status"
        )
        self.assertEqual(res["domain"], "intranet.local")
        self.assertEqual(res["redacted_count"], 1)
        self.assertEqual(res["redacted_params"], ["userinfo"])
        self.assertFalse("supersecret" in res["url"])

    def test_scrubUrl_fragment(self) -> None:
        """Strip OAuth token fragments while keeping normal anchor fragments."""
        oauth = chrome.UrlScrubber.scrubUrl(
            "https://app.example.com/auth#access_token=secret_tok&state=st1&section=main"
        )
        self.assertEqual(oauth["url"], "https://app.example.com/auth#section=main")
        self.assertEqual(oauth["redacted_count"], 2)
        self.assertEqual(oauth["redacted_params"], ["access_token", "state"])
        self.assertFalse("secret_tok" in oauth["url"])

        anchor = chrome.UrlScrubber.scrubUrl(
            "https://docs.python.org/3/library/sqlite3.html#sqlite3.connect"
        )
        self.assertEqual(
            anchor["url"],
            "https://docs.python.org/3/library/sqlite3.html#sqlite3.connect",
        )
        self.assertEqual(anchor["redacted_count"], 0)

    def test_scrubUrl_search(self) -> None:
        """Preserve search queries while stripping Google auth/session params."""
        res = chrome.UrlScrubber.scrubUrl(
            "https://www.google.com/search?q=python+sqlite&rapt=r1&rart=r2"
            "&TL=t1&sidt=s1&osidt=o1&dsh=d1&sig=bad123&token=tok9"
        )
        self.assertEqual(
            res["url"], "https://www.google.com/search?q=python+sqlite"
        )
        self.assertEqual(res["domain"], "google.com")
        self.assertEqual(res["search_query"], "python sqlite")
        self.assertEqual(res["search_param"], "q")
        self.assertEqual(res["search_engine"], "google")
        self.assertFalse(res["is_auth_redirect"])
        self.assertEqual(res["redacted_count"], 8)
        for key in ("rapt", "rart", "tl", "sidt", "osidt", "dsh", "sig", "token"):
            self.assertIn(key, res["redacted_params"])

        auth = chrome.UrlScrubber.scrubUrl(
            "https://accounts.google.com/SetOSID?osidt=secret1&TL=secret2&continue=home"
        )
        self.assertEqual(
            auth["url"], "https://accounts.google.com/SetOSID?continue=home"
        )
        self.assertTrue(auth["is_auth_redirect"])
        self.assertEqual(auth["redacted_count"], 2)

    def test_scrubUrl_edge(self) -> None:
        """Handle blank URLs and non-HTTP Chrome/file schemes cleanly."""
        blank = chrome.UrlScrubber.scrubUrl("   ")
        self.assertEqual(blank["url"], "")
        self.assertEqual(blank["redacted_count"], 0)

        internal = chrome.UrlScrubber.scrubUrl("chrome://extensions/?id=abc")
        self.assertEqual(internal["scheme"], "chrome")
        self.assertEqual(internal["domain"], "extensions")
        self.assertEqual(internal["redacted_count"], 0)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps UrlScrubber cleanly."""
        importlib.import_module("mxy.qs.streams.chrome.UrlScrubber")
        self.assertTrue(isinstance(chrome.UrlScrubber, type))


if __name__ == "__main__":
    unittest.main()
