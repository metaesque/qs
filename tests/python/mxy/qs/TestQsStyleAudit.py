#!/usr/bin/env python3
"""Full AST import, subpackage, mirror, and Option 1B style audit for mxy.qs."""

import ast
import importlib
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, Iterator, List, Optional, Tuple
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[4]
PROJECTS_ROOT = PROJECT_ROOT.parent
for _cand in (
    PROJECT_ROOT / "lib" / "python",
    PROJECTS_ROOT / "core" / "lib" / "python",
):
    if _cand.is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mxy import qs  # noqa: E402
from mxy.qs import cli, daily, memory, privacy, proto, streams, takeout, web  # noqa: E402
from mxy.qs.takeout import gchat, gemini, gemini_cfg  # noqa: E402
from mxy.qs.takeout.gemini import catalog, corpus, digest, model, quota, store  # noqa: E402


class TestQsStyleAudit(unittest.TestCase):
    """Audit qs packages, 6 gemini subpackages, imports, mirrors, Option 1B."""

    UPPER_ACRONYM_RE = re.compile(r"[A-Z]{3,}")

    GEMINI_SUBPACKAGES: Tuple[Tuple[str, Any], ...] = (
        ("model", model),
        ("store", store),
        ("catalog", catalog),
        ("digest", digest),
        ("corpus", corpus),
        ("quota", quota),
    )

    CANONICAL_EXPORTS: Tuple[Tuple[Any, str], ...] = (
        (qs, "PathMigrator"),
        (qs, "Paths"),
        (qs, "ProviderSpec"),
        (qs, "ShimCleaner"),
        (qs, "Stream"),
        (cli, "ChatCmd"),
        (cli, "MaintCmd"),
        (cli, "MemoryQuotaCmd"),
        (cli, "QsCli"),
        (cli, "StreamCmd"),
        (cli, "StreamRegistry"),
        (cli, "TakeoutCmd"),
        (daily, "DailyHtmlRenderer"),
        (daily, "DailyTimelineCli"),
        (daily, "DayTimelineLoader"),
        (memory, "MemoryHarvester"),
        (memory, "MemoryRenderer"),
        (memory, "MemoryStore"),
        (memory, "TwinCompiler"),
        (privacy, "PrivacyAuditor"),
        (privacy, "SensitivityClassifier"),
        (proto, "DayLedgerAdapter"),
        (proto, "EventFrameStore"),
        (proto, "EventSchema"),
        (proto, "FrameCodec"),
        (proto, "ProtoCli"),
        (streams, "BaseStreamCli"),
        (streams, "BaseTier1Store"),
        (streams, "BaseTimelineStore"),
        (streams, "HostLayout"),
        (streams, "HostStream"),
        (web, "ActionRunner"),
        (web, "DataService"),
        (web, "OverviewBuilder"),
        (web, "WebCli"),
        (web, "WebServer"),
        (takeout, "AcquisitionGuide"),
        (takeout, "ActivityCell"),
        (takeout, "ArchiveImporter"),
        (takeout, "Attachment"),
        (takeout, "ChromeAccountResolver"),
        (takeout, "HtmlConverter"),
        (takeout, "HtmlReader"),
        (takeout, "JsonReader"),
        (takeout, "ProgressReporter"),
        (takeout, "StreamRouter"),
        (takeout, "TakeoutCatalog"),
        (takeout, "TakeoutExtractor"),
        (takeout, "TakeoutRequestPlanner"),
        (gchat, "AttachmentArchiver"),
        (gchat, "ChatStreamer"),
        (gchat, "GchatCli"),
        (gchat, "GchatStream"),
        (gchat, "ThreadStitcher"),
        (gchat, "ThreadStore"),
        (gchat, "Tier1Store"),
        (gemini_cfg, "ConfigStore"),
        (gemini_cfg, "GemSkillParser"),
        (gemini_cfg, "GeminiConfigStream"),
        (gemini_cfg, "ScheduleParser"),
        (gemini_cfg, "Tier1Store"),
        (model, "Prompt"),
        (model, "Response"),
        (model, "Turn"),
        (model, "TurnMergePolicy"),
        (model, "ChatMerger"),
        (model, "Chat"),
        (store, "ProvenanceStore"),
        (store, "JsonTurnBuilder"),
        (store, "IntermediaryStore"),
        (store, "ChatSyncAuditor"),
        (store, "ChatMirrorStore"),
        (store, "GeminiStream"),
        (store, "ActivityParser"),
        (store, "MirrorMerger"),
        (catalog, "ArchetypeClassifier"),
        (catalog, "BucketClassifier"),
        (catalog, "RawHeaderExtractor"),
        (catalog, "HeaderCache"),
        (catalog, "ChatCatalog"),
        (catalog, "ChatSearcher"),
        (catalog, "IndexCompiler"),
        (catalog, "TitleAuditor"),
        (digest, "ProseStubber"),
        (digest, "DigestBundler"),
        (digest, "TranscriptExporter"),
        (digest, "FailureDigestor"),
        (digest, "ForensicPacker"),
        (corpus, "EpochArchiver"),
        (corpus, "ManifestBuilder"),
        (corpus, "MegaChatSplitter"),
        (corpus, "SprintPacker"),
        (corpus, "WavePreflight"),
        (quota, "CostCalibrator"),
        (quota, "QuotaFormatter"),
        (quota, "QuotaReporter"),
        (quota, "TurnExtractor"),
        (quota, "ChatInspector"),
    )

    EXTERNAL_SHIMS: Tuple[Tuple[Any, str, Any, str], ...] = (
        (qs, "Paths", qs, "WorkspacePaths"),
        (model, "Chat", gemini, "Chat"),
        (catalog, "HeaderCache", gemini, "ChatCatalogHeaderCache"),
        (digest, "DigestBundler", gemini, "ChatDigestBundler"),
        (store, "ChatMirrorStore", gemini, "GeminiChatMirrorStore"),
        (model, "Prompt", gemini, "Prompt"),
        (corpus, "ManifestBuilder", gemini, "CorpusBatchManifestBuilder"),
        (corpus, "SprintPacker", gemini, "CorpusSprintPacker"),
        (corpus, "WavePreflight", gemini, "CorpusWavePreflight"),
    )

    _py_files: List[Path] = []
    _ast_cache: Dict[Path, Tuple[ast.Module, str]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        """Parse all qs Python files once and cache ASTs for sub-second runs."""
        cls._py_files = cls._allPythonFiles()
        cls._ast_cache = {p: cls._parseAst(p) for p in cls._py_files}

    @classmethod
    def _getAst(cls, py_path: Path) -> Tuple[ast.Module, str]:
        """Return cached (ast.Module, rel_posix) tuple for py_path."""
        hit = cls._ast_cache.get(py_path)
        if hit is not None:
            return hit
        parsed = cls._parseAst(py_path)
        cls._ast_cache[py_path] = parsed
        return parsed

    @classmethod
    def _allPythonFiles(cls) -> List[Path]:
        """Collect all Python source files under qs/bin, qs/lib, and qs/tests."""
        collected: List[Path] = []
        for top in ("bin", "lib/python/mxy/qs", "tests/python/mxy/qs"):
            base = PROJECT_ROOT / top
            collected.extend(sorted(base.rglob("*.py")))
        return collected

    @staticmethod
    def _parseAst(py_path: Path) -> Tuple[ast.Module, str]:
        """Parse py_path into an AST module and return (tree, rel_posix)."""
        source = py_path.read_text(encoding="utf-8")
        rel = py_path.relative_to(PROJECTS_ROOT).as_posix()
        return ast.parse(source, filename=rel), rel

    @classmethod
    def _walkRuntimeAst(cls, node: ast.AST) -> Iterator[ast.AST]:
        """Yield AST nodes while skipping static-only if TYPE_CHECKING blocks."""
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.If):
                t_node = child.test
                is_tc = (
                    isinstance(t_node, ast.Name) and t_node.id == "TYPE_CHECKING"
                ) or (
                    isinstance(t_node, ast.Attribute)
                    and t_node.attr == "TYPE_CHECKING"
                )
                if is_tc:
                    for orelse_node in child.orelse:
                        yield orelse_node
                        yield from cls._walkRuntimeAst(orelse_node)
                    continue
            yield child
            yield from cls._walkRuntimeAst(child)

    @staticmethod
    def _packageOfLibFile(py_path: Path) -> Optional[str]:
        """Return dotted mxy.qs.* package name for a qs/lib Python file."""
        lib_py = PROJECT_ROOT / "lib" / "python"
        try:
            rel_parts = py_path.parent.relative_to(lib_py).parts
        except ValueError:
            return None
        return ".".join(rel_parts)

    def test_flow_project_json(self) -> None:
        """Verify qs/project.json enables module_imports and option_1b."""
        cfg_path = PROJECT_ROOT / "project.json"
        self.assertTrue(cfg_path.is_file())
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        self.assertEqual(cfg.get("port"), 7704)
        style = cfg.get("style") or {}
        self.assertIs(style.get("module_imports"), True)
        self.assertIs(style.get("option_1b"), True)

    def test_flow_subpackages(self) -> None:
        """Verify 5-to-12-file gemini subpackages, canonical exports, and ext shims."""
        gem_root = PROJECT_ROOT / "lib" / "python" / "mxy" / "qs" / "takeout" / "gemini"
        for sub_name, sub_pkg in self.GEMINI_SUBPACKAGES:
            sub_dir = gem_root / sub_name
            self.assertTrue((sub_dir / "__init__.py").is_file(), sub_name)
            class_files = [
                p for p in sorted(sub_dir.glob("*.py")) if p.name != "__init__.py"
            ]
            self.assertGreaterEqual(len(class_files), 5, sub_name)
            self.assertLessEqual(len(class_files), 12, sub_name)
            self.assertGreaterEqual(len(getattr(sub_pkg, "__all__", ())), 5)

        for canon_pkg, canon_cls in self.CANONICAL_EXPORTS:
            c_pkg_name = getattr(canon_pkg, "__name__")
            importlib.import_module(f"{c_pkg_name}.{canon_cls}")
            resolved_c = getattr(canon_pkg, canon_cls)
            self.assertTrue(isinstance(resolved_c, type), f"{c_pkg_name}.{canon_cls}")

        for canon_pkg, canon_cls, shim_pkg, shim_cls in self.EXTERNAL_SHIMS:
            s_pkg_name = getattr(shim_pkg, "__name__")
            importlib.import_module(f"{s_pkg_name}.{shim_cls}")
            resolved_c = getattr(canon_pkg, canon_cls)
            resolved_s = getattr(shim_pkg, shim_cls)
            self.assertTrue(
                issubclass(resolved_s, resolved_c),
                f"{s_pkg_name}.{shim_cls} -> {canon_pkg.__name__}.{canon_cls}",
            )

    def test_flow_imports(self) -> None:
        """Enforce relative sibling, module-only wmc, and zero internal shim imports."""
        violations: List[str] = []
        for py_path in self._py_files:
            tree, rel = self._getAst(py_path)
            cur_pkg = self._packageOfLibFile(py_path)
            is_prod = rel.startswith(("qs/bin/", "qs/lib/")) and not qs.ShimCleaner.isShimFile(py_path)
            for node in self._walkRuntimeAst(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        name = alias.name
                        if name.startswith("mxy.") and not (
                            name.startswith("mxy.qs") or name.startswith("mxy.core")
                        ):
                            violations.append(f"{rel}:{node.lineno} cross-project {name}")
                        if name.startswith("mxy.") and any(seg[:1].isupper() for seg in name.split(".")):
                            violations.append(f"{rel}:{node.lineno} direct import {name}")
                elif isinstance(node, ast.ImportFrom):
                    if node.level > 0:
                        if cur_pkg is None or node.level != 1:
                            violations.append(f"{rel}:{node.lineno} invalid relative level {node.level}")
                        continue
                    mod = node.module or ""
                    if not mod.startswith("wmc"):
                        continue
                    if mod != "wmc" and not (mod.startswith("mxy.qs") or mod.startswith("mxy.core")):
                        violations.append(f"{rel}:{node.lineno} cross-project from {mod}")
                    if any(seg[:1].isupper() for seg in mod.split(".")):
                        violations.append(f"{rel}:{node.lineno} class-module from {mod}")
                    for alias in node.names:
                        if alias.name[:1].isupper():
                            violations.append(f"{rel}:{node.lineno} direct symbol {mod}.{alias.name}")
                        full_target = f"{mod}.{alias.name}" if mod else alias.name
                        if cur_pkg and cur_pkg != "mxy.qs" and full_target == cur_pkg:
                            violations.append(f"{rel}:{node.lineno} self-subpackage import {full_target}")
                        if is_prod and full_target == "mxy.qs.takeout.gemini":
                            violations.append(f"{rel}:{node.lineno} top-level gemini shim import")
        self.assertEqual(violations, [])

    def test_flow_option_1b(self) -> None:
        """Verify canonical Option 1B PascalCase/camelCase names and spans."""
        violations: List[str] = []
        lib_py = PROJECT_ROOT / "lib" / "python"
        exempt_len = frozenset(
            {
                "ChromeAccountResolver",
                "SensitivityClassifier",
                "TakeoutRequestPlanner",
            }
        )
        for canon_pkg, canon_cls in self.CANONICAL_EXPORTS:
            if (len(canon_cls) > 20 and canon_cls not in exempt_len) or "_" in canon_cls:
                violations.append(f"Invalid class name: {canon_cls}")
            if self.UPPER_ACRONYM_RE.search(canon_cls):
                violations.append(f"Non-TitleCase acronym in class: {canon_cls}")
            rel_mod = getattr(canon_pkg, "__name__").replace(".", "/")
            py_path = lib_py / rel_mod / f"{canon_cls}.py"
            tree, rel = self._getAst(py_path)
            for node in tree.body:
                if not isinstance(node, ast.ClassDef) or node.name != canon_cls:
                    continue
                c_span = (node.end_lineno or node.lineno) - node.lineno + 1
                if c_span > 750:
                    violations.append(f"{rel}:{node.name} span {c_span} > 750")
                if not ast.get_docstring(node):
                    violations.append(f"{rel}:{node.name} missing docstring")
                for item in node.body:
                    if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    m_span = (item.end_lineno or item.lineno) - item.lineno + 1
                    if m_span > 110:
                        violations.append(f"{rel}:{node.name}.{item.name} span {m_span} > 110")
                    if item.name.startswith("_"):
                        continue
                    if "_" in item.name or len(item.name) > 20:
                        violations.append(f"{rel}:{node.name}.{item.name} not Option 1B")
                    if self.UPPER_ACRONYM_RE.search(item.name):
                        violations.append(f"{rel}:{node.name}.{item.name} acronym")
                    if not ast.get_docstring(item):
                        violations.append(f"{rel}:{node.name}.{item.name} missing doc")

        for cli_name in ("qs.py", "qs_web.py", "qs_takeout.py"):
            tree, rel = self._getAst(PROJECT_ROOT / "bin" / cli_name)
            for node in tree.body:
                if isinstance(node, ast.FunctionDef):
                    f_span = (node.end_lineno or node.lineno) - node.lineno + 1
                    if f_span > 65:
                        violations.append(f"{rel}:{node.name} span {f_span} > 65")
        self.assertEqual(violations, [])

    def test_flow_mirrors(self) -> None:
        """Verify 1:1 Test*.py mirrors across all packages, PEP 420, 0 rmtree."""
        for ns_rel in (
            "lib", "lib/python", "lib/python/mxy",
            "tests", "tests/python", "tests/python/mxy",
        ):
            self.assertFalse((PROJECT_ROOT / ns_rel / "__init__.py").exists(), ns_rel)

        lib_root = PROJECT_ROOT / "lib" / "python" / "mxy" / "qs"
        test_root = PROJECT_ROOT / "tests" / "python" / "mxy" / "qs"
        all_subs = (
            Path("."), Path("cli"), Path("daily"), Path("memory"),
            Path("privacy"), Path("proto"), Path("streams"),
            Path("streams/bash"), Path("streams/emacs"), Path("web"),
            Path("takeout"), Path("takeout/gchat"), Path("takeout/gemini_cfg"),
            Path("takeout/gemini"),
            *(Path(f"takeout/gemini/{name}") for name, _p in self.GEMINI_SUBPACKAGES),
        )
        missing_mirrors: List[str] = []
        for sub in all_subs:
            for py_f in sorted((lib_root / sub).glob("*.py")):
                if py_f.name == "__init__.py":
                    continue
                mirror = test_root / sub / f"Test{py_f.name}"
                if not mirror.is_file():
                    missing_mirrors.append(mirror.relative_to(PROJECTS_ROOT).as_posix())

        rmtree_hits: List[str] = []
        for py_path in self._py_files:
            tree, rel = self._getAst(py_path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and node.attr == "rmtree":
                    rmtree_hits.append(f"{rel}:{node.lineno}")

        self.assertEqual(missing_mirrors, [])
        self.assertEqual(rmtree_hits, [])

    def test_flow_single_sut(self) -> None:
        """Enforce strict single-SUT test names when project.json opts in."""
        cfg = json.loads((PROJECT_ROOT / "project.json").read_text(encoding="utf-8"))
        if not bool((cfg.get("style") or {}).get("single_sut_tests")):
            return
        purge_tests = set(
            qs.ShimCleaner.findTargets(qs.Paths(projectsRoot=PROJECTS_ROOT))["purge_tests"]
        )
        violations: List[str] = []
        for py_path in self._py_files:
            tree, rel = self._getAst(py_path)
            if not rel.startswith("qs/tests/") or rel in purge_tests:
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.FunctionDef) or not node.name.startswith("test_"):
                    continue
                name = node.name
                if len(name) > 45:
                    violations.append(f"{rel}:{node.lineno} {name} > 45c")
                if "_and_" in name:
                    violations.append(f"{rel}:{node.lineno} {name} contains _and_")
                if name.startswith("test_flow_"):
                    continue
                parts = name[5:].split("_")
                if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) > 12):
                    violations.append(f"{rel}:{node.lineno} {name} invalid suffix")
        self.assertEqual(violations, [])

    def test_flow_path_dry(self) -> None:
        """Enforce zero hardcoded legacy path or gemini_apps literals in qs/lib/."""
        exempt = frozenset({"Paths.py", "PathMigrator.py"})
        banned = ("qs/data/intermediary", "gemini_apps")
        violations: List[str] = []
        for py_path in self._py_files:
            tree, rel = self._getAst(py_path)
            if not rel.startswith("qs/lib/") or py_path.name in exempt:
                continue
            doc_ids = set()
            for node in ast.walk(tree):
                if isinstance(
                    node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
                ) and node.body:
                    first = node.body[0]
                    if (
                        isinstance(first, ast.Expr)
                        and isinstance(first.value, ast.Constant)
                        and isinstance(first.value.value, str)
                    ):
                        doc_ids.add(id(first.value))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and id(node) not in doc_ids
                ):
                    for tok in banned:
                        if tok in node.value:
                            violations.append(f"{rel}:{node.lineno} hardcoded {tok!r}")
        self.assertEqual(violations, [])


if __name__ == "__main__":
    unittest.main()
