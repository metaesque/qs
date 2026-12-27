#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.HostStream."""

import hashlib
import importlib
from pathlib import Path
import sys
import tempfile
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths, Stream
from mxy.qs import proto, streams  # noqa: E402  # EventSchema, BaseTier1Store, BaseTimelineStore, HostStream


class _DemoTier1(streams.BaseTier1Store):
    """Concrete BaseTier1Store reading <host>/demo.log lines for HostStream tests."""

    STREAM_NAME = "demo"

    def _discoverTargets(
        self, sources: Sequence[str | Path], **kwargs: Any
    ) -> List[Dict[str, Any]]:
        """Discover <host>/demo.log files under sources."""
        h_filt = str(kwargs.get("host") or "").strip().lower()
        found: List[Dict[str, Any]] = []
        for raw_src in sources:
            src = Path(raw_src)
            if not src.is_dir():
                continue
            for fp in sorted(src.glob("*/demo.log")):
                host = fp.parent.name
                if h_filt and host.lower() != h_filt:
                    continue
                found.append({"host": host, "path": fp.resolve(), "rel_key": f"{host}/demo.log"})
        return found

    def _ingestTarget(
        self,
        target: Mapping[str, Any],
        *,
        watermarks: Dict[str, Dict[str, Any]],
        force_rescan: bool,
        dry_run: bool,
        collect_records: bool,
        progress: Any,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Parse lines into timestamped host records and persist into Tier-1."""
        _ = (progress, kwargs)
        fp = Path(target["path"])
        host = str(target["host"])
        key = str(target["rel_key"])
        plan = self._planCursor(fp, watermarks.get(key), force_rescan=force_rescan)
        if plan["action"] == "skip":
            return {
                "file": key,
                "action": "skip",
                "rotated": False,
                "records_parsed": 0,
                "novel": 0,
                "deduplicated": 0,
                "novel_records": [] if collect_records else None,
            }
        recs: List[Dict[str, Any]] = []
        with fp.open("rb") as fh:
            fh.seek(int(plan["start_offset"]))
            for idx, raw_b in enumerate(fh, start=int(plan["start_line"])):
                txt = raw_b.decode("utf-8").strip()
                if not txt:
                    continue
                sha = hashlib.sha256(f"{host}:{idx}:{txt}".encode("utf-8")).hexdigest()
                recs.append(
                    {
                        "content_sha256": sha,
                        "event_id": f"demo_{sha[:12]}",
                        "timestamp_utc": "2026-12-19T12:00:00Z",
                        "timestamp_epoch_ms": 1797681600000 + idx * 1000,
                        "date_ymd": "2026-12-19",
                        "host": host,
                        "text": txt,
                    }
                )
            end_off = fh.tell()
        novel_n, dedup_n, novel_recs = self._storeBatch(recs, dry_run=dry_run)
        if not dry_run:
            watermarks[key] = self._buildWatermark(
                fp, plan, end_off, len(recs), extra={"host": host}
            )
        return {
            "file": key,
            "action": plan["action"],
            "rotated": plan["rotated"],
            "records_parsed": len(recs),
            "novel": novel_n,
            "deduplicated": dedup_n,
            "novel_records": novel_recs if collect_records else None,
        }


class _DemoTimeline(streams.BaseTimelineStore):
    """Concrete BaseTimelineStore persisting host-scoped demo QsEvents."""

    STREAM_NAME = "demo"

    def upsertRecords(
        self,
        records: Iterable[Mapping[str, Any]],
        reset: bool = False,
        day_format: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Write demo QsEvents to daily ledgers and atomic index.json."""
        if reset:
            self.resetLedgers()
        fmts = self._targetFormats(day_format)
        by_day: Dict[str, List[Dict[str, Any]]] = {}
        for rec in records:
            ev = proto.EventSchema.normalizeEvent(
                {
                    "event_id": str(rec["event_id"]),
                    "stream": self.STREAM_NAME,
                    "event_kind": "demo_event",
                    "account": self.scope,
                    "start_epoch_ms": int(rec["timestamp_epoch_ms"]),
                    "end_epoch_ms": int(rec["timestamp_epoch_ms"]),
                    "date_ymd": str(rec["date_ymd"]),
                    "text_body": str(rec["text"]),
                    "attrs": {"host": self.scope},
                }
            )
            by_day.setdefault(ev["date_ymd"], []).append(ev)
        written: List[Path] = []
        added = 0
        for ymd, evs in sorted(by_day.items()):
            existing = {
                str(e["event_id"]): dict(e)
                for e in self.day_ledger.loadDay(ymd, as_day_record=False)
            }
            for ev in evs:
                if ev["event_id"] not in existing:
                    existing[ev["event_id"]] = ev
                    added += 1
            written.extend(self._writeDayLedgers(ymd, list(existing.values()), fmts))
        dates = self.day_ledger.listDates()
        total = sum(
            len(self.day_ledger.loadDay(d, as_day_record=False)) for d in dates
        )
        idx = self.writeIndex(
            {
                "schema_version": 1,
                "stream": self.STREAM_NAME,
                "scope": self.scope,
                "day_count": len(dates),
                "first_day_ymd": dates[0] if dates else "",
                "last_day_ymd": dates[-1] if dates else "",
                "event_count": total,
                "day_formats": self._countDayFormats(dates),
            }
        )
        return {
            "scope": self.scope,
            "days_updated": len(by_day),
            "events_added": added,
            "written_paths": [str(p) for p in written],
            "index": idx,
        }

    def stats(self) -> Dict[str, Any]:
        """Return persisted index.json or empty stats dict."""
        return self.loadIndex() or {
            "day_count": 0,
            "event_count": 0,
            "first_day_ymd": "",
            "last_day_ymd": "",
            "day_formats": {"pbl.gz": 0, "pbl": 0, "jsonl": 0},
        }


class _DemoHostStream(streams.HostStream):
    """Concrete HostStream subclass used to verify shared host lifecycle."""

    STREAM_NAME = "demo"
    ENV_LOG_DIR = "WMC_DEMO_HOST_DIR"

    def tier1Store(self) -> _DemoTier1:
        """Bind _DemoTier1 under qs/data/stream_cas/demo."""
        return _DemoTier1(self.streamCasDir(), clock_fn=self._clock_fn)

    def timelineStore(self, host: str, **kwargs: Any) -> _DemoTimeline:
        """Bind _DemoTimeline under qs/data/stream/demo/<host>/."""
        return _DemoTimeline(
            paths=self.paths,
            scope=host,
            day_ledger=self.dayLedger(scope=host),
            day_format=kwargs.get("day_format", self.day_format),
            clock_fn=self._clock_fn,
        )


class TestHostStream(unittest.TestCase):
    """Verify HostStream source discovery, host partitioning, cleanRaw, and ingest."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace with a Gmail account folder present."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, environ={})
        paths.accountDir("operator@example.com").mkdir(parents=True, exist_ok=True)
        return paths

    @staticmethod
    def _seedLogs(paths: qs.Paths) -> Path:
        """Seed two hosts under qs/data/raw/host/."""
        host_root = paths.rawHostDir()
        (host_root / "peridot").mkdir(parents=True, exist_ok=True)
        (host_root / "spark1").mkdir(parents=True, exist_ok=True)
        (host_root / "peridot" / "demo.log").write_text("alpha\nbeta\n", encoding="utf-8")
        (host_root / "spark1" / "demo.log").write_text("gamma\n", encoding="utf-8")
        return host_root

    def test_defaultSources(self) -> None:
        """Resolve paths.rawHostDir() without mkdir and honor ENV_LOG_DIR."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            st = _DemoHostStream(paths=paths, environ={})
            self.assertEqual(st.defaultSources(), [paths.rawHostDir()])
            self.assertFalse(paths.rawHostDir().exists())

            custom = Path(tmp).resolve() / "alt_hosts"
            st_env = _DemoHostStream(
                paths=paths, environ={"WMC_DEMO_HOST_DIR": str(custom)}
            )
            self.assertEqual(st_env.defaultSources(), [custom])

    def test_splitRaw(self) -> None:
        """Partition Tier-2 ledgers per host with zero Gmail account fallback."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedLogs(paths)
            st = _DemoHostStream(paths=paths, environ={})
            st.getRaw()
            split = st.splitRaw()
            self.assertEqual(split["hosts"], ["peridot", "spark1"])
            self.assertEqual(split["events_added"], 3)
            self.assertTrue((paths.streamDir("demo", "peridot") / "index.json").is_file())
            self.assertTrue((paths.streamDir("demo", "spark1") / "index.json").is_file())
            self.assertFalse(paths.streamDir("demo", "operator@example.com").exists())
            self.assertEqual(st.discoverHosts(), ["peridot", "spark1"])
            self.assertEqual(st.discoverHosts("SPARK1"), ["spark1"])

    def test_cleanRaw(self) -> None:
        """Aggregate Tier-1 and Tier-2 stats across all hosts or one host filter."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedLogs(paths)
            st = _DemoHostStream(paths=paths, environ={})
            self.assertFalse(st.cleanRaw()["ready"])
            st.ingest()

            all_st = st.cleanRaw()
            self.assertTrue(all_st["ready"])
            self.assertEqual(all_st["hosts"], ["peridot", "spark1"])
            self.assertEqual(all_st["tier2"]["event_count"], 3)

            one_st = st.cleanRaw(host="peridot")
            self.assertTrue(one_st["ready"])
            self.assertEqual(one_st["hosts"], ["peridot"])
            self.assertEqual(one_st["tier1"]["record_count"], 2)
            self.assertEqual(one_st["tier2"]["event_count"], 2)

    def test_ingest(self) -> None:
        """Run dry-run and live single-pass ingest with workspace-relative receipts."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedLogs(paths)
            st = _DemoHostStream(paths=paths, environ={})

            dry = st.ingest(dry_run=True)
            self.assertTrue(dry["dry_run"])
            self.assertEqual(dry["hosts"], ["peridot", "spark1"])
            self.assertEqual(dry["output_rel_paths"], [])
            self.assertFalse(paths.streamDir("demo").exists())

            live = st.ingest()
            self.assertEqual(live["scope_kind"], qs.Stream.SCOPE_HOST)
            self.assertEqual(live["hosts"], ["peridot", "spark1"])
            rels = live["output_rel_paths"]
            self.assertTrue("qs/data/stream/demo/peridot/index.json" in rels, rels)
            self.assertTrue("qs/data/stream/demo/spark1/index.json" in rels, rels)
            self.assertFalse(any("operator@example.com" in r for r in rels))

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps HostStream and binds SCOPE_HOST."""
        importlib.import_module("mxy.qs.streams.HostStream")
        self.assertTrue(isinstance(streams.HostStream, type))
        self.assertEqual(streams.HostStream.SCOPE_KIND, qs.Stream.SCOPE_HOST)


if __name__ == "__main__":
    unittest.main()
