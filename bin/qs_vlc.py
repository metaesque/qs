#!/usr/bin/env python3
"""Zero-CWD standalone CLI entrypoint for mxy.qs.streams.vlc playback logs."""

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
from mxy.qs.streams import vlc  # noqa: E402  # VlcCli


def main(
    argv: Optional[Sequence[str]] = None,
    paths: Optional[qs.Paths] = None,
) -> int:
    """Parse arguments and run VLC stream ingest, stats, or search."""
    parser = vlc.VlcCli.buildParser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    eff_paths = paths if paths is not None else qs.Paths()
    return vlc.VlcCli.runCli(eff_paths, args)


if __name__ == "__main__":
    raise SystemExit(main())
