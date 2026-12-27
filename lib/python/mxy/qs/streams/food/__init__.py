"""PEP 549 lazy class exports for the mxy.qs.streams.food subpackage."""

import importlib
from pathlib import Path
import sys
import types
from typing import Any, List

_PKG_DIR = Path(__file__).resolve().parent


def _discoverExports() -> List[str]:
    """Return sorted PascalCase module stems in mxy.qs.streams.food."""
    return sorted(
        p.stem
        for p in _PKG_DIR.glob("*.py")
        if not p.stem.startswith("_") and p.stem[0].isupper()
    )


class _FoodPkgModule(types.ModuleType):
    """Module subclass unwrapping same-named classes on attribute access."""

    def __getattribute__(self, name: str) -> Any:
        """Unwrap submodule into its same-named class when present."""
        val = super().__getattribute__(name)
        if isinstance(val, types.ModuleType) and name and name[0].isupper():
            inner = getattr(val, name, None)
            if isinstance(inner, type):
                return inner
        return val

    def __getattr__(self, name: str) -> Any:
        """Lazily import mxy.qs.streams.food.<name> and return its class."""
        if name and name[0].isupper() and (_PKG_DIR / f"{name}.py").is_file():
            mod = importlib.import_module(f"{__name__}.{name}")
            obj = getattr(mod, name, mod)
            setattr(self, name, obj)
            return obj
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    def __dir__(self) -> List[str]:
        """Include lazily exported PascalCase classes in dir()."""
        base = set(super().__dir__())
        base.update(_discoverExports())
        return sorted(base)


__all__ = _discoverExports()
sys.modules[__name__].__class__ = _FoodPkgModule
