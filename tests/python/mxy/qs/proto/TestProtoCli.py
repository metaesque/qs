#!/usr/bin/env python3
"""Unit tests for mxy.qs.proto.ProtoCli bidirectional pb CLI subcommands."""

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
from typing import Any, Dict, List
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
from mxy.qs import proto  # noqa: E402  # EventFrameStore, ProtoCli


class TestProtoCli(unittest.TestCase):
    """Verify ProtoCli cat, from-jsonl, verify, and TextTable rendering."""

    @staticmethod
    def _makePaths(tmp_dir: str) -> Any:
        """Create isolated qs.Paths root inside a resolved temp directory."""
        root = Path(tmp_dir).resolve() / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return qs.Paths(projectsRoot=root, environ={})

    @staticmethod
    def _sampleRows() -> List[Dict[str, Any]]:
        """Build two Tier-2 daily JSONL records for CLI round-trip tests."""
        return [
            {
                "record_kind": "gemini_turn",
                "record_id": "t_cli_1",
                "chat_id": "c_cli",
                "timestamp_epoch": 1796166000.0,
                "date_ymd": "2026-12-01",
                "prompt": {"markdown": "CLI prompt one"},
            },
            {
                "record_kind": "gemini_event",
                "record_id": "ev_cli_2",
                "event_id": "ev_cli_2",
                "timestamp_epoch": 1796166200.0,
                "date_ymd": "2026-12-01",
                "content_markdown": "CLI event two",
            },
        ]

    @staticmethod
    def _runPb(paths: Any, argv: List[str]) -> tuple:
        """Run ProtoCli with parsed arguments and capture (rc, stdout, stderr)."""
        import argparse

        parser = argparse.ArgumentParser()
        sub = parser.add_subparsers(dest="subcommand")
        proto.ProtoCli.configureParser(sub)
        args = parser.parse_args(["pb", *argv])
        out_buf, err_buf = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
            rc = proto.ProtoCli.runCli(paths, args)
        return rc, out_buf.getvalue(), err_buf.getvalue()

    def test_defaultOutPath(self) -> None:
        """Verify defaultOutPath derives .pbl.gz and .pbl sibling paths."""
        cls = proto.ProtoCli
        self.assertEqual(
            cls.defaultOutPath("/tmp/2026-12-18.jsonl", raw=False).name,
            "2026-12-18.pbl.gz",
        )
        self.assertEqual(
            cls.defaultOutPath("/tmp/2026-12-18.jsonl", raw=True).name,
            "2026-12-18.pbl",
        )

    def test_discoverTargets(self) -> None:
        """Verify discoverTargets finds .pbl and .pbl.gz under stream root."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            day_dir = paths.streamDir("gemini", "wade") / "days" / "2026"
            f1 = day_dir / "2026-12-01.pbl.gz"
            f2 = day_dir / "2026-12-02.pbl"
            proto.EventFrameStore.writeEvents(f1, self._sampleRows())
            proto.EventFrameStore.writeEvents(f2, self._sampleRows()[:1])
            found = proto.ProtoCli.discoverTargets(paths)
            self.assertEqual([p.name for p in found], ["2026-12-01.pbl.gz", "2026-12-02.pbl"])

    def test_formatStatsTable(self) -> None:
        """Verify formatStatsTable renders full <=80-col values without truncation."""
        rendered = proto.ProtoCli.formatStatsTable(
            {
                "event_count": 379,
                "compressed": True,
                "jsonl_bytes": 12488000,
                "raw_proto_bytes": 12100000,
                "proto_bytes": 3620800,
                "ratio": 3.45,
                "savings_pct": 71.0,
                "elapsed_ms": 295.23,
                "events_per_sec": 1283.7,
            }
        )
        self.assertTrue("pbl.gz (gzip)" in rendered, rendered[:200])
        self.assertTrue("12,488,000 B" in rendered, rendered[:200])
        self.assertTrue("3.45x (71.0%)" in rendered, rendered[:200])
        self.assertFalse("$" in rendered, rendered)
        self.assertFalse("`" in rendered)
        for line in rendered.splitlines():
            self.assertLessEqual(len(line), 80)

    def test_formatVerifyTable(self) -> None:
        """Verify formatVerifyTable displays full byte counts and paths <=80c."""
        rendered = proto.ProtoCli.formatVerifyTable(
            [
                {
                    "ok": True,
                    "recovered": False,
                    "frame_count": 379,
                    "file_bytes": 3620800,
                    "path": "/tmp/qs_sample.pbl.gz",
                }
            ]
        )
        self.assertTrue("3,620,800 B" in rendered, rendered)
        self.assertTrue("qs_sample.pbl.gz" in rendered, rendered)
        for line in rendered.splitlines():
            self.assertLessEqual(len(line), 80)

    def test_auditResiduals(self) -> None:
        """Verify auditResiduals ranks unmodeled payload_json catch-all keys."""
        with tempfile.TemporaryDirectory() as tmp:
            fp = Path(tmp).resolve() / "day.pbl.gz"
            rows = self._sampleRows()
            rows[0]["response"] = {"markdown": "Large unmodeled response body text"}
            proto.EventFrameStore.writeEvents(fp, rows, account="wade")
            rep = proto.ProtoCli.auditResiduals([fp], top_n=5)
            self.assertEqual(rep["events_total"], 2)
            self.assertGreater(rep["residual_bytes_total"], 0)
            self.assertEqual(rep["keys"][0]["key"], "response")
            tbl = proto.ProtoCli.formatResiduals(rep)
            self.assertTrue("QS Residual Catch-All Audit" in tbl, tbl[:120])
            for line in tbl.splitlines():
                self.assertLessEqual(len(line), 80)

    def test_runCli_jsonl(self) -> None:
        """Verify pb from-jsonl compiles JSONL and prints TextTable or JSON."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            src = paths.dataDir() / "sample.jsonl"
            dst = paths.dataDir() / "sample.pbl.gz"
            src.write_text(
                "\n".join(json.dumps(r) for r in self._sampleRows()) + "\n",
                encoding="utf-8",
            )
            rc, out, err = self._runPb(
                paths, ["from-jsonl", str(src), "-o", str(dst), "--account", "wade"]
            )
            self.assertEqual(rc, 0, err)
            self.assertTrue(dst.is_file())
            self.assertTrue("QS Protobuf Conversion" in out, out[:120])
            self.assertTrue("Output:" in out, out[:120])

            rc_j, out_j, _ = self._runPb(
                paths, ["from-jsonl", str(src), "--raw", "--json"]
            )
            self.assertEqual(rc_j, 0)
            parsed = json.loads(out_j)
            self.assertEqual(parsed["event_count"], 2)
            self.assertFalse(parsed["compressed"])

    def test_runCli_cat(self) -> None:
        """Verify pb cat streams JSONL and textproto with --limit support."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            pb_p = paths.dataDir() / "day.pbl.gz"
            proto.EventFrameStore.writeEvents(pb_p, self._sampleRows(), account="wade")

            rc, out, err = self._runPb(paths, ["cat", str(pb_p), "--format", "jsonl"])
            self.assertEqual(rc, 0, err)
            lines = [json.loads(ln) for ln in out.splitlines() if ln.strip()]
            self.assertEqual(len(lines), 2)
            self.assertEqual(lines[0]["event_id"], "t_cli_1")

            rc_t, out_t, _ = self._runPb(
                paths, ["cat", str(pb_p), "--format", "textproto", "--limit", "1"]
            )
            self.assertEqual(rc_t, 0)
            self.assertTrue("# Frame 1" in out_t, out_t[:120])
            self.assertTrue("t_cli_1" in out_t, out_t[:120])
            self.assertFalse("ev_cli_2" in out_t)

    def test_runCli_verify(self) -> None:
        """Verify pb verify detects truncated tails and recovers with flag."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            pb_p = paths.streamDir("gemini", "wade") / "days" / "2026" / "2026-12-01.pbl"
            proto.EventFrameStore.writeEvents(pb_p, self._sampleRows(), account="wade")

            rc_ok, out_ok, _ = self._runPb(paths, ["verify"])
            self.assertEqual(rc_ok, 0)
            self.assertTrue("OK" in out_ok, out_ok[:120])

            with open(pb_p, "ab") as fh:
                fh.write(b"\x0fcut")
            rc_bad, _, _ = self._runPb(paths, ["verify", str(pb_p)])
            self.assertEqual(rc_bad, 1)

            rc_fix, out_fix, _ = self._runPb(
                paths, ["verify", str(pb_p), "--recover-tail", "--json"]
            )
            self.assertEqual(rc_fix, 0)
            res = json.loads(out_fix)
            self.assertTrue(res["ok"])
            self.assertTrue(res["results"][0]["recovered"])

    def test_runCli_residuals(self) -> None:
        """Verify pb residuals prints catch-all audit table and JSON payload."""
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._makePaths(tmp)
            pb_p = paths.dataDir() / "res.pbl.gz"
            rows = self._sampleRows()
            rows[0]["response"] = {"markdown": "Assistant text in residual json"}
            proto.EventFrameStore.writeEvents(pb_p, rows, account="wade")

            rc, out, err = self._runPb(paths, ["residuals", str(pb_p)])
            self.assertEqual(rc, 0, err)
            self.assertTrue("response" in out, out[:200])

            rc_j, out_j, _ = self._runPb(paths, ["residuals", str(pb_p), "--json"])
            self.assertEqual(rc_j, 0)
            parsed = json.loads(out_j)
            self.assertEqual(parsed["keys"][0]["key"], "response")


if __name__ == "__main__":
    unittest.main()
