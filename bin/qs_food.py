#!/usr/bin/env python3
"""Zero-CWD CLI entrypoint for the decoupled QS MetaFood stream."""

from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy.qs.streams import food  # noqa: E402  # FoodCli


def main() -> int:
    """Delegate process arguments to mxy.qs.streams.food.FoodCli.main."""
    return food.FoodCli.main()


if __name__ == "__main__":
    sys.exit(main())
