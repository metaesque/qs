"""PEP 549 package exports for mxy.qs.diary local-farm companion modules."""

import importlib
import sys
import types
from typing import Any, Dict

_EXPORTS: Dict[str, str] = {
    "DiaryContextLoader": "DiaryContextLoader",
    "LanEndpointGuard": "LanEndpointGuard",
}

__all__ = sorted(_EXPORTS.keys())


class _DiaryPackage(types.ModuleType):
    """Unwrap exported classes lazily and across importlib submodule loads."""

    def __getattribute__(self, name: str) -> Any:
        """Return exported class object rather than its enclosing submodule."""
        exports = object.__getattribute__(self, "_EXPORTS")
        if name in exports:
            pkg_name = object.__getattribute__(self, "__name__")
            sub_name = exports[name]
            submod = importlib.import_module(f"{pkg_name}.{sub_name}")
            return getattr(submod, name)
        return object.__getattribute__(self, name)


sys.modules[__name__].__class__ = _DiaryPackage
