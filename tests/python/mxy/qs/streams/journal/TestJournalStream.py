#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.journal.JournalStream."""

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
from mxy.qs import cli  # noqa: E402  # StreamRegistry
from mxy.qs.streams import journal  # noqa: E402  # JournalStream


class TestJournalStream(unittest.TestCase):
    """Verify JournalStream source discovery, pipeline, stats, and registry."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside a resolved temp dir."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _writeOrg(target: Path) -> Path:
        """Write a synthetic non-PII daily-2026.org journal fixture."""
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            "* Days\n"
            "** Tue 2026-06-16\n"
            "- Exercise\n"
            "  - 8:30am-9:15am Ridge loop\n"
            "    Map https://example.org/ridge\n"
            "** Wed 2026-06-17\n"
            "- Reading\n"
            "  - 1:00pm Distributed systems chapter\n",
            encoding="utf-8",
        )
        return target

    def test_discoverSources(self) -> None:
        """Resolve explicit paths, WMC_JOURNAL_DIR, and qs/data/raw/journal/."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            env_dir = (Path(tmp).resolve() / "env_journal").resolve()
            env_dir.mkdir()
            raw_dir = paths.rawDir("journal")
            raw_dir.mkdir(parents=True)

            st = journal.JournalStream(
                paths=paths,
                environ={journal.JournalStream.ENV_JOURNAL_DIR: str(env_dir)},
            )
            self.assertEqual(st.discoverSources(), [env_dir, raw_dir.resolve()])
            explicit = (Path(tmp).resolve() / "custom.org").resolve()
            self.assertEqual(st.discoverSources([explicit]), [explicit])

    def test_runPipeline(self) -> None:
        """Execute getRaw -> splitRaw -> cleanRaw end-to-end into Tier-1/Tier-2."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._writeOrg(paths.rawDir("journal") / "demo" / "daily-2026.org")
            st = journal.JournalStream(
                paths=paths,
                environ={},
                clock_fn=lambda: "2026-12-23T12:00:00Z",
            )
            res = st.runPipeline(includeClean=True, tz="UTC")
            self.assertEqual(res["stream"], "journal")
            self.assertEqual(res["raw"]["novel"], 2)
            self.assertEqual(res["intermediary"]["days_updated"], 2)
            self.assertEqual(res["intermediary"]["events_upserted"], 2)
            self.assertTrue(res["canonical"]["ready"])

            summary = st.stats(scope="demo")
            self.assertEqual(summary["tier1"]["record_count"], 2)
            self.assertEqual(summary["tier2"]["demo"]["total_events"], 2)

            hits = st.search("ridge", scope="demo")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["date_ymd"], "2026-06-16")
            self.assertEqual(hits[0]["url"], "https://example.org/ridge")

    def test_splitRaw_dryrun(self) -> None:
        """Count projected events on dry_run without creating Tier-2 ledgers."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._writeOrg(paths.rawDir("journal") / "demo" / "daily-2026.org")
            st = journal.JournalStream(paths=paths, environ={})
            st.getRaw(tz="UTC")
            dry = st.splitRaw(dry_run=True)
            self.assertTrue(dry["dry_run"])
            self.assertEqual(dry["events_upserted"], 2)
            self.assertEqual(paths.streamScopes("journal"), [])

    def test_flow_registry(self) -> None:
        """Verify StreamRegistry dynamically discovers JournalStream and Cli."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            reg = cli.StreamRegistry(paths=paths)
            found = reg.discover(refresh=True)
            self.assertIn("journal", found, sorted(found.keys()))
            self.assertEqual(found["journal"]["class_name"], "JournalStream")
            self.assertEqual(found["journal"]["cli_name"], "JournalCli")
            self.assertEqual(found["journal"]["scope_kind"], "account")
            inst = reg.instantiate("journal")
            self.assertIsInstance(inst, qs.Stream)
            self.assertEqual(inst.streamName(), "journal")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps JournalStream cleanly."""
        importlib.import_module("mxy.qs.streams.journal.JournalStream")
        self.assertTrue(isinstance(journal.JournalStream, type))


if __name__ == "__main__":
    unittest.main()
