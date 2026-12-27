#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gchat.GchatCli."""

import argparse
import contextlib
import importlib
import io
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

from mxy import qs  # noqa: E402  # Paths
from mxy.qs.takeout import gchat  # noqa: E402  # GchatCli


class TestGchatCli(unittest.TestCase):
    """Verify qs_takeout.py gchat subcommands and <=80-col TextTable outputs."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths and CAS root in a temp directory."""
        base = Path(tmp).resolve()
        root = (base / "projects").resolve()
        cas_root = (base / "cas_store").resolve()
        cas_root.mkdir(parents=True, exist_ok=True)
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, archiveRoot=cas_root, environ={})

    @staticmethod
    def _seedGroup(paths: qs.Paths, account: str, snap: str, text: str) -> Path:
        """Write a single DM group snapshot into Takeout/Google Chat/Groups."""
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
                            "text": text,
                            "message_id": "m1",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        return g_dir

    @staticmethod
    def _runCmd(paths: qs.Paths, argv: list) -> tuple:
        """Parse and execute gchat CLI argv capturing stdout and exit code."""
        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="subcommand")
        gchat.GchatCli.configureParser(sub)
        args = parser.parse_args(argv)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = gchat.GchatCli.runCli(paths, args)
        return rc, buf.getvalue()

    def test_resolveAccount(self) -> None:
        """Verify resolveAccount selects explicit or single discovered account."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            with self.assertRaises(ValueError):
                gchat.GchatCli.resolveAccount(paths)
            paths.accountDir("operator@example.com").mkdir(parents=True)
            self.assertEqual(
                gchat.GchatCli.resolveAccount(paths), "operator@example.com"
            )

    def test_formatIngest(self) -> None:
        """Verify formatIngest renders <=80-col TextTable with Output receipts."""
        idx_rel = f"qs/data/{qs.Paths.TIER2_DIR}/gchat/wade/index.json"
        out = gchat.GchatCli.formatIngest(
            {
                "account": "operator@example.com",
                "dry_run": False,
                "targets_found": 2,
                "raw": {
                    "stored": 10,
                    "novel": 8,
                    "dedup": 2,
                    "mutations": 1,
                    "attachments_total": 1,
                    "blobs_created": 1,
                    "blobs_deduplicated": 0,
                    "deleted_monoliths": 2,
                    "promoted_groups": ["dm_heavy"],
                },
                "intermediary": {
                    "index": {
                        "thread_count": 3,
                        "native_topic_threads": 1,
                        "gap_heuristic_threads": 2,
                        "day_count": 2,
                        "message_count": 10,
                        "tier_counts": {"S": 4, "A": 5, "C": 1},
                    }
                },
                "output_rel_paths": [idx_rel],
            }
        )
        self.assertTrue("[GCHAT-INGEST]" in out)
        self.assertTrue(f"Output: {idx_rel}" in out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatStatus(self) -> None:
        """Verify formatStatus renders <=80-col TextTable without backticks."""
        out = gchat.GchatCli.formatStatus(
            {
                "account": "operator@example.com",
                "ready": True,
                "first_day_ymd": "2026-12-18",
                "last_day_ymd": "2026-12-18",
                "day_ledger_count": 1,
                "tier1": {
                    "group_count": 1,
                    "pack_records": 5,
                    "pack_shards": 1,
                    "pack_compressed_bytes": 512,
                    "promoted_groups": [],
                    "logical_count": 5,
                    "mutation_count": 0,
                },
                "tier2": {
                    "thread_count": 2,
                    "native_topic_threads": 0,
                    "gap_heuristic_threads": 2,
                    "message_count": 5,
                    "tier_counts": {"S": 2, "A": 3, "C": 0},
                },
            }
        )
        self.assertTrue("QS Google Chat Status" in out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatThread(self) -> None:
        """Verify formatThread renders <=80-col TextTable without backticks."""
        out = gchat.GchatCli.formatThread(
            {
                "thread_id": "gcd_0123456789abcdef",
                "stitch_mode": "gap_heuristic",
                "message_count": 1,
                "messages": [
                    {
                        "date_ymd": "2026-12-18",
                        "tier": "A",
                        "sender_email": "alice@example.com",
                        "text": "Hello from Google Chat",
                    }
                ],
            }
        )
        self.assertTrue("gcd_0123456789abcdef" in out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatMutations(self) -> None:
        """Verify formatMutations renders empty and populated <=80-col tables."""
        self.assertTrue("0 logged" in gchat.GchatCli.formatMutations([]))
        out = gchat.GchatCli.formatMutations(
            [
                {
                    "kind": "edited",
                    "group_slug": "dm_alice",
                    "snapshot_id": "20261219-100000",
                    "reason": "content_changed",
                    "logical_id": "gchat:dm_alice:m1",
                }
            ]
        )
        self.assertTrue("edited" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_runCli(self) -> None:
        """Verify ingest, status, reconstruct, inspect-thread, and mutations."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedGroup(paths, "operator@example.com", "20261218-100000", "Draft")
            rc1, out1 = self._runCmd(
                paths, ["gchat", "ingest", "-a", "operator@example.com", "--quiet"]
            )
            self.assertEqual(rc1, 0)
            self.assertTrue("Output:" in out1)

            rc2, out2 = self._runCmd(
                paths, ["gchat", "status", "-a", "operator@example.com"]
            )
            self.assertEqual(rc2, 0)
            self.assertTrue("QS Google Chat Status" in out2)

            rc3, out3 = self._runCmd(
                paths,
                ["gchat", "reconstruct", "-a", "operator@example.com", "--verify-only"],
            )
            self.assertEqual(rc3, 0)
            self.assertTrue("ok=True" in out3)

            threads = list(
                gchat.GchatStream(paths=paths, account="operator@example.com")
                .threadStore()
                .iterThreads()
            )
            rc4, out4 = self._runCmd(
                paths,
                [
                    "gchat",
                    "inspect-thread",
                    threads[0]["thread_id"],
                    "-a",
                    "operator@example.com",
                ],
            )
            self.assertEqual(rc4, 0)
            self.assertTrue("Draft" in out4)

            self._seedGroup(paths, "operator@example.com", "20261219-100000", "Edited")
            self._runCmd(
                paths, ["gchat", "ingest", "-a", "operator@example.com", "--quiet"]
            )
            rc5, out5 = self._runCmd(
                paths, ["gchat", "mutations", "-a", "operator@example.com"]
            )
            self.assertEqual(rc5, 0)
            self.assertTrue("edited" in out5)

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps GchatCli cleanly."""
        importlib.import_module("mxy.qs.takeout.gchat.GchatCli")
        self.assertTrue(isinstance(gchat.GchatCli, type))


if __name__ == "__main__":
    unittest.main()
