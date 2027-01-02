#!/usr/bin/env python3
"""Unit tests for mxy.qs.cli.QsCli dnd help, shell REPL, aliases, and legacy."""

import contextlib
import importlib
import importlib.machinery
import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import cli  # noqa: E402  # HelpFormatter, QsCli


class TestQsCli(unittest.TestCase):
    """Verify dnd-style top-level help, shell REPL, aliases, and legacy CLI."""

    @staticmethod
    def _makeWorkspace(tmp: str) -> Path:
        """Create isolated projects_root with standard qs subdirectories."""
        root = (Path(tmp).resolve() / "projects").resolve()
        for sub in ("bin", "data", "docs", "lib", "tests"):
            (root / "qs" / sub).mkdir(parents=True, exist_ok=True)
        return root

    @staticmethod
    def _loadBinModule(name: str, script_path: Path) -> object:
        """Import an extensionless or .py CLI script from qs/bin by path."""
        loader = importlib.machinery.SourceFileLoader(name, str(script_path))
        spec = importlib.util.spec_from_loader(name, loader)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_buildParser(self) -> None:
        """Expose strictly the 7 clean noun/verb commands in top-level parser."""
        parser = cli.QsCli.buildParser()
        help_txt = parser.format_help()
        for cmd in ("get", "stream", "daily", "chat", "memory", "quota", "maint"):
            self.assertTrue(cmd in help_txt, f"Missing {cmd!r} in help")
        for legacy in ("import-downloads", "inspect-chat", "debloat", "clean-shims"):
            self.assertFalse(legacy in help_txt, f"Leaked legacy {legacy!r} in help")

    def test_normalizeArgv(self) -> None:
        """Classify clean commands, expand pipe aliases, and route legacy flags."""
        norm = cli.QsCli.normalizeArgv
        self.assertEqual(norm(["stream", "list"]), ("clean", ["stream", "list"]))
        self.assertEqual(norm(["st", "ls"]), ("clean", ["stream", "list"]))
        self.assertEqual(
            norm(["ch", "hw", "--status"]),
            ("clean", ["chat", "hcip-waves", "--status"]),
        )
        self.assertEqual(
            norm(["--projects-root", "/tmp/p", "takeout", "get", "--dry-run"]),
            ("clean", ["--projects-root", "/tmp/p", "get", "takeout", "--dry-run"]),
        )
        self.assertEqual(
            norm(["takeout", "accounts", "--json"]),
            ("clean", ["get", "accounts", "--json"]),
        )
        self.assertEqual(
            norm(["takeout", "request", "-a", "wade@holst.ca", "-s", "A"]),
            ("clean", ["get", "request", "-a", "wade@holst.ca", "-s", "A"]),
        )
        self.assertEqual(
            norm(["gt", "ac", "--json"]),
            ("clean", ["get", "accounts", "--json"]),
        )
        self.assertEqual(
            norm(["gt", "rq", "-a", "metawade@gmail.com", "-s", "gmail"]),
            ("clean", ["get", "request", "-a", "metawade@gmail.com", "-s", "gmail"]),
        )
        self.assertEqual(
            norm(["quota", "--days", "7", "--by-chat"]),
            ("clean", ["quota", "status", "--days", "7", "--by-chat"]),
        )
        self.assertEqual(
            norm(["qt", "--days", "7"]),
            ("clean", ["quota", "status", "--days", "7"]),
        )
        self.assertEqual(
            norm(["memory", "--add", "note"]),
            ("legacy", ["memory", "--add", "note"]),
        )
        self.assertEqual(norm(["memory"]), ("clean", ["memory", "compile"]))
        self.assertEqual(norm(["mm"]), ("clean", ["memory", "compile"]))
        self.assertEqual(norm(["list", "--sources"]), ("legacy", ["list", "--sources"]))

    def test_buildLegacyParser(self) -> None:
        """Preserve legacy parser compatibility for existing unit-test callers."""
        parser = cli.QsCli.buildLegacyParser()
        b_args = parser.parse_args(["bundle", "--mode", "prose", "--no-include-thoughts"])
        self.assertEqual(b_args.mode, "prose")
        self.assertFalse(b_args.include_thoughts)
        l_args = parser.parse_args(["list", "--sources", "--json"])
        self.assertTrue(l_args.sources and l_args.as_json)
        h_args = parser.parse_args(["bash", "stats"])
        self.assertEqual(h_args.subcommand, "bash")

    def test_main_clean(self) -> None:
        """Execute clean 7-command and pipe-alias invocations via QsCli.main."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeWorkspace(tmp)
            root_s = str(root)
            for argv, expected_key in (
                (["--projects-root", root_s, "get", "catalog", "--tier", "A", "--json"], "count"),
                (["--projects-root", root_s, "gt", "ct", "--tier", "A", "--json"], "count"),
                (["--projects-root", root_s, "stream", "list", "--json"], "streams"),
                (["--projects-root", root_s, "st", "ls", "--json"], "streams"),
                (["--projects-root", root_s, "daily", "--json"], "max_tier"),
                (["--projects-root", root_s, "dl", "al", "--json"], "max_tier"),
                (["--projects-root", root_s, "quota", "status", "--days", "7", "--json"], "window_hours"),
                (["--projects-root", root_s, "maint", "audit-privacy", "--json"], "events_scanned"),
                (["--projects-root", root_s, "mt", "ap", "--json"], "events_scanned"),
            ):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = cli.QsCli.main(argv)
                self.assertEqual(rc, 0, argv)
                self.assertIn(expected_key, json.loads(buf.getvalue()), argv)

    def test_main_takeout(self) -> None:
        """Execute takeout accounts/request and gt ac/rq aliases end-to-end."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            root = self._makeWorkspace(tmp)
            root_s = str(root)
            chrome_dir = (base / "Chrome").resolve()
            (chrome_dir / "Default").mkdir(parents=True, exist_ok=True)
            (chrome_dir / "Local State").write_text(
                json.dumps(
                    {
                        "profile": {
                            "info_cache": {
                                "Default": {
                                    "name": "Personal",
                                    "user_name": "metawade@gmail.com",
                                }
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
                            {"email": "wade@holst.ca"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            cfg_path = (base / "accounts.json").resolve()
            cfg_path.write_text("{}", encoding="utf-8")

            for prefix in (["takeout", "accounts"], ["gt", "ac"]):
                buf_a = io.StringIO()
                rc_a = cli.QsCli.main(
                    [
                        "--projects-root",
                        root_s,
                        *prefix,
                        "--chrome-dir",
                        str(chrome_dir),
                        "--config",
                        str(cfg_path),
                        "--json",
                    ],
                    out_stream=buf_a,
                )
                self.assertEqual(rc_a, 0, prefix)
                self.assertEqual(json.loads(buf_a.getvalue())["count"], 2)

            for prefix in (["takeout", "request"], ["gt", "rq"]):
                buf_r = io.StringIO()
                rc_r = cli.QsCli.main(
                    [
                        "--projects-root",
                        root_s,
                        *prefix,
                        "--account",
                        "wade@holst.ca",
                        "--services",
                        "gmail,contacts",
                        "--chrome-dir",
                        str(chrome_dir),
                        "--config",
                        str(cfg_path),
                        "--json",
                    ],
                    out_stream=buf_r,
                )
                self.assertEqual(rc_r, 0, prefix)
                parsed_r = json.loads(buf_r.getvalue())
                self.assertEqual(parsed_r["authuser_slot"], 1)
                self.assertEqual(
                    parsed_r["takeout_url"], "https://takeout.google.com/u/1/"
                )

            help_buf = io.StringIO()
            rc_h = cli.QsCli.main(["takeout", "--help"], out_stream=help_buf)
            self.assertEqual(rc_h, 0)
            self.assertTrue("accounts|ac" in help_buf.getvalue())

    def test_main_legacy(self) -> None:
        """Execute deprecated flat commands and 'takeout get' alias cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeWorkspace(tmp)
            root_s = str(root)
            dl_dir = Path(tmp).resolve() / "Downloads"
            dl_dir.mkdir(parents=True, exist_ok=True)
            tgz = dl_dir / "takeout-20261219T140000Z-001.tgz"
            data = b'{"title":"Alias"}'
            with tarfile.open(tgz, mode="w:gz") as tf:
                ti = tarfile.TarInfo("Takeout/Keep/Note.json")
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))

            buf_tk = io.StringIO()
            with contextlib.redirect_stdout(buf_tk):
                rc_tk = cli.QsCli.main(
                    [
                        "--projects-root",
                        root_s,
                        "takeout",
                        "get",
                        "--account",
                        "operator@example.com",
                        "--downloads-dir",
                        str(dl_dir),
                        "--no-ingest",
                        "--json",
                    ]
                )
            self.assertEqual(rc_tk, 0)
            self.assertEqual(json.loads(buf_tk.getvalue())["archive_groups_found"], 1)

            buf_mem = io.StringIO()
            with contextlib.redirect_stdout(buf_mem):
                rc_mem = cli.QsCli.main(
                    [
                        "--projects-root",
                        root_s,
                        "memory",
                        "--add",
                        "Legacy memory flag check",
                        "--slug",
                        "leg_mem",
                    ]
                )
            self.assertEqual(rc_mem, 0)
            self.assertTrue("memories.jsonl" in buf_mem.getvalue())

            buf_mig = io.StringIO()
            with contextlib.redirect_stdout(buf_mig):
                rc_mig = cli.QsCli.main(
                    ["--projects-root", root_s, "migrate-paths", "--dry-run", "--json"]
                )
            self.assertEqual(rc_mig, 0)
            self.assertTrue(json.loads(buf_mig.getvalue())["dry_run"])

    def test_main_help(self) -> None:
        """Render canonical dnd help on [], --help, -h, helpsh, and categories."""
        exe = "/opt/metaxy/qs/bin/mqs"
        expected = cli.HelpFormatter.renderHelpsh(exec_path=exe)
        for argv in ([], ["--help"], ["-h"], ["helpsh"], ["help"]):
            buf = io.StringIO()
            rc = cli.QsCli.main(argv, exec_path=exe, out_stream=buf)
            self.assertEqual(rc, 0, argv)
            self.assertEqual(buf.getvalue(), expected, argv)

        cat_buf = io.StringIO()
        rc_cat = cli.QsCli.main(["ch", "--help"], exec_path=exe, out_stream=cat_buf)
        self.assertEqual(rc_cat, 0)
        self.assertEqual(cat_buf.getvalue(), cli.HelpFormatter.renderCatHelp("chat"))

    def test_main_shell(self) -> None:
        """Run interactive shell|sh REPL and one-shot shell pass-through."""
        with tempfile.TemporaryDirectory() as tmp:
            root = self._makeWorkspace(tmp)
            root_s = str(root)

            one_buf = io.StringIO()
            rc_one = cli.QsCli.main(
                ["--projects-root", root_s, "sh", "gt", "ct", "--tier", "A", "--json"],
                out_stream=one_buf,
            )
            self.assertEqual(rc_one, 0)
            self.assertEqual(json.loads(one_buf.getvalue())["count"], 7)

            script = io.StringIO("# repl test\n?\nhelp mt\nsh\nst ls --json\nquit\n")
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            rc_repl = cli.QsCli.main(
                ["--projects-root", root_s, "shell"],
                exec_path="/opt/metaxy/qs/bin/mqs",
                in_stream=script,
                out_stream=out_buf,
                err_stream=err_buf,
            )
            self.assertEqual(rc_repl, 0)
            out_txt = out_buf.getvalue()
            self.assertTrue("The CLI for Metaxy Quantified Self & Digital Twin." in out_txt)
            self.assertTrue("maint|mt" in out_txt)
            self.assertTrue('"streams"' in out_txt)
            self.assertTrue("Already inside the mqs interactive shell." in err_buf.getvalue())

    def test_flow_entrypoints(self) -> None:
        """Verify qs/bin/mqs and qs/bin/qs.py emit their resolved exe paths."""
        mqs_path = (PROJECT_ROOT / "bin" / "mqs").resolve()
        qs_path = (PROJECT_ROOT / "bin" / "qs.py").resolve()
        mqs_mod = self._loadBinModule("_test_bin_mqs", mqs_path)
        qs_mod = self._loadBinModule("_test_bin_qs", qs_path)

        for mod, resolved in ((mqs_mod, mqs_path), (qs_mod, qs_path)):
            for flag in ("--help", "-h", "helpsh"):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = mod.main([flag])  # type: ignore[attr-defined]
                self.assertEqual(rc, 0)
                first_line = buf.getvalue().splitlines()[0]
                self.assertEqual(
                    first_line,
                    f"{resolved} The CLI for Metaxy Quantified Self & Digital Twin.",
                )

    def test_flow_parity(self) -> None:
        """Verify qs/bin/mqs and qs/bin/qs.py expose identical QsCli routing."""
        mqs_mod = self._loadBinModule(
            "_test_parity_mqs", (PROJECT_ROOT / "bin" / "mqs").resolve()
        )
        qs_mod = self._loadBinModule(
            "_test_parity_qs", (PROJECT_ROOT / "bin" / "qs.py").resolve()
        )
        for mod in (mqs_mod, qs_mod):
            self.assertTrue(callable(getattr(mod, "build_parser", None)))
            self.assertTrue(callable(getattr(mod, "buildParser", None)))
            self.assertTrue(callable(getattr(mod, "main", None)))
            self.assertEqual(
                mod.buildParser().format_help(),  # type: ignore[attr-defined]
                cli.QsCli.buildParser().format_help(),
            )

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            root = self._makeWorkspace(tmp)
            root_s = str(root)
            chrome_dir = (base / "Chrome").resolve()
            (chrome_dir / "Default").mkdir(parents=True, exist_ok=True)
            (chrome_dir / "Local State").write_text(
                json.dumps(
                    {
                        "profile": {
                            "info_cache": {
                                "Default": {
                                    "name": "Personal",
                                    "user_name": "metawade@gmail.com",
                                }
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            (chrome_dir / "Default" / "Preferences").write_text(
                json.dumps({"account_info": [{"email": "metawade@gmail.com"}]}),
                encoding="utf-8",
            )
            cfg_p = (base / "accounts.json").resolve()
            cfg_p.write_text("{}", encoding="utf-8")

            cases = (
                [
                    "--projects-root", root_s, "takeout", "accounts",
                    "--chrome-dir", str(chrome_dir), "--config", str(cfg_p), "--json",
                ],
                [
                    "--projects-root", root_s, "takeout", "request",
                    "--account", "metawade@gmail.com", "--services", "gmail",
                    "--chrome-dir", str(chrome_dir), "--config", str(cfg_p), "--json",
                ],
                ["takeout", "accounts", "--help"],
                ["chat", "hcip-waves", "--help"],
                ["--projects-root", root_s, "migrate-paths", "--dry-run", "--json"],
                ["--projects-root", root_s, "get", "catalog", "--tier", "A", "--json"],
            )
            for argv in cases:
                out_m, out_q = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out_m):
                    rc_m = mqs_mod.main(argv)  # type: ignore[attr-defined]
                with contextlib.redirect_stdout(out_q):
                    rc_q = qs_mod.main(argv)  # type: ignore[attr-defined]
                self.assertEqual(rc_m, 0, argv)
                self.assertEqual(rc_q, 0, argv)
                self.assertEqual(out_m.getvalue(), out_q.getvalue(), argv)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps QsCli cleanly."""
        importlib.import_module("mxy.qs.cli.QsCli")
        self.assertTrue(isinstance(cli.QsCli, type))


if __name__ == "__main__":
    unittest.main()
