#!/usr/bin/env python3
"""Unit tests for mxy.qs.memory.MemoryHarvester and CorpusMemoryHarvester shim."""

import argparse
import contextlib
import importlib
import io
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


class TestMemoryHarvester(unittest.TestCase):
    """Verify MemoryHarvester 5-file discovery, parsing, dedup, and CLI runs."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char diagnostic string for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[:120]!r})"

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths inside a resolved temporary directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    def test_discoverTargets(self) -> None:
        """Prefer analysis.md and analysis_part_* over summary.md and parts."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            c_five = paths.chatAnalysisDir("a_chat_5file")
            c_five.mkdir(parents=True, exist_ok=True)
            (c_five / "analysis.md").write_text("# Forensic\n", encoding="utf-8")
            (c_five / "summary.md").write_text("# Zero-JSONL Brief\n", encoding="utf-8")
            (c_five / "analysis_part_01_of_02.md").write_text("# Part\n", encoding="utf-8")

            c_apart = paths.chatAnalysisDir("b_chat_ana_parts")
            c_apart.mkdir(parents=True, exist_ok=True)
            (c_apart / "analysis.md").write_text("", encoding="utf-8")
            (c_apart / "analysis_part_01_of_02.md").write_text("# AP1\n", encoding="utf-8")
            (c_apart / "summary.md").write_text("# Brief\n", encoding="utf-8")
            (c_apart / "summary_part_01_of_02.md").write_text("# SP1\n", encoding="utf-8")

            c_leg = paths.chatAnalysisDir("c_chat_legacy")
            c_leg.mkdir(parents=True, exist_ok=True)
            (c_leg / "summary.md").write_text("# Legacy Full\n", encoding="utf-8")

            c_lpart = paths.chatAnalysisDir("d_chat_leg_parts")
            c_lpart.mkdir(parents=True, exist_ok=True)
            (c_lpart / "summary.md").write_text(
                "# Brief\n- **project_version:** 12\n- **layer_b_epoch:** 1\n",
                encoding="utf-8",
            )
            (c_lpart / "summary_part_01_of_02.md").write_text("# LP1\n", encoding="utf-8")

            ax_root = paths.projects_root / "audio" / "data"
            (ax_root / "a_call_legacy").mkdir(parents=True, exist_ok=True)
            (ax_root / "a_call_legacy" / "summary.md").write_text("# Legacy Call\n", encoding="utf-8")
            (ax_root / "z_call_5file").mkdir(parents=True, exist_ok=True)
            (ax_root / "z_call_5file" / "analysis.md").write_text("# Call Ana\n", encoding="utf-8")
            (ax_root / "z_call_5file" / "summary.md").write_text("# Call Brief\n", encoding="utf-8")
            (ax_root / "_legacy_archive" / "old").mkdir(parents=True, exist_ok=True)
            (ax_root / "_legacy_archive" / "old" / "analysis.md").write_text(
                "# Old\n", encoding="utf-8"
            )

            harvester = memory.MemoryHarvester(paths=paths)
            targets = harvester.discoverTargets()
            streams = [
                (t["stream"], Path(t["path"]).parent.name, Path(t["path"]).name)
                for t in targets
            ]
            self.assertEqual(
                streams,
                [
                    ("chat", "a_chat_5file", "analysis.md"),
                    ("chat_part", "b_chat_ana_parts", "analysis_part_01_of_02.md"),
                    ("chat", "c_chat_legacy", "summary.md"),
                    ("chat_part", "d_chat_leg_parts", "summary_part_01_of_02.md"),
                    ("audiox", "a_call_legacy", "summary.md"),
                    ("audiox", "z_call_5file", "analysis.md"),
                ],
            )

    def test_inferProvenance(self) -> None:
        """Verify inferProvenance resolves @chat refs, map dates, and headers."""
        with tempfile.TemporaryDirectory() as tmp:
            p_chat = Path(tmp).resolve() / "analysis.md"
            p_chat.write_text("# Date: 2026-11-28\n", encoding="utf-8")
            src1, dt1 = memory.MemoryHarvester.inferProvenance(
                {"stream": "chat", "chat_id": "abc123", "rel_path": "x", "path": p_chat},
                "# Date: 2026-11-28\n",
                chat_dates={"abc123": "2026-11-20"},
            )
            self.assertEqual(src1, "@chat:abc123")
            self.assertEqual(dt1, "2026-11-20")

            p_part = Path(tmp).resolve() / "analysis_part_01_of_02.md"
            p_part.write_text("# Analysis 2026-12-01\n", encoding="utf-8")
            src2, dt2 = memory.MemoryHarvester.inferProvenance(
                {
                    "stream": "chat_part",
                    "chat_id": "def456",
                    "rel_path": "y",
                    "path": p_part,
                },
                p_part.read_text(encoding="utf-8"),
            )
            self.assertEqual(src2, "@chat:def456#analysis_part_01_of_02")
            self.assertEqual(dt2, "2026-12-01")

    def test_harvestMd_tolerant(self) -> None:
        """Verify harvestMd skips malformed lines, rejects forbidden, fixes refs."""
        mid_name = "Wade " + "Martin " + "Holst"
        md = (
            "## Records\n\n[RECORDS_JSONL]\n"
            "not-json-at-all\n"
            '{"kind":"FACT","fact":"non-memory ignored"}\n'
            '{"kind":"MEM","scope":"user","category":"biography","slug":"bad","summary":"DO-NOT-INGEST x"}\n'
            f'{{"kind":"MEM","scope":"user","category":"notation","slug":"meta_x","summary":"{mid_name} notation.","source":"Turn 4"}}\n'
            '{"story_slug":"hays_bee","summary":"Paige Fletcher pollination ops.","source":"T7"}\n'
            "[/RECORDS_JSONL]\n"
        )
        res = memory.MemoryHarvester.harvestMd(
            md,
            default_source_ref="@chat:c99#analysis_part_01_of_02",
            default_recorded_at="2026-12-05",
        )
        self.assertEqual(res["extracted_count"], 2)
        self.assertEqual(res["rejected_count"], 1)
        self.assertEqual(res["malformed_count"], 1)
        self.assertEqual(res["ignored_kind_count"], 1)
        self.assertEqual(res["records"][0]["source_ref"], "@chat:c99 @ Turn 4")
        s0 = res["records"][0]["summary"]
        s1 = res["records"][1]["summary"]
        self.assertTrue("Wade Holst" in s0, self._diag(s0, "Wade Holst"))
        self.assertEqual(res["records"][1]["kind"], "STORY")
        self.assertTrue("Paige Holst" in s1, self._diag(s1, "Paige Holst"))

    def test_harvestMd_layera(self) -> None:
        """Filter 9-Kind Layer-A RECORDS_JSONL to MEM and STORY records only."""
        lines = [
            "### [RECORDS_JSONL]",
            '{"kind":"FACT","topic":"electrical","fact":"800 VDC busway"}',
            '{"kind":"QUOTE","speaker":"Wade","quote":"Check losses."}',
            '{"kind":"PERSON","slug":"todd","name":"Todd"}',
            '{"kind":"DEPENDENCY","slug":"dep_1","detail":"Transformer lead"}',
            '{"kind":"QA","question":"Busway voltage?","answer":"800 VDC"}',
            '{"kind":"ISSUE","slug":"iss_1","summary":"Thermal margin"}',
            '{"kind":"TICKLER","slug":"tck_1","summary":"Confirm quote"}',
            '{"kind":"MEM","scope":"workspace","category":"architecture","slug":"dag_5f","summary":"5-file corpus DAG."}',
            '{"kind":"STORY","scope":"user","category":"biography","story_slug":"bus_story","summary":"Busway review."}',
            "### [/RECORDS_JSONL]",
        ]
        res = memory.MemoryHarvester.harvestMd(
            "\n".join(lines),
            default_source_ref="@chat:five01",
            default_recorded_at="2026-12-10",
        )
        self.assertEqual(res["extracted_count"], 2)
        self.assertEqual(res["ignored_kind_count"], 7)
        self.assertEqual(res["rejected_count"], 0)
        self.assertEqual(res["malformed_count"], 0)
        self.assertEqual(
            [r["kind"] for r in res["records"]], ["MEM", "STORY"]
        )

    def test_dedupRecords(self) -> None:
        """Verify dedupRecords merges MEM by slug and keeps distinct STORY refs."""
        raw = [
            {
                "kind": "MEM",
                "scope": "user",
                "slug": "pref_tea",
                "summary": "No coffee v1.",
                "details": "Detailed context.",
                "recorded_at": "2026-10-01",
                "privacy_tier": "private",
            },
            {
                "kind": "MEM",
                "scope": "user",
                "slug": "pref_tea",
                "summary": "No coffee v2.",
                "details": "",
                "recorded_at": "",
            },
            {
                "kind": "STORY",
                "scope": "user",
                "slug": "playa_rig",
                "summary": "Telling 1",
                "source_ref": "@chat:a",
            },
            {
                "kind": "STORY",
                "scope": "user",
                "slug": "playa_rig",
                "summary": "Telling 2",
                "source_ref": "@chat:b",
            },
        ]
        deduped, dup_count = memory.MemoryHarvester.dedupRecords(raw)
        self.assertEqual(dup_count, 1)
        self.assertEqual(len(deduped), 3)
        self.assertEqual(deduped[0]["summary"], "No coffee v2.")
        self.assertEqual(deduped[0]["details"], "Detailed context.")
        self.assertEqual(deduped[0]["privacy_tier"], "private")

    def test_harvestCorpus(self) -> None:
        """Harvest analysis.md while ignoring zero-JSONL Layer-B1 summary.md."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            c_dir = paths.chatAnalysisDir("c_harv")
            c_dir.mkdir(parents=True, exist_ok=True)
            (c_dir / "analysis.md").write_text(
                "# 2026-12-06\n[RECORDS_JSONL]\n"
                '{"kind":"MEM","scope":"workspace","category":"architecture","slug":"mod_imports","summary":"Module-only imports."}\n'
                "[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            (c_dir / "summary.md").write_text(
                "# 5-Min Executive Brief\nZero JSONL human brief.\n",
                encoding="utf-8",
            )
            store = memory.MemoryStore(
                paths=paths, clockFn=lambda: "2026-12-06T12:00:00Z"
            )
            harvester = memory.MemoryHarvester(paths=paths, store=store)

            dry_out = paths.bundlesDir() / "dry_harvest.json"
            dry_rep = harvester.harvestCorpus(dry_run=True, output_path=dry_out)
            self.assertTrue(dry_rep["dry_run"])
            self.assertEqual(dry_rep["harvested_count"], 1)
            self.assertFalse(paths.memoriesPath().exists())
            self.assertTrue(dry_out.is_file())

            live_rep = harvester.harvestCorpus(dry_run=False)
            self.assertEqual(live_rep["harvested_count"], 1)
            self.assertEqual(len(store.loadRecords()), 1)
            self.assertTrue(paths.memoryMdPath().is_file())

    def test_runCli(self) -> None:
        """Verify configureParser, runCli Output receipts, and PEP 549 export."""
        importlib.import_module("mxy.qs.memory.MemoryHarvester")
        self.assertTrue(isinstance(memory.MemoryHarvester, type))

        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ext_dir = Path(tmp).resolve() / "ext_audiox"
            (ext_dir / "rec1").mkdir(parents=True, exist_ok=True)
            (ext_dir / "rec1" / "analysis.md").write_text(
                "# 2026-12-06\n[RECORDS_JSONL]\n"
                '{"kind":"STORY","scope":"user","category":"biography","story_slug":"van_trip","summary":"Transit overland."}\n'
                "[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            (ext_dir / "rec1" / "summary.md").write_text(
                "# Brief\nNo JSONL.\n", encoding="utf-8"
            )

            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="cmd")
            memory.MemoryHarvester.configureParser(sub)
            self.assertTrue("\x60" not in parser.format_help())
            args = parser.parse_args(
                [
                    "harvest-memories",
                    "--no-default-audiox",
                    "--audiox-dir",
                    str(ext_dir),
                ]
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = memory.MemoryHarvester.runCli(paths, args)
            self.assertEqual(rc, 0)
            out_txt = buf.getvalue()
            self.assertTrue(
                "[HARVEST-MEMORIES]" in out_txt,
                self._diag(out_txt, "[HARVEST-MEMORIES]"),
            )
            self.assertTrue(
                "  Output: qs/data/memory/memories.jsonl" in out_txt,
                self._diag(out_txt, "memories.jsonl"),
            )


if __name__ == "__main__":
    unittest.main()
