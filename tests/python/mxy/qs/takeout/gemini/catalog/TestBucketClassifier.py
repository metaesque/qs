#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.catalog.BucketClassifier."""

import argparse
import contextlib
import importlib
import io
import json
from pathlib import Path
import sys
import tempfile
from typing import Any, Optional, Sequence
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
from mxy.qs import takeout  # noqa: E402  # Attachment
from mxy.qs.takeout.gemini import catalog, model, store  # noqa: E402  # BucketClassifier, Chat, Prompt, Response, Turn, IntermediaryStore


class TestBucketClassifier(unittest.TestCase):
    """Verify 4-bucket chat classification, taint floors, and CLI reporting."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs.Paths inside a resolved temporary workspace."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _makeChat(
        cid: str,
        title: str,
        p_md: str,
        r_md: str,
        *,
        account: str = "wade@holst.ca",
        sprint_id: Optional[str] = None,
        atts: Optional[Sequence[Any]] = None,
    ) -> Any:
        """Construct a deterministic 1-turn Chat fixture."""
        turn = model.Turn(
            chat_id=cid,
            timestamp_iso="2026-12-20T12:00:00Z",
            timestamp_utc="2026-12-20T12:00:00Z",
            timestamp_epoch=1797768000.0,
            date_ymd="2026-12-20",
            prompt=model.Prompt(p_md, attachments=atts),
            response=model.Response(r_md),
            turn_index=1,
        )
        return model.Chat(
            chat_id=cid,
            account=account,
            title=title,
            sprint_id=sprint_id,
            turns=[turn],
        )

    def test_stripBoilerplate(self) -> None:
        """Strip attached packs, fences, and discovery blocks from prompts."""
        f3 = "\x60" * 3
        raw = (
            "Plan a weekend hike.\n"
            f"{f3}text\nhcip 800 VDC\n{f3}\n"
            "[READ]\nhcip/docs/AGENTS.md\n[/READ]\n"
            "# METACLAW MULTI-FILE PACK\n"
            "hcip_sim microgrid\n"
        )
        cleaned = catalog.BucketClassifier.stripBoilerplate(raw)
        self.assertEqual(cleaned, "Plan a weekend hike.")

    def test_classifyChat(self) -> None:
        """Tag chats accurately across hcip, metaxy:<project>, and personal."""
        clf = catalog.BucketClassifier
        f5 = "\x60" * 5

        c_hcip = self._makeChat(
            "c_hcip_1",
            "hcip: 800 VDC Microgrid Busway",
            "Size the behind-the-meter microgrid feeder.",
            "Feeder sized at 2.5 MW.",
        )
        v_hcip = clf.classifyChat(c_hcip)
        self.assertEqual(v_hcip["bucket"], "hcip")
        self.assertEqual(v_hcip["primary_bucket"], "hcip")

        c_qs = self._makeChat(
            "c_qs_1",
            "qs: add export-hcip command",
            "Wire hcip exporter inside qs CLI.",
            f"Done.\n\n{f5}text\n[FILE:qs/bin/qs.py]\nx = 1\n[/FILE:qs/bin/qs.py]\n{f5}",
        )
        v_qs = clf.classifyChat(c_qs)
        self.assertEqual(v_qs["bucket"], "metaxy:qs")
        self.assertEqual(v_qs["primary_bucket"], "metaxy")
        self.assertTrue(v_qs["is_other_code_project"])

        c_audio = self._makeChat(
            "c_aud_1",
            "Timestamp drift fix",
            "Inspect mxy.audio calibration pipeline.",
            "Calibrated chunk boundaries.",
            sprint_id="AUDIO-TS-ALIGN",
        )
        self.assertEqual(clf.classifyBucket(c_audio), "metaxy:audio")

        c_pers = self._makeChat(
            "c_pers_1",
            "Oregon Waterfall Hike",
            "Recommend a scenic day hike near Ashland.\n# METACLAW MULTI-FILE PACK\nhcip\n",
            "Try Mill Creek Falls.",
        )
        self.assertEqual(clf.classifyBucket(c_pers), "personal")

        att = takeout.Attachment(
            href="gemx://hcip_v11.md", display_name="hcip_v11.md (40.0 KB)"
        )
        c_att = self._makeChat(
            "c_att_1", "Tenant CapEx Review", "Check IRR.", "IRR passes.", atts=[att]
        )
        self.assertEqual(clf.classifyBucket(c_att), "hcip")

    def test_classifyChat_taint(self) -> None:
        """Enforce [X] and /x SENSITIVE taint floors above HCIP and Metaxy."""
        clf = catalog.BucketClassifier
        c_x = self._makeChat(
            "c_taint_x",
            "hcip: Mixed Strategy & Candid Note",
            "[X] Private explicit note inside HCIP chat",
            "Kept private.",
        )
        vx = clf.classifyChat(c_x)
        self.assertEqual(vx["bucket"], "sensitive")
        self.assertEqual(vx["primary_bucket"], "sensitive")
        self.assertEqual(vx["topic_bucket"], "hcip")
        self.assertTrue(vx["is_sensitive"])

        c_slash = self._makeChat(
            "c_taint_s",
            "qs: Refactoring notes",
            "/x Candid private reflection",
            "Noted.",
        )
        vs = clf.classifyChat(c_slash)
        self.assertEqual(vs["bucket"], "sensitive")
        self.assertEqual(vs["topic_bucket"], "metaxy:qs")

    def test_classifyCatalog(self) -> None:
        """Classify stored catalog, tally 4 buckets, and support bucket filtering."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade@holst.ca")
            istore.upsertChats(
                [
                    self._makeChat("c1", "hcip: Venlo Loop", "50C waste-heat loop.", "OK"),
                    self._makeChat("c2", "qs: Build parser", "Parse Takeout.", "OK"),
                    self._makeChat("c3", "Dinner Recipe", "Roast tomatoes.", "OK"),
                    self._makeChat("c4", "Private Log", "/x Sensitive note.", "OK"),
                ]
            )
            res = catalog.BucketClassifier.classifyCatalog(
                paths, account="wade@holst.ca"
            )
            self.assertEqual(res["total_chats"], 4)
            self.assertEqual(
                res["primary_counts"],
                {"hcip": 1, "metaxy": 1, "personal": 1, "sensitive": 1},
            )

            only_qs = catalog.BucketClassifier.classifyCatalog(
                paths, account="wade@holst.ca", bucket="metaxy:qs"
            )
            self.assertEqual(only_qs["matched_count"], 1)
            self.assertEqual(only_qs["items"][0]["chat_id"], "c2")

    def test_formatReport(self) -> None:
        """Render <=80-column TextTable classification summary with zero backticks."""
        rep = catalog.BucketClassifier.formatReport(
            {
                "total_chats": 2,
                "primary_counts": {
                    "hcip": 1,
                    "metaxy": 1,
                    "personal": 0,
                    "sensitive": 0,
                },
                "items": [
                    {
                        "bucket": "hcip",
                        "chat_id": "1122334455",
                        "turn_count": 4,
                        "title": "800 VDC Microgrid",
                    },
                    {
                        "bucket": "metaxy:qs",
                        "chat_id": "aabbccddee",
                        "turn_count": 2,
                        "title": "Takeout Importer",
                    },
                ],
            }
        )
        self.assertTrue("[CHAT-CLASSIFY]" in rep, rep[:120])
        self.assertTrue("metaxy:qs" in rep, rep[:200])
        self.assertFalse("\x60" in rep)
        for ln in rep.splitlines():
            self.assertLessEqual(len(ln), 80, ln)

    def test_runCli(self) -> None:
        """Execute qs chat classify CLI in JSON and table modes cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            istore = store.IntermediaryStore(paths, "wade@holst.ca")
            istore.upsertChats(
                [self._makeChat("c1", "hcip: Busway", "800 VDC busway.", "Sized.")]
            )
            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="cmd")
            catalog.BucketClassifier.configureParser(sub)

            j_buf = io.StringIO()
            with contextlib.redirect_stdout(j_buf):
                rc = catalog.BucketClassifier.runCli(
                    paths,
                    parser.parse_args(
                        ["classify", "--account", "wade@holst.ca", "--json"]
                    ),
                )
            self.assertEqual(rc, 0)
            payload = json.loads(j_buf.getvalue())
            self.assertEqual(payload["primary_counts"]["hcip"], 1)

            t_buf = io.StringIO()
            with contextlib.redirect_stdout(t_buf):
                rc_t = catalog.BucketClassifier.runCli(
                    paths,
                    parser.parse_args(["classify", "--account", "wade@holst.ca"]),
                )
            self.assertEqual(rc_t, 0)
            self.assertTrue("[CHAT-CLASSIFY]" in t_buf.getvalue())

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps BucketClassifier cleanly."""
        importlib.import_module("mxy.qs.takeout.gemini.catalog.BucketClassifier")
        self.assertTrue(isinstance(catalog.BucketClassifier, type))


if __name__ == "__main__":
    unittest.main()
