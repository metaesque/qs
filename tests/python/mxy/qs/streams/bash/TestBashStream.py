#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.bash.BashStream."""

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
from mxy.qs.streams import bash  # noqa: E402  # BashStream


class TestBashStream(unittest.TestCase):
    """Verify BashStream HostStream partitioning, mixed v1/v2 ingest, and search."""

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
    def _hdr(host: str, shell: str, pid: int = 4100, pwd: str = "/Users/alice/projects/qs") -> str:
        """Format one authentic metaqs.sh v1 session header."""
        return (
            f"# HOST: {host} USER: wmh PID: {pid} SHELL: {shell} "
            f"DATE: 20261219-100000 PWD: {pwd}\n"
        )

    @staticmethod
    def _cmd(ts: str, rc: int, cmd: str) -> str:
        """Format one authentic metaqs.sh v1 0x0c command line."""
        return f"{ts}\x0cB\x0c{rc}\x0c{cmd}\n"

    def test_defaultSources(self) -> None:
        """Default to paths.rawHostDir() without creating legacy raw/bash."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            s_def = bash.BashStream(paths=paths, environ={})
            self.assertIsInstance(s_def, streams.HostStream)
            self.assertEqual(s_def.SCOPE_KIND, qs.Stream.SCOPE_HOST)
            self.assertEqual(s_def.defaultSources(), [paths.rawHostDir()])
            self.assertFalse((paths.rawDir() / "bash").exists())

            custom = Path(tmp).resolve() / "custom_host"
            s_env = bash.BashStream(
                paths=paths,
                environ={bash.BashStream.ENV_HISTORY_DIR: str(custom)},
            )
            self.assertEqual(s_env.defaultSources(), [custom])

    def test_getRaw(self) -> None:
        """Follow symlinked raw/host and compact <host>/bash/<shell>.log."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = self._seedHostLink(tmp, paths)
            (ext / "peridot" / "bash").mkdir(parents=True)
            (ext / "peridot" / "bash" / "Carolyn.log").write_text(
                self._hdr("peridot", "Carolyn")
                + self._cmd("20261219-100000", 0, "git status -sb")
                + self._cmd("20261219-100100", 1, "pytest -q"),
                encoding="utf-8",
            )
            stream = bash.BashStream(paths=paths, environ={})
            res = stream.getRaw(tz="America/New_York")
            self.assertEqual(res["files_scanned"], 1)
            self.assertEqual(res["novel"], 2)
            self.assertEqual(res["tz_assumed"], "America/New_York")

    def test_splitRaw(self) -> None:
        """Partition Tier-2 ledgers per host with zero Gmail directory creation."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = self._seedHostLink(tmp, paths)
            (ext / "peridot" / "bash").mkdir(parents=True)
            (ext / "spark1" / "bash").mkdir(parents=True)
            (ext / "peridot" / "bash" / "Todd.log").write_text(
                self._hdr("peridot", "Todd")
                + self._cmd("20261219-100000", 0, "make -C qs test"),
                encoding="utf-8",
            )
            (ext / "spark1" / "bash" / "Default.log").write_text(
                self._hdr("spark1", "Default")
                + self._cmd("20261219-100010", 0, "nvidia-smi"),
                encoding="utf-8",
            )
            stream = bash.BashStream(paths=paths, environ={})
            stream.getRaw()
            inter = stream.splitRaw()
            self.assertEqual(inter["hosts"], ["peridot", "spark1"])
            self.assertEqual(inter["commands_added"], 2)
            self.assertTrue((paths.streamDir("bash", "peridot") / "index.json").is_file())
            self.assertTrue((paths.streamDir("bash", "spark1") / "index.json").is_file())
            self.assertFalse(paths.streamDir("bash", "operator@example.com").exists())

    def test_cleanRaw(self) -> None:
        """Aggregate unified and host/shell-filtered Tier-1 and Tier-2 readiness."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = self._seedHostLink(tmp, paths)
            (ext / "peridot" / "bash").mkdir(parents=True)
            (ext / "amethyst2" / "bash").mkdir(parents=True)
            (ext / "peridot" / "bash" / "Carolyn.log").write_text(
                self._hdr("peridot", "Carolyn")
                + self._cmd("20261219-100000", 0, "uptime"),
                encoding="utf-8",
            )
            (ext / "amethyst2" / "bash" / "Default.log").write_text(
                self._hdr("amethyst2", "Default")
                + self._cmd("20261219-100010", 0, "uname -a"),
                encoding="utf-8",
            )
            stream = bash.BashStream(paths=paths, environ={})
            self.assertFalse(stream.cleanRaw()["ready"])
            stream.ingest()
            audit_all = stream.cleanRaw()
            self.assertTrue(audit_all["ready"])
            self.assertEqual(audit_all["hosts"], ["amethyst2", "peridot"])
            self.assertEqual(audit_all["tier2"]["command_count"], 2)
            audit_c = stream.cleanRaw(host="peridot", shell="Carolyn")
            self.assertEqual(audit_c["tier1"]["record_count"], 1)
            self.assertEqual(audit_c["tier2"]["command_count"], 1)
            self.assertEqual(audit_c["shell_filter"], "Carolyn")

    def test_ingest(self) -> None:
        """Ingest mixed v1+v2 logs, scrub secrets, and partition under stream/bash/<host>/."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = self._seedHostLink(tmp, paths)
            (ext / "peridot" / "bash" / "Carolyn").mkdir(parents=True)
            secret_tok = "ghp_" + ("AbCdEf0123456789" * 2)
            (ext / "peridot" / "bash" / "Carolyn.log").write_text(
                self._hdr("peridot", "Carolyn")
                + self._cmd("20261219-100000", 0, f"GITHUB_TOKEN={secret_tok} gh pr list"),
                encoding="utf-8",
            )
            (ext / "peridot" / "bash" / "Carolyn" / "2026-12.jsonl").write_text(
                '{"v":2,"event":"cmd","ts":1797694205.0,"iso":"2026-12-19T08:30:05-0700",'
                '"host":"peridot","shell":"Carolyn","user":"wmh","pid":4242,"rc":0,'
                '"dur_ms":350,"pwd":"/src/qs","cmd":"pytest -q"}\n',
                encoding="utf-8",
            )
            lines: list[str] = []
            rep = takeout.ProgressReporter(sink_fn=lines.append, every_entries=1, stage="bash")
            stream = bash.BashStream(paths=paths, environ={})
            res = stream.ingest(progress=rep)
            self.assertEqual(res["hosts"], ["peridot"])
            self.assertEqual(res["raw"]["novel"], 2)
            self.assertEqual(res["raw"]["redacted_commands"], 1)
            self.assertTrue(any("peridot/bash/Carolyn.log" in ln for ln in lines), lines)
            self.assertTrue(
                "qs/data/stream/bash/peridot/index.json" in res["output_rel_paths"],
                res["output_rel_paths"],
            )
            self.assertFalse(paths.streamDir("bash", "operator@example.com").exists())
            hits = stream.search(pattern="gh pr list")
            self.assertEqual(hits["total_matched"], 1)
            self.assertFalse(secret_tok in hits["matches"][0]["command"])
            v2_hits = stream.search(pattern="pytest")
            self.assertEqual(v2_hits["matches"][0]["duration_ms"], 350)

    def test_ingest_repeat(self) -> None:
        """Skip unchanged logs and resume appended commands preserving session_meta."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext = self._seedHostLink(tmp, paths)
            (ext / "peridot" / "bash").mkdir(parents=True)
            log_p = ext / "peridot" / "bash" / "Shell-1.log"
            log_p.write_text(
                self._hdr("peridot", "Shell-1", pid=8080, pwd="/Users/alice/projects/qs")
                + self._cmd("20261219-100000", 0, "echo alpha"),
                encoding="utf-8",
            )
            stream = bash.BashStream(paths=paths, environ={})
            r1 = stream.ingest()
            r2 = stream.ingest()
            self.assertEqual(r1["raw"]["novel"], 1)
            self.assertEqual(r2["raw"]["files_skipped"], 1)
            self.assertEqual(r2["raw"]["novel"], 0)

            with log_p.open("a", encoding="utf-8") as fh:
                fh.write(self._cmd("20261219-100100", 0, "echo beta"))
            r3 = stream.ingest()
            self.assertEqual(r3["raw"]["resumed_files"], 1)
            self.assertEqual(r3["raw"]["novel"], 1)
            hits = stream.search(pattern="echo beta")
            self.assertEqual(hits["matches"][0]["session_pid"], 8080)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps BashStream cleanly."""
        importlib.import_module("mxy.qs.streams.bash.BashStream")
        self.assertTrue(isinstance(bash.BashStream, type))


if __name__ == "__main__":
    unittest.main()
