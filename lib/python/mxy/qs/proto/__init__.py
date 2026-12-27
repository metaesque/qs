"""Tier-2 varint length-delimited Protobuf event store package for mxy.qs."""

import importlib
import sys
import types
from typing import Any, Tuple

__all__: Tuple[str, ...] = (
    "DayLedgerAdapter",
    "EntryCodec",
    "EventFrameStore",
    "EventSchema",
    "EventWireCodec",
    "FrameCodec",
    "ProtoCli",
)

_EXPORT_SET = frozenset(__all__)


class _ProtoPackage(types.ModuleType):
    """PEP 549 leaf package loader unwrapping submodule class bindings."""

    def __getattr__(self, name: str) -> Any:
        """Lazily load and cache exported leaf class modules."""
        if name in _EXPORT_SET:
            mod = importlib.import_module(f"{self.__name__}.{name}")
            cls_obj = getattr(mod, name)
            super().__setattr__(name, cls_obj)
            return cls_obj
        raise AttributeError(f"module {self.__name__!r} has no attribute {name!r}")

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
if not isinstance(_mod, _ProtoPackage):
    _mod.__class__ = _ProtoPackage
