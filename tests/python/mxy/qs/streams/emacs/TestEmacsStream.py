#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.emacs.EmacsStream."""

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
from mxy.qs.streams import emacs  # noqa: E402  # EmacsStream


class TestEmacsStream(unittest.TestCase):
    """Verify EmacsStream host-scoped partitioning, v1+v2 ingest, stats, and search."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace with a Gmail account dir present."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, environ={})
        paths.accountDir("operator@example.com").mkdir(parents=True, exist_ok=True)
        return paths

    @staticmethod
    def _seedHostLink(tmp: str, paths: qs.Paths) -> Path:
        """Create symlinked qs/data/raw/host pointing to an external host dir."""
        ext_host = Path(tmp).resolve() / "external_hosts"
        ext_host.mkdir(parents=True, exist_ok=True)
        raw_dir = paths.rawDir()
        raw_dir.mkdir(parents=True, exist_ok=True)
        (raw_dir / "host").symlink_to(ext_host)
        return ext_host

    @staticmethod
    def _row(ts: str, buf: str, target: str) -> str:
        """Format one metaqs.el 0x0c telemetry line."""
        return f"{ts}\x0cE\x0c{buf}\x0c{target}\n"

    def test_defaultSources(self) -> None:
        """Default to qs/data/raw/host without creating legacy raw/emacs."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            s_def = emacs.EmacsStream(paths=paths, environ={})
            self.assertIsInstance(s_def, streams.HostStream)
            self.assertEqual(s_def.SCOPE_KIND, qs.Stream.SCOPE_HOST)
            self.assertEqual(s_def.defaultSources(), [paths.rawHostDir()])
            self.assertFalse((paths.rawDir() / "emacs").exists())

            custom = Path(tmp).resolve() / "custom_host"
            s_env = emacs.EmacsStream(
                paths=paths,
                environ={emacs.EmacsStream.ENV_LOG_DIR: str(custom)},
            )
            self.assertEqual(s_env.defaultSources(), [custom])

    def test_getRaw(self) -> None:
        """Follow symlinked raw/host and compact v1/v2 Emacs logs into Tier-1."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = self._seedHostLink(tmp, paths)
            (ext / "peridot").mkdir()
            (ext / "peridot" / "emacs.log").write_text(
                self._row("20261219-100000.000000", "a.py", "/Users/alice/projects/qs/a.py")
                + self._row("20261219-100200.000000", "Carolyn", "%/Users/alice/projects/qs/"),
                encoding="utf-8",
            )
            stream = emacs.EmacsStream(paths=paths, environ={})
            self.assertIsInstance(stream, qs.Stream)
            res = stream.getRaw(tz="America/New_York")
            self.assertEqual(res["files_scanned"], 1)
            self.assertEqual(res["novel"], 2)
            self.assertEqual(res["tz_assumed"], "America/New_York")

    def test_splitRaw(self) -> None:
        """Partition Tier-2 .pbl.gz ledgers per host with zero Gmail fallback."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = self._seedHostLink(tmp, paths)
            (ext / "peridot").mkdir()
            (ext / "amethyst2").mkdir()
            (ext / "peridot" / "emacs.log").write_text(
                self._row("20261219-100000.000000", "a.py", "/src/qs/a.py")
                + self._row("20261219-100130.000000", "b.py", "/src/qs/b.py"),
                encoding="utf-8",
            )
            (ext / "amethyst2" / "emacs.log").write_text(
                self._row("20261219-100000.000000", "c.org", "/src/hcip/c.org")
                + self._row("20261219-100100.000000", "*scratch*", "?"),
                encoding="utf-8",
            )
            stream = emacs.EmacsStream(paths=paths, environ={})
            stream.getRaw()
            inter = stream.splitRaw()
            self.assertEqual(inter["hosts"], ["amethyst2", "peridot"])
            self.assertEqual(inter["intervals_added"], 2)
            self.assertTrue((paths.streamDir("emacs", "peridot") / "index.json").is_file())
            self.assertTrue((paths.streamDir("emacs", "amethyst2") / "index.json").is_file())
            self.assertFalse(paths.streamDir("emacs", "operator@example.com").exists())

    def test_cleanRaw(self) -> None:
        """Aggregate multi-host Tier-2 dwell stats and support host filtering."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = self._seedHostLink(tmp, paths)
            (ext / "peridot").mkdir()
            (ext / "amethyst2").mkdir()
            (ext / "peridot" / "emacs.log").write_text(
                self._row("20261219-100000.000000", "a.py", "/src/qs/a.py")
                + self._row("20261219-100100.000000", "*Help*", "?"),
                encoding="utf-8",
            )
            (ext / "amethyst2" / "emacs.log").write_text(
                self._row("20261219-100000.000000", "b.org", "/src/hcip/b.org")
                + self._row("20261219-100200.000000", "*scratch*", "?"),
                encoding="utf-8",
            )
            stream = emacs.EmacsStream(paths=paths, environ={})
            self.assertFalse(stream.cleanRaw()["ready"])
            stream.ingest()

            audit_all = stream.cleanRaw()
            self.assertTrue(audit_all["ready"])
            self.assertEqual(audit_all["hosts"], ["amethyst2", "peridot"])
            self.assertEqual(audit_all["tier2"]["total_dwell_sec"], 180.0)
            proj_dwell = {
                row["project"]: row["dwell_sec"]
                for row in audit_all["tier2"]["top_projects"]
            }
            self.assertEqual(proj_dwell["hcip"], 120.0)
            self.assertEqual(proj_dwell["qs"], 60.0)

            audit_p = stream.cleanRaw(host="peridot")
            self.assertEqual(audit_p["hosts"], ["peridot"])
            self.assertEqual(audit_p["tier1"]["record_count"], 2)
            self.assertEqual(audit_p["tier2"]["total_dwell_sec"], 60.0)

    def test_search(self) -> None:
        """Search across multiple host scopes and match v2 org headings."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = self._seedHostLink(tmp, paths)
            (ext / "peridot" / "emacs").mkdir(parents=True)
            (ext / "amethyst2").mkdir(parents=True)
            (ext / "peridot" / "emacs" / "2026-12.jsonl").write_text(
                '{"v":2,"event":"buffer_switch","ts":1797694200.0,"iso":"2026-12-19T08:30:00-0700",'
                '"host":"peridot","pid":501,"buffer":"plan.org","major_mode":"org-mode",'
                '"file_path":"/src/hcip/plan.org","edit_ticks":0,"org_heading":"Ship Core V2"}\n'
                '{"v":2,"event":"focus_out","ts":1797694290.0,"iso":"2026-12-19T08:31:30-0700",'
                '"host":"peridot","pid":501,"buffer":"plan.org","major_mode":"org-mode",'
                '"file_path":"/src/hcip/plan.org","edit_ticks":8}\n',
                encoding="utf-8",
            )
            (ext / "amethyst2" / "emacs.log").write_text(
                self._row("20261219-100000.000000", "plan.org", "/src/hcip/plan.org")
                + self._row("20261219-100100.000000", "*scratch*", "?"),
                encoding="utf-8",
            )
            stream = emacs.EmacsStream(paths=paths, environ={})
            stream.ingest()

            all_hits = stream.search(pattern="plan.org", intervals_only=True)
            self.assertEqual(all_hits["hosts"], ["amethyst2", "peridot"])
            self.assertEqual(all_hits["total_matched"], 2)

            v2_hits = stream.search(pattern="Ship Core V2", host="peridot")
            self.assertEqual(v2_hits["total_matched"], 1)
            self.assertEqual(v2_hits["matches"][0]["edit_ticks"], 8)

    def test_ingest(self) -> None:
        """Ingest mixed v1+v2 logs, scrub secrets, emit progress, and receipts."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = self._seedHostLink(tmp, paths)
            (ext / "peridot" / "emacs").mkdir(parents=True)
            (ext / "peridot" / "emacs.log").write_text(
                self._row("20261219-100000.000000", ".authinfo.gpg", "/Users/alice/.authinfo.gpg")
                + self._row("20261219-100100.000000", "main.py", "/src/qs/main.py"),
                encoding="utf-8",
            )
            (ext / "peridot" / "emacs" / "2026-12.jsonl").write_text(
                '{"v":2,"event":"buffer_switch","ts":1797694200.0,"iso":"2026-12-19T08:30:00-0700",'
                '"host":"peridot","pid":501,"buffer":"v2.py","major_mode":"python-mode",'
                '"file_path":"/src/qs/v2.py","edit_ticks":0}\n'
                '{"v":2,"event":"focus_out","ts":1797694260.0,"iso":"2026-12-19T08:31:00-0700",'
                '"host":"peridot","pid":501,"buffer":"v2.py","major_mode":"python-mode",'
                '"file_path":"/src/qs/v2.py","edit_ticks":4}\n',
                encoding="utf-8",
            )
            lines: list[str] = []
            rep = takeout.ProgressReporter(sink_fn=lines.append, every_entries=1, stage="emacs")
            stream = emacs.EmacsStream(paths=paths, environ={})
            res = stream.ingest(progress=rep)
            self.assertEqual(res["hosts"], ["peridot"])
            self.assertEqual(res["raw"]["novel"], 4)
            self.assertEqual(res["raw"]["redacted_entries"], 1)
            self.assertTrue(any("peridot/emacs.log" in ln for ln in lines), lines)
            idx_rel = paths.lexicalRel(paths.streamDir("emacs", "peridot") / "index.json")
            self.assertTrue(any(idx_rel in p for p in res["output_rel_paths"]))
            self.assertFalse(paths.streamDir("emacs", "operator@example.com").exists())
            hits = stream.search(pattern="authinfo")
            self.assertEqual(hits["total_matched"], 0)

    def test_ingest_repeat(self) -> None:
        """Skip unchanged host logs and resume appended lines incrementally."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = self._seedHostLink(tmp, paths)
            (ext / "peridot").mkdir()
            log_p = ext / "peridot" / "emacs.log"
            log_p.write_text(
                self._row("20261219-100000.000000", "a.py", "/src/qs/a.py")
                + self._row("20261219-100100.000000", "*scratch*", "?"),
                encoding="utf-8",
            )
            stream = emacs.EmacsStream(paths=paths, environ={})
            r1 = stream.ingest()
            r2 = stream.ingest()
            self.assertEqual(r1["raw"]["novel"], 2)
            self.assertEqual(r2["raw"]["files_skipped"], 1)
            self.assertEqual(r2["raw"]["novel"], 0)

            with log_p.open("a", encoding="utf-8") as fh:
                fh.write(
                    self._row("20261219-110000.000000", "b.py", "/src/qs/b.py")
                    + self._row("20261219-110200.000000", "*scratch*", "?")
                )
            r3 = stream.ingest()
            self.assertEqual(r3["raw"]["resumed_files"], 1)
            self.assertEqual(r3["raw"]["novel"], 2)
            self.assertEqual(stream.timelineStore("peridot").stats()["total_dwell_sec"], 180.0)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps EmacsStream cleanly."""
        importlib.import_module("mxy.qs.streams.emacs.EmacsStream")
        self.assertTrue(isinstance(emacs.EmacsStream, type))


if __name__ == "__main__":
    unittest.main()
