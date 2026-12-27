"""Dynamic pkgutil/importlib plugin discovery for concrete mxy.qs.Stream plugins."""

import importlib
import importlib.util
import inspect
from pathlib import Path
import pkgutil
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from mxy import qs  # Paths, ShimCleaner, Stream
from mxy.core import log  # TextTable
from mxy.qs import streams  # BaseStreamCli, HostStream


class StreamRegistry:
    """Discovers concrete Stream subclasses and companion CLIs dynamically."""

    DEFAULT_PACKAGES: Tuple[str, ...] = ("mxy.qs.streams", "mxy.qs.takeout")
    MAX_SCAN_DEPTH: int = 3
    RESERVED_SLUGS = frozenset({"", "base", "host"})

    def __init__(
        self,
        paths: Optional[Any] = None,
        scan_packages: Optional[Sequence[str]] = None,
    ) -> None:
        """Bind qs.Paths and package roots scanned for Stream plugins."""
        self.paths = paths if paths is not None else qs.Paths()
        self.scan_packages: Tuple[str, ...] = tuple(
            scan_packages if scan_packages is not None else self.DEFAULT_PACKAGES
        )
        self._entries: Optional[Dict[str, Dict[str, Any]]] = None
        self._errors: List[Dict[str, str]] = []

    @staticmethod
    def _firstDocLine(obj: Any) -> str:
        """Return compact single-line summary from a class docstring."""
        doc = inspect.getdoc(obj) or ""
        return doc.splitlines()[0].strip() if doc else ""

    @classmethod
    def _isConcreteStream(cls, obj: Any, mod_name: str) -> bool:
        """Return True when obj is a concrete non-base Stream subclass in mod."""
        if not inspect.isclass(obj) or obj.__module__ != mod_name:
            return False
        if not issubclass(obj, qs.Stream):
            return False
        if obj is qs.Stream or obj is streams.HostStream or inspect.isabstract(obj):
            return False
        raw_slug = str(getattr(obj, "STREAM_NAME", "") or "").strip().lower()
        if raw_slug in cls.RESERVED_SLUGS:
            return False
        if issubclass(obj, streams.HostStream):
            has_t1 = getattr(obj, "tier1Store", None) is not streams.HostStream.tier1Store
            has_t2 = getattr(obj, "timelineStore", None) is not streams.HostStream.timelineStore
            has_raw = getattr(obj, "getRaw", None) is not streams.HostStream.getRaw
            return bool((has_t1 and has_t2) or has_raw)
        return True

    @staticmethod
    def _isCompanionCli(obj: Any, mod_name: str) -> bool:
        """Return True when obj is a stream CLI class with parser/run hooks."""
        if not inspect.isclass(obj) or obj.__module__ != mod_name:
            return False
        if obj is streams.BaseStreamCli:
            return False
        if not (callable(getattr(obj, "configureParser", None)) and callable(getattr(obj, "runCli", None))):
            return False
        return obj.__name__.endswith("Cli") or issubclass(obj, streams.BaseStreamCli)

    @staticmethod
    def _shouldImportLeaf(finder: Any, full_name: str) -> bool:
        """Pre-filter leaf modules to skip shims and unrelated helpers safely."""
        spec = None
        if hasattr(finder, "find_spec"):
            try:
                spec = finder.find_spec(full_name)
            except Exception:
                spec = None
        origin = getattr(spec, "origin", None)
        if not origin or not str(origin).endswith(".py"):
            return True
        path = Path(origin)
        if not path.is_file():
            return False
        if qs.ShimCleaner.isShimFile(path):
            return False
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return False
        return ("Stream" in text) or ("configureParser" in text)

    def _inspectModule(
        self,
        mod_name: str,
        pkg_name: str,
        found_streams: Dict[str, Dict[str, Any]],
        found_clis: Dict[str, Any],
    ) -> None:
        """Import one candidate module fault-isolated and extract plugins."""
        try:
            mod = importlib.import_module(mod_name)
        except Exception as exc:
            self._errors.append(
                {"module": mod_name, "error": f"{type(exc).__name__}: {exc}"}
            )
            return

        for _attr_name, obj in vars(mod).items():
            if self._isConcreteStream(obj, mod_name):
                raw_slug = str(getattr(obj, "STREAM_NAME", "") or "").strip().lower()
                slug = self.paths.canonicalStream(raw_slug)
                if slug not in found_streams:
                    scope_kind = str(
                        getattr(obj, "SCOPE_KIND", qs.Stream.SCOPE_ACCOUNT)
                    ).strip().lower()
                    found_streams[slug] = {
                        "slug": slug,
                        "stream_cls": obj,
                        "cli_cls": None,
                        "scope_kind": scope_kind,
                        "module": mod_name,
                        "package": pkg_name,
                        "class_name": obj.__name__,
                        "cli_name": "",
                        "doc": self._firstDocLine(obj),
                    }
            elif self._isCompanionCli(obj, mod_name):
                found_clis.setdefault(pkg_name, obj)

    def _walkPackage(
        self,
        pkg_name: str,
        depth: int,
        found_streams: Dict[str, Dict[str, Any]],
        found_clis: Dict[str, Any],
    ) -> None:
        """Recursively scan a package tree up to MAX_SCAN_DEPTH."""
        if depth > self.MAX_SCAN_DEPTH:
            return
        try:
            pkg = importlib.import_module(pkg_name)
        except Exception as exc:
            self._errors.append(
                {"module": pkg_name, "error": f"{type(exc).__name__}: {exc}"}
            )
            return
        pkg_path = getattr(pkg, "__path__", None)
        if not pkg_path:
            return

        sub_pkgs: List[str] = []
        leaf_mods: List[Tuple[Any, str]] = []
        for finder, mod_name, is_pkg in pkgutil.iter_modules(pkg_path):
            if mod_name.startswith("_") or mod_name.startswith("Test"):
                continue
            full_name = f"{pkg_name}.{mod_name}"
            if is_pkg:
                sub_pkgs.append(full_name)
            else:
                leaf_mods.append((finder, full_name))

        for sub_name in sorted(sub_pkgs):
            self._walkPackage(sub_name, depth + 1, found_streams, found_clis)
        for finder, full_name in sorted(leaf_mods, key=lambda item: item[1]):
            if self._shouldImportLeaf(finder, full_name):
                self._inspectModule(full_name, pkg_name, found_streams, found_clis)

    def discover(self, refresh: bool = False) -> Dict[str, Dict[str, Any]]:
        """Discover all concrete Stream plugins and companion CLIs dynamically."""
        if self._entries is not None and not refresh:
            return {k: dict(v) for k, v in self._entries.items()}
        self._errors = []
        found_streams: Dict[str, Dict[str, Any]] = {}
        found_clis: Dict[str, Any] = {}
        for root_pkg in self.scan_packages:
            self._walkPackage(root_pkg, 0, found_streams, found_clis)

        for slug, entry in found_streams.items():
            cli_cls = found_clis.get(entry["package"])
            if cli_cls is not None:
                entry["cli_cls"] = cli_cls
                entry["cli_name"] = cli_cls.__name__
            found_streams[slug] = entry

        self._entries = {k: found_streams[k] for k in sorted(found_streams.keys())}
        return {k: dict(v) for k, v in self._entries.items()}

    def errors(self) -> List[Dict[str, str]]:
        """Return fault-isolated import/discovery errors from the last scan."""
        if self._entries is None:
            self.discover()
        return [dict(err) for err in self._errors]

    def listStreams(
        self, scope_kind: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Return sorted plugin entries optionally filtered by host/account."""
        entries = list(self.discover().values())
        if scope_kind:
            filt = str(scope_kind).strip().lower()
            entries = [e for e in entries if e["scope_kind"] == filt]
        return entries

    def get(self, slug: str) -> Optional[Dict[str, Any]]:
        """Return plugin entry for canonical stream slug or None."""
        cleaned = str(slug or "").strip()
        if not cleaned:
            return None
        try:
            canon = self.paths.canonicalStream(cleaned).lower()
        except ValueError:
            return None
        return self.discover().get(canon)

    def require(self, slug: str) -> Dict[str, Any]:
        """Return plugin entry for slug or raise ValueError listing plugins."""
        entry = self.get(slug)
        if entry is not None:
            return entry
        avail = ", ".join(sorted(self.discover().keys())) or "none"
        raise ValueError(f"Unknown stream {slug!r}; registered: {avail}.")

    def hostCliMap(self) -> Dict[str, Any]:
        """Return {slug: cli_cls} map for discovered host-scoped stream CLIs."""
        return {
            e["slug"]: e["cli_cls"]
            for e in self.listStreams(scope_kind=qs.Stream.SCOPE_HOST)
            if e.get("cli_cls") is not None
        }

    def allCliMap(self) -> Dict[str, Any]:
        """Return {slug: cli_cls} map for all discovered streams with CLIs."""
        return {
            e["slug"]: e["cli_cls"]
            for e in self.listStreams()
            if e.get("cli_cls") is not None
        }

    def instantiate(self, slug: str, **kwargs: Any) -> Any:
        """Instantiate the concrete Stream subclass for slug bound to paths."""
        entry = self.require(slug)
        return entry["stream_cls"](paths=self.paths, **kwargs)

    @classmethod
    def formatTable(
        cls,
        entries: Sequence[Mapping[str, Any]],
        max_width: int = 80,
    ) -> str:
        """Render <=80-column TextTable listing dynamically discovered streams."""
        tbl = log.TextTable(
            [
                {"key": "slug", "label": "STREAM", "width": 12, "align": "left"},
                {"key": "scope_kind", "label": "SCOPE", "width": 8, "align": "left"},
                {"key": "class_name", "label": "CLASS", "width": 14, "align": "left"},
                {"key": "cli_name", "label": "CLI", "width": 11, "align": "left"},
                {
                    "key": "doc",
                    "label": "SUMMARY",
                    "width": max(14, max_width - 55),
                    "align": "left",
                },
            ],
            title=f"[QS STREAMS] ({len(entries)} registered)",
            max_width=max_width,
        )
        rows = [
            {
                "slug": str(e.get("slug") or ""),
                "scope_kind": str(e.get("scope_kind") or ""),
                "class_name": str(e.get("class_name") or ""),
                "cli_name": str(e.get("cli_name") or "-"),
                "doc": str(e.get("doc") or ""),
            }
            for e in entries
        ]
        return tbl.render(rows)
