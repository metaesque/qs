#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.emacs.EmacsLogReader."""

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

from mxy.qs.streams import emacs  # noqa: E402  # BufferScrubber, EmacsLogReader


class TestEmacsLogReader(unittest.TestCase):
    """Verify MetaQS 0x0c Emacs parsing, target semantics, and EOF-safe cursors."""

    def test_parseTimestamp(self) -> None:
        """Parse 22-char and 15-char MetaQS local and UTC timestamps."""
        r22 = emacs.EmacsLogReader.parseTimestamp(
            "20250115-120000.250000", tz="America/New_York"
        )
        self.assertEqual(r22["timestamp_utc"], "2025-01-15T17:00:00.250000Z")
        self.assertEqual(r22["local_ts"], "20250115-120000.250000")
        self.assertEqual(r22["tz_assumed"], "America/New_York")

        r15 = emacs.EmacsLogReader.parseTimestamp(
            "20250715-120000", tz="America/New_York"
        )
        self.assertEqual(r15["timestamp_utc"], "2025-07-15T16:00:00Z")
        self.assertEqual(r15["date_ymd"], "2025-07-15")

        r_bad = emacs.EmacsLogReader.parseTimestamp("not-a-timestamp")
        self.assertEqual(r_bad["timestamp_epoch_ms"], 0)

    def test_inferMeta(self) -> None:
        """Infer host from <host>/emacs.log and honor explicit override."""
        m1 = emacs.EmacsLogReader.inferMeta("/raw/host/peridot/emacs.log")
        self.assertEqual(m1["host"], "peridot")
        self.assertEqual(m1["session_id"], "default")

        m2 = emacs.EmacsLogReader.inferMeta(
            "/raw/host/peridot/emacs.log", default_host="amethyst2"
        )
        self.assertEqual(m2["host"], "amethyst2")

    def test_parseLine(self) -> None:
        """Parse 4-field 0x0c file record and strip trailing CRLF and stray CR."""
        raw = "20261219-123045.123456\x0cE\x0cmain.py\x0c/Users/alice/projects/qs/main.py\r\r\n"
        parsed = emacs.EmacsLogReader.parseLine(raw)
        assert parsed is not None
        self.assertEqual(parsed["format_kind"], "metaqs")
        self.assertEqual(parsed["event_type"], "buffer_switch")
        self.assertEqual(parsed["buffer"], "main.py")
        self.assertEqual(parsed["target_kind"], "file")
        self.assertEqual(parsed["file_path"], "/Users/alice/projects/qs/main.py")
        self.assertEqual(parsed["cwd"], "")

    def test_parseLine_targets(self) -> None:
        """Decode %cwd as process_dir and ? as non_file targets."""
        p_proc = emacs.EmacsLogReader.parseLine(
            "20261219-123100.000000\x0cE\x0cCarolyn\x0c%/Users/alice/projects/qs/\n"
        )
        assert p_proc is not None
        self.assertEqual(p_proc["target_kind"], "process_dir")
        self.assertEqual(p_proc["cwd"], "/Users/alice/projects/qs/")
        self.assertEqual(p_proc["file_path"], "")

        p_non = emacs.EmacsLogReader.parseLine(
            "20261219-123105\x0cE\x0c*Minibuf-1*\x0c?\n"
        )
        assert p_non is not None
        self.assertEqual(p_non["target_kind"], "non_file")
        self.assertEqual(p_non["file_path"], "")
        self.assertEqual(p_non["cwd"], "")

    def test_parseLine_invalid(self) -> None:
        """Reject wrong tag, missing 0x0c fields, and blank lines."""
        self.assertIsNone(emacs.EmacsLogReader.parseLine("20261219-120000\x0cB\x0c0\x0cls\n"))
        self.assertIsNone(emacs.EmacsLogReader.parseLine("20261219-120000\x0cE\x0conly3\n"))
        self.assertIsNone(emacs.EmacsLogReader.parseLine("   \n"))

    def test_buildRecord(self) -> None:
        """Scrub secrets before hashing and attach host, local_ts, tz_assumed."""
        raw_a = emacs.EmacsLogReader.parseLine(
            "20261219-120000.000000\x0cE\x0c.authinfo.gpg\x0c/Users/alice/.authinfo.gpg\n"
        )
        raw_b = emacs.EmacsLogReader.parseLine(
            "20261219-120000.000000\x0cE\x0c.netrc\x0c/Users/alice/.netrc\n"
        )
        assert raw_a is not None and raw_b is not None
        rec_a = emacs.EmacsLogReader.buildRecord(
            raw_a, host="peridot", tz="America/Edmonton"
        )
        rec_b = emacs.EmacsLogReader.buildRecord(
            raw_b, host="peridot", tz="America/Edmonton"
        )
        assert rec_a is not None and rec_b is not None
        self.assertEqual(rec_a["buffer"], emacs.BufferScrubber.REDACTED_BUFFER)
        self.assertFalse(".authinfo" in rec_a["file_path"])
        self.assertEqual(rec_a["content_sha256"], rec_b["content_sha256"])
        self.assertEqual(rec_a["host"], "peridot")
        self.assertEqual(rec_a["local_ts"], "20261219-120000.000000")
        self.assertEqual(rec_a["tz_assumed"], "America/Edmonton")
        self.assertEqual(rec_a["target_kind"], "file")

    def test_iterFile(self) -> None:
        """Stream <host>/emacs.log with offset resume and gzip support."""
        with tempfile.TemporaryDirectory() as tmp:
            host_dir = Path(tmp).resolve() / "peridot"
            host_dir.mkdir()
            log_p = host_dir / "emacs.log"
            l1 = "20261219-120000.000000\x0cE\x0capp.py\x0c/Users/alice/projects/qs/app.py\n"
            l2 = "20261219-120100.000000\x0cE\x0cCarolyn\x0c%/Users/alice/projects/qs/\n"
            log_p.write_text(l1, encoding="utf-8")

            st1: dict = {}
            r1 = list(emacs.EmacsLogReader.iterFile(log_p, stats_out=st1))
            self.assertEqual(len(r1), 1)
            self.assertEqual(r1[0]["host"], "peridot")
            self.assertEqual(r1[0]["source_file"], "peridot/emacs.log")
            self.assertEqual(st1["end_offset"], len(l1.encode("utf-8")))
            self.assertFalse(st1["incomplete_tail"])

            with log_p.open("a", encoding="utf-8") as fh:
                fh.write(l2)
            st2: dict = {}
            r2 = list(
                emacs.EmacsLogReader.iterFile(
                    log_p,
                    start_offset=st1["end_offset"],
                    start_line=2,
                    stats_out=st2,
                )
            )
            self.assertEqual(len(r2), 1)
            self.assertEqual(r2[0]["target_kind"], "process_dir")
            self.assertEqual(r2[0]["cwd"], "/Users/alice/projects/qs/")
            self.assertEqual(r2[0]["line_number"], 2)

            gz_p = host_dir / "emacs.log.gz"
            with gzip.open(gz_p, "wt", encoding="utf-8") as gfh:
                gfh.write(l1 + l2)
            gz_recs = list(emacs.EmacsLogReader.iterFile(gz_p))
            self.assertEqual(len(gz_recs), 2)

    def test_iterFile_eof(self) -> None:
        """Hold end_offset before an incomplete trailing EOF line until flushed."""
        with tempfile.TemporaryDirectory() as tmp:
            host_dir = Path(tmp).resolve() / "peridot"
            host_dir.mkdir()
            log_p = host_dir / "emacs.log"
            l1 = "20261219-120000.000000\x0cE\x0capp.py\x0c/src/qs/app.py\n"
            partial = "20261219-120100.000000\x0cE\x0cnotes.org"
            log_p.write_text(l1 + partial, encoding="utf-8")

            st1: dict = {}
            r1 = list(emacs.EmacsLogReader.iterFile(log_p, stats_out=st1))
            self.assertEqual(len(r1), 1)
            self.assertEqual(st1["end_offset"], len(l1.encode("utf-8")))
            self.assertEqual(st1["last_line"], 1)
            self.assertTrue(st1["incomplete_tail"])

            with log_p.open("a", encoding="utf-8") as fh:
                fh.write("\x0c/src/qs/notes.org\n")
            st2: dict = {}
            r2 = list(
                emacs.EmacsLogReader.iterFile(
                    log_p,
                    start_offset=st1["end_offset"],
                    start_line=st1["last_line"] + 1,
                    stats_out=st2,
                )
            )
            self.assertEqual(len(r2), 1)
            self.assertEqual(r2[0]["buffer"], "notes.org")
            self.assertEqual(r2[0]["line_number"], 2)
            self.assertFalse(st2["incomplete_tail"])

    def test_discoverFiles(self) -> None:
        """Follow symlinked raw/host/<host>/emacs.log directories via HostLayout."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            ext = base / "ext_hosts"
            (ext / "peridot").mkdir(parents=True)
            (ext / "peridot" / "emacs.log").write_text("", encoding="utf-8")
            link = base / "host"
            link.symlink_to(ext)
            found = emacs.EmacsLogReader.discoverFiles([link])
            self.assertEqual(found, [(ext / "peridot" / "emacs.log").resolve()])

    def test_iterText(self) -> None:
        """Yield MetaQS records from in-memory text while skipping bad lines."""
        blob = (
            "bad line without delimiters\n"
            "20261219-120000.000000\x0cE\x0c*Buffer List*\x0c?\n"
            "20261219-120030\x0cE\x0cTodd\x0c%/Users/alice/projects/hcip/\n"
        )
        recs = list(emacs.EmacsLogReader.iterText(blob, host="peridot"))
        self.assertEqual(len(recs), 2)
        self.assertEqual(recs[0]["target_kind"], "non_file")
        self.assertEqual(recs[1]["target_kind"], "process_dir")
        self.assertEqual(recs[1]["major_mode"], "shell-mode")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps EmacsLogReader cleanly."""
        importlib.import_module("mxy.qs.streams.emacs.EmacsLogReader")
        self.assertTrue(isinstance(emacs.EmacsLogReader, type))

    def test_parseV2Line(self) -> None:
        """Parse MetaQS v2 JSONL focus_out/focus_in, edit_ticks, tramp, and org."""
        self.assertEqual(emacs.EmacsLogReader.normEvent("blur"), "focus_out")
        self.assertEqual(emacs.EmacsLogReader.normEvent("frame_focus"), "focus_in")
        tok = "ghp_" + ("AbCdEf0123456789" * 2)
        sample = (
            '{"v":2,"event":"buffer_switch","ts":1797694205.5,"iso":"2026-12-19T08:30:05-0700",'
            '"host":"peridot","pid":707,"buffer":"tasks.org","major_mode":"org-mode",'
            '"file_path":"/ssh:wmh@spark1:/srv/projects/hcip/tasks.org","cwd":"/ssh:wmh@spark1:/srv/projects/hcip/",'
            '"edit_ticks":12,"prev_buffer":"a.py","prev_edit_ticks":12,'
            '"tramp":{"method":"ssh","user":"wmh","host":"spark1","localname":"/srv/projects/hcip/tasks.org"},'
            f'"org_heading":"Deploy key GITHUB_TOKEN={tok}"}}\n'
            '{"v":2,"event":"focus_out","ts":1797694265.5,"iso":"2026-12-19T08:31:05-0700",'
            '"host":"peridot","pid":707,"buffer":"tasks.org","major_mode":"org-mode",'
            '"file_path":"/ssh:wmh@spark1:/srv/projects/hcip/tasks.org","cwd":"/ssh:wmh@spark1:/srv/projects/hcip/",'
            '"edit_ticks":7}\n'
        )
        recs = list(emacs.EmacsLogReader.iterText(sample))
        self.assertEqual(len(recs), 2)
        r0, r1 = recs[0], recs[1]
        self.assertEqual(r0["format_kind"], "metaqs_v2")
        self.assertEqual(r0["timestamp_epoch_ms"], 1797694205500)
        self.assertEqual(r0["tz_assumed"], "-0700")
        self.assertEqual(r0["edit_ticks"], 12)
        self.assertEqual(r0["prev_edit_ticks"], 12)
        self.assertEqual(r0["tramp_host"], "spark1")
        self.assertEqual(r0["tramp_method"], "ssh")
        self.assertFalse(tok in r0["org_heading"])
        self.assertEqual(r1["event_type"], "focus_out")
        self.assertEqual(r1["edit_ticks"], 7)

    def test_iterFile_v2(self) -> None:
        """Stream plain and gzipped v2 monthly JSONL files with EOF-safe cursors."""
        with tempfile.TemporaryDirectory() as tmp:
            em_dir = Path(tmp).resolve() / "peridot" / "emacs"
            em_dir.mkdir(parents=True)
            cur_p = em_dir / "2026-12.jsonl"
            l1 = (
                '{"v":2,"event":"buffer_switch","ts":1797694205.0,"iso":"2026-12-19T08:30:05-0700",'
                '"host":"peridot","pid":500,"buffer":"app.py","major_mode":"python-mode",'
                '"file_path":"/src/qs/app.py","cwd":"/src/qs/","edit_ticks":3}\n'
            )
            partial = '{"v":2,"event":"focus_out","ts":1797694220.0'
            cur_p.write_text(l1 + partial, encoding="utf-8")

            st1: dict = {}
            r1 = list(emacs.EmacsLogReader.iterFile(cur_p, stats_out=st1))
            self.assertEqual(len(r1), 1)
            self.assertEqual(r1[0]["source_file"], "peridot/emacs/2026-12.jsonl")
            self.assertEqual(st1["end_offset"], len(l1.encode("utf-8")))
            self.assertTrue(st1["incomplete_tail"])

            gz_p = em_dir / "2026-11.jsonl.gz"
            with gzip.open(gz_p, "wt", encoding="utf-8") as gfh:
                gfh.write(l1)
            r_gz = list(emacs.EmacsLogReader.iterFile(gz_p))
            self.assertEqual(len(r_gz), 1)
            self.assertEqual(r_gz[0]["source_file"], "peridot/emacs/2026-11.jsonl.gz")

    def test_flow_collector_schema(self) -> None:
        """Statically verify standalone qs/lib/emacs/metaqs.el collector contract."""
        src = (PROJECT_ROOT / "lib" / "emacs" / "metaqs.el").read_text(encoding="utf-8")
        for needle in (
            "define-minor-mode metaqs-mode",
            "window-selection-change-functions",
            "window-buffer-change-functions",
            "run-with-idle-timer",
            "after-focus-change-function",
            "kill-emacs-hook",
            "buffer-chars-modified-tick",
            "float-time",
            "%Y-%m-%dT%H:%M:%S%z",
            "metaqs-gzip-prior-months",
            '"edit_ticks"',
            '"prev_edit_ticks"',
            '"org_heading"',
            '"tramp"',
            '"focus_out"',
            '"focus_in"',
            '"idle_start"',
            '"idle_end"',
            '"session_end"',
        ):
            self.assertTrue(needle in src, f"Missing {needle!r} in metaqs.el")


if __name__ == "__main__":
    unittest.main()
