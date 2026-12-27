#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.corpus.ManifestBuilder."""

import ast
import inspect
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
from mxy.qs.takeout.gemini import corpus, model, store  # noqa: E402  # ManifestBuilder, Chat, Prompt, Response, Turn, IntermediaryStore


class TestManifestBuilder(unittest.TestCase):
    """Verify ManifestBuilder 5-file wave modes, grouping, AudioX queue, and OPSEC."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[:120]!r})"

    @staticmethod
    def _seedWorkspace(root: Path) -> Any:
        """Seed temporary workspace prompts and HCIP baseline files."""
        mb = corpus.ManifestBuilder
        for proj in ("qs", "hcip", "audio"):
            for sub in ("bin", "data", "docs", "lib", "tests"):
                (root / proj / sub).mkdir(parents=True, exist_ok=True)
        (root / "config" / "prompts" / "profiles").mkdir(
            parents=True, exist_ok=True
        )
        (root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
        (root / "config" / "prompts" / "profiles" / "gemini_web.md").write_text(
            "# Web\n", encoding="utf-8"
        )
        (root / "hcip" / "data" / "hcip_llm_v11.md").write_text(
            "# HCIP v11\n", encoding="utf-8"
        )
        for rel, body in (
            (
                mb.PROMPT_RECORDING_REL,
                "Synthesize {{ITEM_NAME}} v{{VERSION}} {{CONTEXT_ATTACHMENT_LIST}}\n",
            ),
            (
                mb.PROMPT_CHAT_T1_REL,
                "Analyze {{CHAT_ID}} v{{VERSION}} ep={{LAYER_A_EPOCH}} sha={{PROMPT_SHA12}}\n",
            ),
            (
                mb.PROMPT_CHAT_T2_REL,
                "Details {{CHAT_ID}} v{{VERSION}} {{CONTEXT_ATTACHMENT_LIST}}\n",
            ),
        ):
            dst = root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(body, encoding="utf-8")
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _seedChats(paths: Any) -> None:
        """Seed substantive, grouped tiny, and personal chats in Tier-2 store."""
        istore = store.IntermediaryStore(paths, "wade")
        sub_turns = [
            model.Turn(
                chat_id="sub_12t",
                timestamp_iso=f"2026-12-01T10:{i:02d}:00Z",
                timestamp_utc=f"2026-12-01T10:{i:02d}:00Z",
                timestamp_epoch=1796120000.0 + i * 60,
                date_ymd="2026-12-01",
                prompt=model.Prompt(f"Evaluate HCIP 800 VDC busway turn {i}."),
                response=model.Response("Verified 800 VDC feeder coordination."),
                turn_index=i,
            )
            for i in range(1, 12)
        ]
        tiny_chats = [
            model.Chat(
                f"tiny_{k}",
                account="wade",
                turns=[
                    model.Turn(
                        chat_id=f"tiny_{k}",
                        timestamp_iso="2026-12-02T12:00:00Z",
                        timestamp_utc="2026-12-02T12:00:00Z",
                        timestamp_epoch=1796212800.0 + k,
                        date_ymd="2026-12-02",
                        prompt=model.Prompt(
                            f"Evaluate HCIP SE 30 BRID turnout check #{k}."
                        ),
                        response=model.Response(
                            "Verified BRID turnout elevation and trench."
                        ),
                        turn_index=1,
                    )
                ],
            )
            for k in range(1, 5)
        ]
        other_chat = model.Chat(
            "personal_hike",
            account="wade",
            turns=[
                model.Turn(
                    chat_id="personal_hike",
                    timestamp_iso="2026-12-03T12:00:00Z",
                    timestamp_utc="2026-12-03T12:00:00Z",
                    timestamp_epoch=1796299200.0,
                    date_ymd="2026-12-03",
                    prompt=model.Prompt(
                        "Recommend a scenic three-hour wooded river canyon trail in Oregon with waterfalls."
                    ),
                    response=model.Response(
                        "Silver Falls Trail of Ten Falls offers a 7.2-mile canyon loop past ten waterfalls."
                    ),
                    turn_index=1,
                )
            ],
        )
        istore.upsertChats(
            [
                model.Chat("sub_12t", account="wade", turns=sub_turns),
                *tiny_chats,
                other_chat,
            ]
        )

    def test_normWaveMode(self) -> None:
        """Validate wave_mode defaults, flags, alias, and invalid inputs."""
        mb = corpus.ManifestBuilder
        self.assertEqual(mb.normWaveMode(), "both")
        self.assertEqual(mb.normWaveMode(summaries_only=True), "summaries_only")
        self.assertEqual(
            mb.normalize_wave_mode(details_only=True), "details_only"
        )
        with self.assertRaises(ValueError):
            mb.normWaveMode(summaries_only=True, details_only=True)
        with self.assertRaises(ValueError):
            mb.normWaveMode("bad_mode")

    def test_renderTemplate(self) -> None:
        """Verify template placeholder hydration strips backticks cleanly."""
        mb = corpus.ManifestBuilder
        rendered = mb.renderTemplate("Chat {{ID}}\n", {"ID": "\x60c01\x60"})
        self.assertEqual(rendered, "Chat c01\n")

    def test_classifySizing(self) -> None:
        """Classify chats into substantive, tiny, and medium buckets."""
        mb = corpus.ManifestBuilder
        self.assertEqual(mb.classifySizing(12, 1000), "solo_substantive")
        self.assertEqual(mb.classifySizing(2, 4000), "groupable_tiny")
        self.assertEqual(mb.classifySizing(3, 18000), "solo_medium")

    def test_buildChatManifest_layers(self) -> None:
        """Emit 5-file Turn-1/Turn-2 outputs and details_only Layer-B queues."""
        mb = corpus.ManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            self._seedChats(paths)

            man = mb.buildChatManifest(paths=paths, version=11, account="wade")
            self.assertEqual(man["candidate_chat_count"], 5)
            solo_sess = man["sessions"][0]
            self.assertEqual(
                solo_sess["turn_1"]["expected_outputs"],
                ["qs/data/analysis/sub_12t/analysis.md"],
            )
            self.assertEqual(
                solo_sess["turn_2"]["expected_outputs"],
                [
                    "qs/data/analysis/sub_12t/summary.md",
                    "qs/data/analysis/sub_12t/details.md",
                ],
            )

            sub_dir = paths.chatAnalysisDir("sub_12t")
            sub_dir.mkdir(parents=True, exist_ok=True)
            (sub_dir / "analysis.md").write_text(
                "# Analysis\n[RECORDS_JSONL]\n{}\n[/RECORDS_JSONL]\n", "utf-8"
            )
            det_man = mb.buildChatManifest(
                paths=paths, version=11, account="wade", details_only=True
            )
            self.assertEqual(det_man["candidate_chat_count"], 1)
            d_t1 = det_man["sessions"][0]["turn_1"]
            self.assertTrue("qs/data/analysis/sub_12t/analysis.md" in d_t1["files"])
            self.assertEqual(
                d_t1["expected_outputs"],
                [
                    "qs/data/analysis/sub_12t/summary.md",
                    "qs/data/analysis/sub_12t/details.md",
                ],
            )

    def test_buildChatManifest_legacy(self) -> None:
        """Fallback to summary.md on Turn 1 when legacy summary_part_* exists."""
        mb = corpus.ManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            self._seedChats(paths)

            sub_dir = paths.chatAnalysisDir("sub_12t")
            sub_dir.mkdir(parents=True, exist_ok=True)
            (sub_dir / "summary_part_01_of_02.md").write_text(
                "# Part 1\n", encoding="utf-8"
            )
            leg_man = mb.buildChatManifest(
                paths=paths, version=11, account="wade"
            )
            leg_sess = leg_man["sessions"][0]
            self.assertEqual(
                leg_sess["turn_1"]["expected_outputs"],
                ["qs/data/analysis/sub_12t/summary.md"],
            )
            self.assertEqual(
                leg_sess["turn_2"]["expected_outputs"],
                ["qs/data/analysis/sub_12t/details.md"],
            )

    def test_buildChatManifest_pilot(self) -> None:
        """Select newest non-project chat in pilot mode without Layer B."""
        mb = corpus.ManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedWorkspace(root)
            self._seedChats(paths)

            with_other = mb.buildChatManifest(
                paths=paths,
                version=11,
                account="wade",
                include_other=True,
                pilot=True,
            )
            p_sess = with_other["sessions"][0]
            self.assertEqual(p_sess["chat_ids"], ["personal_hike"])
            self.assertEqual(
                p_sess["turn_1"]["expected_outputs"],
                [
                    "qs/data/analysis/personal_hike/analysis.md",
                    "qs/data/analysis/personal_hike/summary.md",
                ],
            )
            self.assertIsNone(p_sess["turn_2"])

    def test_buildAudioxQueue(self) -> None:
        """Build AudioX 5-file synthesis queue across summaries_only and both."""
        mb = corpus.ManifestBuilder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            self._seedWorkspace(root)
            ax_root = root / "hcip" / "data" / "audio"
            m_dir = ax_root / "meetings" / "20261129-call"
            p_dir = ax_root / "misc" / "20261128-personal"
            r_dir = ax_root / "meetings" / "20261130-raw"
            for d in (m_dir, p_dir, r_dir):
                d.mkdir(parents=True)
            (m_dir / "transcript.md").write_text(
                "[00:01] **Wade Holst:** Line.\n" * 16, encoding="utf-8"
            )
            (p_dir / "transcript.md").write_text(
                "[00:01] **Wade Holst:** Note.\n" * 16, encoding="utf-8"
            )
            (p_dir / "item_meta.json").write_text(
                json.dumps({"skipLayerB": True}), encoding="utf-8"
            )
            (r_dir / "original.m4a").write_bytes(b"m4a")

            q_sum = mb.buildAudioxQueue(
                root, ax_root, version=11, summaries_only=True
            )
            self.assertEqual(q_sum["queued_item_count"], 2)
            self.assertEqual(
                q_sum["raw_audio_untranscribed"], ["meetings/20261130-raw"]
            )
            by_name = {it["item_name"]: it for it in q_sum["items"]}
            self.assertEqual(
                by_name["20261129-call"]["expected_outputs"],
                ["meetings/20261129-call/analysis.md"],
            )
            self.assertEqual(
                by_name["20261128-personal"]["expected_outputs"],
                [
                    "misc/20261128-personal/analysis.md",
                    "misc/20261128-personal/summary.md",
                ],
            )

            q_both = mb.buildAudioxQueue(root, ax_root, version=11)
            by_both = {it["item_name"]: it for it in q_both["items"]}
            self.assertEqual(
                by_both["20261129-call"]["expected_outputs"],
                [
                    "meetings/20261129-call/analysis.md",
                    "meetings/20261129-call/summary.md",
                    "meetings/20261129-call/details.md",
                ],
            )

    def test_renderFamilyDigest(self) -> None:
        """Scrub OPSEC lines, middle name, and currency symbols from digest."""
        mb = corpus.ManifestBuilder
        raw_notes = "\n".join(
            [
                "- Confirmed NW corner of SE 30.",
                "- Floor 7.25 USD/GPU-hr on Vera Rubin NVL72 [TIER-1-PROJECT-OPSEC].",
                "- Cost CA" + chr(36) + "50,000 for Wade " + "Martin " + "Holst.",
            ]
        )
        fam = mb.renderFamilyDigest(raw_notes)
        self.assertTrue(
            "50,000 CAD for Wade Holst." in fam,
            self._diag(fam, "50,000 CAD"),
        )
        for bad in ("7.25", "Vera Rubin", "\x60"):
            self.assertTrue(bad not in fam, self._diag(fam, bad, want=False))

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify ManifestBuilder honors AST <615L class and <=65L methods."""
        src = Path(inspect.getsourcefile(corpus.ManifestBuilder) or "").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(src)
        pub_methods = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLess(node.end_lineno - node.lineno + 1, 615, node.name)
        for node in ast.walk(tree):
            if (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.end_lineno
            ):
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 65, node.name
                )
                if not node.name.startswith("_"):
                    pub_methods += 1
        self.assertLessEqual(pub_methods, 12)


if __name__ == "__main__":
    unittest.main()
