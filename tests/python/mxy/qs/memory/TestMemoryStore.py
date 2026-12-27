#!/usr/bin/env python3
"""Unit tests for mxy.qs.memory.MemoryStore in isolated temporary workspaces."""

import contextlib
import importlib
import importlib.util
import io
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

from mxy import qs  # noqa: E402
from mxy.qs import memory  # noqa: E402


def _load_qs_takeout_module() -> object:
    """Import qs/bin/qs_takeout.py directly via importlib without CWD assumptions."""
    cli_path = PROJECT_ROOT / "bin" / "qs_takeout.py"
    spec = importlib.util.spec_from_file_location("qs_takeout_cli", cli_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestMemoryStore(unittest.TestCase):
    """Verify MemoryStore validation, idempotency, corpus scanning, Story Weaver, and CLI."""

    @staticmethod
    def _make_paths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths inside a resolved temporary directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    def test_flow_pep549_package_import(self) -> None:
        """Verify PEP 549 package import resolves MemoryStore class after direct import."""
        importlib.import_module("mxy.qs.memory.MemoryStore")
        pkg = importlib.import_module("mxy.qs.memory")
        resolved = getattr(pkg, "MemoryStore")
        self.assertTrue(isinstance(resolved, type))
        self.assertTrue(callable(resolved))
        self.assertTrue(hasattr(resolved, "validateRecord"))
        self.assertTrue(hasattr(resolved, "validate_record"))

    def test_validateRecord(self) -> None:
        """Verify validateRecord strips backticks and rejects DO-NOT-INGEST."""
        clean = memory.MemoryStore.validateRecord(
            {
                "kind": "MEM",
                "scope": "user",
                "category": "notation",
                "slug": "meta_x_family",
                "summary": "Wade Martin Holst uses \x60Meta(X)\x60\u2014parameterized meta-frameworks.",
                "details": "Includes Meta(D&D) with Paige Fletcher noted.",
                "source_ref": "@chat:abc123 @ T2",
                "recorded_at": "2026-12-05",
            }
        )
        self.assertEqual(clean["slug"], "meta_x_family")
        self.assertNotIn("\x60", clean["summary"])
        self.assertNotIn("\u2014", clean["summary"])
        self.assertIn("Wade Holst", clean["summary"])
        self.assertIn("Paige Holst", clean["details"])

        with self.assertRaises(ValueError):
            memory.MemoryStore.validateRecord(
                {
                    "kind": "MEM",
                    "scope": "user",
                    "category": "biography",
                    "slug": "bad_secret",
                    "summary": "Tagged [DO-NOT-INGEST-PERSONAL-OR-THIRD-PARTY] rumor.",
                }
            )
        with self.assertRaises(ValueError):
            memory.MemoryStore.validateRecord(
                {
                    "kind": "MEM",
                    "scope": "invalid",
                    "category": "notation",
                    "slug": "x",
                    "summary": "y",
                }
            )

    def test_upsertRecords(self) -> None:
        """Verify MEM upserts by (scope, slug) and STORY appends tellings."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(tmp)
            store = memory.MemoryStore(
                paths=paths, clockFn=lambda: "2026-12-05T18:00:00Z"
            )

            r1 = store.upsertRecords(
                [
                    {
                        "kind": "MEM",
                        "scope": "user",
                        "category": "preference",
                        "slug": "no_coffee",
                        "summary": "Wade does not drink coffee.",
                        "source_ref": "@chat:c1 @ T1",
                    },
                    {
                        "kind": "STORY",
                        "scope": "user",
                        "category": "biography",
                        "story_slug": "playa_earth_anchors",
                        "summary": "Driving screw anchors into Black Rock City playa.",
                        "recorded_at": "2026-09-02",
                        "source_ref": "@chat:c1 @ T4",
                    },
                ]
            )
            self.assertEqual(r1["added"], 2)
            self.assertEqual(r1["unchanged"], 0)

            r2 = store.upsertRecords(
                [
                    {
                        "kind": "MEM",
                        "scope": "user",
                        "category": "preference",
                        "slug": "no_coffee",
                        "summary": "Wade does not drink coffee.",
                        "source_ref": "@chat:c1 @ T1",
                    },
                    {
                        "kind": "STORY",
                        "scope": "user",
                        "category": "biography",
                        "story_slug": "playa_earth_anchors",
                        "summary": "Recounted torque limits on Penetrator anchors at Burning Man.",
                        "recorded_at": "2026-11-10",
                        "source_ref": "audio/data/calls/call1/summary.md",
                    },
                ]
            )
            self.assertEqual(r2["added"], 1)
            self.assertEqual(r2["unchanged"], 1)
            self.assertEqual(r2["total"], 3)

    def test_compileStore(self) -> None:
        """Verify compileStore scans QS and AudioX summaries and writes indexes."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(tmp)
            chat_sum = paths.chatAnalysisDir("chat001") / "summary.md"
            chat_sum.parent.mkdir(parents=True, exist_ok=True)
            chat_sum.write_text(
                "## 7. Audit\n\n[RECORDS_JSONL]\n"
                '{"kind":"FACT","topic":"metaclaw_tooling","date":"2026-12-01","status":"VERIFIED_FACT","fact":"x","supersedes":"","source":"@chat:chat001 @ T1"}\n'
                '{"kind":"MEM","scope":"workspace","category":"architecture","slug":"old_rule","summary":"Legacy \x60backtick\x60 rule\u2014v1","source":"@chat:chat001 @ T2","date":"2026-12-01"}\n'
                '{"kind":"MEM","scope":"workspace","category":"architecture","slug":"new_rule","summary":"Zero inline backtick law","supersedes":"old_rule","source":"@chat:chat001 @ T3","date":"2026-12-02"}\n'
                '{"kind":"MEM","scope":"user","category":"biography","slug":"forbidden_item","summary":"DO-NOT-INGEST secret","source":"@chat:chat001 @ T4"}\n'
                "[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )

            audiox_sum = (
                paths.projects_root / "audio" / "data" / "hcip" / "rec_01" / "summary.md"
            )
            audiox_sum.parent.mkdir(parents=True, exist_ok=True)
            audiox_sum.write_text(
                "[RECORDS_JSONL]\n"
                '{"kind":"STORY","scope":"user","category":"biography","story_slug":"myrias_parallel_days","summary":"Early parallel compiler work at Myrias.","date":"2026-11-15","source":"rec_01 @ 12m"}\n'
                "[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            legacy_sum = (
                paths.projects_root
                / "audio"
                / "data"
                / "_legacy_archive"
                / "old"
                / "summary.md"
            )
            legacy_sum.parent.mkdir(parents=True, exist_ok=True)
            legacy_sum.write_text(
                '[RECORDS_JSONL]\n{"kind":"MEM","scope":"user","category":"notation","slug":"skip_me","summary":"Should skip"}\n[/RECORDS_JSONL]\n',
                encoding="utf-8",
            )

            store = memory.MemoryStore(
                paths=paths, clockFn=lambda: "2026-12-05T19:00:00Z"
            )
            comp = store.compileStore(scan_corpus=True)
            self.assertEqual(comp["scan"]["scanned_files"], 2)
            self.assertEqual(comp["scan"]["extracted_count"], 3)
            self.assertEqual(comp["scan"]["rejected_count"], 1)
            self.assertEqual(comp["mem_count"], 2)
            self.assertEqual(comp["story_count"], 1)

            mem_md = paths.memoryMdPath().read_text(encoding="utf-8")
            stories_md = paths.storiesMdPath().read_text(encoding="utf-8")
            self.assertNotIn("\x60", mem_md)
            self.assertNotIn("\u2014", mem_md)
            self.assertIn("new_rule", mem_md)
            self.assertIn("## Superseded Memories", mem_md)
            self.assertIn("myrias_parallel_days", stories_md)

    def test_runCli_flags(self) -> None:
        """Verify qs_takeout.py memory --add, --story, --search, and -o."""
        cli = _load_qs_takeout_module()
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(tmp)
            root_str = str(paths.projects_root)

            buf_add = io.StringIO()
            with contextlib.redirect_stdout(buf_add):
                rc_add = cli.main(
                    [
                        "--projects-root",
                        root_str,
                        "memory",
                        "--add",
                        '{"kind":"STORY","scope":"user","category":"biography","story_slug":"kodiak_tent","summary":"Sleeps in 10x14 Kodiak tent during stays.","recorded_at":"2026-06-10","source_ref":"@chat:tent1"}',
                    ]
                )
            self.assertEqual(rc_add, 0)
            self.assertIn("  Output: qs/data/memory/memories.jsonl", buf_add.getvalue())
            self.assertIn("  Output: qs/data/memory/STORIES_INDEX.md", buf_add.getvalue())

            custom_out = paths.bundlesDir() / "story_query.md"
            buf_story = io.StringIO()
            with contextlib.redirect_stdout(buf_story):
                rc_story = cli.main(
                    [
                        "--projects-root",
                        root_str,
                        "memory",
                        "--story",
                        "kodiak_tent",
                        "-o",
                        str(custom_out),
                    ]
                )
            self.assertEqual(rc_story, 0)
            self.assertIn("  Output: qs/data/bundles/story_query.md", buf_story.getvalue())
            self.assertTrue(custom_out.is_file())

            buf_json = io.StringIO()
            with contextlib.redirect_stdout(buf_json):
                rc_srch = cli.main(
                    ["--projects-root", root_str, "memory", "--search", "Kodiak", "--json"]
                )
            self.assertEqual(rc_srch, 0)
            parsed_srch = json.loads(buf_json.getvalue())
            self.assertEqual(parsed_srch["count"], 1)

    def test_loadRecords(self) -> None:
        """Verify privacy_tier, archived defaults, and legacy JSONL loads."""
        rec_def = memory.MemoryStore.validateRecord(
            {
                "kind": "MEM",
                "scope": "user",
                "category": "notation",
                "slug": "m1",
                "summary": "Test",
            }
        )
        self.assertEqual(rec_def["privacy_tier"], "private")
        self.assertFalse(rec_def["archived"])

        rec_fam = memory.MemoryStore.validateRecord(
            {
                "kind": "STORY",
                "scope": "user",
                "category": "biography",
                "story_slug": "hays_farm",
                "summary": "Hays irrigation story.",
                "privacy_tier": "FAMILY",
                "archived": "true",
            }
        )
        self.assertEqual(rec_fam["privacy_tier"], "family")
        self.assertTrue(rec_fam["archived"])

        with self.assertRaises(ValueError):
            memory.MemoryStore.validateRecord(
                {"kind": "MEM", "slug": "bad_tier", "summary": "x", "privacy_tier": "secret"}
            )

        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(tmp)
            legacy_line = json.dumps(
                {
                    "kind": "MEM",
                    "scope": "user",
                    "category": "preference",
                    "slug": "legacy_row",
                    "summary": "Legacy 9-field record.",
                    "details": "",
                    "source_ref": "cli",
                    "recorded_at": "2026-12-01",
                    "supersedes": "",
                }
            )
            paths.memoriesPath().parent.mkdir(parents=True, exist_ok=True)
            paths.memoriesPath().write_text(legacy_line + "\n", encoding="utf-8")
            loaded = memory.MemoryStore(paths=paths).loadRecords()
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0]["privacy_tier"], "private")
            self.assertFalse(loaded[0]["archived"])

    def test_archiveRecord(self) -> None:
        """Verify archiveRecord hides rows and searchRecords filters tiers."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(tmp)
            store = memory.MemoryStore(
                paths=paths, clockFn=lambda: "2026-12-05T20:00:00Z"
            )
            store.upsertRecords(
                [
                    {
                        "kind": "MEM",
                        "scope": "user",
                        "category": "preference",
                        "slug": "pub_pref",
                        "summary": "Public engineering principle.",
                        "privacy_tier": "public",
                    },
                    {
                        "kind": "MEM",
                        "scope": "user",
                        "category": "biography",
                        "slug": "priv_bio",
                        "summary": "Private personal note.",
                        "privacy_tier": "private",
                    },
                ]
            )
            pub_hits = store.searchRecords(privacy_tier="public")
            self.assertEqual([r["slug"] for r in pub_hits], ["pub_pref"])

            arch_res = store.archiveRecord("priv_bio")
            self.assertEqual(arch_res["matched"], 1)
            self.assertEqual(arch_res["updated"], 1)
            self.assertEqual([r["slug"] for r in store.searchRecords()], ["pub_pref"])
            self.assertEqual(len(store.searchRecords(include_archived=True)), 2)

            mem_md = store.renderMemoryMd(store.loadRecords())
            self.assertIn("pub_pref", mem_md)
            self.assertNotIn("priv_bio", mem_md)

    def test_runCli_privacy(self) -> None:
        """Verify CLI --privacy-tier, --archive, and --include-archived flags."""
        cli = _load_qs_takeout_module()
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._make_paths(tmp)
            root_str = str(paths.projects_root)

            buf1 = io.StringIO()
            with contextlib.redirect_stdout(buf1):
                rc1 = cli.main(
                    [
                        "--projects-root",
                        root_str,
                        "memory",
                        "--add",
                        "Shared advisor context",
                        "--slug",
                        "adv_note",
                        "--privacy-tier",
                        "advisor",
                    ]
                )
            self.assertEqual(rc1, 0)

            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = cli.main(
                    [
                        "--projects-root",
                        root_str,
                        "memory",
                        "--privacy-tier",
                        "advisor",
                        "--json",
                    ]
                )
            self.assertEqual(rc2, 0)
            self.assertEqual(json.loads(buf2.getvalue())["count"], 1)

            buf3 = io.StringIO()
            with contextlib.redirect_stdout(buf3):
                rc3 = cli.main(
                    ["--projects-root", root_str, "memory", "--archive", "adv_note"]
                )
            self.assertEqual(rc3, 0)
            self.assertIn("[MEMORY ARCHIVE]", buf3.getvalue())

            buf4 = io.StringIO()
            with contextlib.redirect_stdout(buf4):
                cli.main(
                    [
                        "--projects-root",
                        root_str,
                        "memory",
                        "--privacy-tier",
                        "advisor",
                        "--json",
                    ]
                )
            self.assertEqual(json.loads(buf4.getvalue())["count"], 0)

            buf5 = io.StringIO()
            with contextlib.redirect_stdout(buf5):
                cli.main(
                    [
                        "--projects-root",
                        root_str,
                        "memory",
                        "--privacy-tier",
                        "advisor",
                        "--include-archived",
                        "--json",
                    ]
                )
            self.assertEqual(json.loads(buf5.getvalue())["count"], 1)


if __name__ == "__main__":
    unittest.main()
