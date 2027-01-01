#!/usr/bin/env python3
"""Zero-CWD CLI and loopback web entrypoint for the local-farm QS diary."""

import importlib
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _lib in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _lib.is_dir() and str(_lib) not in sys.path:
        sys.path.insert(0, str(_lib))

importlib.import_module("mxy.qs.diary.DiaryCli")
from mxy.qs import diary  # noqa: E402  # DiaryCli


def main() -> int:
    """Invoke mxy.qs.diary.DiaryCli.main with process arguments."""
    cli_cls = getattr(diary.DiaryCli, "DiaryCli", diary.DiaryCli)
    return int(cli_cls.main(sys.argv[1:]))


if __name__ == "__main__":
    raise SystemExit(main())
