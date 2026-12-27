#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.BaseTier1Store."""

import hashlib
import importlib
from pathlib import Path
import sys
import tempfile
from typing import Any, Dict, List, Mapping, Sequence
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import streams, takeout  # noqa: E402  # BaseTier1Store, ProgressReporter


class _SampleTier1(streams.BaseTier1Store):
    """Concrete BaseTier1Store subclass ingesting simple line-delimited logs."""

    STREAM_NAME = "sample"
    EXTRA_SUM_KEYS = ("flagged",)

    def _discoverTargets(
        self, sources: Sequence[str | Path], **kwargs: Any
    ) -> List[Dict[str, Any]]:
        """Discover *.log files under sources with optional host filter."""
        h_filt = str(kwargs.get("host") or "").strip().lower()
        found: List[Dict[str, Any]] = []
        for raw_src in sources:
            p = Path(raw_src)
            cands = [p] if p.is_file() else sorted(p.rglob("*.log"))
            for fp in cands:
                host = fp.parent.name
                if h_filt and host.lower() != h_filt:
                    continue
                found.append(
                    {"host": host, "path": fp.resolve(), "rel_key": f"{host}/{fp.name}"}
                )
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
        """Parse lines from start_offset, store via _storeBatch, update watermark."""
        _ = (progress, kwargs)
        fp = Path(target["path"])
        key = str(target["rel_key"])
        host = str(target["host"])
        plan = self._planCursor(fp, watermarks.get(key), force_rescan=force_rescan)
        if plan["action"] == "skip":
            return {
                "file": key,
                "action": "skip",
                "rotated": False,
                "records_parsed": 0,
                "novel": 0,
                "deduplicated": 0,
                "flagged": 0,
                "novel_records": [] if collect_records else None,
            }

        recs: List[Dict[str, Any]] = []
        line_no = int(plan["start_line"]) - 1
        with fp.open("rb") as fh:
            fh.seek(int(plan["start_offset"]))
            for raw_b in fh:
                line_no += 1
                txt = raw_b.decode("utf-8").strip()
                if not txt:
                    continue
                sha = hashlib.sha256(f"{host}:{txt}".encode("utf-8")).hexdigest()
                recs.append(
                    {
                        "content_sha256": sha,
                        "logical_id": f"sample:{host}:{sha[:8]}",
                        "timestamp_utc": "2026-12-19T12:00:00Z",
                        "host": host,
                        "text": txt,
                    }
                )
            end_off = fh.tell()

        novel_n, dedup_n, novel_recs = self._storeBatch(recs, dry_run=dry_run)
        flagged = sum(1 for r in recs if "WARN" in r["text"])
        if not dry_run:
            watermarks[key] = self._buildWatermark(
                fp, plan, end_off, line_no, extra={"host": host}
            )
        return {
            "file": key,
            "action": plan["action"],
            "rotated": plan["rotated"],
            "records_parsed": len(recs),
            "novel": novel_n,
            "deduplicated": dedup_n,
            "flagged": flagged,
            "novel_records": novel_recs if collect_records else None,
        }


