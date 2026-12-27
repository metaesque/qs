#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.chrome.Tier1Store."""

import datetime
import importlib
from pathlib import Path
import sqlite3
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

from mxy.qs import takeout  # noqa: E402  # ProgressReporter
from mxy.qs.streams import chrome  # noqa: E402  # HistoryReader, Tier1Store


class TestTier1Store(unittest.TestCase):
    """Verify Chrome Tier-1 UTC-month shards, profile watermarks, and rotation."""

    @staticmethod
    def _clock() -> str:
        """Return deterministic UTC ISO timestamp for watermark tests."""
        return "2026-12-19T18:00:00Z"

    @staticmethod
    def _webkitUs(iso_utc: str) -> int:
        """Convert UTC ISO timestamp string to Chrome WebKit microseconds."""
        dt = datetime.datetime.fromisoformat(iso_utc.replace("Z", "+00:00"))
        return int(round(dt.timestamp() * 1_000_000)) + chrome.HistoryReader.WEBKIT_EPOCH_OFFSET_US

    @classmethod
    def _writeDb(cls, db_path: Path, rows: list) -> None:
        """Create or overwrite a Chromium History SQLite DB from visit tuples."""
        db_path.parent.mkdir(parents=True, exist_ok=True)
        if db_path.exists():
            db_path.unlink()
        conn = sqlite3.connect(str(db_path))
        conn.executescript(
            """
            CREATE TABLE urls (
                id INTEGER PRIMARY KEY,
                url LONGVARCHAR,
                title LONGVARCHAR,
                visit_count INTEGER DEFAULT 1,
                typed_count INTEGER DEFAULT 0,
                hidden INTEGER DEFAULT 0
            );
            CREATE TABLE visits (
                id INTEGER PRIMARY KEY,
                url INTEGER NOT NULL,
                visit_time INTEGER NOT NULL,
                from_visit INTEGER DEFAULT 0,
                transition INTEGER DEFAULT 0,
                visit_duration INTEGER DEFAULT 0
            );
            """
        )
        for vid, url, title, iso_utc, dur_us in rows:
            conn.execute(
                "INSERT INTO urls(id, url, title) VALUES (?, ?, ?)",
                (vid, url, title),
            )
            conn.execute(
                "INSERT INTO visits(id, url, visit_time, transition, visit_duration) "
                "VALUES (?, ?, ?, 1, ?)",
                (vid, vid, cls._webkitUs(iso_utc), dur_us),
            )
        conn.commit()
        conn.close()

    @classmethod
    def _appendRow(cls, db_path: Path, row: tuple) -> None:
        """Append one visit tuple into an existing Chromium History SQLite DB."""
        vid, url, title, iso_utc, dur_us = row
        conn = sqlite3.connect(str(db_path))
        conn.execute(
            "INSERT INTO urls(id, url, title) VALUES (?, ?, ?)",
            (vid, url, title),
        )
        conn.execute(
            "INSERT INTO visits(id, url, visit_time, transition, visit_duration) "
            "VALUES (?, ?, ?, 0, ?)",
            (vid, vid, cls._webkitUs(iso_utc), dur_us),
        )
        conn.commit()
        conn.close()

    def test_ingestProfile(self) -> None:
        """Write UTC-month shard, save profile watermark, and skip unchanged DB."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cas_dir = root / "stream_cas" / "chrome"
            db_p = root / "raw" / "chrome" / "primary" / "History"
            self._writeDb(
                db_p,
                [
                    (10, "https://www.google.com/search?q=qs&token=secret1", "Search", "2026-12-19T14:00:00Z", 20_000_000),
                    (11, "https://docs.python.org/3/", "Python", "2026-12-19T14:05:00Z", 45_000_000),
                ],
            )
            store = chrome.Tier1Store(cas_dir, clock_fn=self._clock)
            r1 = store.ingestProfile(db_p, profile="primary", collect_records=True)
            self.assertEqual(r1["action"], "full")
            self.assertEqual(r1["novel"], 2)
            self.assertEqual(r1["redacted_entries"], 1)
            self.assertEqual(r1["watermark"]["max_visit_id"], 11)
            self.assertEqual(r1["watermark"]["visit_count"], 2)

            shard_p = cas_dir / "packs" / "2026" / "2026-12_p001.jsonl.gz"
            self.assertTrue(shard_p.is_file())
            size_after = shard_p.stat().st_size

            reloaded = chrome.Tier1Store(cas_dir, clock_fn=self._clock)
            r2 = reloaded.ingestProfile(db_p, profile="primary")
            self.assertEqual(r2["action"], "skip")
            self.assertEqual(r2["novel"], 0)
            self.assertEqual(shard_p.stat().st_size, size_after)

            r3 = reloaded.ingestProfile(db_p, profile="primary", force_rescan=True)
            self.assertEqual(r3["action"], "full")
            self.assertEqual(r3["novel"], 0)
            self.assertEqual(r3["deduplicated"], 2)

    def test_ingestProfile_append(self) -> None:
        """Read only newly appended visits past (max_visit_id, last_visit_time_us)."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cas_dir = root / "cas"
            db_p = root / "primary" / "History"
            self._writeDb(
                db_p,
                [(10, "https://sqlite.org/index.html", "SQLite", "2026-12-19T14:00:00Z", 10_000_000)],
            )
            store = chrome.Tier1Store(cas_dir, clock_fn=self._clock)
            r1 = store.ingestProfile(db_p, profile="primary")
            self.assertEqual(r1["novel"], 1)

            self._appendRow(
                db_p,
                (12, "https://github.com/metaesque", "GitHub", "2026-12-19T14:10:00Z", 30_000_000),
            )
            reloaded = chrome.Tier1Store(cas_dir, clock_fn=self._clock)
            r2 = reloaded.ingestProfile(db_p, profile="primary", collect_records=True)
            self.assertEqual(r2["action"], "incremental")
            self.assertEqual(r2["rows_read"], 1)
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["novel_records"][0]["visit_id"], 12)
            self.assertEqual(r2["watermark"]["max_visit_id"], 12)
            self.assertEqual(reloaded.stats()["record_count"], 2)

    def test_ingestProfile_rotate(self) -> None:
        """Detect rotated History DB when max_visit_id regresses and rescan."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cas_dir = root / "cas"
            db_p = root / "primary" / "History"
            row_keep = (1, "https://sqlite.org/wal.html", "WAL", "2026-12-19T14:00:00Z", 15_000_000)
            row_old = (50, "https://old.example/", "Old", "2026-12-19T14:05:00Z", 5_000_000)
            row_new = (2, "https://new.example/", "New", "2026-12-19T14:15:00Z", 25_000_000)
            self._writeDb(db_p, [row_keep, row_old])

            store = chrome.Tier1Store(cas_dir, clock_fn=self._clock)
            store.ingestProfile(db_p, profile="primary")

            self._writeDb(db_p, [row_keep, row_new])
            reloaded = chrome.Tier1Store(cas_dir, clock_fn=self._clock)
            r2 = reloaded.ingestProfile(db_p, profile="primary")
            self.assertTrue(r2["rotated"])
            self.assertEqual(r2["action"], "full")
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["deduplicated"], 1)
            self.assertEqual(r2["watermark"]["max_visit_id"], 2)
            self.assertEqual(reloaded.stats()["record_count"], 3)

    def test_ingestProfile_dryrun(self) -> None:
        """Count novel records on dry_run without writing shards or watermarks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            db_p = root / "primary" / "History"
            self._writeDb(
                db_p,
                [(1, "https://example.com/?api_key=abc123", "Ex", "2026-12-19T14:00:00Z", 0)],
            )
            store = chrome.Tier1Store(root / "cas", clock_fn=self._clock)
            res = store.ingestProfile(db_p, profile="primary", dry_run=True)
            self.assertEqual(res["novel"], 1)
            self.assertEqual(res["redacted_entries"], 1)
            self.assertFalse(store.watermarksPath().is_file())
            self.assertEqual(store.stats()["record_count"], 0)

    def test_ingestProfile_missing(self) -> None:
        """Return missing action cleanly when History file does not exist."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            store = chrome.Tier1Store(root / "cas", clock_fn=self._clock)
            res = store.ingestProfile(root / "nope" / "History", profile="primary")
            self.assertEqual(res["action"], "missing")
            self.assertEqual(res["novel"], 0)

    def test_ingestProfile_progress(self) -> None:
        """Emit bounded progress updates through takeout.ProgressReporter."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            db_p = root / "primary" / "History"
            self._writeDb(
                db_p,
                [(1, "https://example.org/a", "A", "2026-12-19T14:00:00Z", 0)],
            )
            lines: list[str] = []
            rep = takeout.ProgressReporter(
                sink_fn=lines.append, every_entries=1, stage="chrome"
            )
            store = chrome.Tier1Store(root / "cas", clock_fn=self._clock)
            store.ingestProfile(db_p, profile="primary", progress=rep)
            self.assertTrue(any("primary/History" in ln for ln in lines), lines)

    def test_readBySha(self) -> None:
        """Retrieve scrubbed Chrome visit by content_sha256 in O(1) seek time."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            db_p = root / "primary" / "History"
            self._writeDb(
                db_p,
                [(7, "https://www.google.com/search?q=metaqs&sig=bad", "G", "2026-12-19T14:00:00Z", 12_000_000)],
            )
            store = chrome.Tier1Store(root / "cas", clock_fn=self._clock)
            res = store.ingestProfile(db_p, profile="primary", collect_records=True)
            sha = res["novel_records"][0]["content_sha256"]
            self.assertTrue(store.hasSha(sha))
            fetched = store.readBySha(sha)
            assert fetched is not None
            self.assertEqual(fetched["search_query"], "metaqs")
            self.assertFalse("bad" in fetched["url"])
            self.assertIsNone(store.readBySha("0" * 64))

    def test_stats(self) -> None:
        """Filter Tier-1 record and tracked-profile counts cleanly by profile."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            db1 = root / "primary" / "History"
            db2 = root / "ccs" / "History"
            self._writeDb(
                db1,
                [
                    (1, "https://a.example/", "A", "2026-12-19T14:00:00Z", 0),
                    (2, "https://b.example/", "B", "2026-12-19T14:01:00Z", 0),
                ],
            )
            self._writeDb(
                db2,
                [(1, "https://c.example/", "C", "2026-12-19T14:02:00Z", 0)],
            )
            store = chrome.Tier1Store(root / "cas", clock_fn=self._clock)
            store.ingestProfile(db1, profile="primary")
            store.ingestProfile(db2, profile="ccs")
            self.assertEqual(store.stats()["record_count"], 3)
            self.assertEqual(store.stats()["tracked_profiles"], 2)
            st_p = store.stats(profile="primary")
            self.assertEqual(st_p["record_count"], 2)
            self.assertEqual(st_p["tracked_profiles"], 1)

    def test_ingestLogs_watermarks(self) -> None:
        """Watermark log-*.txt by (rel_path, size, mtime, sha256) and dedup overlap."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            cas_dir = root / "stream_cas" / "chrome"
            raw_chrome = root / "raw" / "chrome"
            ext_p = root / "ext_primary"
            ext_p.mkdir(parents=True)
            ext_c = root / "ext_ccs"
            ext_c.mkdir(parents=True)
            raw_chrome.mkdir(parents=True)
            (raw_chrome / "README").write_text("docs\n", encoding="utf-8")
            (raw_chrome / "primary").symlink_to(ext_p)
            (raw_chrome / "ccs").symlink_to(ext_c)

            log1 = ext_p / "log-20261101T000000Z.txt"
            log1.write_text(
                "20261015T120000.123Z\x0chttps://example.org/a?rapt=sec1\x0cPage A\n",
                encoding="utf-8",
            )
            (ext_p / "log-20261102T000000Z.txt").write_text("", encoding="utf-8")
            log_ccs = ext_c / "log-20261201T000000Z.txt"
            log_ccs.write_text(
                "20261201T080000.500Z\x0chttps://ccs.example/kiln\x0cKiln\n",
                encoding="utf-8",
            )

            store = chrome.Tier1Store(cas_dir, clock_fn=self._clock)
            r1 = store.ingestLogs(raw_chrome, collect_records=True)
            self.assertEqual(r1["files_discovered"], 2)
            self.assertEqual(r1["files_scanned"], 2)
            self.assertEqual(r1["novel"], 2)
            self.assertEqual(r1["profiles"], ["ccs", "primary"])
            wm = store.loadFileWatermarks()
            self.assertEqual(
                wm["primary/log-20261101T000000Z.txt"]["sha256"],
                chrome.Tier1Store.fileSha256(log1),
            )

            r2 = store.ingestLogs(raw_chrome)
            self.assertEqual(r2["action"], "skip")
            self.assertEqual(r2["files_skipped"], 2)
            self.assertEqual(r2["novel"], 0)

            log2 = ext_p / "log-20261219T000000Z.txt"
            log2.write_text(
                "20261015T120000.123Z\x0chttps://example.org/a?rapt=sec2\x0cPage A\n"
                "20261219T090000.250Z\x0chttps://example.org/b\x0cPage B\n",
                encoding="utf-8",
            )
            r3 = store.ingestLogs(raw_chrome, collect_records=True)
            self.assertEqual(r3["files_skipped"], 2)
            self.assertEqual(r3["files_scanned"], 1)
            self.assertEqual(r3["novel"], 1)
            self.assertEqual(r3["deduplicated"], 1)
            self.assertEqual(r3["novel_records"][0]["url"], "https://example.org/b")
            self.assertEqual(store.stats()["tracked_files"], 3)
            self.assertEqual(store.stats()["record_count"], 3)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps Tier1Store cleanly."""
        importlib.import_module("mxy.qs.streams.chrome.Tier1Store")
        self.assertTrue(isinstance(chrome.Tier1Store, type))


if __name__ == "__main__":
    unittest.main()
