"""Namespace-extended leaf test package initializer for mxy.qs.takeout.gemini."""

import pkgutil
import sys
from pathlib import Path

_QS_ROOT = Path(__file__).resolve().parents[6]
_PROJECTS_ROOT = _QS_ROOT.parent
for _p in (_QS_ROOT / "lib" / "python", _PROJECTS_ROOT / "core" / "lib" / "python"):
    if _p.is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

__path__ = pkgutil.extend_path(__path__, __name__)
_LIB_SUBPKG = _QS_ROOT / "lib" / "python" / "mxy" / "qs" / "takeout" / "gemini"
if _LIB_SUBPKG.is_dir() and str(_LIB_SUBPKG) not in __path__:
    __path__.append(str(_LIB_SUBPKG))
