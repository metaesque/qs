#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.vlc.PlaybackSynthesizer."""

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

from mxy.qs.streams import vlc  # noqa: E402  # PlaybackSynthesizer, VlcLogReader


class TestPlaybackSynthesizer(unittest.TestCase):
    """Verify per-pid playhead transitions, dwell, unique coverage, and rollups."""

    @staticmethod
    def _parse(lines: list) -> list:
        """Parse raw vlc.log lines through VlcLogReader."""
        return list(vlc.VlcLogReader.iterText("\n".join(lines) + "\n"))

    def test_mergeIntervals(self) -> None:
        """Merge overlapping and unsorted spans into exact unique coverage."""
        merged, total = vlc.PlaybackSynthesizer.mergeIntervals(
            [(100.0, 200.0), (0.0, 60.0), (150.0, 240.0), (50.0, 80.0), (10.0, 10.0)]
        )
        self.assertEqual(merged, [(0.0, 80.0), (100.0, 240.0)])
        self.assertEqual(total, 220.0)
        self.assertEqual(vlc.PlaybackSynthesizer.mergeIntervals([]), ([], 0.0))

    def test_synthesize_pause(self) -> None:
        """Track spacebar pause toggles, play, dwell_sec, and paused_sec."""
        recs = self._parse(
            [
                "20230402.140000Z pid=10 started watching file:///vid/ep1.mp4 with duration 600",
                "20230402.140200Z pid=10 simple   pause",
                "20230402.140300Z pid=10 simple   pause",
                "20230402.140500Z pid=10 simple q quit",
            ]
        )
        events = vlc.PlaybackSynthesizer.synthesize(recs)
        sessions = [e for e in events if e["event_kind"] == "vlc_watch_session"]
        actions = [e for e in events if e["event_kind"] == "vlc_action"]
        self.assertEqual(len(sessions), 1)
        self.assertEqual(len(actions), 4)
        s = sessions[0]
        self.assertEqual(s["dwell_sec"], 240.0)
        self.assertEqual(s["paused_sec"], 60.0)
        self.assertEqual(s["unique_coverage_sec"], 240.0)
        self.assertEqual(s["pause_count"], 1)
        self.assertEqual(s["completion_ratio"], 0.4)
        self.assertEqual(s["close_reason"], "quit")
        self.assertEqual(actions[1]["media_dir"], "/vid")

    def test_synthesize_jumps(self) -> None:
        """Compute unique coverage, skipped_sec, and rewound_sec across seeks."""
        recs = self._parse(
            [
                "20230402.140000Z pid=20 started watching file:///vid/show.mkv with duration 600",
                "20230402.140140Z pid=20 jump from 100s to 300s",
                "20230402.140240Z pid=20 special jump -15",
                "20230402.140310Z pid=20 simple q quit",
            ]
        )
        events = vlc.PlaybackSynthesizer.synthesize(recs)
        s = next(e for e in events if e["event_kind"] == "vlc_watch_session")
        self.assertEqual(s["dwell_sec"], 190.0)
        self.assertEqual(s["unique_coverage_sec"], 175.0)
        self.assertEqual(s["skipped_sec"], 200.0)
        self.assertEqual(s["rewound_sec"], 15.0)
        self.assertEqual(s["seek_count"], 2)
        self.assertAlmostEqual(s["completion_ratio"], 175.0 / 600.0, places=4)

    def test_synthesize_rate(self) -> None:
        """Apply COMMAND --rate and simple rate updates to playhead advance."""
        recs = self._parse(
            [
                "20230402.140000Z pid=30 COMMAND: --rate 2.0 /vid/lecture.mp4",
                "20230402.140001Z pid=30 started watching file:///vid/lecture.mp4 with duration 1000",
                "20230402.140101Z pid=30 simple r rate 1.0",
                "20230402.140201Z pid=30 simple q quit",
            ]
        )
        events = vlc.PlaybackSynthesizer.synthesize(recs)
        s = next(e for e in events if e["event_kind"] == "vlc_watch_session")
        self.assertEqual(s["dwell_sec"], 120.0)
        self.assertEqual(s["unique_coverage_sec"], 180.0)
        self.assertEqual(s["rate"], 1.0)
        self.assertEqual(s["final_playhead_sec"], 180.0)

    def test_synthesize_idle(self) -> None:
        """Cap stale open session at idle_cap_sec and close prior to next cmd."""
        recs = self._parse(
            [
                "20230402.140000Z pid=40 started watching file:///vid/long.mp4 with duration 7200",
                "20230402.160000Z pid=40 COMMAND: /vid/next.mp4",
                "20230402.160001Z pid=40 started watching file:///vid/next.mp4 with duration -1",
            ]
        )
        events = vlc.PlaybackSynthesizer.synthesize(recs, idle_cap_sec=600.0)
        sessions = [e for e in events if e["event_kind"] == "vlc_watch_session"]
        self.assertEqual(len(sessions), 2)
        self.assertEqual(sessions[0]["dwell_sec"], 600.0)
        self.assertTrue(sessions[0]["was_capped"])
        self.assertEqual(sessions[0]["close_reason"], "idle_cap")
        self.assertEqual(sessions[1]["duration_sec"], -1)
        self.assertEqual(sessions[1]["completion_ratio"], 0.0)
        self.assertEqual(sessions[1]["close_reason"], "eof")

    def test_synthesize_pids(self) -> None:
        """Isolate concurrent pids and close previous media on next start."""
        recs = self._parse(
            [
                "20230402.140000Z pid=51 started watching file:///a/one.mp4 with duration 300",
                "20230402.140030Z pid=52 started watching file:///b/two.mp4 with duration 300",
                "20230402.140100Z pid=51 started watching file:///a/three.mp4 with duration 300",
                "20230402.140130Z pid=52 simple q quit",
                "20230402.140200Z pid=51 simple q quit",
            ]
        )
        events = vlc.PlaybackSynthesizer.synthesize(recs)
        sessions = [e for e in events if e["event_kind"] == "vlc_watch_session"]
        self.assertEqual(len(sessions), 3)
        by_name = {s["media_name"]: s for s in sessions}
        self.assertEqual(by_name["one.mp4"]["dwell_sec"], 60.0)
        self.assertEqual(by_name["one.mp4"]["close_reason"], "next_media")
        self.assertEqual(by_name["two.mp4"]["dwell_sec"], 60.0)
        self.assertEqual(by_name["three.mp4"]["dwell_sec"], 60.0)

    def test_synthesize_unknown(self) -> None:
        """Clamp playhead at duration_sec and handle unknown ? media cleanly."""
        recs = self._parse(
            [
                "20230402.140000Z pid=60 started watching ? with duration -1",
                "20230402.140100Z pid=60 special INFO",
                "20230402.140200Z pid=60 simple q quit",
                "20230402.140300Z pid=61 started watching file:///c/short.mp4 with duration 30",
                "20230402.140500Z pid=61 simple q quit",
            ]
        )
        events = vlc.PlaybackSynthesizer.synthesize(recs)
        sessions = [e for e in events if e["event_kind"] == "vlc_watch_session"]
        self.assertEqual(sessions[0]["dwell_sec"], 120.0)
        self.assertEqual(sessions[0]["completion_ratio"], 0.0)
        self.assertEqual(sessions[1]["dwell_sec"], 30.0)
        self.assertEqual(sessions[1]["unique_coverage_sec"], 30.0)
        self.assertEqual(sessions[1]["completion_ratio"], 1.0)

    def test_summarizeSessions(self) -> None:
        """Aggregate dwell, unique coverage, seeks, and top media/dirs."""
        recs = self._parse(
            [
                "20230402.140000Z pid=70 started watching file:///movies/a.mp4 with duration 200",
                "20230402.140100Z pid=70 special jump 15",
                "20230402.140200Z pid=70 simple q quit",
                "20230402.140300Z pid=71 started watching file:///tv/b.mp4 with duration 100",
                "20230402.140330Z pid=71 simple q quit",
            ]
        )
        events = vlc.PlaybackSynthesizer.synthesize(recs)
        summary = vlc.PlaybackSynthesizer.summarizeSessions(events, top_n=5)
        self.assertEqual(summary["session_count"], 2)
        self.assertEqual(summary["action_count"], 5)
        self.assertEqual(summary["total_dwell_sec"], 150.0)
        self.assertEqual(summary["total_unique_sec"], 150.0)
        self.assertEqual(summary["total_skipped_sec"], 15.0)
        self.assertEqual(summary["total_seeks"], 1)
        self.assertEqual(summary["top_media"][0]["media"], "a.mp4")
        self.assertEqual(summary["top_dirs"][0]["media_dir"], "/movies")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps PlaybackSynthesizer cleanly."""
        importlib.import_module("mxy.qs.streams.vlc.PlaybackSynthesizer")
        self.assertTrue(isinstance(vlc.PlaybackSynthesizer, type))


if __name__ == "__main__":
    unittest.main()
