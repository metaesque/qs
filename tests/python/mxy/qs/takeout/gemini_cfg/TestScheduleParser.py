#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini_cfg.ScheduleParser."""

import importlib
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

from mxy.qs.takeout import gemini_cfg  # noqa: E402  # ScheduleParser


class TestScheduleParser(unittest.TestCase):
    """Verify Scheduled Actions detection, cadence normalization, and parsing."""

    def test_isScheduleFile(self) -> None:
        """Match Scheduled Actions paths and exclude Gems or Skills."""
        sp = gemini_cfg.ScheduleParser
        self.assertTrue(sp.isScheduleFile("Scheduled Actions/actions.json"))
        self.assertTrue(sp.isScheduleFile("scheduled_actions.json"))
        self.assertTrue(sp.isScheduleFile("schedules/morning.md"))
        self.assertFalse(sp.isScheduleFile("Gems/advisor.json"))
        self.assertFalse(sp.isScheduleFile("Skills/audit.md"))

    def test_normCadence(self) -> None:
        """Normalize common cadence phrases and preserve custom expressions."""
        sp = gemini_cfg.ScheduleParser
        self.assertEqual(sp.normCadence("Every Day"), "daily")
        self.assertEqual(sp.normCadence("WEEKLY"), "weekly")
        self.assertEqual(sp.normCadence("every month"), "monthly")
        self.assertEqual(sp.normCadence(""), "custom")
        self.assertEqual(sp.normCadence("cron:0 7 * * 1"), "cron:0 7 * * 1")

    def test_parseAction(self) -> None:
        """Normalize Scheduled Action dict fields, enabled state, and hash."""
        sp = gemini_cfg.ScheduleParser
        act = sp.parseAction(
            {
                "actionId": "morning-brief",
                "title": "Morning Brief",
                "prompt": "Summarize HCIP tasks due today.",
                "recurrence": "Every Day",
                "cron": "0 7 * * *",
                "time_zone": "America/Edmonton",
                "status": "paused",
                "nextRunTime": "2027-01-02T14:00:00Z",
                "updateTime": "2026-12-30T10:00:00Z",
            },
            source_rel="Scheduled Actions/actions.json",
        )
        self.assertEqual(act["entity_id"], "scheduled_action:morning_brief")
        self.assertEqual(act["kind"], "scheduled_action")
        self.assertEqual(act["cadence"], "daily")
        self.assertEqual(act["cron"], "0 7 * * *")
        self.assertEqual(act["timezone"], "America/Edmonton")
        self.assertFalse(act["enabled"])
        self.assertEqual(act["next_run_at"], "2027-01-02T14:00:00Z")
        self.assertEqual(len(act["content_sha256"]), 64)

    def test_parseFile(self) -> None:
        """Parse both JSON and Markdown Scheduled Action files."""
        sp = gemini_cfg.ScheduleParser
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            md_p = root / "weekly.md"
            md_p.write_text(
                "# Weekly Audit\nCadence: weekly\nTimezone: America/Edmonton\n"
                "Enabled: true\n\nCheck DMARC alignment logs.\n",
                encoding="utf-8",
            )
            parsed = sp.parseFile(md_p, rel_path="Scheduled Actions/weekly.md")
            self.assertEqual(len(parsed), 1)
            self.assertEqual(parsed[0]["title"], "Weekly Audit")
            self.assertEqual(parsed[0]["cadence"], "weekly")
            self.assertTrue(parsed[0]["enabled"])
            self.assertEqual(parsed[0]["prompt"], "Check DMARC alignment logs.")

    def test_parseDir(self) -> None:
        """Walk Takeout/Gemini and parse only Scheduled Actions artifacts."""
        sp = gemini_cfg.ScheduleParser
        with tempfile.TemporaryDirectory() as tmp:
            g_dir = Path(tmp).resolve() / "Takeout" / "Gemini"
            (g_dir / "Gems").mkdir(parents=True)
            (g_dir / "Scheduled Actions").mkdir(parents=True)
            (g_dir / "Gems" / "g1.json").write_text(
                json.dumps({"name": "Not a schedule", "instructions": "Ignore"}),
                encoding="utf-8",
            )
            (g_dir / "Scheduled Actions" / "actions.json").write_text(
                json.dumps(
                    {
                        "scheduledActions": [
                            {"id": "a1", "title": "Daily Check", "cadence": "daily", "prompt": "Ping"},
                            {"id": "a2", "title": "Weekly Sync", "cadence": "weekly", "prompt": "Sync"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            found = sp.parseDir(g_dir)
            self.assertEqual([a["entity_id"] for a in found], [
                "scheduled_action:a1",
                "scheduled_action:a2",
            ])

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps ScheduleParser cleanly."""
        importlib.import_module("mxy.qs.takeout.gemini_cfg.ScheduleParser")
        self.assertTrue(isinstance(gemini_cfg.ScheduleParser, type))


if __name__ == "__main__":
    unittest.main()
