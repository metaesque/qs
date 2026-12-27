#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.hostmon.HostmonStream."""

import importlib
import json
import os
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
from mxy.qs import cli, streams  # noqa: E402  # StreamRegistry, HostStream
from mxy.qs.streams import hostmon  # noqa: E402  # EpisodeReader, HostmonStream


class TestHostmonStream(unittest.TestCase):
    """Verify HostmonStream discovery, host partitioning, stats, and search."""

    @staticmethod
    def _makePaths(tmp: str) -> qs.Paths:
        """Create isolated qs workspace with a Gmail account folder present."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, environ={})
        paths.accountDir("operator@example.com").mkdir(parents=True, exist_ok=True)
        return paths

    @staticmethod
    def _line(
        *,
        host: str = "peridot",
        kind: str = "app_focus",
        ts: float = 1797696000.0,
        end_ts: float = 1797696180.0,
        ymd: str = "2026-12-19",
        title: str = "Focus: Emacs",
        attrs: dict | None = None,
        metrics: dict | None = None,
        significance: int = 60,
    ) -> str:
        """Serialize one canonical hostmon episode JSONL row."""
        dur = round(max(0.0, end_ts - ts), 3)
        return json.dumps(
            {
                "episode_id": hostmon.EpisodeReader.episodeId(
                    host, kind, ts, end_ts, title
                ),
                "host": host,
                "kind": kind,
                "ts": ts,
                "iso": f"{ymd}T16:00:00+00:00",
                "end_ts": end_ts,
                "end_iso": f"{ymd}T16:03:00+00:00",
                "duration_sec": dur,
                "ym": ymd[:7],
                "date_ymd": ymd,
                "title": title,
                "significance": significance,
                "privacy_tier": "private",
                "tags": ["hostmon", kind],
                "metrics": metrics if metrics is not None else {"duration_sec": dur},
                "attrs": attrs if attrs is not None else {"host": host, "app": "Emacs"},
            }
        )

    @classmethod
    def _seedSibling(cls, paths: qs.Paths) -> Path:
        """Seed sibling node/data/episodes/<host>/<YYYY-MM>/episodes.jsonl."""
        ep_root = paths.projects_root / "node" / "data" / "episodes"
        p_file = ep_root / "peridot" / "2026-12" / "episodes.jsonl"
        p_file.parent.mkdir(parents=True, exist_ok=True)
        p_file.write_text(
            cls._line(
                host="peridot",
                kind="app_focus",
                ts=1797696000.0,
                end_ts=1797696300.0,
                title="Focus: Emacs",
                attrs={"host": "peridot", "app": "Emacs"},
            )
            + "\n"
            + cls._line(
                host="peridot",
                kind="security_listener_change",
                ts=1797696400.0,
                end_ts=1797696400.0,
                title="Listeners: +1/-0",
                attrs={"host": "peridot", "added": "tcp:0.0.0.0:8080"},
                metrics={"added_count": 1.0},
                significance=95,
            )
            + "\n",
            encoding="utf-8",
        )
        s_file = ep_root / "spark1" / "2026-12" / "episodes.jsonl"
        s_file.parent.mkdir(parents=True, exist_ok=True)
        s_file.write_text(
            cls._line(
                host="spark1",
                kind="compute_burst",
                ts=1797697000.0,
                end_ts=1797697200.0,
                title="Burst: vllm",
                attrs={"host": "spark1", "top_exe": "vllm"},
                metrics={"duration_sec": 200.0, "peak_load1": 9.2},
            )
            + "\n",
            encoding="utf-8",
        )
        return ep_root

    def test_defaultSources(self) -> None:
        """Resolve fallback raw/hostmon without mkdir, sibling, and env override."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            st = hostmon.HostmonStream(paths=paths, environ={})
            self.assertIsInstance(st, streams.HostStream)
            self.assertEqual(st.SCOPE_KIND, qs.Stream.SCOPE_HOST)
            self.assertEqual(st.defaultSources(), [paths.rawDir("hostmon")])
            self.assertFalse(paths.rawDir("hostmon").exists())

            raw_dir = paths.rawDir("hostmon")
            raw_dir.mkdir(parents=True)
            sib_dir = paths.projects_root / "node" / "data" / "episodes"
            sib_dir.mkdir(parents=True)
            self.assertEqual(st.defaultSources(), [raw_dir, sib_dir])

            d1 = Path(tmp).resolve() / "env_one"
            d2 = Path(tmp).resolve() / "env_two"
            st_env = hostmon.HostmonStream(
                paths=paths,
                environ={
                    hostmon.HostmonStream.ENV_LOG_DIR: f"{d1}{os.pathsep}{d2}"
                },
            )
            self.assertEqual(st_env.defaultSources(), [d1, d2])

    def test_splitRaw(self) -> None:
        """Partition Tier-2 ledgers strictly by host with zero account fallback."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSibling(paths)
            st = hostmon.HostmonStream(
                paths=paths, environ={}, clock_fn=lambda: "2026-12-22T22:00:00Z"
            )
            st.getRaw(tz="UTC")
            inter = st.splitRaw()
            self.assertEqual(inter["hosts"], ["peridot", "spark1"])
            self.assertEqual(inter["events_added"], 3)
            self.assertTrue(
                (paths.streamDir("hostmon", "peridot") / "index.json").is_file()
            )
            self.assertTrue(
                (paths.streamDir("hostmon", "spark1") / "index.json").is_file()
            )
            self.assertFalse(
                paths.streamDir("hostmon", "operator@example.com").exists()
            )

    def test_cleanRaw(self) -> None:
        """Aggregate by_kind, top_apps, and security_events across host scopes."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSibling(paths)
            st = hostmon.HostmonStream(
                paths=paths, environ={}, clock_fn=lambda: "2026-12-22T22:00:00Z"
            )
            self.assertFalse(st.cleanRaw()["ready"])
            st.ingest(tz="UTC")

            audit = st.cleanRaw()
            self.assertTrue(audit["ready"])
            self.assertEqual(audit["hosts"], ["peridot", "spark1"])
            t2 = audit["tier2"]
            self.assertEqual(t2["event_count"], 3)
            self.assertEqual(t2["security_events"], 1)
            self.assertEqual(t2["total_duration_sec"], 500.0)
            self.assertEqual(
                t2["by_kind"],
                {
                    "app_focus": 1,
                    "compute_burst": 1,
                    "security_listener_change": 1,
                },
            )
            self.assertEqual(
                t2["top_apps"], [{"app": "Emacs", "duration_sec": 300.0}]
            )

            only_s = st.cleanRaw(host="spark1")
            self.assertEqual(only_s["hosts"], ["spark1"])
            self.assertEqual(only_s["tier2"]["event_count"], 1)
            self.assertEqual(only_s["tier2"]["security_events"], 0)

    def test_search(self) -> None:
        """Search newest-first across all host scopes with kind and duration filters."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSibling(paths)
            st = hostmon.HostmonStream(paths=paths, environ={})
            st.ingest(tz="UTC")

            all_res = st.search()
            self.assertEqual(all_res["total_matched"], 3)
            self.assertEqual(all_res["matches"][0]["host"], "spark1")

            burst = st.search(pattern="vllm", kind="compute_burst", min_duration=150.0)
            self.assertEqual(burst["total_matched"], 1)
            self.assertEqual(burst["matches"][0]["top_exe"], "vllm")

            peridot_only = st.search(host="peridot", kind="security_listener_change")
            self.assertEqual(peridot_only["total_matched"], 1)
            self.assertEqual(peridot_only["matches"][0]["host"], "peridot")

    def test_ingest_dryrun(self) -> None:
        """Report dry-run counts without writing pack shards or daily ledgers."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            self._seedSibling(paths)
            st = hostmon.HostmonStream(paths=paths, environ={})
            dry = st.ingest(tz="UTC", dry_run=True)
            self.assertTrue(dry["dry_run"])
            self.assertEqual(dry["raw"]["novel"], 3)
            self.assertEqual(dry["hosts"], ["peridot", "spark1"])
            self.assertEqual(dry["output_rel_paths"], [])
            self.assertFalse(paths.streamDir("hostmon").exists())

    def test_ingest_repeat(self) -> None:
        """Skip unchanged files on repeat ingest and resume appended episodes."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            ep_root = self._seedSibling(paths)
            st = hostmon.HostmonStream(paths=paths, environ={})
            r1 = st.ingest(tz="UTC")
            self.assertEqual(r1["raw"]["novel"], 3)
            rels = r1["output_rel_paths"]
            self.assertTrue("qs/data/stream/hostmon/peridot/index.json" in rels, rels)

            r2 = st.ingest(tz="UTC")
            self.assertEqual(r2["raw"]["files_skipped"], 2)
            self.assertEqual(r2["raw"]["novel"], 0)

            p_file = ep_root / "peridot" / "2026-12" / "episodes.jsonl"
            with p_file.open("a", encoding="utf-8") as fh:
                fh.write(
                    self._line(
                        host="peridot",
                        kind="app_focus",
                        ts=1797698000.0,
                        end_ts=1797698120.0,
                        title="Focus: Chrome",
                        attrs={"host": "peridot", "app": "Chrome"},
                    )
                    + "\n"
                )
            r3 = st.ingest(tz="UTC")
            self.assertEqual(r3["raw"]["resumed_files"], 1)
            self.assertEqual(r3["raw"]["novel"], 1)
            self.assertEqual(st.cleanRaw(host="peridot")["tier2"]["event_count"], 3)

    def test_flow_registry(self) -> None:
        """Verify StreamRegistry auto-discovers HostmonStream dynamically."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            reg = cli.StreamRegistry(paths=paths)
            found = reg.discover(refresh=True)
            self.assertIn("hostmon", found, sorted(found.keys()))
            self.assertEqual(found["hostmon"]["class_name"], "HostmonStream")
            self.assertEqual(found["hostmon"]["scope_kind"], "host")
            inst = reg.instantiate("hostmon")
            self.assertIsInstance(inst, qs.Stream)
            self.assertEqual(inst.streamName(), "hostmon")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps HostmonStream cleanly."""
        importlib.import_module("mxy.qs.streams.hostmon.HostmonStream")
        self.assertTrue(isinstance(hostmon.HostmonStream, type))


if __name__ == "__main__":
    unittest.main()
