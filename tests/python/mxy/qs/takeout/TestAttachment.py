#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.Attachment."""

import importlib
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

from mxy.qs import takeout  # noqa: E402


class TestAttachment(unittest.TestCase):
    """Verify Attachment filename parsing, 4-step href resolution, and CAS."""

    def test_parseFilename(self) -> None:
        """Verify parseFilename extracts 16-hex tokens, dup index, and logical."""
        parsed = takeout.Attachment.parseFilename(
            "AGENTS-0123456789abcdef_2.md"
        )
        self.assertTrue(parsed["has_token"])
        self.assertEqual(parsed["stem"], "AGENTS")
        self.assertEqual(parsed["turn_token"], "0123456789abcdef")
        self.assertEqual(parsed["dup_index"], 2)
        self.assertEqual(parsed["logical_name"], "AGENTS.md")

        plain = takeout.Attachment.parseFilename("notes_without_token.txt")
        self.assertFalse(plain["has_token"])
        self.assertEqual(plain["logical_name"], "notes_without_token.txt")

    def test_isArtifactName(self) -> None:
        """Verify isArtifactName accepts valid -16hex files and skips scratch."""
        self.assertTrue(
            takeout.Attachment.isArtifactName("spec-fedcba9876543210.txt")
        )
        self.assertFalse(
            takeout.Attachment.isArtifactName("spec-fedcba9876543210.txt.bak")
        )
        self.assertFalse(takeout.Attachment.isArtifactName("MyActivity.html"))

    def test_resolveHref(self) -> None:
        """Verify 4-step exact, percent, colon, and extension-remapped matches."""
        with tempfile.TemporaryDirectory() as tmp:
            snap_dir = Path(tmp).resolve() / "Gemini Apps"
            snap_dir.mkdir(parents=True, exist_ok=True)
            for fname in (
                "MyActivity.json",
                "exact-1111222233334444.png",
                "my notes-2222333344445555.pdf",
                "12_30_log-3333444455556666.txt",
                "DESIGN-4444555566667777.txt",
            ):
                (snap_dir / fname).write_text("x", encoding="utf-8")

            idx = takeout.Attachment.indexSnapshotDir(snap_dir)
            self.assertNotIn("MyActivity.json", idx["exact"])
            self.assertEqual(
                takeout.Attachment.resolveHref(
                    "exact-1111222233334444.png", idx
                ),
                "exact-1111222233334444.png",
            )
            self.assertEqual(
                takeout.Attachment.resolveHref(
                    "my%20notes-2222333344445555.pdf", idx
                ),
                "my notes-2222333344445555.pdf",
            )
            self.assertEqual(
                takeout.Attachment.resolveHref(
                    "12:30_log-3333444455556666.txt", idx
                ),
                "12_30_log-3333444455556666.txt",
            )
            self.assertEqual(
                takeout.Attachment.resolveHref(
                    "DESIGN-4444555566667777.md", idx
                ),
                "DESIGN-4444555566667777.txt",
            )
            self.assertIsNone(
                takeout.Attachment.resolveHref("https://google.com/a.png", idx)
            )

    def test_applyCasResult(self) -> None:
        """Verify applyCasResult populates CAS paths and round-trips dicts."""
        att = takeout.Attachment(
            href="DESIGN-4444555566667777.md",
            resolved_filename="DESIGN-4444555566667777.txt",
        )
        self.assertEqual(att.logical_name, "DESIGN.md")
        self.assertEqual(att.turn_token, "4444555566667777")

        sha = "abcdef0123456789" * 4
        att.applyCasResult(
            {
                "sha256": sha,
                "md5": "00112233445566778899aabbccddeeff",
                "size_bytes": 512,
                "canonical_ext": ".md",
            }
        )
        self.assertEqual(att.cas_rel_path, f"abc/{sha}.md")
        restored = takeout.Attachment.fromDict(att.toDict())
        self.assertEqual(restored.sha256, sha)
        self.assertEqual(restored.size_bytes, 512)
        self.assertEqual(restored.cas_rel_path, att.cas_rel_path)

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export and snake_case alias on Attachment."""
        importlib.import_module("mxy.qs.takeout.Attachment")
        self.assertTrue(isinstance(takeout.Attachment, type))
        inst = takeout.Attachment(href="run-0123456789abcdef.py")
        self.assertEqual(inst.to_dict()["logical_name"], "run.py")


if __name__ == "__main__":
    unittest.main()
