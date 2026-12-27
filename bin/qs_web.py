#!/usr/bin/env python3
"""Zero-CWD CLI entrypoint for the MetaClaw QS Story Weaver and Borg Portal."""

import argparse
from pathlib import Path
import sys
from typing import Optional, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs import web  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for qs_web.py subcommands."""
    return web.WebServer.buildParser()


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Execute zero-CWD qs_web.py command."""
    return web.WebServer.runCli(argv)


if __name__ == "__main__":
    sys.exit(main())
