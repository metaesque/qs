#!/usr/bin/env python3
"""Unit tests for mxy.qs.cli.ShellRepl."""

import importlib
import io
from pathlib import Path
import sys
from typing import List, Sequence
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[5]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import cli  # noqa: E402  # ShellRepl


class _TtyInput:
    """In-memory TTY input stream supporting scripted KeyboardInterrupts."""

    def __init__(self, items: Sequence[object]) -> None:
        """Bind scripted line strings or exception instances."""
        self._items = list(items)

    @staticmethod
    def isatty() -> bool:
        """Report interactive TTY status for prompt emission tests."""
        return True

    def readline(self) -> str:
        """Pop next scripted line or raise scripted exception."""
        if not self._items:
            return ""
        nxt = self._items.pop(0)
        if isinstance(nxt, BaseException):
            raise nxt
        return str(nxt)


class TestShellRepl(unittest.TestCase):
    """Verify ShellRepl shlex parsing, help routing, errors, and TTY loop."""

    def test_parseLine(self) -> None:
        """Tokenize quoted commands and skip blank or comment lines."""
        self.assertIsNone(cli.ShellRepl.parseLine(""))
        self.assertIsNone(cli.ShellRepl.parseLine("   # comment line"))
        self.assertEqual(
            cli.ShellRepl.parseLine('chat rename c1 "hcip: Busway"'),
            ["chat", "rename", "c1", "hcip: Busway"],
        )
        with self.assertRaises(ValueError):
            cli.ShellRepl.parseLine('chat search "unterminated')

    def test_executeLine_commands(self) -> None:
        """Dispatch commands, skip comments, and terminate on exit or quit."""
        calls: List[List[str]] = []
        repl = cli.ShellRepl(executor=lambda argv: (calls.append(list(argv)) or 0))
        self.assertEqual(repl.executeLine("   # ignored"), (True, 0))
        self.assertEqual(repl.executeLine("ch ls --json"), (True, 0))
        self.assertEqual(calls, [["ch", "ls", "--json"]])
        self.assertEqual(repl.executeLine("exit"), (False, 0))
        self.assertEqual(repl.executeLine("QUIT"), (False, 0))

    def test_executeLine_help(self) -> None:
        """Map ? and help to helpsh or category --help tokens."""
        calls: List[List[str]] = []
        repl = cli.ShellRepl(executor=lambda argv: (calls.append(list(argv)) or 0))
        self.assertEqual(repl.executeLine("?"), (True, 0))
        self.assertEqual(repl.executeLine("help"), (True, 0))
        self.assertEqual(repl.executeLine("help chat"), (True, 0))
        self.assertEqual(repl.executeLine("? ch hw"), (True, 0))
        self.assertEqual(
            calls,
            [
                ["helpsh"],
                ["helpsh"],
                ["chat", "--help"],
                ["ch", "hw", "--help"],
            ],
        )

    def test_executeLine_errors(self) -> None:
        """Reject nested shell/sh, catch shlex errors, and contain SystemExit."""
        err = io.StringIO()

        def _exec(argv: Sequence[str]) -> int:
            if argv and argv[0] == "boom":
                raise SystemExit(2)
            return 0

        repl = cli.ShellRepl(executor=_exec, err_stream=err)
        self.assertEqual(repl.executeLine("shell"), (True, 2))
        self.assertEqual(repl.executeLine("sh"), (True, 2))
        self.assertEqual(repl.executeLine('chat "unclosed'), (True, 2))
        self.assertEqual(repl.executeLine("boom"), (True, 2))
        err_txt = err.getvalue()
        self.assertTrue("Already inside the mqs interactive shell." in err_txt)
        self.assertTrue("Syntax error:" in err_txt)

    def test_run_interactive(self) -> None:
        """Execute initial_args one-shot or loop non-TTY lines until EOF."""
        calls: List[List[str]] = []
        in_buf = io.StringIO("# header\nstream list\nchat hcip-waves --status\nquit\nafter\n")
        out_buf = io.StringIO()
        repl = cli.ShellRepl(
            executor=lambda argv: (calls.append(list(argv)) or 0),
            in_stream=in_buf,
            out_stream=out_buf,
        )
        self.assertEqual(repl.run(["get", "catalog"]), 0)
        self.assertEqual(calls, [["get", "catalog"]])
        calls.clear()
        self.assertEqual(repl.run(), 0)
        self.assertEqual(
            calls,
            [["stream", "list"], ["chat", "hcip-waves", "--status"]],
        )
        self.assertEqual(out_buf.getvalue(), "")

    def test_run_interrupt(self) -> None:
        """Recover cleanly from KeyboardInterrupt and print mqs> on TTY."""
        calls: List[List[str]] = []
        tty_in = _TtyInput([KeyboardInterrupt(), "quota status\n", ""])
        out_buf = io.StringIO()
        repl = cli.ShellRepl(
            executor=lambda argv: (calls.append(list(argv)) or 0),
            in_stream=tty_in,  # type: ignore[arg-type]
            out_stream=out_buf,
        )
        self.assertEqual(repl.run(), 0)
        self.assertEqual(calls, [["quota", "status"]])
        rendered = out_buf.getvalue()
        self.assertTrue("mqs> " in rendered, rendered)

    def test_flow_export(self) -> None:
        """Verify PEP 549 package export unwraps ShellRepl cleanly."""
        importlib.import_module("mxy.qs.cli.ShellRepl")
        self.assertTrue(isinstance(cli.ShellRepl, type))


if __name__ == "__main__":
    unittest.main()
