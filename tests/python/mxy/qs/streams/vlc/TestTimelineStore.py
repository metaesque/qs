#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.vlc.TimelineStore."""

import importlib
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
from mxy.qs import proto, streams  # noqa: E402  # EventFrameStore, EventSchema, BaseTimelineStore
from mxy.qs.streams import vlc  # noqa: E402  # PlaybackSynthesizer, TimelineStore, VlcLogReader


class TestTimelineStore(unittest.TestCase):
    """Verify Tier-2 VLC .pbl.gz/.jsonl ledgers, zero residuals, and search."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside a resolved temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _sampleRecs() -> list:
        """Build multi-action vlc.log Tier-1 records across two directories."""
        blob = (
            "20230402.140000Z pid=10 started watching file:///media/shows/The%20Unit/ep1.mp4 with duration 600\n"
            "20230402.140200Z pid=10 simple   pause\n"
            "20230402.140300Z pid=10 simple   pause\n"
            "20230402.140500Z pid=10 jump from 240s to 300s\n"
            "20230402.140600Z pid=10 simple q quit\n"
            "20230402.150000Z pid=11 started watching file:///media/private/clip.mkv with duration 200\n"
            "20230402.150030Z pid=11 special jump -15\n"
            "20230402.150100Z pid=11 simple q quit\n"
        )
        return list(vlc.VlcLogReader.iterText(blob))

    def test_recordToEvent(self) -> None:
        """Lift media_url, media_path, media_dir, and metrics with 0 residuals."""
        synthesized = vlc.PlaybackSynthesizer.synthesize(self._sampleRecs())
        sess = next(e for e in synthesized if e["event_kind"] == "vlc_watch_session")
        ev = vlc.TimelineStore.recordToEvent(sess, account="default")
        self.assertEqual(ev["stream"], "vlc")
        self.assertEqual(ev["event_kind"], "vlc_watch_session")
        self.assertEqual(
            ev["attrs"]["media_url"],
            "file:///media/shows/The%20Unit/ep1.mp4",
        )
        self.assertEqual(
            ev["attrs"]["media_path"],
            "/media/shows/The Unit/ep1.mp4",
        )
        self.assertEqual(ev["attrs"]["media_dir"], "/media/shows/The Unit")
        self.assertEqual(ev["attrs"]["tz_assumed"], "UTC")
        self.assertEqual(ev["attrs"]["close_reason"], "quit")
        self.assertEqual(ev["metrics"]["dwell_sec"], 300.0)
        self.assertEqual(ev["metrics"]["paused_sec"], 60.0)
        self.assertEqual(ev["metrics"]["skipped_sec"], 60.0)
        self.assertEqual(ev["payload_json"], "")
        self.assertEqual(proto.EventSchema.residualKeys(ev), {})

    def test_upsertRecords(self) -> None:
        """Write .pbl.gz + .jsonl + index.json under stream/vlc/default/days/."""
        self.assertTrue(issubclass(vlc.TimelineStore, streams.BaseTimelineStore))
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = vlc.TimelineStore(paths=paths)
            self.assertEqual(store.scope, "default")
            self.assertTrue(
                store.store_root.as_posix().endswith("qs/data/stream/vlc/default")
            )
            res = store.upsertRecords(self._sampleRecs())
            self.assertEqual(res["days_updated"], 1)
            self.assertEqual(res["sessions_added"], 2)
            self.assertEqual(res["actions_added"], 8)

            pbl_p = store.day_ledger.dayPath("2023-04-02", "pbl.gz")
            jsonl_p = store.day_ledger.dayPath("2023-04-02", "jsonl")
            self.assertTrue(pbl_p.is_file())
            self.assertTrue(jsonl_p.is_file())
            self.assertTrue(store.indexPath().is_file())

            ver = proto.EventFrameStore.verifyFile(pbl_p)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["frame_count"], 10)
            for ev in proto.EventFrameStore.readEvents(pbl_p, as_day_record=False):
                self.assertEqual(proto.EventSchema.residualKeys(ev), {})

    def test_upsertRecords_extend(self) -> None:
        """Update an extended watch session in place when new lines arrive."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = vlc.TimelineStore(paths=paths)
            part1 = list(
                vlc.VlcLogReader.iterText(
                    "20230402.140000Z pid=99 started watching file:///v/ep.mp4 with duration 600\n"
                    "20230402.140100Z pid=99 simple   pause\n"
                )
            )
            r1 = store.upsertRecords(part1)
            self.assertEqual(r1["sessions_added"], 1)
            self.assertEqual(store.stats()["total_dwell_sec"], 60.0)

            part2 = part1 + list(
                vlc.VlcLogReader.iterText(
                    "20230402.140130Z pid=99 simple   pause\n"
                    "20230402.140330Z pid=99 simple q quit\n"
                )
            )
            r2 = store.upsertRecords(part2)
            self.assertEqual(r2["events_updated"], 1)
            self.assertEqual(r2["sessions_added"], 0)
            self.assertEqual(store.stats()["session_count"], 1)
            self.assertEqual(store.stats()["total_dwell_sec"], 180.0)

    def test_rebuildIndex(self) -> None:
        """Rebuild index.json rollups with top_media, top_dirs, and formats."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = vlc.TimelineStore(paths=paths)
            store.upsertRecords(self._sampleRecs())
            store.indexPath().unlink()

            rebuilt = store.stats()
            self.assertEqual(rebuilt["day_count"], 1)
            self.assertEqual(rebuilt["session_count"], 2)
            self.assertEqual(rebuilt["action_count"], 8)
            self.assertEqual(rebuilt["total_dwell_sec"], 360.0)
            self.assertEqual(rebuilt["day_formats"]["pbl.gz"], 1)
            self.assertEqual(rebuilt["day_formats"]["jsonl"], 1)
            self.assertEqual(rebuilt["top_media"][0]["media"], "ep1.mp4")
            self.assertEqual(
                rebuilt["top_dirs"][0]["media_dir"], "/media/shows/The Unit"
            )

    def test_stats_host(self) -> None:
        """Filter stats(host=...) without overwriting unified index.json."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = vlc.TimelineStore(paths=paths)
            recs = list(
                vlc.VlcLogReader.iterText(
                    "20230402.140000Z pid=1 started watching file:///a/x.mp4 with duration 300\n"
                    "20230402.140100Z pid=1 simple q quit\n",
                    host="peridot",
                )
            ) + list(
                vlc.VlcLogReader.iterText(
                    "20230402.150000Z pid=2 started watching file:///b/y.mp4 with duration 300\n"
                    "20230402.150200Z pid=2 simple q quit\n",
                    host="spark1",
                )
            )
            store.upsertRecords(recs)
            st_p = store.stats(host="peridot")
            self.assertEqual(st_p["host_filter"], "peridot")
            self.assertEqual(st_p["total_dwell_sec"], 60.0)
            self.assertEqual(store.loadIndex()["total_dwell_sec"], 180.0)

    def test_search(self) -> None:
        """Filter VLC events by media, min_dwell, event_kind, and pattern."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = vlc.TimelineStore(paths=paths)
            store.upsertRecords(self._sampleRecs())

            by_media = store.search(media="The Unit", event_kind="session")
            self.assertEqual(by_media["total_matched"], 1)
            self.assertEqual(by_media["matches"][0]["media_name"], "ep1.mp4")

            by_dwell = store.search(min_dwell=120.0)
            self.assertEqual(by_dwell["total_matched"], 1)
            self.assertEqual(by_dwell["matches"][0]["dwell_sec"], 300.0)

            by_act = store.search(pattern="jump -15", event_kind="action")
            self.assertEqual(by_act["total_matched"], 1)
            self.assertEqual(by_act["matches"][0]["media_dir"], "/media/private")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps TimelineStore cleanly."""
        importlib.import_module("mxy.qs.streams.vlc.TimelineStore")
        self.assertTrue(isinstance(vlc.TimelineStore, type))


if __name__ == "__main__":
    unittest.main()
