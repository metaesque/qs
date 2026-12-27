"""Idempotent cleaner for unreferenced internal qs shims and *.bak files."""

import argparse
import ast
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set

from .Paths import Paths


class ShimCleaner:
    """Purges unreferenced internal qs shims, shim tests, and *.bak files."""

    EXTERNAL_ALLOWLIST: frozenset[str] = frozenset({
        "mxy.qs.WorkspacePaths",
        "mxy.qs.takeout.gemini.Chat",
        "mxy.qs.takeout.gemini.ChatCatalogHeaderCache",
        "mxy.qs.takeout.gemini.ChatDigestBundler",
        "mxy.qs.takeout.gemini.GeminiChatMirrorStore",
        "mxy.qs.takeout.gemini.Prompt",
        "mxy.qs.takeout.gemini.CorpusBatchManifestBuilder",
        "mxy.qs.takeout.gemini.CorpusSprintPacker",
        "mxy.qs.takeout.gemini.CorpusWavePreflight",
    })
    SHIM_MARKERS = (
        "backward-compatible",
        "compatibility shim",
        "re-export shim",
        "subclass shim",
        "alias shim",
    )
    SHIM_PACKAGE_DIRS = (
        Path("."),
        Path("memory"),
        Path("web"),
        Path("takeout"),
        Path("takeout/gemini"),
    )
    MAX_SHIM_LINES = 25

    @classmethod
    def isShimFile(cls, py_path: Path) -> bool:
        """Return True when py_path is a tiny legacy compatibility shim."""
        if not py_path.is_file() or py_path.suffix != ".py" or py_path.name == "__init__.py":
            return False
        try:
            text = py_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return False
        lines = text.splitlines()
        if len(lines) > cls.MAX_SHIM_LINES:
            return False
        low = text.lower()
        if any(marker in low for marker in cls.SHIM_MARKERS):
            return True
        return py_path.parent.name == "gemini" and "def " not in text

    @staticmethod
    def _extractAstQsRefs(tree: ast.AST) -> Set[str]:
        """Collect dotted mxy.qs.* module or class references from an AST."""
        refs: Set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("mxy.qs."):
                        refs.add(alias.name)
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if not mod.startswith("mxy.qs"):
                    continue
                if mod.startswith("mxy.qs."):
                    refs.add(mod)
                for alias in node.names:
                    if alias.name[:1].isupper():
                        refs.add(f"{mod}.{alias.name}")
        return refs

    @classmethod
    def scanExternalImports(cls, projects_root: Path) -> Set[str]:
        """Scan sibling projects read-only for external mxy.qs imports."""
        root = Path(projects_root).expanduser().resolve()
        found: Set[str] = set()
        if not root.is_dir():
            return found
        for proj_dir in sorted(root.iterdir(), key=lambda p: p.name):
            if not proj_dir.is_dir() or proj_dir.name in ("qs",) or proj_dir.name.startswith((".", "_")):
                continue
            for sub in ("bin", "lib", "tests"):
                base = proj_dir / sub
                if not base.is_dir():
                    continue
                for py_f in sorted(base.rglob("*.py")):
                    if py_f.name.endswith(".bak") or "__pycache__" in py_f.parts:
                        continue
                    try:
                        raw = py_f.read_text(encoding="utf-8", errors="ignore")
                    except OSError:
                        continue
                    if "mxy.qs" not in raw:
                        continue
                    try:
                        tree = ast.parse(raw, filename=str(py_f))
                    except SyntaxError:
                        continue
                    found.update(cls._extractAstQsRefs(tree))
        return found

    @classmethod
    def findTargets(
        cls, paths: Optional[Any] = None, extra_allow: Optional[Sequence[str]] = None
    ) -> Dict[str, Any]:
        """Classify shims into protected vs purgeable alongside tests and .bak."""
        eff_paths = paths if paths is not None else Paths()
        qs_root = eff_paths.projects_root / "qs"
        lib_root = qs_root / "lib" / "python" / "mxy" / "qs"
        test_root = qs_root / "tests" / "python" / "mxy" / "qs"
        protected = set(cls.EXTERNAL_ALLOWLIST) | cls.scanExternalImports(eff_paths.projects_root)
        if extra_allow:
            protected.update(str(x).strip() for x in extra_allow if str(x).strip())

        kept_shims: List[str] = []
        purge_shims: List[str] = []
        purge_tests: List[str] = []
        for rel_dir in cls.SHIM_PACKAGE_DIRS:
            pkg_dir = lib_root / rel_dir
            if not pkg_dir.is_dir():
                continue
            pkg_dot = "mxy.qs" if rel_dir == Path(".") else f"mxy.qs.{'.'.join(rel_dir.parts)}"
            for py_f in sorted(pkg_dir.glob("*.py")):
                if not cls.isShimFile(py_f):
                    continue
                mod_key = f"{pkg_dot}.{py_f.stem}"
                rel_p = eff_paths.lexicalRel(py_f)
                if mod_key in protected:
                    kept_shims.append(rel_p)
                    continue
                purge_shims.append(rel_p)
                mirror = test_root / rel_dir / f"Test{py_f.name}"
                if mirror.is_file():
                    purge_tests.append(eff_paths.lexicalRel(mirror))

        purge_baks: List[str] = []
        if qs_root.is_dir():
            for bak_f in sorted(qs_root.rglob("*.bak")):
                rel_parts = bak_f.relative_to(qs_root).parts
                if rel_parts and rel_parts[0] in ("data", ".git"):
                    continue
                if bak_f.is_file():
                    purge_baks.append(eff_paths.lexicalRel(bak_f))
        return {
            "protected_modules": sorted(protected),
            "kept_shims": sorted(kept_shims),
            "purge_shims": sorted(purge_shims),
            "purge_tests": sorted(purge_tests),
            "purge_baks": sorted(purge_baks),
        }

    @classmethod
    def clean(
        cls,
        paths: Optional[Any] = None,
        apply: bool = False,
        extra_allow: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Dry-run or apply idempotent removal of unreferenced shims and .bak."""
        eff_paths = paths if paths is not None else Paths()
        plan = cls.findTargets(eff_paths, extra_allow=extra_allow)
        removed: List[str] = []
        if apply:
            for rel_p in (*plan["purge_shims"], *plan["purge_tests"], *plan["purge_baks"]):
                abs_p = eff_paths.projects_root / rel_p
                if abs_p.is_file():
                    abs_p.unlink()
                    removed.append(rel_p)
        return {
            **plan,
            "dry_run": not bool(apply),
            "applied": bool(apply),
            "removed_count": len(removed),
            "removed_files": removed,
        }

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register zero-CWD clean-shims subcommand on qs_takeout.py."""
        p_cs = sub.add_parser(
            "clean-shims",
            help="Purge unreferenced internal qs shims, shim tests, and *.bak files.",
        )
        mode = p_cs.add_mutually_exclusive_group()
        mode.add_argument("--dry-run", action="store_true", dest="dry_run", help="Preview purge targets without deleting files.")
        mode.add_argument("--apply", action="store_true", dest="apply", help="Delete unreferenced internal shims, shim tests, and *.bak files.")
        p_cs.add_argument("--json", action="store_true", dest="as_json")
        return p_cs

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute clean-shims CLI subcommand and print <=80-col summary."""
        do_apply = bool(getattr(args, "apply", False)) and not bool(getattr(args, "dry_run", False))
        res = cls.clean(paths, apply=do_apply)
        if bool(getattr(args, "as_json", False)):
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        tag = "[CLEAN-SHIMS]" if do_apply else "[CLEAN-SHIMS DRY-RUN]"
        print(
            f"{tag} KeptShims={len(res['kept_shims'])} | "
            f"PurgeShims={len(res['purge_shims'])} | "
            f"PurgeTests={len(res['purge_tests'])} | "
            f"PurgeBaks={len(res['purge_baks'])} | "
            f"Removed={res['removed_count']}"
        )
        for rel in res["kept_shims"]:
            print(f"  Keep : {rel}")
        for rel in (*res["purge_shims"], *res["purge_tests"]):
            print(f"  Purge: {rel}")
        if res["purge_baks"]:
            print(f"  Baks : {len(res['purge_baks'])} file(s) (sample: {res['purge_baks'][0]})")
        return 0
