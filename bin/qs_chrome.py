#!/usr/bin/env python3
"""Zero-CWD CLI entrypoint for the mxy.qs.streams.chrome pipeline."""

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

from mxy import qs  # noqa: E402  # Paths
from mxy.qs.streams import chrome  # noqa: E402  # ChromeCli


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Invoke ChromeCli using zero-CWD qs.Paths resolution."""
    return chrome.ChromeCli.main(argv=argv, paths=qs.Paths())


if __name__ == "__main__":
    raise SystemExit(main())
