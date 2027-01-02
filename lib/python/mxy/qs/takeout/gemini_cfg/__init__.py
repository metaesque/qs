"""Leaf package exports for mxy.qs.takeout.gemini_cfg."""

import importlib
import sys
import types
from typing import Any, Dict, Tuple

__all__: Tuple[str, ...] = (
    "GemSkillParser",
    "ScheduleParser",
    "Tier1Store",
    "ConfigStore",
    "GeminiConfigStream",
)

_EXPORTS: Dict[str, Tuple[str, str]] = {
    name: (f"{__name__}.{name}", name) for name in __all__
}


class _ExportModule(types.ModuleType):
    """PEP 549 module proxy unwrapping exported classes on attribute access."""

    def __getattribute__(self, name: str) -> Any:
        """Return exported class even after direct submodule import."""
        exports = object.__getattribute__(self, "__dict__").get("_EXPORTS", {})
        if name in exports:
            mod_name, attr_name = exports[name]
            val = object.__getattribute__(self, "__dict__").get(name)
            if isinstance(val, type):
                return val
            mod = importlib.import_module(mod_name)
            cls_obj = getattr(mod, attr_name)
            object.__setattr__(self, name, cls_obj)
            return cls_obj
        return object.__getattribute__(self, name)


sys.modules[__name__].__class__ = _ExportModule
