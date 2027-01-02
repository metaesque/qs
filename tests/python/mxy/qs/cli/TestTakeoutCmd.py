#!/usr/bin/env python3
"""Offline unit tests for mxy.qs.cli.TakeoutCmd."""

import argparse
import contextlib
import importlib
import io
import json
from pathlib import Path
import sys
import tempfile
from typing import Any, List, Tuple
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
from mxy.qs import cli, takeout  # noqa: E402  # QsCli, TakeoutCmd, ChromeAccountResolver, TakeoutRequestPlanner


class TestTakeoutCmd(unittest.TestCase):
    """Verify TakeoutCmd accounts, request, flags, and QsCli integration."""

    @staticmethod
    def _seedChrome(base: Path) -> Tuple[qs.Paths, Path, Path]:
        """Create isolated projects_root, Chrome User Data, and accounts.json."""
        ws_root = (base / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (ws_root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        chrome_dir = (base / "Chrome").resolve()
        (chrome_dir / "Default").mkdir(parents=True, exist_ok=True)
        (chrome_dir / "Profile 2").mkdir(parents=True, exist_ok=True)
        (chrome_dir / "Local State").write_text(
            json.dumps(
                {
                    "profile": {
                        "info_cache": {
                            "Default": {
                                "name": "Personal",
                                "user_name": "metawade@gmail.com",
                            },
                            "Profile 2": {
                                "name": "Holst",
                                "user_name": "wade@holst.ca",
                            },
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        (chrome_dir / "Default" / "Preferences").write_text(
            json.dumps(
                {
                    "account_info": [
                        {"email": "metawade@gmail.com"},
                        {"email": "iltlwp@gmail.com"},
                    ]
                }
            ),
            encoding="utf-8",
        )
        cfg_path = (base / "accounts.json").resolve()
        cfg_path.write_text(
            json.dumps(
                {
                    "accounts": {
                        "iltlwp@gmail.com": {
                            "profile_directory": "Default",
                            "authuser_slot": 1,
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        paths = qs.Paths(projectsRoot=ws_root, environ={})
        return paths, chrome_dir, cfg_path

    def test_matchesCleanArgv(self) -> None:
        """Detect normalized get accounts/request tokens after global flags."""
        cmd_cls = cli.TakeoutCmd
        self.assertTrue(cmd_cls.matchesCleanArgv(["get", "accounts"]))
        self.assertTrue(
            cmd_cls.matchesCleanArgv(
                ["--projects-root", "/tmp/p", "get", "request", "-a", "x@y.z"]
            )
        )
        self.assertFalse(cmd_cls.matchesCleanArgv(["get", "takeout"]))
        self.assertFalse(cmd_cls.matchesCleanArgv(["get", "catalog"]))
        self.assertTrue(cmd_cls.isHelpOnly(["takeout"]))
        self.assertTrue(cmd_cls.isHelpOnly(["takeout", "--help"]))
        self.assertFalse(cmd_cls.isHelpOnly(["takeout", "accounts"]))

    def test_renderHelp(self) -> None:
        """Render col-28 takeout help within 80 columns and zero backticks."""
        out = cli.TakeoutCmd.renderHelp()
        self.assertTrue("accounts|ac" in out, out[:120])
        self.assertTrue("request|rq" in out, out[:120])
        self.assertFalse("`" in out)
        for ln in out.splitlines():
            self.assertLessEqual(len(ln), 80, ln)

    def test_runAccounts_table(self) -> None:
        """Render <=80-column TextTable for discovered Chrome /u/N accounts."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, chrome_dir, cfg_path = self._seedChrome(Path(tmp).resolve())
            parser = cli.TakeoutCmd.buildCleanParser(
                argparse.ArgumentParser(prog="qs")
            )
            ns = parser.parse_args(
                [
                    "get",
                    "accounts",
                    "--chrome-dir",
                    str(chrome_dir),
                    "--config",
                    str(cfg_path),
                ]
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.TakeoutCmd.runCli(paths, ns)
            self.assertEqual(rc, 0)
            txt = buf.getvalue()
            self.assertTrue("metawade@gmail.com" in txt, txt[:120])
            self.assertTrue("iltlwp@gmail.com" in txt, txt[:120])
            self.assertTrue("/u/1" in txt, txt[:120])

    def test_runAccounts_json(self) -> None:
        """Emit structured JSON account inventory when --json is passed."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, chrome_dir, cfg_path = self._seedChrome(Path(tmp).resolve())
            parser = cli.TakeoutCmd.buildCleanParser(
                argparse.ArgumentParser(prog="qs")
            )
            ns = parser.parse_args(
                [
                    "get",
                    "accounts",
                    "--chrome-dir",
                    str(chrome_dir),
                    "--config",
                    str(cfg_path),
                    "--json",
                ]
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.TakeoutCmd.runCli(paths, ns)
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["count"], 3)
            emails = [r["email"] for r in payload["accounts"]]
            self.assertIn("wade@holst.ca", emails)

    def test_runRequest_plan(self) -> None:
        """Validate services and emit JSON Takeout plan without opening Chrome."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, chrome_dir, cfg_path = self._seedChrome(Path(tmp).resolve())
            parser = cli.TakeoutCmd.buildCleanParser(
                argparse.ArgumentParser(prog="qs")
            )
            ns = parser.parse_args(
                [
                    "get",
                    "request",
                    "--account",
                    "iltlwp@gmail.com",
                    "--services",
                    "gmail,contacts",
                    "--format",
                    "tgz",
                    "--max-size-gb",
                    "50",
                    "--chrome-dir",
                    str(chrome_dir),
                    "--config",
                    str(cfg_path),
                    "--json",
                ]
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.TakeoutCmd.runCli(paths, ns)
            self.assertEqual(rc, 0)
            res = json.loads(buf.getvalue())
            self.assertEqual(res["profile_directory"], "Default")
            self.assertEqual(res["authuser_slot"], 1)
            self.assertEqual(
                res["takeout_url"], "https://takeout.google.com/u/1/"
            )
            self.assertEqual(res["data_ids"], ["gmail", "contacts"])
            self.assertIsNone(res["launch"])

    def test_runRequest_open(self) -> None:
        """Pass --open through to injected planner popen_fn offline."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, chrome_dir, cfg_path = self._seedChrome(Path(tmp).resolve())
            launched: List[List[str]] = []

            class _Proc:
                pid = 777

            resolver = takeout.ChromeAccountResolver(
                paths=paths,
                chrome_dir=chrome_dir,
                config_path=cfg_path,
                environ={},
            )
            planner = takeout.TakeoutRequestPlanner(
                resolver=resolver,
                paths=paths,
                popen_fn=lambda cmd, **_k: (launched.append(list(cmd)), _Proc())[1],
                environ={"WMC_CHROME_BIN": "/opt/chrome/chrome"},
            )
            parser = cli.TakeoutCmd.buildCleanParser(
                argparse.ArgumentParser(prog="qs")
            )
            ns = parser.parse_args(
                [
                    "get",
                    "request",
                    "--account",
                    "wade@holst.ca",
                    "--services",
                    "A",
                    "--open",
                ]
            )
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.TakeoutCmd.runRequest(paths, ns, planner=planner)
            self.assertEqual(rc, 0)
            self.assertEqual(len(launched), 1)
            self.assertIn("--profile-directory=Profile 2", launched[0])
            self.assertIn("https://takeout.google.com/u/0/", launched[0])

    def test_runRequest_filters(self) -> None:
        """Filter plain-text output when --js or --bookmarklet is passed."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, chrome_dir, cfg_path = self._seedChrome(Path(tmp).resolve())
            parser = cli.TakeoutCmd.buildCleanParser(
                argparse.ArgumentParser(prog="qs")
            )
            ns_bm = parser.parse_args(
                [
                    "get",
                    "request",
                    "--account",
                    "metawade@gmail.com",
                    "--services",
                    "gmail",
                    "--bookmarklet",
                    "--chrome-dir",
                    str(chrome_dir),
                    "--config",
                    str(cfg_path),
                ]
            )
            buf_bm = io.StringIO()
            with contextlib.redirect_stdout(buf_bm):
                cli.TakeoutCmd.runCli(paths, ns_bm)
            txt_bm = buf_bm.getvalue()
            self.assertTrue("One-Click Bookmarklet URL:" in txt_bm, txt_bm[:120])
            self.assertFalse("DevTools Console Snippet" in txt_bm)

    def test_flow_qscli_routing(self) -> None:
        """Route mqs takeout accounts and mqs takeout request via QsCli.main."""
        with tempfile.TemporaryDirectory() as tmp:
            paths, chrome_dir, cfg_path = self._seedChrome(Path(tmp).resolve())
            root_s = str(paths.projects_root)
            out_acc = io.StringIO()
            rc_acc = cli.QsCli.main(
                [
                    "--projects-root",
                    root_s,
                    "takeout",
                    "accounts",
                    "--chrome-dir",
                    str(chrome_dir),
                    "--config",
                    str(cfg_path),
                    "--json",
                ],
                out_stream=out_acc,
            )
            self.assertEqual(rc_acc, 0)
            self.assertEqual(json.loads(out_acc.getvalue())["count"], 3)

            err_bad = io.StringIO()
            rc_bad = cli.QsCli.main(
                [
                    "--projects-root",
                    root_s,
                    "takeout",
                    "request",
                    "--account",
                    "metawade@gmail.com",
                    "--services",
                    "unknown_svc_xyz",
                    "--chrome-dir",
                    str(chrome_dir),
                ],
                err_stream=err_bad,
            )
            self.assertEqual(rc_bad, 1)
            self.assertTrue("Unknown Takeout service" in err_bad.getvalue())

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps TakeoutCmd cleanly."""
        importlib.import_module("mxy.qs.cli.TakeoutCmd")
        self.assertTrue(isinstance(cli.TakeoutCmd, type))


if __name__ == "__main__":
    unittest.main()
