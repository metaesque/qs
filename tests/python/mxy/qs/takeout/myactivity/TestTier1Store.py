"""Unit tests for mxy.qs.takeout.myactivity.Tier1Store."""

import importlib
import json
from pathlib import Path
import tempfile
import unittest

from mxy import qs  # Paths
from mxy.core import archive  # CasArchiveStore
from mxy.qs import takeout  # ActivityCell, HtmlReader, JsonReader
from mxy.qs.takeout import myactivity, tier1  # Tier1Store, SnapshotManifestStore

_LT = "\x3c"
_GT = "\x3e"


class TestTier1Store(unittest.TestCase):
    """Single-SUT tests for myactivity.Tier1Store."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Build isolated qs.Paths and CAS archive root inside temp dir."""
        base = Path(tmp).resolve()
        root = (base / "projects").resolve()
        cas_root = (base / "cas_root").resolve()
        cas_root.mkdir(parents=True, exist_ok=True)
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, archiveRoot=cas_root, environ={})

    @staticmethod
    def _htmlCard(header: str, body_text: str, ts_text: str) -> str:
        """Construct one MDL outer-cell HTML card without raw tag literals."""
        ac = takeout.ActivityCell
        br = f"{_LT}br{_GT}"
        return (
            takeout.HtmlReader.OUTER_CELL_MARKER
            + f'{_LT}div class="mdl-grid"{_GT}'
            + ac.HEADER_CELL_MARKER + header + f"{_LT}/div{_GT}"
            + ac.BODY_CELL_MARKER + f"{body_text}{br}{ts_text}"
            + ac.RIGHT_CELL_MARKER
            + ac.CAPTION_CELL_MARKER
            + f"{_LT}b{_GT}Products:{_LT}/b{_GT}{br}{header}"
            + ac.CELL_CLOSE_TRIPLE
        )

    def test_manifestPathFor(self) -> None:
        """Verify manifestPathFor resolves MyActivity.manifest.json.gz."""
        p = myactivity.Tier1Store.manifestPathFor("/tmp/Takeout/My Activity/Search")
        self.assertEqual(p.name, "MyActivity.manifest.json.gz")

    def test_compactProduct_json(self) -> None:
        """Verify JSON compaction packs shards, archives sidecars, and prunes raw."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            p_dir = paths.takeoutDir("u@e.com", "20261223-100000") / "My Activity" / "Search"
            p_dir.mkdir(parents=True)
            items = [
                {"header": "Search", "title": "Searched for python", "time": "2026-12-20T10:00:00.250Z", "products": ["Search"]},
                {"header": "Search", "title": "Searched for sqlite", "time": "2026-12-20T10:05:00.500Z", "products": ["Search"]},
            ]
            (p_dir / "MyActivity.json").write_text(json.dumps(items), encoding="utf-8")
            (p_dir / "thumb.jpg").write_bytes(b"IMG-BYTES")
            cas_store = archive.CasArchiveStore(paths.casRoot())
            t1 = myactivity.Tier1Store(paths.streamCasDir("gactivity"), cas_store=cas_store, paths=paths)

            res = t1.compactProduct(p_dir, account="u@e.com", snapshot_id="20261223-100000")
            self.assertEqual(res["status"], "compacted")
            self.assertEqual(res["cell_count"], 2)
            self.assertEqual(res["novel_cells"], 2)
            self.assertTrue(res["parity_ok"])
            self.assertTrue(res["deleted_raw_monolith"])
            self.assertEqual(res["pruned_files"], ["MyActivity.json"])
            self.assertFalse((p_dir / "MyActivity.json").exists())
            self.assertTrue((p_dir / "thumb.jpg").is_symlink())
            m = tier1.SnapshotManifestStore.readManifest(res["manifest_path"])
            self.assertTrue(m["deleted_raw_monolith"])

            again = t1.compactProduct(p_dir, account="u@e.com", snapshot_id="20261223-100000")
            self.assertEqual(again["status"], "already_compacted")
            self.assertTrue(again["parity_ok"])

    def test_compactProduct_html(self) -> None:
        """Verify HTML compaction streams via HtmlReader and deduplicates snapshots."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            t1 = myactivity.Tier1Store(paths.streamCasDir("gactivity"), paths=paths)
            c1 = self._htmlCard("Maps", "Directions to Lethbridge", "Dec 20, 2026, 10:00:00 AM MST")
            c2 = self._htmlCard("Maps", "Directions to Calgary", "Dec 20, 2026, 11:00:00 AM MST")
            d1 = paths.takeoutDir("u@e.com", "s1") / "My Activity" / "Maps"
            d2 = paths.takeoutDir("u@e.com", "s2") / "My Activity" / "Maps"
            d1.mkdir(parents=True)
            d2.mkdir(parents=True)
            (d1 / "MyActivity.html").write_text(c1, encoding="utf-8")
            (d2 / "MyActivity.html").write_text(c1 + c2, encoding="utf-8")

            r1 = t1.compactProduct(d1, account="u@e.com", snapshot_id="s1")
            r2 = t1.compactProduct(d2, account="u@e.com", snapshot_id="s2")
            self.assertEqual((r1["novel_cells"], r1["dedup_cells"]), (1, 0))
            self.assertEqual((r2["novel_cells"], r2["dedup_cells"]), (1, 1))
            self.assertFalse((d1 / "MyActivity.html").exists())
            self.assertFalse((d2 / "MyActivity.html").exists())

    def test_compactProduct_dual(self) -> None:
        """Verify dual JSON+HTML folder prefers JSON and prunes both monoliths."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            p_dir = paths.takeoutDir("u@e.com", "s1") / "My Activity" / "YouTube"
            p_dir.mkdir(parents=True)
            (p_dir / "MyActivity.json").write_text(
                json.dumps([{"header": "YouTube", "title": "Watched Demo", "time": "2026-12-20T12:00:00.100Z"}]),
                encoding="utf-8",
            )
            (p_dir / "MyActivity.html").write_text(
                self._htmlCard("YouTube", "Watched Demo", "Dec 20, 2026, 5:00:00 AM MST"),
                encoding="utf-8",
            )
            t1 = myactivity.Tier1Store(paths.streamCasDir("gactivity"), paths=paths)
            res = t1.compactProduct(p_dir, account="u@e.com", snapshot_id="s1")
            self.assertEqual(res["source_format"], "json")
            self.assertEqual(res["pruned_files"], ["MyActivity.json", "MyActivity.html"])
            self.assertFalse((p_dir / "MyActivity.json").exists())
            self.assertFalse((p_dir / "MyActivity.html").exists())

    def test_compactProduct_dryrun(self) -> None:
        """Verify dry_run previews counts without writing shards or pruning files."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            p_dir = paths.takeoutDir("u@e.com", "s1") / "My Activity" / "Chrome"
            p_dir.mkdir(parents=True)
            (p_dir / "MyActivity.json").write_text(
                json.dumps([{"header": "Chrome", "title": "Visited docs", "time": "2026-12-20T12:00:00.000Z"}]),
                encoding="utf-8",
            )
            t1 = myactivity.Tier1Store(paths.streamCasDir("gactivity"), paths=paths)
            res = t1.compactProduct(p_dir, account="u@e.com", snapshot_id="s1", dry_run=True)
            self.assertEqual(res["status"], "dry_run")
            self.assertEqual(res["novel_cells"], 1)
            self.assertTrue((p_dir / "MyActivity.json").is_file())
            self.assertFalse((p_dir / "MyActivity.manifest.json.gz").exists())
            self.assertEqual(t1.listProducts(), [])

    def test_compactProduct_keep(self) -> None:
        """Verify remove_original=False preserves raw monolith and manifest flag."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            p_dir = paths.takeoutDir("u@e.com", "s1") / "My Activity" / "Android"
            p_dir.mkdir(parents=True)
            (p_dir / "MyActivity.json").write_text(
                json.dumps([{"header": "Android", "title": "Used Maps", "time": "2026-12-20T13:00:00.000Z"}]),
                encoding="utf-8",
            )
            t1 = myactivity.Tier1Store(paths.streamCasDir("gactivity"), paths=paths)
            res = t1.compactProduct(p_dir, remove_original=False)
            self.assertFalse(res["deleted_raw_monolith"])
            self.assertTrue((p_dir / "MyActivity.json").is_file())
            m = tier1.SnapshotManifestStore.readManifest(res["manifest_path"])
            self.assertFalse(m["deleted_raw_monolith"])

    def test_compactProduct_gemini(self) -> None:
        """Verify Gemini Apps directory is rejected explicitly by compactProduct."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            g_dir = paths.takeoutDir("u@e.com", "s1") / "My Activity" / "Gemini Apps"
            g_dir.mkdir(parents=True)
            (g_dir / "MyActivity.json").write_text("[]", encoding="utf-8")
            t1 = myactivity.Tier1Store(paths.streamCasDir("gactivity"), paths=paths)
            with self.assertRaises(ValueError):
                t1.compactProduct(g_dir)

    def test_iterManifest(self) -> None:
        """Verify iterManifest and iterProductUnits replay compacted cells in order."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            p_dir = paths.takeoutDir("u@e.com", "s1") / "My Activity" / "Search"
            p_dir.mkdir(parents=True)
            (p_dir / "MyActivity.json").write_text(
                json.dumps([
                    {"header": "Search", "title": "Searched for first", "time": "2026-12-20T10:00:00.000Z"},
                    {"header": "Search", "title": "Searched for second", "time": "2026-12-20T10:01:00.000Z"},
                ]),
                encoding="utf-8",
            )
            t1 = myactivity.Tier1Store(paths.streamCasDir("gactivity"), paths=paths)
            res = t1.compactProduct(p_dir, snapshot_id="s1")
            replayed = list(t1.iterManifest(res["manifest_path"], "search"))
            self.assertEqual([c.json_title for c in replayed], ["Searched for first", "Searched for second"])
            self.assertEqual(len(list(t1.iterProductUnits("search"))), 2)

    def test_reconstructProduct(self) -> None:
        """Verify reconstructProduct verifies and rebuilds approximate JSON via O(1) stream."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            p_dir = paths.takeoutDir("u@e.com", "s1") / "My Activity" / "YouTube"
            p_dir.mkdir(parents=True)
            (p_dir / "MyActivity.json").write_text(
                json.dumps([{"header": "YouTube", "title": "Watched Orbiter", "time": "2026-12-20T15:00:00.300Z"}]),
                encoding="utf-8",
            )
            t1 = myactivity.Tier1Store(paths.streamCasDir("gactivity"), paths=paths)
            comp = t1.compactProduct(p_dir, snapshot_id="s1")
            ver = t1.reconstructProduct(comp["manifest_path"], "youtube", verify_only=True)
            self.assertTrue(ver["verify_only"])
            self.assertEqual(ver["emitted_count"], 1)

            out_json = Path(tmp).resolve() / "rebuilt.json"
            reb = t1.reconstructProduct(comp["manifest_path"], "youtube", output_path=out_json, target_format="json")
            self.assertTrue(reb["parity_ok"])
            re_parsed = list(takeout.JsonReader.iterFile(out_json))
            self.assertEqual([c.json_title for c in re_parsed], ["Watched Orbiter"])

    def test_stats(self) -> None:
        """Verify stats and listProducts aggregate per-product shard counts."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            t1 = myactivity.Tier1Store(paths.streamCasDir("gactivity"), paths=paths)
            for prod in ("Search", "Maps"):
                p_dir = paths.takeoutDir("u@e.com", "s1") / "My Activity" / prod
                p_dir.mkdir(parents=True)
                (p_dir / "MyActivity.json").write_text(
                    json.dumps([{"header": prod, "title": f"Used {prod}", "time": "2026-12-20T16:00:00.000Z"}]),
                    encoding="utf-8",
                )
                t1.compactProduct(p_dir, snapshot_id="s1")
            self.assertEqual(t1.listProducts(), ["maps", "search"])
            st = t1.stats()
            self.assertEqual(st["product_count"], 2)
            self.assertEqual(st["total_records"], 2)
            self.assertGreaterEqual(st["total_shards"], 2)
            self.assertGreater(st["compressed_bytes"], 0)
            self.assertIn("search", st["products"])

    def test_flow_pep549(self) -> None:
        """Verify PEP 549 package export unwraps Tier1Store cleanly."""
        importlib.import_module("mxy.qs.takeout.myactivity.Tier1Store")
        self.assertTrue(isinstance(myactivity.Tier1Store, type))


if __name__ == "__main__":
    unittest.main()
