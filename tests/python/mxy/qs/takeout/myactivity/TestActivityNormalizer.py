"""Unit tests for mxy.qs.takeout.myactivity.ActivityNormalizer."""

import unittest

from mxy.qs import takeout  # ActivityCell
from mxy.qs.takeout import myactivity  # ActivityNormalizer


class TestActivityNormalizer(unittest.TestCase):
    """Single-SUT tests for ActivityNormalizer."""

    _LT = "\x3c"
    _GT = "\x3e"

    def _htmlBody(self, link_text: str, href: str, ts_text: str, prefix: str = "Searched for ") -> str:
        """Build a synthetic Takeout MyActivity.html body fragment safely."""
        a_open = f'{self._LT}a href="{href}"{self._GT}'
        a_close = f"{self._LT}/a{self._GT}"
        br = f"{self._LT}br{self._GT}"
        return f"{prefix}{a_open}{link_text}{a_close}{br}{ts_text}"

    def test_parseTimestamp_iso(self) -> None:
        """Verify ISO-8601 millisecond UTC timestamps preserve sub-second precision."""
        norm = myactivity.ActivityNormalizer
        res = norm.parseTimestamp("2025-12-12T22:45:12.450Z")
        self.assertEqual(res["utc_iso"], "2025-12-12T22:45:12.450Z")
        self.assertEqual(res["date_ymd"], "2025-12-12")
        self.assertTrue(res["has_subsec"])
        self.assertEqual(res["epoch_ms"] % 1000, 450)

    def test_parseTimestamp_html(self) -> None:
        """Verify localized HTML timestamps with narrow space and TZ parse to UTC."""
        norm = myactivity.ActivityNormalizer
        res = norm.parseTimestamp("Dec 12, 2025, 3:45:12\u202fPM MST")
        self.assertEqual(res["utc_iso"], "2025-12-12T22:45:12Z")
        self.assertEqual(res["date_ymd"], "2025-12-12")
        self.assertFalse(res["has_subsec"])
        gmt = norm.parseTimestamp("Dec 12, 2025, 3:45:12 PM GMT-07:00")
        self.assertEqual(gmt["epoch_ms"], res["epoch_ms"])

    def test_splitAction(self) -> None:
        """Verify leading Takeout action verbs split cleanly from subject text."""
        norm = myactivity.ActivityNormalizer
        self.assertEqual(norm.splitAction("Searched for python 3.14"), ("searched", "python 3.14"))
        self.assertEqual(norm.splitAction("Watched Cool Video"), ("watched", "Cool Video"))
        self.assertEqual(norm.splitAction("Custom Event"), ("activity", "Custom Event"))

    def test_extractDomain(self) -> None:
        """Verify extractDomain strips www. and ports from http(s) URLs."""
        norm = myactivity.ActivityNormalizer
        self.assertEqual(norm.extractDomain("https://www.YouTube.com:443/watch?v=1"), "youtube.com")
        self.assertEqual(norm.extractDomain("https://docs.python.org/3/"), "docs.python.org")
        self.assertEqual(norm.extractDomain(""), "")

    def test_extractHtmlFields(self) -> None:
        """Verify HTML body extraction captures title, URL, subtitles, and timestamp."""
        norm = myactivity.ActivityNormalizer
        br = f"{self._LT}br{self._GT}"
        a_ch = f'{self._LT}a href="https://youtube.com/c/demo"{self._GT}Demo Channel{self._LT}/a{self._GT}'
        body = (
            self._htmlBody("Cool Video", "https://youtube.com/watch?v=abc", f"{a_ch}{br}Dec 12, 2025, 3:45:12 PM MST", prefix="Watched ")
        )
        res = norm.extractHtmlFields(body)
        self.assertEqual(res["title"], "Watched Cool Video")
        self.assertEqual(res["urls"][0], "https://youtube.com/watch?v=abc")
        self.assertEqual(res["subtitles"], [{"name": "Demo Channel", "url": "https://youtube.com/c/demo"}])
        self.assertEqual(res["ts_info"]["utc_iso"], "2025-12-12T22:45:12Z")

    def test_twinKey(self) -> None:
        """Verify HTML and JSON representations of the same event share twinKey."""
        norm = myactivity.ActivityNormalizer
        cell_json = takeout.ActivityCell.fromJsonItem({
            "header": "Search",
            "title": "Searched for python",
            "titleUrl": "https://www.google.com/search?q=python",
            "time": "2025-12-12T22:45:12.450Z",
            "products": ["Search"],
        })
        cell_html = takeout.ActivityCell(
            header_title="Search",
            body_html=self._htmlBody("python", "https://www.google.com/search?q=python", "Dec 12, 2025, 3:45:12 PM MST"),
            source_format="html",
        )
        rec_j = norm.normalizeCell(cell_json, product_name="Search")
        rec_h = norm.normalizeCell(cell_html, product_name="Search")
        self.assertEqual(rec_j["twin_key"], rec_h["twin_key"])

    def test_normalizeCell_json(self) -> None:
        """Verify JSON ActivityCell normalization populates ms timestamp and metadata."""
        norm = myactivity.ActivityNormalizer
        cell = takeout.ActivityCell.fromJsonItem({
            "header": "YouTube",
            "title": "Watched Rocket Launch",
            "time": "2025-12-12T22:45:12.750Z",
            "subtitles": [{"name": "SpaceLab", "url": "https://www.youtube.com/channel/UC1"}],
            "details": [{"url": "https://www.youtube.com/watch?v=xyz"}],
            "products": ["YouTube"],
        })
        rec = norm.normalizeCell(cell, account="a@b.com", snapshot_id="s1")
        self.assertEqual(rec["product_slug"], "youtube")
        self.assertEqual(rec["verb"], "watched")
        self.assertEqual(rec["subject"], "Rocket Launch")
        self.assertEqual(rec["primary_url"], "https://www.youtube.com/watch?v=xyz")
        self.assertEqual(rec["domain"], "youtube.com")
        self.assertTrue(rec["has_subsec"])
        self.assertEqual(rec["snapshot_ids"], ["s1"])
        sub_only = takeout.ActivityCell.fromJsonItem({
            "header": "YouTube",
            "title": "Watched Rocket Launch",
            "time": "2025-12-12T22:45:12.750Z",
            "subtitles": [{"name": "SpaceLab", "url": "https://www.youtube.com/channel/UC1"}],
            "products": ["YouTube"],
        })
        rec_sub = norm.normalizeCell(sub_only, account="a@b.com", snapshot_id="s1")
        self.assertEqual(rec_sub["domain"], "youtube.com")

    def test_normalizeCell_html(self) -> None:
        """Verify HTML ActivityCell normalization extracts verb, URL, and UTC time."""
        norm = myactivity.ActivityNormalizer
        cell = takeout.ActivityCell(
            header_title="Search",
            body_html=self._htmlBody("alberta solar", "https://www.google.com/search?q=alberta+solar", "Dec 12, 2025, 3:45:12 PM MST"),
            source_format="html",
        )
        rec = norm.normalizeCell(cell, account="a@b.com", snapshot_id="s0")
        self.assertEqual(rec["product_slug"], "search")
        self.assertEqual(rec["verb"], "searched")
        self.assertEqual(rec["subject"], "alberta solar")
        self.assertEqual(rec["timestamp_utc"], "2025-12-12T22:45:12Z")
        self.assertFalse(rec["has_subsec"])

    def test_areTwins(self) -> None:
        """Verify 1.5s boundary allows <=1.5s twins and rejects >1.5s deltas."""
        norm = myactivity.ActivityNormalizer
        base = {"twin_key": "abc123", "epoch_sec": 1000.0, "content_sha256": "s1"}
        near = {"twin_key": "abc123", "epoch_sec": 1001.4, "content_sha256": "s2"}
        far = {"twin_key": "abc123", "epoch_sec": 1002.0, "content_sha256": "s3"}
        self.assertTrue(norm.areTwins(base, near))
        self.assertFalse(norm.areTwins(base, far))

    def test_mergeTwin(self) -> None:
        """Verify mergeTwin prefers JSON ms timestamp and union-merges metadata."""
        norm = myactivity.ActivityNormalizer
        rec_h = {
            "product_slug": "youtube", "source_format": "html", "source_formats": ["html"],
            "title": "Watched Demo", "verb": "watched", "subject": "Demo",
            "primary_url": "https://youtube.com/watch?v=1", "urls": ["https://youtube.com/watch?v=1"],
            "domain": "youtube.com", "subtitles": [], "products": ["YouTube"],
            "timestamp_utc": "2025-12-12T22:45:12Z", "epoch_sec": 1765579512.0,
            "epoch_ms": 1765579512000, "date_ymd": "2025-12-12", "has_subsec": False,
            "content_sha256": "htmlsha", "cell_sha256s": ["htmlsha"], "snapshot_ids": ["s1"],
            "sidecar_refs": [{"sha256": "img1", "filename": "a.jpg"}],
        }
        rec_j = dict(rec_h, source_format="json", source_formats=["json"],
                     timestamp_utc="2025-12-12T22:45:12.600Z", epoch_sec=1765579512.6,
                     epoch_ms=1765579512600, has_subsec=True, content_sha256="jsonsha",
                     cell_sha256s=["jsonsha"], snapshot_ids=["s2"],
                     subtitles=[{"name": "Creator"}], sidecar_refs=[])
        merged = norm.mergeTwin(rec_h, rec_j)
        self.assertEqual(merged["source_format"], "json")
        self.assertTrue(merged["has_subsec"])
        self.assertEqual(merged["epoch_ms"], 1765579512600)
        self.assertEqual(merged["subtitles"], [{"name": "Creator"}])
        self.assertEqual(merged["snapshot_ids"], ["s2", "s1"])
        self.assertEqual(len(merged["sidecar_refs"]), 1)

    def test_dedupRecords(self) -> None:
        """Verify dedupRecords collapses 1.5s HTML/JSON twins and keeps distinct events."""
        norm = myactivity.ActivityNormalizer
        c_html = takeout.ActivityCell(
            header_title="Search",
            body_html=self._htmlBody("python", "https://www.google.com/search?q=python", "Dec 12, 2025, 3:45:12 PM MST"),
            source_format="html",
        )
        c_json = takeout.ActivityCell.fromJsonItem({
            "header": "Search", "title": "Searched for python",
            "titleUrl": "https://www.google.com/search?q=python",
            "time": "2025-12-12T22:45:12.800Z", "products": ["Search"],
        })
        c_other = takeout.ActivityCell.fromJsonItem({
            "header": "Search", "title": "Searched for python",
            "titleUrl": "https://www.google.com/search?q=python",
            "time": "2025-12-12T22:45:20.000Z", "products": ["Search"],
        })
        recs = [
            norm.normalizeCell(c_html, product_name="Search", snapshot_id="s1"),
            norm.normalizeCell(c_json, product_name="Search", snapshot_id="s2"),
            norm.normalizeCell(c_other, product_name="Search", snapshot_id="s2"),
        ]
        deduped, stats = norm.dedupRecords(recs)
        self.assertEqual(stats["input_count"], 3)
        self.assertEqual(stats["output_count"], 2)
        self.assertEqual(stats["twins_collapsed"], 1)
        self.assertEqual(stats["json_upgrades"], 1)
        self.assertTrue(deduped[0]["has_subsec"])


if __name__ == "__main__":
    unittest.main()
