#!/usr/bin/env python3
"""Unit tests for mxy.qs.privacy.PrivacyAuditor."""

import argparse
import contextlib
import importlib
import io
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

from mxy import qs  # noqa: E402  # Paths
from mxy.qs import privacy, proto  # noqa: E402  # PrivacyAuditor, DayLedgerAdapter


class TestPrivacyAuditor(unittest.TestCase):
    """Verify PrivacyAuditor scanning, sensitive-text isolation, and CLI output."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths inside a resolved temp directory."""
        base = Path(tmp).resolve()
        root = base / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={"HOME": str(base / "home")})

    @staticmethod
    def _seedStreams(paths: qs.Paths) -> None:
        """Write nested .pbl.gz and flat .jsonl Tier-2 day ledgers across scopes."""
        b_days = paths.streamDir("bash", "peridot") / "days"
        proto.DayLedgerAdapter(b_days, stream="bash", account="peridot").writeDay(
            "2026-12-19",
            [
                {
                    "event_id": "b1",
                    "stream": "bash",
                    "event_kind": "bash_command",
                    "account": "peridot",
                    "start_epoch_ms": 1797681600000,
                    "end_epoch_ms": 1797681602000,
                    "date_ymd": "2026-12-19",
                    "title": "ls media",
                    "text_body": "curl https://docs.python.org/3/",
                    "attrs": {"cwd": "/Volumes/Media/Trips/video.mp4"},
                }
            ],
            fmt="pbl.gz",
        )
        c_days = paths.streamDir("chrome", "mystery_prof") / "days"
        c_days.mkdir(parents=True, exist_ok=True)
        (c_days / "2026-12-19.jsonl").write_text(
            json.dumps(
                {
                    "event_id": "c1",
                    "stream": "chrome",
                    "event_kind": "visit",
                    "account": "mystery_prof",
                    "start_epoch_ms": 1797681700000,
                    "end_epoch_ms": 1797681705000,
                    "date_ymd": "2026-12-19",
                    "title": "Mystery Title",
                    "attrs": {"url": "https://unclassified.example/path"},
                }
            )
            + "\n",
            encoding="utf-8",
        )
        s_days = paths.streamDir("chrome", "ryder") / "days"
        proto.DayLedgerAdapter(s_days, stream="chrome", account="ryder").writeDay(
            "2026-12-19",
            [
                {
                    "event_id": "s1",
                    "stream": "chrome",
                    "event_kind": "visit",
                    "account": "ryder",
                    "start_epoch_ms": 1797681800000,
                    "end_epoch_ms": 1797681805000,
                    "date_ymd": "2026-12-19",
                    "title": "SECRET_RYDER_TITLE",
                    "attrs": {
                        "url": "https://hidden-nsfw.invalid/x",
                        "file_path": "/Secret/Folder/clip.mp4",
                    },
                }
            ],
            fmt="pbl.gz",
        )

    def test_audit(self) -> None:
        """Report unclassified scopes, dirs, domains while shielding sensitive data."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedStreams(paths)
            auditor = privacy.PrivacyAuditor.fromPaths(paths)
            res = auditor.audit()
            self.assertEqual(res["events_scanned"], 3)
            self.assertEqual(
                [r["scope"] for r in res["unclassified_scopes"]],
                ["mystery_prof"],
            )
            dirs = [r["dir"] for r in res["unclassified_dirs"]]
            doms = [r["domain"] for r in res["unclassified_domains"]]
            self.assertIn("/Volumes/Media/Trips", dirs)
            self.assertIn("docs.python.org", doms)
            self.assertIn("unclassified.example", doms)
            self.assertNotIn("hidden-nsfw.invalid", doms)
            self.assertNotIn("/Secret/Folder", dirs)

    def test_formatReport(self) -> None:
        """Render <=80-column TextTable output with zero backticks or secret leaks."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedStreams(paths)
            res = privacy.PrivacyAuditor.fromPaths(paths).audit()
            text = privacy.PrivacyAuditor.formatReport(res)
            self.assertTrue("[PRIVACY AUDIT]" in text, text[:120])
            self.assertTrue("mystery_prof" in text, text[:120])
            self.assertFalse("`" in text)
            self.assertFalse("SECRET_RYDER_TITLE" in text)
            for line in text.splitlines():
                self.assertLessEqual(len(line), 80, line)

    def test_runCli(self) -> None:
        """Execute audit-privacy parser and JSON/text CLI modes."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedStreams(paths)
            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="cmd")
            privacy.PrivacyAuditor.configureParser(sub)
            ns = parser.parse_args(["audit-privacy", "--json"])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = privacy.PrivacyAuditor.runCli(paths, ns)
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["events_scanned"], 3)
            self.assertIn("template_snippet", payload)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps PrivacyAuditor cleanly."""
        importlib.import_module("mxy.qs.privacy.PrivacyAuditor")
        self.assertTrue(isinstance(privacy.PrivacyAuditor, type))


if __name__ == "__main__":
    unittest.main()
