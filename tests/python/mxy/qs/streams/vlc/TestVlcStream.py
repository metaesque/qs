#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.vlc.VlcStream."""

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

from mxy import qs  # noqa: E402  # Paths, Stream
from mxy.qs import streams, takeout  # noqa: E402  # HostStream, ProgressReporter
from mxy.qs.streams import vlc  # noqa: E402  # VlcStream


class TestVlcStream(unittest.TestCase):
    """Verify VlcStream discovery, Tier-1/Tier-2 pipeline, continuity, search."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside a resolved temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _seedVlcLink(tmp: str, paths: qs.Paths) -> Path:
        """Create symlinked qs/data/raw/vlc pointing to an external dir."""
        ext_vlc = Path(tmp).resolve() / "external_vlc"
        ext_vlc.mkdir(parents=True, exist_ok=True)
        raw_dir = paths.rawDir()
        raw_dir.mkdir(parents=True, exist_ok=True)
        (raw_dir / "vlc").symlink_to(ext_vlc)
        return ext_vlc

    @staticmethod
    def _line(ts: str, pid: int, action: str) -> str:
        """Format one vlc.log line with trailing newline."""
        return f"{ts} pid={pid} {action}\n"

    def test_defaultSources(self) -> None:
        """Default to qs/data/raw/vlc without mkdir and honor ENV_LOG_DIR."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            s_def = vlc.VlcStream(paths=paths, environ={})
            self.assertIsInstance(s_def, streams.HostStream)
            self.assertIsInstance(s_def, qs.Stream)
            self.assertEqual(s_def.SCOPE_KIND, qs.Stream.SCOPE_HOST)
            self.assertEqual(s_def.defaultSources(), [paths.rawDir("vlc")])
            self.assertFalse(paths.rawDir("vlc").exists())

            custom = Path(tmp).resolve() / "custom_vlc"
            s_env = vlc.VlcStream(
                paths=paths,
                environ={vlc.VlcStream.ENV_LOG_DIR: str(custom)},
            )
            self.assertEqual(s_env.defaultSources(), [custom])

    def test_getRaw(self) -> None:
        """Follow symlinked raw/vlc and honor legacy_tz and tz_overrides."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = self._seedVlcLink(tmp, paths)
            (ext / "vlc.log").write_text(
                self._line("20230402.215900", 10, "COMMAND: /vid/a.mp4")
                + self._line("20230402.140000Z", 10, "simple   pause"),
                encoding="utf-8",
            )
            stream = vlc.VlcStream(paths=paths, environ={})
            res = stream.getRaw(
                legacy_tz="America/Edmonton",
                tz_overrides={"2023-04-02": "Asia/Makassar"},
            )
            self.assertEqual(res["files_scanned"], 1)
            self.assertEqual(res["novel"], 2)
            self.assertEqual(res["tz_assumed"], "America/Edmonton")

    def test_splitRaw(self) -> None:
        """Write Tier-2 .pbl.gz + .jsonl + index.json under stream/vlc/default."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = self._seedVlcLink(tmp, paths)
            (ext / "vlc.log").write_text(
                self._line(
                    "20230402.140000Z",
                    20,
                    "started watching file:///v/ep1.mp4 with duration 300",
                )
                + self._line("20230402.140200Z", 20, "simple q quit"),
                encoding="utf-8",
            )
            stream = vlc.VlcStream(paths=paths, environ={})
            stream.getRaw()
            inter = stream.splitRaw()
            self.assertEqual(inter["hosts"], ["default"])
            self.assertEqual(inter["sessions_added"], 1)
            self.assertEqual(inter["actions_added"], 2)
            base_dir = paths.streamDir("vlc", "default")
            self.assertTrue((base_dir / "index.json").is_file())
            self.assertTrue(
                (base_dir / "days" / "2023" / "2023-04-02.pbl.gz").is_file()
            )
            self.assertTrue(
                (base_dir / "days" / "2023" / "2023-04-02.jsonl").is_file()
            )

    def test_cleanRaw(self) -> None:
        """Aggregate top_media, top_dirs, and weighted avg_completion across hosts."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            multi = Path(tmp).resolve() / "multi_hosts"
            (multi / "peridot").mkdir(parents=True)
            (multi / "spark1").mkdir(parents=True)
            (multi / "peridot" / "vlc.log").write_text(
                self._line(
                    "20230402.140000Z",
                    30,
                    "started watching file:///movies/a.mp4 with duration 200",
                )
                + self._line("20230402.140140Z", 30, "simple q quit"),
                encoding="utf-8",
            )
            (multi / "spark1" / "vlc.log").write_text(
                self._line(
                    "20230402.150000Z",
                    31,
                    "started watching file:///tv/b.mp4 with duration 200",
                )
                + self._line("20230402.150040Z", 31, "simple q quit"),
                encoding="utf-8",
            )
            stream = vlc.VlcStream(paths=paths, environ={})
            self.assertFalse(stream.cleanRaw()["ready"])
            stream.ingest(sources=[multi])

            audit = stream.cleanRaw()
            self.assertTrue(audit["ready"])
            self.assertEqual(audit["hosts"], ["peridot", "spark1"])
            self.assertEqual(audit["tier2"]["total_dwell_sec"], 140.0)
            self.assertAlmostEqual(audit["tier2"]["avg_completion"], 0.35, places=4)
            self.assertEqual(audit["tier2"]["top_media"][0]["media"], "a.mp4")
            self.assertEqual(audit["tier2"]["top_dirs"][0]["media_dir"], "/movies")

            only_p = stream.cleanRaw(host="peridot")
            self.assertEqual(only_p["hosts"], ["peridot"])
            self.assertEqual(only_p["tier2"]["total_dwell_sec"], 100.0)

    def test_search(self) -> None:
        """Search newest-first across scopes with media, min_dwell, and kind."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = self._seedVlcLink(tmp, paths)
            (ext / "vlc.log").write_text(
                self._line(
                    "20230402.140000Z",
                    40,
                    "started watching file:///shows/Leverage/s01e01.mp4 with duration 600",
                )
                + self._line("20230402.140300Z", 40, "simple q quit")
                + self._line(
                    "20230402.150000Z",
                    41,
                    "started watching file:///shows/Other/s01e02.mp4 with duration 600",
                )
                + self._line("20230402.150020Z", 41, "simple q quit"),
                encoding="utf-8",
            )
            stream = vlc.VlcStream(paths=paths, environ={})
            stream.ingest()

            by_media = stream.search(media="Leverage", event_kind="session")
            self.assertEqual(by_media["total_matched"], 1)
            self.assertEqual(by_media["matches"][0]["dwell_sec"], 180.0)

            by_dwell = stream.search(min_dwell=60.0)
            self.assertEqual(by_dwell["total_matched"], 1)
            self.assertEqual(by_dwell["matches"][0]["media_name"], "s01e01.mp4")

    def test_ingest_repeat(self) -> None:
        """Preserve cross-chunk session continuity when vlc.log appends later."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = self._seedVlcLink(tmp, paths)
            log_p = ext / "vlc.log"
            log_p.write_text(
                self._line(
                    "20230402.140000Z",
                    50,
                    "started watching file:///v/ep.mp4 with duration 600",
                )
                + self._line("20230402.140100Z", 50, "simple   pause"),
                encoding="utf-8",
            )
            lines: list[str] = []
            rep = takeout.ProgressReporter(
                sink_fn=lines.append, every_entries=1, stage="vlc"
            )
            stream = vlc.VlcStream(paths=paths, environ={})
            r1 = stream.ingest(progress=rep)
            self.assertEqual(r1["hosts"], ["default"])
            self.assertEqual(r1["raw"]["novel"], 2)
            self.assertTrue(any("default/vlc.log" in ln for ln in lines), lines)
            self.assertEqual(
                stream.timelineStore("default").stats()["total_dwell_sec"], 60.0
            )

            r2 = stream.ingest()
            self.assertEqual(r2["raw"]["files_skipped"], 1)
            self.assertEqual(r2["intermediary"]["days_updated"], 0)

            with log_p.open("a", encoding="utf-8") as fh:
                fh.write(
                    self._line("20230402.140200Z", 50, "simple   pause")
                    + self._line("20230402.140400Z", 50, "simple q quit")
                )
            r3 = stream.ingest()
            self.assertEqual(r3["raw"]["resumed_files"], 1)
            self.assertEqual(r3["raw"]["novel"], 2)
            st = stream.timelineStore("default").stats()
            self.assertEqual(st["session_count"], 1)
            self.assertEqual(st["total_dwell_sec"], 180.0)
            self.assertEqual(st["total_paused_sec"], 60.0)

    def test_ingest_dryrun(self) -> None:
        """Report dry-run novel counts without writing shards or ledgers."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = self._seedVlcLink(tmp, paths)
            (ext / "vlc.log").write_text(
                self._line("20230402.140000Z", 60, "special INFO"),
                encoding="utf-8",
            )
            stream = vlc.VlcStream(paths=paths, environ={})
            res = stream.ingest(dry_run=True)
            self.assertTrue(res["dry_run"])
            self.assertEqual(res["raw"]["novel"], 1)
            self.assertEqual(res["output_rel_paths"], [])
            self.assertFalse(paths.streamDir("vlc", "default").exists())

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps VlcStream cleanly."""
        importlib.import_module("mxy.qs.streams.vlc.VlcStream")
        self.assertTrue(isinstance(vlc.VlcStream, type))


if __name__ == "__main__":
    unittest.main()
