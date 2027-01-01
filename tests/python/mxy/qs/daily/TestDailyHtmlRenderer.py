#!/usr/bin/env python3
"""Unit tests for mxy.qs.daily.DailyHtmlRenderer."""

import datetime
import importlib
from pathlib import Path
import sys
import unittest
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import daily  # noqa: E402  # DailyHtmlRenderer


class TestDailyHtmlRenderer(unittest.TestCase):
    """Verify deterministic colors, HTML escaping, filter controls, and index."""

    def test_streamColor(self) -> None:
        """Return known palette hex colors and stable HSL fallback for plugins."""
        cls = daily.DailyHtmlRenderer
        self.assertEqual(cls.streamColor("gemini"), "#2563eb")
        self.assertEqual(cls.streamColor("vlc"), "#f97316")
        self.assertEqual(cls.streamColor("health"), "#10b981")
        self.assertEqual(cls.streamColor("nutrition"), "#84cc16")
        self.assertEqual(cls.streamColor("hostmon"), "#0369a1")
        self.assertEqual(cls.streamColor("journal"), "#be185d")
        c1 = cls.streamColor("custom_plugin_x")
        c2 = cls.streamColor("custom_plugin_x")
        self.assertEqual(c1, c2)
        self.assertTrue(c1.startswith("hsl("), c1)

    def test_formatTime(self) -> None:
        """Convert epoch ms to HH:MM:SS in requested timezone and handle zero."""
        cls = daily.DailyHtmlRenderer
        self.assertEqual(cls.formatTime(0), "--:--:--")
        self.assertEqual(cls.formatTime(1797681600000, tz="UTC"), "12:00:00")
        self.assertEqual(cls.formatTime(1797681600000, tz="Etc/GMT+7"), "05:00:00")
        expected_edm = (
            datetime.datetime.fromtimestamp(
                1797681600, tz=datetime.timezone.utc
            )
            .astimezone(ZoneInfo("America/Edmonton"))
            .strftime("%H:%M:%S")
        )
        self.assertEqual(
            cls.formatTime(1797681600000, tz="America/Edmonton"), expected_edm
        )

    def test_formatDuration(self) -> None:
        """Format dwell/duration badges cleanly for seconds, minutes, and hours."""
        fmt = daily.DailyHtmlRenderer.formatDuration
        self.assertEqual(fmt(0.0), "")
        self.assertEqual(fmt(2.5), "2.5s")
        self.assertEqual(fmt(45.0), "45s")
        self.assertEqual(fmt(125.0), "2m 05s")
        self.assertEqual(fmt(3900.0), "1h 05m")

    def test_renderDay(self) -> None:
        """Render zero-CDN day HTML with toggles, dwell badges, nav, and escaping."""
        day_doc = {
            "date_ymd": "2026-12-19",
            "max_tier": "personal",
            "total_events": 1,
            "visible_count": 1,
            "redacted_count": 0,
            "redacted_by_stream": {},
            "stream_counts": {"bash": 1},
            "events": [
                {
                    "event_id": "b1",
                    "stream": "bash",
                    "scope": "peridot",
                    "event_kind": "bash_command",
                    "privacy_tier": "personal",
                    "start_epoch_ms": 1797681600000,
                    "duration_sec": 125.0,
                    "title": "Run <script>alert(1)</script>",
                    "text_body": "pytest -q",
                }
            ],
        }
        buf = daily.DailyHtmlRenderer.renderDay(
            day_doc,
            tz="UTC",
            prev_date="2026-12-18",
            next_date="2026-12-20",
        )
        self.assertTrue("<!doctype html>" in buf, f"Missing doctype in {len(buf)}B")
        self.assertTrue('data-toggle-stream="bash"' in buf, f"Missing toggle in {len(buf)}B")
        self.assertTrue("2m 05s" in buf, f"Missing dwell badge in {len(buf)}B")
        self.assertTrue("2026-12-18.html" in buf, f"Missing prev link in {len(buf)}B")
        self.assertTrue("2026-12-20.html" in buf, f"Missing next link in {len(buf)}B")
        self.assertTrue("&lt;script&gt;alert(1)&lt;/script&gt;" in buf, "Missing HTML escape")
        self.assertFalse("<script>alert(1)</script>" in buf, "Unescaped script tag")
        self.assertFalse("https://" in buf, "Zero-CDN invariant violated")

    def test_renderDay_redacted(self) -> None:
        """Render redacted-count notice banner without leaking hidden strings."""
        day_doc = {
            "date_ymd": "2026-12-19",
            "max_tier": "personal",
            "total_events": 3,
            "visible_count": 0,
            "redacted_count": 3,
            "redacted_by_stream": {"chrome": 2, "gmail": 1},
            "stream_counts": {},
            "events": [],
        }
        buf = daily.DailyHtmlRenderer.renderDay(day_doc, tz="UTC")
        self.assertTrue("3 events hidden" in buf, f"Missing banner in {len(buf)}B")
        self.assertTrue("chrome: 2, gmail: 1" in buf, f"Missing breakdown in {len(buf)}B")

    def test_renderDay_tombstone(self) -> None:
        """Omit redacted banner and total counts when zero_tombstone is True."""
        day_doc = {
            "date_ymd": "2026-12-19",
            "max_tier": "personal",
            "audience": "family",
            "zero_tombstone": True,
            "total_events": 4,
            "visible_count": 1,
            "redacted_count": 3,
            "redacted_by_stream": {"chrome": 2, "gmail": 1},
            "stream_counts": {"bash": 1},
            "events": [
                {
                    "event_id": "b1",
                    "stream": "bash",
                    "scope": "peridot",
                    "event_kind": "bash_command",
                    "privacy_tier": "personal",
                    "start_epoch_ms": 1797681600000,
                    "duration_sec": 5.0,
                    "title": "git status",
                    "text_body": "",
                }
            ],
        }
        buf = daily.DailyHtmlRenderer.renderDay(day_doc, tz="UTC")
        self.assertTrue("git status" in buf, f"Missing visible event in {len(buf)}B")
        self.assertTrue("audience: family" in buf, f"Missing audience label in {len(buf)}B")
        self.assertFalse("Privacy gate active" in buf, "Leaked redacted banner")
        self.assertFalse("events hidden" in buf, "Leaked hidden count")
        self.assertFalse("of 4 events" in buf, "Leaked total_events denominator")

    def test_renderIndex(self) -> None:
        """Render index.html linking days newest-first with visible/hidden counts."""
        rng = {
            "max_tier": "personal",
            "dates": ["2026-12-18", "2026-12-19"],
            "total_visible": 5,
            "total_redacted": 2,
            "days": {
                "2026-12-18": {"visible_count": 2, "redacted_count": 0, "stream_counts": {"bash": 2}},
                "2026-12-19": {"visible_count": 3, "redacted_count": 2, "stream_counts": {"emacs": 3}},
            },
        }
        buf = daily.DailyHtmlRenderer.renderIndex(rng, tz="UTC")
        self.assertTrue("2026-12-19.html" in buf, f"Missing newest day in {len(buf)}B")
        self.assertTrue("2026-12-18.html" in buf, f"Missing older day in {len(buf)}B")
        self.assertLess(buf.index("2026-12-19.html"), buf.index("2026-12-18.html"))

    def test_renderIndex_tombstone(self) -> None:
        """Omit Hidden column and hidden totals on zero-tombstone index renders."""
        rng = {
            "max_tier": "personal",
            "audience": "family",
            "zero_tombstone": True,
            "dates": ["2026-12-19"],
            "total_visible": 1,
            "total_redacted": 3,
            "days": {
                "2026-12-19": {
                    "visible_count": 1,
                    "redacted_count": 3,
                    "stream_counts": {"bash": 1},
                }
            },
        }
        buf = daily.DailyHtmlRenderer.renderIndex(rng, tz="UTC")
        self.assertTrue("2026-12-19.html" in buf, f"Missing day link in {len(buf)}B")
        self.assertTrue("audience: family" in buf, f"Missing audience in {len(buf)}B")
        self.assertFalse("<th>Hidden</th>" in buf, "Leaked Hidden column")
        self.assertFalse("Hidden:" in buf, "Leaked Hidden total")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps DailyHtmlRenderer cleanly."""
        importlib.import_module("mxy.qs.daily.DailyHtmlRenderer")
        self.assertTrue(isinstance(daily.DailyHtmlRenderer, type))


if __name__ == "__main__":
    unittest.main()