class TestBaseTier1Store(unittest.TestCase):
    """Verify BaseTier1Store watermarks, cursor resume, rotation, and stats."""

    @staticmethod
    def _clock() -> str:
        """Return deterministic ISO-8601 UTC timestamp."""
        return "2026-12-19T18:00:00Z"

    def test_loadWatermarks(self) -> None:
        """Save and reload atomic watermarks.json entries cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            store = _SampleTier1(Path(tmp).resolve() / "cas", clock_fn=self._clock)
            self.assertEqual(store.loadWatermarks(), {})
            wm_p = store.saveWatermarks({"peridot/a.log": {"byte_offset": 42}})
            self.assertEqual(wm_p, store.watermarksPath())
            self.assertEqual(store.loadWatermarks()["peridot/a.log"]["byte_offset"], 42)

    def test_ingestSources(self) -> None:
        """Ingest new logs, skip unchanged repeat, and emit progress steps."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            log_p = root / "raw" / "peridot" / "a.log"
            log_p.parent.mkdir(parents=True)
            log_p.write_text("alpha\nWARN beta\n", encoding="utf-8")

            msgs: List[str] = []
            rep = takeout.ProgressReporter(sink_fn=msgs.append, every_entries=1)
            store = _SampleTier1(root / "cas", clock_fn=self._clock)
            r1 = store.ingestSources([root / "raw"], collect_records=True, progress=rep)
            self.assertEqual(r1["novel"], 2)
            self.assertEqual(r1["flagged"], 1)
            self.assertTrue(any("peridot/a.log" in m for m in msgs), msgs)
            sha0 = r1["novel_records"][0]["content_sha256"]
            self.assertTrue(store.hasSha(sha0))
            fetched = store.readBySha(sha0)
            assert fetched is not None
            self.assertEqual(fetched["text"], "alpha")

            r2 = store.ingestSources([root / "raw"])
            self.assertEqual(r2["files_skipped"], 1)
            self.assertEqual(r2["novel"], 0)

    def test_ingestSources_resume(self) -> None:
        """Resume appended log from byte_offset without re-reading prefix."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            log_p = root / "raw" / "peridot" / "a.log"
            log_p.parent.mkdir(parents=True)
            log_p.write_text("one\n", encoding="utf-8")
            store = _SampleTier1(root / "cas", clock_fn=self._clock)
            store.ingestSources([root / "raw"])

            with log_p.open("a", encoding="utf-8") as fh:
                fh.write("two\n")
            r2 = store.ingestSources([root / "raw"], collect_records=True)
            self.assertEqual(r2["resumed_files"], 1)
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["novel_records"][0]["text"], "two")

    def test_ingestSources_rotate(self) -> None:
        """Detect rotated prefix, rescan full file, and deduplicate overlap."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            log_p = root / "raw" / "spark1" / "a.log"
            log_p.parent.mkdir(parents=True)
            log_p.write_text("one\ntwo\n", encoding="utf-8")
            store = _SampleTier1(root / "cas", clock_fn=self._clock)
            store.ingestSources([root / "raw"])

            log_p.write_text("two\nthree\n", encoding="utf-8")
            r2 = store.ingestSources([root / "raw"])
            self.assertEqual(r2["rotated_files"], 1)
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["deduplicated"], 1)

    def test_ingestSources_dryrun(self) -> None:
        """Count novel records on dry_run without creating shards or watermarks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            log_p = root / "raw" / "peridot" / "a.log"
            log_p.parent.mkdir(parents=True)
            log_p.write_text("dry_entry\n", encoding="utf-8")
            store = _SampleTier1(root / "cas", clock_fn=self._clock)
            r1 = store.ingestSources([root / "raw"], dry_run=True)
            self.assertEqual(r1["novel"], 1)
            self.assertFalse(store.watermarksPath().is_file())
            self.assertEqual(store.stats()["record_count"], 0)

    def test_stats(self) -> None:
        """Return total and host-filtered shard and watermark telemetry."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "raw" / "peridot").mkdir(parents=True)
            (root / "raw" / "spark1").mkdir(parents=True)
            (root / "raw" / "peridot" / "a.log").write_text("a\nb\n", encoding="utf-8")
            (root / "raw" / "spark1" / "b.log").write_text("c\n", encoding="utf-8")
            store = _SampleTier1(root / "cas", clock_fn=self._clock)
            store.ingestSources([root / "raw"])
            self.assertEqual(store.stats()["record_count"], 3)
            self.assertEqual(store.stats()["tracked_sources"], 2)
            st_p = store.stats(host="peridot")
            self.assertEqual(st_p["record_count"], 2)
            self.assertEqual(st_p["tracked_sources"], 1)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps BaseTier1Store cleanly."""
        importlib.import_module("mxy.qs.streams.BaseTier1Store")
        self.assertTrue(isinstance(streams.BaseTier1Store, type))


if __name__ == "__main__":
    unittest.main()
