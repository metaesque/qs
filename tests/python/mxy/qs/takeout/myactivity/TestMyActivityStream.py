"""Unit tests for mxy.qs.takeout.myactivity.MyActivityStream."""

import json
from pathlib import Path
import tempfile
import unittest

from mxy import qs  # Paths
from mxy.qs import cli, takeout  # StreamRegistry, ActivityCell, HtmlReader
from mxy.qs.takeout import myactivity  # MyActivityStream

_LT = "\x3c"
_GT = "\x3e"


class TestMyActivityStream(unittest.TestCase):
    """Single-SUT tests for MyActivityStream."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths and CAS root inside a resolved temp dir."""
        base = Path(tmp).resolve()
        root = (base / "projects").resolve()
        cas_root = (base / "cas_root").resolve()
        cas_root.mkdir(parents=True, exist_ok=True)
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, archiveRoot=cas_root, environ={})

    @staticmethod
    def _htmlCard(header: str, body_html: str) -> str:
        """Build one MDL outer-cell HTML card string."""
        ac = takeout.ActivityCell
        return (
            takeout.HtmlReader.OUTER_CELL_MARKER
            + f'{_LT}div class="mdl-grid"{_GT}'
            + ac.HEADER_CELL_MARKER + header + f"{_LT}/div{_GT}"
            + ac.BODY_CELL_MARKER + body_html
            + ac.RIGHT_CELL_MARKER + ac.CAPTION_CELL_MARKER
            + f"{_LT}b{_GT}Products:{_LT}/b{_GT}{_LT}br{_GT}{header}"
            + ac.CELL_CLOSE_TRIPLE
        )

    def _seedSnapshots(self, paths: qs.Paths) -> None:
        """Seed two snapshots with HTML/JSON twins, sidecar, and Gemini Apps."""
        acct = "u@e.com"
        s1_search = paths.takeoutDir(acct, "20261201-100000") / "My Activity" / "Search"
        s1_search.mkdir(parents=True)
        body = (
            f'Searched for {_LT}a href="https://www.google.com/search?q=solar"{_GT}solar{_LT}/a{_GT}'
            f"{_LT}br{_GT}Dec 1, 2026, 3:00:00 AM MST"
        )
        (s1_search / "MyActivity.html").write_text(self._htmlCard("Search", body), encoding="utf-8")
        (s1_search / "snap.jpg").write_bytes(b"JPG-DATA")

        s2_search = paths.takeoutDir(acct, "20261202-100000") / "My Activity" / "Search"
        s2_search.mkdir(parents=True)
        (s2_search / "MyActivity.json").write_text(
            json.dumps([{
                "header": "Search",
                "title": "Searched for solar",
                "time": "2026-12-01T10:00:00.500Z",
                "details": [{"url": "https://www.google.com/search?q=solar"}],
                "products": ["Search"],
            }]),
            encoding="utf-8",
        )
        s2_gem = paths.takeoutDir(acct, "20261202-100000") / "My Activity" / "Gemini Apps"
        s2_gem.mkdir(parents=True)
        (s2_gem / "MyActivity.json").write_text("[]", encoding="utf-8")

    def test_discoverTargets(self) -> None:
        """Verify discoverTargets enumerates non-Gemini folders across snapshots."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshots(paths)
            st = myactivity.MyActivityStream(paths=paths, account="u@e.com")
            targets = st.discoverTargets()
            self.assertEqual(len(targets), 2)
            self.assertTrue(all(t["product_slug"] == "search" for t in targets))

    def test_ingest(self) -> None:
        """Verify ingest compacts shards, deduplicates 1.5s twins, and prunes raw."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshots(paths)
            st = myactivity.MyActivityStream(paths=paths, account="u@e.com")
            res = st.ingest()
            self.assertEqual(res["raw"]["products_compacted"], 2)
            self.assertEqual(res["raw"]["deleted_monoliths"], 2)
            self.assertEqual(res["tier2"]["total_events"], 1)
            self.assertEqual(res["tier2"]["twins_collapsed"], 1)
            self.assertEqual(res["tier2"]["json_upgrades"], 1)

            audit = st.cleanRaw()
            self.assertEqual(audit["tier1"]["product_count"], 1)
            self.assertEqual(audit["tier2"]["total_events"], 1)

    def test_ingest_dryrun(self) -> None:
        """Verify dry_run leaves raw monoliths and Tier-2 ledgers untouched."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshots(paths)
            st = myactivity.MyActivityStream(paths=paths, account="u@e.com")
            res = st.ingest(dry_run=True)
            self.assertTrue(res["dry_run"])
            self.assertEqual(res["raw"]["deleted_monoliths"], 0)
            s2_json = paths.takeoutDir("u@e.com", "20261202-100000") / "My Activity" / "Search" / "MyActivity.json"
            self.assertTrue(s2_json.is_file())

    def test_search(self) -> None:
        """Verify search queries Tier-2 My Activity ledgers by regex and product."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshots(paths)
            st = myactivity.MyActivityStream(paths=paths, account="u@e.com")
            st.ingest()
            found = st.search("solar", product="Search")
            self.assertEqual(found["hit_count"], 1)
            self.assertEqual(st.search("solar", product="YouTube")["hit_count"], 0)

    def test_reconstruct(self) -> None:
        """Verify reconstruct supports both single-product and full-snapshot verify."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSnapshots(paths)
            st = myactivity.MyActivityStream(paths=paths, account="u@e.com")
            st.ingest()
            ver_all = st.reconstruct(snapshot_id="latest", verify_only=True)
            self.assertTrue(ver_all["parity_ok"])
            self.assertEqual(ver_all["product_count"], 1)
            self.assertEqual(ver_all["emitted_count"], 1)

            out_f = Path(tmp).resolve() / "search.json"
            reb = st.reconstruct(snapshot_id="latest", product="search", output_path=out_f)
            self.assertTrue(reb["parity_ok"])
            self.assertTrue(out_f.is_file())

    def test_flow_registry(self) -> None:
        """Verify StreamRegistry dynamically discovers gactivity stream and CLI."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            reg = cli.StreamRegistry(paths=paths)
            entry = reg.get("gactivity")
            self.assertIsNotNone(entry)
            self.assertIs(entry["stream_cls"], myactivity.MyActivityStream)
            self.assertIs(entry["cli_cls"], myactivity.MyActivityCli)


if __name__ == "__main__":
    unittest.main()
