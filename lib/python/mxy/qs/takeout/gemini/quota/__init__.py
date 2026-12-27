"""PEP 549 and PEP 562 lazy package export loader for gemini.quota."""

import pkgutil
from typing import Any, List

from mxy.core import workspace  # PackageExports
from mxy.qs.takeout.gemini import model  # ThinkingTokenCalibrator

__path__ = pkgutil.extend_path(__path__, __name__)

_BASE_ALL, _BASE_GETATTR, _BASE_DIR = workspace.PackageExports.bindPackage(
    __name__, __path__, globals(), eager=False
)
_EXTRA_EXPORTS = ("QuotaWindowReporter", "ThinkingTokenCalibrator")
__all__ = sorted({*_BASE_ALL, *_EXTRA_EXPORTS})


def __getattr__(name: str) -> Any:
    """Resolve quota modules plus ThinkingTokenCalibrator and QuotaWindowReporter."""
    if name == "ThinkingTokenCalibrator":
        return model.ThinkingTokenCalibrator
    if name == "QuotaWindowReporter":
        return _BASE_GETATTR("QuotaReporter")
    return _BASE_GETATTR(name)


def __dir__() -> List[str]:
    """Return sorted export names including re-exported quota collaborators."""
    return sorted({*_BASE_DIR(), *_EXTRA_EXPORTS})
