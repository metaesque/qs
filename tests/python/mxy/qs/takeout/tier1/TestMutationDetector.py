#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.tier1.MutationDetector."""

import importlib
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

from mxy.qs import takeout  # noqa: E402  # ActivityCell
from mxy.qs.takeout import tier1  # noqa: E402  # MutationDetector

_LT = "\x3c"
_GT = "\x3e"


class TestMutationDetector(unittest.TestCase):
    """Verify logical identity, 1.5s boundary matching, upgrades, and diffs."""

    @staticmethod
    def _mkHtml(
        prompt: str, ts_local: str, resp_html: str, chat_id: str = "chat01"
    ) -> takeout.ActivityCell:
        """Build a synthetic MDL HTML ActivityCell fixture."""
        ac = takeout.ActivityCell
        body = (
            f"Prompted\xa0{prompt}{_LT}br{_GT}"
            f"{ts_local}{_LT}br{_GT}{resp_html}"
        )
        caption = (
            f"{_LT}b{_GT}Products:{_LT}/b{_GT}{_LT}br{_GT}Gemini Apps{_LT}br{_GT}"
            f"{_LT}b{_GT}Details:{_LT}/b{_GT}{_LT}br{_GT}"
            f'{_LT}a href="https://gemini.google.com/app/{chat_id}"{_GT}Chat{_LT}/a{_GT}'
        )
        return ac(
            header_title="Gemini Apps",
            body_html=body,
            caption_html=caption,
            source_format="html",
        )

    @staticmethod
    def _mkJson(
        prompt: str, utc_ts: str, resp_html: str, chat_id: str = "chat01"
    ) -> takeout.ActivityCell:
        """Build a synthetic JSON ActivityCell fixture."""
        return takeout.ActivityCell.fromJsonItem(
            {
                "header": "Gemini Apps",
                "title": f"Prompted {prompt}",
                "time": utc_ts,
                "safeHtmlItem": [{"html": resp_html}],
                "products": ["Gemini Apps"],
                "details": [
                    {"url": f"https://gemini.google.com/app/{chat_id}"}
                ],
            }
        )

    def test_extractIdentity(self) -> None:
        """Verify HTML and JSON cards yield matching chat, bucket, and hash."""
        h_cell = self._mkHtml(
            "Check microgrid bus",
            "Nov 21, 2026, 9:00:00 AM MST",
            f"{_LT}p{_GT}800 VDC verified.{_LT}/p{_GT}",
            chat_id="AbC123",
        )
        j_cell = self._mkJson(
            "Check microgrid bus",
            "2026-11-21T16:00:00.400Z",
            f"{_LT}p{_GT}800 VDC verified.{_LT}/p{_GT}",
            chat_id="abc123",
        )
        hi = tier1.MutationDetector.extractIdentity(h_cell)
        ji = tier1.MutationDetector.extractIdentity(j_cell)
        self.assertEqual(hi["chat_id"], "abc123")
        self.assertEqual(ji["chat_id"], "abc123")
        self.assertEqual(hi["prompt_hash16"], ji["prompt_hash16"])
        self.assertEqual(hi["semantic_sha"], ji["semantic_sha"])
        self.assertNotEqual(hi["content_sha256"], ji["content_sha256"])

    def test_observe(self) -> None:
        """Verify novel, unchanged, and persistent logical index reload."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "stream_cas"
            det = tier1.MutationDetector(
                root, clock_fn=lambda: "2026-12-18T02:00:00Z"
            )
            c1 = self._mkJson(
                "Explain LiFePO4 float",
                "2026-12-01T10:00:00.000Z",
                f"{_LT}p{_GT}Hold 13.6 V.{_LT}/p{_GT}",
            )
            r1 = det.observe(c1, snapshot_id="20261201", save=True)
            self.assertEqual(r1["status"], "novel")
            self.assertFalse(r1["mutated"])

            reloaded = tier1.MutationDetector(root)
            r2 = reloaded.observe(c1, snapshot_id="20261206", save=True)
            self.assertEqual(r2["status"], "unchanged")
            self.assertEqual(reloaded.stats()["logical_count"], 1)

    def test_observe_upgrade(self) -> None:
        """Verify cross-format HTML-to-JSON upgrade avoids false mutation."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "stream_cas"
            det = tier1.MutationDetector(
                root, clock_fn=lambda: "2026-12-18T02:00:00Z"
            )
            h_cell = self._mkHtml(
                "Compare inverters",
                "Nov 21, 2026, 9:00:00 AM MST",
                f"{_LT}p{_GT}Use 800 VDC architecture.{_LT}/p{_GT}",
            )
            j_cell = self._mkJson(
                "Compare inverters",
                "2026-11-21T16:00:00.900Z",
                f"{_LT}p{_GT}Use 800 VDC architecture.{_LT}/p{_GT}",
            )
            r1 = det.observe(h_cell, snapshot_id="20261121", save=True)
            r2 = det.observe(j_cell, snapshot_id="20261206", save=True)
            self.assertEqual(r1["status"], "novel")
            self.assertEqual(r2["status"], "format_upgrade")
            self.assertEqual(r2["logical_id"], r1["logical_id"])
            self.assertEqual(det.loadMutations(), [])
            entry = det.lookupLogical(r1["logical_id"])
            assert entry is not None
            self.assertEqual(len(entry["known_shas"]), 2)
            self.assertEqual(entry["latest_format"], "json")

    def test_observe_boundary(self) -> None:
        """Verify +/-1 adjacent 1.5s bucket matching pairs boundary timestamps."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "stream_cas"
            det = tier1.MutationDetector(root)
            # 2026-12-01T10:00:01.400Z vs 10:00:02.100Z cross a 1.5s boundary (0.7s apart).
            c1 = self._mkJson(
                "Boundary check",
                "2026-12-01T10:00:01.400Z",
                f"{_LT}p{_GT}Original text.{_LT}/p{_GT}",
            )
            c2 = self._mkJson(
                "Boundary check",
                "2026-12-01T10:00:02.100Z",
                f"{_LT}p{_GT}Retroactively edited text.{_LT}/p{_GT}",
            )
            r1 = det.observe(c1, snapshot_id="s1")
            r2 = det.observe(c2, snapshot_id="s2", save=True)
            self.assertEqual(r2["status"], "mutated")
            self.assertEqual(r2["logical_id"], r1["logical_id"])
            self.assertEqual(r2["mutation"]["mutation_kind"], "response_edit")

    def test_observe_redaction(self) -> None:
        """Verify retroactive citation redaction logs structured diff safely."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "stream_cas"
            det = tier1.MutationDetector(
                root, clock_fn=lambda: "2026-12-18T02:05:00Z"
            )
            orig = self._mkJson(
                "Summarize attached PDF",
                "2026-12-01T12:00:00.000Z",
                f"{_LT}ul{_GT}{_LT}li{_GT}Section 3 specifies 2.5 MW CHP.{_LT}/li{_GT}{_LT}/ul{_GT}",
            )
            redacted = self._mkJson(
                "Summarize attached PDF",
                "2026-12-01T12:00:00.000Z",
                f"{_LT}ul{_GT}{_LT}li{_GT}.{_LT}/li{_GT}{_LT}/ul{_GT}",
            )
            det.observe(orig, snapshot_id="20261201")
            res = det.observe(
                redacted,
                snapshot_id="20261206",
                prev_record=orig.toRecordDict(),
                save=True,
            )
            self.assertTrue(res["mutated"])
            self.assertEqual(
                res["mutation"]["mutation_kind"], "citation_redaction"
            )
            self.assertLess(res["mutation"]["response_char_delta"], 0)
            self.assertTrue("2.5 MW CHP" in res["mutation"]["diff_excerpt"])

            muts = det.loadMutations()
            self.assertEqual(len(muts), 1)
            self.assertEqual(muts[0]["prev_sha"], orig.cell_sha256)
            self.assertEqual(muts[0]["curr_sha"], redacted.cell_sha256)

    def test_observeBatch(self) -> None:
        """Verify observeBatch handles non-Prompted events and batch counts."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "stream_cas"
            det = tier1.MutationDetector(root)
            c1 = self._mkJson(
                "Turn one",
                "2026-12-01T08:00:00.000Z",
                f"{_LT}p{_GT}Resp one{_LT}/p{_GT}",
            )
            ev = takeout.ActivityCell.fromJsonItem(
                {
                    "header": "Gemini Apps",
                    "title": "Cleared previous feedback",
                    "time": "2026-12-01T08:05:00.000Z",
                }
            )
            res = det.observeBatch([c1, ev, c1], snapshot_id="20261201")
            self.assertEqual(res["total"], 3)
            self.assertEqual(res["novel"], 2)
            self.assertEqual(res["unchanged"], 1)
            self.assertEqual(len(res["ordered_logical_ids"]), 3)
            self.assertTrue(det.indexPath().is_file())

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps MutationDetector cleanly."""
        importlib.import_module("mxy.qs.takeout.tier1.MutationDetector")
        self.assertTrue(isinstance(tier1.MutationDetector, type))


if __name__ == "__main__":
    unittest.main()
