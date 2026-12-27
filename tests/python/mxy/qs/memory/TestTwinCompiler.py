#!/usr/bin/env python3
"""Unit tests for mxy.qs.memory.TwinCompiler."""

import argparse
import contextlib
import importlib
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


class TestTwinCompiler(unittest.TestCase):
    """Verify TwinCompiler privacy projections, zero-backtick packs, and CLI."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths inside a resolved temporary directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _seedRecords(store: memory.MemoryStore) -> None:
        """Seed records across public, family, advisor, private, and archived."""
        store.upsertRecords(
            [
                {
                    "kind": "MEM",
                    "scope": "user",
                    "category": "notation",
                    "slug": "meta_x_old",
                    "summary": "Legacy Meta(X) framing.",
                    "privacy_tier": "public",
                    "recorded_at": "2026-10-01",
                },
                {
                    "kind": "MEM",
                    "scope": "user",
                    "category": "notation",
                    "slug": "meta_x_core",
                    "summary": "Parameterized Meta(X) meta-framework.",
                    "supersedes": "meta_x_old",
                    "privacy_tier": "public",
                    "recorded_at": "2026-11-01",
                },
                {
                    "kind": "STORY",
                    "scope": "user",
                    "category": "biography",
                    "story_slug": "hays_irrigation",
                    "summary": "Hays farm irrigation planning.",
                    "privacy_tier": "family",
                    "recorded_at": "2026-11-12",
                },
                {
                    "kind": "MEM",
                    "scope": "project",
                    "category": "architecture",
                    "slug": "hcip_busbar",
                    "summary": "800 VDC microgrid busbar architecture.",
                    "privacy_tier": "advisor",
                    "recorded_at": "2026-11-20",
                },
                {
                    "kind": "MEM",
                    "scope": "user",
                    "category": "preference",
                    "slug": "cold_wallet_ops",
                    "summary": "Private cold-storage passphrase protocol.",
                    "privacy_tier": "private",
                    "recorded_at": "2026-12-01",
                },
                {
                    "kind": "MEM",
                    "scope": "user",
                    "category": "preference",
                    "slug": "retired_pref",
                    "summary": "Archived preference.",
                    "privacy_tier": "public",
                    "archived": True,
                },
            ]
        )

    def test_projectTier(self) -> None:
        """Verify projectTier enforces monotonic tiers, supersede, and guards."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = memory.MemoryStore(
                paths=paths, clockFn=lambda: "2026-12-06T10:00:00Z"
            )
            self._seedRecords(store)
            rows = store.loadRecords()
            rows.append(
                {
                    "kind": "MEM",
                    "scope": "user",
                    "category": "preference",
                    "slug": "leaked_api",
                    "summary": "Contains api_key marker accidentally marked public.",
                    "privacy_tier": "public",
                    "archived": False,
                }
            )

            pub = [r["slug"] for r in memory.TwinCompiler.projectTier(rows, "public")]
            fam = [r["slug"] for r in memory.TwinCompiler.projectTier(rows, "family")]
            adv = [r["slug"] for r in memory.TwinCompiler.projectTier(rows, "advisor")]
            priv = [
                r["slug"] for r in memory.TwinCompiler.projectTier(rows, "private")
            ]

            self.assertEqual(pub, ["meta_x_core"])
            self.assertEqual(fam, ["meta_x_core", "hays_irrigation"])
            self.assertEqual(adv, ["meta_x_core", "hcip_busbar"])
            self.assertIn("cold_wallet_ops", priv)
            self.assertNotIn("meta_x_old", priv)
            self.assertNotIn("retired_pref", priv)
            self.assertNotIn("leaked_api", pub)

            with self.assertRaises(ValueError):
                memory.TwinCompiler.projectTier(rows, "unknown_tier")

    def test_renderPersonaMd(self) -> None:
        """Verify all 5 Markdown renderers emit zero inline backticks or dashes."""
        sample = [
            {
                "kind": "MEM",
                "scope": "user",
                "category": "mental_model",
                "slug": "four_pillars",
                "summary": "Eudaimonia, Hedonia, Health, and Community.",
                "details": "Core evaluation pillars.",
                "source_ref": "@chat:c1",
                "recorded_at": "2026-11-05",
                "privacy_tier": "public",
                "archived": False,
            },
            {
                "kind": "STORY",
                "scope": "user",
                "category": "biography",
                "slug": "kodiak_tent",
                "story_slug": "kodiak_tent",
                "summary": "10x14 Kodiak canvas base-camp tent.",
                "details": "24V LiFePO4 battery bank.",
                "source_ref": "@chat:c2",
                "recorded_at": "2026-08-20",
                "privacy_tier": "public",
                "archived": False,
            },
        ]
        tc = memory.TwinCompiler
        docs = (
            tc.renderTimelineMd(sample, "public"),
            tc.renderValuesMd(sample, "public"),
            tc.renderModelsMd(sample, "public"),
            tc.renderStyleMd(sample, "public"),
            tc.renderPersonaMd(sample, "public"),
        )
        for doc in docs:
            self.assertNotIn("\x60", doc)
            self.assertNotIn("\u2014", doc)
        self.assertIn("kodiak_tent", docs[0])
        self.assertIn("four_pillars", docs[1])
        self.assertIn("Wade Holst", docs[4])

    def test_compileAll(self) -> None:
        """Verify compileAll writes 20 Markdown artifacts, manifests, and catalog."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            store = memory.MemoryStore(
                paths=paths, clockFn=lambda: "2026-12-06T12:00:00Z"
            )
            self._seedRecords(store)
            compiler = memory.TwinCompiler(
                paths=paths,
                store=store,
                clockFn=lambda: "2026-12-06T12:00:00Z",
            )
            res = compiler.compileAll()
            self.assertEqual(res["artifact_count"], 20)
            self.assertEqual(res["tiers"]["public"]["total_records"], 1)
            self.assertEqual(res["tiers"]["family"]["total_records"], 2)
            self.assertEqual(res["tiers"]["advisor"]["total_records"], 2)
            self.assertEqual(res["tiers"]["private"]["total_records"], 4)

            cat_path = paths.twinDir() / "catalog.json"
            self.assertTrue(cat_path.is_file())
            cat = json.loads(cat_path.read_text(encoding="utf-8"))
            self.assertEqual(cat["artifact_count"], 20)

    def test_runCli(self) -> None:
        """Verify configureParser, runCli Output receipts, and PEP 549 export."""
        importlib.import_module("mxy.qs.memory.TwinCompiler")
        self.assertTrue(isinstance(memory.TwinCompiler, type))

        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            sum_p = paths.chatAnalysisDir("c_twin") / "summary.md"
            sum_p.parent.mkdir(parents=True, exist_ok=True)
            sum_p.write_text(
                "# 2026-12-06\n[RECORDS_JSONL]\n"
                '{"kind":"MEM","scope":"user","category":"notation","slug":"m_pub","summary":"Public note.","privacy_tier":"public"}\n'
                "[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )

            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="cmd")
            memory.TwinCompiler.configureParser(sub)
            args = parser.parse_args(
                ["story-weaver", "--harvest", "--tier", "public"]
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = memory.TwinCompiler.runCli(paths, args)
            self.assertEqual(rc, 0)
            self.assertIn("[STORY-WEAVER]", buf.getvalue())
            self.assertIn(
                "  Output: qs/data/memory/story_weaver/catalog.json",
                buf.getvalue(),
            )


if __name__ == "__main__":
    unittest.main()
