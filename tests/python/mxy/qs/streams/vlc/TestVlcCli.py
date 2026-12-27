#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.vlc.VlcCli and qs/bin/qs_vlc.py."""

import contextlib
import importlib
import importlib.util
import io
import json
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
from mxy.qs import streams  # noqa: E402  # BaseStreamCli
from mxy.qs.streams import vlc  # noqa: E402  # VlcCli


class TestVlcCli(unittest.TestCase):
    """Verify VLC CLI flags, <=80-col TextTables, JSON output, and qs_vlc.py."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside a resolved temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _runCmd(paths: qs.Paths, argv: list) -> tuple:
        """Parse and execute standalone VLC CLI argv capturing stdout/stderr."""
        parser = vlc.VlcCli.buildParser()
        args = parser.parse_args(argv)
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            rc = vlc.VlcCli.runCli(paths, args)
        return rc, out_buf.getvalue(), err_buf.getvalue()

    def test_parseTzOverrides(self) -> None:
        """Parse valid YYYY-MM-DD=TZ overrides and reject malformed values."""
        parsed = vlc.VlcCli.parseTzOverrides(
            ["2023-03-20=America/New_York", "2023-04-01=Asia/Makassar"]
        )
        self.assertEqual(
            parsed,
            {"2023-03-20": "America/New_York", "2023-04-01": "Asia/Makassar"},
        )
        with self.assertRaises(ValueError):
            vlc.VlcCli.parseTzOverrides(["2023-03-20"])
        with self.assertRaises(ValueError):
            vlc.VlcCli.parseTzOverrides(["bad-date=UTC"])
        with self.assertRaises(ValueError):
            vlc.VlcCli.parseTzOverrides(["2023-03-20=Mars/Base"])

    def test_formatIngest(self) -> None:
        """Render <=80-col zero-backtick ingest table with Output receipts."""
        self.assertTrue(issubclass(vlc.VlcCli, streams.BaseStreamCli))
        out = vlc.VlcCli.formatIngest(
            {
                "hosts": ["default"],
                "tz_assumed": "Asia/Makassar",
                "dry_run": False,
                "raw": {
                    "files_discovered": 1,
                    "files_scanned": 1,
                    "files_skipped": 0,
                    "resumed_files": 0,
                    "rotated_files": 0,
                    "records_parsed": 8,
                    "novel": 8,
                    "deduplicated": 0,
                    "legacy_ts_count": 2,
                    "utc_ts_count": 6,
                    "tier1_stats": {"shard_count": 1},
                },
                "intermediary": {
                    "hosts": ["default"],
                    "days_updated": 1,
                    "sessions_added": 2,
                    "actions_added": 8,
                    "per_host": {"default": {"index": {"total_dwell_sec": 360.0}}},
                },
                "output_rel_paths": ["qs/data/stream/vlc/default/index.json"],
            }
        )
        self.assertTrue("[VLC-INGEST] host=default" in out, out)
        self.assertTrue("Output: qs/data/stream/vlc/default/index.json" in out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatStats(self) -> None:
        """Render <=80-col zero-backtick VLC stats table."""
        out = vlc.VlcCli.formatStats(
            {
                "hosts": ["default"],
                "tier1": {
                    "record_count": 20,
                    "shard_count": 1,
                    "compressed_bytes": 2048,
                    "tracked_sources": 1,
                },
                "tier2": {
                    "first_day_ymd": "2023-04-01",
                    "last_day_ymd": "2023-04-02",
                    "day_count": 2,
                    "session_count": 4,
                    "action_count": 20,
                    "total_seeks": 6,
                    "capped_count": 1,
                    "total_dwell_sec": 2400.0,
                    "total_unique_sec": 2100.0,
                    "avg_completion": 0.725,
                    "day_formats": {"pbl.gz": 2, "jsonl": 2},
                    "top_media": [{"media": "ep1.mp4", "dwell_sec": 1200.0}],
                    "top_dirs": [{"media_dir": "/movies/unit", "dwell_sec": 1200.0}],
                },
            }
        )
        self.assertTrue("QS VLC Playback Stats (host=default)" in out, out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatSearch(self) -> None:
        """Render empty and populated <=80-col VLC search tables."""
        empty = vlc.VlcCli.formatSearch(
            {"hosts": ["default"], "scanned_days": 1, "matches": []}
        )
        self.assertTrue("0 matches" in empty)
        out = vlc.VlcCli.formatSearch(
            {
                "hosts": ["default"],
                "returned": 2,
                "total_matched": 2,
                "matches": [
                    {
                        "date_ymd": "2023-04-02",
                        "event_kind": "vlc_watch_session",
                        "dwell_sec": 300.0,
                        "duration_sec": 600,
                        "completion_ratio": 0.5,
                        "media_name": "S01E01.mp4",
                    },
                    {
                        "date_ymd": "2023-04-02",
                        "event_kind": "vlc_action",
                        "raw_action": "simple   pause",
                    },
                ],
            }
        )
        self.assertTrue("S01E01.mp4" in out)
        self.assertTrue("simple pause" in out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_runCli(self) -> None:
        """Run ingest, stats, search (--media/--min-dwell/--json), and dry-run."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = Path(tmp).resolve() / "ext_vlc"
            ext.mkdir(parents=True)
            (ext / "vlc.log").write_text(
                "20230402.215500 pid=10 started watching file:///movies/The%20Unit/ep1.mp4 with duration 600\n"
                "20230402.135700Z pid=10 simple   pause\n"
                "20230402.135800Z pid=10 simple   pause\n"
                "20230402.140000Z pid=10 simple q quit\n"
                "20230402.150000Z pid=11 started watching file:///clips/short.mp4 with duration 100\n"
                "20230402.150020Z pid=11 simple q quit\n",
                encoding="utf-8",
            )
            raw_dir = paths.rawDir()
            raw_dir.mkdir(parents=True, exist_ok=True)
            (raw_dir / "vlc").symlink_to(ext)

            rc1, out1, err1 = self._runCmd(
                paths,
                [
                    "ingest",
                    "--legacy-tz",
                    "Asia/Makassar",
                    "--tz-override",
                    "2023-04-02=Asia/Makassar",
                    "--idle-cap",
                    "900",
                ],
            )
            self.assertEqual(rc1, 0)
            self.assertTrue("Output: qs/data/stream/vlc/default/index.json" in out1, out1)
            self.assertTrue("[PROGRESS vlc]" in err1, err1)

            rc2, out2, err2 = self._runCmd(paths, ["stats"])
            self.assertEqual(rc2, 0)
            self.assertEqual(err2, "")
            self.assertTrue("QS VLC Playback Stats" in out2, out2)

            rc3, out3, err3 = self._runCmd(
                paths,
                [
                    "search",
                    "--media",
                    "The Unit",
                    "--min-dwell",
                    "120",
                    "--kind",
                    "session",
                    "--json",
                ],
            )
            self.assertEqual(rc3, 0)
            self.assertEqual(err3, "")
            parsed = json.loads(out3)
            self.assertEqual(parsed["total_matched"], 1)
            self.assertEqual(parsed["matches"][0]["media_dir"], "/movies/The Unit")
            self.assertEqual(parsed["matches"][0]["dwell_sec"], 240.0)

            rc4, out4, err4 = self._runCmd(
                paths, ["ingest", "--dry-run", "--json"]
            )
            self.assertEqual(rc4, 0)
            self.assertEqual(err4, "")
            self.assertTrue(json.loads(out4)["dry_run"])

    def test_flow_bin(self) -> None:
        """Load standalone qs/bin/qs_vlc.py and invoke main() zero-CWD."""
        bin_p = PROJECT_ROOT / "bin" / "qs_vlc.py"
        self.assertTrue(bin_p.is_file())
        spec = importlib.util.spec_from_file_location("qs_vlc_bin", bin_p)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = mod.main(["stats", "--json"], paths=paths)
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["stream"], "vlc")
            self.assertFalse(data["ready"])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps VlcCli cleanly."""
        importlib.import_module("mxy.qs.streams.vlc.VlcCli")
        self.assertTrue(isinstance(vlc.VlcCli, type))


if __name__ == "__main__":
    unittest.main()
