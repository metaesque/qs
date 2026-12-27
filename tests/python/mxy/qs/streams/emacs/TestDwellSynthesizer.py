#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.emacs.DwellSynthesizer."""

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

from mxy.qs.streams import emacs  # noqa: E402  # DwellSynthesizer, EmacsLogReader


class TestDwellSynthesizer(unittest.TestCase):
    """Verify per-host dwell synthesis, MetaQS fields, caps, and host rollups."""

    @staticmethod
    def _metaRec(
        ts_str: str,
        buf: str,
        target: str,
        host: str = "peridot",
        tz: str = "America/Edmonton",
    ) -> dict:
        """Build one MetaQS 0x0c EmacsLogReader record for synthesizer tests."""
        parsed = emacs.EmacsLogReader.parseLine(f"{ts_str}\x0cE\x0c{buf}\x0c{target}\n")
        assert parsed is not None
        rec = emacs.EmacsLogReader.buildRecord(parsed, host=host, tz=tz)
        assert rec is not None
        return rec

    @staticmethod
    def _boundRec(
        ts: int,
        event: str,
        buf: str = "app.py",
        file_p: str = "/Users/alice/projects/qs/app.py",
        cmd: str = "",
        host: str = "peridot",
        sess: str = "default",
        pid: int = 100,
    ) -> dict:
        """Build one explicit boundary/command record for state-machine tests."""
        rec = emacs.EmacsLogReader.buildRecord(
            {
                "ts": ts,
                "event_type": event,
                "buffer": buf,
                "file_path": file_p,
                "command": cmd,
                "pid": pid,
            },
            host=host,
            session_id=sess,
        )
        assert rec is not None
        return rec

    def test_dedupRecords(self) -> None:
        """Deduplicate identical MetaQS records and keep distinct hosts."""
        r1 = self._metaRec("20261219-100000.000000", "a.py", "/src/qs/a.py", "peridot")
        r1_dup = dict(r1)
        r2 = self._metaRec("20261219-100000.000000", "a.py", "/src/qs/a.py", "amethyst2")
        deduped = emacs.DwellSynthesizer.dedupRecords([r1, r1_dup, r2])
        self.assertEqual(len(deduped), 2)
        self.assertEqual([r["host"] for r in deduped], ["amethyst2", "peridot"])

    def test_synthesize_dwell(self) -> None:
        """Synthesize MetaQS 0x0c switch dwells and preserve MetaQS metadata."""
        recs = [
            self._metaRec("20261219-100000.000000", "a.py", "/Users/alice/projects/qs/a.py"),
            self._metaRec("20261219-100200.000000", "Carolyn", "%/Users/alice/projects/hcip/"),
            self._metaRec("20261219-100300.000000", "*Minibuf-1*", "?"),
        ]
        evs = emacs.DwellSynthesizer.synthesize(recs, idle_cap_sec=300.0)
        intervals = [e for e in evs if e["is_interval"]]
        points = [e for e in evs if not e["is_interval"]]
        self.assertEqual(len(intervals), 2)
        self.assertEqual(len(points), 1)
        self.assertEqual(intervals[0]["duration_sec"], 120.0)
        self.assertEqual(intervals[0]["local_ts"], "20261219-100000.000000")
        self.assertEqual(intervals[0]["tz_assumed"], "America/Edmonton")
        self.assertEqual(intervals[0]["target_kind"], "file")
        self.assertEqual(intervals[1]["duration_sec"], 60.0)
        self.assertEqual(intervals[1]["target_kind"], "process_dir")
        self.assertEqual(intervals[1]["cwd"], "/Users/alice/projects/hcip/")
        self.assertEqual(intervals[1]["project"], "hcip")
        self.assertEqual(points[0]["target_kind"], "non_file")
        self.assertEqual(points[0]["local_ts"], "20261219-100300.000000")

    def test_synthesize_hosts(self) -> None:
        """Never synthesize or clamp dwell intervals across different hosts."""
        recs = [
            self._metaRec("20261219-100000.000000", "a.py", "/src/qs/a.py", "peridot"),
            self._metaRec("20261219-100100.000000", "b.org", "/src/hcip/b.org", "amethyst2"),
            self._metaRec("20261219-100200.000000", "c.py", "/src/qs/c.py", "peridot"),
            self._metaRec("20261219-100230.000000", "d.org", "/src/hcip/d.org", "amethyst2"),
        ]
        evs = emacs.DwellSynthesizer.synthesize(recs, idle_cap_sec=300.0)
        intervals = [e for e in evs if e["is_interval"]]
        by_host = {e["host"]: e for e in intervals}
        self.assertEqual(len(intervals), 2)
        self.assertEqual(by_host["peridot"]["duration_sec"], 120.0)
        self.assertEqual(by_host["amethyst2"]["duration_sec"], 90.0)
        self.assertGreater(
            by_host["peridot"]["end_epoch_ms"], by_host["amethyst2"]["start_epoch_ms"]
        )

    def test_synthesize_cap(self) -> None:
        """Cap long switch gaps strictly at idle_cap_sec."""
        recs = [
            self._metaRec("20261219-100000.000000", "a.py", "/src/qs/a.py"),
            self._metaRec("20261219-101500.000000", "b.py", "/src/qs/b.py"),
        ]
        evs = emacs.DwellSynthesizer.synthesize(recs, idle_cap_sec=180.0)
        intervals = [e for e in evs if e["is_interval"]]
        self.assertEqual(len(intervals), 1)
        self.assertEqual(intervals[0]["duration_sec"], 180.0)
        self.assertTrue(intervals[0]["was_capped"])

    def test_synthesize_restart(self) -> None:
        """Close dwell at last activity on session_start restart boundary."""
        recs = [
            self._boundRec(1797600000, "buffer_switch", "a.py"),
            self._boundRec(1797600040, "command", "a.py", cmd="save-buffer"),
            self._boundRec(1797600200, "session_start", "*scratch*", ""),
            self._boundRec(1797600210, "buffer_switch", "b.py"),
            self._boundRec(1797600270, "session_end", "b.py"),
        ]
        evs = emacs.DwellSynthesizer.synthesize(recs, idle_cap_sec=300.0)
        intervals = [e for e in evs if e["is_interval"]]
        self.assertEqual([i["duration_sec"] for i in intervals], [40.0, 60.0])

    def test_synthesize_pid(self) -> None:
        """Close dwell at last activity when Emacs PID changes mid-stream."""
        recs = [
            self._boundRec(1797600000, "buffer_switch", "a.py", pid=100),
            self._boundRec(1797600030, "command", "a.py", cmd="newline", pid=100),
            self._boundRec(1797600150, "buffer_switch", "b.py", pid=205),
            self._boundRec(1797600200, "session_end", "b.py", pid=205),
        ]
        evs = emacs.DwellSynthesizer.synthesize(recs, idle_cap_sec=300.0)
        intervals = [e for e in evs if e["is_interval"]]
        self.assertEqual([i["duration_sec"] for i in intervals], [30.0, 50.0])

    def test_synthesize_idle(self) -> None:
        """Close dwell on idle_start and exclude idle gap seconds."""
        recs = [
            self._boundRec(1797600000, "buffer_switch", "a.py"),
            self._boundRec(1797600090, "idle_start", "a.py"),
            self._boundRec(1797600500, "idle_end", "a.py"),
            self._boundRec(1797600510, "buffer_switch", "a.py"),
            self._boundRec(1797600560, "session_end", "a.py"),
        ]
        evs = emacs.DwellSynthesizer.synthesize(recs, idle_cap_sec=300.0)
        summary = emacs.DwellSynthesizer.summarizeDwell(evs)
        self.assertEqual(summary["interval_count"], 2)
        self.assertEqual(summary["total_dwell_sec"], 140.0)

    def test_clampIntervals(self) -> None:
        """Clamp overlapping sessions on the same host monotonically."""
        recs = [
            self._boundRec(1797600000, "buffer_switch", "a.py", sess="s1"),
            self._boundRec(1797600200, "session_end", "a.py", sess="s1"),
            self._boundRec(1797600100, "buffer_switch", "b.py", sess="s2"),
            self._boundRec(1797600250, "session_end", "b.py", sess="s2"),
        ]
        evs = emacs.DwellSynthesizer.synthesize(recs, idle_cap_sec=300.0)
        intervals = [e for e in evs if e["is_interval"]]
        self.assertEqual([i["duration_sec"] for i in intervals], [200.0, 50.0])
        self.assertEqual(intervals[1]["start_epoch_ms"], 1797600200000)

    def test_summarizeDwell(self) -> None:
        """Aggregate per-host, project, mode, and cwd/file dwell rollups."""
        recs = [
            self._metaRec("20261219-100000.000000", "a.py", "/src/qs/a.py", "peridot"),
            self._metaRec("20261219-100230.000000", "Carolyn", "%/src/hcip/", "peridot"),
            self._metaRec("20261219-100300.000000", "*scratch*", "?", "peridot"),
            self._metaRec("20261219-100000.000000", "b.org", "/src/hcip/b.org", "amethyst2"),
            self._metaRec("20261219-100100.000000", "*Help*", "?", "amethyst2"),
        ]
        evs = emacs.DwellSynthesizer.synthesize(recs, idle_cap_sec=300.0)
        summary = emacs.DwellSynthesizer.summarizeDwell(evs, top_n=5)
        self.assertEqual(summary["total_dwell_sec"], 240.0)
        self.assertEqual(summary["hosts"]["peridot"]["dwell_sec"], 180.0)
        self.assertEqual(summary["hosts"]["amethyst2"]["dwell_sec"], 60.0)
        self.assertEqual(summary["top_hosts"][0]["host"], "peridot")
        self.assertEqual(summary["top_projects"][0]["project"], "qs")
        self.assertTrue(
            any(f["file"] == "/src/hcip/" for f in summary["top_files"])
        )

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps DwellSynthesizer cleanly."""
        importlib.import_module("mxy.qs.streams.emacs.DwellSynthesizer")
        self.assertTrue(isinstance(emacs.DwellSynthesizer, type))

    def test_synthesize_blur(self) -> None:
        """Close dwell on v2 focus_out blur, resume on focus_in, fold edit_ticks."""
        blob = (
            '{"v":2,"event":"buffer_switch","ts":1797694200.0,"iso":"2026-12-19T08:30:00-0700",'
            '"host":"peridot","pid":501,"buffer":"tasks.org","major_mode":"org-mode",'
            '"file_path":"/ssh:wmh@spark1:/srv/projects/hcip/tasks.org",'
            '"cwd":"/ssh:wmh@spark1:/srv/projects/hcip/","edit_ticks":0,'
            '"tramp":{"method":"ssh","user":"wmh","host":"spark1","localname":"/srv/projects/hcip/tasks.org"},'
            '"org_heading":"Ship QS Core V2"}\n'
            '{"v":2,"event":"focus_out","ts":1797694280.0,"iso":"2026-12-19T08:31:20-0700",'
            '"host":"peridot","pid":501,"buffer":"tasks.org","major_mode":"org-mode",'
            '"file_path":"/ssh:wmh@spark1:/srv/projects/hcip/tasks.org","edit_ticks":9}\n'
            '{"v":2,"event":"focus_in","ts":1797694800.0,"iso":"2026-12-19T08:40:00-0700",'
            '"host":"peridot","pid":501,"buffer":"tasks.org","major_mode":"org-mode",'
            '"file_path":"/ssh:wmh@spark1:/srv/projects/hcip/tasks.org",'
            '"tramp":{"method":"ssh","user":"wmh","host":"spark1","localname":"/srv/projects/hcip/tasks.org"},'
            '"org_heading":"Ship QS Core V2","edit_ticks":0}\n'
            '{"v":2,"event":"buffer_switch","ts":1797694845.0,"iso":"2026-12-19T08:40:45-0700",'
            '"host":"peridot","pid":501,"buffer":"app.py","major_mode":"python-mode",'
            '"file_path":"/Users/alice/projects/qs/app.py","edit_ticks":4,'
            '"prev_buffer":"tasks.org","prev_edit_ticks":4}\n'
            '{"v":2,"event":"session_end","ts":1797694900.0,"iso":"2026-12-19T08:41:40-0700",'
            '"host":"peridot","pid":501,"buffer":"app.py","major_mode":"python-mode",'
            '"file_path":"/Users/alice/projects/qs/app.py","edit_ticks":1}\n'
        )
        recs = list(emacs.EmacsLogReader.iterText(blob))
        evs = emacs.DwellSynthesizer.synthesize(recs, idle_cap_sec=300.0)
        intervals = [e for e in evs if e["is_interval"]]
        self.assertEqual([i["duration_sec"] for i in intervals], [80.0, 45.0, 55.0])
        self.assertEqual([i["edit_ticks"] for i in intervals], [9, 4, 1])
        self.assertEqual(intervals[0]["org_heading"], "Ship QS Core V2")
        self.assertEqual(intervals[0]["tramp_host"], "spark1")
        self.assertEqual(intervals[0]["tramp_method"], "ssh")
        self.assertEqual(intervals[0]["format_kind"], "metaqs_v2")
        summary = emacs.DwellSynthesizer.summarizeDwell(evs)
        self.assertEqual(summary["total_dwell_sec"], 180.0)
        self.assertEqual(summary["total_edit_ticks"], 14)

    def test_synthesize_v2idle(self) -> None:
        """Close dwell on v2 idle_start and resume active dwell on v2 idle_end."""
        blob = (
            '{"v":2,"event":"buffer_switch","ts":1797695000.0,"iso":"2026-12-19T08:43:20-0700",'
            '"host":"peridot","pid":601,"buffer":"main.py","major_mode":"python-mode",'
            '"file_path":"/Users/alice/projects/qs/main.py","edit_ticks":0}\n'
            '{"v":2,"event":"idle_start","ts":1797695090.0,"iso":"2026-12-19T08:44:50-0700",'
            '"host":"peridot","pid":601,"buffer":"main.py","major_mode":"python-mode",'
            '"file_path":"/Users/alice/projects/qs/main.py","edit_ticks":5}\n'
            '{"v":2,"event":"idle_end","ts":1797695500.0,"iso":"2026-12-19T08:51:40-0700",'
            '"host":"peridot","pid":601,"buffer":"main.py","major_mode":"python-mode",'
            '"file_path":"/Users/alice/projects/qs/main.py","edit_ticks":0}\n'
            '{"v":2,"event":"session_end","ts":1797695560.0,"iso":"2026-12-19T08:52:40-0700",'
            '"host":"peridot","pid":601,"buffer":"main.py","major_mode":"python-mode",'
            '"file_path":"/Users/alice/projects/qs/main.py","edit_ticks":2}\n'
        )
        recs = list(emacs.EmacsLogReader.iterText(blob))
        evs = emacs.DwellSynthesizer.synthesize(recs, idle_cap_sec=300.0)
        intervals = [e for e in evs if e["is_interval"]]
        self.assertEqual([i["duration_sec"] for i in intervals], [90.0, 60.0])
        self.assertEqual([i["edit_ticks"] for i in intervals], [5, 2])
        summary = emacs.DwellSynthesizer.summarizeDwell(evs)
        self.assertEqual(summary["total_dwell_sec"], 150.0)
        self.assertEqual(summary["total_edit_ticks"], 7)


if __name__ == "__main__":
    unittest.main()
