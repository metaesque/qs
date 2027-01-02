"""Interactive REPL collaborator for the categorized mqs CLI."""

from __future__ import annotations

import shlex
import sys
from typing import Callable, List, Optional, Sequence, TextIO, Tuple

ExecutorFn = Callable[[Sequence[str]], int]

_EXIT_TOKENS = frozenset({"exit", "quit"})
_HELP_TOKENS = frozenset({"help", "?"})
_NESTED_SHELL_TOKENS = frozenset({"shell", "sh"})


class ShellRepl:
    """Runs an interactive command loop delegating lines to an executor."""

    def __init__(
        self,
        executor: ExecutorFn,
        prompt: str = "mqs> ",
        in_stream: Optional[TextIO] = None,
        out_stream: Optional[TextIO] = None,
        err_stream: Optional[TextIO] = None,
    ) -> None:
        """Initialize REPL with executor callable, prompt, and IO streams."""
        self._executor = executor
        self._prompt = prompt
        self._in = in_stream if in_stream is not None else sys.stdin
        self._out = out_stream if out_stream is not None else sys.stdout
        self._err = err_stream if err_stream is not None else sys.stderr

    @classmethod
    def parseLine(cls, raw: str) -> Optional[List[str]]:
        """Parse one raw REPL line into argv tokens, or None if blank."""
        stripped = (raw or "").strip()
        if not stripped or stripped.startswith("#"):
            return None
        return shlex.split(stripped)

    def _invoke(self, argv: Sequence[str]) -> int:
        """Run executor while catching SystemExit from nested parsers."""
        try:
            return int(self._executor(argv))
        except SystemExit as exc:
            if exc.code is None or exc.code == 0:
                return 0
            return int(exc.code) if isinstance(exc.code, int) else 2

    def executeLine(self, raw: str) -> Tuple[bool, int]:
        """Execute one REPL line and return (keep_running, exit_code)."""
        try:
            tokens = self.parseLine(raw)
        except ValueError as exc:
            self._err.write(f"Syntax error: {exc}\n")
            return (True, 2)
        if not tokens:
            return (True, 0)
        head = tokens[0].lower()
        if head in _EXIT_TOKENS:
            return (False, 0)
        if head in _NESTED_SHELL_TOKENS:
            self._err.write("Already inside the mqs interactive shell.\n")
            return (True, 2)
        if head in _HELP_TOKENS:
            if len(tokens) == 1:
                return (True, self._invoke(["helpsh"]))
            return (True, self._invoke([*tokens[1:], "--help"]))
        return (True, self._invoke(tokens))

    def run(self, initial_args: Optional[Sequence[str]] = None) -> int:
        """Run optional initial_args once or loop interactively until EOF."""
        if initial_args:
            return self._invoke([str(arg) for arg in initial_args])
        is_tty = bool(getattr(self._in, "isatty", lambda: False)())
        while True:
            if is_tty:
                self._out.write(self._prompt)
                self._out.flush()
            try:
                line = self._in.readline()
            except KeyboardInterrupt:
                self._out.write("\n")
                self._out.flush()
                continue
            if line == "":
                if is_tty:
                    self._out.write("\n")
                    self._out.flush()
                return 0
            keep_going, _rc = self.executeLine(line)
            if not keep_going:
                return 0
