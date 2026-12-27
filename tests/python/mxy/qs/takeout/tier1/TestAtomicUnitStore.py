#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.tier1.AtomicUnitStore."""

import gzip
import hashlib
import importlib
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

from mxy.qs.takeout import tier1  # noqa: E402  # AtomicUnitStore


class TestAtomicUnitStore(unittest.TestCase):
    """Verify AtomicUnitStore pack_shard, unit_file, and legacy fallback."""

    @staticmethod
    def _mkUnit(tag: str, utc_ts: str = "2026-12-06T20:00:00Z") -> dict:
        """Build a deterministic unit dict with 64-hex cell_sha256."""
        sha = hashlib.sha256(f"unit:{tag}".encode("utf-8")).hexdigest()
        rec = {"cell_sha256": sha, "tag": tag, "utc_ts": utc_ts}
        return {
            "content_sha256": sha,
            "record": rec,
            "utc_ts": utc_ts,
            "logical_id": f"lid:{tag}",
        }

    def test_putUnit(self) -> None:
        """Verify putUnit in pack_shard and unit_file modes deduplicates."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            u1 = self._mkUnit("alpha")

            p_store = tier1.AtomicUnitStore(base / "pack", mode="pack_shard")
            r1 = p_store.putUnit(
                u1["content_sha256"], u1["record"], utc_ts=u1["utc_ts"]
            )
            self.assertTrue(r1["novel"])
            self.assertFalse(
                p_store.putUnit(u1["content_sha256"], u1["record"])["novel"]
            )
            self.assertTrue(p_store.hasUnit(u1["content_sha256"]))

            f_store = tier1.AtomicUnitStore(base / "files", mode="unit_file")
            rf1 = f_store.putUnit(u1["content_sha256"], u1["record"])
            self.assertTrue(rf1["novel"])
            self.assertTrue(f_store.unitPath(u1["content_sha256"]).is_file())
            self.assertFalse(
                f_store.putUnit(u1["content_sha256"], u1["record"])["novel"]
            )

    def test_putBatch(self) -> None:
        """Verify putBatch reports novel and deduplicated counts in both modes."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            items = [self._mkUnit("b1"), self._mkUnit("b2")]

            for mode in ("pack_shard", "unit_file"):
                st = tier1.AtomicUnitStore(base / mode, mode=mode)
                res = st.putBatch([*items, items[0]])
                self.assertEqual(res["total"], 3)
                self.assertEqual(res["novel"], 2)
                self.assertEqual(res["deduplicated"], 1)

    def test_getUnit(self) -> None:
        """Verify getUnit reads active mode and falls back to legacy cells."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "cas"
            root.mkdir(parents=True, exist_ok=True)
            leg = self._mkUnit("legacy_only")
            leg_line = json.dumps(leg["record"]) + "\n"
            (root / "cells.jsonl.gz").write_bytes(
                gzip.compress(leg_line.encode("utf-8"))
            )

            store = tier1.AtomicUnitStore(root, mode="pack_shard")
            self.assertTrue(store.hasUnit(leg["content_sha256"]))
            got = store.getUnit(leg["content_sha256"])
            self.assertEqual(got, leg["record"])
            self.assertIsNone(store.getUnit("f" * 64))

    def test_iterUnits(self) -> None:
        """Verify iterUnits yields deduplicated union across pack and legacy."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "cas"
            root.mkdir(parents=True, exist_ok=True)
            u1 = self._mkUnit("shared")
            u2 = self._mkUnit("legacy_only")
            u3 = self._mkUnit("pack_only")

            leg_lines = (
                json.dumps(u1["record"])
                + "\n"
                + json.dumps(u2["record"])
                + "\n"
            )
            (root / "cells.jsonl.gz").write_bytes(
                gzip.compress(leg_lines.encode("utf-8"))
            )

            store = tier1.AtomicUnitStore(root, mode="pack_shard")
            store.putBatch([u1, u3])
            tags = {r["tag"] for r in store.iterUnits()}
            self.assertEqual(tags, {"shared", "legacy_only", "pack_only"})

            filtered = list(
                store.iterUnits(wanted_shas={u2["content_sha256"]})
            )
            self.assertEqual([r["tag"] for r in filtered], ["legacy_only"])

    def test_stats(self) -> None:
        """Verify stats reports pack, unit-file, and legacy status cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "cas"
            store = tier1.AtomicUnitStore(root, mode="unit_file")
            u1 = self._mkUnit("s1")
            store.putUnit(u1["content_sha256"], u1["record"])
            st = store.stats()
            self.assertEqual(st["mode"], "unit_file")
            self.assertEqual(st["unit_file_count"], 1)
            self.assertFalse(st["has_legacy_cells"])

            with self.assertRaises(ValueError):
                tier1.AtomicUnitStore(root, mode="invalid_mode")

    def test_putUnit_burst(self) -> None:
        """Verify AtomicUnitStore forwards daily_burst_count across reloads."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "burst_unit"
            store = tier1.AtomicUnitStore(
                root,
                mode="pack_shard",
                day_promote_count=1000,
                daily_burst_count=2,
            )
            u1 = self._mkUnit("ub1", "2026-12-05T08:00:00Z")
            u2 = self._mkUnit("ub2", "2026-12-05T09:00:00Z")
            u3 = self._mkUnit("ub3", "2026-12-05T10:00:00Z")

            store.putUnit(u1["content_sha256"], u1["record"], utc_ts=u1["utc_ts"])
            store.putUnit(u2["content_sha256"], u2["record"], utc_ts=u2["utc_ts"])
            self.assertEqual(store.stats()["daily_burst_count"], 2)

            reloaded = tier1.AtomicUnitStore(
                root,
                mode="pack_shard",
                day_promote_count=1000,
                daily_burst_count=2,
            )
            r3 = reloaded.putUnit(
                u3["content_sha256"], u3["record"], utc_ts=u3["utc_ts"]
            )
            self.assertEqual(
                r3["entry"]["shard_rel"],
                "packs/2026/2026-12/2026-12-05_p001.jsonl.gz",
            )
            self.assertEqual(reloaded.stats()["promoted_months"], ["2026-12"])
            self.assertEqual(
                reloaded.getUnit(u3["content_sha256"]), u3["record"]
            )

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps AtomicUnitStore cleanly."""
        importlib.import_module("mxy.qs.takeout.tier1.AtomicUnitStore")
        self.assertTrue(isinstance(tier1.AtomicUnitStore, type))


if __name__ == "__main__":
    unittest.main()
