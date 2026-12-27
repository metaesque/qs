#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.emacs.TimelineStore."""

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
from mxy.qs.streams import emacs  # noqa: E402  # DwellSynthesizer, EmacsLogReader, TimelineStore


class TestTimelineStore(unittest.TestCase):
    """Verify Tier-2 emacs_focus .pbl.gz MetaQS attrs, host stats, and search."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths root inside a resolved temp directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _sampleRecs() -> list:
        """Build authentic MetaQS 0x0c records across two hosts and target kinds."""
        p_blob = (
            "20261219-100000.000000\x0cE\x0cTimelineStore.py\x0c/Users/alice/projects/qs/TimelineStore.py\n"
            "20261219-100200.000000\x0cE\x0cCarolyn\x0c%/Users/alice/projects/hcip/\n"
            "20261219-100300.000000\x0cE\x0c*Minibuf-1*\x0c?\n"
        )
        a_blob = (
            "20261219-100030.000000\x0cE\x0cnotes.org\x0c/Users/alice/projects/hcip/notes.org\n"
            "20261219-100130.000000\x0cE\x0c*Help*\x0c?\n"
        )
        recs = list(emacs.EmacsLogReader.iterText(p_blob, host="peridot", tz="America/Edmonton"))
        recs.extend(emacs.EmacsLogReader.iterText(a_blob, host="amethyst2", tz="America/Edmonton"))
        return recs

    def test_focusToEvent(self) -> None:
        """Lift host, local_ts, tz_assumed, target_kind, and cwd with 0 residuals."""
        synthesized = emacs.DwellSynthesizer.synthesize(self._sampleRecs())
        proc_ev = next(e for e in synthesized if e["target_kind"] == "process_dir")
        ev = emacs.TimelineStore.focusToEvent(proc_ev, account="wade")
        self.assertEqual(ev["stream"], "emacs")
        self.assertEqual(ev["event_kind"], "emacs_focus")
        self.assertEqual(ev["attrs"]["host"], "peridot")
        self.assertEqual(ev["attrs"]["local_ts"], "20261219-100200.000000")
        self.assertEqual(ev["attrs"]["tz_assumed"], "America/Edmonton")
        self.assertEqual(ev["attrs"]["target_kind"], "process_dir")
        self.assertEqual(ev["attrs"]["cwd"], "/Users/alice/projects/hcip/")
        self.assertEqual(ev["payload_json"], "")
        self.assertEqual(proto.EventSchema.residualKeys(ev), {})

    def test_upsertRecords(self) -> None:
        """Write verified .pbl.gz frames across hosts with zero residual keys."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = emacs.TimelineStore(paths=paths, account="wade")
            res = store.upsertRecords(self._sampleRecs())
            self.assertEqual(res["days_updated"], 1)
            self.assertEqual(res["intervals_added"], 3)
            self.assertEqual(res["points_added"], 2)

            pbl_p = store.day_ledger.dayPath("2026-12-19", "pbl.gz")
            self.assertTrue(pbl_p.is_file())
            ver = proto.EventFrameStore.verifyFile(pbl_p)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["frame_count"], 5)

            decoded = proto.EventFrameStore.readEvents(pbl_p, as_day_record=False)
            for ev in decoded:
                self.assertEqual(proto.EventSchema.residualKeys(ev), {})
                self.assertTrue(ev["attrs"]["local_ts"])
                self.assertEqual(ev["attrs"]["tz_assumed"], "America/Edmonton")

    def test_upsertRecords_dedup(self) -> None:
        """Deduplicate event_id on repeat upsert with zero duplicate writes."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = emacs.TimelineStore(paths=paths, account="wade")
            recs = self._sampleRecs()
            r1 = store.upsertRecords(recs)
            r2 = store.upsertRecords(recs)
            self.assertEqual(r1["events_added"], 5)
            self.assertEqual(r2["events_added"], 0)
            self.assertEqual(r2["events_deduplicated"], 5)
            self.assertEqual(store.stats()["total_dwell_sec"], 240.0)

    def test_rebuildIndex(self) -> None:
        """Rebuild index.json with per-host, project, and major-mode rollups."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = emacs.TimelineStore(paths=paths, account="wade")
            store.upsertRecords(self._sampleRecs())
            store.indexPath().unlink()
            rebuilt = store.stats()
            self.assertEqual(rebuilt["day_count"], 1)
            self.assertEqual(rebuilt["total_dwell_sec"], 240.0)
            self.assertEqual(rebuilt["hosts"]["peridot"]["dwell_sec"], 180.0)
            self.assertEqual(rebuilt["hosts"]["amethyst2"]["dwell_sec"], 60.0)
            self.assertEqual(rebuilt["day_formats"]["pbl.gz"], 1)

    def test_stats_host(self) -> None:
        """Filter stats(host=...) without overwriting unified index.json."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = emacs.TimelineStore(paths=paths, account="wade")
            store.upsertRecords(self._sampleRecs())
            st_a = store.stats(host="amethyst2")
            self.assertEqual(st_a["host_filter"], "amethyst2")
            self.assertEqual(st_a["total_dwell_sec"], 60.0)
            self.assertEqual(st_a["interval_count"], 1)
            self.assertEqual(store.loadIndex()["total_dwell_sec"], 240.0)

    def test_search(self) -> None:
        """Match process_dir cwd, host, project, and intervals_only filters."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = emacs.TimelineStore(paths=paths, account="wade")
            store.upsertRecords(self._sampleRecs())

            by_cwd = store.search(pattern=r"/projects/hcip/$", host="peridot")
            self.assertEqual(by_cwd["total_matched"], 1)
            self.assertEqual(by_cwd["matches"][0]["buffer"], "Carolyn")
            self.assertEqual(by_cwd["matches"][0]["target_kind"], "process_dir")

            by_host = store.search(host="amethyst2", intervals_only=True)
            self.assertEqual(by_host["total_matched"], 1)
            self.assertEqual(by_host["matches"][0]["major_mode"], "org-mode")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps TimelineStore cleanly."""
        importlib.import_module("mxy.qs.streams.emacs.TimelineStore")
        self.assertTrue(isinstance(emacs.TimelineStore, type))

    def test_focusToEvent_v2(self) -> None:
        """Lift v2 edit_ticks, org_heading, tramp, and format_kind with 0 residuals."""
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
        )
        recs = list(emacs.EmacsLogReader.iterText(blob))
        focus_iv = next(
            e for e in emacs.DwellSynthesizer.synthesize(recs) if e["is_interval"]
        )
        ev = emacs.TimelineStore.focusToEvent(focus_iv, account="peridot")
        self.assertEqual(ev["metrics"]["edit_ticks"], 9.0)
        self.assertEqual(ev["attrs"]["org_heading"], "Ship QS Core V2")
        self.assertEqual(ev["attrs"]["tramp_host"], "spark1")
        self.assertEqual(ev["attrs"]["tramp_method"], "ssh")
        self.assertEqual(ev["attrs"]["format_kind"], "metaqs_v2")
        self.assertEqual(ev["payload_json"], "")
        self.assertEqual(proto.EventSchema.residualKeys(ev), {})

    def test_upsertRecords_host(self) -> None:
        """Subclass BaseTimelineStore, store under stream/emacs/<host>, search org."""
        self.assertTrue(issubclass(emacs.TimelineStore, streams.BaseTimelineStore))
        blob = (
            '{"v":2,"event":"buffer_switch","ts":1797694200.0,"iso":"2026-12-19T08:30:00-0700",'
            '"host":"peridot","pid":501,"buffer":"tasks.org","major_mode":"org-mode",'
            '"file_path":"/ssh:wmh@spark1:/srv/projects/hcip/tasks.org","edit_ticks":0,'
            '"tramp":{"method":"ssh","user":"wmh","host":"spark1","localname":"/srv/projects/hcip/tasks.org"},'
            '"org_heading":"Ship QS Core V2"}\n'
            '{"v":2,"event":"session_end","ts":1797694260.0,"iso":"2026-12-19T08:31:00-0700",'
            '"host":"peridot","pid":501,"buffer":"tasks.org","major_mode":"org-mode",'
            '"file_path":"/ssh:wmh@spark1:/srv/projects/hcip/tasks.org","edit_ticks":7}\n'
        )
        recs = list(emacs.EmacsLogReader.iterText(blob))
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = emacs.TimelineStore(paths=paths, scope="peridot")
            self.assertEqual(store.store_root, paths.streamDir("emacs", "peridot"))
            self.assertTrue(
                store.store_root.as_posix().endswith("qs/data/stream/emacs/peridot")
            )
            res = store.upsertRecords(recs)
            self.assertEqual(res["scope"], "peridot")
            self.assertEqual(res["intervals_added"], 1)

            pbl_p = store.day_ledger.dayPath("2026-12-19", "pbl.gz")
            for ev in proto.EventFrameStore.readEvents(pbl_p, as_day_record=False):
                self.assertEqual(proto.EventSchema.residualKeys(ev), {})

            hits = store.search(pattern="Ship QS Core V2", intervals_only=True)
            self.assertEqual(hits["total_matched"], 1)
            hit = hits["matches"][0]
            self.assertEqual(hit["edit_ticks"], 7)
            self.assertEqual(hit["tramp_host"], "spark1")
            self.assertEqual(hit["tramp_method"], "ssh")


if __name__ == "__main__":
    unittest.main()
