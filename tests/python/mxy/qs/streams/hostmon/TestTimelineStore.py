#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.hostmon.TimelineStore."""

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
from mxy.qs.streams import hostmon  # noqa: E402  # EpisodeReader, TimelineStore


class TestTimelineStore(unittest.TestCase):
    """Verify hostmon Tier-2 ledgers, zero residuals, index rollups, and search."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside a resolved temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _ep(
        *,
        host: str = "peridot",
        kind: str = "app_focus",
        ts: float = 1797696000.0,
        end_ts: float = 1797696180.0,
        ymd: str = "2026-12-19",
        title: str = "Focus: Emacs",
        attrs: dict | None = None,
        metrics: dict | None = None,
        significance: int = 60,
    ) -> dict:
        """Build one normalized Tier-1 hostmon episode record via EpisodeReader."""
        raw = {
            "host": host,
            "kind": kind,
            "ts": ts,
            "iso": f"{ymd}T16:00:00+00:00",
            "end_ts": end_ts,
            "end_iso": f"{ymd}T16:03:00+00:00",
            "duration_sec": round(end_ts - ts, 3),
            "ym": ymd[:7],
            "date_ymd": ymd,
            "title": title,
            "significance": significance,
            "privacy_tier": "private",
            "tags": ["hostmon", kind],
            "metrics": metrics if metrics is not None else {"duration_sec": round(end_ts - ts, 3)},
            "attrs": attrs if attrs is not None else {"host": host, "app": "Emacs", "bundle_id": "org.gnu.Emacs"},
        }
        rec = hostmon.EpisodeReader.parseRecord(
            raw, tz="UTC", source_file=f"/episodes/{host}/{ymd[:7]}/episodes.jsonl"
        )
        assert rec is not None
        return rec

    def _sampleRecords(self) -> list:
        """Build multi-kind episode records across two calendar days."""
        return [
            self._ep(
                kind="app_focus",
                ts=1797696000.0,
                end_ts=1797696300.0,
                ymd="2026-12-19",
                title="Focus: Emacs",
                attrs={"app": "Emacs", "bundle_id": "org.gnu.Emacs"},
                metrics={"duration_sec": 300.0, "samples": 10.0},
            ),
            self._ep(
                kind="app_focus",
                ts=1797696400.0,
                end_ts=1797696520.0,
                ymd="2026-12-19",
                title="Focus: Chrome",
                attrs={"app": "Chrome", "bundle_id": "com.google.Chrome"},
                metrics={"duration_sec": 120.0, "samples": 4.0},
            ),
            self._ep(
                kind="hid_idle",
                ts=1797697000.0,
                end_ts=1797697420.0,
                ymd="2026-12-19",
                title="Idle: 420s",
                attrs={},
                metrics={"duration_sec": 420.0, "peak_idle_sec": 420.0},
            ),
            self._ep(
                kind="compute_burst",
                ts=1797782400.0,
                end_ts=1797782520.0,
                ymd="2026-12-20",
                title="Burst: vllm",
                attrs={"top_exe": "vllm"},
                metrics={"duration_sec": 120.0, "peak_load1": 8.5, "peak_cpu_pct": 98.0},
            ),
            self._ep(
                kind="security_listener_change",
                ts=1797782600.0,
                end_ts=1797782600.0,
                ymd="2026-12-20",
                title="Listeners: +1/-0",
                attrs={"added": "tcp:0.0.0.0:8080", "exposed_added": "tcp:0.0.0.0:8080"},
                metrics={"added_count": 1.0, "exposed_added_count": 1.0},
                significance=95,
            ),
        ]

    def test_recordToEvent(self) -> None:
        """Project episodes into canonical 17-field QsEvents with zero residuals."""
        for rec in self._sampleRecords():
            ev = hostmon.TimelineStore.recordToEvent(rec, account="peridot")
            self.assertEqual(ev["stream"], "hostmon")
            self.assertEqual(ev["event_kind"], rec["kind"])
            self.assertEqual(ev["actor"], "peridot")
            self.assertEqual(ev["payload_json"], "")
            self.assertEqual(proto.EventSchema.residualKeys(ev), {})
            self.assertEqual(ev["attrs"]["host"], "peridot")
            self.assertEqual(ev["attrs"]["content_sha256"], rec["content_sha256"])
            self.assertTrue("local_iso" in ev["attrs"])
            self.assertTrue("end_local_iso" in ev["attrs"])
            self.assertTrue("source_file" in ev["attrs"])
            self.assertIn("duration_sec", ev["metrics"])
            self.assertTrue(len(ev["text_body"]) > 0, ev["event_kind"])

    def test_upsertRecords(self) -> None:
        """Write verified .pbl.gz and .jsonl ledgers idempotently under host scope."""
        self.assertTrue(issubclass(hostmon.TimelineStore, streams.BaseTimelineStore))
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = hostmon.TimelineStore(
                paths=paths,
                scope="peridot",
                clock_fn=lambda: "2026-12-22T21:00:00Z",
            )
            self.assertTrue(
                store.store_root.as_posix().endswith("qs/data/stream/hostmon/peridot")
            )
            recs = self._sampleRecords()
            r1 = store.upsertRecords(recs)
            self.assertEqual(r1["days_updated"], 2)
            self.assertEqual(r1["events_added"], 5)
            self.assertEqual(r1["events_deduplicated"], 0)
            self.assertTrue(store.indexPath().is_file())

            pbl_p = store.day_ledger.dayPath("2026-12-19", "pbl.gz")
            jsonl_p = store.day_ledger.dayPath("2026-12-19", "jsonl")
            self.assertTrue(pbl_p.is_file())
            self.assertTrue(jsonl_p.is_file())
            ver = proto.EventFrameStore.verifyFile(pbl_p)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["frame_count"], 3)

            r2 = store.upsertRecords(recs)
            self.assertEqual(r2["events_added"], 0)
            self.assertEqual(r2["events_deduplicated"], 5)

            updated = dict(recs[0])
            updated["significance"] = 75
            r3 = store.upsertRecords([updated])
            self.assertEqual(r3["events_updated"], 1)

    def test_rebuildIndex(self) -> None:
        """Rebuild atomic index.json with by_kind, top_apps, and security_events."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = hostmon.TimelineStore(
                paths=paths,
                scope="peridot",
                clock_fn=lambda: "2026-12-22T21:00:00Z",
            )
            store.upsertRecords(self._sampleRecords())
            store.indexPath().unlink()

            st = store.stats()
            self.assertEqual(st["day_count"], 2)
            self.assertEqual(st["event_count"], 5)
            self.assertEqual(st["first_day_ymd"], "2026-12-19")
            self.assertEqual(st["last_day_ymd"], "2026-12-20")
            self.assertEqual(st["security_events"], 1)
            self.assertEqual(st["total_duration_sec"], 960.0)
            self.assertEqual(st["by_kind"]["app_focus"], 2)
            self.assertEqual(st["top_apps"][0], {"app": "Emacs", "duration_sec": 300.0})
            self.assertEqual(st["day_formats"], {"pbl.gz": 2, "pbl": 0, "jsonl": 2})

    def test_stats_host(self) -> None:
        """Filter stats by host without mutating persisted scope index.json."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = hostmon.TimelineStore(paths=paths, scope="peridot")
            recs = [
                self._ep(host="peridot", title="Focus: Emacs"),
                self._ep(
                    host="spark1",
                    kind="compute_burst",
                    ts=1797696500.0,
                    end_ts=1797696600.0,
                    title="Burst: vllm",
                    attrs={"top_exe": "vllm"},
                ),
            ]
            store.upsertRecords(recs)
            st_s = store.stats(host="spark1")
            self.assertEqual(st_s["host_filter"], "spark1")
            self.assertEqual(st_s["event_count"], 1)
            self.assertEqual(store.loadIndex()["event_count"], 2)

    def test_search(self) -> None:
        """Search newest-first by regex pattern, kind, min_duration, and dates."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = hostmon.TimelineStore(paths=paths, scope="peridot")
            store.upsertRecords(self._sampleRecords())

            by_kind = store.search(kind="app_focus")
            self.assertEqual(by_kind["total_matched"], 2)
            self.assertEqual(by_kind["matches"][0]["app"], "Chrome")

            by_dur = store.search(min_duration=300.0)
            self.assertEqual(by_dur["total_matched"], 2)

            by_rx = store.search(pattern="0\\.0\\.0\\.0:8080", since_ymd="2026-12-20")
            self.assertEqual(by_rx["total_matched"], 1)
            self.assertEqual(by_rx["matches"][0]["event_kind"], "security_listener_change")

            capped = store.search(limit=2)
            self.assertEqual(capped["returned"], 2)
            self.assertEqual(capped["total_matched"], 5)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps TimelineStore cleanly."""
        importlib.import_module("mxy.qs.streams.hostmon.TimelineStore")
        self.assertTrue(isinstance(hostmon.TimelineStore, type))


if __name__ == "__main__":
    unittest.main()
