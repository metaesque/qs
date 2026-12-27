"""PEP 549 lazy class exports for the mxy.qs.streams.hostmon subpackage."""

import importlib
import sys
import types
from typing import Any, Dict, List

_EXPORTS: Dict[str, str] = {
    "EpisodeReader": "EpisodeReader",
    "HostmonCli": "HostmonCli",
    "HostmonStream": "HostmonStream",
    "Tier1Store": "Tier1Store",
    "TimelineStore": "TimelineStore",
}

__all__: List[str] = sorted(_EXPORTS.keys())


class _HostmonPackage(types.ModuleType):
    """Module subclass unwrapping exported classes over same-named submodules."""

    def __getattribute__(self, name: str) -> Any:
        """Return exported class for known symbols, else standard attribute."""
        if name in _EXPORTS:
            pkg_name = super().__getattribute__("__name__")
            mod = importlib.import_module(f"{pkg_name}.{_EXPORTS[name]}")
            return getattr(mod, name)
        return super().__getattribute__(name)

    def __dir__(self) -> List[str]:
        """Include lazy class exports in dir() inspection."""
        base = set(super().__dir__())
        return sorted(base | set(_EXPORTS.keys()))


sys.modules[__name__].__class__ = _HostmonPackage
