"""PEP 549 and PEP 562 lazy package export loader for gemini.store."""

import pkgutil
from typing import Any, List

from mxy.core import workspace  # PackageExports

__path__ = pkgutil.extend_path(__path__, __name__)

_BASE_ALL, _BASE_GETATTR, _BASE_DIR = workspace.PackageExports.bindPackage(
    __name__, __path__, globals(), eager=False
)
__all__ = sorted({*_BASE_ALL, "MirrorMerger", "MirrorStore"})


def __getattr__(name: str) -> Any:
    """Resolve store exports and lazy MirrorStore alias to ChatMirrorStore."""
    if name == "MirrorStore":
        return _BASE_GETATTR("ChatMirrorStore")
    return _BASE_GETATTR(name)


def __dir__() -> List[str]:
    """Return sorted export names including re-exported MirrorStore."""
    return sorted({*_BASE_DIR(), "MirrorMerger", "MirrorStore"})
