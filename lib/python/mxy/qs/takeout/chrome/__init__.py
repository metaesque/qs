"""Lazy PEP 549 and PEP 562 package loader for mxy.qs.takeout.chrome."""

import importlib
import pkgutil
import sys
import types
from typing import Any, Dict, List

__path__ = pkgutil.extend_path(__path__, __name__)


class _ExportModule(types.ModuleType):
    """Unwraps single-class leaf submodules onto the package namespace."""

    def __setattr__(self, name: str, value: Any) -> None:
        """Bind leaf class symbol directly when submodule matches its name."""
        is_leaf = (
            not name.startswith("_")
            and not name.startswith("Test")
            and isinstance(value, types.ModuleType)
            and not hasattr(value, "__path__")
            and getattr(value, "__name__", "") == f"{self.__name__}.{name}"
            and hasattr(value, name)
        )
        if is_leaf:
            value = getattr(value, name)
            exports = self.__dict__.get("__all__")
            if isinstance(exports, list) and name not in exports:
                exports.append(name)
                exports.sort()
        super().__setattr__(name, value)


sys.modules[__name__].__class__ = _ExportModule


def _scanChildren() -> Dict[str, bool]:
    """Return map of public non-test child names to is_pkg flags."""
    found: Dict[str, bool] = {}
    for _finder, mod_name, is_pkg in pkgutil.iter_modules(__path__):
        if mod_name.startswith("_") or mod_name.startswith("Test"):
            continue
        found[mod_name] = found.get(mod_name, False) or is_pkg
    return found


__all__: List[str] = sorted(_scanChildren().keys())


def __getattr__(name: str) -> Any:
    """Resolve and cache exported leaf classes or child subpackages lazily."""
    if name.startswith("_") or name.startswith("Test"):
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    children = _scanChildren()
    if name not in children and name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod = importlib.import_module(f"{__name__}.{name}")
    target = mod if children.get(name, False) else getattr(mod, name, mod)
    setattr(sys.modules[__name__], name, target)
    if name not in __all__:
        __all__.append(name)
        __all__.sort()
    return target


def __dir__() -> List[str]:
    """Return sorted public attribute and lazy export names."""
    return sorted(
        set(globals().keys()) | set(__all__) | set(_scanChildren().keys())
    )
