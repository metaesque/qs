#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.ArchiveImporter."""

import argparse
import contextlib
import importlib
import io
import json
from pathlib import Path
import stat
import sys
import tarfile
import tempfile
import unittest
import zipfile

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402
from mxy.qs import takeout  # noqa: E402


class TestArchiveImporter(unittest.TestCase):
    """Verify ArchiveImporter discovery, traversal guards, and full imports."""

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

    def test_parseArchiveName(self) -> None:
        """Verify parseArchiveName parses single, multi-part, and dup names."""
        m1 = takeout.ArchiveImporter.parseArchiveName(
            "takeout-20261206T215946Z-3-002.tgz"
        )
        assert m1 is not None
        self.assertEqual(m1["snapshot_id"], "20261206-215946")
        self.assertEqual(m1["archive_kind"], "tar")
        self.assertEqual(m1["part_numbers"], (3, 2))

        m2 = takeout.ArchiveImporter.parseArchiveName(
            "takeout-20261205T100000Z-001 (1).zip"
        )
        assert m2 is not None
        self.assertEqual(m2["archive_kind"], "zip")
        self.assertIsNone(
            takeout.ArchiveImporter.parseArchiveName("notes.tar.gz")
        )

    def test_discoverGroups(self) -> None:
        """Verify discoverGroups groups parts chronologically by snapshot_id."""
        with tempfile.TemporaryDirectory() as tmp:
            dl_dir = Path(tmp).resolve() / "Downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
            for fname in (
                "takeout-20261206T215946Z-002.tgz",
                "takeout-20261206T215946Z-001.tgz",
                "takeout-20261101T080000Z-001.zip",
                "unrelated.zip",
            ):
                (dl_dir / fname).write_bytes(b"stub")

            groups = takeout.ArchiveImporter.discoverGroups(dl_dir)
            self.assertEqual(
                [g["snapshot_id"] for g in groups],
                ["20261101-080000", "20261206-215946"],
            )
            self.assertEqual(
                groups[1]["archive_names"],
                [
                    "takeout-20261206T215946Z-001.tgz",
                    "takeout-20261206T215946Z-002.tgz",
                ],
            )

    def test_validateMemberPath(self) -> None:
        """Verify validateMemberPath blocks traversal, absolute, and links."""
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp).resolve() / "dest"
            dest.mkdir(parents=True, exist_ok=True)
            ok = takeout.ArchiveImporter.validateMemberPath(
                dest, "Takeout/My Activity/Gemini Apps/MyActivity.json"
            )
            self.assertEqual(
                ok,
                dest / "Takeout" / "My Activity" / "Gemini Apps" / "MyActivity.json",
            )

            for unsafe in (
                "../escape.txt",
                "Takeout/../../etc/passwd",
                "/abs/path.txt",
                "C:drive.txt",
                "back\\slash.txt",
            ):
                with self.assertRaises(ValueError):
                    takeout.ArchiveImporter.validateMemberPath(dest, unsafe)

            ext_dir = Path(tmp).resolve() / "outside"
            ext_dir.mkdir(parents=True, exist_ok=True)
            (dest / "Takeout").symlink_to(ext_dir)
            with self.assertRaises(ValueError):
                takeout.ArchiveImporter.validateMemberPath(
                    dest, "Takeout/file.txt"
                )

    def test_extractSafely(self) -> None:
        """Verify extractSafely unpacks valid archives and rejects symlinks."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            bad_tar = base / "bad.tgz"
            with tarfile.open(bad_tar, mode="w:gz") as tf:
                info = tarfile.TarInfo(name="Takeout/evil_link")
                info.type = tarfile.SYMTYPE
                info.linkname = "/etc/hosts"
                tf.addfile(info)
            with self.assertRaises(ValueError):
                takeout.ArchiveImporter.extractSafely(bad_tar, base / "out1")

            bad_zip = base / "bad.zip"
            with zipfile.ZipFile(bad_zip, mode="w") as zf:
                z_info = zipfile.ZipInfo("Takeout/sym")
                z_info.external_attr = (stat.S_IFLNK | 0o777) << 16
                zf.writestr(z_info, "/etc/hosts")
            with self.assertRaises(ValueError):
                takeout.ArchiveImporter.extractSafely(bad_zip, base / "out2")

            good_zip = base / "good.zip"
            with zipfile.ZipFile(good_zip, mode="w") as zf:
                zf.writestr("Takeout/hello.txt", "verified payload")
            dry = takeout.ArchiveImporter.extractSafely(
                good_zip, base / "out3", dry_run=True
            )
            self.assertEqual(dry["files_extracted"], 1)
            self.assertFalse((base / "out3" / "Takeout" / "hello.txt").exists())

            live = takeout.ArchiveImporter.extractSafely(
                good_zip, base / "out3"
            )
            self.assertEqual(live["files_extracted"], 1)
            self.assertEqual(
                (base / "out3" / "Takeout" / "hello.txt").read_text(
                    encoding="utf-8"
                ),
                "verified payload",
            )

    def test_resolveAccount(self) -> None:
        """Verify resolveAccount auto-discovers single account or raises."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            imp = takeout.ArchiveImporter(paths=paths)
            with self.assertRaises(ValueError):
                imp.resolveAccount()
            self.assertEqual(
                imp.resolveAccount("operator@example.com"), "operator@example.com"
            )

            paths.accountDir("wade").mkdir(parents=True, exist_ok=True)
            self.assertEqual(imp.resolveAccount(), "wade")

            paths.accountDir("second").mkdir(parents=True, exist_ok=True)
            with self.assertRaises(ValueError):
                imp.resolveAccount()

    def test_importDownloads(self) -> None:
        """Verify importDownloads unpacks, CAS-links, compacts, and cleans raw."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            dl_dir = Path(tmp).resolve() / "Downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
            tgz_path = dl_dir / "takeout-20261206T215946Z-001.tgz"

            activity_json = json.dumps(
                [
                    {
                        "header": "Gemini Apps",
                        "title": "Prompted Inspect microgrid spec",
                        "time": "2026-12-06T21:58:18.994Z",
                        "attachedFiles": ["spec-0123456789abcdef.txt"],
                        "safeHtmlItem": [{"html": "Verified spec."}],
                        "products": ["Gemini Apps"],
                        "details": [
                            {"url": "https://gemini.google.com/app/impchat1"}
                        ],
                    }
                ]
            ).encode("utf-8")
            att_bytes = b"800 VDC agrivoltaic microgrid blueprint"

            with tarfile.open(tgz_path, mode="w:gz") as tf:
                j_info = tarfile.TarInfo(
                    "Takeout/My Activity/Gemini Apps/MyActivity.json"
                )
                j_info.size = len(activity_json)
                tf.addfile(j_info, io.BytesIO(activity_json))

                a_info = tarfile.TarInfo(
                    "Takeout/My Activity/Gemini Apps/spec-0123456789abcdef.txt"
                )
                a_info.size = len(att_bytes)
                tf.addfile(a_info, io.BytesIO(att_bytes))

            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="cmd")
            takeout.ArchiveImporter.configureParser(sub)
            ns = parser.parse_args(
                [
                    "import-downloads",
                    "--account",
                    "operator@example.com",
                    "--downloads-dir",
                    str(dl_dir),
                    "--quiet",
                ]
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = takeout.ArchiveImporter.runCli(paths, ns)
            self.assertEqual(rc, 0)
            self.assertIn("[TAKEOUT-IMPORT]", buf.getvalue())
            self.assertIn("Chats +1", buf.getvalue())

            act_dir = paths.geminiDir("operator@example.com", "20261206-215946")
            self.assertTrue(
                (act_dir / "spec-0123456789abcdef.txt").is_symlink()
            )
            self.assertTrue(
                (act_dir / "MyActivity.manifest.json.gz").is_file()
            )
            self.assertFalse((act_dir / "MyActivity.json").exists())
            self.assertTrue(
                (paths.streamCasDir(qs.Paths.STREAM_GEMINI) / "index.jsonl").is_file()
            )

    def test_importDownloads_keep(self) -> None:
        """Verify --no-remove-original-activity preserves raw MyActivity file."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            dl_dir = Path(tmp).resolve() / "Downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
            tgz_path = dl_dir / "takeout-20261206T220000Z-001.tgz"
            activity_json = json.dumps(
                [
                    {
                        "header": "Gemini Apps",
                        "title": "Prompted Keep raw check",
                        "time": "2026-12-06T22:00:00.000Z",
                        "details": [{"url": "https://gemini.google.com/app/keep1"}],
                    }
                ]
            ).encode("utf-8")
            with tarfile.open(tgz_path, mode="w:gz") as tf:
                j_info = tarfile.TarInfo(
                    "Takeout/My Activity/Gemini Apps/MyActivity.json"
                )
                j_info.size = len(activity_json)
                tf.addfile(j_info, io.BytesIO(activity_json))

            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="cmd")
            takeout.ArchiveImporter.configureParser(sub)
            ns = parser.parse_args(
                [
                    "import-downloads",
                    "--account",
                    "wade",
                    "--downloads-dir",
                    str(dl_dir),
                    "--no-remove-original-activity",
                    "--quiet",
                ]
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = takeout.ArchiveImporter.runCli(paths, ns)
            self.assertEqual(rc, 0)
            act_dir = paths.geminiDir("wade", "20261206-220000")
            self.assertTrue((act_dir / "MyActivity.json").is_file())
            self.assertTrue(
                (act_dir / "MyActivity.manifest.json.gz").is_file()
            )

    def test_importDownloads_gmail(self) -> None:
        """Verify importDownloads auto-detects and ingests Takeout/Mail/*.mbox."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            dl_dir = Path(tmp).resolve() / "Downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
            tgz_path = dl_dir / "takeout-20261218T140000Z-001.tgz"
            mbox_bytes = (
                b"From 1@xxx Fri Dec 18 10:00:00 +0000 2026\n"
                b"X-GM-THRID: 888001\n"
                b"X-GM-LABELS: Inbox\n"
                b"Date: Fri, 18 Dec 2026 10:00:00 +0000\n"
                b"From: alice@example.com\n"
                b"To: operator@example.com\n"
                b"Subject: Mail auto-detect\n"
                b"Message-ID: <gm1@example.com>\n\n"
                b"Checking Takeout Mail ingestion.\n\n"
            )
            with tarfile.open(tgz_path, mode="w:gz") as tf:
                m_info = tarfile.TarInfo("Takeout/Mail/AllMail.mbox")
                m_info.size = len(mbox_bytes)
                tf.addfile(m_info, io.BytesIO(mbox_bytes))

            imp = takeout.ArchiveImporter(paths=paths)
            res = imp.importDownloads(
                account="operator@example.com",
                downloads_dir=dl_dir,
            )
            gm = res["gmail_summary"]
            self.assertIsNotNone(gm)
            assert gm is not None
            self.assertEqual(gm["message_count"], 1)
            self.assertEqual(gm["deleted_monoliths"], 1)
            mail_dir = (
                paths.takeoutDir("operator@example.com", "20261218-140000")
                / "Mail"
            )
            self.assertFalse((mail_dir / "AllMail.mbox").exists())
            self.assertTrue((mail_dir / "AllMail.manifest.json.gz").is_file())

    def test_importDownloads_gchat(self) -> None:
        """Verify importDownloads auto-detects and ingests Takeout/Google Chat/."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            dl_dir = Path(tmp).resolve() / "Downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
            tgz_path = dl_dir / "takeout-20261218T150000Z-001.tgz"
            info_b = json.dumps({"members": []}).encode("utf-8")
            msg_b = json.dumps(
                {
                    "messages": [
                        {
                            "creator": {"name": "Alice", "email": "alice@example.com"},
                            "created_date": "2026-12-18T10:00:00Z",
                            "text": "See pic",
                            "message_id": "gc1",
                            "attached_files": [
                                {"export_name": "File-pic.png", "original_name": "pic.png"}
                            ],
                        },
                        {
                            "creator": {"name": "Wade", "email": "operator@example.com"},
                            "created_date": "2026-12-18T12:00:00Z",
                            "text": "Got it",
                            "message_id": "gc2",
                        },
                    ]
                }
            ).encode("utf-8")
            img_b = b"\x89PNG\r\n\x1a\nPIC"
            with tarfile.open(tgz_path, mode="w:gz") as tf:
                for rel, data in (
                    ("Takeout/Google Chat/Groups/DM alice/group_info.json", info_b),
                    ("Takeout/Google Chat/Groups/DM alice/messages.json", msg_b),
                    ("Takeout/Google Chat/Groups/DM alice/File-pic.png", img_b),
                ):
                    ti = tarfile.TarInfo(rel)
                    ti.size = len(data)
                    tf.addfile(ti, io.BytesIO(data))

            imp = takeout.ArchiveImporter(paths=paths)
            res = imp.importDownloads(
                account="operator@example.com", downloads_dir=dl_dir
            )
            gc = res["gchat_summary"]
            self.assertIsNotNone(gc)
            assert gc is not None
            self.assertEqual(gc["group_count"], 1)
            self.assertEqual(gc["thread_count"], 2)
            self.assertEqual(gc["message_count"], 2)
            self.assertEqual(gc["deleted_monoliths"], 1)
            g_dir = (
                paths.takeoutDir("operator@example.com", "20261218-150000")
                / "Google Chat"
                / "Groups"
                / "DM alice"
            )
            self.assertFalse((g_dir / "messages.json").exists())
            self.assertTrue((g_dir / "messages.manifest.json.gz").is_file())
            self.assertTrue((g_dir / "File-pic.png").is_symlink())
            gchat_rel = paths.lexicalRel(
                paths.streamDir("gchat", "operator@example.com")
            )
            self.assertTrue(
                any(gchat_rel in r for r in res["output_rel_paths"])
            )

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export resolves ArchiveImporter cleanly."""
        importlib.import_module("mxy.qs.takeout.ArchiveImporter")
        self.assertTrue(isinstance(takeout.ArchiveImporter, type))


if __name__ == "__main__":
    unittest.main()
