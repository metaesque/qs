"""Unit tests for mxy.qs.takeout.myactivity.ProductSubdirScanner."""

from pathlib import Path
import tempfile
import unittest

from mxy import qs  # Paths
from mxy.qs.takeout import myactivity  # ProductSubdirScanner


class TestProductSubdirScanner(unittest.TestCase):
    """Single-SUT tests for ProductSubdirScanner."""

    def test_isExcluded(self) -> None:
        """Verify Gemini Apps is excluded case-insensitively and others pass."""
        scanner = myactivity.ProductSubdirScanner
        self.assertTrue(scanner.isExcluded("Gemini Apps"))
        self.assertTrue(scanner.isExcluded("  gemini   apps "))
        self.assertFalse(scanner.isExcluded("Search"))
        self.assertFalse(scanner.isExcluded("YouTube"))

    def test_slugFor_ascii(self) -> None:
        """Verify ASCII product names normalize to deterministic slugs."""
        scanner = myactivity.ProductSubdirScanner
        self.assertEqual(scanner.slugFor("Search"), "search")
        self.assertEqual(scanner.slugFor("Google Play Store"), "google_play_store")
        self.assertEqual(scanner.slugFor("Voice & Audio"), "voice_audio")
        self.assertEqual(scanner.slugFor("Café Maps"), "cafe_maps")

    def test_slugFor_unicode(self) -> None:
        """Verify non-ASCII-only folder names fall back to hashed slugs."""
        scanner = myactivity.ProductSubdirScanner
        slug = scanner.slugFor("検索履歴")
        self.assertTrue(slug.startswith("prod_"))
        self.assertEqual(len(slug), 13)
        self.assertEqual(slug, scanner.slugFor("検索履歴"))

    def test_isSidecar(self) -> None:
        """Verify core activity files, hidden files, and temp files are ignored."""
        scanner = myactivity.ProductSubdirScanner
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "MyActivity.json").write_text("[]", encoding="utf-8")
            (root / "MyActivity.html").write_text("", encoding="utf-8")
            (root / "MyActivity.manifest.json.gz").write_bytes(b"gz")
            (root / ".DS_Store").write_text("x", encoding="utf-8")
            (root / "clip.mp3.bak").write_text("x", encoding="utf-8")
            (root / "thumb.jpg").write_bytes(b"jpg")
            (root / "nested").mkdir()
            self.assertFalse(scanner.isSidecar(root / "MyActivity.json"))
            self.assertFalse(scanner.isSidecar(root / "MyActivity.html"))
            self.assertFalse(scanner.isSidecar(root / "MyActivity.manifest.json.gz"))
            self.assertFalse(scanner.isSidecar(root / ".DS_Store"))
            self.assertFalse(scanner.isSidecar(root / "clip.mp3.bak"))
            self.assertFalse(scanner.isSidecar(root / "nested"))
            self.assertTrue(scanner.isSidecar(root / "thumb.jpg"))

    def test_scanProductDir_dual(self) -> None:
        """Verify JSON is preferred when both JSON and HTML exist with sidecars."""
        scanner = myactivity.ProductSubdirScanner
        with tempfile.TemporaryDirectory() as tmp:
            p_dir = Path(tmp).resolve() / "YouTube"
            p_dir.mkdir()
            (p_dir / "MyActivity.json").write_text("[]", encoding="utf-8")
            (p_dir / "MyActivity.html").write_text("<html></html>", encoding="utf-8")
            (p_dir / "frame.png").write_bytes(b"png")
            res = scanner.scanProductDir(p_dir, account="acct", snapshot_id="s1")
            self.assertIsNotNone(res)
            self.assertEqual(res["product_slug"], "youtube")
            self.assertEqual(res["primary_format"], "json")
            self.assertEqual(res["primary_path"], p_dir / "MyActivity.json")
            self.assertEqual(res["secondary_format"], "html")
            self.assertEqual(res["secondary_path"], p_dir / "MyActivity.html")
            self.assertTrue(res["has_both_formats"])
            self.assertEqual(res["sidecars"], [p_dir / "frame.png"])

    def test_scanProductDir_html(self) -> None:
        """Verify HTML-only product folder resolves primary_format='html'."""
        scanner = myactivity.ProductSubdirScanner
        with tempfile.TemporaryDirectory() as tmp:
            p_dir = Path(tmp).resolve() / "Maps"
            p_dir.mkdir()
            (p_dir / "MyActivity.html").write_text("<html></html>", encoding="utf-8")
            res = scanner.scanProductDir(p_dir)
            self.assertIsNotNone(res)
            self.assertEqual(res["primary_format"], "html")
            self.assertIsNone(res["secondary_path"])
            self.assertFalse(res["has_both_formats"])

    def test_scanProductDir_manifest(self) -> None:
        """Verify compacted manifest-only folder resolves primary_format='manifest'."""
        scanner = myactivity.ProductSubdirScanner
        with tempfile.TemporaryDirectory() as tmp:
            p_dir = Path(tmp).resolve() / "Search"
            p_dir.mkdir()
            (p_dir / "MyActivity.manifest.json.gz").write_bytes(b"gz")
            res = scanner.scanProductDir(p_dir)
            self.assertIsNotNone(res)
            self.assertEqual(res["primary_format"], "manifest")
            self.assertEqual(
                res["primary_path"], p_dir / "MyActivity.manifest.json.gz"
            )

    def test_scanMyActivity_filter(self) -> None:
        """Verify Gemini Apps exclusion, empty folder skip, and product filter."""
        scanner = myactivity.ProductSubdirScanner
        with tempfile.TemporaryDirectory() as tmp:
            ma = Path(tmp).resolve() / "My Activity"
            for name in ("Gemini Apps", "Search", "YouTube", "EmptyProd"):
                (ma / name).mkdir(parents=True)
            (ma / "Gemini Apps" / "MyActivity.json").write_text("[]", encoding="utf-8")
            (ma / "Search" / "MyActivity.json").write_text("[]", encoding="utf-8")
            (ma / "YouTube" / "MyActivity.html").write_text("", encoding="utf-8")
            all_items = scanner.scanMyActivity(ma, account="a1", snapshot_id="s1")
            self.assertEqual([i["product_slug"] for i in all_items], ["search", "youtube"])
            filtered = scanner.scanMyActivity(ma, products=["YouTube"])
            self.assertEqual([i["product_slug"] for i in filtered], ["youtube"])

    def test_scanSnapshot(self) -> None:
        """Verify scanSnapshot locates Takeout/My Activity under takeout_dir."""
        scanner = myactivity.ProductSubdirScanner
        with tempfile.TemporaryDirectory() as tmp:
            t_dir = Path(tmp).resolve() / "Takeout"
            s_dir = t_dir / "My Activity" / "Chrome"
            s_dir.mkdir(parents=True)
            (s_dir / "MyActivity.json").write_text("[]", encoding="utf-8")
            items = scanner.scanSnapshot(t_dir, account="a1", snapshot_id="s1")
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["product_slug"], "chrome")

    def test_scanAccount(self) -> None:
        """Verify scanAccount discovers non-Gemini targets across qs.Paths snapshots."""
        scanner = myactivity.ProductSubdirScanner
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = qs.Paths(projects_root=root, explicit_data_dir=root / "data")
            for snap, prod in (("20261201-010000", "Search"), ("20261202-010000", "Maps")):
                p_dir = paths.takeoutDir("user@example.com", snap) / "My Activity" / prod
                p_dir.mkdir(parents=True)
                (p_dir / "MyActivity.json").write_text("[]", encoding="utf-8")
            gem = (
                paths.takeoutDir("user@example.com", "20261201-010000")
                / "My Activity"
                / "Gemini Apps"
            )
            gem.mkdir(parents=True)
            (gem / "MyActivity.json").write_text("[]", encoding="utf-8")
            found = scanner.scanAccount(paths, "user@example.com")
            self.assertEqual(
                [(i["snapshot_id"], i["product_slug"]) for i in found],
                [("20261201-010000", "search"), ("20261202-010000", "maps")],
            )


if __name__ == "__main__":
    unittest.main()
