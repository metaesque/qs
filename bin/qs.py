#!/usr/bin/env python3
"""Zero-CWD canonical qs CLI and interactive shell entrypoint for mxy.qs."""

import argparse
from pathlib import Path
import sys
from typing import Optional, Sequence

EXEC_PATH = Path(__file__).resolve()
PROJECT_ROOT = EXEC_PATH.parents[1]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import cli  # noqa: E402  # QsCli


def build_parser() -> argparse.ArgumentParser:
    """Build clean 7-command noun/verb CLI parser via QsCli."""
    return cli.QsCli.buildParser()


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Execute qs CLI or interactive shell via QsCli with resolved exec_path."""
    return cli.QsCli.main(argv, exec_path=str(EXEC_PATH))


buildParser = build_parser


if __name__ == "__main__":
    sys.exit(main())
