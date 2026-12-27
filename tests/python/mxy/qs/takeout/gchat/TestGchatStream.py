#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gchat.GchatStream."""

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

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import proto  # noqa: E402  # EventFrameStore
from mxy.qs.takeout import gchat  # noqa: E402  # GchatStream


class TestGchatStream(unittest.TestCase):
    """Verify end-to-end GchatStream discovery, Tier-1, Tier-2, and audit."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths and CAS root inside a temp directory."""
        base = Path(tmp).resolve()
        root = (base / "projects").resolve()
        cas_root = (base / "cas_store").resolve()
        cas_root.mkdir(parents=True, exist_ok=True)
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, archiveRoot=cas_root, environ={})

    @staticmethod
    def _seedSnapshot(paths: qs.Paths, account: str, snap: str) -> Path:
        """Seed one DM group with media and one Space group with topic_id."""
        g_root = paths.takeoutDir(account, snap) / "Google Chat" / "Groups"
        dm = g_root / "DM alice"
        dm.mkdir(parents=True, exist_ok=True)
        (dm / "group_info.json").write_text(
            json.dumps(
                {
                    "members": [
                        {"name": "Alice", "email": "alice@example.com"},
                        {"name": "Wade", "email": account},
                    ]
                }
            ),
            encoding="utf-8",
        )
        (dm / "File-diagram.png").write_bytes(b"\x89PNG\r\n\x1a\nDIAGRAM")
        (dm / "messages.json").write_text(
            json.dumps(
                {
                    "messages": [
                        {
                            "creator": {"name": "Alice", "email": "alice@example.com"},
                            "created_date": "2026-12-18T10:00:00Z",
                            "text": "See diagram",
                            "message_id": "m1",
                            "attached_files": [
                                {
                                    "export_name": "File-diagram.png",
                                    "original_name": "diagram.png",
                                }
                            ],
                        },
                        {
                            "creator": {"name": "Wade", "email": account},
                            "created_date": "2026-12-18T12:00:00Z",
                            "text": "Looks good!",
                            "message_id": "m2",
                        },
                    ]
                }
            ),
            encoding="utf-8",
        )

        sp = g_root / "Space Ops"
        sp.mkdir(parents=True, exist_ok=True)
        (sp / "group_info.json").write_text(
            json.dumps({"name": "Ops", "members": []}), encoding="utf-8"
        )
        (sp / "messages.json").write_text(
            json.dumps(
                {
                    "messages": [
                        {
                            "creator": {"name": "Wade", "email": account},
                            "created_date": "2026-12-18T13:00:00Z",
                            "text": "Deploy green",
                            "topic_id": "top_ops_1",
                            "message_id": "s1",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        return g_root

    def test_groupsDir(self) -> None:
        """Verify groupsDir resolves {snapshot}/Takeout/Google Chat/Groups."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            st = gchat.GchatStream(paths=paths, account="wade@ex.com")
            got = st.groupsDir("wade@ex.com", "20261218-100000")
            self.assertTrue(
                got.as_posix().endswith("20261218-100000/Takeout/Google Chat/Groups")
            )

    def test_discoverTargets(self) -> None:
        """Verify discoverTargets finds snapshot groups and explicit group_dirs."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            g_root = self._seedSnapshot(paths, "operator@example.com", "20261218-100000")
            st = gchat.GchatStream(paths=paths, account="operator@example.com")
            found = st.discoverTargets()
            self.assertEqual([t["group_slug"] for t in found], ["dm_alice", "space_ops"])

            exp = st.discoverTargets(group_dirs=[g_root / "DM alice"])
            self.assertEqual(len(exp), 1)
            self.assertEqual(exp[0]["group_slug"], "dm_alice")

    def test_getRaw(self) -> None:
        """Verify getRaw compacts groups, symlinks CAS media, and unlinks raw."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            g_root = self._seedSnapshot(paths, "operator@example.com", "20261218-100000")
            st = gchat.GchatStream(paths=paths, account="operator@example.com")
            res = st.getRaw(remove_original=True)
            self.assertEqual(res["stored"], 3)
            self.assertEqual(res["blobs_created"], 1)
            self.assertEqual(res["deleted_monoliths"], 2)
            self.assertFalse((g_root / "DM alice" / "messages.json").exists())
            self.assertTrue((g_root / "DM alice" / "File-diagram.png").is_symlink())

    def test_splitRaw(self) -> None:
        """Verify splitRaw writes 90-min DM + native Space threads and .pbl.gz."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths, "operator@example.com", "20261218-100000")
            st = gchat.GchatStream(paths=paths, account="operator@example.com")
            st.getRaw(remove_original=True)
            sp = st.splitRaw()
            idx = sp["index"]
            self.assertEqual(idx["group_count"], 2)
            self.assertEqual(idx["thread_count"], 3)
            self.assertEqual(idx["native_topic_threads"], 1)
            self.assertEqual(idx["gap_heuristic_threads"], 2)
            self.assertEqual(idx["message_count"], 3)

            day_p = st.dayLedger().dayPath("2026-12-18", "pbl.gz")
            self.assertTrue(day_p.is_file())
            ver = proto.EventFrameStore.verifyFile(day_p)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["frame_count"], 3)

    def test_cleanRaw(self) -> None:
        """Verify cleanRaw reports Tier-1 shards and Tier-2 readiness."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths, "operator@example.com", "20261218-100000")
            st = gchat.GchatStream(paths=paths, account="operator@example.com")
            self.assertFalse(st.cleanRaw()["ready"])
            st.ingest()
            audit = st.cleanRaw()
            self.assertTrue(audit["ready"])
            self.assertEqual(audit["tier1"]["pack_records"], 3)
            self.assertEqual(audit["day_ledger_count"], 1)

    def test_ingest(self) -> None:
        """Verify single-pass ingest returns output receipts and skips duplicates."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshot(paths, "operator@example.com", "20261218-100000")
            st = gchat.GchatStream(paths=paths, account="operator@example.com")
            r1 = st.ingest()
            self.assertEqual(r1["targets_found"], 2)
            self.assertGreaterEqual(len(r1["output_rel_paths"]), 3)
            r2 = st.ingest(skip_ingested=True)
            self.assertEqual(r2["targets_found"], 0)

    def test_ingest_dryrun(self) -> None:
        """Verify dry_run previews stitched threads without mutating disk."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            g_root = self._seedSnapshot(paths, "operator@example.com", "20261218-100000")
            st = gchat.GchatStream(paths=paths, account="operator@example.com")
            res = st.ingest(dry_run=True)
            self.assertTrue((g_root / "DM alice" / "messages.json").is_file())
            self.assertEqual(res["intermediary"]["thread_count"], 3)
            self.assertEqual(res["output_rel_paths"], [])
            self.assertIsNone(st.threadStore().loadIndex())

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps GchatStream cleanly."""
        importlib.import_module("mxy.qs.takeout.gchat.GchatStream")
        self.assertTrue(isinstance(gchat.GchatStream, type))


if __name__ == "__main__":
    unittest.main()
