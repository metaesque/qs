#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.tier1.SnapshotManifestStore."""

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

from mxy.qs import takeout  # noqa: E402  # ActivityCell
from mxy.qs.takeout import tier1  # noqa: E402  # AtomicUnitStore, SnapshotManifestStore


class TestSnapshotManifestStore(unittest.TestCase):
    """Verify v2 manifests, parity gates, incremental deltas, and replay."""

    @staticmethod
    def _mkCell(prompt: str, ts: str, cid: str = "c1") -> takeout.ActivityCell:
        """Construct a deterministic JSON ActivityCell fixture."""
        return takeout.ActivityCell.fromJsonItem(
            {
                "header": "Gemini Apps",
                "title": f"Prompted {prompt}",
                "time": ts,
                "details": [{"url": f"https://gemini.google.com/app/{cid}"}],
                "safeHtmlItem": [{"html": f"Resp {prompt}"}],
            }
        )

    def test_buildPayload(self) -> None:
        """Verify buildPayload populates v2 schema fields and preserves v1 keys."""
        c1 = self._mkCell("One", "2026-12-01T10:00:00.000Z")
        payload = tier1.SnapshotManifestStore.buildPayload(
            account="wade",
            snapshot_id="20261201-100000",
            source_filename="MyActivity.json",
            source_format="json",
            source_size_bytes=512,
            source_sha256="a" * 64,
            ordered_shas=[c1.cell_sha256, c1.cell_sha256],
            ordered_logical_ids=["lid1", "lid1"],
            novel_count=1,
            dedup_count=1,
            mutation_count=0,
        )
        self.assertEqual(payload["schema_version"], 2)
        self.assertEqual(payload["cell_count"], 2)
        self.assertEqual(payload["unique_cell_count"], 1)
        self.assertEqual(payload["ordered_logical_ids"], ["lid1", "lid1"])
        self.assertFalse(payload["deleted_raw_monolith"])

    def test_writeManifest(self) -> None:
        """Verify writeManifest and readManifest round-trip atomically."""
        with tempfile.TemporaryDirectory() as tmp:
            m_path = Path(tmp).resolve() / "MyActivity.manifest.json.gz"
            c1 = self._mkCell("WriteCheck", "2026-12-01T11:00:00.000Z")
            payload = tier1.SnapshotManifestStore.buildPayload(
                account="wade",
                snapshot_id="s1",
                source_filename="MyActivity.json",
                source_format="json",
                source_size_bytes=128,
                source_sha256="b" * 64,
                ordered_shas=[c1.cell_sha256],
            )
            tier1.SnapshotManifestStore.writeManifest(m_path, payload)
            loaded = tier1.SnapshotManifestStore.readManifest(m_path)
            self.assertEqual(loaded["ordered_cell_sha256s"], [c1.cell_sha256])
            self.assertEqual(loaded["schema_version"], 2)

            with self.assertRaises(FileNotFoundError):
                tier1.SnapshotManifestStore.readManifest(
                    Path(tmp).resolve() / "absent.gz"
                )

    def test_verifyParity(self) -> None:
        """Verify verifyParity passes on intact units and fails on missing ones."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            store = tier1.AtomicUnitStore(base / "cas", mode="pack_shard")
            c1 = self._mkCell("Alpha", "2026-12-01T10:00:00.000Z")
            c2 = self._mkCell("Beta", "2026-12-01T10:05:00.000Z")
            store.putUnit(c1.cell_sha256, c1.toRecordDict(), utc_ts=c1.json_time)
            store.putUnit(c2.cell_sha256, c2.toRecordDict(), utc_ts=c2.json_time)

            m_path = base / "MyActivity.manifest.json.gz"
            payload = tier1.SnapshotManifestStore.buildPayload(
                account="wade",
                snapshot_id="s1",
                source_filename="MyActivity.json",
                source_format="json",
                source_size_bytes=300,
                source_sha256="c" * 64,
                ordered_shas=[c1.cell_sha256, c2.cell_sha256],
            )
            tier1.SnapshotManifestStore.writeManifest(m_path, payload)

            ok_res = tier1.SnapshotManifestStore.verifyParity(
                m_path, store, expected_count=2
            )
            self.assertTrue(ok_res["ok"])
            self.assertEqual(ok_res["verified_count"], 2)

            bad_m = base / "bad.manifest.json.gz"
            bad_payload = tier1.SnapshotManifestStore.buildPayload(
                account="wade",
                snapshot_id="s2",
                source_filename="MyActivity.json",
                source_format="json",
                source_size_bytes=300,
                source_sha256="d" * 64,
                ordered_shas=[c1.cell_sha256, "9" * 64],
            )
            tier1.SnapshotManifestStore.writeManifest(bad_m, bad_payload)
            fail_res = tier1.SnapshotManifestStore.verifyParity(bad_m, store)
            self.assertFalse(fail_res["ok"])
            self.assertEqual(fail_res["missing_shas"], ["9" * 64])

    def test_verifyParity_mismatch(self) -> None:
        """Verify verifyParity detects tampered payload digest mismatch."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            store = tier1.AtomicUnitStore(base / "cas", mode="unit_file")
            c1 = self._mkCell("Original", "2026-12-01T10:00:00.000Z")
            tampered = c1.toRecordDict()
            tampered["json_title"] = "Prompted Tampered"
            store.putUnit(c1.cell_sha256, tampered)

            m_path = base / "tampered.manifest.json.gz"
            payload = tier1.SnapshotManifestStore.buildPayload(
                account="wade",
                snapshot_id="s_tamp",
                source_filename="MyActivity.json",
                source_format="json",
                source_size_bytes=100,
                source_sha256="e" * 64,
                ordered_shas=[c1.cell_sha256],
            )
            tier1.SnapshotManifestStore.writeManifest(m_path, payload)
            res = tier1.SnapshotManifestStore.verifyParity(m_path, store)
            self.assertFalse(res["ok"])
            self.assertEqual(len(res["digest_mismatches"]), 1)

    def test_computeDelta(self) -> None:
        """Verify computeDelta isolates novel SHAs and mutated logical IDs."""
        m1 = {
            "ordered_cell_sha256s": ["a" * 64, "b" * 64],
            "ordered_logical_ids": ["lid1", "lid2"],
        }
        m2 = {
            "ordered_cell_sha256s": ["a" * 64, "b2" + ("0" * 62), "c" * 64],
            "ordered_logical_ids": ["lid1", "lid2", "lid3"],
        }
        delta = tier1.SnapshotManifestStore.computeDelta(m2, [m1])
        self.assertEqual(delta["unchanged_count"], 1)
        self.assertEqual(delta["novel_count"], 2)
        self.assertEqual(
            delta["novel_shas"], ["b2" + ("0" * 62), "c" * 64]
        )
        self.assertEqual(delta["mutated_logical_ids"], ["lid2"])

    def test_markRawDeleted(self) -> None:
        """Verify markRawDeleted updates deleted_raw_monolith flag on disk."""
        with tempfile.TemporaryDirectory() as tmp:
            m_path = Path(tmp).resolve() / "MyActivity.manifest.json.gz"
            payload = tier1.SnapshotManifestStore.buildPayload(
                account="wade",
                snapshot_id="s1",
                source_filename="MyActivity.json",
                source_format="json",
                source_size_bytes=10,
                source_sha256="f" * 64,
                ordered_shas=[],
            )
            tier1.SnapshotManifestStore.writeManifest(m_path, payload)
            updated = tier1.SnapshotManifestStore.markRawDeleted(m_path, True)
            self.assertTrue(updated["deleted_raw_monolith"])
            reloaded = tier1.SnapshotManifestStore.readManifest(m_path)
            self.assertTrue(reloaded["deleted_raw_monolith"])

    def test_iterCells(self) -> None:
        """Verify iterCells replays ActivityCells in exact manifest order."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            store = tier1.AtomicUnitStore(base / "cas", mode="pack_shard")
            c1 = self._mkCell("First", "2026-12-01T10:00:00.000Z")
            c2 = self._mkCell("Second", "2026-12-01T10:01:00.000Z")
            store.putUnit(c1.cell_sha256, c1.toRecordDict(), utc_ts=c1.json_time)
            store.putUnit(c2.cell_sha256, c2.toRecordDict(), utc_ts=c2.json_time)

            m_path = base / "MyActivity.manifest.json.gz"
            payload = tier1.SnapshotManifestStore.buildPayload(
                account="wade",
                snapshot_id="s1",
                source_filename="MyActivity.json",
                source_format="json",
                source_size_bytes=200,
                source_sha256="1" * 64,
                ordered_shas=[c2.cell_sha256, c1.cell_sha256],
            )
            tier1.SnapshotManifestStore.writeManifest(m_path, payload)
            replayed = list(
                tier1.SnapshotManifestStore.iterCells(m_path, store)
            )
            self.assertEqual(
                [c.json_title for c in replayed],
                ["Prompted Second", "Prompted First"],
            )

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps SnapshotManifestStore cleanly."""
        importlib.import_module("mxy.qs.takeout.tier1.SnapshotManifestStore")
        self.assertTrue(isinstance(tier1.SnapshotManifestStore, type))


if __name__ == "__main__":
    unittest.main()
