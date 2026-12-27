#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gchat.Tier1Store."""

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
from mxy.core import archive  # noqa: E402  # CasArchiveStore
from mxy.qs.takeout import gchat  # noqa: E402  # ChatStreamer, Tier1Store


class TestTier1Store(unittest.TestCase):
    """Verify adaptive per-group Tier-1 slices, mutations, parity, and rebuild."""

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
    def _writeGroup(
        g_dir: Path,
        messages: list,
        name: str = "",
        media_bytes: bytes | None = None,
    ) -> Path:
        """Write group_info.json, messages.json, and optional media file."""
        g_dir.mkdir(parents=True, exist_ok=True)
        (g_dir / "group_info.json").write_text(
            json.dumps(
                {
                    "name": name,
                    "members": [
                        {"name": "Alice", "email": "alice@example.com"},
                        {"name": "Wade", "email": "operator@example.com"},
                    ],
                }
            ),
            encoding="utf-8",
        )
        (g_dir / "messages.json").write_text(
            json.dumps({"messages": messages}, indent=2), encoding="utf-8"
        )
        if media_bytes is not None:
            (g_dir / "File-note.png").write_bytes(media_bytes)
        return g_dir

    @staticmethod
    def _msg(mid: str, ts: str, text: str, state: str = "ACTIVE") -> dict:
        """Build one raw Google Chat message dict."""
        row = {
            "creator": {"name": "Alice", "email": "alice@example.com"},
            "created_date": ts,
            "text": text,
            "message_id": mid,
            "message_state": state,
        }
        return row

    def test_manifestPathFor(self) -> None:
        """Verify manifestPathFor places messages.manifest.json.gz in group_dir."""
        p = gchat.Tier1Store.manifestPathFor(Path("/tmp/Groups/DM a1"))
        self.assertEqual(p.name, "messages.manifest.json.gz")

    def test_unitSha256(self) -> None:
        """Verify unitSha256 recomputes canonical SHA-256 over raw_message."""
        raw = self._msg("m1", "2026-12-18T10:00:00Z", "Hello")
        norm = gchat.ChatStreamer.normalizeMessage(
            raw, group_info={"group_id": "DM a1", "group_slug": "dm_a1"}
        )
        self.assertEqual(gchat.Tier1Store.unitSha256(norm), norm["content_sha256"])
        self.assertEqual(gchat.Tier1Store.unitSha256({}), "")

    def test_compactGroup(self) -> None:
        """Verify compactGroup deduplicates CAS, verifies parity, and unlinks."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            cas = archive.CasArchiveStore(paths.casRoot())
            t1 = gchat.Tier1Store(
                paths.streamCasDir("gchat"), cas_store=cas, paths=paths
            )
            g1 = self._writeGroup(
                paths.takeoutDir("wade", "20261218-100000")
                / "Google Chat"
                / "Groups"
                / "DM alice",
                [
                    {
                        **self._msg("m1", "2026-12-18T10:00:00Z", "Check pic"),
                        "attached_files": [
                            {"export_name": "File-note.png", "original_name": "note.png"}
                        ],
                    },
                    self._msg("m2", "2026-12-18T10:05:00Z", "Got it"),
                ],
                media_bytes=b"\x89PNG\r\n\x1a\nNOTE-BYTES",
            )
            res = t1.compactGroup(
                g1, account="wade", snapshot_id="20261218-100000", remove_original=True
            )
            self.assertEqual(res["stored_count"], 2)
            self.assertEqual(res["novel_count"], 2)
            self.assertEqual(res["blobs_created"], 1)
            self.assertTrue(res["parity_ok"])
            self.assertTrue(res["deleted_raw_monolith"])
            self.assertFalse((g1 / "messages.json").exists())
            self.assertTrue((g1 / "messages.manifest.json.gz").is_file())
            self.assertTrue((g1 / "File-note.png").is_symlink())
            self.assertEqual(res["promoted_months"], [])

            units = list(t1.iterManifest(res["manifest_path"]))
            self.assertEqual(len(units[0]["attached_files"][0]["sha256"]), 64)

    def test_compactGroup_promote(self) -> None:
        """Verify heavy contact auto-promotes to UTC-Day while light stays Month."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = gchat.Tier1Store(
                root / "stream_cas",
                month_promote_count=100,
                day_promote_count=2,
            )
            light = self._writeGroup(
                root / "Groups" / "DM light",
                [self._msg("l1", "2026-12-01T08:00:00Z", "Ping")],
            )
            heavy = self._writeGroup(
                root / "Groups" / "DM heavy",
                [
                    self._msg("h1", "2026-12-01T08:00:00Z", "Burst 1"),
                    self._msg("h2", "2026-12-01T08:01:00Z", "Burst 2"),
                    self._msg("h3", "2026-12-01T08:02:00Z", "Burst 3"),
                ],
            )
            r_light = t1.compactGroup(light, snapshot_id="s1", remove_original=False)
            r_heavy = t1.compactGroup(heavy, snapshot_id="s1", remove_original=False)
            self.assertEqual(r_light["promoted_months"], [])
            self.assertEqual(r_heavy["promoted_months"], ["2026-12"])

            st = t1.stats()
            self.assertEqual(st["promoted_groups"], ["dm_heavy"])
            heavy_shards = t1.groupStore("dm_heavy").pack_shard.stats()["shards"]
            self.assertIn(
                "packs/2026/2026-12/2026-12-01_p001.jsonl.gz", heavy_shards
            )

    def test_compactGroup_mutations(self) -> None:
        """Verify edits, DELETED states, and vanished messages log non-destructively."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = gchat.Tier1Store(
                root / "stream_cas", clock_fn=lambda: "2026-12-18T12:00:00Z"
            )
            g_s1 = self._writeGroup(
                root / "snap1" / "DM bob",
                [
                    self._msg("m1", "2026-12-18T09:00:00Z", "Original draft"),
                    self._msg("m2", "2026-12-18T09:05:00Z", "Will vanish"),
                    self._msg("m3", "2026-12-18T09:10:00Z", "Will delete"),
                ],
            )
            r1 = t1.compactGroup(g_s1, snapshot_id="s1", remove_original=False)
            orig_shas = [u["content_sha256"] for u in t1.iterManifest(r1["manifest_path"])]

            g_s2 = self._writeGroup(
                root / "snap2" / "DM bob",
                [
                    self._msg("m1", "2026-12-18T09:00:00Z", "Edited final"),
                    self._msg("m3", "2026-12-18T09:10:00Z", "", state="DELETED"),
                ],
            )
            r2 = t1.compactGroup(g_s2, snapshot_id="s2", remove_original=False)
            self.assertEqual(r2["mutation_count"], 3)
            muts = t1.loadMutations()
            by_lid = {m["logical_id"]: m for m in muts}
            self.assertEqual(by_lid["gchat:dm_bob:m1"]["kind"], "edited")
            self.assertEqual(by_lid["gchat:dm_bob:m3"]["kind"], "deleted")
            self.assertEqual(
                by_lid["gchat:dm_bob:m2"]["reason"], "absent_in_snapshot"
            )
            # Original immutable blobs remain readable in Tier-1 pack shards.
            self.assertIsNotNone(t1.groupStore("dm_bob").getUnit(orig_shas[0]))
            self.assertIsNotNone(t1.groupStore("dm_bob").getUnit(orig_shas[1]))

    def test_compactGroup_dryrun(self) -> None:
        """Verify dry_run preserves messages.json and writes zero shards."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = gchat.Tier1Store(root / "stream_cas")
            g_dir = self._writeGroup(
                root / "Groups" / "DM dry",
                [self._msg("d1", "2026-12-18T10:00:00Z", "Dry check")],
            )
            res = t1.compactGroup(g_dir, dry_run=True, remove_original=True)
            self.assertEqual(res["novel_count"], 1)
            self.assertFalse(res["deleted_raw_monolith"])
            self.assertTrue((g_dir / "messages.json").is_file())
            self.assertFalse((g_dir / "messages.manifest.json.gz").exists())
            self.assertEqual(t1.stats()["pack_records"], 0)

    def test_verifyParity(self) -> None:
        """Verify verifyParity catches tampered raw_message payloads."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = gchat.Tier1Store(root / "stream_cas")
            g_dir = self._writeGroup(
                root / "Groups" / "DM check",
                [self._msg("p1", "2026-12-18T10:00:00Z", "Intact")],
            )
            res = t1.compactGroup(g_dir, snapshot_id="s1", remove_original=False)
            m_path = Path(res["manifest_path"])
            self.assertTrue(t1.verifyParity(m_path, expected_count=1)["ok"])

            unit = next(t1.iterManifest(m_path))
            t1_bad = gchat.Tier1Store(root / "bad_cas")
            tampered = dict(unit)
            tampered["raw_message"] = {**unit["raw_message"], "text": "Tampered"}
            t1_bad.groupStore("dm_check").putUnit(tampered["content_sha256"], tampered)
            fail = t1_bad.verifyParity(m_path, expected_count=1)
            self.assertFalse(fail["ok"])
            self.assertEqual(len(fail["digest_mismatches"]), 1)

    def test_reconstructMessages(self) -> None:
        """Verify reconstructMessages rebuilds streamable messages.json in O(1) RAM."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            t1 = gchat.Tier1Store(root / "stream_cas")
            g_dir = self._writeGroup(
                root / "Groups" / "Space Ops",
                [
                    self._msg("r1", "2026-12-18T10:00:00Z", "Step 1"),
                    self._msg("r2", "2026-12-18T10:01:00Z", "Step 2"),
                ],
                name="Ops Room",
            )
            res = t1.compactGroup(g_dir, snapshot_id="s1", remove_original=True)
            m_path = Path(res["manifest_path"])

            ver = t1.reconstructMessages(m_path, verify_only=True)
            self.assertTrue(ver["ok"])
            self.assertEqual(ver["message_count"], 2)

            out_p = root / "rebuilt_messages.json"
            reb = t1.reconstructMessages(m_path, output_path=out_p)
            self.assertTrue(reb["ok"])
            re_streamed = list(gchat.ChatStreamer.iterFile(out_p))
            self.assertEqual([m["text"] for m in re_streamed], ["Step 1", "Step 2"])

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps Tier1Store cleanly."""
        importlib.import_module("mxy.qs.takeout.gchat.Tier1Store")
        self.assertTrue(isinstance(gchat.Tier1Store, type))


if __name__ == "__main__":
    unittest.main()
