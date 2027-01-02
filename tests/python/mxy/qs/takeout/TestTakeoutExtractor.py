#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.TakeoutExtractor."""

import argparse
import contextlib
import importlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import takeout  # noqa: E402  # TakeoutExtractor


class TestTakeoutExtractor(unittest.TestCase):
    """Verify multi-service Takeout unpacking, Gchat CAS, Tier-1 manifests, CLI."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths and local CAS root in a temp directory."""
        base = Path(tmp).resolve()
        root = (base / "projects").resolve()
        cas_root = (base / "cas_store").resolve()
        cas_root.mkdir(parents=True, exist_ok=True)
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, archiveRoot=cas_root, environ={})

    @staticmethod
    def _buildArchive(dl_dir: Path) -> Path:
        """Build a multi-service Takeout .tgz with Gchat, Mail, Gemini, Health."""
        tgz = dl_dir / "takeout-20261219T100000Z-001.tgz"
        members = {
            "Takeout/Google Chat/Users/User 1/user_info.json": json.dumps(
                {"user": {"name": "Wade", "email": "operator@example.com"}}
            ).encode("utf-8"),
            "Takeout/Google Chat/Groups/DM alice/group_info.json": json.dumps(
                {"members": [{"name": "Alice", "email": "alice@example.com"}]}
            ).encode("utf-8"),
            "Takeout/Google Chat/Groups/DM alice/messages.json": json.dumps(
                {
                    "messages": [
                        {
                            "creator": {"name": "Alice", "email": "alice@example.com"},
                            "created_date": "2026-12-19T09:00:00Z",
                            "text": "Photo attached",
                            "message_id": "m1",
                            "attached_files": [
                                {"export_name": "File-img.png", "original_name": "img.png"}
                            ],
                        }
                    ]
                }
            ).encode("utf-8"),
            "Takeout/Google Chat/Groups/DM alice/File-img.png": b"\x89PNG\r\n\x1a\nIMG",
            "Takeout/Google Chat/Groups/DM alice/File-extra.bin": b"EXTRA-MEDIA-BLOB",
            "Takeout/Mail/AllMail.mbox": (
                b"From 1@xxx Sat Dec 19 09:30:00 +0000 2026\n"
                b"X-GM-THRID: 101\nX-GM-LABELS: Inbox\n"
                b"Date: Sat, 19 Dec 2026 09:30:00 +0000\n"
                b"From: bob@example.com\nTo: operator@example.com\n"
                b"Subject: Test\nMessage-ID: <t1@example.com>\n\nHello.\n\n"
            ),
            "Takeout/Gemini/Gems/hcip_peer.json": json.dumps(
                {
                    "id": "hcip_peer",
                    "name": "HCIP Peer",
                    "instructions": "Be direct and check math.",
                }
            ).encode("utf-8"),
            "Takeout/My Activity/Gemini Apps/MyActivity.json": json.dumps(
                [
                    {
                        "header": "Gemini Apps",
                        "title": "Prompted Check Takeout",
                        "time": "2026-12-19T08:00:00.000Z",
                        "safeHtmlItem": [{"html": "Checked."}],
                        "details": [{"url": "https://gemini.google.com/app/c1"}],
                    }
                ]
            ).encode("utf-8"),
            "Takeout/My Activity/Search/MyActivity.json": b"[]",
            "Takeout/Google Health/sleep.json": b'{"minutes":450}',
            "Takeout/Location History (Timeline)/Settings.json": b'{"on":true}',
            "Takeout/Keep/Note1.json": b'{"title":"Packing"}',
        }
        with tarfile.open(tgz, mode="w:gz") as tf:
            for rel, data in members.items():
                ti = tarfile.TarInfo(rel)
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
        return tgz

    def test_classifyServices(self) -> None:
        """Recognize cataloged Takeout folders and split Gemini vs Gemini Apps."""
        with tempfile.TemporaryDirectory() as tmp:
            t_dir = Path(tmp).resolve() / "Takeout"
            (t_dir / "Gemini" / "Gems").mkdir(parents=True)
            (t_dir / "Gemini" / "Gems" / "g1.json").write_text("{}", encoding="utf-8")
            (t_dir / "My Activity" / "Gemini Apps").mkdir(parents=True)
            (t_dir / "My Activity" / "Gemini Apps" / "MyActivity.json").write_text("[]", encoding="utf-8")
            (t_dir / "My Activity" / "Search").mkdir(parents=True)
            (t_dir / "My Activity" / "Search" / "MyActivity.json").write_text("[]", encoding="utf-8")
            (t_dir / "Google Health").mkdir(parents=True)
            (t_dir / "Google Health" / "hr.csv").write_text("bpm\n60\n", encoding="utf-8")
            (t_dir / "MysteryCustom").mkdir(parents=True)
            (t_dir / "MysteryCustom" / "a.txt").write_text("x", encoding="utf-8")

            rows = takeout.TakeoutExtractor.classifyServices(t_dir)
            by_stream = {r["stream"]: r for r in rows}
            self.assertIn("gemini_config", by_stream)
            self.assertEqual(by_stream["gemini_config"]["folder"], "Gemini")
            self.assertIn("gemini", by_stream)
            self.assertEqual(by_stream["gemini"]["folder"], "My Activity/Gemini Apps")
            self.assertIn("gactivity", by_stream)
            self.assertIn("health", by_stream)
            self.assertEqual(by_stream["health"]["data_id"], "fitbit")
            self.assertIn("unknown", by_stream)
            self.assertFalse(by_stream["unknown"]["recognized"])

    def test_extractDownloads(self) -> None:
        """Unpack multi-service archive, ingest GeminiConfig, CAS-link, deposit Tier-1."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            dl_dir = Path(tmp).resolve() / "Downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
            self._buildArchive(dl_dir)

            msgs: list[str] = []
            prog = takeout.ProgressReporter(sink_fn=msgs.append, every_entries=1)
            ext = takeout.TakeoutExtractor(paths=paths)
            res = ext.extractDownloads(
                account="operator@example.com",
                downloads_dir=dl_dir,
                progress=prog,
            )
            self.assertEqual(res["archive_groups_found"], 1)
            self.assertEqual(res["snapshots_scanned"], ["20261219-100000"])
            self.assertIsNotNone(res["gemini_summary"])
            self.assertIsNotNone(res["gemini_config_summary"])
            self.assertEqual(res["gemini_config_summary"]["entity_count"], 1)
            self.assertIsNotNone(res["gmail_summary"])
            self.assertIsNotNone(res["gchat_summary"])

            streams_seen = {s["stream"] for s in res["services"]}
            for slug in (
                "gchat",
                "gmail",
                "gemini",
                "gemini_config",
                "gactivity",
                "health",
                "location",
                "keep",
            ):
                self.assertIn(slug, streams_seen)

            t_dir = paths.takeoutDir("operator@example.com", "20261219-100000")
            self.assertTrue((t_dir / "Google Chat" / "Users" / "User 1" / "user_info.json").is_file())
            self.assertTrue((t_dir / "Google Chat" / "Groups" / "DM alice" / "group_info.json").is_file())
            self.assertTrue((t_dir / "Google Chat" / "Groups" / "DM alice" / "File-img.png").is_symlink())
            self.assertTrue((t_dir / "Google Chat" / "Groups" / "DM alice" / "File-extra.bin").is_symlink())

            health_man = paths.streamCasDir("health") / "snapshots" / "operator@example.com_20261219-100000.json"
            self.assertTrue(health_man.is_file())
            self.assertGreaterEqual(len(msgs), 1)

    def test_extractDownloads_dryrun(self) -> None:
        """Preview archive unpacking without writing snapshot or Tier-1 files."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            dl_dir = Path(tmp).resolve() / "Downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
            self._buildArchive(dl_dir)

            res = takeout.TakeoutExtractor(paths=paths).extractDownloads(
                account="operator@example.com",
                downloads_dir=dl_dir,
                dry_run=True,
            )
            self.assertTrue(res["dry_run"])
            self.assertEqual(res["archive_groups_found"], 1)
            self.assertFalse(paths.snapshotDir("operator@example.com", "20261219-100000").exists())

    def test_extractDownloads_idempotent(self) -> None:
        """Skip already-unpacked archive parts on subsequent runs."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            dl_dir = Path(tmp).resolve() / "Downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
            self._buildArchive(dl_dir)

            ext = takeout.TakeoutExtractor(paths=paths)
            r1 = ext.extractDownloads(account="wade", downloads_dir=dl_dir, ingest_active=False)
            self.assertEqual(len(r1["unpack_results"][0]["extracted_archives"]), 1)
            r2 = ext.extractDownloads(account="wade", downloads_dir=dl_dir, ingest_active=False)
            self.assertEqual(r2["unpack_results"][0]["extracted_archives"], [])
            self.assertEqual(len(r2["unpack_results"][0]["skipped_archives"]), 1)

    def test_formatSummary(self) -> None:
        """Render <=80-column per-service TextTable and verbatim Output receipts."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            dl_dir = Path(tmp).resolve() / "Downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
            self._buildArchive(dl_dir)
            res = takeout.TakeoutExtractor(paths=paths).extractDownloads(
                account="operator@example.com",
                downloads_dir=dl_dir,
                ingest_active=False,
            )
            txt = takeout.TakeoutExtractor.formatSummary(res)
            self.assertTrue("[TAKEOUT EXTRACT]" in txt, txt[:120])
            self.assertTrue("Google Health" in txt, txt[:200])
            self.assertTrue("  Output: qs/data/stream_cas/" in txt, txt)
            self.assertFalse("`" in txt)
            for line in txt.splitlines():
                if not line.startswith("  Output:"):
                    self.assertLessEqual(len(line), 80, line)

    def test_runCli(self) -> None:
        """Execute TakeoutExtractor CLI in JSON mode cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            dl_dir = Path(tmp).resolve() / "Downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
            self._buildArchive(dl_dir)

            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="cmd")
            takeout.TakeoutExtractor.configureParser(sub)
            ns = parser.parse_args(
                [
                    "takeout",
                    "--account",
                    "operator@example.com",
                    "--downloads-dir",
                    str(dl_dir),
                    "--no-ingest",
                    "--json",
                ]
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = takeout.TakeoutExtractor.runCli(paths, ns)
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["archive_groups_found"], 1)
            self.assertGreaterEqual(len(payload["services"]), 6)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps TakeoutExtractor cleanly."""
        importlib.import_module("mxy.qs.takeout.TakeoutExtractor")
        self.assertTrue(isinstance(takeout.TakeoutExtractor, type))


if __name__ == "__main__":
    unittest.main()
