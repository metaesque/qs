#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.catalog.RawHeaderExtractor."""

import ast
import inspect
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
from mxy.qs.takeout.gemini import catalog  # noqa: E402  # RawHeaderExtractor
from mxy.qs.takeout.gemini import model  # noqa: E402  # Chat, Prompt, Response, Turn
from mxy.qs.takeout.gemini import store  # noqa: E402  # IntermediaryStore


class TestRawHeaderExtractor(unittest.TestCase):
    """Verify raw JSON merging, provider resolution, and zero-copy views."""

    def test_extractRawProvider(self) -> None:
        """Resolve provider precedence across raw fields and URLs."""
        ext = catalog.RawHeaderExtractor
        self.assertEqual(ext.extractRawProvider({}, []), "gemini")
        self.assertEqual(
            ext.extractRawProvider({"provider": "Claude"}, []), "claude"
        )
        self.assertEqual(
            ext.extract_raw_provider({"url": "https://chatgpt.com/c/abc"}, []),
            "chatgpt",
        )
        self.assertEqual(
            ext.extractRawProvider(
                {"url": "https://gemini.google.com/app/abc"},
                [{"provider": "grok"}],
            ),
            "grok",
        )
        with self.assertRaises(ValueError):
            ext.extractRawProvider({"provider": "unknown"}, [])

    def test_loadRawPayload(self) -> None:
        """Merge mirror and Tier-2 raw JSON payloads and backfill provider."""
        ext = catalog.RawHeaderExtractor
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = qs.Paths(projectsRoot=root, environ={})
            istore = store.IntermediaryStore(paths, "wade")
            self.assertIsNone(ext.readJsonMapping(root / "missing.json"))

            cid = "c_merge_raw_0001"
            i_path = istore.chatPath(cid)
            i_path.parent.mkdir(parents=True, exist_ok=True)
            i_path.write_text(
                json.dumps(
                    {
                        "chat_id": cid,
                        "provider": "claude",
                        "sprint_id": "QS-1",
                        "snapshot_ids": ["snap_a"],
                        "turns": [
                            {
                                "turn_id": "t1",
                                "turn_index": 1,
                                "timestamp_epoch": 100.0,
                                "timestamp_utc": "2026-12-06T00:01:40Z",
                                "prompt": {"markdown": "First prompt"},
                                "response": {"markdown": "First response"},
                            },
                            {
                                "turn_id": "t2",
                                "turn_index": 2,
                                "timestamp_epoch": 200.0,
                                "timestamp_utc": "2026-12-06T00:03:20Z",
                                "prompt": {"markdown": "Second prompt"},
                                "response": {"markdown": "Second response"},
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            m_path = paths.chatMirrorsDir("wade") / cid / "chat.json"
            m_path.parent.mkdir(parents=True, exist_ok=True)
            m_path.write_text(
                json.dumps(
                    {
                        "chat_id": cid,
                        "title": "Claude Architecture Review",
                        "capture_source": "gemx_live",
                        "turns": [
                            {
                                "turn_id": "t1",
                                "turn_index": 1,
                                "timestamp_epoch": 100.0,
                                "timestamp_utc": "2026-12-06T00:01:40Z",
                                "prompt": {"markdown": "First prompt"},
                                "response": {"markdown": "First response"},
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            merged = ext.loadRawPayload(paths, "wade", cid, [1, 10], [1, 10])
            assert merged is not None
            self.assertEqual(merged["provider"], "claude")
            self.assertEqual(merged["sprint_id"], "QS-1")
            self.assertEqual(len(merged["turns"]), 2)

    def test_classifyRawArch(self) -> None:
        """Classify dud, sprint, and rd archetypes and infer sprint_id."""
        ext = catalog.RawHeaderExtractor
        self.assertEqual(ext.classifyRawArch({}, [], "Empty"), "dud")
        t_sprint = model.Turn(
            chat_id="c_sp_1234",
            timestamp_iso="2026-12-06T12:00:00Z",
            timestamp_utc="2026-12-06T12:00:00Z",
            timestamp_epoch=1796625600.0,
            date_ymd="2026-12-06",
            prompt=model.Prompt("# Sprint CLEAN-QS: Catalog Subpackage"),
            response=model.Response("Blueprint ready."),
            turn_index=1,
            provider="chatgpt",
        )
        chat = model.Chat(chat_id="c_sp_1234", account="wade", turns=[t_sprint])
        self.assertEqual(ext.inferSprintId(chat), "CLEAN-QS")
        self.assertEqual(
            ext.matchSprintBlobs([], "Title", ["- Sprint: S-99"]), "S-99"
        )

    def test_buildHeaderFromRaw(self) -> None:
        """Verify raw header parity with chatToRawView, artifacts, and bounds."""
        ext = catalog.RawHeaderExtractor
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = qs.Paths(projectsRoot=root, environ={})
            paths.bundlesDir().mkdir(parents=True, exist_ok=True)
            (paths.bundlesDir() / "chat_c_grok_hdr1_digest.md").write_text(
                "# Digest\n", encoding="utf-8"
            )
            turn = model.Turn(
                chat_id="c_grok_hdr1",
                timestamp_iso="2026-12-06T15:00:00Z",
                timestamp_utc="2026-12-06T15:00:00Z",
                timestamp_epoch=1796636400.0,
                date_ymd="2026-12-06",
                prompt=model.Prompt("Evaluate HCIP microgrid harmonics."),
                response=model.Response("Distortion stays below IEEE 519 limits."),
                turn_index=1,
                provider="grok",
            )
            chat = model.Chat(
                chat_id="c_grok_hdr1", account="wade", turns=[turn]
            )
            hdr_raw = ext.buildHeaderFromRaw(
                paths, "wade", chat.chat_id, chat.toDict(), 1796636400.0, 0.0
            )
            hdr_view = ext.build_header_from_raw(
                paths,
                "wade",
                chat.chat_id,
                ext.chatToRawView(chat),
                1796636400.0,
                0.0,
            )
            self.assertEqual(hdr_raw["provider"], "grok")
            self.assertTrue(hdr_raw["is_bundled"])
            self.assertEqual(hdr_raw, hdr_view)

        src_text = Path(inspect.getsourcefile(ext) or "").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(src_text)
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 650, node.name
                )
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.end_lineno:
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 65, node.name
                )


if __name__ == "__main__":
    unittest.main()
