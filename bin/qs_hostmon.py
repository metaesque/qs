#!/usr/bin/env python3
"""Zero-CWD standalone CLI entrypoint for mxy.qs.streams.hostmon episodes."""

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
from mxy.qs.streams import hostmon  # noqa: E402  # HostmonCli


def main(
    argv: Optional[Sequence[str]] = None,
    paths: Optional[qs.Paths] = None,
) -> int:
    """Delegate CLI arguments to mxy.qs.streams.hostmon.HostmonCli.main."""
    return hostmon.HostmonCli.main(argv=argv, paths=paths)


if __name__ == "__main__":
    raise SystemExit(main())
