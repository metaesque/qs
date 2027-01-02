#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.store.GeminiStream."""

import json
from pathlib import Path
import sys
import tempfile
from typing import Any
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
from mxy.qs import takeout  # noqa: E402  # ProgressReporter
from mxy.qs.takeout.gemini import model, store  # noqa: E402  # Chat, Prompt, Response, Turn, ChatSyncAuditor, GeminiStream, IntermediaryStore

_LT = "\x3c"
_GT = "\x3e"


class TestGeminiStream(unittest.TestCase):
    """Verify GeminiStream snapshot resolution, CAS archival, and ingestion."""

    @staticmethod
    def _seedWorkspace(tmp_dir: str) -> Any:
        """Seed isolated Paths with two JSON snapshots and one attachment."""
        base = Path(tmp_dir).resolve()
        proj_root = base / "projects"
        cas_root = base / "cas"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (proj_root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=proj_root, archiveRoot=cas_root, environ={})

        s1_dir = paths.geminiDir("wade", "20261201-010000")
        s1_dir.mkdir(parents=True, exist_ok=True)
        (s1_dir / "spec-0123456789abcdef.txt").write_text("# Spec\n", encoding="utf-8")
        (s1_dir / "unlinked-fedcba9876543210.txt").write_text("extra\n", encoding="utf-8")
        (s1_dir / "scratch.bak").write_text("ignore\n", encoding="utf-8")
        (s1_dir / ".cas_link_tmp_99").write_text("tmp\n", encoding="utf-8")
        (s1_dir / "MyActivity.json").write_text(
            json.dumps(
                [
                    {
                        "header": "Gemini Apps",
                        "title": "Prompted [HIGH]\nReview spec",
                        "time": "2026-12-01T00:30:00.000Z",
                        "subtitles": [
                            {"name": "-  spec.txt", "url": "spec-0123456789abcdef.txt"}
                        ],
                        "details": [{"url": "https://gemini.google.com/app/c01"}],
                        "safeHtmlItem": [{"html": f"{_LT}p{_GT}Reviewed.{_LT}/p{_GT}"}],
                    }
                ]
            ),
            encoding="utf-8",
        )

        s2_dir = paths.geminiDir("wade", "20261202-010000")
        s2_dir.mkdir(parents=True, exist_ok=True)
        (s2_dir / "MyActivity.json").write_text(
            json.dumps(
                [
                    {
                        "header": "Gemini Apps",
                        "title": "Prompted Follow up",
                        "time": "2026-12-02T00:30:00.000Z",
                        "details": [{"url": "https://gemini.google.com/app/c01"}],
                        "safeHtmlItem": [{"html": f"{_LT}p{_GT}Done.{_LT}/p{_GT}"}],
                    }
                ]
            ),
            encoding="utf-8",
        )
        return paths

    def test_listSnapshotFiles(self) -> None:
        """Filter core/transient files and resolve snapshot directories."""
        cls = store.GeminiStream
        self.assertEqual(cls.STREAM_NAME, qs.Paths.STREAM_GEMINI)
        self.assertEqual(store.IntermediaryStore.STREAM_NAME, qs.Paths.STREAM_GEMINI)
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            s1_dir = paths.geminiDir("wade", "20261201-010000")
            files = cls.listSnapshotFiles(s1_dir)
            self.assertEqual(
                files,
                [
                    "scratch.bak",
                    "spec-0123456789abcdef.txt",
                    "unlinked-fedcba9876543210.txt",
                ],
            )
            self.assertEqual(cls.listSnapshotFiles(s1_dir / "missing"), [])

            stream = cls(paths=paths, account="wade")
            self.assertIsInstance(
                stream.intermediaryStore(), store.IntermediaryStore
            )
            self.assertEqual(
                stream.resolveSnapshots(),
                ["20261201-010000", "20261202-010000"],
            )
            self.assertEqual(
                stream.resolve_snapshots(snapshot_ids=["20261201-010000"]),
                ["20261201-010000"],
            )
            with self.assertRaises(FileNotFoundError):
                stream.resolveSnapshots(snapshot_ids=["20990101-000000"])

    def test_getRaw(self) -> None:
        """Verify dry-run vs live CAS archival and getRaw cell compaction."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            stream = store.GeminiStream(paths=paths, account="wade")
            dry_raw = stream.getRaw(
                snapshot_ids=["20261201-010000"], dry_run=True
            )
            self.assertTrue(dry_raw["dry_run"])
            self.assertEqual(dry_raw["blobs_created"], 2)

            live_raw = stream.get_raw_data(
                snapshot_ids=["20261201-010000"],
                compact_activity=True,
                remove_original_activity=True,
            )
            self.assertEqual(live_raw["blobs_created"], 2)
            s1_dir = paths.geminiDir("wade", "20261201-010000")
            self.assertTrue((s1_dir / "spec-0123456789abcdef.txt").is_symlink())
            self.assertTrue((s1_dir / "MyActivity.manifest.json.gz").is_file())
            self.assertFalse((s1_dir / "MyActivity.json").exists())

    def test_ingest(self) -> None:
        """Verify incremental ingest, skip_ingested, splitRaw, and cleanRaw."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            stream = store.GeminiStream(paths=paths, account="wade")
            msgs: list[str] = []
            rep = takeout.ProgressReporter(sink_fn=msgs.append, every_entries=1)

            r1 = stream.ingest(
                snapshot_ids=["20261201-010000"], progress=rep
            )
            self.assertEqual(r1["chats_created"], 1)
            self.assertEqual(r1["turns_added"], 1)
            self.assertGreaterEqual(len(msgs), 1)

            r2 = stream.splitRaw(skip_ingested=True)
            self.assertEqual(r2["snapshots_skipped"], ["20261201-010000"])
            self.assertEqual(r2["snapshots_processed"], ["20261202-010000"])
            self.assertEqual(r2["turns_added"], 1)

            clean = stream.cleanRaw()
            self.assertEqual(clean["ready_chats"], 1)
            self.assertEqual(clean["ready_turns"], 2)

            rebuilt = stream.ingest(from_scratch=True, archive_files=False)
            self.assertEqual(len(rebuilt["snapshots_processed"]), 2)
            self.assertEqual(rebuilt["turns_added"], 2)

    def test_ingest_delta(self) -> None:
        """Verify incremental manifest deltas skip unchanged cells and clean raw."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            s2_dir = paths.geminiDir("wade", "20261202-010000")
            s1_items = json.loads(
                (
                    paths.geminiDir("wade", "20261201-010000")
                    / "MyActivity.json"
                ).read_text(encoding="utf-8")
            )
            s2_items = json.loads(
                (s2_dir / "MyActivity.json").read_text(encoding="utf-8")
            )
            (s2_dir / "MyActivity.json").write_text(
                json.dumps([*s1_items, *s2_items]), encoding="utf-8"
            )

            stream = store.GeminiStream(paths=paths, account="wade")
            r1 = stream.ingest(
                snapshot_ids=["20261201-010000"], compact_activity=True
            )
            self.assertEqual(r1["turns_added"], 1)
            self.assertFalse(
                (
                    paths.geminiDir("wade", "20261201-010000")
                    / "MyActivity.json"
                ).exists()
            )

            r2 = stream.ingest(
                snapshot_ids=["20261202-010000"],
                compact_activity=True,
                remove_original_activity=False,
            )
            self.assertEqual(r2["delta_cells_skipped"], 1)
            self.assertEqual(r2["turns_added"], 1)
            self.assertTrue((s2_dir / "MyActivity.json").is_file())
            self.assertTrue((s2_dir / "MyActivity.manifest.json.gz").is_file())

    def test_ingest_mirror(self) -> None:
        """Union-merge historical Takeout turns without clobbering ChatX mirror."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedWorkspace(tmp)
            m_dir = paths.chatMirrorsDir("wade") / "c01"
            f5 = "\x60" * 5
            rich_md = (
                "Rich local ChatX reply with full code capture.\n\n"
                f"{f5}text\n[FILE:qs/lib/sample.py]\nval = 42\n[/FILE:qs/lib/sample.py]\n{f5}"
            )
            m_turn = model.Turn(
                chat_id="c01",
                timestamp_iso="2026-12-02T00:30:00Z",
                timestamp_utc="2026-12-02T00:30:00Z",
                timestamp_epoch=1796171400.0,
                date_ymd="2026-12-02",
                prompt=model.Prompt("Follow up"),
                response=model.Response(rich_md),
                turn_index=2,
                capture_source="gemx_live",
            )
            m_chat = model.Chat(
                chat_id="c01",
                account="wade",
                title="Mirror Rich Spec Review",
                turns=[m_turn],
                capture_source="gemx_live",
            )
            store.ChatSyncAuditor.syncMirrorDir(m_dir, m_chat)

            stream = store.GeminiStream(paths=paths, account="wade")
            res = stream.ingest(archive_files=False)
            self.assertEqual(res["chats_created"], 1)
            loaded = stream.intermediaryStore("wade").loadChat("c01")
            assert loaded is not None
            self.assertEqual(len(loaded.turns), 2)
            by_prompt = {t.prompt.markdown.strip(): t for t in loaded.turns}
            self.assertIn("Follow up", by_prompt)
            self.assertTrue(
                "Rich local ChatX reply" in by_prompt["Follow up"].response.markdown
            )
            self.assertIn(
                "qs/lib/sample.py", by_prompt["Follow up"].response.emitted_files
            )


if __name__ == "__main__":
    unittest.main()
