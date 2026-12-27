#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.vlc.VlcLogReader."""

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

from mxy.qs.streams import vlc  # noqa: E402  # VlcLogReader


class TestVlcLogReader(unittest.TestCase):
    """Verify vlc.log envelope, dual timestamps, 5 templates, and EOF safety."""

    def test_parseTs_utc(self) -> None:
        """Parse post-cutoff trailing-Z timestamps as explicit UTC."""
        res = vlc.VlcLogReader.parseTs("20230402.140000Z")
        self.assertEqual(res["timestamp_utc"], "2023-04-02T14:00:00Z")
        self.assertEqual(res["date_ymd"], "2023-04-02")
        self.assertEqual(res["local_ts"], "20230402.140000Z")
        self.assertEqual(res["tz_assumed"], "UTC")
        self.assertTrue(res["is_utc_explicit"])

    def test_parseTs_legacy(self) -> None:
        """Convert pre-cutoff non-Z timestamps via default Asia/Makassar (+8)."""
        res = vlc.VlcLogReader.parseTs("20230402.215959")
        self.assertEqual(res["timestamp_utc"], "2023-04-02T13:59:59Z")
        self.assertEqual(res["date_ymd"], "2023-04-02")
        self.assertEqual(res["local_ts"], "20230402.215959")
        self.assertEqual(res["tz_assumed"], "Asia/Makassar")
        self.assertFalse(res["is_utc_explicit"])

        custom = vlc.VlcLogReader.parseTs(
            "20230315.120000", legacy_tz="America/Edmonton"
        )
        self.assertEqual(custom["timestamp_utc"], "2023-03-15T18:00:00Z")
        self.assertEqual(custom["tz_assumed"], "America/Edmonton")

    def test_parseTs_override(self) -> None:
        """Apply optional YYYY-MM-DD timezone override on non-Z timestamps."""
        res = vlc.VlcLogReader.parseTs(
            "20230320.090000",
            legacy_tz="Asia/Makassar",
            tz_overrides={"2023-03-20": "America/New_York"},
        )
        self.assertEqual(res["timestamp_utc"], "2023-03-20T13:00:00Z")
        self.assertEqual(res["tz_assumed"], "America/New_York")

    def test_parseTs_invalid(self) -> None:
        """Return zeroed sentinel for bad timestamps and raise on bad tz."""
        for bad in ("", "2023-04-02T14:00:00Z", "20230230.120000", "abc"):
            res = vlc.VlcLogReader.parseTs(bad)
            self.assertEqual(res["timestamp_epoch_ms"], 0)
            self.assertEqual(res["timestamp_utc"], "")
        with self.assertRaises(ValueError):
            vlc.VlcLogReader.parseTs("20230401.120000", legacy_tz="Mars/Base")

    def test_decodeMedia(self) -> None:
        """Decode file:/// percent-encoding while preserving verbatim url."""
        f_res = vlc.VlcLogReader.decodeMedia(
            "file:///Users/alice/Movies/The%20Unit/S01E01%20%5BHD%5D.mp4"
        )
        self.assertEqual(
            f_res["media_url"],
            "file:///Users/alice/Movies/The%20Unit/S01E01%20%5BHD%5D.mp4",
        )
        self.assertEqual(
            f_res["media_path"],
            "/Users/alice/Movies/The Unit/S01E01 [HD].mp4",
        )
        self.assertEqual(f_res["media_dir"], "/Users/alice/Movies/The Unit")
        self.assertEqual(f_res["media_name"], "S01E01 [HD].mp4")
        self.assertFalse(f_res["is_unknown_media"])

        unk = vlc.VlcLogReader.decodeMedia("?")
        self.assertEqual(unk["media_url"], "?")
        self.assertEqual(unk["media_path"], "")
        self.assertEqual(unk["media_dir"], "")
        self.assertTrue(unk["is_unknown_media"])

        web = vlc.VlcLogReader.decodeMedia("https://cdn.example.com/v/clip.mp4")
        self.assertEqual(web["media_dir"], "https://cdn.example.com/v")
        self.assertEqual(web["media_name"], "clip.mp4")

    def test_parseAction_command(self) -> None:
        """Extract --rate flag and initial source paths from COMMAND lines."""
        c1 = vlc.VlcLogReader.parseAction(
            "COMMAND: --rate 1.5 --fullscreen '/media/Show 01.mkv'"
        )
        self.assertEqual(c1["action_kind"], "command")
        self.assertEqual(c1["rate"], 1.5)
        self.assertEqual(c1["initial_sources"], ["/media/Show 01.mkv"])

        c2 = vlc.VlcLogReader.parseAction(
            "COMMAND: --rate=2.0 /media/a.mp4 /media/b.mp4"
        )
        self.assertEqual(c2["rate"], 2.0)
        self.assertEqual(c2["initial_sources"], ["/media/a.mp4", "/media/b.mp4"])

    def test_parseAction_start(self) -> None:
        """Parse started watching lines including ? url and -1 duration."""
        s1 = vlc.VlcLogReader.parseAction(
            "started watching file:///srv/vid/ep%201.mkv with duration 2745"
        )
        self.assertEqual(s1["action_kind"], "start")
        self.assertEqual(s1["duration_sec"], 2745)
        self.assertEqual(s1["media_path"], "/srv/vid/ep 1.mkv")
        self.assertEqual(s1["media_dir"], "/srv/vid")

        s2 = vlc.VlcLogReader.parseAction("started watching ? with duration -1")
        self.assertEqual(s2["action_kind"], "start")
        self.assertEqual(s2["duration_sec"], -1)
        self.assertTrue(s2["is_unknown_media"])

    def test_parseAction_jump(self) -> None:
        """Parse percentage jump lines with signed jump_delta_sec."""
        fwd = vlc.VlcLogReader.parseAction("jump from 120s to 450s")
        self.assertEqual(fwd["action_kind"], "percent_jump")
        self.assertEqual(fwd["from_sec"], 120)
        self.assertEqual(fwd["to_sec"], 450)
        self.assertEqual(fwd["jump_delta_sec"], 330)

        rev = vlc.VlcLogReader.parseAction("jump from 300s to 60s")
        self.assertEqual(rev["jump_delta_sec"], -240)

    def test_parseAction_simple(self) -> None:
        """Match spacebar 'simple   pause' and single-char simple commands."""
        sp = vlc.VlcLogReader.parseAction("simple   pause")
        self.assertEqual(sp["action_kind"], "simple")
        self.assertEqual(sp["key"], " ")
        self.assertEqual(sp["vlc_cmd"], "pause")
        self.assertEqual(sp["vlc_cmd_name"], "pause")

        zm = vlc.VlcLogReader.parseAction("simple [ zoom 0.5")
        self.assertEqual(zm["key"], "[")
        self.assertEqual(zm["vlc_cmd"], "zoom 0.5")
        self.assertEqual(zm["vlc_cmd_name"], "zoom")
        self.assertEqual(zm["vlc_cmd_arg"], "0.5")

        cr = vlc.VlcLogReader.parseAction("simple c crop 4:3")
        self.assertEqual(cr["key"], "c")
        self.assertEqual(cr["vlc_cmd_name"], "crop")
        self.assertEqual(cr["vlc_cmd_arg"], "4:3")

        qt = vlc.VlcLogReader.parseAction("simple q quit")
        self.assertEqual(qt["key"], "q")
        self.assertEqual(qt["vlc_cmd_name"], "quit")

    def test_parseAction_special(self) -> None:
        """Parse special relative jumps and named wrapper commands."""
        for raw, delta in (
            ("special jump -3", -3),
            ("special jump -15", -15),
            ("special jump 3", 3),
            ("special jump 15", 15),
        ):
            res = vlc.VlcLogReader.parseAction(raw)
            self.assertEqual(res["action_kind"], "special")
            self.assertEqual(res["special_name"], "jump")
            self.assertEqual(res["jump_delta_sec"], delta)

        for cmd in (
            "INFO",
            "NOTE",
            "SHOW_NOTES",
            "NEXT_SCENE",
            "PREV_SCENE",
            "NEXT_NOTE",
            "PREV_NOTE",
            "EDIT",
            "DOWNLOAD",
            "RATING",
            "URL",
            "SYMLINK",
            "ADD_TAG",
        ):
            res = vlc.VlcLogReader.parseAction(f"special {cmd}")
            self.assertEqual(res["action_kind"], "special")
            self.assertEqual(res["special_name"], cmd)

    def test_parseLine(self) -> None:
        """Assemble canonical Tier-1 record preserving raw spacebar action."""
        rec = vlc.VlcLogReader.parseLine(
            "20230402.140100Z pid=4212 simple   pause\n",
            source_file="vlc.log",
            line_number=10,
        )
        assert rec is not None
        self.assertEqual(rec["pid"], 4212)
        self.assertEqual(rec["host"], "default")
        self.assertEqual(rec["key"], " ")
        self.assertEqual(rec["vlc_cmd"], "pause")
        self.assertEqual(rec["raw_action"], "simple   pause")
        self.assertEqual(rec["tz_assumed"], "UTC")
        self.assertTrue(rec["event_id"].startswith("vlc:"))
        self.assertIsNone(vlc.VlcLogReader.parseLine("malformed line"))

    def test_iterText(self) -> None:
        """Assign distinct SHAs for duplicate same-second lines and count tz."""
        blob = (
            "20230402.215900 pid=100 COMMAND: /vid/a.mp4\n"
            "20230402.140000Z pid=100 simple   pause\n"
            "20230402.140000Z pid=100 simple   pause\n"
            "bad junk line\n"
        )
        stats: dict = {}
        recs = list(vlc.VlcLogReader.iterText(blob, stats_out=stats))
        self.assertEqual(len(recs), 3)
        self.assertNotEqual(recs[1]["content_sha256"], recs[2]["content_sha256"])
        self.assertEqual(stats["legacy_ts_count"], 1)
        self.assertEqual(stats["utc_ts_count"], 2)
        self.assertEqual(stats["skipped_lines"], 1)

    def test_iterFile(self) -> None:
        """Stream from start_offset cleanly across incremental appends."""
        with tempfile.TemporaryDirectory() as tmp:
            log_p = Path(tmp).resolve() / "vlc.log"
            l1 = "20230402.140000Z pid=99 started watching file:///v/a.mp4 with duration 600\n"
            l2 = "20230402.140100Z pid=99 simple   pause\n"
            log_p.write_text(l1, encoding="utf-8")

            st1: dict = {}
            r1 = list(vlc.VlcLogReader.iterFile(log_p, stats_out=st1))
            self.assertEqual(len(r1), 1)
            self.assertEqual(st1["end_offset"], len(l1.encode("utf-8")))

            with log_p.open("a", encoding="utf-8") as fh:
                fh.write(l2)
            st2: dict = {}
            r2 = list(
                vlc.VlcLogReader.iterFile(
                    log_p,
                    start_offset=st1["end_offset"],
                    start_line=st1["last_line"] + 1,
                    stats_out=st2,
                )
            )
            self.assertEqual(len(r2), 1)
            self.assertEqual(r2[0]["vlc_cmd"], "pause")
            self.assertEqual(r2[0]["line_number"], 2)

    def test_iterFile_eof(self) -> None:
        """Stop before an incomplete trailing line lacking a newline."""
        with tempfile.TemporaryDirectory() as tmp:
            log_p = Path(tmp).resolve() / "vlc.log"
            l1 = "20230402.140000Z pid=77 simple p play\n"
            partial = "20230402.140010Z pid=77 simple  "
            log_p.write_text(l1 + partial, encoding="utf-8")

            st: dict = {}
            recs = list(vlc.VlcLogReader.iterFile(log_p, stats_out=st))
            self.assertEqual(len(recs), 1)
            self.assertEqual(st["end_offset"], len(l1.encode("utf-8")))
            self.assertEqual(st["last_line"], 1)

    def test_iterFile_gzip(self) -> None:
        """Read gzipped vlc.log.gz archives transparently."""
        with tempfile.TemporaryDirectory() as tmp:
            gz_p = Path(tmp).resolve() / "vlc.log.gz"
            with gzip.open(gz_p, "wt", encoding="utf-8") as gfh:
                gfh.write("20230402.140000Z pid=55 special INFO\n")
            st: dict = {}
            recs = list(vlc.VlcLogReader.iterFile(gz_p, stats_out=st))
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0]["special_name"], "INFO")
            self.assertEqual(st["end_offset"], gz_p.stat().st_size)

    def test_inferHost(self) -> None:
        """Infer default host for raw/vlc/vlc.log and honor explicit host."""
        self.assertEqual(
            vlc.VlcLogReader.inferHost("/ws/qs/data/raw/vlc/vlc.log"),
            "default",
        )
        self.assertEqual(
            vlc.VlcLogReader.inferHost("/ws/raw/host/peridot/vlc/vlc.log"),
            "peridot",
        )
        self.assertEqual(
            vlc.VlcLogReader.inferHost("/tmp/vlc.log", default_host="spark1"),
            "spark1",
        )

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps VlcLogReader cleanly."""
        importlib.import_module("mxy.qs.streams.vlc.VlcLogReader")
        self.assertTrue(isinstance(vlc.VlcLogReader, type))


if __name__ == "__main__":
    unittest.main()
