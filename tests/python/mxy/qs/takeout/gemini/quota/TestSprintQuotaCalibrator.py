#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.quota.SprintQuotaCalibrator."""

import argparse
import ast
import contextlib
import datetime
import inspect
import io
import json
from pathlib import Path
import sys
import tempfile
from typing import Any, Mapping, Optional
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[7]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402  # Paths
from mxy.qs.takeout.gemini import model, quota, store  # noqa: E402  # Chat, Prompt, Response, Turn, SprintQuotaCalibrator, IntermediaryStore


class TestSprintQuotaCalibrator(unittest.TestCase):
    """Verify per-tier 5-hour quota burn calibration, drain math, and CLI."""

    FIXED_NOW = datetime.datetime(
        2026, 12, 14, 18, 0, 0, tzinfo=datetime.timezone.utc
    ).timestamp()

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[:120]!r})"

    @classmethod
    def _mkTurn(
        cls,
        cid: str,
        idx: int,
        offset_sec: float,
        p_md: str,
        r_md: str,
        p_tok: int = 40_000,
        r_tok: int = 4_000,
        model_slug: Optional[str] = None,
        telemetry: Optional[Mapping[str, Any]] = None,
    ) -> Any:
        """Construct a deterministic sprint Turn with optional usage telemetry."""
        ep = cls.FIXED_NOW - 7_200.0 + float(offset_sec)
        iso = datetime.datetime.fromtimestamp(
            ep, tz=datetime.timezone.utc
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
        return model.Turn(
            chat_id=cid,
            timestamp_iso=iso,
            timestamp_utc=iso,
            timestamp_epoch=ep,
            date_ymd=iso[:10],
            prompt=model.Prompt(p_md, token_count=p_tok, token_count_source="rust_tokenizer"),
            response=model.Response(
                r_md,
                telemetry=telemetry,
                token_count=r_tok,
                token_count_source="rust_tokenizer",
            ),
            turn_index=idx,
            model_slug=model_slug,
            prompt_tokens=p_tok,
            response_tokens=r_tok,
            total_tokens=p_tok + r_tok,
            token_count_source="rust_tokenizer",
        )

    @classmethod
    def _seedSprintCorpus(cls, root: Path) -> Any:
        """Seed multi-tier sprint chats with empirical 5h usage deltas."""
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        (root / "config").mkdir(parents=True, exist_ok=True)
        src_tiers = PROJECTS_ROOT / "config" / "model_tiers.json"
        if src_tiers.is_file():
            (root / "config" / "model_tiers.json").write_text(
                src_tiers.read_text(encoding="utf-8"), encoding="utf-8"
            )
        sp_dir = root / "tasks" / "data" / "sprints"
        sp_dir.mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, environ={})
        istore = store.IntermediaryStore(paths, "wade")
        f5 = "\x60" * 5
        sp_json = json.dumps({
            "sprint_id": "QC-1",
            "batches": [
                {"id": "B1", "gear": "HIGH", "tier": "frontier", "expected_files": ["qs/lib/A.py"]},
                {"id": "B2", "gear": "MED", "tier": "mechanical", "expected_files": ["qs/lib/B.py"]},
            ],
        })
        c1 = model.Chat(
            chat_id="calib111aaaa0001",
            account="wade",
            title="Sprint QC-1 Calibration",
            sprint_id="QC-1",
            turns=[
                cls._mkTurn(
                    "calib111aaaa0001", 1, 0.0, "# Sprint QC-1: Plan",
                    f"Plan.\n\n{f5}text\n[SPRINT]\n{sp_json}\n[/SPRINT]\n{f5}",
                    p_tok=30_000, r_tok=2_000, model_slug="gemini-4-carbon",
                    telemetry={"usage_pct": 10.0},
                ),
                cls._mkTurn(
                    "calib111aaaa0001", 2, 180.0, "[HIGH]\n### AUTO-SPRINT BATCH B1 (1/2): Core",
                    f"Built A.\n\n{f5}text\n[FILE:qs/lib/A.py]\na = 1\n[/FILE:qs/lib/A.py]\n{f5}",
                    p_tok=60_000, r_tok=6_000, model_slug="gemini-4-carbon",
                    telemetry={"usage_pct": 13.4},
                ),
                cls._mkTurn(
                    "calib111aaaa0001", 3, 360.0, "[MED]\n### AUTO-SPRINT BATCH B2 (2/2): CLI",
                    f"Built B.\n\n{f5}text\n[FILE:qs/lib/B.py]\nb = 2\n[/FILE:qs/lib/B.py]\n{f5}",
                    p_tok=45_000, r_tok=5_000, model_slug="gemini-4-neon",
                ),
            ],
        )
        istore.upsertChats([c1], record_provenance=False)
        (sp_dir / "QC-1.json").write_text(
            json.dumps({
                "sprint_id": "QC-1",
                "status": "COMPLETED",
                "chat_scope": "/app/calib111aaaa0001",
                "batches": [
                    {"id": "B1", "tier": "frontier", "model": "4 Carbon", "gear": "HIGH"},
                    {"id": "B2", "tier": "mechanical", "model": "4 Neon", "gear": "MED"},
                ],
            }),
            encoding="utf-8",
        )
        return paths

    def test_normModelGear(self) -> None:
        """Verify 3-model x 4-gear routing across frontier, mechanical, fast."""
        cal = quota.SprintQuotaCalibrator
        c_hi = cal.normModelGear("Gemini 4 Carbon", "HIGH")
        self.assertEqual(c_hi["model"], "4 Carbon")
        self.assertEqual(c_hi["picker_slug"], "4-carbon")
        self.assertEqual(c_hi["gear"], "HIGH")
        self.assertEqual(c_hi["tier"], "frontier")

        n_med = cal.normModelGear("", "NONE", raw_tier="mechanical")
        self.assertEqual(n_med["model"], "4 Neon")
        self.assertEqual(n_med["gear"], "MED")
        self.assertEqual(n_med["tier"], "mechanical")

        h_low = cal.normModelGear("4 Hydrogen", "LOW")
        self.assertEqual(h_low["picker_slug"], "4-hydrogen")
        self.assertEqual(h_low["tier"], "fast")

    def test_extractUsageObs(self) -> None:
        """Extract 5-hour usage percentage snapshots and computed deltas."""
        cal = quota.SprintQuotaCalibrator
        turn = self._mkTurn(
            "c_obs", 1, 0.0, "[HIGH]\nRun", "Ok.",
            telemetry={"usage_before_pct": "12.5%", "usage_after_pct": 15.75},
        )
        obs = cal.extractUsageObs(turn)
        self.assertAlmostEqual(obs["usage_pct"] or 0.0, 15.75, places=3)
        self.assertAlmostEqual(obs["usage_delta_pct"] or 0.0, 3.25, places=3)

    def test_correlateDeltas(self) -> None:
        """Attribute within-5h interval deltas and ignore rollovers or >5h gaps."""
        cal = quota.SprintQuotaCalibrator
        rows = [
            {
                "account": "wade", "picker_slug": "4-neon", "chat_id": "c1",
                "turn_index": 1, "timestamp_epoch": 1_000.0,
                "calibrated_tokens": 50_000, "usage_pct": 20.0, "usage_delta_pct": None,
            },
            {
                "account": "wade", "picker_slug": "4-neon", "chat_id": "c1",
                "turn_index": 2, "timestamp_epoch": 1_120.0,
                "calibrated_tokens": 100_000, "usage_pct": None, "usage_delta_pct": None,
            },
            {
                "account": "wade", "picker_slug": "4-neon", "chat_id": "c1",
                "turn_index": 3, "timestamp_epoch": 1_240.0,
                "calibrated_tokens": 200_000, "usage_pct": 23.0, "usage_delta_pct": None,
            },
            {
                "account": "wade", "picker_slug": "4-neon", "chat_id": "c1",
                "turn_index": 4, "timestamp_epoch": 2_000.0,
                "calibrated_tokens": 100_000, "usage_pct": 4.0, "usage_delta_pct": None,
            },
            {
                "account": "wade", "picker_slug": "4-neon", "chat_id": "c1",
                "turn_index": 5, "timestamp_epoch": 30_000.0,
                "calibrated_tokens": 100_000, "usage_pct": 9.0, "usage_delta_pct": None,
            },
        ]
        deltas = cal.correlateDeltas(rows, window_hours=5.0)
        self.assertEqual([d["turn_index"] for d in deltas], [2, 3])
        self.assertAlmostEqual(deltas[0]["burn_pct"], 1.0, places=3)
        self.assertAlmostEqual(deltas[1]["burn_pct"], 2.0, places=3)

    def test_calibrate_tiers(self) -> None:
        """Write qs/data/quota_calibration.json with delta, proxy, and prior cells."""
        cal_cls = quota.SprintQuotaCalibrator
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedSprintCorpus(Path(tmp).resolve() / "projects")
            cal_obj = cal_cls(paths=paths, clock_fn=lambda: self.FIXED_NOW)
            res = cal_obj.calibrate(days=14.0)
            out_p = cal_cls.calibrationPath(paths)
            self.assertTrue(out_p.is_file())
            disk = json.loads(out_p.read_text(encoding="utf-8"))
            self.assertEqual(disk["schema_version"], 1)
            self.assertEqual(disk["sprint_count"], 1)
            self.assertEqual(disk["batch_count"], 2)
            self.assertEqual(len(disk["cells"]), 12)

            front = disk["tiers"]["frontier"]
            self.assertEqual(front["calibration_basis"], "empirical_delta")
            self.assertAlmostEqual(front["usage_pct_per_turn"], 3.4, places=2)
            self.assertAlmostEqual(front["usage_pct_per_batch"], 3.4, places=2)
            self.assertEqual(front["max_batches_to_80pct_cap"], 23)

            mech = disk["tiers"]["mechanical"]
            self.assertEqual(mech["calibration_basis"], "peak_window_proxy")
            self.assertGreater(mech["usage_pct_per_batch"], 0.0)

            fast = disk["tiers"]["fast"]
            self.assertEqual(fast["calibration_basis"], "tier_prior")
            self.assertEqual(res["output_rel_path"], "qs/data/quota_calibration.json")

    def test_estimateDrain(self) -> None:
        """Verify 80%-cap Drain-to-Completion readiness across multi-tier batches."""
        cal_cls = quota.SprintQuotaCalibrator
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedSprintCorpus(Path(tmp).resolve() / "projects")
            rep = cal_cls(paths=paths, clock_fn=lambda: self.FIXED_NOW).calibrate()
            ok = cal_cls.estimateDrain(
                rep,
                [{"tier": "frontier"}, {"tier": "mechanical"}, {"tier": "fast"}],
                current_usage_pct=70.0,
            )
            self.assertTrue(ok["can_drain_to_completion"])
            self.assertLess(ok["projected_usage_pct"], 80.0)

            over = cal_cls.estimateDrain(
                rep, 4, tier="frontier", current_usage_pct=72.0
            )
            self.assertFalse(over["can_drain_to_completion"])
            self.assertGreater(over["projected_usage_pct"], 80.0)

    def test_formatTable(self) -> None:
        """Render aligned <=80-column burn table with zero backticks or dollars."""
        cal_cls = quota.SprintQuotaCalibrator
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedSprintCorpus(Path(tmp).resolve() / "projects")
            rep = cal_cls(paths=paths, clock_fn=lambda: self.FIXED_NOW).calibrate(
                write_output=False
            )
            tbl = cal_cls.formatTable(rep)
            for req in (
                "Empirical 5h Quota Burn Calibration (80% Drain Cap)",
                "4 Carbon",
                "4 Neon",
                "4 Hydrogen",
                "frontier",
                "mechanical",
                "delta",
                "proxy",
                "prior",
            ):
                self.assertTrue(req in tbl, self._diag(tbl, req))
            for ln in tbl.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue(
                    "\x60" not in ln and "\x24" not in ln and "\u2014" not in ln, ln
                )

    def test_calibrate_progress(self) -> None:
        """Emit immediate bounded progress milestones and skip non-sprint chats."""
        from mxy.qs import takeout

        cal_cls = quota.SprintQuotaCalibrator
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedSprintCorpus(Path(tmp).resolve() / "projects")
            istore = store.IntermediaryStore(paths, "wade")
            rd_chat = model.Chat(
                chat_id="rdonly99bbbb0002",
                account="wade",
                title="hcip: General Strategy Chat",
                turns=[
                    self._mkTurn(
                        "rdonly99bbbb0002", 1, 60.0,
                        "Compare microgrid topologies.", "Ring busway.",
                    )
                ],
            )
            istore.upsertChats([rd_chat], record_provenance=False)

            p_buf = io.StringIO()
            rep = takeout.ProgressReporter.forStdout(stage="calib", stream=p_buf)
            res = cal_cls(paths=paths, clock_fn=lambda: self.FIXED_NOW).calibrate(
                days=14.0, progress=rep
            )
            self.assertEqual(res["sprint_count"], 1)
            p_out = p_buf.getvalue()
            for req in (
                "[PROGRESS calib] Scanning sprint ledgers and catalog headers",
                "[1/1] Hydrating sprint chats (calib111)",
                "[1/1] Replaying sprint token burn (calib111)",
                "Writing qs/data/quota_calibration.json (1 sprints)",
            ):
                self.assertTrue(req in p_out, self._diag(p_out, req))
            self.assertTrue("rdonly99" not in p_out, self._diag(p_out, "rdonly99", False))
            for ln in p_out.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue("\x60" not in ln, ln)

    def test_runCli(self) -> None:
        """Verify calibrate-quota CLI output, --json mode, and error handling."""
        cal_cls = quota.SprintQuotaCalibrator
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedSprintCorpus(Path(tmp).resolve() / "projects")
            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers(dest="subcommand")
            cal_cls.configureParser(sub)

            buf = io.StringIO()
            args = parser.parse_args(["calibrate-quota", "-q"])
            with contextlib.redirect_stdout(buf):
                rc = cal_cls.runCli(paths, args, clock_fn=lambda: self.FIXED_NOW)
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertTrue(
                "Output: qs/data/quota_calibration.json" in out,
                self._diag(out, "Output: qs/data/quota_calibration.json"),
            )

            j_buf = io.StringIO()
            j_args = parser.parse_args(["calibrate-quota", "--dry-run", "--json"])
            with contextlib.redirect_stdout(j_buf):
                rc_j = cal_cls.runCli(paths, j_args, clock_fn=lambda: self.FIXED_NOW)
            self.assertEqual(rc_j, 0)
            parsed = json.loads(j_buf.getvalue())
            self.assertEqual(parsed["drain_cap_pct"], 80.0)
            self.assertIn("by_slug_gear", parsed)
            self.assertIn("4-carbon:HIGH", parsed["by_slug_gear"])

            err_buf = io.StringIO()
            bad_args = parser.parse_args(["calibrate-quota", "--cap-pct", "0"])
            with contextlib.redirect_stderr(err_buf):
                self.assertEqual(cal_cls.runCli(paths, bad_args), 1)

    def test_flow_ast_granularity_bounds(self) -> None:
        """Verify snake_case aliases and SprintQuotaCalibrator AST bounds."""
        cal_cls = quota.SprintQuotaCalibrator
        for alias in (
            "calibration_path", "load_tier_config", "norm_model_gear",
            "extract_usage_obs", "correlate_deltas", "estimate_drain",
            "format_table", "configure_parser", "run_cli",
        ):
            self.assertTrue(callable(getattr(cal_cls, alias)), alias)

        src = Path(inspect.getsourcefile(cal_cls) or "").read_text(encoding="utf-8")
        tree = ast.parse(src)
        pub_methods = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 650, node.name
                )
        for node in ast.walk(tree):
            if (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.end_lineno
            ):
                self.assertLessEqual(
                    node.end_lineno - node.lineno + 1, 65, node.name
                )
                if not node.name.startswith("_"):
                    pub_methods += 1
        self.assertLessEqual(pub_methods, 12)


if __name__ == "__main__":
    unittest.main()
