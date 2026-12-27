#!/usr/bin/env python3
"""Unit tests for mxy.qs.takeout.gemini.catalog.ProvenanceReporter."""

import ast
import contextlib
import datetime
import importlib.util
import inspect
import io
import json
from pathlib import Path
import sys
import tempfile
from typing import Any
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
from mxy.qs.takeout.gemini import catalog, model, quota, store  # noqa: E402


class TestProvenanceReporter(unittest.TestCase):
    """Verify 3-source T/H/L overlap tallies, turn-delta checks, and CLI flags."""

    FIXED_NOW = datetime.datetime(
        2026, 12, 15, 18, 0, 0, tzinfo=datetime.timezone.utc
    ).timestamp()

    @staticmethod
    def _diag(buf: str, needle: str, want: bool = True) -> str:
        """Format a bounded 120-char head diagnostic message for assertTrue."""
        verb = "Missing" if want else "Unexpected"
        return f"{verb} {needle!r} in {len(buf)}B (head={buf[ : 120]!r})"

    @classmethod
    def _makeTurn(
        cls,
        cid: str,
        idx: int,
        src: str,
        ep: float,
        ymd: str,
        snaps: tuple[str, ...] = (),
    ) -> Any:
        """Construct a deterministic Turn for provenance matrix fixtures."""
        return model.Turn(
            chat_id=cid,
            timestamp_iso=f"{ymd}T12:00:00Z",
            timestamp_utc=f"{ymd}T12:00:00Z",
            timestamp_epoch=ep + idx * 30.0,
            date_ymd=ymd,
            prompt=model.Prompt(f"[MED]\nPrompt {cid} turn {idx}"),
            response=model.Response(f"Reply {cid} turn {idx}."),
            turn_index=idx,
            snapshot_ids=list(snaps),
            capture_source=src,
            prompt_tokens=200,
            response_tokens=80,
            total_tokens=280,
        )

    @classmethod
    def _seedMultiComboCatalog(cls, root: Path) -> Any:
        """Seed T-only, H-only, L-only, T+H, T+H+L (mismatch), and old T+L chats."""
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, environ={})
        istore = store.IntermediaryStore(paths, "wade")
        mstore = store.ChatMirrorStore(paths=paths, account="wade")
        recent_ep = cls.FIXED_NOW - 3600.0
        old_ep = cls.FIXED_NOW - 40.0 * 86400.0

        # 1. T-only (recent, 2 turns)
        istore.upsertChats([
            model.Chat(
                "tonly111aaaa0001", account="wade", title="qs: Takeout Only", turns=[
                cls._makeTurn("tonly111aaaa0001", 1, "google_takeout", recent_ep, "2026-12-15", ("20261215",)),
                cls._makeTurn("tonly111aaaa0001", 2, "google_takeout", recent_ep, "2026-12-15", ("20261215",)),
                ]
            )
        ], snapshot_id="20261215")

        # 2. H-only (recent, 1 turn)
        mstore.archiveChat(
            { "chat_id": "honly222bbbb0002", "account": "wade", "title": "qs: Harvest Only",
            "capture_source": "gemx_harvest", "turns": [{ "turn_index": 1,
            "timestamp_epoch": recent_ep + 100.0, "timestamp_utc": "2026-12-15T12:10:00Z",
            "date_ymd": "2026-12-15", "prompt_markdown": "[MED]\nHarvest turn 1",
            "response_markdown": "Harvest response 1.", }], }, sync_intermediary=False
        )

        # 3. L-only (recent, 1 turn)
        mstore.archiveTurn(
            {
                "chat_id": "lonly333cccc0003",
                "account": "wade",
                "title": "qs: Live Only",
                "turn_index": 1,
                "timestamp_epoch": recent_ep + 200.0,
                "timestamp_utc": "2026-12-15T12:20:00Z",
                "date_ymd": "2026-12-15",
                "prompt_markdown": "[MED]\nLive turn 1",
                "response_markdown": "Live response 1.",
            },
            sync_intermediary=False,
        )

        # 4. T+H+L with turn-delta mismatch (T=2, L=1, H=1 -> M=2)
        istore.upsertChats([
            model.Chat(
                "thl44444dddd0004",
                account="wade",
                title="qs: Three Source Delta",
                turns=[
                    cls._makeTurn("thl44444dddd0004", 1, "google_takeout", recent_ep + 300.0, "2026-12-15", ("20261215",)),
                    cls._makeTurn("thl44444dddd0004", 2, "google_takeout", recent_ep + 300.0, "2026-12-15", ("20261215",)),
                ],
            )
        ], snapshot_id="20261215")
        mstore.archiveTurn({
            "chat_id": "thl44444dddd0004",
            "turn_index": 1,
            "timestamp_epoch": recent_ep + 330.0,
            "timestamp_utc": "2026-12-15T12:30:00Z",
            "date_ymd": "2026-12-15",
            "prompt_markdown": "[MED]\nPrompt thl44444dddd0004 turn 1",
            "response_markdown": "Reply thl44444dddd0004 turn 1.",
        })
        mstore.archiveChat({
            "chat_id": "thl44444dddd0004",
            "capture_source": "gemx_harvest",
            "turns": [{
                "turn_index": 1,
                "timestamp_epoch": recent_ep + 330.0,
                "timestamp_utc": "2026-12-15T12:30:00Z",
                "date_ymd": "2026-12-15",
                "prompt_markdown": "[MED]\nPrompt thl44444dddd0004 turn 1",
                "response_markdown": "Reply thl44444dddd0004 turn 1.",
            }],
        })

        # 5. Old T+L chat outside 14-day window (40 days ago, equal T=1, L=1)
        istore.upsertChats([
            model.Chat(
                "oldtl555eeee0005",
                account="wade",
                title="qs: Old Matched T+L",
                turns=[
                    cls._makeTurn("oldtl555eeee0005", 1, "google_takeout", old_ep, "2026-11-05", ("20261105",)),
                ],
            )
        ], snapshot_id="20261105")
        mstore.archiveTurn({
            "chat_id": "oldtl555eeee0005",
            "turn_index": 1,
            "timestamp_epoch": old_ep + 30.0,
            "timestamp_utc": "2026-11-05T12:00:00Z",
            "date_ymd": "2026-11-05",
            "prompt_markdown": "[MED]\nPrompt oldtl555eeee0005 turn 1",
            "response_markdown": "Reply oldtl555eeee0005 turn 1.",
        })
        return paths

    def test_comboLabel(self) -> None:
        """Verify 3-source normalization and all 7 overlap labels."""
        pr = catalog.ProvenanceReporter
        self.assertEqual(pr.normSource("takeout"), "google_takeout")
        self.assertEqual(pr.normSource("harvest"), "gemx_harvest")
        self.assertEqual(pr.normSource("gemx_live"), "gemx_live")
        self.assertIsNone(pr.normSource("unknown"))
        self.assertEqual(pr.comboLabel(2, 0, 0), "T-only")
        self.assertEqual(pr.comboLabel(0, 3, 0), "H-only")
        self.assertEqual(pr.comboLabel(0, 0, 1), "L-only")
        self.assertEqual(pr.comboLabel(1, 1, 0), "T+H")
        self.assertEqual(pr.comboLabel(1, 0, 1), "T+L")
        self.assertEqual(pr.comboLabel(0, 2, 2), "H+L")
        self.assertEqual(pr.comboLabel(2, 1, 1), "T+H+L")
        self.assertEqual(pr.comboLabel(0, 0, 0), "none")

    def test_analyzeCatalog(self) -> None:
        """Verify full-catalog vs 14-day rolling-window provenance matrices."""
        pr = catalog.ProvenanceReporter
        with tempfile.TemporaryDirectory() as tmp:
            paths = self._seedMultiComboCatalog(Path(tmp).resolve() / "projects")
            full = pr.analyzeCatalog(paths, now_epoch=self.FIXED_NOW)
            self.assertEqual(full["total_matched"], 5)
            s_full = full["summary"]
            self.assertEqual(s_full["t_only"], 1)
            self.assertEqual(s_full["h_only"], 1)
            self.assertEqual(s_full["l_only"], 1)
            self.assertEqual(s_full["t_and_l"], 1)
            self.assertEqual(s_full["t_h_l"], 1)
            self.assertEqual(s_full["turn_delta_mismatches"], 1)

            by_id = {r["chat_id"]: r for r in full["chats"]}
            thl = by_id["thl44444dddd0004"]
            self.assertEqual(
                (thl["takeout_turns"], thl["harvest_turns"], thl["live_turns"], thl["merged_turns"]),
                (2, 1, 1, 2),
            )
            self.assertTrue(thl["has_turn_delta"])
            self.assertFalse(by_id["oldtl555eeee0005"]["has_turn_delta"])

            bounds = quota.QuotaReporter.timeBounds(days=14.0, now_epoch=self.FIXED_NOW)
            win = pr.analyzeWindow(paths, bounds=bounds)
            self.assertEqual(win["total_matched"], 4)
            self.assertNotIn("oldtl555eeee0005", {r["chat_id"] for r in win["chats"]})

            rendered = pr.formatReport(full)
            for req in (
                "QS 3-Source Provenance",
                "T-only=1",
                "H-only=1",
                "L-only=1",
                "T+L=1",
                "T+H+L=1",
                "turn-delta mismatches=1",
                "thl44444",
            ):
                self.assertTrue(req in rendered, self._diag(rendered, req))
            for ln in rendered.splitlines():
                self.assertLessEqual(len(ln), 80, ln)
                self.assertTrue("\x60" not in ln and "\x24" not in ln and "\u2014" not in ln, ln)

    def test_flow_cli_listAndQuotaSources(self) -> None:
        """Verify qs_takeout.py list --sources and quota --sources --days 14."""
        cli_path = PROJECT_ROOT / "bin" / "qs_takeout.py"
        spec = importlib.util.spec_from_file_location("qs_takeout_prov_cli", cli_path)
        assert spec is not None and spec.loader is not None
        cli_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli_mod)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "projects"
            paths = self._seedMultiComboCatalog(root)
            # Seed 25 extra live chats so total > 25 to prove list --sources defaults to full catalog
            mstore = store.ChatMirrorStore(paths=paths, account="wade")
            for idx in range(26):
                cid = f"bulkchat0000{idx :04d}"
                mstore.archiveTurn({
                    "chat_id": cid,
                    "account": "wade",
                    "title": f"Bulk Live {idx}",
                    "turn_index": 1,
                    "timestamp_epoch": self.FIXED_NOW - 600.0 - idx,
                    "timestamp_utc": "2026-12-15T16:00:00Z",
                    "date_ymd": "2026-12-15",
                    "prompt_markdown": "Hi",
                    "response_markdown": "Ok",
                }, sync_intermediary=False)

            buf_list = io.StringIO()
            with contextlib.redirect_stdout(buf_list):
                rc_l = cli_mod.main(["--projects-root", str(root), "list", "--sources", "--json"])
            self.assertEqual(rc_l, 0)
            res_l = json.loads(buf_list.getvalue())
            self.assertEqual(res_l["total_matched"], 31)
            self.assertEqual(res_l["shown_count"], 31)

            buf_lim = io.StringIO()
            with contextlib.redirect_stdout(buf_lim):
                rc_n = cli_mod.main(["--projects-root", str(root), "list", "--sources", "-n", "5", "--json"])
            self.assertEqual(rc_n, 0)
            self.assertEqual(json.loads(buf_lim.getvalue())["shown_count"], 5)

            p_qt = cli_mod.build_parser()
            q_args = p_qt.parse_args(["quota", "--sources", "--days", "14"])
            buf_q = io.StringIO()
            with contextlib.redirect_stdout(buf_q):
                rc_q = quota.QuotaReporter.runCli(paths, q_args, clock_fn=lambda: self.FIXED_NOW)
            self.assertEqual(rc_q, 0)
            q_txt = buf_q.getvalue()
            self.assertTrue("30 chats" in q_txt, self._diag(q_txt, "30 chats"))

    def test_flow_aliasesAndAstBounds(self) -> None:
        """Verify ProvenanceReporter aliases, Option 1B name, and AST caps."""
        pr = catalog.ProvenanceReporter
        self.assertLessEqual(len(pr.__name__), 20)
        for alias in (
            "norm_source", "combo_label", "inspect_group", "summarize_rows",
            "analyze_catalog", "analyze_window", "format_report", "run_quota_cli",
        ):
            self.assertTrue(callable(getattr(pr, alias)), alias)
        src = Path(inspect.getsourcefile(pr) or "").read_text(encoding="utf-8")
        tree = ast.parse(src)
        pub_methods = 0
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 650, node.name)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.end_lineno:
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 65, node.name)
                if not node.name.startswith("_"):
                    pub_methods += 1
        self.assertLessEqual(pub_methods, 12)


if __name__ == "__main__":
    unittest.main()
