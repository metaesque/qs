#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.chrome.Tier1Store."""

import importlib
import json
from pathlib import Path
import sys
import tempfile
from typing import List
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[6]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import takeout  # noqa: E402  # ProgressReporter
from mxy.qs.takeout import chrome, tier1  # noqa: E402  # Tier1Store, SnapshotManifestStore


class TestTier1Store(unittest.TestCase):
    """Single-SUT tests for Chrome Takeout Tier-1 shards and verified pruning."""

    @staticmethod
    def _tag(name: str, attrs: str = "", close: bool = False) -> str:
        """Assemble an HTML tag cleanly for synthetic bookmark fixtures."""
        prefix = "</" if close else "<"
        body = f"{name} {attrs}".strip() if attrs and not close else name
        return f"{prefix}{body}>"

    @classmethod
    def _seedChromeDir(cls, chrome_dir: Path) -> Path:
        """Populate Takeout/Chrome with History, Bookmarks, Extensions, Sync."""
        chrome_dir.mkdir(parents=True, exist_ok=True)
        hist = {
            "Browser History": [
                {
                    "url": "https://www.google.com/search?q=alberta+solar&rapt=sec1",
                    "title": "Alberta Solar",
                    "page_transition": "GENERATED",
                    "client_id": "cid1",
                    "time_usec": 1766156400000000,
                },
                {
                    "url": "https://sqlite.org/wal.html",
                    "title": "SQLite WAL",
                    "page_transition": "TYPED",
                    "client_id": "cid1",
                    "time_usec": 1768834800000000,
                },
            ]
        }
        (chrome_dir / "History.json").write_text(
            json.dumps(hist), encoding="utf-8"
        )
        t = cls._tag
        bmk_lines = [
            "<!DOCTYPE NETSCAPE-Bookmark-file-1>",
            t("DL"),
            f"{t('DT')}{t('H3')}Work{t('H3', close=True)}",
            t("DL"),
            (
                f"{t('DT')}{t('A', 'HREF=\"https://example.org/doc?token=b1\" ADD_DATE=\"1766156400\"')}"
                f"Doc Link{t('A', close=True)}"
            ),
            t("DL", close=True),
            t("DL", close=True),
        ]
        (chrome_dir / "Bookmarks.html").write_text(
            "\n".join(bmk_lines) + "\n", encoding="utf-8"
        )
        exts = {
            "Extensions": [
                {
                    "id": "ext-ublock",
                    "name": "uBlock Origin",
                    "version": "1.60.0",
                    "enabled": True,
                    "update_url": "https://clients2.google.com/crx?token=e1",
                }
            ]
        }
        (chrome_dir / "Extensions.json").write_text(
            json.dumps(exts), encoding="utf-8"
        )
        sync = {
            "Preferences": [
                {"name": "browser.home", "value": "true"},
                {"name": "sync.oauth_token", "value": "secret_sync_tok"},
            ]
        }
        (chrome_dir / "SyncSettings.json").write_text(
            json.dumps(sync), encoding="utf-8"
        )
        return chrome_dir

    def test_manifestPathFor(self) -> None:
        """Resolve chrome.manifest.json.gz inside the Chrome directory."""
        p = Path("/tmp/Takeout/Chrome")
        self.assertEqual(
            chrome.Tier1Store.manifestPathFor(p).name,
            "chrome.manifest.json.gz",
        )

    def test_discoverSources(self) -> None:
        """Locate all four Chrome Takeout source files cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            c_dir = self._seedChromeDir(Path(tmp).resolve() / "Chrome")
            found = chrome.Tier1Store.discoverSources(c_dir)
            self.assertEqual(found["history"], c_dir / "History.json")
            self.assertEqual(found["bookmarks"], c_dir / "Bookmarks.html")
            self.assertEqual(found["extensions"], c_dir / "Extensions.json")
            self.assertEqual(found["sync_settings"], c_dir / "SyncSettings.json")

    def test_compactDir(self) -> None:
        """Stream all 4 files into UTC-Month shards with OAuth scrubbing."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = self._seedChromeDir(root / "Takeout" / "Chrome")
            lines: List[str] = []
            rep = takeout.ProgressReporter(
                sink_fn=lines.append,
                clock_fn=lambda: 100.0,
                every_entries=1,
                min_interval_sec=0.0,
            )
            t1 = chrome.Tier1Store(root / "stream_cas")
            res = t1.compactDir(
                c_dir,
                account="wade",
                snapshot_id="20251219-150000",
                prune_raw=False,
                progress=rep,
            )
            self.assertEqual(res["status"], "compacted")
            self.assertTrue(res["parity_ok"])
            self.assertEqual(res["total_records"], 6)
            self.assertEqual(res["novel_records"], 6)
            self.assertEqual(res["dedup_records"], 0)
            self.assertFalse(res["deleted_raw_monolith"])
            self.assertGreater(res["reclaimable_bytes"], 0)
            self.assertTrue((c_dir / "History.json").is_file())
            self.assertGreaterEqual(len(lines), 6)

            st = t1.stats()
            self.assertEqual(st["granularity"], "month")
            self.assertIn("packs/2025/2025-12_p001.jsonl.gz", st["shards"])
            self.assertIn("packs/2026/2026-01_p001.jsonl.gz", st["shards"])

    def test_compactDir_prune(self) -> None:
        """Delete raw monoliths only after 100% read-back shard verification."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = self._seedChromeDir(root / "Takeout" / "Chrome")
            t1 = chrome.Tier1Store(root / "stream_cas")
            res = t1.compactDir(
                c_dir,
                account="wade",
                snapshot_id="20251219-150000",
                prune_raw=True,
            )
            self.assertTrue(res["parity_ok"])
            self.assertTrue(res["deleted_raw_monolith"])
            self.assertGreater(res["reclaimed_bytes"], 0)
            self.assertEqual(
                set(res["pruned_files"]),
                {
                    "History.json",
                    "Bookmarks.html",
                    "Extensions.json",
                    "SyncSettings.json",
                },
            )
            for fname in res["pruned_files"]:
                self.assertFalse((c_dir / fname).exists())
            manifest = tier1.SnapshotManifestStore.readManifest(
                res["manifest_path"]
            )
            self.assertTrue(manifest["deleted_raw_monolith"])

            again = t1.compactDir(c_dir, account="wade", prune_raw=True)
            self.assertEqual(again["status"], "already_compacted")
            self.assertTrue(again["parity_ok"])

    def test_compactDir_dryrun(self) -> None:
        """Report reclaimable_bytes without writing shards or deleting files."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = self._seedChromeDir(root / "Takeout" / "Chrome")
            t1 = chrome.Tier1Store(root / "stream_cas")
            res = t1.compactDir(
                c_dir,
                account="wade",
                snapshot_id="20251219-150000",
                prune_raw=True,
                dry_run=True,
            )
            self.assertEqual(res["status"], "dry_run")
            self.assertEqual(res["total_records"], 6)
            self.assertGreater(res["reclaimable_bytes"], 0)
            self.assertFalse(res["deleted_raw_monolith"])
            self.assertTrue((c_dir / "History.json").is_file())
            self.assertFalse(Path(res["manifest_path"]).exists())
            self.assertEqual(t1.stats()["record_count"], 0)

    def test_compactDir_dedup(self) -> None:
        """Deduplicate identical records 100% across overlapping snapshots."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            s1 = self._seedChromeDir(root / "s1" / "Chrome")
            s2 = self._seedChromeDir(root / "s2" / "Chrome")
            t1 = chrome.Tier1Store(root / "stream_cas")
            r1 = t1.compactDir(s1, account="wade", snapshot_id="20251219")
            r2 = t1.compactDir(s2, account="wade", snapshot_id="20251220")
            self.assertEqual(r1["novel_records"], 6)
            self.assertEqual(r2["novel_records"], 0)
            self.assertEqual(r2["dedup_records"], 6)

    def test_verifyManifest(self) -> None:
        """Pass on intact shards and fail closed when stored payloads are tampered."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = self._seedChromeDir(root / "Chrome")
            t1 = chrome.Tier1Store(root / "stream_cas")
            comp = t1.compactDir(c_dir, account="wade", snapshot_id="20251219")
            m_path = Path(comp["manifest_path"])
            ok = t1.verifyManifest(m_path, expected_count=6)
            self.assertTrue(ok["ok"])
            self.assertEqual(ok["verified_count"], 6)

            records = list(t1.iterManifest(m_path))
            bad_store = chrome.Tier1Store(root / "bad_cas")
            tampered = dict(records[0])
            tampered["title"] = "TAMPERED"
            bad_store.shard.putRecord(
                tampered["content_sha256"],
                tampered,
                utc_ts=tampered["timestamp_utc"],
            )
            for rec in records[1:]:
                bad_store.shard.putRecord(
                    rec["content_sha256"],
                    rec,
                    utc_ts=rec.get("timestamp_utc") or "2025-12-19T00:00:00Z",
                )
            fail = bad_store.verifyManifest(m_path, expected_count=6)
            self.assertFalse(fail["ok"])
            self.assertEqual(len(fail["digest_mismatches"]), 1)

    def test_iterManifest(self) -> None:
        """Yield stored records in manifest order and filter by record_kind."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = self._seedChromeDir(root / "Chrome")
            t1 = chrome.Tier1Store(root / "stream_cas")
            comp = t1.compactDir(c_dir, account="wade", snapshot_id="20251219")
            m_path = Path(comp["manifest_path"])
            hist = list(
                t1.iterManifest(
                    m_path, record_kind=chrome.ChromeHistoryStreamer.RECORD_KIND
                )
            )
            self.assertEqual(len(hist), 2)
            self.assertFalse("sec1" in hist[0]["url"])

            bmk = list(
                t1.iterManifest(
                    m_path, record_kind=chrome.BookmarksHtmlParser.RECORD_KIND
                )
            )
            self.assertEqual(len(bmk), 1)
            self.assertFalse("b1" in bmk[0]["url"])

    def test_iterRecords(self) -> None:
        """Filter pack-shard records by kind and read single records by SHA."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = self._seedChromeDir(root / "Chrome")
            t1 = chrome.Tier1Store(root / "stream_cas")
            t1.compactDir(c_dir, account="wade", snapshot_id="20251219")
            exts = list(
                t1.iterRecords(record_kind=chrome.ChromeMetaParser.KIND_EXTENSION)
            )
            self.assertEqual(len(exts), 1)
            got = t1.readBySha(exts[0]["content_sha256"])
            self.assertIsNotNone(got)
            assert got is not None
            self.assertEqual(got["extension_id"], "ext-ublock")

    def test_reconstructDir(self) -> None:
        """Verify and rebuild parseable Chrome Takeout files from pack shards."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = self._seedChromeDir(root / "Chrome")
            t1 = chrome.Tier1Store(root / "stream_cas")
            comp = t1.compactDir(
                c_dir, account="wade", snapshot_id="20251219", prune_raw=True
            )
            m_path = Path(comp["manifest_path"])

            ver = t1.reconstructDir(m_path, verify_only=True)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["counts"]["history"], 2)
            self.assertEqual(ver["counts"]["bookmarks"], 1)

            out_dir = root / "rebuilt"
            reb = t1.reconstructDir(m_path, output_dir=out_dir)
            self.assertTrue(reb["ok"])
            re_hist = list(
                chrome.ChromeHistoryStreamer.iterFile(out_dir / "History.json")
            )
            self.assertEqual(len(re_hist), 2)
            re_bmk = list(
                chrome.BookmarksHtmlParser.iterFile(out_dir / "Bookmarks.html")
            )
            self.assertEqual(len(re_bmk), 1)
            self.assertTrue((out_dir / "Extensions.json").is_file())
            self.assertTrue((out_dir / "SyncSettings.json").is_file())

    def test_stats(self) -> None:
        """Report pack-shard record counts, shard count, and compressed bytes."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            c_dir = self._seedChromeDir(root / "Chrome")
            t1 = chrome.Tier1Store(root / "stream_cas")
            t1.compactDir(c_dir, account="wade", snapshot_id="20251219")
            st = t1.stats()
            self.assertEqual(st["record_count"], 6)
            self.assertGreaterEqual(st["shard_count"], 2)
            self.assertGreater(st["compressed_bytes"], 0)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps Tier1Store cleanly."""
        importlib.import_module("mxy.qs.takeout.chrome.Tier1Store")
        self.assertTrue(isinstance(chrome.Tier1Store, type))


if __name__ == "__main__":
    unittest.main()
