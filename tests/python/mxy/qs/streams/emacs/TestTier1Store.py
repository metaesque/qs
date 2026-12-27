#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.emacs.Tier1Store."""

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
from mxy.qs.streams import emacs  # noqa: E402  # Tier1Store


class TestTier1Store(unittest.TestCase):
    """Verify Emacs per-host Tier-1 pack shards, EOF-safe watermarks, and progress."""

    @staticmethod
    def _clock() -> str:
        """Return deterministic ISO-8601 UTC timestamp for watermark tests."""
        return "2026-12-19T18:00:00Z"

    @staticmethod
    def _row(ts: str, buf: str, target: str) -> str:
        """Format one authentic metaqs.el 0x0c log line with trailing newline."""
        return f"{ts}\x0cE\x0c{buf}\x0c{target}\n"

    def test_ingestFile(self) -> None:
        """Write UTC-Month shard keyed by <host>/emacs.log and skip unchanged repeat."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cas_dir = root / "stream_cas" / "emacs"
            log_p = root / "host" / "peridot" / "emacs.log"
            log_p.parent.mkdir(parents=True)
            log_p.write_text(
                self._row("20261219-100000.000000", "a.py", "/Users/alice/projects/qs/a.py")
                + self._row("20261219-100200.000000", "Carolyn", "%/Users/alice/projects/qs/"),
                encoding="utf-8",
            )
            store = emacs.Tier1Store(cas_dir, clock_fn=self._clock)
            r1 = store.ingestFile(log_p)
            self.assertEqual(r1["action"], "full")
            self.assertEqual(r1["file"], "peridot/emacs.log")
            self.assertEqual(r1["novel"], 2)
            self.assertIn("peridot/emacs.log", store.loadWatermarks())

            shard_p = cas_dir / "packs" / "2026" / "2026-12_p001.jsonl.gz"
            self.assertTrue(shard_p.is_file())
            size_after = shard_p.stat().st_size

            reloaded = emacs.Tier1Store(cas_dir, clock_fn=self._clock)
            r2 = reloaded.ingestFile(log_p)
            self.assertEqual(r2["action"], "skip")
            self.assertEqual(r2["novel"], 0)
            self.assertEqual(shard_p.stat().st_size, size_after)

            r3 = reloaded.ingestFile(log_p, force_rescan=True)
            self.assertEqual(r3["novel"], 0)
            self.assertEqual(r3["deduplicated"], 2)

    def test_ingestFile_append(self) -> None:
        """Resume appended <host>/emacs.log from byte_offset with zero duplicates."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cas_dir = root / "stream_cas" / "emacs"
            log_p = root / "host" / "peridot" / "emacs.log"
            log_p.parent.mkdir(parents=True)
            log_p.write_text(
                self._row("20261219-100000.000000", "a.py", "/src/qs/a.py"),
                encoding="utf-8",
            )
            store = emacs.Tier1Store(cas_dir, clock_fn=self._clock)
            r1 = store.ingestFile(log_p, collect_records=True)
            self.assertEqual(r1["novel"], 1)

            with log_p.open("a", encoding="utf-8") as fh:
                fh.write(self._row("20261219-100300.000000", "b.py", "/src/qs/b.py"))

            reloaded = emacs.Tier1Store(cas_dir, clock_fn=self._clock)
            r2 = reloaded.ingestFile(log_p, collect_records=True)
            self.assertEqual(r2["action"], "resume")
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["novel_records"][0]["buffer"], "b.py")
            self.assertEqual(reloaded.stats()["record_count"], 2)

    def test_ingestFile_eof(self) -> None:
        """Do not advance watermark past incomplete trailing line lacking newline."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cas_dir = root / "cas"
            log_p = root / "host" / "peridot" / "emacs.log"
            log_p.parent.mkdir(parents=True)
            l1 = self._row("20261219-100000.000000", "a.py", "/src/qs/a.py")
            partial = "20261219-100100.000000\x0cE\x0cb.py"
            log_p.write_text(l1 + partial, encoding="utf-8")

            store = emacs.Tier1Store(cas_dir, clock_fn=self._clock)
            r1 = store.ingestFile(log_p)
            self.assertEqual(r1["novel"], 1)
            wm1 = store.loadWatermarks()["peridot/emacs.log"]
            self.assertEqual(wm1["byte_offset"], len(l1.encode("utf-8")))

            with log_p.open("a", encoding="utf-8") as fh:
                fh.write("\x0c/src/qs/b.py\n")

            r2 = store.ingestFile(log_p, collect_records=True)
            self.assertEqual(r2["action"], "resume")
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["novel_records"][0]["buffer"], "b.py")
            wm2 = store.loadWatermarks()["peridot/emacs.log"]
            self.assertEqual(wm2["byte_offset"], log_p.stat().st_size)

    def test_ingestFile_rotate(self) -> None:
        """Trigger full rescan on rotated log and deduplicate overlapping rows."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cas_dir = root / "cas"
            log_p = root / "host" / "spark1" / "emacs.log"
            log_p.parent.mkdir(parents=True)
            l1 = self._row("20261219-100000.000000", "a.py", "/src/qs/a.py")
            l2 = self._row("20261219-100200.000000", "b.py", "/src/qs/b.py")
            l3 = self._row("20261219-100500.000000", "c.py", "/src/qs/c.py")
            log_p.write_text(l1 + l2, encoding="utf-8")

            store = emacs.Tier1Store(cas_dir, clock_fn=self._clock)
            store.ingestFile(log_p)

            log_p.write_text(l2 + l3, encoding="utf-8")
            reloaded = emacs.Tier1Store(cas_dir, clock_fn=self._clock)
            r2 = reloaded.ingestFile(log_p)
            self.assertTrue(r2["rotated"])
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["deduplicated"], 1)
            self.assertEqual(reloaded.stats()["record_count"], 3)

    def test_ingestFile_dryrun(self) -> None:
        """Count scrubbed records on dry_run without writing shards or watermarks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            log_p = root / "host" / "peridot" / "emacs.log"
            log_p.parent.mkdir(parents=True)
            log_p.write_text(
                self._row("20261219-100000.000000", ".env.prod", "/src/qs/.env.prod"),
                encoding="utf-8",
            )
            store = emacs.Tier1Store(root / "cas", clock_fn=self._clock)
            res = store.ingestFile(log_p, dry_run=True)
            self.assertEqual(res["novel"], 1)
            self.assertEqual(res["redacted_entries"], 1)
            self.assertFalse(store.watermarksPath().is_file())
            self.assertEqual(store.stats()["record_count"], 0)

    def test_ingestSources(self) -> None:
        """Traverse symlinked raw/host, scrub secrets, filter host, and emit progress."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ext_host = root / "external_host"
            (ext_host / "peridot").mkdir(parents=True)
            (ext_host / "amethyst2").mkdir(parents=True)
            (ext_host / "peridot" / "emacs.log").write_text(
                self._row("20261219-100000.000000", ".authinfo.gpg", "/home/.authinfo.gpg"),
                encoding="utf-8",
            )
            (ext_host / "amethyst2" / "emacs.log").write_text(
                self._row("20261219-100500.000000", "main.py", "/src/qs/main.py"),
                encoding="utf-8",
            )
            (ext_host / "alias_host").symlink_to(ext_host / "amethyst2")
            host_link = root / "raw" / "host"
            host_link.parent.mkdir(parents=True)
            host_link.symlink_to(ext_host)

            lines: list[str] = []
            rep = takeout.ProgressReporter(sink_fn=lines.append, every_entries=1, stage="emacs")
            store = emacs.Tier1Store(root / "cas", clock_fn=self._clock)
            res = store.ingestSources(
                [host_link], tz="America/New_York", collect_records=True, progress=rep
            )
            self.assertEqual(res["files_discovered"], 2)
            self.assertEqual(res["novel"], 2)
            self.assertEqual(res["redacted_entries"], 1)
            self.assertTrue(any("peridot/emacs.log" in ln for ln in lines), lines)
            self.assertEqual(
                sorted(store.loadWatermarks().keys()),
                ["amethyst2/emacs.log", "peridot/emacs.log"],
            )
            for rec in store.iterRecords():
                self.assertEqual(rec["tz_assumed"], "America/New_York")
                self.assertFalse(".authinfo" in rec["buffer"])

            only_p = store.ingestSources([host_link], host="peridot")
            self.assertEqual(only_p["files_discovered"], 1)
            self.assertEqual(only_p["files_skipped"], 1)

    def test_readBySha(self) -> None:
        """Retrieve stored MetaQS record by SHA-256 with local_ts and cwd."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            log_p = root / "host" / "peridot" / "emacs.log"
            log_p.parent.mkdir(parents=True)
            log_p.write_text(
                self._row("20261219-100000.000000", "Todd", "%/Users/alice/projects/hcip/"),
                encoding="utf-8",
            )
            store = emacs.Tier1Store(root / "cas", clock_fn=self._clock)
            res = store.ingestFile(log_p, collect_records=True)
            sha = res["novel_records"][0]["content_sha256"]
            self.assertTrue(store.hasSha(sha))
            fetched = store.readBySha(sha)
            assert fetched is not None
            self.assertEqual(fetched["target_kind"], "process_dir")
            self.assertEqual(fetched["cwd"], "/Users/alice/projects/hcip/")
            self.assertEqual(fetched["local_ts"], "20261219-100000.000000")
            self.assertIsNone(store.readBySha("0" * 64))

    def test_stats(self) -> None:
        """Filter Tier-1 record and tracked-source counts by host."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            host_dir = root / "host"
            (host_dir / "peridot").mkdir(parents=True)
            (host_dir / "amethyst2").mkdir(parents=True)
            (host_dir / "peridot" / "emacs.log").write_text(
                self._row("20261219-100000.000000", "a.py", "/src/qs/a.py")
                + self._row("20261219-100100.000000", "b.py", "/src/qs/b.py"),
                encoding="utf-8",
            )
            (host_dir / "amethyst2" / "emacs.log").write_text(
                self._row("20261219-100200.000000", "c.py", "/src/qs/c.py"),
                encoding="utf-8",
            )
            store = emacs.Tier1Store(root / "cas", clock_fn=self._clock)
            store.ingestSources([host_dir])
            self.assertEqual(store.stats()["record_count"], 3)
            st_p = store.stats(host="peridot")
            self.assertEqual(st_p["record_count"], 2)
            self.assertEqual(st_p["tracked_sources"], 1)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps Tier1Store cleanly."""
        importlib.import_module("mxy.qs.streams.emacs.Tier1Store")
        self.assertTrue(isinstance(emacs.Tier1Store, type))

    def test_ingestSources_v2(self) -> None:
        """Subclass BaseTier1Store and ingest mixed v1 + v2 monthly JSONL logs."""
        self.assertTrue(issubclass(emacs.Tier1Store, streams.BaseTier1Store))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            host_root = root / "host"
            (host_root / "peridot" / "emacs").mkdir(parents=True)
            (host_root / "peridot" / "emacs.log").write_text(
                self._row("20261218-100000.000000", "a.py", "/src/qs/a.py"),
                encoding="utf-8",
            )
            gz_p = host_root / "peridot" / "emacs" / "2026-11.jsonl.gz"
            with gzip.open(gz_p, "wt", encoding="utf-8") as gfh:
                gfh.write(
                    '{"v":2,"event":"buffer_switch","ts":1794840000.0,"iso":"2026-11-16T08:00:00-0700",'
                    '"host":"peridot","pid":300,"buffer":"plan.org","major_mode":"org-mode",'
                    '"file_path":"/src/hcip/plan.org","edit_ticks":0,"org_heading":"Roadmap"}\n'
                )
            cur_p = host_root / "peridot" / "emacs" / "2026-12.jsonl"
            cur_p.write_text(
                '{"v":2,"event":"buffer_switch","ts":1797694205.0,"iso":"2026-12-19T08:30:05-0700",'
                '"host":"peridot","pid":301,"buffer":"main.py","major_mode":"python-mode",'
                '"file_path":"/src/qs/main.py","edit_ticks":0}\n',
                encoding="utf-8",
            )
            store = emacs.Tier1Store(root / "cas", clock_fn=self._clock)
            r1 = store.ingestSources([host_root], collect_records=True)
            self.assertEqual(r1["files_discovered"], 3)
            self.assertEqual(r1["novel"], 3)
            self.assertEqual(
                sorted(store.loadWatermarks().keys()),
                [
                    "peridot/emacs.log",
                    "peridot/emacs/2026-11.jsonl.gz",
                    "peridot/emacs/2026-12.jsonl",
                ],
            )
            with cur_p.open("a", encoding="utf-8") as fh:
                fh.write(
                    '{"v":2,"event":"focus_out","ts":1797694265.0,"iso":"2026-12-19T08:31:05-0700",'
                    '"host":"peridot","pid":301,"buffer":"main.py","major_mode":"python-mode",'
                    '"file_path":"/src/qs/main.py","edit_ticks":6}\n'
                )
            r2 = store.ingestSources([host_root], collect_records=True)
            self.assertEqual(r2["resumed_files"], 1)
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["novel_records"][0]["event_type"], "focus_out")
            self.assertEqual(r2["novel_records"][0]["edit_ticks"], 6)


if __name__ == "__main__":
    unittest.main()
