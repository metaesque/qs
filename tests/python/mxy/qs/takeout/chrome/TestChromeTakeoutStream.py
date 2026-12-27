#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.chrome.ChromeTakeoutStream."""

import importlib
import json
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

from mxy import qs  # noqa: E402  # Paths, Stream
from mxy.qs import cli  # noqa: E402  # StreamCmd, StreamRegistry
from mxy.qs.takeout import chrome  # noqa: E402  # ChromeTakeoutStream, VisitUnifier


class TestChromeTakeoutStream(unittest.TestCase):
    """Verify ChromeTakeoutStream lifecycle, unification, and StreamRegistry."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths workspace inside resolved temp directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _tag(name: str, attrs: str = "", close: bool = False) -> str:
        """Assemble an HTML tag cleanly for synthetic bookmark fixtures."""
        prefix = "</" if close else "<"
        body = f"{name} {attrs}".strip() if attrs and not close else name
        return f"{prefix}{body}>"

    @classmethod
    def _seedSnapshot(cls, paths: qs.Paths, account: str = "wade", snap: str = "20251219-150000") -> Path:
        """Populate Takeout/Chrome under qs/data/account/<account>/<snap>."""
        c_dir = paths.takeoutDir(account, snap) / "Chrome"
        c_dir.mkdir(parents=True, exist_ok=True)
        hist = {
            "Browser History": [
                {
                    "url": "https://www.google.com/search?q=hcip+solar&rapt=sec1",
                    "title": "HCIP Solar",
                    "page_transition": "GENERATED",
                    "client_id": "c1",
                    "time_usec": 1766156400000000,
                },
                {
                    "url": "https://sqlite.org/wal.html",
                    "title": "SQLite WAL",
                    "page_transition": "TYPED",
                    "client_id": "c1",
                    "time_usec": 1766156500000000,
                },
            ]
        }
        (c_dir / "History.json").write_text(json.dumps(hist), encoding="utf-8")
        t = cls._tag
        bmk = "\n".join(
            [
                "<!DOCTYPE NETSCAPE-Bookmark-file-1>",
                t("DL"),
                f"{t('DT')}{t('H3')}Research{t('H3', close=True)}",
                t("DL"),
                f"{t('DT')}{t('A', 'HREF=\"https://docs.python.org/3/?token=t1\" ADD_DATE=\"1766156600\"')}Python{t('A', close=True)}",
                t("DL", close=True),
                t("DL", close=True),
            ]
        )
        (c_dir / "Bookmarks.html").write_text(bmk + "\n", encoding="utf-8")
        (c_dir / "Extensions.json").write_text(
            json.dumps({"Extensions": [{"id": "e1", "name": "GemX", "version": "1.0"}]}),
            encoding="utf-8",
        )
        (c_dir / "SyncSettings.json").write_text(
            json.dumps({"Preferences": [{"name": "sync.token", "value": "sec"}]}),
            encoding="utf-8",
        )
        return c_dir

    @staticmethod
    def _seedLocalSqlite(db_path: Path) -> Path:
        """Seed a local Chrome History SQLite DB overlapping one Takeout visit."""
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute("CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT NOT NULL)")
            conn.execute(
                "CREATE TABLE visits (id INTEGER PRIMARY KEY, url INTEGER NOT NULL, visit_time INTEGER NOT NULL)"
            )
            wk_us = (1766156400000 * 1000) + chrome.VisitUnifier.WEBKIT_OFFSET_US
            conn.execute(
                "INSERT INTO urls (id, url) VALUES (1, 'https://www.google.com/search?q=hcip+solar')"
            )
            conn.execute("INSERT INTO visits (id, url, visit_time) VALUES (1, 1, ?)", (wk_us,))
            conn.commit()
        finally:
            conn.close()
        return db_path

    def test_discoverSnapshots(self) -> None:
        """Discover Takeout/Chrome snapshots across account directories."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths, "wade", "20251219-150000")
            stream = chrome.ChromeTakeoutStream(paths=paths)
            snaps = stream.discoverSnapshots()
            self.assertEqual(len(snaps), 1)
            self.assertEqual(snaps[0]["account"], "wade")
            self.assertEqual(snaps[0]["snapshot_id"], "20251219-150000")

    def test_getRaw(self) -> None:
        """Stream Takeout/Chrome to Tier-1 shards and prune verified monoliths."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            c_dir = self._seedSnapshot(paths)
            stream = chrome.ChromeTakeoutStream(paths=paths)
            res = stream.getRaw(prune_raw=True)
            self.assertEqual(res["snapshots_scanned"], 1)
            self.assertEqual(res["total_records"], 5)
            self.assertEqual(len(res["pruned_files"]), 4)
            self.assertFalse((c_dir / "History.json").exists())

    def test_splitRaw(self) -> None:
        """Unify Takeout visits against local Chrome SQLite and write Tier-2."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths)
            db_path = self._seedLocalSqlite(Path(tmp).resolve() / "History")
            stream = chrome.ChromeTakeoutStream(paths=paths)
            stream.getRaw()
            res = stream.splitRaw(local_history=[db_path])
            self.assertEqual(res["accounts"], ["wade"])
            self.assertEqual(res["visits_added"], 2)
            self.assertEqual(res["bookmarks_added"], 1)
            self.assertEqual(res["local_overlaps"], 1)
            self.assertEqual(res["takeout_only"], 1)

    def test_cleanRaw(self) -> None:
        """Report readiness false before ingest and true after ingest."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths)
            stream = chrome.ChromeTakeoutStream(paths=paths)
            self.assertFalse(stream.cleanRaw()["ready"])
            stream.ingest()
            audit = stream.cleanRaw()
            self.assertTrue(audit["ready"])
            self.assertEqual(audit["tier2"]["visit_count"], 2)
            self.assertEqual(audit["tier2"]["bookmark_count"], 1)

    def test_ingest(self) -> None:
        """Run full pipeline emitting Output receipts and scrubbing secrets."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths)
            stream = chrome.ChromeTakeoutStream(paths=paths)
            dry = stream.ingest(dry_run=True)
            self.assertTrue(dry["dry_run"])
            self.assertEqual(dry["events_added"], 0)

            res = stream.ingest()
            self.assertFalse(res["dry_run"])
            self.assertEqual(res["accounts"], ["wade"])
            self.assertEqual(res["events_added"], 3)
            self.assertIn(
                "qs/data/stream/chrome_takeout/wade/index.json",
                res["output_rel_paths"],
            )
            self.assertEqual(
                stream.timelineStore("wade").search(pattern="sec1")["total_matched"],
                0,
            )

    def test_reconstruct(self) -> None:
        """Verify and rebuild Takeout/Chrome snapshot from manifest."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths)
            stream = chrome.ChromeTakeoutStream(paths=paths)
            stream.ingest(prune_raw=True)
            ver = stream.reconstruct(account="wade", verify_only=True)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["counts"]["history"], 2)

            out_dir = Path(tmp).resolve() / "rebuilt"
            reb = stream.reconstruct(account="wade", output_dir=out_dir)
            self.assertTrue(reb["ok"])
            self.assertTrue((out_dir / "History.json").is_file())

    def test_flow_registry(self) -> None:
        """Discover chrome_takeout via StreamRegistry alongside local chrome."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths)
            reg = cli.StreamRegistry(paths=paths)
            tko_entry = reg.require("chrome_takeout")
            loc_entry = reg.require("chrome")
            self.assertEqual(tko_entry["scope_kind"], qs.Stream.SCOPE_ACCOUNT)
            self.assertEqual(loc_entry["scope_kind"], qs.Stream.SCOPE_HOST)
            built = cli.StreamCmd.buildStreams(paths, ["chrome_takeout"], registry=reg)
            self.assertEqual(built["errors"], 0)
            self.assertEqual(built["results"][0]["scopes"], ["wade"])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps ChromeTakeoutStream cleanly."""
        importlib.import_module("mxy.qs.takeout.chrome.ChromeTakeoutStream")
        self.assertTrue(isinstance(chrome.ChromeTakeoutStream, type))


if __name__ == "__main__":
    unittest.main()
