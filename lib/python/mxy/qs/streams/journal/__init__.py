"""Org-mode daily journal stream package for mxy.qs."""

import importlib
import sys
import types
from typing import Any, Tuple

__all__: Tuple[str, ...] = (
    "JournalCli",
    "JournalStream",
    "OrgDayParser",
    "Tier1Store",
    "TimelineStore",
)

_EXPORT_SET = frozenset(__all__)


class _JournalPackage(types.ModuleType):
    """PEP 549 leaf package loader unwrapping submodule class bindings."""

    def __getattr__(self, name: str) -> Any:
        """Lazily load and cache exported leaf class modules."""
        if name in _EXPORT_SET:
            mod = importlib.import_module(f"{self.__name__}.{name}")
            cls_obj = getattr(mod, name)
            super().__setattr__(name, cls_obj)
            return cls_obj
        raise AttributeError(
            f"module {self.__name__!r} has no attribute {name!r}"
        )

    def __setattr__(self, name: str, value: Any) -> None:
        """Unwrap direct submodule imports back to their leaf class export."""
        if (
            name in _EXPORT_SET
            and isinstance(value, types.ModuleType)
            and hasattr(value, name)
        ):
            value = getattr(value, name)
        super().__setattr__(name, value)


_mod = sys.modules[__name__]
if not isinstance(_mod, _JournalPackage):
    _mod.__class__ = _JournalPackage
