#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.journal.Tier1Store."""

import importlib
import os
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

from mxy.qs import streams  # noqa: E402  # BaseTier1Store
from mxy.qs.streams import journal  # noqa: E402  # Tier1Store


class TestTier1Store(unittest.TestCase):
    """Verify journal Tier1Store discovery, skip, edit rescan, and grouping."""

    @staticmethod
    def _clock() -> str:
        """Return deterministic UTC ISO timestamp for watermark tests."""
        return "2026-12-23T12:00:00Z"

    @staticmethod
    def _writeOrg(target: Path, extra_line: str = "") -> Path:
        """Write a synthetic non-PII daily-2026.org fixture."""
        target.parent.mkdir(parents=True, exist_ok=True)
        body = (
            "* Days\n"
            "** Tue 2026-06-16\n"
            "- Walk\n"
            "  - 8:30am Park loop\n"
            "    See https://example.org/loop\n"
        )
        if extra_line:
            body += extra_line
        target.write_text(body, encoding="utf-8")
        return target

    def test_ingestSources(self) -> None:
        """Ingest daily-*.org files and skip unchanged files on repeat scan."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            self._writeOrg(root / "raw" / "demo" / "daily-2026.org")
            store = journal.Tier1Store(root / "cas", clock_fn=self._clock)
            self.assertIsInstance(store, streams.BaseTier1Store)

            r1 = store.ingestSources([root / "raw"], tz="UTC")
            self.assertEqual(r1["files_discovered"], 1)
            self.assertEqual(r1["files_scanned"], 1)
            self.assertEqual(r1["novel"], 1)

            r2 = store.ingestSources([root / "raw"], tz="UTC")
            self.assertEqual(r2["files_skipped"], 1)
            self.assertEqual(r2["novel"], 0)

    def test_ingestSources_edit(self) -> None:
        """Full-rescan modified org files and deduplicate unchanged entries."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            fp = self._writeOrg(root / "raw" / "demo" / "daily-2026.org")
            store = journal.Tier1Store(root / "cas", clock_fn=self._clock)
            store.ingestSources([root / "raw"], tz="UTC")

            self._writeOrg(fp, extra_line="  - 1:00pm Afternoon stretch\n")
            st = fp.stat()
            os.utime(fp, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
            r2 = store.ingestSources([root / "raw"], tz="UTC")
            self.assertEqual(r2["files_scanned"], 1)
            self.assertEqual(r2["rotated_files"], 1)
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["deduplicated"], 1)

    def test_ingestSources_dryrun(self) -> None:
        """Count novel org entries on dry_run without persisting watermarks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            self._writeOrg(root / "raw" / "demo" / "daily-2026.org")
            store = journal.Tier1Store(root / "cas", clock_fn=self._clock)
            res = store.ingestSources([root / "raw"], dry_run=True, tz="UTC")
            self.assertEqual(res["novel"], 1)
            self.assertFalse(store.watermarksPath().is_file())
            self.assertEqual(store.stats()["record_count"], 0)

    def test_recordsByScope(self) -> None:
        """Group ingested records by account scope and support scope filtering."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            self._writeOrg(root / "raw" / "alpha" / "daily-2026.org")
            self._writeOrg(root / "raw" / "beta" / "daily-2026.org")
            store = journal.Tier1Store(root / "cas", clock_fn=self._clock)
            store.ingestSources([root / "raw"], tz="UTC")

            all_scopes = store.recordsByScope()
            self.assertEqual(list(all_scopes.keys()), ["alpha", "beta"])
            self.assertEqual(len(all_scopes["alpha"]), 1)

            only_beta = store.recordsByScope(scope="beta")
            self.assertEqual(list(only_beta.keys()), ["beta"])

    def test_stats(self) -> None:
        """Report total and scope-filtered shard counts and tracked sources."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            self._writeOrg(root / "raw" / "alpha" / "daily-2026.org")
            self._writeOrg(root / "raw" / "beta" / "daily-2026.org")
            store = journal.Tier1Store(root / "cas", clock_fn=self._clock)
            store.ingestSources([root / "raw"], tz="UTC")

            full = store.stats()
            self.assertEqual(full["record_count"], 2)
            self.assertEqual(full["tracked_sources"], 2)
            self.assertEqual(full["scopes"], ["alpha", "beta"])

            filtered = store.stats(scope="alpha")
            self.assertEqual(filtered["record_count"], 1)
            self.assertEqual(filtered["tracked_sources"], 1)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps Tier1Store cleanly."""
        importlib.import_module("mxy.qs.streams.journal.Tier1Store")
        self.assertTrue(isinstance(journal.Tier1Store, type))


if __name__ == "__main__":
    unittest.main()
