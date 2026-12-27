#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.bash.HistoryParser."""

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

from mxy.qs.streams import bash  # noqa: E402  # HistoryParser


class TestHistoryParser(unittest.TestCase):
    """Verify metaqs.sh headers, 0x0c commands, multiline stitching, and EOF safety."""

    def test_parseTimestamp(self) -> None:
        """Parse 15-char, 22-char, and trailing-Z MetaQS timestamps."""
        p = bash.HistoryParser
        r15 = p.parseTimestamp("20250715-120000", tz="America/New_York")
        self.assertEqual(r15["timestamp_utc"], "2025-07-15T16:00:00Z")
        self.assertEqual(r15["local_ts"], "20250715-120000")
        self.assertEqual(r15["tz_assumed"], "America/New_York")

        r22 = p.parseTimestamp("20250115-120000.250000", tz="America/New_York")
        self.assertEqual(r22["timestamp_utc"], "2025-01-15T17:00:00.250000Z")

        rz = p.parseTimestamp("20261219-132000Z", tz="America/Edmonton")
        self.assertEqual(rz["timestamp_utc"], "2026-12-19T13:20:00Z")
        self.assertEqual(rz["tz_assumed"], "UTC")

        r_bad = p.parseTimestamp("invalid")
        self.assertEqual(r_bad["timestamp_epoch_ms"], 0)

    def test_inferMeta(self) -> None:
        """Infer host and exact-case shell from <host>/bash/<shell>.log."""
        m1 = bash.HistoryParser.inferMeta("/raw/host/peridot/bash/Carolyn.log")
        self.assertEqual(m1["host"], "peridot")
        self.assertEqual(m1["shell"], "Carolyn")

        m2 = bash.HistoryParser.inferMeta("/raw/host/wmh-macbookpro2/bash/Shell-1.log.gz")
        self.assertEqual(m2["host"], "wmh-macbookpro2")
        self.assertEqual(m2["shell"], "Shell-1")

    def test_parseSessionHeader(self) -> None:
        """Parse metaqs.sh session startup headers including spaces in PWD."""
        hdr = bash.HistoryParser.parseSessionHeader(
            "# HOST: peridot USER: wmh PID: 48123 SHELL: Carolyn "
            "DATE: 20261219-100000 PWD: /Users/alice/My Projects/qs\n"
        )
        assert hdr is not None
        self.assertEqual(hdr["host"], "peridot")
        self.assertEqual(hdr["user"], "wmh")
        self.assertEqual(hdr["session_pid"], 48123)
        self.assertEqual(hdr["shell"], "Carolyn")
        self.assertEqual(hdr["initial_pwd"], "/Users/alice/My Projects/qs")
        self.assertIsNone(bash.HistoryParser.parseSessionHeader("# ===== banner ====="))

    def test_parseMetaCommand(self) -> None:
        """Parse 4-field 0x0c Bash command lines and reject malformed lines."""
        rec = bash.HistoryParser.parseMetaCommand(
            "20261219-100500.123456\x0cB\x0c2\x0cgit status -sb\r\n"
        )
        assert rec is not None
        self.assertEqual(rec["timestamp_raw"], "20261219-100500.123456")
        self.assertEqual(rec["exit_code"], 2)
        self.assertEqual(rec["command"], "git status -sb")
        self.assertIsNone(bash.HistoryParser.parseMetaCommand("20261219-100500\x0cE\x0cbuf\x0c?"))
        self.assertIsNone(bash.HistoryParser.parseMetaCommand("plain text"))

    def test_buildRecord(self) -> None:
        """Run SecretRedactor before hashing and attach MetaQS session fields."""
        raw_secret = "sk-proj-" + ("AbCd1234EfGh5678" * 2)
        r1 = bash.HistoryParser.buildRecord(
            command=f"OPENAI_API_KEY={raw_secret} python3 run.py",
            timestamp_raw="20261219-100000",
            shell="Carolyn",
            host="peridot",
            exit_code=0,
            session_pid=48123,
            initial_pwd="/Users/alice/projects/qs",
            user="wmh",
            tz="America/Edmonton",
        )
        r2 = bash.HistoryParser.buildRecord(
            command="OPENAI_API_KEY=[REDACTED:api_key] python3 run.py",
            timestamp_raw="20261219-100000",
            shell="Carolyn",
            host="peridot",
            exit_code=0,
            session_pid=48123,
            initial_pwd="/Users/alice/projects/qs",
            user="wmh",
            tz="America/Edmonton",
        )
        self.assertFalse(raw_secret in r1["command"], r1["command"])
        self.assertGreater(r1["redacted_count"], 0)
        self.assertEqual(r1["content_sha256"], r2["content_sha256"])
        self.assertEqual(r1["event_id"], r2["event_id"])
        self.assertEqual(r1["primary_verb"], "python3")
        self.assertEqual(r1["shell"], "Carolyn")
        self.assertEqual(r1["session_pid"], 48123)
        self.assertEqual(r1["initial_pwd"], "/Users/alice/projects/qs")
        self.assertEqual(r1["local_ts"], "20261219-100000")
        self.assertEqual(r1["tz_assumed"], "America/Edmonton")

    def test_iterText_session(self) -> None:
        """Attach session header metadata across commands and update on new session."""
        sample = (
            "# ====================================\n"
            "# HOST: peridot USER: wmh PID: 1001 SHELL: Carolyn DATE: 20261219-100000 PWD: /Users/alice/projects/qs\n"
            "# ====================================\n"
            "20261219-100005\x0cB\x0c0\x0cgit status\n"
            "20261219-100100.500000\x0cB\x0c1\x0cpytest -q\n"
            "# HOST: peridot USER: wmh PID: 2002 SHELL: Carolyn DATE: 20261219-110000 PWD: /Users/alice/projects/hcip\n"
            "20261219-110005Z\x0cB\x0c0\x0cmake test\n"
        )
        rows = list(bash.HistoryParser.iterText(sample, tz="America/Edmonton"))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["session_pid"], 1001)
        self.assertEqual(rows[0]["initial_pwd"], "/Users/alice/projects/qs")
        self.assertEqual(rows[0]["shell"], "Carolyn")
        self.assertEqual(rows[1]["exit_code"], 1)
        self.assertEqual(rows[1]["session_pid"], 1001)
        self.assertEqual(rows[2]["session_pid"], 2002)
        self.assertEqual(rows[2]["initial_pwd"], "/Users/alice/projects/hcip")
        self.assertEqual(rows[2]["tz_assumed"], "UTC")

    def test_iterText_multiline(self) -> None:
        """Stitch multi-line commands until next 0x0c record or # banner line."""
        sample = (
            "# HOST: peridot USER: wmh PID: 55 SHELL: Todd DATE: 20261219-100000 PWD: /tmp\n"
            "20261219-100005\x0cB\x0c0\x0cfor i in 1 2; do\n"
            "  echo $i\n"
            "done\n"
            "# banner comment terminates prior command\n"
            "20261219-100020\x0cB\x0c0\x0cgit diff --stat\n"
        )
        rows = list(bash.HistoryParser.iterText(sample))
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[0]["is_multiline"])
        self.assertEqual(rows[0]["command"], "for i in 1 2; do\n  echo $i\ndone")
        self.assertEqual(rows[1]["command"], "git diff --stat")

    def test_iterFile_offset(self) -> None:
        """Resume mid-file with initial_session and read .log.gz cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            bash_dir = Path(tmp).resolve() / "peridot" / "bash"
            bash_dir.mkdir(parents=True)
            fp = bash_dir / "Carolyn.log"
            part1 = (
                "# HOST: peridot USER: wmh PID: 777 SHELL: Carolyn DATE: 20261219-100000 PWD: /src/qs\n"
                "20261219-100005\x0cB\x0c0\x0cecho first\n"
            )
            part2 = "20261219-100010\x0cB\x0c0\x0cecho second\n"
            fp.write_text(part1, encoding="utf-8")

            st1: dict = {}
            r1 = list(bash.HistoryParser.iterFile(fp, stats_out=st1))
            self.assertEqual(len(r1), 1)
            self.assertEqual(r1[0]["source_file"], "peridot/bash/Carolyn.log")
            self.assertEqual(st1["end_offset"], len(part1.encode("utf-8")))
            self.assertEqual(st1["session_meta"]["session_pid"], 777)

            with fp.open("a", encoding="utf-8") as fh:
                fh.write(part2)
            st2: dict = {}
            r2 = list(
                bash.HistoryParser.iterFile(
                    fp,
                    start_offset=st1["end_offset"],
                    start_line=st1["end_line"] + 1,
                    initial_session=st1["session_meta"],
                    stats_out=st2,
                )
            )
            self.assertEqual(len(r2), 1)
            self.assertEqual(r2[0]["command"], "echo second")
            self.assertEqual(r2[0]["session_pid"], 777)
            self.assertEqual(r2[0]["initial_pwd"], "/src/qs")

            gz_p = bash_dir / "Default.log.gz"
            with gzip.open(gz_p, "wt", encoding="utf-8") as gfh:
                gfh.write(part1 + part2)
            self.assertEqual(len(list(bash.HistoryParser.iterFile(gz_p))), 2)

    def test_iterFile_eof(self) -> None:
        """Hold end_offset before unterminated trailing EOF records until flushed."""
        with tempfile.TemporaryDirectory() as tmp:
            bash_dir = Path(tmp).resolve() / "peridot" / "bash"
            bash_dir.mkdir(parents=True)
            fp = bash_dir / "Shell-1.log"
            l1 = "20261219-100005\x0cB\x0c0\x0cecho ok\n"
            partial = "20261219-100010\x0cB\x0c0\x0cfor x in 1 2; do\necho $x"
            fp.write_text(l1 + partial, encoding="utf-8")

            st1: dict = {}
            r1 = list(bash.HistoryParser.iterFile(fp, stats_out=st1))
            self.assertEqual(len(r1), 1)
            self.assertEqual(r1[0]["command"], "echo ok")
            self.assertEqual(st1["end_offset"], len(l1.encode("utf-8")))
            self.assertTrue(st1["incomplete_tail"])

            with fp.open("a", encoding="utf-8") as fh:
                fh.write("\ndone\n")
            st2: dict = {}
            r2 = list(
                bash.HistoryParser.iterFile(
                    fp,
                    start_offset=st1["end_offset"],
                    start_line=st1["end_line"] + 1,
                    stats_out=st2,
                )
            )
            self.assertEqual(len(r2), 1)
            self.assertEqual(r2[0]["command"], "for x in 1 2; do\necho $x\ndone")
            self.assertFalse(st2["incomplete_tail"])

    def test_discoverFiles(self) -> None:
        """Follow symlinked raw/host/<host>/bash/<shell>.log via HostLayout."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            ext = base / "ext_hosts"
            (ext / "peridot" / "bash").mkdir(parents=True)
            (ext / "peridot" / "bash" / "Carolyn.log").write_text("", encoding="utf-8")
            (ext / "peridot" / "bash" / "notes.txt").write_text("", encoding="utf-8")
            link = base / "host"
            link.symlink_to(ext)
            found = bash.HistoryParser.discoverFiles([link])
            self.assertEqual(
                found, [(ext / "peridot" / "bash" / "Carolyn.log").resolve()]
            )

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps HistoryParser cleanly."""
        importlib.import_module("mxy.qs.streams.bash.HistoryParser")
        self.assertTrue(isinstance(bash.HistoryParser, type))

    def test_parseV2Line(self) -> None:
        """Parse MetaQS v2 JSONL records, scrub cmd/pwd pre-hash, keep dur_ms."""
        raw_secret = "ghp_" + ("AbCdEf0123456789" * 2)
        sample = (
            '{"v":2,"event":"session_start","ts":1797694200.0,"iso":"2026-12-19T08:30:00-0700",'
            '"host":"peridot","shell":"Carolyn","user":"wmh","pid":4242,"rc":0,"dur_ms":0,'
            '"pwd":"/Users/alice/projects/qs"}\n'
            '{"v":2,"event":"cmd","ts":1797694205.25,"iso":"2026-12-19T08:30:05-0700",'
            '"host":"peridot","shell":"Carolyn","user":"wmh","pid":4242,"rc":0,"dur_ms":1450,'
            f'"pwd":"/Users/alice/projects/qs","cmd":"GITHUB_TOKEN={raw_secret} git status",'
            '"inside_emacs":"29.4,comint","ssh":"10.0.0.1 5555 10.0.0.2 22"}\n'
            '{"v":2,"event":"session_end","ts":1797694300.0,"iso":"2026-12-19T08:31:40-0700",'
            '"host":"peridot","shell":"Carolyn","user":"wmh","pid":4242,"rc":0,"dur_ms":0,'
            '"pwd":"/Users/alice/projects/qs"}\n'
        )
        rows = list(bash.HistoryParser.iterText(sample))
        self.assertEqual(len(rows), 1)
        rec = rows[0]
        self.assertEqual(rec["format_kind"], "metaqs_v2")
        self.assertEqual(rec["timestamp_epoch_ms"], 1797694205250)
        self.assertEqual(rec["tz_assumed"], "-0700")
        self.assertEqual(rec["dur_ms"], 1450)
        self.assertEqual(rec["cwd"], "/Users/alice/projects/qs")
        self.assertEqual(rec["inside_emacs"], "29.4,comint")
        self.assertEqual(rec["ssh"], "10.0.0.1 5555 10.0.0.2 22")
        self.assertEqual(rec["session_pid"], 4242)
        self.assertFalse(raw_secret in rec["command"])
        self.assertGreater(rec["redacted_count"], 0)

    def test_iterFile_v2(self) -> None:
        """Stream plain and gzipped v2 monthly JSONL logs with EOF-safe offsets."""
        with tempfile.TemporaryDirectory() as tmp:
            sh_dir = Path(tmp).resolve() / "peridot" / "bash" / "Carolyn"
            sh_dir.mkdir(parents=True)
            m_cur = sh_dir / "2026-12.jsonl"
            line1 = (
                '{"v":2,"event":"cmd","ts":1797694205.0,"iso":"2026-12-19T08:30:05-0700",'
                '"host":"peridot","shell":"Carolyn","user":"wmh","pid":901,"rc":0,'
                '"dur_ms":25,"pwd":"/src/qs","cmd":"pytest -q"}\n'
            )
            partial = '{"v":2,"event":"cmd","ts":1797694210.0'
            m_cur.write_text(line1 + partial, encoding="utf-8")

            st1: dict = {}
            r1 = list(bash.HistoryParser.iterFile(m_cur, stats_out=st1))
            self.assertEqual(len(r1), 1)
            self.assertEqual(r1[0]["source_file"], "peridot/bash/Carolyn/2026-12.jsonl")
            self.assertEqual(st1["end_offset"], len(line1.encode("utf-8")))
            self.assertTrue(st1["incomplete_tail"])

            m_gz = sh_dir / "2026-11.jsonl.gz"
            with gzip.open(m_gz, "wt", encoding="utf-8") as gfh:
                gfh.write(line1)
            r_gz = list(bash.HistoryParser.iterFile(m_gz))
            self.assertEqual(len(r_gz), 1)
            self.assertEqual(r_gz[0]["source_file"], "peridot/bash/Carolyn/2026-11.jsonl.gz")

    def test_flow_collector_schema(self) -> None:
        """Statically verify standalone qs/lib/bash/metaqs.sh collector contract."""
        script = (PROJECT_ROOT / "lib" / "bash" / "metaqs.sh").read_text(encoding="utf-8")
        for needle in (
            "EPOCHREALTIME",
            "%Y-%m-%dT%H:%M:%S%z",
            "HISTCMD",
            "PROMPT_COMMAND",
            "trap '_metaqs_preexec' DEBUG",
            "METAQS_GZIP_PRIOR_MONTHS",
            r'\"dur_ms\":',
            r'\"inside_emacs\":',
            r'\"ssh\":',
            '"session_start"',
            '"session_end"',
        ):
            self.assertTrue(needle in script, f"Missing {needle!r} in metaqs.sh")


if __name__ == "__main__":
    unittest.main()
