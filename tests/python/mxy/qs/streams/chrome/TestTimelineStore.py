#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.chrome.TimelineStore."""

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

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import proto  # noqa: E402  # EventFrameStore, EventSchema
from mxy.qs.streams import chrome  # noqa: E402  # DwellStitcher, TimelineStore, UrlScrubber


class TestTimelineStore(unittest.TestCase):
    """Verify Tier-2 Chrome QsEvents under stream/chrome/<profile>/days."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside resolved temp directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _rec(
        visit_id: int,
        epoch_sec: int,
        url: str,
        *,
        dur_us: int = 0,
        transition: str = "link",
        keyword: str = "",
        title: str = "",
    ) -> dict:
        """Build one scrubbed Chrome visit fixture record."""
        sc = chrome.UrlScrubber.scrubUrl(url, keyword_term=keyword)
        return {
            "profile": "primary",
            "visit_id": visit_id,
            "url_id": visit_id,
            "visit_time_us": (epoch_sec * 1_000_000) + 11644473600000000,
            "timestamp_epoch": float(epoch_sec),
            "timestamp_epoch_ms": epoch_sec * 1000,
            "timestamp_utc": "2026-12-19T15:00:00Z",
            "date_ymd": "2026-12-19",
            "visit_duration_us": dur_us,
            "visit_duration_sec": round(dur_us / 1_000_000.0, 3),
            "url": sc["url"],
            "scheme": sc["scheme"],
            "domain": sc["domain"],
            "path": sc["path"],
            "title": title or f"Title {visit_id}",
            "search_query": sc["search_query"],
            "search_param": sc["search_param"],
            "search_engine": sc["search_engine"],
            "transition": transition,
            "transition_qualifiers": ["from_address_bar"],
            "visit_source": "browsed",
            "visit_count": 2,
            "typed_count": 1,
            "hidden": False,
            "redacted_count": sc["redacted_count"],
            "redacted_params": sc["redacted_params"],
            "content_sha256": f"sha_{visit_id:04d}",
            "event_id": f"chv_{visit_id:04d}",
        }

    @classmethod
    def _sampleRecs(cls) -> list:
        """Build a 3-visit Chrome fixture spanning two sessions and one search."""
        return [
            cls._rec(
                1,
                1797692400,
                "https://www.google.com/search?q=sqlite+wal&token=sec1",
                dur_us=30_000_000,
                transition="generated",
                keyword="sqlite wal",
                title="Google Search",
            ),
            cls._rec(
                2,
                1797692520,
                "https://sqlite.org/wal.html",
                dur_us=0,
                transition="link",
                title="Write-Ahead Logging",
            ),
            cls._rec(
                3,
                1797695400,
                "https://github.com/metaesque/qs",
                dur_us=60_000_000,
                transition="typed",
                title="metaesque/qs",
            ),
        ]

    def test_visitToEvent(self) -> None:
        """Project chrome_visit into canonical QsEvent with zero payload_json."""
        visits = chrome.DwellStitcher.synthesizeVisits(self._sampleRecs())
        ev = chrome.TimelineStore.visitToEvent(visits[0], profile="primary")
        self.assertEqual(ev["stream"], "chrome")
        self.assertEqual(ev["event_kind"], "chrome_visit")
        self.assertEqual(ev["attrs"]["domain"], "google.com")
        self.assertEqual(ev["attrs"]["transition"], "generated")
        self.assertEqual(ev["attrs"]["dwell_source"], "native")
        self.assertEqual(ev["metrics"]["duration_sec"], 30.0)
        self.assertEqual(ev["payload_json"], "")
        self.assertEqual(proto.EventSchema.residualKeys(ev), {})

    def test_visitToEvent_auth(self) -> None:
        """Preserve auth_hops_collapsed telemetry with zero residual payload_json."""
        auth1 = self._rec(10, 1797692400, "https://accounts.google.com/ServiceLogin?TL=x")
        auth2 = self._rec(11, 1797692400, "https://accounts.google.com/SetOSID?osidt=y")
        dest = self._rec(12, 1797692400, "https://mail.google.com/mail/u/0/", title="Inbox")
        auth2["timestamp_epoch_ms"] += 200
        dest["timestamp_epoch_ms"] += 500
        visits = chrome.DwellStitcher.synthesizeVisits([auth1, auth2, dest])
        self.assertEqual(len(visits), 1)
        ev = chrome.TimelineStore.visitToEvent(visits[0], profile="primary")
        self.assertEqual(ev["metrics"]["auth_hops_collapsed"], 2.0)
        self.assertIn("auth_chain", ev["tags"])
        self.assertEqual(ev["payload_json"], "")
        self.assertEqual(proto.EventSchema.residualKeys(ev), {})

    def test_searchToEvent(self) -> None:
        """Project chrome_search into instantaneous QsEvent with zero residuals."""
        visits = chrome.DwellStitcher.synthesizeVisits(self._sampleRecs())
        searches = chrome.DwellStitcher.extractSearches(visits)
        ev = chrome.TimelineStore.searchToEvent(searches[0], profile="primary")
        self.assertEqual(ev["event_kind"], "chrome_search")
        self.assertEqual(ev["start_epoch_ms"], ev["end_epoch_ms"])
        self.assertEqual(ev["text_body"], "sqlite wal")
        self.assertEqual(ev["attrs"]["search_engine"], "google")
        self.assertEqual(ev["payload_json"], "")
        self.assertEqual(proto.EventSchema.residualKeys(ev), {})

    def test_sessionToEvent(self) -> None:
        """Project chrome_session into interval QsEvent with zero residuals."""
        bundle = chrome.DwellStitcher.stitchAll(self._sampleRecs(), gap_minutes=30.0)
        ev = chrome.TimelineStore.sessionToEvent(bundle["sessions"][0], profile="primary")
        self.assertEqual(ev["event_kind"], "chrome_session")
        self.assertGreater(ev["end_epoch_ms"], ev["start_epoch_ms"])
        self.assertEqual(ev["metrics"]["visit_count"], 2.0)
        self.assertEqual(ev["payload_json"], "")
        self.assertEqual(proto.EventSchema.residualKeys(ev), {})

    def test_upsertRecords(self) -> None:
        """Write verified .pbl.gz + .jsonl ledgers under qs/data/stream/chrome."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = chrome.TimelineStore(paths=paths, profile="primary")
            self.assertEqual(
                store.daysDir(),
                paths.dataDir() / "stream" / "chrome" / "primary" / "days",
            )
            res = store.upsertRecords(self._sampleRecs(), idle_cap_sec=120.0, gap_minutes=30.0)
            self.assertEqual(res["days_updated"], 1)
            self.assertEqual(res["visits_added"], 3)
            self.assertEqual(res["searches_added"], 1)
            self.assertEqual(res["sessions_written"], 2)

            pbl_p = store.day_ledger.dayPath("2026-12-19", "pbl.gz")
            js_p = store.day_ledger.dayPath("2026-12-19", "jsonl")
            self.assertTrue(pbl_p.is_file())
            self.assertTrue(js_p.is_file())
            ver = proto.EventFrameStore.verifyFile(pbl_p)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["frame_count"], 6)

            pb_evs = proto.EventFrameStore.readEvents(pbl_p, as_day_record=False)
            js_evs = [
                json.loads(ln)
                for ln in js_p.read_text(encoding="utf-8").splitlines()
                if ln.strip()
            ]
            self.assertEqual(
                [e["event_id"] for e in pb_evs], [e["event_id"] for e in js_evs]
            )
            for ev in pb_evs:
                self.assertEqual(proto.EventSchema.residualKeys(ev), {})

    def test_upsertRecords_dedup(self) -> None:
        """Deduplicate event_id on repeat upsert and rebuild sessions cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = chrome.TimelineStore(paths=paths, profile="primary")
            recs = self._sampleRecs()
            r1 = store.upsertRecords(recs)
            r2 = store.upsertRecords(recs)
            self.assertEqual(r1["visits_added"], 3)
            self.assertEqual(r2["visits_added"], 0)
            self.assertEqual(r2["visits_deduplicated"], 3)
            self.assertEqual(r2["searches_deduplicated"], 1)
            self.assertEqual(store.stats()["visit_count"], 3)
            self.assertEqual(store.stats()["session_count"], 2)

    def test_rebuildIndex(self) -> None:
        """Rebuild index.json rollups with domains, queries, and day formats."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = chrome.TimelineStore(paths=paths, profile="primary")
            store.upsertRecords(self._sampleRecs(), idle_cap_sec=120.0)
            store.indexPath().unlink()
            idx = store.stats()
            self.assertEqual(idx["profile"], "primary")
            self.assertEqual(idx["visit_count"], 3)
            self.assertEqual(idx["search_count"], 1)
            self.assertEqual(idx["session_count"], 2)
            self.assertEqual(idx["total_dwell_sec"], 210.0)
            self.assertEqual(idx["redacted_visits"], 1)
            self.assertEqual(idx["day_formats"]["pbl.gz"], 1)
            self.assertEqual(idx["day_formats"]["jsonl"], 1)
            self.assertEqual(idx["top_queries"][0]["query"], "sqlite wal")

    def test_search(self) -> None:
        """Filter Tier-2 Chrome events by domain, query, kind, and transition."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = chrome.TimelineStore(paths=paths, profile="primary")
            store.upsertRecords(self._sampleRecs())

            by_dom = store.search(domain="github.com", kind="visit")
            self.assertEqual(by_dom["total_matched"], 1)
            self.assertEqual(by_dom["matches"][0]["transition"], "typed")

            by_q = store.search(query="sqlite", kind="search")
            self.assertEqual(by_q["total_matched"], 1)
            self.assertEqual(by_q["matches"][0]["query"], "sqlite wal")

            by_tr = store.search(transition="link", kind="visit")
            self.assertEqual(by_tr["total_matched"], 1)
            self.assertEqual(by_tr["matches"][0]["domain"], "sqlite.org")

            by_pat = store.search(pattern="Write-Ahead")
            self.assertEqual(by_pat["total_matched"], 1)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps TimelineStore cleanly."""
        importlib.import_module("mxy.qs.streams.chrome.TimelineStore")
        self.assertTrue(isinstance(chrome.TimelineStore, type))


if __name__ == "__main__":
    unittest.main()
