"""Dynamic PEP 549 and PEP 562 package loader for mxy.qs."""

import importlib
import pkgutil
import sys
import types
from typing import Any, Dict, List

__path__ = pkgutil.extend_path(__path__, __name__)


class _ExportModule(types.ModuleType):
    """PEP 549 module guard unwrapping leaf class submodules on bind."""

    def __setattr__(self, name: str, value: Any) -> None:
        """Unwrap a leaf submodule attribute assignment to its exported class."""
        if (
            not name.startswith("_")
            and not name.startswith("Test")
            and isinstance(value, types.ModuleType)
            and not hasattr(value, "__path__")
            and getattr(value, "__name__", "") == f"{self.__name__}.{name}"
            and hasattr(value, name)
        ):
            value = getattr(value, name)
            exported = self.__dict__.get("__all__")
            if isinstance(exported, list) and name not in exported:
                exported.append(name)
                exported.sort()
        super().__setattr__(name, value)


sys.modules[__name__].__class__ = _ExportModule


def _discover_children() -> Dict[str, bool]:
    """Scan package paths for public non-test child modules and packages."""
    found: Dict[str, bool] = {}
    for _finder, mod_name, is_pkg in pkgutil.iter_modules(__path__):
        if mod_name.startswith("_") or mod_name.startswith("Test"):
            continue
        found[mod_name] = found.get(mod_name, False) or is_pkg
    return found


__all__: List[str] = sorted(_discover_children().keys())


def __getattr__(name: str) -> Any:
    """Lazily import and return exported classes or child subpackages."""
    if name.startswith("_") or name.startswith("Test"):
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    children = _discover_children()
    if name in children:
        mod = importlib.import_module(f"{__name__}.{name}")
        if children[name]:
            setattr(sys.modules[__name__], name, mod)
            if name not in __all__:
                __all__.append(name)
                __all__.sort()
            return mod
        if hasattr(mod, name):
            attr = getattr(mod, name)
            setattr(sys.modules[__name__], name, attr)
            if name not in __all__:
                __all__.append(name)
                __all__.sort()
            return attr
        return mod
    for pkg_name, is_pkg in sorted(children.items()):
        if not is_pkg:
            continue
        sub_pkg = importlib.import_module(f"{__name__}.{pkg_name}")
        if name in getattr(sub_pkg, "__all__", ()) and hasattr(sub_pkg, name):
            attr = getattr(sub_pkg, name)
            setattr(sys.modules[__name__], name, attr)
            return attr
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> List[str]:
    """Return sorted module attributes including all exported names."""
    return sorted(set(globals().keys()) | set(__all__) | set(_discover_children().keys()))
