#!/usr/bin/env python3
"""Zero-CWD CLI wrapper for mxy.qs.streams.journal.JournalCli."""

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

from mxy.qs.streams import journal  # noqa: E402  # JournalCli


def main() -> int:
    """Run JournalCli standalone entrypoint anchored to qs project root."""
    return journal.JournalCli.main()


if __name__ == "__main__":
    raise SystemExit(main())
