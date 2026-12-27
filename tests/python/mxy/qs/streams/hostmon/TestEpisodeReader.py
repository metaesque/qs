#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.hostmon.EpisodeReader."""

import gzip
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

from mxy.qs.streams import hostmon  # noqa: E402  # EpisodeReader


class TestEpisodeReader(unittest.TestCase):
    """Verify hostmon episode discovery, parsing, offset resume, and gzip."""

    @staticmethod
    def _episode(
        *,
        host: str = "peridot",
        kind: str = "app_focus",
        ts: float = 1797696000.0,
        end_ts: float = 1797696060.0,
        title: str = "Focus: Emacs",
        attrs: dict | None = None,
        metrics: dict | None = None,
    ) -> dict:
        """Build one canonical 16-field hostmon episode dictionary."""
        return {
            "episode_id": hostmon.EpisodeReader.episodeId(
                host, kind, ts, end_ts, title
            ),
            "host": host,
            "kind": kind,
            "ts": ts,
            "iso": "2026-12-19T16:00:00+00:00",
            "end_ts": end_ts,
            "end_iso": "2026-12-19T16:01:00+00:00",
            "duration_sec": round(end_ts - ts, 3),
            "ym": "2026-12",
            "date_ymd": "2026-12-19",
            "title": title,
            "significance": 60,
            "privacy_tier": "private",
            "tags": ["hostmon", "focus"],
            "metrics": metrics if metrics is not None else {"duration_sec": 60.0},
            "attrs": attrs if attrs is not None else {"host": host, "app": "Emacs"},
        }

    def test_normHost(self) -> None:
        """Normalize host strings safely and fall back on traversal tokens."""
        fn = hostmon.EpisodeReader.normHost
        self.assertEqual(fn("Peridot"), "peridot")
        self.assertEqual(fn("spark_01"), "spark_01")
        self.assertEqual(fn("../escape"), "local")
        self.assertEqual(fn("", fallback="compute"), "compute")

    def test_inferHost(self) -> None:
        """Infer host from <host>/<YYYY-MM>/episodes.jsonl or flat paths."""
        fn = hostmon.EpisodeReader.inferHost
        self.assertEqual(
            fn("/tmp/node/data/episodes/peridot/2026-12/episodes.jsonl"),
            "peridot",
        )
        self.assertEqual(fn("/tmp/raw/hostmon/spark1/ep.jsonl"), "spark1")
        self.assertEqual(fn("/tmp/raw/hostmon/episodes.jsonl"), "local")
        self.assertEqual(
            fn("/tmp/raw/hostmon/episodes.jsonl", explicit_host="Compute"),
            "compute",
        )

    def test_discoverFiles(self) -> None:
        """Discover sorted unique *.jsonl and *.jsonl.gz symlink-safely."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ep_p = root / "episodes" / "peridot" / "2026-12" / "episodes.jsonl"
            ep_p.parent.mkdir(parents=True)
            ep_p.write_text("{}\n", encoding="utf-8")

            gz_p = root / "episodes" / "spark1" / "2026-12" / "episodes.jsonl.gz"
            gz_p.parent.mkdir(parents=True)
            with gzip.open(gz_p, "wb") as fh:
                fh.write(b"{}\n")

            (root / "episodes" / "spark1" / "2026-12" / "ignore.jsonl.bak").write_text(
                "{}\n", encoding="utf-8"
            )
            found = hostmon.EpisodeReader.discoverFiles([root / "episodes"])
            self.assertEqual(found, [ep_p.resolve(), gz_p.resolve()])

            only_p = hostmon.EpisodeReader.discoverFiles(
                [root / "episodes"], host_filter="peridot"
            )
            self.assertEqual(only_p, [ep_p.resolve()])

    def test_parseRecord(self) -> None:
        """Parse all five hostmon episode kinds with deterministic SHA-256."""
        kinds = [
            ("app_focus", "Focus: Emacs", {"app": "Emacs"}, {"duration_sec": 60.0}),
            ("hid_idle", "Idle: 360s", {}, {"peak_idle_sec": 360.0}),
            ("net_context", "Net: en0 (2 peers)", {"primary_iface": "en0"}, {"established_count": 2.0}),
            ("compute_burst", "Burst: vllm", {"top_exe": "vllm"}, {"peak_load1": 8.5}),
            ("security_listener_change", "Listeners: +1/-0", {"added": "tcp:0.0.0.0:8080"}, {"added_count": 1.0}),
        ]
        for kind, title, attrs, metrics in kinds:
            raw = self._episode(kind=kind, title=title, attrs=attrs, metrics=metrics)
            raw.pop("episode_id")
            rec = hostmon.EpisodeReader.parseRecord(raw, tz="UTC")
            assert rec is not None
            self.assertEqual(rec["kind"], kind)
            self.assertEqual(len(rec["episode_id"]), 24)
            self.assertEqual(len(rec["content_sha256"]), 64)
            self.assertEqual(rec["logical_id"], f"hostmon:peridot:{rec['episode_id']}")
            self.assertEqual(rec["attrs"]["host"], "peridot")

        self.assertIsNone(hostmon.EpisodeReader.parseRecord({"kind": "", "ts": 100.0}))
        with self.assertRaises(ValueError):
            hostmon.EpisodeReader.parseRecord(self._episode(), tz="Bad/Zone")

    def test_readFromOffset_resume(self) -> None:
        """Read initial lines, count malformed lines, and resume from byte offset."""
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp).resolve() / "peridot" / "2026-12" / "episodes.jsonl"
            fp.parent.mkdir(parents=True)
            line1 = json.dumps(self._episode(title="Focus: Emacs"))
            fp.write_text(f"{line1}\nnot-json\n", encoding="utf-8")

            r1 = hostmon.EpisodeReader.readFromOffset(fp, tz="UTC")
            self.assertEqual(len(r1["records"]), 1)
            self.assertEqual(r1["malformed_lines"], 1)
            self.assertEqual(r1["line_number"], 2)

            line2 = json.dumps(
                self._episode(
                    ts=1797696120.0, end_ts=1797696180.0, title="Focus: Chrome"
                )
            )
            with fp.open("a", encoding="utf-8") as fh:
                fh.write(f"{line2}\n")

            r2 = hostmon.EpisodeReader.readFromOffset(
                fp,
                start_offset=r1["end_offset"],
                start_line=r1["line_number"] + 1,
                tz="UTC",
            )
            self.assertEqual(len(r2["records"]), 1)
            self.assertEqual(r2["records"][0]["title"], "Focus: Chrome")
            self.assertEqual(r2["line_number"], 3)

    def test_readFromOffset_gzip(self) -> None:
        """Read compressed .jsonl.gz episode files cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp).resolve() / "spark1" / "2026-12" / "episodes.jsonl.gz"
            fp.parent.mkdir(parents=True)
            row = json.dumps(self._episode(host="spark1", kind="compute_burst", title="Burst: vllm"))
            with gzip.open(fp, "wb") as fh:
                fh.write((row + "\n").encode("utf-8"))

            res = hostmon.EpisodeReader.readFromOffset(fp, tz="UTC")
            self.assertEqual(len(res["records"]), 1)
            self.assertEqual(res["records"][0]["host"], "spark1")
            self.assertEqual(res["records"][0]["kind"], "compute_burst")

    def test_readFromOffset_filter(self) -> None:
        """Filter mixed-host episode files by host_filter and track filtered_out."""
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp).resolve() / "episodes.jsonl"
            l1 = json.dumps(self._episode(host="peridot", title="Focus: Emacs"))
            l2 = json.dumps(self._episode(host="spark1", kind="compute_burst", title="Burst: vllm"))
            fp.write_text(f"{l1}\n{l2}\n", encoding="utf-8")

            res = hostmon.EpisodeReader.readFromOffset(
                fp, tz="UTC", host_filter="spark1"
            )
            self.assertEqual(len(res["records"]), 1)
            self.assertEqual(res["records"][0]["host"], "spark1")
            self.assertEqual(res["filtered_out"], 1)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps EpisodeReader cleanly."""
        importlib.import_module("mxy.qs.streams.hostmon.EpisodeReader")
        self.assertTrue(isinstance(hostmon.EpisodeReader, type))


if __name__ == "__main__":
    unittest.main()
