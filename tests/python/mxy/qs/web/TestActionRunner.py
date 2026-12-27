#!/usr/bin/env python3
"""Unit tests for mxy.qs.web.ActionRunner."""

from pathlib import Path
import sys
import tempfile
from typing import List, Optional, Tuple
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
from mxy.core import web as common_web  # noqa: E402  # BorgWebServer, OidcAndMagicLinkAuth, RolePolicyEngine
from mxy.qs import web  # noqa: E402  # ActionRunner, DataService


class TestActionRunner(unittest.TestCase):
    """Verify declarative root /actionz registration, RBAC, and execution."""

    ROOT = {
        "authenticated": True,
        "sub": "operator@example.com",
        "roles": ["root"],
        "read_scopes": ["*"],
        "write_scopes": ["*"],
        "auth_method": "session",
    }
    ROOT_MINIMAL = {
        "authenticated": True,
        "sub": "operator@example.com",
        "roles": ["root"],
        "auth_method": "session",
    }
    PREVIEW_ROOT = {
        "authenticated": True,
        "sub": "operator@example.com",
        "roles": ["root"],
        "auth_method": "preview_token",
    }
    FAMILY = {
        "authenticated": True,
        "sub": "todd@hq.example.com",
        "roles": ["family"],
        "auth_method": "session",
    }
    ANON = {
        "authenticated": False,
        "sub": "anonymous",
        "roles": ["public"],
        "auth_method": "anonymous",
    }

    @classmethod
    def _make_runner(
        cls,
        tmp_dir: str,
        cli_runner: Optional[object] = None,
    ) -> web.ActionRunner:
        """Construct isolated ActionRunner bound to a temporary workspace."""
        root = Path(tmp_dir).resolve() / "projects"
        for sub in ("bin", "data", "docs", "lib", "tests", "web"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        paths = qs.Paths(projectsRoot=root, environ={})
        policy = common_web.RolePolicyEngine()
        policy.bind_user("operator@example.com", ("root",))
        svc = web.DataService(
            paths=paths, policy=policy, clockFn=lambda: 1796505600.0
        )
        auth = common_web.OidcAndMagicLinkAuth(
            secret_key="test_secret_0123456789",
            policy=policy,
            clock_fn=lambda: 1796505600.0,
            allow_anonymous_public=True,
        )
        borg = common_web.BorgWebServer(
            project_name="qs",
            projects_root=paths.projects_root,
            web_root=paths.webDir(),
            blob_store=svc.blob_store,
            auth=auth,
            policy=policy,
            version="0.8.0",
            catalog_key=web.DataService.CATALOG_BLOB_KEY,
            clock_fn=lambda: 1796505600.0,
        )
        runner = web.ActionRunner(
            paths=paths,
            data_service=svc,
            borg=borg,
            cli_runner=cli_runner,  # type: ignore[arg-type]
        )
        runner.registerDefaults()
        return runner

    def test_registerDefaults(self) -> None:
        """Verify 3 root-only actions register and backfill scopes cleanly."""
        self.assertEqual(len(web.ActionRunner.defaultSpecs()), 3)
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._make_runner(tmp)
            self.assertEqual(runner.borg.list_actions(self.ROOT)["count"], 3)
            self.assertEqual(runner.listActions(self.ROOT_MINIMAL)["count"], 3)
            self.assertEqual(runner.listActions(self.PREVIEW_ROOT)["count"], 0)
            self.assertEqual(runner.borg.list_actions(self.FAMILY)["count"], 0)

    def test_execute_rbac(self) -> None:
        """Verify execute rejects unauth, preview, non-root, and bad params."""
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._make_runner(tmp)
            self.assertEqual(runner.execute(self.ANON, "compile_twin")[0], 401)
            self.assertEqual(
                runner.execute(self.FAMILY, "compile_twin")[0], 403
            )
            self.assertEqual(
                runner.execute(self.PREVIEW_ROOT, "compile_twin")[0], 403
            )
            self.assertEqual(
                runner.execute(
                    self.ROOT_MINIMAL,
                    "compile_twin",
                    {"params": {"bad_flag": 1}},
                )[0],
                400,
            )
            self.assertEqual(
                runner.execute(
                    self.ROOT, "compile_twin", {"params": {"tier": "invalid"}}
                )[0],
                400,
            )

    def test_runInProcess(self) -> None:
        """Verify harvest_memories, compile_twin, and refresh_chat_indexes."""
        with tempfile.TemporaryDirectory() as tmp:
            runner = self._make_runner(tmp)
            sum_f = runner.paths.chatAnalysisDir("act_run_1") / "summary.md"
            sum_f.parent.mkdir(parents=True)
            sum_f.write_text(
                "# 2026-12-06\n[RECORDS_JSONL]\n"
                '{"kind":"MEM","scope":"user","category":"notation",'
                '"slug":"m1","summary":"Note.","privacy_tier":"public"}\n'
                "[/RECORDS_JSONL]\n",
                encoding="utf-8",
            )
            st_h, res_h = runner.execute(
                self.ROOT_MINIMAL, "harvest_memories", {"params": {}}
            )
            self.assertEqual(st_h, 200)
            self.assertEqual(res_h["result"]["harvested_count"], 1)

            st_t, res_t = runner.execute(
                self.ROOT, "compile_twin", {"params": {"tier": "public"}}
            )
            self.assertEqual(st_t, 200)
            self.assertGreaterEqual(res_t["result"]["staged_count"], 5)

            st_i, res_i = runner.execute(self.ROOT, "refresh_chat_indexes", {})
            self.assertEqual(st_i, 200)
            self.assertTrue(res_i["ok"])

    def test_execute_cli(self) -> None:
        """Verify execute delegates CLI flags when cli_runner is injected."""
        captured: List[List[str]] = []

        def _fakeCli(
            argv: List[str], _timeout: float
        ) -> Tuple[int, str, str]:
            captured.append(list(argv))
            return 0, "ok-out", ""

        with tempfile.TemporaryDirectory() as tmp:
            runner = self._make_runner(tmp, cli_runner=_fakeCli)
            st, body = runner.execute(
                self.ROOT_MINIMAL,
                "compile_twin",
                {"params": {"harvest": True, "tier": "family"}},
            )
            self.assertEqual(st, 200)
            self.assertTrue(body["ok"])
            self.assertEqual(len(captured), 1)
            for arg in ("story-weaver", "--harvest", "family"):
                self.assertTrue(arg in captured[0], captured[0])


if __name__ == "__main__":
    unittest.main()
