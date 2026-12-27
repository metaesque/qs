#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.chrome.ChromeStream."""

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
from mxy.qs import cli, takeout  # noqa: E402  # StreamRegistry, ProgressReporter
from mxy.qs.streams import chrome  # noqa: E402  # ChromeStream


class TestChromeStream(unittest.TestCase):
    """Verify multi-profile qchrome form-feed ingest, OAuth collapse, and registry."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside resolved temp directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _ff(ts: str, url: str, title: str = "") -> str:
        """Format one 3-field ASCII form-feed (0x0c) qchrome history line."""
        return f"{ts}\x0c{url}\x0c{title}\n"

    @classmethod
    def _seedMultiProfile(cls, tmp: str, paths: qs.Paths) -> Path:
        """Seed symlinked primary and ccs profile dirs with overlapping dumps."""
        base = Path(tmp).resolve()
        ext_p = base / "qchrome_ext" / "primary"
        ext_c = base / "qchrome_ext" / "ccs"
        ext_p.mkdir(parents=True)
        ext_c.mkdir(parents=True)

        (ext_p / "log-20261101T000000Z.txt").write_text(
            cls._ff(
                "20261219T140000.000Z",
                "https://www.google.com/search?q=hcip+solar&rapt=sec1",
                "Google Search",
            ),
            encoding="utf-8",
        )
        (ext_p / "log-20261219T000000Z.txt").write_text(
            "".join(
                [
                    cls._ff(
                        "20261219T140000.000Z",
                        "https://www.google.com/search?q=hcip+solar&rapt=sec2",
                        "Google Search",
                    ),
                    cls._ff(
                        "20261219T140200.000Z",
                        "https://accounts.google.com/ServiceLogin?TL=tok1",
                        "Sign in",
                    ),
                    cls._ff(
                        "20261219T140200.300Z",
                        "https://accounts.google.com/SetOSID?osidt=tok2",
                        "",
                    ),
                    cls._ff(
                        "20261219T140200.600Z",
                        "https://mail.google.com/mail/u/0/",
                        "Inbox",
                    ),
                ]
            ),
            encoding="utf-8",
        )
        (ext_p / "log-20261219T010000Z.txt").write_text("", encoding="utf-8")
        (ext_c / "log-20261219T000000Z.txt").write_text(
            cls._ff("20261219T150000.500Z", "https://ccs.example/kiln", "Kiln"),
            encoding="utf-8",
        )

        raw_chrome = paths.rawDir("chrome")
        raw_chrome.mkdir(parents=True, exist_ok=True)
        (raw_chrome / "README").write_text("qchrome readme\n", encoding="utf-8")
        (raw_chrome / "primary").symlink_to(ext_p)
        (raw_chrome / "ccs").symlink_to(ext_c)
        return raw_chrome

    def test_interDir(self) -> None:
        """Resolve Tier-2 root under qs/data/stream/chrome/<profile>."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            stream = chrome.ChromeStream(paths=paths)
            self.assertIsInstance(stream, qs.Stream)
            self.assertEqual(stream.SCOPE_KIND, qs.Stream.SCOPE_HOST)
            self.assertEqual(stream.interDir(), paths.streamDir("chrome", "primary"))
            self.assertEqual(stream.interDir("ccs"), paths.streamDir("chrome", "ccs"))

    def test_getRaw(self) -> None:
        """Follow symlinks across profiles, dedup overlap, and skip 0-byte files."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedMultiProfile(tmp, paths)
            stream = chrome.ChromeStream(paths=paths)
            res = stream.getRaw()
            self.assertEqual(res["files_discovered"], 3)
            self.assertEqual(res["profiles"], ["ccs", "primary"])
            self.assertEqual(res["novel"], 5)
            self.assertEqual(res["deduplicated"], 1)
            self.assertEqual(res["auth_redirects"], 2)

    def test_splitRaw(self) -> None:
        """Partition Tier-2 ledgers per profile and collapse sub-second OAuth chains."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedMultiProfile(tmp, paths)
            stream = chrome.ChromeStream(paths=paths)
            stream.getRaw()
            inter = stream.splitRaw()
            self.assertEqual(inter["profiles"], ["ccs", "primary"])
            self.assertEqual(inter["hosts"], ["ccs", "primary"])
            self.assertEqual(inter["per_profile"]["primary"]["visits_added"], 2)
            self.assertEqual(inter["per_profile"]["ccs"]["visits_added"], 1)
            p_idx = stream.timelineStore("primary").stats()
            self.assertEqual(p_idx["auth_chains_collapsed"], 1)
            self.assertEqual(p_idx["auth_hops_collapsed"], 2)

    def test_cleanRaw(self) -> None:
        """Audit readiness across all profiles and per-profile filters."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedMultiProfile(tmp, paths)
            stream = chrome.ChromeStream(paths=paths)
            self.assertFalse(stream.cleanRaw()["ready"])
            stream.ingest()
            all_audit = stream.cleanRaw()
            self.assertTrue(all_audit["ready"])
            self.assertEqual(all_audit["profiles"], ["ccs", "primary"])
            self.assertEqual(all_audit["tier2"]["visit_count"], 3)
            ccs_audit = stream.cleanRaw(profile="ccs")
            self.assertEqual(ccs_audit["profile"], "ccs")
            self.assertEqual(ccs_audit["tier2"]["visit_count"], 1)

    def test_ingest(self) -> None:
        """Run multi-profile ingest returning StreamCmd-compatible keys and receipts."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedMultiProfile(tmp, paths)
            lines: list[str] = []
            rep = takeout.ProgressReporter(
                sink_fn=lines.append, every_entries=1, stage="chrome"
            )
            stream = chrome.ChromeStream(paths=paths)
            res = stream.ingest(progress=rep)
            self.assertEqual(res["hosts"], ["ccs", "primary"])
            self.assertEqual(res["profiles"], ["ccs", "primary"])
            self.assertEqual(res["days_updated"], 2)
            self.assertGreaterEqual(res["events_added"], 3)
            self.assertTrue(any("primary/log-" in ln for ln in lines), lines)
            self.assertIn(
                "qs/data/stream/chrome/primary/index.json", res["output_rel_paths"]
            )
            self.assertIn(
                "qs/data/stream/chrome/ccs/index.json", res["output_rel_paths"]
            )
            self.assertEqual(
                stream.timelineStore("primary").search(pattern="sec1")["total_matched"], 0
            )

    def test_ingest_repeat(self) -> None:
        """Skip unchanged dumps in O(1) and support from_scratch rebuilds."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedMultiProfile(tmp, paths)
            stream = chrome.ChromeStream(paths=paths)
            r1 = stream.ingest()
            r2 = stream.ingest()
            self.assertEqual(r1["raw"]["novel"], 5)
            self.assertEqual(r2["raw"]["action"], "skip")
            self.assertEqual(r2["raw"]["files_skipped"], 3)
            self.assertEqual(r2["raw"]["novel"], 0)
            r3 = stream.ingest(from_scratch=True)
            self.assertEqual(r3["raw"]["files_scanned"], 3)
            self.assertEqual(r3["raw"]["novel"], 0)
            self.assertEqual(stream.timelineStore("primary").stats()["visit_count"], 2)

    def test_flow_registry(self) -> None:
        """Discover ChromeStream via StreamRegistry and build via StreamCmd."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedMultiProfile(tmp, paths)
            reg = cli.StreamRegistry(paths=paths)
            entry = reg.require("chrome")
            self.assertEqual(entry["scope_kind"], qs.Stream.SCOPE_HOST)
            built = cli.StreamCmd.buildStreams(paths, ["chrome"], registry=reg)
            self.assertEqual(built["errors"], 0)
            self.assertEqual(built["results"][0]["scopes"], ["ccs", "primary"])
            self.assertGreaterEqual(built["results"][0]["items"], 3)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps ChromeStream cleanly."""
        importlib.import_module("mxy.qs.streams.chrome.ChromeStream")
        self.assertTrue(isinstance(chrome.ChromeStream, type))


if __name__ == "__main__":
    unittest.main()
