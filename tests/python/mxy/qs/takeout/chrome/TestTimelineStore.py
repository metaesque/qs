#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.chrome.TimelineStore."""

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
from mxy.qs.takeout import chrome  # noqa: E402  # BookmarksHtmlParser, ChromeHistoryStreamer, ChromeMetaParser, TimelineStore


class TestTimelineStore(unittest.TestCase):
    """Single-SUT tests for Chrome Takeout Tier-2 web_visit/bookmark ledgers."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside resolved temp directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _sampleRecords() -> list:
        """Build mixed unified visits, bookmarks, extension, and sync setting."""
        v1 = chrome.ChromeHistoryStreamer.normalizeItem(
            {
                "url": "https://www.google.com/search?q=alberta+solar&rapt=s1",
                "title": "Alberta Solar Search",
                "page_transition": "GENERATED",
                "client_id": "c1",
                "time_usec": 1766156400000000,
            },
            account="wade",
        )
        assert v1 is not None
        v1["local_overlap"] = True
        v1["local_match_kind"] = "exact"
        v1["local_source"] = "local_sqlite:primary"
        v1["local_delta_ms"] = 0

        v2 = chrome.ChromeHistoryStreamer.normalizeItem(
            {
                "url": "https://sqlite.org/wal.html",
                "title": "Write-Ahead Logging",
                "page_transition": "TYPED",
                "client_id": "c1",
                "time_usec": 1766156500000000,
            },
            account="wade",
        )
        assert v2 is not None
        v2["local_overlap"] = False

        b1 = chrome.BookmarksHtmlParser.normalizeItem(
            {
                "url": "https://docs.python.org/3/?token=sec1",
                "title": "Python Docs",
                "folder_path": ["Bookmarks Bar", "Dev"],
                "add_date": "1766156600",
            },
            account="wade",
        )
        b2 = chrome.BookmarksHtmlParser.normalizeItem(
            {
                "url": "https://kagi.com/",
                "title": "Kagi Search",
                "folder_path": ["Bookmarks Bar"],
                "add_date": "",
            },
            account="wade",
        )
        ext = chrome.ChromeMetaParser.normExtension(
            {
                "id": "ext1",
                "name": "uBlock Origin",
                "version": "1.60.0",
                "enabled": True,
            },
            account="wade",
        )
        pref = chrome.ChromeMetaParser.normSetting(
            "Preferences",
            {"name": "browser.home", "value": "true"},
            account="wade",
        )
        assert b1 and b2 and ext and pref
        return [v1, v2, b1, b2, ext, pref]

    def test_visitToEvent(self) -> None:
        """Project web_visit into 17-field QsEvent with zero residual keys."""
        rec = self._sampleRecords()[0]
        ev = chrome.TimelineStore.visitToEvent(rec, account="wade")
        self.assertEqual(ev["stream"], "chrome_takeout")
        self.assertEqual(ev["event_kind"], "web_visit")
        self.assertEqual(ev["attrs"]["domain"], "google.com")
        self.assertEqual(ev["attrs"]["local_overlap"], "true")
        self.assertEqual(ev["attrs"]["local_source"], "local_sqlite:primary")
        self.assertIn("local_overlap", ev["tags"])
        self.assertIn("search", ev["tags"])
        self.assertEqual(ev["payload_json"], "")
        self.assertEqual(proto.EventSchema.residualKeys(ev), {})

    def test_bookmarkToEvent(self) -> None:
        """Project bookmark into 17-field QsEvent with zero residual keys."""
        rec = self._sampleRecords()[2]
        ev = chrome.TimelineStore.bookmarkToEvent(rec, account="wade")
        self.assertEqual(ev["stream"], "chrome_takeout")
        self.assertEqual(ev["event_kind"], "bookmark")
        self.assertEqual(ev["attrs"]["folder"], "Bookmarks Bar/Dev")
        self.assertEqual(ev["metrics"]["folder_depth"], 2.0)
        self.assertEqual(ev["payload_json"], "")
        self.assertEqual(proto.EventSchema.residualKeys(ev), {})

    def test_buildFolderTree(self) -> None:
        """Nest bookmarks deterministically by folder_path segments."""
        recs = self._sampleRecords()
        tree = chrome.TimelineStore.buildFolderTree([recs[2], recs[3]])
        bar = tree["folders"]["Bookmarks Bar"]
        self.assertEqual(len(bar["bookmarks"]), 1)
        self.assertEqual(bar["bookmarks"][0]["title"], "Kagi Search")
        dev = bar["folders"]["Dev"]
        self.assertEqual(dev["bookmarks"][0]["title"], "Python Docs")

    def test_upsertRecords(self) -> None:
        """Write verified .pbl.gz/.jsonl ledgers and atomic metadata JSON."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = chrome.TimelineStore(
                paths=paths, account="wade", clock_fn=lambda: "2026-12-24T09:00:00Z"
            )
            self.assertEqual(
                store.daysDir(),
                paths.dataDir() / "stream" / "chrome_takeout" / "wade" / "days",
            )
            res = store.upsertRecords(self._sampleRecords())
            self.assertEqual(res["days_updated"], 1)
            self.assertEqual(res["visits_added"], 2)
            self.assertEqual(res["bookmarks_added"], 1)
            self.assertEqual(res["bookmarks_stored"], 2)
            self.assertEqual(res["extensions_stored"], 1)
            self.assertEqual(res["settings_stored"], 1)

            pbl_p = store.day_ledger.dayPath("2025-12-19", "pbl.gz")
            js_p = store.day_ledger.dayPath("2025-12-19", "jsonl")
            self.assertTrue(pbl_p.is_file())
            self.assertTrue(js_p.is_file())
            ver = proto.EventFrameStore.verifyFile(pbl_p)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["frame_count"], 3)

            pb_evs = proto.EventFrameStore.readEvents(pbl_p, as_day_record=False)
            for ev in pb_evs:
                self.assertEqual(proto.EventSchema.residualKeys(ev), {})

    def test_upsertRecords_dedup(self) -> None:
        """Deduplicate repeat upserts cleanly without inflating counts."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = chrome.TimelineStore(paths=paths, account="wade")
            recs = self._sampleRecords()
            r1 = store.upsertRecords(recs)
            r2 = store.upsertRecords(recs)
            self.assertEqual(r1["visits_added"], 2)
            self.assertEqual(r2["visits_added"], 0)
            self.assertEqual(r2["visits_deduplicated"], 2)
            self.assertEqual(r2["bookmarks_deduplicated"], 1)
            self.assertEqual(store.stats()["visit_count"], 2)
            self.assertEqual(store.stats()["bookmark_count"], 2)

    def test_rebuildIndex(self) -> None:
        """Rebuild index.json with domain, query, overlap, and format counts."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = chrome.TimelineStore(paths=paths, account="wade")
            store.upsertRecords(self._sampleRecords())
            store.indexPath().unlink()
            idx = store.stats()
            self.assertEqual(idx["visit_count"], 2)
            self.assertEqual(idx["local_overlap_count"], 1)
            self.assertEqual(idx["takeout_only_count"], 1)
            self.assertEqual(idx["redacted_visits"], 1)
            self.assertEqual(idx["redacted_bookmarks"], 1)
            self.assertEqual(idx["bookmark_count"], 2)
            self.assertEqual(idx["extension_count"], 1)
            self.assertEqual(idx["setting_count"], 1)
            self.assertEqual(idx["top_queries"][0]["query"], "alberta solar")
            self.assertEqual(idx["day_formats"]["pbl.gz"], 1)
            self.assertEqual(idx["day_formats"]["jsonl"], 1)

    def test_search(self) -> None:
        """Filter daily ledgers by domain, query, folder, kind, and regex."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = chrome.TimelineStore(paths=paths, account="wade")
            store.upsertRecords(self._sampleRecords())

            by_dom = store.search(domain="sqlite.org", kind="web_visit")
            self.assertEqual(by_dom["total_matched"], 1)
            self.assertFalse(by_dom["matches"][0]["local_overlap"])

            by_q = store.search(query="alberta", kind="visit")
            self.assertEqual(by_q["total_matched"], 1)
            self.assertTrue(by_q["matches"][0]["local_overlap"])

            by_fol = store.search(folder="Dev", kind="bookmark")
            self.assertEqual(by_fol["total_matched"], 1)
            self.assertEqual(by_fol["matches"][0]["domain"], "docs.python.org")

            by_rx = store.search(pattern="Write-Ahead")
            self.assertEqual(by_rx["total_matched"], 1)

    def test_searchBookmarks(self) -> None:
        """Search both dated and undated bookmarks in bookmarks.json."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = chrome.TimelineStore(paths=paths, account="wade")
            store.upsertRecords(self._sampleRecords())
            all_bar = store.searchBookmarks(folder="Bookmarks Bar")
            self.assertEqual(all_bar["total_matched"], 2)
            kagi = store.searchBookmarks(domain="kagi.com")
            self.assertEqual(kagi["total_matched"], 1)

    def test_loadMeta(self) -> None:
        """Load persisted extensions.json and sync_settings.json cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = chrome.TimelineStore(paths=paths, account="wade")
            self.assertEqual(store.loadMeta("extensions")["count"], 0)
            store.upsertRecords(self._sampleRecords())
            self.assertEqual(store.loadMeta("extensions")["count"], 1)
            self.assertEqual(store.loadMeta("sync_settings")["count"], 1)
            with self.assertRaises(ValueError):
                store.loadMeta("invalid")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps TimelineStore cleanly."""
        importlib.import_module("mxy.qs.takeout.chrome.TimelineStore")
        self.assertTrue(isinstance(chrome.TimelineStore, type))


if __name__ == "__main__":
    unittest.main()
