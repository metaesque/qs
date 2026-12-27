#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.catalog.TitleNormalizer."""

import ast
import inspect
from pathlib import Path
import sys
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[7]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "common" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs.takeout.gemini import catalog, model  # noqa: E402  # TitleNormalizer, Chat, Prompt, Response, Turn


class TestTitleNormalizer(unittest.TestCase):
    """Verify canonical scope mapping, sprint guard, '(MMM D)', and word fit."""

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Build a bounded diagnostic message for assertTrue checks."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (val={buf[:120]!r})"

    def test_normScope(self) -> None:
        """Map uppercase/legacy prefixes to canonical repo or life scopes."""
        tn = catalog.TitleNormalizer
        cases = (
            ("HCIP", "hcip", False),
            ("hcip", "hcip", True),
            ("GemX", "chelax", False),
            ("gemx", "chelax", False),
            ("GemClaw", "chelax", False),
            ("chelax", "chelax", True),
            ("MetaMedia", "metamedia", False),
            ("MetaComm", "rfq", False),
            ("MetaAudio", "audiox", False),
            ("Metativity", "todo", False),
            ("Code/gemx", "chelax", False),
            ("code/hcip", "hcip", False),
            ("Philosophy", "Phil", False),
            ("Phil", "Phil", True),
            ("Tax", "Tax", True),
            ("Travel", "Travel", True),
            ("qs", "qs", True),
            ("hays75", "hays75", True),
            ("metafin", "metafin", True),
        )
        for raw, expected, is_canon in cases:
            self.assertEqual(tn.normScope(raw), expected, raw)
            self.assertEqual(tn.isCanonicalScope(raw), is_canon, raw)
        self.assertIsNone(tn.normScope("UnknownTopic"))

    def test_extractSprint(self) -> None:
        """Reject 'Sprint Mission Control' while matching true sprint IDs."""
        tn = catalog.TitleNormalizer
        for prose in (
            "GemX: Sprint Mission Control part 3",
            "Sprint Velocity Scorecard Review",
            "Sprint Planning Notes for December",
        ):
            sid, head = tn.extractSprint(prose)
            self.assertIsNone(sid, prose)
            self.assertIsNone(head, prose)

        sid1, head1 = tn.extractSprint("# Sprint P2.9: HUD Quarantine Self-Heal")
        self.assertEqual(sid1, "P2.9")
        self.assertEqual(head1, "HUD Quarantine Self-Heal")
        self.assertEqual(tn.mapSprintPrefix("P2.9"), "chelax")

        sid2, head2 = tn.extractSprint("Sprint QS-SYNC-TITLES - Mirror Dry-Run")
        self.assertEqual(sid2, "QS-SYNC-TITLES")
        self.assertEqual(head2, "Mirror Dry-Run")
        self.assertEqual(tn.mapSprintPrefix("QS-SYNC-TITLES"), "qs")

    def test_splitSeries(self) -> None:
        """Strip trailing 'part N' suffixes and format creation '(MMM D)'."""
        tn = catalog.TitleNormalizer
        base1, had1, lbl1 = tn.splitSeries("Sprint Mission Control part 3")
        self.assertEqual(base1, "Sprint Mission Control")
        self.assertTrue(had1)
        self.assertIsNone(lbl1)

        base2, had2, lbl2 = tn.splitSeries("800 VDC Busbar Audit (Part II)")
        self.assertEqual(base2, "800 VDC Busbar Audit")
        self.assertTrue(had2)
        self.assertIsNone(lbl2)

        base3, had3, lbl3 = tn.splitSeries("Sprint Mission Control (Dec 16)")
        self.assertEqual(base3, "Sprint Mission Control")
        self.assertFalse(had3)
        self.assertEqual(lbl3, "(Dec 16)")

        t_harv = model.Turn(
            chat_id="c_dt",
            timestamp_iso="",
            timestamp_utc="",
            timestamp_epoch=0.0,
            date_ymd="2026-12-16",
            prompt=model.Prompt("Turn 1"),
            response=model.Response("Reply 1"),
            turn_index=1,
            capture_source="gemx_harvest",
        )
        t_to = model.Turn(
            chat_id="c_dt",
            timestamp_iso="2026-12-04T09:00:00Z",
            timestamp_utc="2026-12-04T09:00:00Z",
            timestamp_epoch=1796374800.0,
            date_ymd="2026-12-04",
            prompt=model.Prompt("Turn 2"),
            response=model.Response("Reply 2"),
            turn_index=2,
            capture_source="google_takeout",
        )
        chat = model.Chat("c_dt", turns=[t_harv, t_to])
        self.assertEqual(tn.formatDateLabel(chat), "(Dec 4)")
        self.assertEqual(tn.formatDateLabel("2026-12-16"), "(Dec 16)")

    def test_fitTitle(self) -> None:
        """Enforce <=48-char word-boundary compaction with '(MMM D)' suffix."""
        tn = catalog.TitleNormalizer
        mc = tn.fitTitle(
            scope="GemX",
            words=["Sprint", "Mission", "Control"],
            date_label="(Dec 16)",
            max_chars=48,
        )
        self.assertEqual(mc, "chelax: Sprint Mission Control (Dec 16)")
        self.assertLessEqual(len(mc), 48)

        long_words = [
            "Behind-the-Meter", "800", "VDC", "Microgrid",
            "Protection", "Coordination", "Architecture",
        ]
        compacted = tn.fitTitle(
            scope="HCIP",
            words=long_words,
            date_label="(Dec 16)",
            max_chars=48,
        )
        self.assertLessEqual(len(compacted), 48)
        self.assertTrue(
            compacted.startswith("hcip: "),
            self._diag(compacted, "hcip: "),
        )
        self.assertTrue(
            compacted.endswith(" (Dec 16)"),
            self._diag(compacted, " (Dec 16)"),
        )
        self.assertTrue(
            "Coordinat " not in compacted,
            self._diag(compacted, "Coordinat ", want=False),
        )

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify TitleNormalizer stays <=240L with <=65L Option 1B methods."""
        src = Path(
            inspect.getsourcefile(catalog.TitleNormalizer) or ""
        ).read_text(encoding="utf-8")
        tree = ast.parse(src)
        pub_methods = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 240, node.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 65, node.name)
                if not node.name.startswith("_"):
                    pub_methods += 1
        self.assertLessEqual(pub_methods, 12)


if __name__ == "__main__":
    unittest.main()
