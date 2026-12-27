"""PEP 549 and PEP 562 lazy package export loader for gemini.digest."""

import pkgutil
from typing import Any, List

from mxy.core import workspace  # PackageExports
from mxy.qs.takeout.gemini import quota  # WorkImpactScorer

__path__ = pkgutil.extend_path(__path__, __name__)

_BASE_ALL, _BASE_GETATTR, _BASE_DIR = workspace.PackageExports.bindPackage(
    __name__, __path__, globals(), eager=False
)
__all__ = sorted({*_BASE_ALL, "WorkImpactScorer"})


def __getattr__(name: str) -> Any:
    """Resolve digest modules and lazy WorkImpactScorer re-export."""
    if name == "WorkImpactScorer":
        return quota.WorkImpactScorer
    return _BASE_GETATTR(name)


def __dir__() -> List[str]:
    """Return sorted export names including re-exported WorkImpactScorer."""
    return sorted({*_BASE_DIR(), "WorkImpactScorer"})
