"""Unit tests for mxy.qs.takeout.myactivity.TimelineStore."""

import importlib
from pathlib import Path
import tempfile
import unittest

from mxy import qs  # Paths
from mxy.qs import proto, streams, takeout  # EventSchema, BaseTimelineStore, ActivityCell
from mxy.qs.takeout import myactivity  # ActivityNormalizer, TimelineStore

_LT = "\x3c"
_GT = "\x3e"


class TestTimelineStore(unittest.TestCase):
    """Single-SUT tests for myactivity.TimelineStore."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside a resolved temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _mkJsonRec(
        prod: str,
        title: str,
        ts: str,
        url: str = "",
        subtitles: list | None = None,
        snap: str = "s2",
    ) -> dict:
        """Build a normalized JSON My Activity record fixture."""
        item = {
            "header": prod,
            "title": title,
            "time": ts,
            "products": [prod],
            "details": [{"url": url}] if url else [],
            "subtitles": subtitles or [],
        }
        cell = takeout.ActivityCell.fromJsonItem(item)
        return myactivity.ActivityNormalizer.normalizeCell(
            cell, product_name=prod, account="u@e.com", snapshot_id=snap
        )

    @staticmethod
    def _mkHtmlRec(prod: str, prefix: str, link_lbl: str, url: str, ts_local: str, snap: str = "s1") -> dict:
        """Build a normalized HTML My Activity record fixture."""
        body = (
            f'{prefix}{_LT}a href="{url}"{_GT}{link_lbl}{_LT}/a{_GT}'
            f"{_LT}br{_GT}{ts_local}"
        )
        cell = takeout.ActivityCell(header_title=prod, body_html=body, source_format="html")
        return myactivity.ActivityNormalizer.normalizeCell(
            cell,
            product_name=prod,
            account="u@e.com",
            snapshot_id=snap,
            sidecar_refs=[{"sha256": "a" * 64, "filename": "thumb.jpg"}],
        )

    def test_recordToEvent(self) -> None:
        """Verify recordToEvent produces a zero-residual 25-field QsEvent."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = myactivity.TimelineStore(paths, scope="u@e.com")
            self.assertIsInstance(store, streams.BaseTimelineStore)
            rec = self._mkJsonRec(
                "YouTube",
                "Watched Orbital Mechanics",
                "2026-12-20T18:30:00.450Z",
                url="https://www.youtube.com/watch?v=orb1",
                subtitles=[{"name": "AstroLab", "url": "https://youtube.com/@astrolab"}],
            )
            ev = store.recordToEvent(rec)
            self.assertEqual(ev["stream"], "gactivity")
            self.assertEqual(ev["event_kind"], "myactivity_event")
            self.assertEqual(ev["subaccount"], "youtube")
            self.assertEqual(ev["src"], "YouTube")
            self.assertEqual(ev["src2"], "watched")
            self.assertEqual(ev["dest"], "youtube.com")
            self.assertEqual(ev["dest2"], "Orbital Mechanics")
            self.assertEqual(ev["text_body"], "AstroLab")
            self.assertEqual(ev["payload_json"], "")
            self.assertEqual(proto.EventSchema.residualKeys(ev), {})

    def test_eventToRecord(self) -> None:
        """Verify eventToRecord round-trips twin_key, subtitles, and precision."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = myactivity.TimelineStore(paths, scope="u@e.com")
            rec = self._mkJsonRec(
                "Search",
                "Searched for solar microgrid",
                "2026-12-20T18:30:00.750Z",
                url="https://www.google.com/search?q=solar+microgrid",
                subtitles=[{"name": "Web"}],
            )
            ev = store.recordToEvent(rec)
            restored = myactivity.TimelineStore.eventToRecord(ev)
            self.assertEqual(restored["twin_key"], rec["twin_key"])
            self.assertEqual(restored["epoch_ms"], rec["epoch_ms"])
            self.assertTrue(restored["has_subsec"])
            self.assertEqual(restored["subtitles"], [{"name": "Web"}])

    def test_upsertRecords_twin(self) -> None:
        """Verify cross-snapshot 1.5s HTML/JSON twins collapse and upgrade to JSON ms."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = myactivity.TimelineStore(
                paths, scope="u@e.com", clock_fn=lambda: "2026-12-23T12:00:00Z"
            )
            html_rec = self._mkHtmlRec(
                "Search",
                "Searched for ",
                "alberta wind",
                "https://www.google.com/search?q=alberta+wind",
                "Dec 20, 2026, 11:30:00 AM MST",
                snap="s1",
            )
            json_rec = self._mkJsonRec(
                "Search",
                "Searched for alberta wind",
                "2026-12-20T18:30:00.650Z",
                url="https://www.google.com/search?q=alberta+wind",
                subtitles=[{"name": "Google Search"}],
                snap="s2",
            )
            r1 = store.upsertRecords([html_rec])
            self.assertEqual(r1["total_events"], 1)
            r2 = store.upsertRecords([json_rec])
            self.assertEqual(r2["total_events"], 1)
            self.assertEqual(r2["twins_collapsed"], 1)
            self.assertEqual(r2["json_upgrades"], 1)

            day_evs = store.day_ledger.loadDay("2026-12-20", as_day_record=False)
            self.assertEqual(len(day_evs), 1)
            self.assertEqual(day_evs[0]["start_epoch_ms"] % 1000, 650)
            self.assertEqual(day_evs[0]["attrs"]["source_format"], "json")
            self.assertTrue("s1" in day_evs[0]["attrs"]["snapshot_ids"])
            self.assertTrue("s2" in day_evs[0]["attrs"]["snapshot_ids"])
            self.assertTrue("thumb.jpg" in day_evs[0]["attrs"]["sidecars_json"])

    def test_upsertRecords_reset(self) -> None:
        """Verify reset=True prunes stale days and supports day_format='both'."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = myactivity.TimelineStore(paths, scope="u@e.com", day_format="both")
            rec1 = self._mkJsonRec("Maps", "Directions to Hays", "2026-12-18T10:00:00.000Z")
            rec2 = self._mkJsonRec("Maps", "Directions to Taber", "2026-12-19T10:00:00.000Z")
            store.upsertRecords([rec1])
            self.assertEqual(store.stats()["days"], 1)
            res = store.upsertRecords([rec2], reset=True)
            self.assertEqual(res["total_events"], 1)
            self.assertEqual(store.day_ledger.listDates(), ["2026-12-19"])
            self.assertEqual(store.stats()["formats"], {"pbl.gz": 1, "pbl": 0, "jsonl": 1})

    def test_stats(self) -> None:
        """Verify empty defaults and post-ingest product/verb/domain summaries."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = myactivity.TimelineStore(paths, scope="u@e.com")
            self.assertEqual(store.stats()["total_events"], 0)
            recs = [
                self._mkJsonRec("Search", "Searched for rust", "2026-12-19T09:00:00.000Z", url="https://google.com/search?q=rust"),
                self._mkJsonRec("YouTube", "Watched Rust Conf", "2026-12-20T10:00:00.000Z", url="https://youtube.com/watch?v=1"),
                self._mkJsonRec("YouTube", "Watched CppCon", "2026-12-20T11:00:00.000Z", url="https://youtube.com/watch?v=2"),
            ]
            store.upsertRecords(recs)
            st = store.stats()
            self.assertEqual(st["days"], 2)
            self.assertEqual(st["total_events"], 3)
            self.assertEqual(st["product_count"], 2)
            self.assertEqual(st["min_date"], "2026-12-19")
            self.assertEqual(st["max_date"], "2026-12-20")

    def test_listProducts(self) -> None:
        """Verify listProducts returns product rows sorted by descending count."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = myactivity.TimelineStore(paths, scope="u@e.com")
            store.upsertRecords([
                self._mkJsonRec("Search", "Searched for a", "2026-12-20T09:00:00.000Z"),
                self._mkJsonRec("YouTube", "Watched b", "2026-12-20T10:00:00.000Z"),
                self._mkJsonRec("YouTube", "Watched c", "2026-12-20T11:00:00.000Z"),
            ])
            prods = store.listProducts()
            self.assertEqual([p["slug"] for p in prods], ["youtube", "search"])
            self.assertEqual(prods[0]["count"], 2)

    def test_search(self) -> None:
        """Verify search filters by regex, product, verb, domain, and date window."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = myactivity.TimelineStore(paths, scope="u@e.com")
            store.upsertRecords([
                self._mkJsonRec("Search", "Searched for solar panel", "2026-12-19T09:00:00.000Z", url="https://google.com/search?q=solar"),
                self._mkJsonRec("YouTube", "Watched Solar Inverter", "2026-12-20T10:00:00.000Z", url="https://youtube.com/watch?v=s1"),
                self._mkJsonRec("Maps", "Directions to Lethbridge", "2026-12-21T11:00:00.000Z", url="https://maps.google.com/?q=Lethbridge"),
            ])
            self.assertEqual(len(store.search("solar")), 2)
            self.assertEqual(len(store.search("solar", product="YouTube")), 1)
            self.assertEqual(len(store.search(None, verb="directions")), 1)
            self.assertEqual(len(store.search(None, domain="youtube.com")), 1)
            self.assertEqual(len(store.search(None, since="2026-12-20", until="2026-12-20")), 1)
            self.assertEqual(store.search("SOLAR", case_sensitive=True), [])

    def test_rebuildIndex(self) -> None:
        """Verify rebuildIndex restores index.json when removed from disk."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = myactivity.TimelineStore(paths, scope="u@e.com")
            store.upsertRecords([
                self._mkJsonRec("Chrome", "Visited docs", "2026-12-20T12:00:00.000Z", url="https://docs.python.org")
            ])
            store.indexPath().unlink()
            rebuilt = store.stats()
            self.assertEqual(rebuilt["total_events"], 1)
            self.assertTrue(store.indexPath().is_file())

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps TimelineStore cleanly."""
        importlib.import_module("mxy.qs.takeout.myactivity.TimelineStore")
        self.assertTrue(isinstance(myactivity.TimelineStore, type))


if __name__ == "__main__":
    unittest.main()
