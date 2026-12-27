#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.HtmlReader."""

import importlib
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

from mxy.qs import takeout  # noqa: E402

_LT = "\x3c"
_GT = "\x3e"


class TestHtmlReader(unittest.TestCase):
    """Verify HtmlReader chunked streaming, cell-CAS compaction, and exports."""

    @staticmethod
    def _buildOuterCell(body_text: str, chat_id: str) -> str:
        """Build one complete MDL outer-cell HTML card string."""
        ac = takeout.ActivityCell
        return (
            takeout.HtmlReader.OUTER_CELL_MARKER
            + _LT
            + 'div class="mdl-grid"'
            + _GT
            + ac.HEADER_CELL_MARKER
            + "Gemini Apps"
            + _LT
            + "/div"
            + _GT
            + ac.BODY_CELL_MARKER
            + body_text
            + ac.RIGHT_CELL_MARKER
            + ac.CAPTION_CELL_MARKER
            + _LT
            + "b"
            + _GT
            + "Products:"
            + _LT
            + "/b"
            + _GT
            + _LT
            + "br"
            + _GT
            + "Gemini Apps"
            + _LT
            + "br"
            + _GT
            + _LT
            + "b"
            + _GT
            + "Details:"
            + _LT
            + "/b"
            + _GT
            + _LT
            + "br"
            + _GT
            + _LT
            + f'a href="https://gemini.google.com/app/{chat_id}"'
            + _GT
            + "Chat"
            + _LT
            + "/a"
            + _GT
            + ac.CELL_CLOSE_TRIPLE
        )

    def test_iterHtmlFile(self) -> None:
        """Verify iterHtmlText and chunked iterHtmlFile yield identical cells."""
        doc = (
            _LT
            + "html"
            + _GT
            + self._buildOuterCell("Prompted Turn one", "c1")
            + self._buildOuterCell("Prompted Turn two", "c2")
            + _LT
            + "/html"
            + _GT
        )
        mem_cells = list(takeout.HtmlReader.iterHtmlText(doc))
        self.assertEqual(len(mem_cells), 2)
        self.assertEqual(mem_cells[0].body_html, "Prompted Turn one")
        self.assertEqual(mem_cells[1].body_html, "Prompted Turn two")

        with tempfile.TemporaryDirectory() as tmp:
            html_p = Path(tmp).resolve() / "MyActivity.html"
            html_p.write_text(doc, encoding="utf-8")
            disk_cells = list(
                takeout.HtmlReader.iterHtmlFile(html_p, chunk_chars=4096)
            )
            self.assertEqual(
                [c.cell_sha256 for c in disk_cells],
                [c.cell_sha256 for c in mem_cells],
            )

    def test_compactToCas(self) -> None:
        """Verify compactToCas deduplicates overlapping HTML and JSON cells."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            cas_dir = base / "stream_cas"
            snap1 = base / "s1"
            snap2 = base / "s2"
            snap3 = base / "s3_json"
            for folder in (snap1, snap2, snap3):
                folder.mkdir(parents=True, exist_ok=True)

            c1 = self._buildOuterCell("Prompted Shared turn", "c1")
            c2 = self._buildOuterCell("Prompted Second turn", "c2")
            c3 = self._buildOuterCell("Prompted Third turn", "c3")
            (snap1 / "MyActivity.html").write_text(c1 + c2, encoding="utf-8")
            (snap2 / "MyActivity.html").write_text(c2 + c3, encoding="utf-8")

            r1 = takeout.HtmlReader.compactToCas(
                snap1 / "MyActivity.html",
                cas_dir,
                account="wade",
                snapshot_id="s1",
                remove_original=True,
            )
            self.assertEqual(r1["cell_count"], 2)
            self.assertEqual(r1["novel_cells_added"], 2)
            self.assertTrue(r1["parity_ok"])
            self.assertEqual(r1["storage_mode"], "pack_shard")
            self.assertFalse((snap1 / "MyActivity.html").exists())
            self.assertTrue((cas_dir / "index.jsonl").is_file())

            r2 = takeout.HtmlReader.compactHtmlToCas(
                snap2 / "MyActivity.html",
                cas_dir,
                account="wade",
                snapshot_id="s2",
            )
            self.assertEqual(r2["cell_count"], 2)
            self.assertEqual(r2["novel_cells_added"], 1)

            (snap3 / "MyActivity.json").write_text(
                json.dumps(
                    [
                        {
                            "header": "Gemini Apps",
                            "title": "Prompted JSON turn",
                            "time": "2026-12-06T20:00:00.100Z",
                        }
                    ]
                ),
                encoding="utf-8",
            )
            r3 = takeout.HtmlReader.compactToCas(
                snap3, cas_dir, account="wade", snapshot_id="s3"
            )
            self.assertEqual(r3["source_format"], "json")
            self.assertEqual(r3["novel_cells_added"], 1)

            store_map = takeout.HtmlReader.loadCellMap(
                cas_dir / takeout.HtmlReader.CELL_STORE_FILENAME
            )
            self.assertEqual(len(store_map), 4)

    def test_compactToCas_mut(self) -> None:
        """Verify compactToCas records retroactive edits in upstream_mutations."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            cas_dir = base / "stream_cas"
            s1, s2 = base / "s1", base / "s2"
            s1.mkdir(parents=True)
            s2.mkdir(parents=True)
            (s1 / "MyActivity.json").write_text(
                json.dumps(
                    [
                        {
                            "header": "Gemini Apps",
                            "title": "Prompted Check bus",
                            "time": "2026-12-01T10:00:00.000Z",
                            "safeHtmlItem": [{"html": f"{_LT}p{_GT}800 VDC{_LT}/p{_GT}"}],
                            "details": [{"url": "https://gemini.google.com/app/c9"}],
                        }
                    ]
                ),
                encoding="utf-8",
            )
            (s2 / "MyActivity.json").write_text(
                json.dumps(
                    [
                        {
                            "header": "Gemini Apps",
                            "title": "Prompted Check bus",
                            "time": "2026-12-01T10:00:00.000Z",
                            "safeHtmlItem": [{"html": f"{_LT}ul{_GT}{_LT}li{_GT}.{_LT}/li{_GT}{_LT}/ul{_GT}"}],
                            "details": [{"url": "https://gemini.google.com/app/c9"}],
                        }
                    ]
                ),
                encoding="utf-8",
            )
            r1 = takeout.HtmlReader.compactToCas(
                s1, cas_dir, account="wade", snapshot_id="s1"
            )
            r2 = takeout.HtmlReader.compactToCas(
                s2, cas_dir, account="wade", snapshot_id="s2"
            )
            self.assertEqual(r1["mutations_detected"], 0)
            self.assertEqual(r2["mutations_detected"], 1)
            self.assertTrue((cas_dir / "upstream_mutations.jsonl").is_file())

    def test_iterActivityDir(self) -> None:
        """Verify iterActivityDir prioritizes JSON, HTML, then manifest."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            cas_dir = base / "cas"
            act_dir = base / "act"
            act_dir.mkdir(parents=True, exist_ok=True)
            html_p = act_dir / "MyActivity.html"
            html_p.write_text(
                self._buildOuterCell("Prompted Replay check", "c9"),
                encoding="utf-8",
            )

            from_html = list(takeout.HtmlReader.iterActivityDir(act_dir))
            self.assertEqual(len(from_html), 1)

            takeout.HtmlReader.compactToCas(
                html_p, cas_dir, remove_original=True
            )
            replayed = list(
                takeout.HtmlReader.iterActivityDir(
                    act_dir, stream_cas_dir=cas_dir
                )
            )
            self.assertEqual(len(replayed), 1)
            self.assertEqual(replayed[0].body_html, "Prompted Replay check")

    def test_readManifest(self) -> None:
        """Verify readManifest and iterActivityDir raise on missing inputs."""
        with tempfile.TemporaryDirectory() as tmp:
            empty_dir = Path(tmp).resolve() / "empty"
            empty_dir.mkdir(parents=True, exist_ok=True)
            with self.assertRaises(FileNotFoundError):
                takeout.HtmlReader.readManifest(empty_dir / "missing.gz")
            with self.assertRaises(FileNotFoundError):
                list(takeout.HtmlReader.iterActivityDir(empty_dir))
            with self.assertRaises(FileNotFoundError):
                list(takeout.HtmlReader.iterHtmlFile(empty_dir / "absent.html"))

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export and snake_case alias on HtmlReader."""
        importlib.import_module("mxy.qs.takeout.HtmlReader")
        self.assertTrue(isinstance(takeout.HtmlReader, type))
        doc = self._buildOuterCell("Prompted Export check", "c_exp")
        cells = list(takeout.HtmlReader.iter_html_text(doc))
        self.assertEqual(len(cells), 1)


if __name__ == "__main__":
    unittest.main()
