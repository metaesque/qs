#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.hostmon.HostmonCli and qs_hostmon.py."""

import argparse
import contextlib
import importlib
import importlib.util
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

from mxy import qs  # noqa: E402  # Paths, Stream
from mxy.qs import cli, daily  # noqa: E402  # StreamRegistry, DailyHtmlRenderer
from mxy.qs.streams import hostmon  # noqa: E402  # EpisodeReader, HostmonCli, HostmonStream


class TestHostmonCli(unittest.TestCase):
    """Verify HostmonCli commands, <=80-col output, qs_hostmon, and daily HTML."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs workspace with a Gmail account directory present."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, environ={})
        paths.accountDir("operator@example.com").mkdir(parents=True, exist_ok=True)
        return paths

    @staticmethod
    def _seedEpisodes(paths: qs.Paths) -> Path:
        """Write sample hostmon episodes under sibling node/data/episodes."""
        ep_dir = (
            paths.projects_root
            / "node"
            / "data"
            / "episodes"
            / "peridot"
            / "2026-12"
        )
        ep_dir.mkdir(parents=True, exist_ok=True)
        rows = [
            {
                "episode_id": hostmon.EpisodeReader.episodeId(
                    "peridot", "app_focus", 1797696000.0, 1797696300.0, "Focus: Emacs"
                ),
                "host": "peridot",
                "kind": "app_focus",
                "ts": 1797696000.0,
                "iso": "2026-12-19T16:00:00+00:00",
                "end_ts": 1797696300.0,
                "end_iso": "2026-12-19T16:05:00+00:00",
                "duration_sec": 300.0,
                "ym": "2026-12",
                "date_ymd": "2026-12-19",
                "title": "Focus: Emacs",
                "significance": 60,
                "privacy_tier": "personal",
                "tags": ["hostmon", "focus"],
                "metrics": {"duration_sec": 300.0, "samples": 10.0},
                "attrs": {"host": "peridot", "app": "Emacs"},
            },
            {
                "episode_id": hostmon.EpisodeReader.episodeId(
                    "peridot",
                    "security_listener_change",
                    1797696400.0,
                    1797696400.0,
                    "Listeners: +1/-0",
                ),
                "host": "peridot",
                "kind": "security_listener_change",
                "ts": 1797696400.0,
                "iso": "2026-12-19T16:06:40+00:00",
                "end_ts": 1797696400.0,
                "end_iso": "2026-12-19T16:06:40+00:00",
                "duration_sec": 0.0,
                "ym": "2026-12",
                "date_ymd": "2026-12-19",
                "title": "Listeners: +1/-0",
                "significance": 95,
                "privacy_tier": "personal",
                "tags": ["hostmon", "security"],
                "metrics": {"added_count": 1.0},
                "attrs": {"host": "peridot", "added": "tcp:0.0.0.0:8080"},
            },
        ]
        fp = ep_dir / "episodes.jsonl"
        fp.write_text(
            "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
        )
        return fp

    def test_buildParser(self) -> None:
        """Register host-scoped flags without --account and block resolveAccount."""
        parser = hostmon.HostmonCli.buildParser()
        ns_ing = parser.parse_args(
            ["ingest", "--host", "peridot", "--dry-run", "--json"]
        )
        self.assertEqual(ns_ing.hostmon_action, "ingest")
        self.assertEqual(ns_ing.host, "peridot")
        self.assertTrue(ns_ing.dry_run and ns_ing.as_json)
        self.assertFalse(hasattr(ns_ing, "account"))

        ns_srch = parser.parse_args(
            ["search", "Emacs", "--kind", "app_focus", "--min-duration", "60", "-n", "5"]
        )
        self.assertEqual(ns_srch.kind, "app_focus")
        self.assertEqual(ns_srch.min_duration, 60.0)
        self.assertEqual(ns_srch.limit, 5)

        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            with self.assertRaises(ValueError):
                hostmon.HostmonCli.resolveAccount(paths)

    def test_configureParser(self) -> None:
        """Attach hostmon subcommand family onto a parent argparse subparser."""
        root = argparse.ArgumentParser()
        sub = root.add_subparsers(dest="cmd", required=True)
        hostmon.HostmonCli.configureParser(sub)
        ns = root.parse_args(["hostmon", "stats", "--host", "peridot"])
        self.assertEqual(ns.cmd, "hostmon")
        self.assertEqual(ns.hostmon_action, "stats")
        self.assertEqual(ns.host, "peridot")

    def test_formatIngest(self) -> None:
        """Render <=80-column ingest summary table with Output receipts."""
        out = hostmon.HostmonCli.formatIngest(
            {
                "hosts": ["peridot"],
                "dry_run": False,
                "raw": {"files_discovered": 1, "files_scanned": 1, "files_skipped": 0, "records_parsed": 2, "novel": 2, "deduplicated": 0},
                "intermediary": {"days_updated": 1, "events_added": 2, "events_updated": 0},
                "output_rel_paths": ["qs/data/stream/hostmon/peridot/index.json"],
            }
        )
        self.assertTrue("[QS HOSTMON INGEST] host=peridot" in out, out)
        self.assertTrue("Output: qs/data/stream/hostmon/peridot/index.json" in out, out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatStats(self) -> None:
        """Render <=80-column stats summary with by_kind and top_apps."""
        out = hostmon.HostmonCli.formatStats(
            {
                "hosts": ["peridot"],
                "tier1": {"record_count": 2, "tracked_sources": 1},
                "tier2": {
                    "day_count": 1,
                    "event_count": 2,
                    "first_day_ymd": "2026-12-19",
                    "last_day_ymd": "2026-12-19",
                    "total_duration_sec": 300.0,
                    "security_events": 1,
                    "by_kind": {"app_focus": 1, "security_listener_change": 1},
                    "top_apps": [{"app": "Emacs", "duration_sec": 300.0}],
                },
            }
        )
        self.assertTrue("[QS HOSTMON STATS] host=peridot" in out, out)
        self.assertTrue("Emacs" in out, out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_formatSearch(self) -> None:
        """Render <=80-column search table and clean empty-match message."""
        empty = hostmon.HostmonCli.formatSearch({"total_matched": 0, "matches": []})
        self.assertTrue("No matching hostmon episodes." in empty, empty)

        out = hostmon.HostmonCli.formatSearch(
            {
                "total_matched": 1,
                "matches": [
                    {
                        "date_ymd": "2026-12-19",
                        "host": "peridot",
                        "event_kind": "app_focus",
                        "duration_sec": 300.0,
                        "title": "Focus: Emacs",
                    }
                ],
            }
        )
        self.assertTrue("Focus: Emacs" in out, out)
        self.assertFalse("`" in out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 80, line)

    def test_runCli_ingest(self) -> None:
        """Execute ingest, stats, and search via HostmonCli.main in JSON/text."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedEpisodes(paths)

            buf_ing = io.StringIO()
            with contextlib.redirect_stdout(buf_ing):
                rc = hostmon.HostmonCli.main(
                    ["ingest", "--tz", "UTC", "--json"], paths=paths
                )
            self.assertEqual(rc, 0)
            ing_data = json.loads(buf_ing.getvalue())
            self.assertEqual(ing_data["hosts"], ["peridot"])
            self.assertEqual(ing_data["raw"]["novel"], 2)

            buf_st = io.StringIO()
            with contextlib.redirect_stdout(buf_st):
                rc_st = hostmon.HostmonCli.main(
                    ["stats", "--host", "peridot", "--json"], paths=paths
                )
            self.assertEqual(rc_st, 0)
            st_data = json.loads(buf_st.getvalue())
            self.assertTrue(st_data["ready"])
            self.assertEqual(st_data["tier2"]["security_events"], 1)

            buf_srch = io.StringIO()
            with contextlib.redirect_stdout(buf_srch):
                rc_s = hostmon.HostmonCli.main(
                    ["search", "Emacs", "--kind", "app_focus", "--min-duration", "100", "--json"],
                    paths=paths,
                )
            self.assertEqual(rc_s, 0)
            s_data = json.loads(buf_srch.getvalue())
            self.assertEqual(s_data["total_matched"], 1)
            self.assertEqual(s_data["matches"][0]["title"], "Focus: Emacs")

    def test_main_script(self) -> None:
        """Invoke zero-CWD qs/bin/qs_hostmon.py entrypoint directly."""
        bin_path = PROJECT_ROOT / "bin" / "qs_hostmon.py"
        spec = importlib.util.spec_from_file_location("qs_hostmon_bin", bin_path)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedEpisodes(paths)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = mod.main(["ingest", "--tz", "UTC", "--dry-run", "--json"], paths=paths)
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["dry_run"])
            self.assertEqual(payload["raw"]["novel"], 2)

    def test_flow_registry(self) -> None:
        """Verify StreamRegistry wires HostmonStream + HostmonCli dynamically."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            reg = cli.StreamRegistry(paths=paths)
            entry = reg.require("hostmon")
            self.assertEqual(entry["class_name"], "HostmonStream")
            self.assertEqual(entry["cli_name"], "HostmonCli")
            self.assertIs(reg.hostCliMap()["hostmon"], hostmon.HostmonCli)
            self.assertIs(reg.allCliMap()["hostmon"], hostmon.HostmonCli)
            tbl = cli.StreamRegistry.formatTable(reg.listStreams())
            self.assertTrue("hostmon" in tbl, tbl[:160])

    def test_flow_daily(self) -> None:
        """Render ingested hostmon Tier-2 QsEvents in DailyHtmlRenderer HTML."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedEpisodes(paths)
            st = hostmon.HostmonStream(paths=paths, environ={})
            st.ingest(tz="UTC")
            evs = st.timelineStore("peridot").day_ledger.loadDay(
                "2026-12-19", as_day_record=False
            )
            self.assertEqual(len(evs), 2)
            day_doc = {
                "date_ymd": "2026-12-19",
                "max_tier": "personal",
                "total_events": len(evs),
                "visible_count": len(evs),
                "redacted_count": 0,
                "redacted_by_stream": {},
                "stream_counts": {"hostmon": len(evs)},
                "events": [
                    {
                        "event_id": ev["event_id"],
                        "stream": ev["stream"],
                        "scope": "peridot",
                        "event_kind": ev["event_kind"],
                        "privacy_tier": ev["privacy_tier"],
                        "start_epoch_ms": ev["start_epoch_ms"],
                        "duration_sec": float((ev.get("metrics") or {}).get("duration_sec") or 0.0),
                        "title": ev["title"],
                        "text_body": ev["text_body"],
                    }
                    for ev in evs
                ],
            }
            html_out = daily.DailyHtmlRenderer.renderDay(day_doc, tz="UTC")
            self.assertTrue(
                'data-toggle-stream="hostmon"' in html_out,
                f"Missing hostmon toggle in {len(html_out)}B",
            )
            self.assertTrue(
                "#0369a1" in html_out,
                f"Missing hostmon color in {len(html_out)}B",
            )
            self.assertTrue(
                "Focus: Emacs" in html_out,
                f"Missing event title in {len(html_out)}B",
            )
            self.assertFalse("https://" in html_out, "Zero-CDN invariant violated")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps HostmonCli cleanly."""
        importlib.import_module("mxy.qs.streams.hostmon.HostmonCli")
        self.assertTrue(isinstance(hostmon.HostmonCli, type))


if __name__ == "__main__":
    unittest.main()
