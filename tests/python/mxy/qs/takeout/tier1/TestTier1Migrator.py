#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.tier1.Tier1Migrator."""

import argparse
import contextlib
import gzip
import importlib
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
from mxy.qs import takeout  # noqa: E402  # ActivityCell
from mxy.qs.takeout import tier1  # noqa: E402  # AtomicUnitStore, MutationDetector, SnapshotManifestStore, Tier1Migrator

_LT = "\x3c"
_GT = "\x3e"


class TestTier1Migrator(unittest.TestCase):
    """Verify Tier1Migrator chronological migration, parity cleanup, and CLI."""

    @staticmethod
    def _mkPaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace under a temporary directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _htmlDoc(prompt: str, ts_local: str, resp: str, cid: str) -> str:
        """Build a 1-card MyActivity.html document string."""
        ac = takeout.ActivityCell
        body = f"Prompted\xa0{prompt}{_LT}br{_GT}{ts_local}{_LT}br{_GT}{_LT}p{_GT}{resp}{_LT}/p{_GT}"
        cap = (
            f"{_LT}b{_GT}Products:{_LT}/b{_GT}{_LT}br{_GT}Gemini Apps{_LT}br{_GT}"
            f"{_LT}b{_GT}Details:{_LT}/b{_GT}{_LT}br{_GT}"
            f'{_LT}a href="https://gemini.google.com/app/{cid}"{_GT}Chat{_LT}/a{_GT}'
        )
        return (
            takeout.HtmlReader.OUTER_CELL_MARKER
            + _LT + 'div class="mdl-grid"' + _GT
            + ac.HEADER_CELL_MARKER + "Gemini Apps" + _LT + "/div" + _GT
            + ac.BODY_CELL_MARKER + body
            + ac.RIGHT_CELL_MARKER
            + ac.CAPTION_CELL_MARKER + cap
            + ac.CELL_CLOSE_TRIPLE
        )

    def _seedThreeSnapshots(self, paths: qs.Paths) -> None:
        """Seed Nov 21 HTML, Dec 1 JSON, and Dec 6 mutated JSON snapshots."""
        s1 = paths.geminiDir("wade", "20261121-090000")
        s1.mkdir(parents=True, exist_ok=True)
        (s1 / "MyActivity.html").write_text(
            self._htmlDoc(
                "Plan microgrid", "Nov 21, 2026, 9:00:00 AM MST", "Use 800 VDC.", "c01"
            ),
            encoding="utf-8",
        )

        s2 = paths.geminiDir("wade", "20261201-120000")
        s2.mkdir(parents=True, exist_ok=True)
        (s2 / "MyActivity.json").write_text(
            json.dumps(
                [
                    {
                        "header": "Gemini Apps",
                        "title": "Prompted Plan microgrid",
                        "time": "2026-11-21T16:00:00.250Z",
                        "safeHtmlItem": [{"html": f"{_LT}p{_GT}Use 800 VDC.{_LT}/p{_GT}"}],
                        "products": ["Gemini Apps"],
                        "details": [{"url": "https://gemini.google.com/app/c01"}],
                    },
                    {
                        "header": "Gemini Apps",
                        "title": "Prompted Size battery",
                        "time": "2026-12-01T12:00:00.000Z",
                        "safeHtmlItem": [{"html": f"{_LT}p{_GT}Use 20 MWh LFP.{_LT}/p{_GT}"}],
                        "products": ["Gemini Apps"],
                        "details": [{"url": "https://gemini.google.com/app/c01"}],
                    },
                ]
            ),
            encoding="utf-8",
        )

        s3 = paths.geminiDir("wade", "20261206-215946")
        s3.mkdir(parents=True, exist_ok=True)
        (s3 / "MyActivity.json").write_text(
            json.dumps(
                [
                    {
                        "header": "Gemini Apps",
                        "title": "Prompted Size battery",
                        "time": "2026-12-01T12:00:00.000Z",
                        "safeHtmlItem": [{"html": f"{_LT}ul{_GT}{_LT}li{_GT}.{_LT}/li{_GT}{_LT}/ul{_GT}"}],
                        "products": ["Gemini Apps"],
                        "details": [{"url": "https://gemini.google.com/app/c01"}],
                    }
                ]
            ),
            encoding="utf-8",
        )

    def test_discoverTargets(self) -> None:
        """Verify discoverTargets lists snapshots in chronological order."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._mkPaths(tmp)
            self._seedThreeSnapshots(paths)
            mig = tier1.Tier1Migrator(paths=paths)
            targets = mig.discoverTargets()
            self.assertEqual(
                [t["snapshot_id"] for t in targets],
                ["20261121-090000", "20261201-120000", "20261206-215946"],
            )
            self.assertEqual(targets[0]["raw_format"], "html")
            self.assertEqual(targets[1]["raw_format"], "json")

    def test_migrateLegacy(self) -> None:
        """Verify migrateLegacy copies cells.jsonl.gz into pack shards safely."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._mkPaths(tmp)
            cas_dir = paths.streamCasDir(qs.Paths.STREAM_GEMINI)
            cas_dir.mkdir(parents=True, exist_ok=True)
            c1 = takeout.ActivityCell.fromJsonItem(
                {
                    "header": "Gemini Apps",
                    "title": "Prompted Legacy item",
                    "time": "2026-11-20T10:00:00.000Z",
                }
            )
            line = json.dumps(c1.toRecordDict()) + "\n"
            (cas_dir / "cells.jsonl.gz").write_bytes(
                gzip.compress(line.encode("utf-8"))
            )

            mig = tier1.Tier1Migrator(paths=paths)
            dry = mig.migrateLegacy(dry_run=True)
            self.assertTrue(dry["legacy_present"])
            self.assertEqual(dry["novel_records"], 1)

            live = mig.migrateLegacy(dry_run=False)
            self.assertEqual(live["novel_records"], 1)
            again = mig.migrateLegacy(dry_run=False)
            self.assertEqual(again["novel_records"], 0)
            self.assertEqual(again["deduplicated_records"], 1)

    def test_migrateSnapshot(self) -> None:
        """Verify migrateSnapshot writes v2 manifest, checks parity, and unlinks."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._mkPaths(tmp)
            self._seedThreeSnapshots(paths)
            mig = tier1.Tier1Migrator(paths=paths)

            res = mig.migrateSnapshot("wade", "20261121-090000", delete_raw=True)
            self.assertTrue(res["parity_ok"])
            self.assertTrue(res["raw_deleted"])
            self.assertGreater(res["bytes_reclaimed"], 0)
            s1_dir = paths.geminiDir("wade", "20261121-090000")
            self.assertFalse((s1_dir / "MyActivity.html").exists())
            m = tier1.SnapshotManifestStore.readManifest(
                s1_dir / "MyActivity.manifest.json.gz"
            )
            self.assertTrue(m["deleted_raw_monolith"])
            self.assertEqual(m["schema_version"], 2)

    def test_migrateAll(self) -> None:
        """Verify migrateAll handles upgrades, mutations, dry-run, and cleanup."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._mkPaths(tmp)
            self._seedThreeSnapshots(paths)
            mig = tier1.Tier1Migrator(
                paths=paths, clock_fn=lambda: "2026-12-18T02:10:00Z"
            )

            dry = mig.migrateAll(dry_run=True)
            self.assertEqual(dry["snapshots_processed"], 3)
            self.assertEqual(dry["raw_deleted_count"], 0)
            self.assertGreater(dry["reclaimable_bytes"], 0)
            self.assertTrue(
                (paths.geminiDir("wade", "20261121-090000") / "MyActivity.html").is_file()
            )

            live = mig.migrateAll(dry_run=False, delete_raw=True)
            self.assertEqual(live["snapshots_processed"], 3)
            self.assertEqual(live["format_upgrades"], 1)
            self.assertEqual(live["mutations_detected"], 1)
            self.assertEqual(live["raw_deleted_count"], 3)
            self.assertGreater(live["bytes_reclaimed"], 0)

            det = tier1.MutationDetector(paths.streamCasDir(qs.Paths.STREAM_GEMINI))
            muts = det.loadMutations()
            self.assertEqual(len(muts), 1)
            self.assertEqual(muts[0]["mutation_kind"], "citation_redaction")

    def test_migrateAll_keep(self) -> None:
        """Verify delete_raw=False preserves raw MyActivity monoliths."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._mkPaths(tmp)
            self._seedThreeSnapshots(paths)
            mig = tier1.Tier1Migrator(paths=paths)
            res = mig.migrateAll(delete_raw=False)
            self.assertEqual(res["raw_deleted_count"], 0)
            self.assertTrue(
                (paths.geminiDir("wade", "20261206-215946") / "MyActivity.json").is_file()
            )

    def test_runCli(self) -> None:
        """Verify migrate-tier1 CLI supports --dry-run and --json output."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._mkPaths(tmp)
            self._seedThreeSnapshots(paths)
            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="cmd")
            tier1.Tier1Migrator.configureParser(sub)
            ns = parser.parse_args(
                ["migrate-tier1", "--dry-run", "--quiet", "--json"]
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = tier1.Tier1Migrator.runCli(paths, ns)
            self.assertEqual(rc, 0)
            parsed = json.loads(buf.getvalue())
            self.assertTrue(parsed["dry_run"])
            self.assertEqual(parsed["snapshots_processed"], 3)

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps Tier1Migrator cleanly."""
        importlib.import_module("mxy.qs.takeout.tier1.Tier1Migrator")
        self.assertTrue(isinstance(tier1.Tier1Migrator, type))


if __name__ == "__main__":
    unittest.main()
