#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.HostLayout."""

import datetime
import importlib
from pathlib import Path
import sys
import tempfile
import unittest
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import streams  # noqa: E402  # HostLayout


class TestHostLayout(unittest.TestCase):
    """Verify HostLayout default root, MetaQS timestamps, and symlink discovery."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside resolved temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _seedHostTree(tmp: str) -> Path:
        """Build symlinked qs/data/raw/host tree with real, alias, and ext hosts."""
        base = Path(tmp).resolve()
        ext_root = base / "external_host_root"
        ext_root.mkdir(parents=True, exist_ok=True)

        peridot = ext_root / "peridot"
        (peridot / "bash").mkdir(parents=True)
        (peridot / "emacs.log").write_text("20261219-120000.000000\x0cE\x0c*scratch*\x0c?\n", encoding="utf-8")
        (peridot / "bash" / "Carolyn.log").write_text("20261219-120000\x0cB\x0c0\x0cls\n", encoding="utf-8")
        (peridot / "bash" / "Shell-1.log").write_text("20261219-120100\x0cB\x0c0\x0cpwd\n", encoding="utf-8")
        (peridot / "bash" / ".DS_Store").write_text("junk", encoding="utf-8")
        (peridot / "bash" / "notes.txt").write_text("ignore", encoding="utf-8")

        mbp = ext_root / "wmh-macbookpro"
        (mbp / "bash").mkdir(parents=True)
        (mbp / "emacs.log").write_text("20261219-110000.000000\x0cE\x0cmain.py\x0c/src/main.py\n", encoding="utf-8")
        (mbp / "bash" / "Default.log").write_text("20261219-110000\x0cB\x0c0\x0cgit status\n", encoding="utf-8")

        (ext_root / "quartz").symlink_to(mbp)

        ext_remote = base / "remote_host_target"
        ext_remote_bash = base / "remote_bash_dir"
        ext_remote.mkdir(parents=True)
        ext_remote_bash.mkdir(parents=True)
        (ext_remote / "emacs.log").write_text("20261219-100000.000000\x0cE\x0ca.org\x0c/a.org\n", encoding="utf-8")
        (ext_remote_bash / "Todd.log").write_text("20261219-100000\x0cB\x0c0\x0cdate\n", encoding="utf-8")
        (ext_remote / "bash").symlink_to(ext_remote_bash)
        (ext_root / "remotebox").symlink_to(ext_remote)

        (ext_root / "dangling").symlink_to(base / "does_not_exist")
        (ext_root / "fixme").mkdir()

        raw_dir = base / "qs_data" / "raw"
        raw_dir.mkdir(parents=True)
        host_link = raw_dir / "host"
        host_link.symlink_to(ext_root)
        return host_link

    def test_defaultHostRoot(self) -> None:
        """Return qs/data/raw/host without creating raw/emacs or raw/bash."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            root = streams.HostLayout.defaultHostRoot(paths)
            self.assertEqual(root, paths.dataDir() / "raw" / "host")
            self.assertFalse(root.exists())
            self.assertFalse((paths.dataDir() / "raw" / "emacs").exists())
            self.assertFalse((paths.dataDir() / "raw" / "bash").exists())

    def test_resolveZone(self) -> None:
        """Resolve valid IANA zones and raise ValueError on unknown zones."""
        z_def = streams.HostLayout.resolveZone()
        self.assertEqual(z_def.key, "America/Edmonton")
        z_utc = streams.HostLayout.resolveZone("UTC")
        self.assertEqual(z_utc.key, "UTC")
        with self.assertRaises(ValueError):
            streams.HostLayout.resolveZone("Mars/Olympus_Mons")

    def test_parseMetaTs_local(self) -> None:
        """Parse 22-char and 15-char local timestamps across IANA timezones."""
        edm_dt = datetime.datetime(
            2026, 12, 19, 20, 30, 5, 123456, tzinfo=ZoneInfo("America/Edmonton")
        ).astimezone(datetime.timezone.utc)
        edm = streams.HostLayout.parseMetaTs(
            "20261219-203005.123456", "America/Edmonton"
        )
        self.assertEqual(
            edm["timestamp_utc"], edm_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        )
        self.assertEqual(edm["date_ymd"], edm_dt.strftime("%Y-%m-%d"))
        self.assertEqual(edm["local_ts"], "20261219-203005.123456")
        self.assertEqual(edm["tz_assumed"], "America/Edmonton")
        self.assertGreater(edm["timestamp_epoch_ms"], 0)

        winter_ny = streams.HostLayout.parseMetaTs(
            "20250115-120000.123456", "America/New_York"
        )
        self.assertEqual(
            winter_ny["timestamp_utc"], "2025-01-15T17:00:00.123456Z"
        )
        self.assertEqual(winter_ny["date_ymd"], "2025-01-15")
        self.assertEqual(winter_ny["tz_assumed"], "America/New_York")

        summer_ny = streams.HostLayout.parseMetaTs(
            "20250715-120000", "America/New_York"
        )
        self.assertEqual(summer_ny["timestamp_utc"], "2025-07-15T16:00:00Z")
        self.assertEqual(summer_ny["date_ymd"], "2025-07-15")
        self.assertEqual(summer_ny["local_ts"], "20250715-120000")
        self.assertEqual(summer_ny["tz_assumed"], "America/New_York")

    def test_parseMetaTs_utc(self) -> None:
        """Parse trailing-Z timestamps as UTC regardless of local tz default."""
        res15 = streams.HostLayout.parseMetaTs(
            "20261219-124901Z", "America/Edmonton"
        )
        self.assertEqual(res15["timestamp_utc"], "2026-12-19T12:49:01Z")
        self.assertEqual(res15["local_ts"], "20261219-124901Z")
        self.assertEqual(res15["tz_assumed"], "UTC")

        res22 = streams.HostLayout.parseMetaTs(
            "20261219-124901.500000Z", "America/Edmonton"
        )
        self.assertEqual(res22["timestamp_utc"], "2026-12-19T12:49:01.500000Z")
        self.assertEqual(res22["tz_assumed"], "UTC")

    def test_parseMetaTs_invalid(self) -> None:
        """Return empty zeroed sentinel dict for blank or malformed tokens."""
        for bad in ("", None, "2026-12-19T12:00:00Z", "20260230-120000", "abc"):
            res = streams.HostLayout.parseMetaTs(bad)
            self.assertEqual(res["timestamp_epoch_ms"], 0)
            self.assertEqual(res["timestamp_utc"], "")
            self.assertEqual(res["local_ts"], "")

    def test_parseV2Ts(self) -> None:
        """Parse float UTC epoch ts and local iso offset strings cleanly."""
        res = streams.HostLayout.parseV2Ts(
            1797694205.25, "2026-12-19T08:30:05-0700"
        )
        self.assertEqual(res["timestamp_epoch"], 1797694205.25)
        self.assertEqual(res["timestamp_epoch_ms"], 1797694205250)
        self.assertEqual(res["local_ts"], "2026-12-19T08:30:05-0700")
        self.assertEqual(res["tz_assumed"], "-0700")
        self.assertTrue(res["timestamp_utc"].endswith(".250000Z"))

        iso_only = streams.HostLayout.parseV2Ts(
            None, "2026-12-19T12:00:00-0700"
        )
        self.assertEqual(iso_only["timestamp_utc"], "2026-12-19T19:00:00Z")
        self.assertEqual(iso_only["tz_assumed"], "-0700")
        self.assertEqual(streams.HostLayout.parseV2Ts(None, "")["timestamp_epoch_ms"], 0)

    def test_discoverEmacs_v2(self) -> None:
        """Discover v1 emacs.log and chronological v2 emacs/YYYY-MM.jsonl[.gz]."""
        with tempfile.TemporaryDirectory() as tmp:
            host_link = self._seedHostTree(tmp)
            p_v2 = host_link / "peridot" / "emacs"
            p_v2.mkdir(parents=True)
            (p_v2 / "2026-12.jsonl").write_text('{"ts":1}\n', encoding="utf-8")
            (p_v2 / "2026-11.jsonl.gz").write_bytes(b"gz")
            (p_v2 / "junk.jsonl").write_text("{}\n", encoding="utf-8")

            found = streams.HostLayout.discoverEmacs([host_link], host_filter="peridot")
            self.assertEqual(
                [(i["rel_key"], i["format_version"]) for i in found],
                [
                    ("peridot/emacs.log", "v1"),
                    ("peridot/emacs/2026-11.jsonl.gz", "v2"),
                    ("peridot/emacs/2026-12.jsonl", "v2"),
                ],
            )
            self.assertEqual(
                streams.HostLayout.inferEmacsHost(p_v2 / "2026-12.jsonl"), "peridot"
            )

    def test_discoverBash_v2(self) -> None:
        """Discover v1 <shell>.log and v2 <shell>/YYYY-MM.jsonl[.gz] keeping case."""
        with tempfile.TemporaryDirectory() as tmp:
            host_link = self._seedHostTree(tmp)
            c_v2 = host_link / "peridot" / "bash" / "Carolyn"
            c_v2.mkdir(parents=True)
            (c_v2 / "2026-12.jsonl").write_text('{"ts":1}\n', encoding="utf-8")
            (c_v2 / "2026-11.jsonl.gz").write_bytes(b"gz")
            (c_v2 / "notes.txt").write_text("skip", encoding="utf-8")

            found = streams.HostLayout.discoverBash(
                [host_link], host_filter="peridot", shell_filter="carolyn"
            )
            self.assertEqual(
                [(i["shell"], i["rel_key"], i["format_version"]) for i in found],
                [
                    ("Carolyn", "peridot/bash/Carolyn.log", "v1"),
                    ("Carolyn", "peridot/bash/Carolyn/2026-11.jsonl.gz", "v2"),
                    ("Carolyn", "peridot/bash/Carolyn/2026-12.jsonl", "v2"),
                ],
            )
            self.assertEqual(
                streams.HostLayout.inferBashMeta(c_v2 / "2026-12.jsonl"),
                {"host": "peridot", "shell": "Carolyn"},
            )

    def test_emacsWatermarkKey(self) -> None:
        """Format canonical <host>/emacs.log Tier-1 watermark keys."""
        self.assertEqual(
            streams.HostLayout.emacsWatermarkKey("peridot"),
            "peridot/emacs.log",
        )

    def test_bashWatermarkKey(self) -> None:
        """Format canonical <host>/bash/<shell>.log watermark keys with case."""
        self.assertEqual(
            streams.HostLayout.bashWatermarkKey("peridot", "Carolyn"),
            "peridot/bash/Carolyn.log",
        )
        self.assertEqual(
            streams.HostLayout.bashWatermarkKey("peridot", "Shell-1.log"),
            "peridot/bash/Shell-1.log",
        )

    def test_inferEmacsHost(self) -> None:
        """Infer host from parent directory and honor explicit override."""
        self.assertEqual(
            streams.HostLayout.inferEmacsHost("/raw/host/peridot/emacs.log"),
            "peridot",
        )
        self.assertEqual(
            streams.HostLayout.inferEmacsHost("/raw/emacs/emacs.log"),
            "local",
        )
        self.assertEqual(
            streams.HostLayout.inferEmacsHost("/tmp/x.log", default_host="ruby"),
            "ruby",
        )

    def test_inferBashMeta(self) -> None:
        """Infer host and exact-case shell from <host>/bash/<shell>.log."""
        meta = streams.HostLayout.inferBashMeta("/raw/host/peridot/bash/Carolyn.log")
        self.assertEqual(meta, {"host": "peridot", "shell": "Carolyn"})
        meta2 = streams.HostLayout.inferBashMeta(
            "/raw/host/peridot/bash/Shell-1.log.gz",
            default_host="override",
        )
        self.assertEqual(meta2, {"host": "override", "shell": "Shell-1"})

    def test_discoverEmacs_symlinks(self) -> None:
        """Follow host root/subdir symlinks and deduplicate intra-root alias."""
        with tempfile.TemporaryDirectory() as tmp:
            host_link = self._seedHostTree(tmp)
            found = streams.HostLayout.discoverEmacs([host_link])
            keys = [item["rel_key"] for item in found]
            self.assertEqual(
                keys,
                [
                    "peridot/emacs.log",
                    "remotebox/emacs.log",
                    "wmh-macbookpro/emacs.log",
                ],
            )
            self.assertNotIn("quartz/emacs.log", keys)

    def test_discoverEmacs_filter(self) -> None:
        """Allow explicit alias targeting via host_filter and direct host dir."""
        with tempfile.TemporaryDirectory() as tmp:
            host_link = self._seedHostTree(tmp)
            targeted = streams.HostLayout.discoverEmacs([host_link], host_filter="quartz")
            self.assertEqual([i["rel_key"] for i in targeted], ["quartz/emacs.log"])
            direct = streams.HostLayout.discoverEmacs([host_link / "peridot"])
            self.assertEqual([i["rel_key"] for i in direct], ["peridot/emacs.log"])

    def test_discoverBash_symlinks(self) -> None:
        """Follow symlinked root and bash/ subdir while skipping aliases/junk."""
        with tempfile.TemporaryDirectory() as tmp:
            host_link = self._seedHostTree(tmp)
            found = streams.HostLayout.discoverBash([host_link])
            keys = [item["rel_key"] for item in found]
            self.assertEqual(
                keys,
                [
                    "peridot/bash/Carolyn.log",
                    "peridot/bash/Shell-1.log",
                    "remotebox/bash/Todd.log",
                    "wmh-macbookpro/bash/Default.log",
                ],
            )

    def test_discoverBash_filters(self) -> None:
        """Filter Bash discovery by host and case-insensitive shell name."""
        with tempfile.TemporaryDirectory() as tmp:
            host_link = self._seedHostTree(tmp)
            by_shell = streams.HostLayout.discoverBash(
                [host_link], host_filter="peridot", shell_filter="carolyn"
            )
            self.assertEqual(len(by_shell), 1)
            self.assertEqual(by_shell[0]["shell"], "Carolyn")
            self.assertEqual(by_shell[0]["rel_key"], "peridot/bash/Carolyn.log")

            alias_hit = streams.HostLayout.discoverBash(
                [host_link], host_filter="quartz"
            )
            self.assertEqual(
                [i["rel_key"] for i in alias_hit],
                ["quartz/bash/Default.log"],
            )

            direct_bash = streams.HostLayout.discoverBash([host_link / "peridot" / "bash"])
            self.assertEqual(
                [i["rel_key"] for i in direct_bash],
                ["peridot/bash/Carolyn.log", "peridot/bash/Shell-1.log"],
            )

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps HostLayout class cleanly."""
        importlib.import_module("mxy.qs.streams.HostLayout")
        self.assertTrue(isinstance(streams.HostLayout, type))


if __name__ == "__main__":
    unittest.main()
