#!/usr/bin/env python3
"""Unit tests for mxy.qs.streams.hostmon.Tier1Store."""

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

from mxy.qs.streams import hostmon  # noqa: E402  # EpisodeReader, Tier1Store


class TestTier1Store(unittest.TestCase):
    """Verify hostmon Tier-1 sharding, resume, rotation, host filters, stats."""

    @staticmethod
    def _clock() -> str:
        """Return deterministic UTC ISO-8601 timestamp."""
        return "2026-12-22T20:00:00Z"

    @staticmethod
    def _line(
        *,
        host: str = "peridot",
        kind: str = "app_focus",
        ts: float = 1797696000.0,
        end_ts: float = 1797696060.0,
        ymd: str = "2026-12-19",
        title: str = "Focus: Emacs",
    ) -> str:
        """Serialize one canonical hostmon episode JSONL line."""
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
                "end_iso": f"{ymd}T16:01:00+00:00",
                "duration_sec": round(end_ts - ts, 3),
                "ym": ymd[:7],
                "date_ymd": ymd,
                "title": title,
                "significance": 60,
                "privacy_tier": "private",
                "tags": ["hostmon", kind],
                "metrics": {"duration_sec": round(end_ts - ts, 3)},
                "attrs": {"host": host, "app": "Emacs"},
            }
        )

    def test_ingestSources(self) -> None:
        """Ingest episode JSONL files into shards and skip unchanged repeats."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / "episodes" / "peridot" / "2026-12" / "episodes.jsonl"
            src.parent.mkdir(parents=True)
            src.write_text(
                self._line(kind="app_focus", title="Focus: Emacs")
                + "\n"
                + self._line(
                    kind="compute_burst",
                    ts=1797696120.0,
                    end_ts=1797696240.0,
                    title="Burst: vllm",
                )
                + "\n",
                encoding="utf-8",
            )
            store = hostmon.Tier1Store(root / "cas", clock_fn=self._clock)
            r1 = store.ingestSources(
                [root / "episodes"], collect_records=True, tz="UTC"
            )
            self.assertEqual(r1["files_scanned"], 1)
            self.assertEqual(r1["novel"], 2)
            self.assertEqual(r1["deduplicated"], 0)
            sha0 = r1["novel_records"][0]["content_sha256"]
            self.assertTrue(store.hasSha(sha0))
            loaded = store.readBySha(sha0)
            assert loaded is not None
            self.assertEqual(loaded["title"], "Focus: Emacs")

            r2 = store.ingestSources([root / "episodes"], tz="UTC")
            self.assertEqual(r2["files_skipped"], 1)
            self.assertEqual(r2["novel"], 0)

    def test_ingestSources_resume(self) -> None:
        """Resume appended episode JSONL file from saved byte_offset cursor."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / "episodes" / "peridot" / "2026-12" / "episodes.jsonl"
            src.parent.mkdir(parents=True)
            src.write_text(self._line(title="Focus: Emacs") + "\n", encoding="utf-8")
            store = hostmon.Tier1Store(root / "cas", clock_fn=self._clock)
            store.ingestSources([src], tz="UTC")

            with src.open("a", encoding="utf-8") as fh:
                fh.write(
                    self._line(
                        ts=1797696200.0,
                        end_ts=1797696260.0,
                        title="Focus: Chrome",
                    )
                    + "\n"
                )
            r2 = store.ingestSources([src], collect_records=True, tz="UTC")
            self.assertEqual(r2["resumed_files"], 1)
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["novel_records"][0]["title"], "Focus: Chrome")

    def test_ingestSources_rotate(self) -> None:
        """Detect rotated episode file, rescan fully, and deduplicate overlap."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / "episodes" / "spark1" / "2026-12" / "episodes.jsonl"
            src.parent.mkdir(parents=True)
            l1 = self._line(host="spark1", ts=1797696000.0, end_ts=1797696060.0, title="Focus: A")
            l2 = self._line(host="spark1", ts=1797696100.0, end_ts=1797696160.0, title="Focus: B")
            l3 = self._line(host="spark1", ts=1797696200.0, end_ts=1797696260.0, title="Focus: C")
            src.write_text(f"{l1}\n{l2}\n", encoding="utf-8")
            store = hostmon.Tier1Store(root / "cas", clock_fn=self._clock)
            store.ingestSources([src], tz="UTC")

            src.write_text(f"{l2}\n{l3}\n", encoding="utf-8")
            r2 = store.ingestSources([src], tz="UTC")
            self.assertEqual(r2["rotated_files"], 1)
            self.assertEqual(r2["novel"], 1)
            self.assertEqual(r2["deduplicated"], 1)

    def test_ingestSources_host(self) -> None:
        """Isolate host-filtered watermarks from unscoped ingest cursors."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / "episodes" / "mixed.jsonl"
            src.parent.mkdir(parents=True)
            src.write_text(
                self._line(host="peridot", title="Focus: Emacs")
                + "\n"
                + self._line(
                    host="spark1",
                    kind="compute_burst",
                    ts=1797696120.0,
                    end_ts=1797696240.0,
                    title="Burst: vllm",
                )
                + "\n",
                encoding="utf-8",
            )
            store = hostmon.Tier1Store(root / "cas", clock_fn=self._clock)
            r_p = store.ingestSources([src], host="peridot", tz="UTC")
            self.assertEqual(r_p["novel"], 1)
            self.assertEqual(r_p["filtered_out"], 1)
            self.assertEqual(store.discoveredHosts(), ["peridot"])

            r_all = store.ingestSources([src], tz="UTC")
            self.assertEqual(r_all["novel"], 1)
            self.assertEqual(r_all["deduplicated"], 1)
            self.assertEqual(store.discoveredHosts(), ["peridot", "spark1"])

    def test_ingestSources_dryrun(self) -> None:
        """Count novel records on dry_run without creating shards or watermarks."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / "episodes.jsonl"
            src.write_text(self._line() + "\n", encoding="utf-8")
            store = hostmon.Tier1Store(root / "cas", clock_fn=self._clock)
            res = store.ingestSources([src], dry_run=True, tz="UTC")
            self.assertEqual(res["novel"], 1)
            self.assertFalse(store.watermarksPath().is_file())
            self.assertEqual(store.stats()["record_count"], 0)

    def test_recordsByHost(self) -> None:
        """Group stored records chronologically by host and report kind stats."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / "episodes.jsonl"
            src.write_text(
                self._line(
                    host="peridot",
                    kind="hid_idle",
                    ts=1797782400.0,
                    end_ts=1797782800.0,
                    ymd="2026-12-20",
                    title="Idle: 400s",
                )
                + "\n"
                + self._line(
                    host="peridot",
                    kind="app_focus",
                    ts=1797696000.0,
                    end_ts=1797696060.0,
                    ymd="2026-12-19",
                    title="Focus: Emacs",
                )
                + "\n"
                + self._line(
                    host="spark1",
                    kind="security_listener_change",
                    ts=1797868800.0,
                    end_ts=1797868800.0,
                    ymd="2026-12-21",
                    title="Listeners: +1/-0",
                )
                + "\n",
                encoding="utf-8",
            )
            store = hostmon.Tier1Store(root / "cas", clock_fn=self._clock)
            store.ingestSources([src], tz="UTC")
            grouped = store.recordsByHost()
            self.assertEqual(list(grouped.keys()), ["peridot", "spark1"])
            self.assertEqual(
                [r["date_ymd"] for r in grouped["peridot"]],
                ["2026-12-19", "2026-12-20"],
            )
            st_p = store.stats(host="peridot")
            self.assertEqual(st_p["record_count"], 2)
            self.assertEqual(st_p["by_kind"], {"app_focus": 1, "hid_idle": 1})
            self.assertEqual(st_p["date_min"], "2026-12-19")
            self.assertEqual(st_p["date_max"], "2026-12-20")
            self.assertEqual(st_p["host_filter"], "peridot")

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps Tier1Store cleanly."""
        importlib.import_module("mxy.qs.streams.hostmon.Tier1Store")
        self.assertTrue(isinstance(hostmon.Tier1Store, type))


if __name__ == "__main__":
    unittest.main()
