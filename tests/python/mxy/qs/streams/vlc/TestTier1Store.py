#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.vlc.Tier1Store."""

import gzip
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

from mxy.qs import streams, takeout  # noqa: E402  # BaseTier1Store, ProgressReporter
from mxy.qs.streams import vlc  # noqa: E402  # Tier1Store


class TestTier1Store(unittest.TestCase):
    """Verify VLC Tier-1 pack shards, symlinks, EOF-safe watermarks, and stats."""

    @staticmethod
    def _clock() -> str:
        """Return deterministic ISO-8601 UTC timestamp for watermark tests."""
        return "2026-12-19T18:00:00Z"

    @staticmethod
    def _line(ts: str, pid: int, action: str) -> str:
        """Format one vlc.log line with trailing newline."""
        return f"{ts} pid={pid} {action}\n"

    def test_watermarkKey(self) -> None:
        """Format canonical <host>/<filename> watermark keys with defaults."""
        self.assertEqual(vlc.Tier1Store.watermarkKey(""), "default/vlc.log")
        self.assertEqual(
            vlc.Tier1Store.watermarkKey("peridot", "vlc.log.gz"),
            "peridot/vlc.log.gz",
        )

    def test_ingestFile(self) -> None:
        """Write UTC-Month shard, apply tz_overrides, and skip unchanged file."""
        self.assertTrue(issubclass(vlc.Tier1Store, streams.BaseTier1Store))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cas_dir = root / "stream_cas" / "vlc"
            log_p = root / "raw" / "vlc" / "vlc.log"
            log_p.parent.mkdir(parents=True)
            log_p.write_text(
                self._line("20230402.215900", 10, "COMMAND: /vid/a.mp4")
                + self._line("20230402.140000Z", 10, "simple   pause"),
                encoding="utf-8",
            )
            store = vlc.Tier1Store(cas_dir, clock_fn=self._clock)
            r1 = store.ingestFile(
                log_p,
                tz_overrides={"2023-04-02": "Asia/Makassar"},
                collect_records=True,
            )
            self.assertEqual(r1["action"], "full")
            self.assertEqual(r1["file"], "default/vlc.log")
            self.assertEqual(r1["novel"], 2)
            self.assertEqual(r1["legacy_ts_count"], 1)
            self.assertEqual(r1["utc_ts_count"], 1)
            self.assertEqual(r1["novel_records"][0]["tz_assumed"], "Asia/Makassar")
            self.assertEqual(r1["novel_records"][1]["key"], " ")

            shard_p = cas_dir / "packs" / "2023" / "2023-04_p001.jsonl.gz"
            self.assertTrue(shard_p.is_file())
            size_after = shard_p.stat().st_size

            reloaded = vlc.Tier1Store(cas_dir, clock_fn=self._clock)
            r2 = reloaded.ingestFile(log_p)
            self.assertEqual(r2["action"], "skip")
            self.assertEqual(r2["novel"], 0)
            self.assertEqual(shard_p.stat().st_size, size_after)

            r3 = reloaded.ingestFile(log_p, force_rescan=True)
            self.assertEqual(r3["novel"], 0)
            self.assertEqual(r3["deduplicated"], 2)

    def test_ingestFile_symlink(self) -> None:
        """Follow symlinked raw/vlc directory and vlc.log cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ext_dir = root / "external_vlc"
            ext_dir.mkdir(parents=True)
            (ext_dir / "vlc.log").write_text(
                self._line(
                    "20230402.140000Z",
                    12,
                    "started watching file:///v/a.mp4 with duration 300",
                ),
                encoding="utf-8",
            )
            vlc_link = root / "raw" / "vlc"
            vlc_link.parent.mkdir(parents=True)
            vlc_link.symlink_to(ext_dir)

            store = vlc.Tier1Store(root / "cas", clock_fn=self._clock)
            res = store.ingestSources([vlc_link], collect_records=True)
            self.assertEqual(res["files_discovered"], 1)
            self.assertEqual(res["novel"], 1)
            self.assertEqual(res["novel_records"][0]["host"], "default")
            self.assertIn("default/vlc.log", store.loadWatermarks())

    def test_ingestFile_append(self) -> None:
        """Resume appended vlc.log from byte_offset without re-reading prefix."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            log_p = root / "raw" / "vlc" / "vlc.log"
            log_p.parent.mkdir(parents=True)
            log_p.write_text(
                self._line("20230402.140000Z", 20, "simple p play"),
                encoding="utf-8",
            )
            store = vlc.Tier1Store(root / "cas", clock_fn=self._clock)
            r1 = store.ingestFile(log_p)
            self.assertEqual(r1["novel"], 1)

            with log_p.open("a", encoding="utf-8") as fh:
                fh.write(self._line("20230402.140100Z", 20, "special jump -15"))

            r2 = store.ingestFile(log_p, collect_records=True)
            self.assertEqual(r2["action"], "resume")
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["novel_records"][0]["jump_delta_sec"], -15)
            self.assertEqual(store.stats()["record_count"], 2)

    def test_ingestFile_eof(self) -> None:
        """Hold watermark before an incomplete trailing line lacking newline."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            log_p = root / "raw" / "vlc" / "vlc.log"
            log_p.parent.mkdir(parents=True)
            l1 = self._line("20230402.140000Z", 30, "simple p play")
            partial = "20230402.140100Z pid=30 simple  "
            log_p.write_text(l1 + partial, encoding="utf-8")

            store = vlc.Tier1Store(root / "cas", clock_fn=self._clock)
            r1 = store.ingestFile(log_p)
            self.assertEqual(r1["novel"], 1)
            wm1 = store.loadWatermarks()["default/vlc.log"]
            self.assertEqual(wm1["byte_offset"], len(l1.encode("utf-8")))

            with log_p.open("a", encoding="utf-8") as fh:
                fh.write(" pause\n")

            r2 = store.ingestFile(log_p, collect_records=True)
            self.assertEqual(r2["action"], "resume")
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["novel_records"][0]["vlc_cmd"], "pause")
            wm2 = store.loadWatermarks()["default/vlc.log"]
            self.assertEqual(wm2["byte_offset"], log_p.stat().st_size)

    def test_ingestFile_rotate(self) -> None:
        """Detect rotated prefix, rescan full file, and deduplicate overlap."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            log_p = root / "raw" / "vlc" / "vlc.log"
            log_p.parent.mkdir(parents=True)
            l1 = self._line("20230402.140000Z", 40, "simple p play")
            l2 = self._line("20230402.140100Z", 40, "simple   pause")
            l3 = self._line("20230402.140200Z", 40, "simple q quit")
            log_p.write_text(l1 + l2, encoding="utf-8")

            store = vlc.Tier1Store(root / "cas", clock_fn=self._clock)
            store.ingestFile(log_p)

            log_p.write_text(l2 + l3, encoding="utf-8")
            r2 = store.ingestFile(log_p)
            self.assertTrue(r2["rotated"])
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["deduplicated"], 1)
            self.assertEqual(store.stats()["record_count"], 3)

    def test_ingestFile_dryrun(self) -> None:
        """Count novel records on dry_run without writing shards or watermarks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            log_p = root / "raw" / "vlc" / "vlc.log"
            log_p.parent.mkdir(parents=True)
            log_p.write_text(
                self._line("20230402.140000Z", 50, "special INFO"),
                encoding="utf-8",
            )
            store = vlc.Tier1Store(root / "cas", clock_fn=self._clock)
            res = store.ingestFile(log_p, dry_run=True)
            self.assertEqual(res["novel"], 1)
            self.assertFalse(store.watermarksPath().is_file())
            self.assertEqual(store.stats()["record_count"], 0)

    def test_ingestSources(self) -> None:
        """Ingest plain + gzipped logs with ProgressReporter and host override."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src_dir = root / "raw" / "vlc"
            src_dir.mkdir(parents=True)
            (src_dir / "vlc.log").write_text(
                self._line("20230402.140000Z", 60, "simple q quit"),
                encoding="utf-8",
            )
            with gzip.open(src_dir / "vlc.log.gz", "wt", encoding="utf-8") as gfh:
                gfh.write(self._line("20230401.200000", 60, "special NOTE"))

            lines: list[str] = []
            rep = takeout.ProgressReporter(
                sink_fn=lines.append, every_entries=1, stage="vlc"
            )
            store = vlc.Tier1Store(root / "cas", clock_fn=self._clock)
            res = store.ingestSources(
                [src_dir],
                host="peridot",
                legacy_tz="America/Edmonton",
                collect_records=True,
                progress=rep,
            )
            self.assertEqual(res["files_discovered"], 2)
            self.assertEqual(res["novel"], 2)
            self.assertEqual(res["tz_assumed"], "America/Edmonton")
            self.assertTrue(any("peridot/vlc.log" in ln for ln in lines), lines)
            self.assertEqual(
                sorted(store.loadWatermarks().keys()),
                ["peridot/vlc.log", "peridot/vlc.log.gz"],
            )

    def test_stats(self) -> None:
        """Filter Tier-1 record and tracked-source counts by host scope."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "hosts" / "peridot").mkdir(parents=True)
            (root / "hosts" / "spark1").mkdir(parents=True)
            (root / "hosts" / "peridot" / "vlc.log").write_text(
                self._line("20230402.140000Z", 70, "simple p play")
                + self._line("20230402.140100Z", 70, "simple q quit"),
                encoding="utf-8",
            )
            (root / "hosts" / "spark1" / "vlc.log").write_text(
                self._line("20230402.140200Z", 71, "special INFO"),
                encoding="utf-8",
            )
            store = vlc.Tier1Store(root / "cas", clock_fn=self._clock)
            store.ingestSources([root / "hosts"])
            self.assertEqual(store.stats()["record_count"], 3)
            st_p = store.stats(host="peridot")
            self.assertEqual(st_p["record_count"], 2)
            self.assertEqual(st_p["tracked_sources"], 1)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps Tier1Store cleanly."""
        importlib.import_module("mxy.qs.streams.vlc.Tier1Store")
        self.assertTrue(isinstance(vlc.Tier1Store, type))


if __name__ == "__main__":
    unittest.main()
