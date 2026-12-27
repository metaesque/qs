#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.tier1.SeekablePackShard."""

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

from mxy.qs.takeout import tier1  # noqa: E402  # SeekablePackShard


class TestSeekablePackShard(unittest.TestCase):
    """Verify SeekablePackShard O(1) seeks, rollover, day promotion, and dedup."""

    @staticmethod
    def _mkItem(tag: str, utc_ts: str, logical_id: str = "") -> dict:
        """Build a deterministic test record with 64-hex content_sha256."""
        rec = {
            "tag": tag,
            "payload": f"content-{tag}-" + ("abcdefghij" * 20),
            "utc_ts": utc_ts,
        }
        sha = hashlib.sha256(
            json.dumps(rec, sort_keys=True).encode("utf-8")
        ).hexdigest()
        rec["cell_sha256"] = sha
        return {
            "content_sha256": sha,
            "record": rec,
            "utc_ts": utc_ts,
            "logical_id": logical_id or f"log:{tag}",
        }

    def test_putRecord(self) -> None:
        """Verify putRecord stores novel frames and deduplicates repeats."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "stream_cas"
            store = tier1.SeekablePackShard(root)
            item = self._mkItem("r1", "2026-12-06T21:58:18.994Z")

            r1 = store.putRecord(
                item["content_sha256"],
                item["record"],
                utc_ts=item["utc_ts"],
                logical_id=item["logical_id"],
            )
            self.assertTrue(r1["novel"])
            self.assertEqual(r1["status"], "stored")
            self.assertEqual(
                r1["entry"]["shard_rel"], "packs/2026/2026-12_p001.jsonl.gz"
            )
            self.assertTrue(store.hasSha(item["content_sha256"]))

            r2 = store.putRecord(
                item["content_sha256"],
                item["record"],
                utc_ts=item["utc_ts"],
                logical_id=item["logical_id"],
            )
            self.assertFalse(r2["novel"])
            self.assertEqual(r2["status"], "deduplicated")
            self.assertEqual(r2["entry"], r1["entry"])
            self.assertEqual(store.stats()["record_count"], 1)

    def test_putBatch(self) -> None:
        """Verify putBatch deduplicates and rolls over shard parts on size cap."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "stream_cas"
            store = tier1.SeekablePackShard(
                root,
                max_shard_bytes=300,
                day_promote_bytes=10_000_000,
                day_promote_count=1000,
            )
            items = [
                self._mkItem(f"b{i}", "2026-11-21T10:00:00Z")
                for i in range(5)
            ]
            res = store.putBatch([*items, items[0], items[2]])
            self.assertEqual(res["total"], 7)
            self.assertEqual(res["novel"], 5)
            self.assertEqual(res["deduplicated"], 2)

            st = store.stats()
            self.assertGreaterEqual(st["shard_count"], 2)
            self.assertIn("packs/2026/2026-11_p001.jsonl.gz", st["shards"])
            self.assertIn("packs/2026/2026-11_p002.jsonl.gz", st["shards"])

    def test_readBySha(self) -> None:
        """Verify O(1) random-access readBySha across reloaded store instances."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "stream_cas"
            store = tier1.SeekablePackShard(root)
            items = [
                self._mkItem("k1", "2026-11-21T09:00:00Z"),
                self._mkItem("k2", "2026-12-01T12:00:00Z"),
                self._mkItem("k3", "2026-12-06T21:58:18Z"),
            ]
            store.putBatch(items)

            reloaded = tier1.SeekablePackShard(root)
            for item in reversed(items):
                got = reloaded.readBySha(item["content_sha256"])
                self.assertEqual(got, item["record"])
            self.assertIsNone(reloaded.readBySha("0" * 64))

    def test_readFrame(self) -> None:
        """Verify readFrame rejects traversal paths and invalid spans cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "stream_cas"
            store = tier1.SeekablePackShard(root)
            item = self._mkItem("f1", "2026-12-06T10:00:00Z")
            entry = store.putRecord(
                item["content_sha256"], item["record"], utc_ts=item["utc_ts"]
            )["entry"]

            got = store.readFrame(
                entry["shard_rel"], entry["offset"], entry["length"]
            )
            self.assertEqual(got["tag"], "f1")

            for bad_rel in ("../outside.gz", "/etc/passwd", "a\\b.gz"):
                with self.assertRaises(ValueError):
                    store.readFrame(bad_rel, 0, 10)
            with self.assertRaises(ValueError):
                store.readFrame(entry["shard_rel"], -1, 10)
            with self.assertRaises(FileNotFoundError):
                store.readFrame("packs/2026/missing.jsonl.gz", 0, 10)

    def test_iterRecords(self) -> None:
        """Verify iterRecords filtering and native multi-member gzip reading."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "stream_cas"
            store = tier1.SeekablePackShard(root)
            i1 = self._mkItem("m1", "2026-12-01T08:00:00Z")
            i2 = self._mkItem("m2", "2026-12-01T09:00:00Z")
            i3 = self._mkItem("m3", "2026-12-01T10:00:00Z")
            store.putBatch([i1, i2, i3])

            subset = list(
                store.iterRecords(
                    wanted_shas={i1["content_sha256"], i3["content_sha256"]}
                )
            )
            self.assertEqual([r["tag"] for r in subset], ["m1", "m3"])

            shard_p = root / "packs" / "2026" / "2026-12_p001.jsonl.gz"
            with gzip.open(shard_p, "rt", encoding="utf-8") as gzf:
                raw_tags = [json.loads(line)["tag"] for line in gzf]
            self.assertEqual(raw_tags, ["m1", "m2", "m3"])

    def test_stats(self) -> None:
        """Verify auto UTC-Day promotion and explicit day granularity."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "auto_day"
            store = tier1.SeekablePackShard(
                root,
                max_shard_bytes=65536,
                day_promote_bytes=10_000_000,
                day_promote_count=2,
                granularity="auto",
            )
            i1 = self._mkItem("d1", "2026-12-01T01:00:00Z")
            i2 = self._mkItem("d2", "2026-12-01T02:00:00Z")
            i3 = self._mkItem("d3", "2026-12-02T03:00:00Z")
            store.putBatch([i1, i2, i3])

            st = store.stats()
            self.assertEqual(st["promoted_months"], ["2026-12"])
            self.assertIn("packs/2026/2026-12_p001.jsonl.gz", st["shards"])
            self.assertIn(
                "packs/2026/2026-12/2026-12-02_p001.jsonl.gz", st["shards"]
            )

            day_store = tier1.SeekablePackShard(
                Path(tmp).resolve() / "explicit_day", granularity="day"
            )
            r = day_store.putRecord(
                i1["content_sha256"], i1["record"], utc_ts=i1["utc_ts"]
            )
            self.assertEqual(
                r["entry"]["shard_rel"],
                "packs/2026/2026-12/2026-12-01_p001.jsonl.gz",
            )

    def test_putRecord_burst(self) -> None:
        """Verify daily_burst_count promotes UTC-Day shards across reloads."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "burst_cas"
            store = tier1.SeekablePackShard(
                root,
                day_promote_bytes=10_000_000,
                day_promote_count=1000,
                granularity="auto",
                daily_burst_count=2,
            )
            i1 = self._mkItem("db1", "2026-12-01T01:00:00Z")
            i2 = self._mkItem("db2", "2026-12-01T02:00:00Z")
            i3 = self._mkItem("db3", "2026-12-01T03:00:00Z")
            i4 = self._mkItem("db4", "2026-12-02T04:00:00Z")

            r1 = store.putRecord(
                i1["content_sha256"], i1["record"], utc_ts=i1["utc_ts"]
            )
            r2 = store.putRecord(
                i2["content_sha256"], i2["record"], utc_ts=i2["utc_ts"]
            )
            self.assertEqual(
                r1["entry"]["shard_rel"], "packs/2026/2026-12_p001.jsonl.gz"
            )
            self.assertEqual(
                r2["entry"]["shard_rel"], "packs/2026/2026-12_p001.jsonl.gz"
            )
            self.assertEqual(store.stats()["daily_burst_count"], 2)

            reloaded = tier1.SeekablePackShard(
                root,
                day_promote_bytes=10_000_000,
                day_promote_count=1000,
                granularity="auto",
                daily_burst_count=2,
            )
            r3 = reloaded.putRecord(
                i3["content_sha256"], i3["record"], utc_ts=i3["utc_ts"]
            )
            self.assertEqual(
                r3["entry"]["shard_rel"],
                "packs/2026/2026-12/2026-12-01_p001.jsonl.gz",
            )
            self.assertEqual(reloaded.stats()["promoted_months"], ["2026-12"])

            reloaded2 = tier1.SeekablePackShard(
                root,
                day_promote_bytes=10_000_000,
                day_promote_count=1000,
                granularity="auto",
                daily_burst_count=2,
            )
            r4 = reloaded2.putRecord(
                i4["content_sha256"], i4["record"], utc_ts=i4["utc_ts"]
            )
            self.assertEqual(
                r4["entry"]["shard_rel"],
                "packs/2026/2026-12/2026-12-02_p001.jsonl.gz",
            )
            for item in (i1, i2, i3, i4):
                self.assertEqual(
                    reloaded2.readBySha(item["content_sha256"]), item["record"]
                )
            default_st = tier1.SeekablePackShard(Path(tmp).resolve() / "def")
            self.assertNotIn("daily_burst_count", default_st.stats())

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps SeekablePackShard cleanly."""
        importlib.import_module("mxy.qs.takeout.tier1.SeekablePackShard")
        self.assertTrue(isinstance(tier1.SeekablePackShard, type))


if __name__ == "__main__":
    unittest.main()
