#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.bash.Tier1Store."""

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
from mxy.qs.streams import bash  # noqa: E402  # Tier1Store


class TestTier1Store(unittest.TestCase):
    """Verify per-shell Bash Tier-1 shards, session watermarks, and progress."""

    @staticmethod
    def _clock() -> str:
        """Return deterministic ISO-8601 UTC timestamp for watermark tests."""
        return "2026-12-19T18:00:00Z"

    @staticmethod
    def _hdr(host: str, shell: str, pid: int = 4201, pwd: str = "/Users/alice/projects/qs") -> str:
        """Format one authentic metaqs.sh session startup header."""
        return (
            f"# HOST: {host} USER: wmh PID: {pid} SHELL: {shell} "
            f"DATE: 20261219-100000 PWD: {pwd}\n"
        )

    @staticmethod
    def _cmd(ts: str, rc: int, cmd: str) -> str:
        """Format one authentic metaqs.sh 0x0c command line."""
        return f"{ts}\x0cB\x0c{rc}\x0c{cmd}\n"

    def test_ingestFile(self) -> None:
        """Write shard keyed by <host>/bash/<shell>.log and skip unchanged repeat."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cas_dir = root / "stream_cas" / "bash"
            log_p = root / "host" / "peridot" / "bash" / "Carolyn.log"
            log_p.parent.mkdir(parents=True)
            log_p.write_text(
                self._hdr("peridot", "Carolyn")
                + self._cmd("20261219-100005", 0, "git status -sb")
                + self._cmd("20261219-100100.250000", 1, "pytest -q"),
                encoding="utf-8",
            )
            store = bash.Tier1Store(cas_dir, clock_fn=self._clock)
            r1 = store.ingestFile(log_p)
            self.assertEqual(r1["action"], "full")
            self.assertEqual(r1["source_file"], "peridot/bash/Carolyn.log")
            self.assertEqual(r1["novel"], 2)
            wm = store.loadWatermarks()["peridot/bash/Carolyn.log"]
            self.assertEqual(wm["session_meta"]["session_pid"], 4201)

            shard_p = cas_dir / "packs" / "2026" / "2026-12_p001.jsonl.gz"
            self.assertTrue(shard_p.is_file())
            size_after = shard_p.stat().st_size

            reloaded = bash.Tier1Store(cas_dir, clock_fn=self._clock)
            r2 = reloaded.ingestFile(log_p)
            self.assertEqual(r2["action"], "skip")
            self.assertEqual(r2["novel"], 0)
            self.assertEqual(shard_p.stat().st_size, size_after)

            r3 = reloaded.ingestFile(log_p, force_rescan=True)
            self.assertEqual(r3["novel"], 0)
            self.assertEqual(r3["deduplicated"], 2)

    def test_ingestFile_append(self) -> None:
        """Resume appended shell log preserving active session_meta from watermark."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cas_dir = root / "cas"
            log_p = root / "host" / "peridot" / "bash" / "Todd.log"
            log_p.parent.mkdir(parents=True)
            log_p.write_text(
                self._hdr("peridot", "Todd", pid=9001, pwd="/Users/alice/projects/hcip")
                + self._cmd("20261219-100005", 0, "echo one"),
                encoding="utf-8",
            )
            store = bash.Tier1Store(cas_dir, clock_fn=self._clock)
            r1 = store.ingestFile(log_p, collect_records=True)
            self.assertEqual(r1["novel"], 1)

            with log_p.open("a", encoding="utf-8") as fh:
                fh.write(self._cmd("20261219-100015", 0, "echo two"))

            reloaded = bash.Tier1Store(cas_dir, clock_fn=self._clock)
            r2 = reloaded.ingestFile(log_p, collect_records=True)
            self.assertEqual(r2["action"], "resume")
            self.assertEqual(r2["novel"], 1)
            rec2 = r2["novel_records"][0]
            self.assertEqual(rec2["command"], "echo two")
            self.assertEqual(rec2["session_pid"], 9001)
            self.assertEqual(rec2["initial_pwd"], "/Users/alice/projects/hcip")

    def test_ingestFile_eof(self) -> None:
        """Honor EOF-safe end_offset (including 0) until partial record completes."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            log_p = root / "host" / "peridot" / "bash" / "Shell-1.log"
            log_p.parent.mkdir(parents=True)
            log_p.write_text("20261219-100005\x0cB\x0c0\x0cecho partial", encoding="utf-8")

            store = bash.Tier1Store(root / "cas", clock_fn=self._clock)
            r1 = store.ingestFile(log_p)
            self.assertEqual(r1["novel"], 0)
            wm1 = store.loadWatermarks()["peridot/bash/Shell-1.log"]
            self.assertEqual(wm1["byte_offset"], 0)

            with log_p.open("a", encoding="utf-8") as fh:
                fh.write(" done\n")
            r2 = store.ingestFile(log_p, collect_records=True)
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["novel_records"][0]["command"], "echo partial done")
            wm2 = store.loadWatermarks()["peridot/bash/Shell-1.log"]
            self.assertEqual(wm2["byte_offset"], log_p.stat().st_size)

    def test_ingestFile_rotate(self) -> None:
        """Reset cursor on rotated log and deduplicate overlapping commands."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            log_p = root / "host" / "spark1" / "bash" / "Default.log"
            log_p.parent.mkdir(parents=True)
            c1 = self._cmd("20261219-100000", 0, "nvidia-smi")
            c2 = self._cmd("20261219-100100", 0, "python3 train.py")
            c3 = self._cmd("20261219-100200", 0, "python3 eval.py")
            log_p.write_text(c1 + c2, encoding="utf-8")

            store = bash.Tier1Store(root / "cas", clock_fn=self._clock)
            store.ingestFile(log_p)

            log_p.write_text(c2 + c3, encoding="utf-8")
            reloaded = bash.Tier1Store(root / "cas", clock_fn=self._clock)
            r2 = reloaded.ingestFile(log_p)
            self.assertTrue(r2["rotated"])
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["deduplicated"], 1)
            self.assertEqual(reloaded.stats()["record_count"], 3)

    def test_ingestFile_dryrun(self) -> None:
        """Count redacted commands on dry_run without writing shards or watermarks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            log_p = root / "host" / "peridot" / "bash" / "Default.log"
            log_p.parent.mkdir(parents=True)
            log_p.write_text(
                self._cmd("20261219-100000", 0, "export API_KEY=SuperSecret12345"),
                encoding="utf-8",
            )
            store = bash.Tier1Store(root / "cas", clock_fn=self._clock)
            res = store.ingestFile(log_p, dry_run=True)
            self.assertEqual(res["novel"], 1)
            self.assertEqual(res["redacted_commands"], 1)
            self.assertFalse(store.watermarksPath().is_file())
            self.assertEqual(store.stats()["record_count"], 0)

    def test_ingestSources(self) -> None:
        """Follow symlinked raw/host, scrub secrets, filter shell, emit progress."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ext = root / "external_host"
            (ext / "peridot" / "bash").mkdir(parents=True)
            (ext / "amethyst2" / "bash").mkdir(parents=True)
            (ext / "peridot" / "bash" / "Carolyn.log").write_text(
                self._hdr("peridot", "Carolyn")
                + self._cmd(
                    "20261219-100000",
                    0,
                    "curl -H 'Authorization: Bearer secretToken1234567890' https://x.test",
                ),
                encoding="utf-8",
            )
            (ext / "amethyst2" / "bash" / "Default.log").write_text(
                self._hdr("amethyst2", "Default")
                + self._cmd("20261219-100005", 0, "make -C qs test"),
                encoding="utf-8",
            )
            (ext / "alias_host").symlink_to(ext / "amethyst2")
            host_link = root / "raw" / "host"
            host_link.parent.mkdir(parents=True)
            host_link.symlink_to(ext)

            lines: list[str] = []
            rep = takeout.ProgressReporter(sink_fn=lines.append, every_entries=1, stage="bash")
            store = bash.Tier1Store(root / "cas", clock_fn=self._clock)
            res = store.ingestSources(
                [host_link], tz="America/New_York", collect_records=True, progress=rep
            )
            self.assertEqual(res["files_discovered"], 2)
            self.assertEqual(res["novel"], 2)
            self.assertEqual(res["redacted_commands"], 1)
            self.assertTrue(any("peridot/bash/Carolyn.log" in ln for ln in lines), lines)
            self.assertEqual(
                sorted(store.loadWatermarks().keys()),
                ["amethyst2/bash/Default.log", "peridot/bash/Carolyn.log"],
            )
            for rec in store.iterRecords():
                self.assertEqual(rec["tz_assumed"], "America/New_York")
                self.assertFalse("secretToken1234567890" in rec["command"])

            filtered = store.ingestSources([host_link], host="peridot", shell="Carolyn")
            self.assertEqual(filtered["files_discovered"], 1)
            self.assertEqual(filtered["files_skipped"], 1)

    def test_readBySha(self) -> None:
        """Retrieve stored MetaQS record by SHA-256 with session metadata."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            log_p = root / "host" / "peridot" / "bash" / "Carolyn.log"
            log_p.parent.mkdir(parents=True)
            log_p.write_text(
                self._hdr("peridot", "Carolyn", pid=5150, pwd="/Users/alice/projects/qs")
                + self._cmd("20261219-100000", 0, "git log -n 5"),
                encoding="utf-8",
            )
            store = bash.Tier1Store(root / "cas", clock_fn=self._clock)
            res = store.ingestFile(log_p, collect_records=True)
            sha = res["novel_records"][0]["content_sha256"]
            self.assertTrue(store.hasSha(sha))
            fetched = store.readBySha(sha)
            assert fetched is not None
            self.assertEqual(fetched["command"], "git log -n 5")
            self.assertEqual(fetched["session_pid"], 5150)
            self.assertEqual(fetched["initial_pwd"], "/Users/alice/projects/qs")
            self.assertIsNone(store.readBySha("0" * 64))

    def test_stats(self) -> None:
        """Filter Tier-1 record and tracked-source counts by host and shell."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            host_dir = root / "host"
            (host_dir / "peridot" / "bash").mkdir(parents=True)
            (host_dir / "peridot" / "bash" / "Carolyn.log").write_text(
                self._cmd("20261219-100000", 0, "ls -la")
                + self._cmd("20261219-100100", 0, "pwd"),
                encoding="utf-8",
            )
            (host_dir / "peridot" / "bash" / "Todd.log").write_text(
                self._cmd("20261219-100200", 0, "git status"),
                encoding="utf-8",
            )
            store = bash.Tier1Store(root / "cas", clock_fn=self._clock)
            store.ingestSources([host_dir])
            self.assertEqual(store.stats()["record_count"], 3)
            st_c = store.stats(host="peridot", shell="Carolyn")
            self.assertEqual(st_c["record_count"], 2)
            self.assertEqual(st_c["tracked_sources"], 1)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps Tier1Store cleanly."""
        importlib.import_module("mxy.qs.streams.bash.Tier1Store")
        self.assertTrue(isinstance(bash.Tier1Store, type))

    def test_ingestSources_v2(self) -> None:
        """Subclass BaseTier1Store and ingest mixed v1 .log + v2 monthly JSONL."""
        self.assertTrue(issubclass(bash.Tier1Store, streams.BaseTier1Store))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            host_root = root / "host"
            (host_root / "peridot" / "bash" / "Carolyn").mkdir(parents=True)
            (host_root / "peridot" / "bash" / "Carolyn.log").write_text(
                self._cmd("20261218-100000", 0, "git status"), encoding="utf-8"
            )
            gz_p = host_root / "peridot" / "bash" / "Carolyn" / "2026-11.jsonl.gz"
            with gzip.open(gz_p, "wt", encoding="utf-8") as gfh:
                gfh.write(
                    '{"v":2,"event":"cmd","ts":1794840000.0,"iso":"2026-11-16T08:00:00-0700",'
                    '"host":"peridot","shell":"Carolyn","user":"wmh","pid":300,"rc":0,'
                    '"dur_ms":120,"pwd":"/src/qs","cmd":"make test"}\n'
                )
            cur_p = host_root / "peridot" / "bash" / "Carolyn" / "2026-12.jsonl"
            cur_p.write_text(
                '{"v":2,"event":"cmd","ts":1797694205.5,"iso":"2026-12-19T08:30:05-0700",'
                '"host":"peridot","shell":"Carolyn","user":"wmh","pid":301,"rc":0,'
                '"dur_ms":450,"pwd":"/src/qs","cmd":"pytest -q","inside_emacs":"29.4"}\n',
                encoding="utf-8",
            )
            store = bash.Tier1Store(root / "cas", clock_fn=self._clock)
            r1 = store.ingestSources([host_root], collect_records=True)
            self.assertEqual(r1["files_discovered"], 3)
            self.assertEqual(r1["novel"], 3)
            self.assertEqual(
                sorted(store.loadWatermarks().keys()),
                [
                    "peridot/bash/Carolyn.log",
                    "peridot/bash/Carolyn/2026-11.jsonl.gz",
                    "peridot/bash/Carolyn/2026-12.jsonl",
                ],
            )
            with cur_p.open("a", encoding="utf-8") as fh:
                fh.write(
                    '{"v":2,"event":"cmd","ts":1797694210.0,"iso":"2026-12-19T08:30:10-0700",'
                    '"host":"peridot","shell":"Carolyn","user":"wmh","pid":301,"rc":0,'
                    '"dur_ms":80,"pwd":"/src/qs","cmd":"git diff"}\n'
                )
            r2 = store.ingestSources([host_root], collect_records=True)
            self.assertEqual(r2["resumed_files"], 1)
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["novel_records"][0]["dur_ms"], 80)


if __name__ == "__main__":
    unittest.main()
