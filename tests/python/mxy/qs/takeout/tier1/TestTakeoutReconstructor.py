#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.tier1.TakeoutReconstructor."""

import argparse
import contextlib
import importlib
import io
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
from mxy.qs import takeout  # noqa: E402  # ActivityCell, HtmlReader, JsonReader
from mxy.qs.takeout import tier1  # noqa: E402  # AtomicUnitStore, SnapshotManifestStore, TakeoutReconstructor

_LT = "\x3c"
_GT = "\x3e"


class TestTakeoutReconstructor(unittest.TestCase):
    """Verify O(1)-RAM Takeout reconstruction across JSON, HTML, and CLI."""

    @staticmethod
    def _mkPaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths root inside a temporary directory."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _seedSnapshot(
        paths: qs.Paths,
        account: str,
        snap_id: str,
        cells: list,
        source_format: str,
    ) -> Path:
        """Store cells in AtomicUnitStore and write a v2 snapshot manifest."""
        cas_dir = paths.streamCasDir(qs.Paths.STREAM_GEMINI)
        store = tier1.AtomicUnitStore(cas_dir, mode="pack_shard")
        ordered_shas = []
        for cell in cells:
            store.putUnit(
                cell.cell_sha256,
                cell.toRecordDict(),
                utc_ts=cell.json_time or "2026-12-06T20:00:00Z",
            )
            ordered_shas.append(cell.cell_sha256)

        act_dir = paths.geminiDir(account, snap_id)
        act_dir.mkdir(parents=True, exist_ok=True)
        m_path = act_dir / tier1.SnapshotManifestStore.MANIFEST_FILENAME
        payload = tier1.SnapshotManifestStore.buildPayload(
            account=account,
            snapshot_id=snap_id,
            source_filename=f"MyActivity.{source_format}",
            source_format=source_format,
            source_size_bytes=512,
            source_sha256="a" * 64,
            ordered_shas=ordered_shas,
        )
        tier1.SnapshotManifestStore.writeManifest(m_path, payload)
        return m_path

    def test_cellToJsonItem(self) -> None:
        """Verify cellToJsonItem projects native JSON and approximates HTML."""
        j_cell = takeout.ActivityCell.fromJsonItem(
            {
                "header": "Gemini Apps",
                "title": "Prompted Check bus",
                "time": "2026-12-06T21:00:00.123Z",
                "subtitles": [{"name": "spec.txt", "url": "spec-0123456789abcdef.txt"}],
                "attachedFiles": ["spec-0123456789abcdef.txt"],
                "safeHtmlItem": [{"html": f"{_LT}p{_GT}800 VDC{_LT}/p{_GT}"}],
                "products": ["Gemini Apps"],
                "details": [{"url": "https://gemini.google.com/app/c1"}],
                "activityControls": ["Gemini Apps Activity"],
            }
        )
        j_item = tier1.TakeoutReconstructor.cellToJsonItem(j_cell)
        self.assertEqual(j_item["title"], "Prompted Check bus")
        self.assertEqual(j_item["details"], [{"url": "https://gemini.google.com/app/c1"}])

        h_cell = takeout.ActivityCell(
            header_title="Gemini Apps",
            body_html="Prompted Legacy HTML turn",
            products=["Gemini Apps"],
            details_urls=["https://gemini.google.com/app/c2"],
            source_format="html",
        )
        h_approx = tier1.TakeoutReconstructor.cellToJsonItem(h_cell)
        self.assertEqual(h_approx["header"], "Gemini Apps")
        self.assertTrue("Legacy HTML turn" in h_approx["title"])

    def test_cellToHtmlCard(self) -> None:
        """Verify cellToHtmlCard renders MDL cards parseable by HtmlReader."""
        j_cell = takeout.ActivityCell.fromJsonItem(
            {
                "header": "Gemini Apps",
                "title": "Prompted Render card",
                "time": "2026-12-06T21:05:00.000Z",
                "safeHtmlItem": [{"html": f"{_LT}p{_GT}Answer{_LT}/p{_GT}"}],
                "products": ["Gemini Apps"],
                "details": [{"url": "https://gemini.google.com/app/c9"}],
            }
        )
        card = tier1.TakeoutReconstructor.cellToHtmlCard(j_cell)
        parsed = list(takeout.HtmlReader.iterHtmlText(card))
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0].header_title, "Gemini Apps")
        self.assertEqual(parsed[0].primaryUrl(), "https://gemini.google.com/app/c9")

    def test_reconstruct(self) -> None:
        """Verify JSON reconstruction round-trips through JsonReader cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._mkPaths(tmp)
            cells = [
                takeout.ActivityCell.fromJsonItem(
                    {
                        "header": "Gemini Apps",
                        "title": f"Prompted Turn {i}",
                        "time": f"2026-12-06T21:0{i}:00.000Z",
                        "safeHtmlItem": [{"html": f"Resp {i}"}],
                        "products": ["Gemini Apps"],
                        "details": [{"url": "https://gemini.google.com/app/c1"}],
                    }
                )
                for i in (1, 2)
            ]
            m_path = self._seedSnapshot(paths, "wade", "20261206-210000", cells, "json")
            out_json = Path(tmp).resolve() / "out_activity.json"

            res = tier1.TakeoutReconstructor.reconstruct(
                m_path,
                paths.streamCasDir(qs.Paths.STREAM_GEMINI),
                output_path=out_json,
                target_format="auto",
            )
            self.assertEqual(res["output_format"], "json")
            self.assertEqual(res["emitted_count"], 2)
            self.assertTrue(res["parity_ok"])

            re_parsed = list(takeout.JsonReader.iterFile(out_json))
            self.assertEqual(
                [c.json_title for c in re_parsed],
                ["Prompted Turn 1", "Prompted Turn 2"],
            )

            v_res = tier1.TakeoutReconstructor.reconstruct(
                m_path,
                paths.streamCasDir(qs.Paths.STREAM_GEMINI),
                verify_only=True,
            )
            self.assertTrue(v_res["verify_only"])
            self.assertIsNone(v_res["output_path"])
            self.assertEqual(v_res["emitted_count"], 2)

    def test_reconstruct_cross(self) -> None:
        """Verify cross-format JSON-to-HTML reconstruction parses via HtmlReader."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._mkPaths(tmp)
            cells = [
                takeout.ActivityCell.fromJsonItem(
                    {
                        "header": "Gemini Apps",
                        "title": "Prompted Cross format",
                        "time": "2026-12-06T21:10:00.000Z",
                        "safeHtmlItem": [{"html": f"{_LT}p{_GT}Done{_LT}/p{_GT}"}],
                        "products": ["Gemini Apps"],
                        "details": [{"url": "https://gemini.google.com/app/c7"}],
                    }
                )
            ]
            m_path = self._seedSnapshot(paths, "wade", "20261206-211000", cells, "json")
            out_html = Path(tmp).resolve() / "approx.html"
            res = tier1.TakeoutReconstructor.reconstruct(
                m_path,
                paths.streamCasDir(qs.Paths.STREAM_GEMINI),
                output_path=out_html,
                target_format="html",
            )
            self.assertEqual(res["output_format"], "html")
            parsed_html = list(takeout.HtmlReader.iterHtmlFile(out_html))
            self.assertEqual(len(parsed_html), 1)
            self.assertEqual(parsed_html[0].primaryUrl(), "https://gemini.google.com/app/c7")

    def test_resolveManifest(self) -> None:
        """Verify resolveManifest picks newest compacted snapshot for latest."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._mkPaths(tmp)
            c1 = takeout.ActivityCell("Gemini Apps", "Prompted Old", source_format="html")
            c2 = takeout.ActivityCell("Gemini Apps", "Prompted New", source_format="html")
            self._seedSnapshot(paths, "wade", "20261121-090000", [c1], "html")
            m2 = self._seedSnapshot(paths, "wade", "20261206-210000", [c2], "html")

            acc, snap, resolved = tier1.TakeoutReconstructor.resolveManifest(
                paths, snapshot="latest"
            )
            self.assertEqual(acc, "wade")
            self.assertEqual(snap, "20261206-210000")
            self.assertEqual(resolved, m2)

    def test_runCli(self) -> None:
        """Verify reconstruct-takeout CLI verify-only and JSON output modes."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._mkPaths(tmp)
            c1 = takeout.ActivityCell.fromJsonItem(
                {
                    "header": "Gemini Apps",
                    "title": "Prompted CLI check",
                    "time": "2026-12-06T22:00:00.000Z",
                }
            )
            self._seedSnapshot(paths, "wade", "20261206-220000", [c1], "json")

            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="cmd")
            tier1.TakeoutReconstructor.configureParser(sub)
            ns = parser.parse_args(
                ["reconstruct-takeout", "--snapshot", "latest", "--verify-only", "--json"]
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = tier1.TakeoutReconstructor.runCli(paths, ns)
            self.assertEqual(rc, 0)
            parsed = json.loads(buf.getvalue())
            self.assertTrue(parsed["verify_only"])
            self.assertEqual(parsed["emitted_count"], 1)

    def test_flow_pep549_export(self) -> None:
        """Verify PEP 549 package export unwraps TakeoutReconstructor cleanly."""
        importlib.import_module("mxy.qs.takeout.tier1.TakeoutReconstructor")
        self.assertTrue(isinstance(tier1.TakeoutReconstructor, type))


if __name__ == "__main__":
    unittest.main()
