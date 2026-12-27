#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.chrome.DwellStitcher."""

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

from mxy.qs.streams import chrome  # noqa: E402  # DwellStitcher, UrlScrubber


class TestDwellStitcher(unittest.TestCase):
    """Verify native-first dwell, search extraction, sessions, and rollups."""

    @staticmethod
    def _rec(
        visit_id: int,
        epoch_sec: int,
        url: str,
        *,
        profile: str = "primary",
        dur_us: int = 0,
        transition: str = "link",
        keyword: str = "",
        redacted: int = 0,
    ) -> dict:
        """Build a scrubbed Chrome visit fixture record."""
        scrub = chrome.UrlScrubber.scrubUrl(url, keyword_term=keyword)
        return {
            "profile": profile,
            "visit_id": visit_id,
            "url_id": visit_id,
            "visit_time_us": (epoch_sec * 1_000_000) + 11644473600000000,
            "timestamp_epoch": float(epoch_sec),
            "timestamp_epoch_ms": epoch_sec * 1000,
            "date_ymd": "2026-12-19",
            "visit_duration_us": dur_us,
            "visit_duration_sec": round(dur_us / 1_000_000.0, 3),
            "url": scrub["url"],
            "domain": scrub["domain"],
            "path": scrub["path"],
            "title": f"Page {visit_id}",
            "search_query": scrub["search_query"],
            "search_param": scrub["search_param"],
            "search_engine": scrub["search_engine"],
            "transition": transition,
            "redacted_count": redacted,
            "content_sha256": f"{profile}_{visit_id:04d}",
        }

    def test_dedupVisits(self) -> None:
        """Deduplicate overlapping dumps by (profile, utc_ms, scrubbed_url)."""
        r1 = self._rec(2, 1797690120, "https://docs.python.org/3/")
        r1_overlap = dict(r1, visit_id=99, content_sha256="other_sha", title="Python 3 Docs")
        r1["title"] = ""
        r0 = self._rec(1, 1797690000, "https://www.google.com/search?q=python")
        r_ccs = self._rec(3, 1797690120, "https://docs.python.org/3/", profile="ccs")
        bad = {"profile": "primary", "visit_id": 9, "timestamp_epoch_ms": 0, "url": "https://x.io"}
        deduped = chrome.DwellStitcher.dedupVisits([r1, bad, r1_overlap, r0, r_ccs])
        self.assertEqual(len(deduped), 3)
        self.assertEqual([r["profile"] for r in deduped], ["ccs", "primary", "primary"])
        self.assertEqual(deduped[2]["title"], "Python 3 Docs")

    def test_collapseAuthChains(self) -> None:
        """Collapse sub-second Google OAuth redirect chains into one clean event."""
        base_ms = 1797690000000
        def _mk(ms: int, url: str, prof: str = "primary", title: str = "") -> dict:
            sc = chrome.UrlScrubber.scrubUrl(url)
            return {
                "profile": prof,
                "visit_id": 0,
                "utc_ms": ms,
                "timestamp_epoch_ms": ms,
                "date_ymd": "2026-12-19",
                "url": sc["url"],
                "domain": sc["domain"],
                "path": sc["path"],
                "title": title,
                "is_auth_redirect": sc["is_auth_redirect"],
                "redacted_count": sc["redacted_count"],
                "content_sha256": f"s_{prof}_{ms}_{url}",
            }

        recs = [
            _mk(base_ms, "https://accounts.google.com/ServiceLogin?TL=a"),
            _mk(base_ms + 200, "https://accounts.google.com/InteractiveLogin?rapt=b"),
            _mk(base_ms + 500, "https://accounts.google.com/signin/challenge/pwd"),
            _mk(base_ms + 800, "https://accounts.google.com/SetOSID?osidt=c"),
            _mk(base_ms + 950, "https://accounts.google.com/SetSID?sidt=d"),
            _mk(base_ms + 1100, "https://mail.google.com/mail/u/0/", title="Inbox"),
            _mk(base_ms + 90000, "https://accounts.google.com/ServiceLogin"),
            _mk(base_ms + 90000, "https://accounts.google.com/SetOSID"),
            _mk(base_ms + 90400, "https://accounts.google.com/SetSID"),
        ]
        collapsed = chrome.DwellStitcher.collapseAuthChains(recs)
        self.assertEqual(len(collapsed), 2)
        self.assertEqual(collapsed[0]["url"], "https://mail.google.com/mail/u/0/")
        self.assertEqual(collapsed[0]["auth_hops_collapsed"], 5)
        self.assertTrue(collapsed[0]["auth_chain_collapsed"])
        self.assertEqual(collapsed[1]["url"], "https://accounts.google.com/SetSID")
        self.assertEqual(collapsed[1]["auth_hops_collapsed"], 2)
        visits = chrome.DwellStitcher.synthesizeVisits(recs)
        stats = chrome.DwellStitcher.summarize(visits)
        self.assertEqual(stats["auth_chains_collapsed"], 2)
        self.assertEqual(stats["auth_hops_collapsed"], 7)

    def test_synthesizeVisits_native(self) -> None:
        """Prefer Chrome native visit_duration when non-zero over next-visit gap."""
        recs = [
            self._rec(1, 1797690000, "https://sqlite.org/wal.html", dur_us=45_000_000),
            self._rec(2, 1797690600, "https://docs.python.org/3/", dur_us=90_000_000),
        ]
        visits = chrome.DwellStitcher.synthesizeVisits(recs, idle_cap_sec=120.0)
        self.assertEqual(len(visits), 2)
        self.assertEqual(visits[0]["dwell_source"], "native")
        self.assertEqual(visits[0]["duration_sec"], 45.0)
        self.assertFalse(visits[0]["was_capped"])
        self.assertEqual(visits[1]["dwell_source"], "native")
        self.assertEqual(visits[1]["duration_sec"], 90.0)

    def test_synthesizeVisits_capped(self) -> None:
        """Estimate dwell via next-visit delta capped at idle_cap_sec when 0."""
        recs = [
            self._rec(1, 1797690000, "https://a.example/1", dur_us=0),
            self._rec(2, 1797690090, "https://a.example/2", dur_us=0),
            self._rec(3, 1797691000, "https://a.example/3", dur_us=0),
        ]
        visits = chrome.DwellStitcher.synthesizeVisits(recs, idle_cap_sec=180.0)
        self.assertEqual(visits[0]["dwell_source"], "bounded_next")
        self.assertEqual(visits[0]["duration_sec"], 90.0)
        self.assertFalse(visits[0]["was_capped"])
        self.assertEqual(visits[1]["dwell_source"], "bounded_next")
        self.assertEqual(visits[1]["duration_sec"], 180.0)
        self.assertTrue(visits[1]["was_capped"])
        self.assertEqual(visits[2]["dwell_source"], "instant")
        self.assertEqual(visits[2]["duration_sec"], 0.0)

    def test_synthesizeVisits_profiles(self) -> None:
        """Never compute next-visit dwell across distinct Chrome profiles."""
        recs = [
            self._rec(1, 1797690000, "https://a.example/", profile="primary"),
            self._rec(2, 1797690030, "https://b.example/", profile="ccs"),
            self._rec(3, 1797690120, "https://c.example/", profile="primary"),
        ]
        visits = chrome.DwellStitcher.synthesizeVisits(recs, idle_cap_sec=300.0)
        by_id = {v["visit_id"]: v for v in visits}
        self.assertEqual(by_id[1]["duration_sec"], 120.0)
        self.assertEqual(by_id[2]["duration_sec"], 0.0)
        self.assertEqual(by_id[2]["dwell_source"], "instant")

    def test_extractSearches_keyword(self) -> None:
        """Extract chrome_search rows from keyword_search_terms metadata."""
        rec = self._rec(
            1,
            1797690000,
            "https://www.google.com/search?q=fallback",
            transition="generated",
            keyword="alberta irrigation pivot",
        )
        visits = chrome.DwellStitcher.synthesizeVisits([rec])
        searches = chrome.DwellStitcher.extractSearches(visits)
        self.assertEqual(len(searches), 1)
        self.assertEqual(searches[0]["event_kind"], "chrome_search")
        self.assertEqual(searches[0]["query"], "alberta irrigation pivot")
        self.assertEqual(searches[0]["search_param"], "keyword_search_terms")
        self.assertEqual(searches[0]["search_engine"], "google")

    def test_extractSearches_url(self) -> None:
        """Extract chrome_search rows from URL q/search_query when keyword empty."""
        recs = [
            self._rec(1, 1797690000, "https://www.youtube.com/results?search_query=dgx+spark"),
            self._rec(2, 1797690060, "https://docs.python.org/3/library/sqlite3.html"),
        ]
        visits = chrome.DwellStitcher.synthesizeVisits(recs)
        searches = chrome.DwellStitcher.extractSearches(visits)
        self.assertEqual(len(searches), 1)
        self.assertEqual(searches[0]["query"], "dgx spark")
        self.assertEqual(searches[0]["search_engine"], "youtube")
        self.assertEqual(searches[0]["search_param"], "search_query")

    def test_buildSessions_gap(self) -> None:
        """Split browsing sessions when inter-visit inactivity exceeds gap_minutes."""
        recs = [
            self._rec(1, 1797690000, "https://google.com/search?q=qs", dur_us=30_000_000),
            self._rec(2, 1797690300, "https://docs.python.org/3/", dur_us=60_000_000),
            self._rec(3, 1797693000, "https://github.com/metaesque", dur_us=45_000_000),
        ]
        visits = chrome.DwellStitcher.synthesizeVisits(recs)
        sessions = chrome.DwellStitcher.buildSessions(visits, gap_minutes=30.0)
        self.assertEqual(len(sessions), 2)
        self.assertEqual(sessions[0]["visit_count"], 2)
        self.assertEqual(sessions[0]["search_count"], 1)
        self.assertEqual(sessions[0]["active_dwell_sec"], 90.0)
        self.assertEqual(sessions[0]["duration_sec"], 360.0)
        self.assertEqual(sessions[1]["visit_count"], 1)
        self.assertEqual(sessions[1]["top_domains"], ["github.com"])

    def test_buildSessions_profiles(self) -> None:
        """Scope gap-stitched chrome_session bursts strictly per Chrome profile."""
        recs = [
            self._rec(1, 1797690000, "https://a.example/", profile="primary", dur_us=20_000_000),
            self._rec(2, 1797690050, "https://b.example/", profile="ccs", dur_us=25_000_000),
        ]
        visits = chrome.DwellStitcher.synthesizeVisits(recs)
        sessions = chrome.DwellStitcher.buildSessions(visits, gap_minutes=30.0)
        self.assertEqual(len(sessions), 2)
        self.assertEqual([s["profile"] for s in sessions], ["primary", "ccs"])

    def test_stitchAll(self) -> None:
        """Synthesize visits, searches, and sessions together in one call."""
        recs = [
            self._rec(1, 1797690000, "https://www.google.com/search?q=metaqs", dur_us=20_000_000),
            self._rec(2, 1797690060, "https://sqlite.org/", dur_us=40_000_000),
        ]
        bundle = chrome.DwellStitcher.stitchAll(recs)
        self.assertEqual(len(bundle["visits"]), 2)
        self.assertEqual(len(bundle["searches"]), 1)
        self.assertEqual(len(bundle["sessions"]), 1)

    def test_summarize(self) -> None:
        """Aggregate dwell totals, top domains, top queries, and transitions."""
        recs = [
            self._rec(
                1,
                1797690000,
                "https://www.google.com/search?q=metaqs",
                dur_us=30_000_000,
                transition="generated",
                redacted=1,
            ),
            self._rec(2, 1797690060, "https://sqlite.org/1", dur_us=0, transition="link"),
            self._rec(3, 1797691000, "https://sqlite.org/2", dur_us=20_000_000, transition="typed"),
        ]
        bundle = chrome.DwellStitcher.stitchAll(recs, idle_cap_sec=120.0)
        stats = chrome.DwellStitcher.summarize(
            bundle["visits"], bundle["searches"], bundle["sessions"]
        )
        self.assertEqual(stats["visit_count"], 3)
        self.assertEqual(stats["search_count"], 1)
        self.assertEqual(stats["session_count"], 1)
        self.assertEqual(stats["native_dwell_count"], 2)
        self.assertEqual(stats["estimated_dwell_count"], 1)
        self.assertEqual(stats["capped_count"], 1)
        self.assertEqual(stats["redacted_visits"], 1)
        self.assertEqual(stats["total_dwell_sec"], 170.0)
        self.assertEqual(stats["top_domains"][0]["domain"], "sqlite.org")
        self.assertEqual(stats["top_queries"][0]["query"], "metaqs")
        self.assertEqual(stats["transitions"]["generated"], 1)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps DwellStitcher cleanly."""
        importlib.import_module("mxy.qs.streams.chrome.DwellStitcher")
        self.assertTrue(isinstance(chrome.DwellStitcher, type))


if __name__ == "__main__":
    unittest.main()
