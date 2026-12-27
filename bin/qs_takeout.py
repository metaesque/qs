#!/usr/bin/env python3
"""Zero-CWD CLI entrypoint for mxy.qs Takeout, de-bloating, chat indexing, and batch queues."""

import json
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence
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

from mxy.qs import cli  # noqa: E402  # QsCli

def build_parser() -> argparse.ArgumentParser:
    """Build backward-compatible CLI parser delegating to QsCli."""
    return cli.QsCli.buildLegacyParser()


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Execute qs_takeout compatibility CLI delegating to QsCli."""
    return cli.QsCli.main(argv)

buildParser = build_parser


if __name__ == "__main__":
    sys.exit(main())
