#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.StreamRouter."""

import argparse
import importlib
import json
from pathlib import Path
import sys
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
from mxy.qs import takeout  # noqa: E402  # StreamRouter
from mxy.qs.streams import bash, emacs  # noqa: E402  # BashCli, EmacsCli


class TestStreamRouter(unittest.TestCase):
    """Verify secondary Takeout auto-detection and host stream CLI routing."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths and CAS root in a resolved temp dir."""
        base = Path(tmp).resolve()
        root = (base / "projects").resolve()
        cas_root = (base / "cas_store").resolve()
        cas_root.mkdir(parents=True, exist_ok=True)
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, archiveRoot=cas_root, environ={})

    @staticmethod
    def _seedMail(paths: qs.Paths, account: str, snap: str) -> None:
        """Write a minimal Takeout/Mail/AllMail.mbox snapshot."""
        mail_dir = paths.takeoutDir(account, snap) / "Mail"
        mail_dir.mkdir(parents=True, exist_ok=True)
        (mail_dir / "AllMail.mbox").write_bytes(
            b"From 1@xxx Fri Dec 18 10:00:00 +0000 2026\n"
            b"X-GM-THRID: 9901\n"
            b"X-GM-LABELS: Inbox\n"
            b"Date: Fri, 18 Dec 2026 10:00:00 +0000\n"
            b"From: alice@example.com\n"
            b"To: operator@example.com\n"
            b"Subject: Router check\n"
            b"Message-ID: <sr1@example.com>\n\n"
            b"Hello from Mail.\n\n"
        )

    @staticmethod
    def _seedGchat(paths: qs.Paths, account: str, snap: str) -> None:
        """Write a minimal Takeout/Google Chat/Groups/DM alice snapshot."""
        g_dir = (
            paths.takeoutDir(account, snap)
            / "Google Chat"
            / "Groups"
            / "DM alice"
        )
        g_dir.mkdir(parents=True, exist_ok=True)
        (g_dir / "group_info.json").write_text(
            json.dumps({"members": []}), encoding="utf-8"
        )
        (g_dir / "messages.json").write_text(
            json.dumps(
                {
                    "messages": [
                        {
                            "creator": {"name": "Alice", "email": "alice@example.com"},
                            "created_date": "2026-12-18T10:00:00Z",
                            "text": "Ping from Google Chat",
                            "message_id": "gc1",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )

    @staticmethod
    def _seedContacts(paths: qs.Paths, account: str, snap: str) -> None:
        """Write a minimal Takeout/Contacts/All Contacts.vcf snapshot."""
        c_dir = paths.takeoutDir(account, snap) / "Contacts"
        c_dir.mkdir(parents=True, exist_ok=True)
        (c_dir / "All Contacts.vcf").write_bytes(
            b"BEGIN:VCARD\r\n"
            b"VERSION:3.0\r\n"
            b"UID:uid-router-1\r\n"
            b"FN:Alice Router\r\n"
            b"EMAIL:alice@example.com\r\n"
            b"TEL:(403) 555-0101\r\n"
            b"REV:2026-12-18T10:00:00Z\r\n"
            b"END:VCARD\r\n"
        )

    @staticmethod
    def _seedMyActivity(paths: qs.Paths, account: str, snap: str) -> None:
        """Write non-Gemini My Activity/Search and excluded Gemini Apps folders."""
        ma_dir = paths.takeoutDir(account, snap) / "My Activity"
        s_dir = ma_dir / "Search"
        g_dir = ma_dir / "Gemini Apps"
        s_dir.mkdir(parents=True, exist_ok=True)
        g_dir.mkdir(parents=True, exist_ok=True)
        (s_dir / "MyActivity.json").write_text(
            json.dumps(
                [
                    {
                        "header": "Search",
                        "title": "Searched for solar microgrid",
                        "time": "2026-12-18T10:00:00.250Z",
                        "products": ["Search"],
                    }
                ]
            ),
            encoding="utf-8",
        )
        (g_dir / "MyActivity.json").write_text(
            json.dumps(
                [
                    {
                        "header": "Gemini Apps",
                        "title": "Prompted ignored by myactivity",
                        "time": "2026-12-18T10:05:00.000Z",
                        "products": ["Gemini Apps"],
                    }
                ]
            ),
            encoding="utf-8",
        )

    @staticmethod
    def _seedChrome(paths: qs.Paths, account: str, snap: str) -> None:
        """Write minimal Takeout/Chrome/History.json and Bookmarks.html."""
        c_dir = paths.takeoutDir(account, snap) / "Chrome"
        c_dir.mkdir(parents=True, exist_ok=True)
        (c_dir / "History.json").write_text(
            json.dumps(
                {
                    "Browser History": [
                        {
                            "url": "https://sqlite.org/wal.html?rapt=sec1",
                            "title": "SQLite WAL",
                            "page_transition": "TYPED",
                            "time_usec": 1766156400000000,
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        (c_dir / "Bookmarks.html").write_text(
            "<!DOCTYPE NETSCAPE-Bookmark-file-1>\n"
            "<DL><DT><H3>Work</H3><DL>"
            '<DT><A HREF="https://docs.python.org/3/" ADD_DATE="1766156500">'
            "Python Docs</A></DL></DL>\n",
            encoding="utf-8",
        )

    @staticmethod
    def _seedGeminiConfig(paths: qs.Paths, account: str, snap: str) -> None:
        """Write minimal Takeout/Gemini Gems and Scheduled Actions files."""
        g_dir = paths.takeoutDir(account, snap) / "Gemini"
        (g_dir / "Gems").mkdir(parents=True, exist_ok=True)
        (g_dir / "Scheduled Actions").mkdir(parents=True, exist_ok=True)
        (g_dir / "Gems" / "hcip.json").write_text(
            json.dumps(
                {
                    "id": "hcip_peer",
                    "name": "HCIP Peer",
                    "instructions": "Verify 800 VDC and Venlo heat balance.",
                }
            ),
            encoding="utf-8",
        )
        (g_dir / "Scheduled Actions" / "brief.json").write_text(
            json.dumps(
                [
                    {
                        "id": "daily_brief",
                        "title": "Daily Brief",
                        "cadence": "daily",
                        "prompt": "Summarize HCIP tasks.",
                    }
                ]
            ),
            encoding="utf-8",
        )

    def test_registerHostClis(self) -> None:
        """Verify registerHostClis mounts bash and emacs CLI subcommands."""
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="subcommand")
        registered = takeout.StreamRouter.registerHostClis(sub)
        self.assertEqual(len(registered), 2)
        b_args = parser.parse_args(["bash", "stats"])
        self.assertEqual(b_args.subcommand, "bash")
        self.assertEqual(b_args.bash_cmd, "stats")
        e_args = parser.parse_args(["emacs", "ingest", "--idle-cap", "120"])
        self.assertEqual(e_args.subcommand, "emacs")
        self.assertEqual(e_args.emacs_cmd, "ingest")
        self.assertEqual(e_args.idle_cap_sec, 120.0)

    def test_hostCliHandlers(self) -> None:
        """Verify hostCliHandlers maps bash and emacs verbs to CLI runners."""
        handlers = takeout.StreamRouter.hostCliHandlers()
        self.assertEqual(handlers["bash"], bash.BashCli.runCli)
        self.assertEqual(handlers["emacs"], emacs.EmacsCli.runCli)

    def test_ingestGmail(self) -> None:
        """Verify ingestGmail auto-detects Mail mbox and skips when absent."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            router = takeout.StreamRouter(paths)
            self.assertIsNone(router.ingestGmail("operator@example.com", set()))
            self._seedMail(paths, "operator@example.com", "20261218-100000")
            gm = router.ingestGmail("operator@example.com", {"20261218-100000"})
            assert gm is not None
            self.assertEqual(gm["message_count"], 1)
            self.assertEqual(gm["deleted_monoliths"], 1)

    def test_ingestGchat(self) -> None:
        """Verify ingestGchat auto-detects Google Chat groups and returns stats."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            router = takeout.StreamRouter(paths)
            self.assertIsNone(router.ingestGchat("operator@example.com", set()))
            self._seedGchat(paths, "operator@example.com", "20261218-100000")
            gc = router.ingestGchat("operator@example.com", {"20261218-100000"})
            assert gc is not None
            self.assertEqual(gc["group_count"], 1)
            self.assertEqual(gc["message_count"], 1)
            self.assertEqual(gc["deleted_monoliths"], 1)

    def test_ingestContacts(self) -> None:
        """Verify ingestContacts auto-detects Contacts vcf and skips absent."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            router = takeout.StreamRouter(paths)
            self.assertIsNone(router.ingestContacts("operator@example.com", set()))
            self._seedContacts(paths, "operator@example.com", "20261218-100000")
            ct = router.ingestContacts("operator@example.com", {"20261218-100000"})
            assert ct is not None
            self.assertEqual(ct["person_count"], 1)
            self.assertEqual(ct["email_index_count"], 1)
            self.assertEqual(ct["phone_index_count"], 1)
            self.assertEqual(ct["deleted_monoliths"], 1)

    def test_ingestMyActivity(self) -> None:
        """Verify ingestMyActivity detects non-Gemini folders and excludes Gemini."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            router = takeout.StreamRouter(paths)
            self.assertIsNone(router.ingestMyActivity("operator@example.com", set()))
            self._seedMyActivity(paths, "operator@example.com", "20261218-100000")
            ma = router.ingestMyActivity("operator@example.com", {"20261218-100000"})
            assert ma is not None
            self.assertEqual(ma["products_compacted"], 1)
            self.assertEqual(ma["total_events"], 1)
            self.assertEqual(ma["deleted_monoliths"], 1)
            gem_json = (
                paths.takeoutDir("operator@example.com", "20261218-100000")
                / "My Activity"
                / "Gemini Apps"
                / "MyActivity.json"
            )
            self.assertTrue(gem_json.is_file())
            self.assertIsNone(router.ingestMyActivity("operator@example.com", set()))

    def test_ingestMyActivity_dryrun(self) -> None:
        """Verify dry_run previews My Activity without pruning raw monoliths."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedMyActivity(paths, "operator@example.com", "20261218-100000")
            router = takeout.StreamRouter(paths)
            ma = router.ingestMyActivity(
                "operator@example.com", {"20261218-100000"}, dry_run=True
            )
            assert ma is not None
            self.assertEqual(ma["products_compacted"], 1)
            self.assertEqual(ma["deleted_monoliths"], 0)
            s_json = (
                paths.takeoutDir("operator@example.com", "20261218-100000")
                / "My Activity"
                / "Search"
                / "MyActivity.json"
            )
            self.assertTrue(s_json.is_file())

    def test_ingestChrome(self) -> None:
        """Verify ingestChrome routes Takeout/Chrome, prunes raw, and skips rerun."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            router = takeout.StreamRouter(paths)
            self.assertIsNone(router.ingestChrome("operator@example.com", set()))
            self._seedChrome(paths, "operator@example.com", "20261218-100000")
            ch = router.ingestChrome("operator@example.com", {"20261218-100000"})
            assert ch is not None
            self.assertEqual(ch["total_records"], 2)
            self.assertEqual(ch["visits_added"], 1)
            self.assertEqual(ch["bookmarks_added"], 1)
            self.assertEqual(ch["deleted_monoliths"], 2)
            self.assertIsNone(router.ingestChrome("operator@example.com", set()))

    def test_ingestGeminiConfig(self) -> None:
        """Verify ingestGeminiConfig compacts Takeout/Gemini and skips rerun."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            router = takeout.StreamRouter(paths)
            self.assertIsNone(
                router.ingestGeminiConfig("operator@example.com", set())
            )
            self._seedGeminiConfig(
                paths, "operator@example.com", "20261218-100000"
            )
            gc = router.ingestGeminiConfig(
                "operator@example.com", {"20261218-100000"}
            )
            assert gc is not None
            self.assertEqual(gc["entity_count"], 2)
            self.assertEqual(gc["revision_count"], 2)
            self.assertEqual(gc["deleted_monoliths"], 2)
            self.assertIsNone(
                router.ingestGeminiConfig("operator@example.com", set())
            )

    def test_ingestSecondary(self) -> None:
        """Verify ingestSecondary ingests all 6 secondary Takeout streams."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedMail(paths, "operator@example.com", "20261218-100000")
            self._seedGchat(paths, "operator@example.com", "20261218-100000")
            self._seedContacts(paths, "operator@example.com", "20261218-100000")
            self._seedMyActivity(paths, "operator@example.com", "20261218-100000")
            self._seedChrome(paths, "operator@example.com", "20261218-100000")
            self._seedGeminiConfig(paths, "operator@example.com", "20261218-100000")
            router = takeout.StreamRouter(paths)
            sec = router.ingestSecondary(
                "operator@example.com", {"20261218-100000"}
            )
            self.assertIsNotNone(sec["gmail_summary"])
            self.assertIsNotNone(sec["gchat_summary"])
            self.assertIsNotNone(sec["contacts_summary"])
            self.assertIsNotNone(sec["myactivity_summary"])
            self.assertIsNotNone(sec["chrome_summary"])
            self.assertIsNotNone(sec["gemini_config_summary"])
            self.assertGreaterEqual(len(sec["output_rel_paths"]), 6)

    def test_formatLines(self) -> None:
        """Verify formatLines renders <=80-col lines for all 6 Takeout streams."""
        lines = takeout.StreamRouter.formatLines(
            {
                "gmail_summary": {
                    "thread_count": 2,
                    "message_count": 5,
                    "exchange_units_total": 3,
                    "deleted_monoliths": 1,
                },
                "gchat_summary": {
                    "group_count": 4,
                    "thread_count": 9,
                    "message_count": 20,
                    "deleted_monoliths": 4,
                },
                "contacts_summary": {
                    "person_count": 12,
                    "email_index_count": 15,
                    "phone_index_count": 10,
                    "photos_archived": 3,
                },
                "myactivity_summary": {
                    "products_compacted": 6,
                    "total_events": 140,
                    "twins_collapsed": 12,
                    "deleted_monoliths": 6,
                },
                "chrome_summary": {
                    "total_records": 42,
                    "visits_added": 30,
                    "bookmarks_added": 12,
                    "deleted_monoliths": 4,
                },
                "gemini_config_summary": {
                    "entity_count": 5,
                    "revision_count": 7,
                    "mutations": 2,
                    "deleted_monoliths": 4,
                },
            }
        )
        self.assertEqual(len(lines), 6)
        self.assertTrue("Gmail:" in lines[0])
        self.assertTrue("Gchat:" in lines[1])
        self.assertTrue("Contacts:" in lines[2])
        self.assertTrue("MyActivity:" in lines[3])
        self.assertTrue("Chrome:" in lines[4])
        self.assertTrue("GeminiConfig:" in lines[5])
        for ln in lines:
            self.assertLessEqual(len(ln), 80, ln)

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps StreamRouter cleanly."""
        importlib.import_module("mxy.qs.takeout.StreamRouter")
        self.assertTrue(isinstance(takeout.StreamRouter, type))


if __name__ == "__main__":
    unittest.main()
