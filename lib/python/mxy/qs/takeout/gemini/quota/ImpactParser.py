"""Mode-B block, AST/regex symbol, and hunk parser for WorkImpactScorer."""

import ast
from pathlib import Path
import re
import textwrap
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

_FILE_OPEN_RE = re.compile(
    r"^\[FILE:([^\s\]]+)(?:\s+PART=(\d+)/(\d+))?\]\s*$", re.IGNORECASE
)
_FILE_CLOSE_RE = re.compile(r"^\[/FILE:([^\s\]]+)\]\s*$", re.IGNORECASE)
_PATCH_OPEN_RE = re.compile(r"^\[PATCH:([^\s\]]+)\]\s*$", re.IGNORECASE)
_PATCH_CLOSE_RE = re.compile(r"^\[/PATCH:([^\s\]]+)\]\s*$", re.IGNORECASE)
_HUNK_HDR_RE = re.compile(
    r"^@@\s+(replace|insert_after|insert_before|delete)\s+(.+?)\s*$"
)
_PY_SYM_RE = re.compile(r"^([ \t]*)(?:async\s+def|def|class)\s+([A-Za-z_]\w*)\b")
_JS_CLASS_RE = re.compile(
    r"^\s*(?:export\s+(?:default\s+)?)?class\s+([A-Za-z_$][\w$]*)\b"
)
_JS_FN_RE = re.compile(
    r"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\("
)
_JS_ARROW_RE = re.compile(
    r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
    r"(?:async\s+)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>"
)
_JS_METH_RE = re.compile(
    r"^\s*(?:static\s+)?(?:async\s+)?(?:(?:get|set)\s+)?([A-Za-z_$][\w$]*)\s*\([^;]*$"
)
_JS_KEYWORDS = frozenset({
    "if", "for", "while", "switch", "catch", "return", "function",
    "typeof", "delete", "await", "yield", "super", "import", "export",
})
_PY_EXTS = frozenset({".py"})
_JS_EXTS = frozenset({".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx"})


class ImpactParser:
    """Parses Mode-B FILE/PATCH blocks, Python/JS symbols, and ledger sets."""

    @staticmethod
    def normRelPath(raw_path: Any) -> str:
        """Normalize a workspace-relative POSIX path token."""
        txt = str(raw_path or "").strip().replace("\\", "/")
        while txt.startswith("./"):
            txt = txt[2 : ]
        return txt.lstrip("/")

    @staticmethod
    def isClassSymbol(sym: str) -> bool:
        """Return True when symbol names a class rather than a method or fn."""
        return bool(sym) and "." not in sym and sym[ : 1].isupper()

    @classmethod
    def extractBlocks(cls, markdown: str) -> List[Dict[str, Any]]:
        """Extract settled closed Mode B FILE (with PARTs) and PATCH blocks."""
        raw_blocks: List[Dict[str, Any]] = []
        active_kind: Optional[str] = None
        active_path = ""
        active_part: Optional[Tuple[int, int]] = None
        buf: List[str] = []
        for ln in str(markdown or "").splitlines():
            s = ln.strip()
            if active_kind is None:
                m_fo = _FILE_OPEN_RE.match(s)
                m_po = _PATCH_OPEN_RE.match(s) if m_fo is None else None
                if m_fo is not None:
                    active_kind = "FILE"
                    active_path = cls.normRelPath(m_fo.group(1))
                    active_part = (
                        (int(m_fo.group(2)), int(m_fo.group(3)))
                        if m_fo.group(2) else None
                    )
                    buf = []
                elif m_po is not None:
                    active_kind = "PATCH"
                    active_path = cls.normRelPath(m_po.group(1))
                    active_part = None
                    buf = []
                continue
            m_close = (
                _FILE_CLOSE_RE.match(s)
                if active_kind == "FILE"
                else _PATCH_CLOSE_RE.match(s)
            )
            if m_close is not None and cls.normRelPath(m_close.group(1)) == active_path:
                if active_path:
                    raw_blocks.append({
                        "channel": active_kind,
                        "rel_path": active_path,
                        "part": active_part,
                        "lines": list(buf),
                    })
                active_kind = None
                active_path = ""
                active_part = None
                buf = []
                continue
            buf.append(ln)
        return cls._coalesceParts(raw_blocks)

    @staticmethod
    def _coalesceParts(raw_blocks: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        """Merge multi-chunk FILE PART=k/N blocks per path in part order."""
        out: List[Dict[str, Any]] = []
        buckets: Dict[str, List[Tuple[int, List[str]]]] = {}
        order: List[str] = []
        for blk in raw_blocks:
            part = blk.get("part")
            rel = str(blk["rel_path"])
            if blk["channel"] == "FILE" and part is not None:
                if rel not in buckets:
                    buckets[rel] = []
                    order.append(rel)
                buckets[rel].append((int(part[0]), list(blk["lines"])))
            else:
                lines = list(blk["lines"])
                out.append({
                    "channel": str(blk["channel"]),
                    "rel_path": rel,
                    "line_count": len(lines),
                    "body": "\n".join(lines),
                })
        for rel in order:
            chunks = sorted(buckets[rel], key=lambda item: item[0])
            merged = [ln for _, p_lines in chunks for ln in p_lines]
            out.append({
                "channel": "FILE",
                "rel_path": rel,
                "line_count": len(merged),
                "body": "\n".join(merged),
            })
        return out

    @staticmethod
    def _parsePyAst(body: str, parent_cls: str = "") -> Optional[Dict[str, int]]:
        """Parse Python classes and functions via stdlib ast with line spans."""
        src = textwrap.dedent(body) if parent_cls else body
        try:
            tree = ast.parse(src)
        except SyntaxError:
            return None
        total_ln = max(1, len(src.splitlines()))
        syms: Dict[str, int] = {}
        for node in tree.body:
            end_ln = int(getattr(node, "end_lineno", None) or node.lineno)
            span = max(1, min(total_ln, end_ln - int(node.lineno) + 1))
            if isinstance(node, ast.ClassDef):
                m_spans = 0
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        i_end = int(getattr(item, "end_lineno", None) or item.lineno)
                        i_span = max(1, i_end - int(item.lineno) + 1)
                        syms[f"{node.name}.{item.name}"] = i_span
                        m_spans += i_span
                syms[node.name] = max(1, span - m_spans)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                key = f"{parent_cls}.{node.name}" if parent_cls else node.name
                syms[key] = span
        return syms

    @staticmethod
    def _parsePyRegex(body: str, parent_cls: str = "") -> Dict[str, int]:
        """Fallback indentation-aware Python symbol parser for broken turns."""
        lines = (textwrap.dedent(body) if parent_cls else body).splitlines()
        hits: List[Tuple[int, int, str, str]] = []
        cur_cls, cls_indent = parent_cls, -1
        for idx, raw in enumerate(lines):
            m = _PY_SYM_RE.match(raw)
            if m is None:
                continue
            indent = len(m.group(1).expandtabs(4))
            name = m.group(2)
            if raw.lstrip().startswith("class "):
                cur_cls, cls_indent = name, indent
                hits.append((idx, indent, "class", name))
            else:
                if not parent_cls and (cls_indent < 0 or indent <= cls_indent):
                    cur_cls, cls_indent = "", -1
                hits.append((idx, indent, "fn", f"{cur_cls}.{name}" if cur_cls else name))
        syms: Dict[str, int] = {}
        for pos, (start_i, _, kind, sym) in enumerate(hits):
            next_i = hits[pos + 1][0] if (pos + 1) < len(hits) else len(lines)
            syms[sym] = max(1, (1 if kind == "class" and next_i > start_i else next_i - start_i))
        return syms

    @staticmethod
    def _parseJsRegex(body: str, parent_cls: str = "") -> Dict[str, int]:
        """Extract JS/TS class, method, and function headers via brace depth."""
        lines = body.splitlines()
        hits: List[Tuple[int, str]] = []
        cur_cls = parent_cls
        cls_depth: Optional[int] = 0 if parent_cls else None
        depth = 0
        in_comment = False
        for idx, raw in enumerate(lines):
            s = raw.strip()
            if in_comment:
                in_comment = "*/" not in s
                continue
            if s.startswith("/*"):
                in_comment = "*/" not in s
                continue
            if not s or s.startswith("//"):
                continue
            if not parent_cls and cls_depth is not None and depth < cls_depth:
                cur_cls, cls_depth = "", None
            m_cls = _JS_CLASS_RE.match(raw)
            m_fn = _JS_FN_RE.match(raw) if m_cls is None else None
            m_ar = _JS_ARROW_RE.match(raw) if (m_cls is None and m_fn is None) else None
            if m_cls is not None:
                cur_cls, cls_depth = m_cls.group(1), depth + 1
                hits.append((idx, cur_cls))
            elif m_fn is not None and (depth == 0 or parent_cls):
                nm = m_fn.group(1)
                hits.append((idx, f"{cur_cls}.{nm}" if cur_cls else nm))
            elif m_ar is not None and depth == 0 and not cur_cls:
                hits.append((idx, m_ar.group(1)))
            elif cur_cls and ((parent_cls and depth == 0) or depth == cls_depth):
                m_mt = _JS_METH_RE.match(raw)
                if m_mt is not None and m_mt.group(1) not in _JS_KEYWORDS and "{" in raw:
                    hits.append((idx, f"{cur_cls}.{m_mt.group(1)}"))
            clean_ln = re.sub(r"(['\"]).*?\1", "", s.split("//", 1)[0])
            depth = max(0, depth + clean_ln.count("{") - clean_ln.count("}"))
        return {
            sym: max(1, (hits[p + 1][0] if (p + 1) < len(hits) else len(lines)) - st)
            for p, (st, sym) in enumerate(hits)
        }

    @classmethod
    def parseSymbols(
        cls, rel_path: str, body: str, parent_cls: str = ""
    ) -> Dict[str, int]:
        """Parse Python or JS classes and methods into symbol -> line_span."""
        ext = Path(rel_path).suffix.lower()
        if ext in _PY_EXTS:
            parsed = cls._parsePyAst(body, parent_cls=parent_cls)
            return parsed if parsed is not None else cls._parsePyRegex(body, parent_cls=parent_cls)
        if ext in _JS_EXTS:
            return cls._parseJsRegex(body, parent_cls=parent_cls)
        return {}

    @classmethod
    def parsePatchUnits(cls, rel_path: str, body: str) -> List[Dict[str, Any]]:
        """Split a Mode B PATCH payload into symbol-attributed hunk units."""
        raw_hunks: List[Tuple[str, str, List[str]]] = []
        cur_op, cur_target, cur_lines = "", "", []
        for ln in str(body or "").splitlines():
            m_hdr = _HUNK_HDR_RE.match(ln.strip())
            if m_hdr is not None:
                if cur_op:
                    raw_hunks.append((cur_op, cur_target, cur_lines))
                cur_op, cur_target, cur_lines = m_hdr.group(1).lower(), m_hdr.group(2).strip(), []
            elif cur_op:
                cur_lines.append(ln)
        if cur_op:
            raw_hunks.append((cur_op, cur_target, cur_lines))
        is_code = Path(rel_path).suffix.lower() in (_PY_EXTS | _JS_EXTS)
        if not raw_hunks:
            n_ln = len(str(body or "").splitlines())
            return [{"op": "raw", "unit_key": "__patch__", "symbol": "", "lines": n_ln}] if n_ln else []
        units: List[Dict[str, Any]] = []
        for op, target, h_lines in raw_hunks:
            parent = target.split(".", 1)[0] if ("." in target and target[ : 1].isupper()) else ""
            if op in ("insert_after", "insert_before") and is_code:
                parsed = cls.parseSymbols(rel_path, "\n".join(h_lines), parent_cls=parent)
                if parsed:
                    units.extend(
                        {"op": op, "unit_key": sym, "symbol": sym, "lines": span}
                        for sym, span in parsed.items()
                    )
                    continue
            is_sym = is_code and not target.startswith(("__", "@")) and " >> " not in target
            units.append({
                "op": op,
                "unit_key": target if op in ("replace", "delete") else f"{op}:{target}",
                "symbol": target if (is_sym and op == "replace") else "",
                "lines": 0 if op == "delete" else len(h_lines),
            })
        return units

    @classmethod
    def extractLedgerSets(
        cls, raw_ledger: Optional[Mapping[str, Any]]
    ) -> Tuple[Set[str], Set[str], bool]:
        """Extract (created_files, external_writes, has_created_meta) read-only."""
        created: Set[str] = set()
        ext_writes: Set[str] = set()
        has_meta = False
        if not isinstance(raw_ledger, Mapping):
            return created, ext_writes, False
        for item in raw_ledger.get("created_files") or ():
            has_meta = True
            norm = cls.normRelPath(item)
            if norm:
                created.add(norm)
        for w in raw_ledger.get("external_writes") or ():
            norm = cls.normRelPath(w.get("rel_path") if isinstance(w, Mapping) else w)
            if norm:
                ext_writes.add(norm)
        for batch in raw_ledger.get("batches") or ():
            if not isinstance(batch, Mapping):
                continue
            has_meta = has_meta or ("created_files" in batch)
            for item in batch.get("created_files") or ():
                norm = cls.normRelPath(item)
                if norm:
                    created.add(norm)
            for w in batch.get("external_writes") or ():
                norm = cls.normRelPath(w.get("rel_path") if isinstance(w, Mapping) else w)
                if norm:
                    ext_writes.add(norm)
        return created, ext_writes, has_meta

    @classmethod
    def applyFileBlock(
        cls, rel: str, blk: Mapping[str, Any], is_rep: bool, state: Dict[str, Any]
    ) -> int:
        """Record one settled FILE block into state and return churn LOC."""
        n_ln = int(blk["line_count"])
        state["first_chan"].setdefault(rel, "FILE")
        state["file_gross"][rel] = state["file_gross"].get(rel, 0) + n_ln
        syms = cls.parseSymbols(rel, str(blk["body"]))
        churn = 0
        if syms:
            for sym, span in syms.items():
                u_id = (rel, sym)
                if is_rep and u_id in state["seen_units"]:
                    churn += span
                    state["churn_units"].add(u_id)
                state["seen_units"].add(u_id)
                state["sym_ops"].setdefault(u_id, "add")
        else:
            u_id = (rel, "__file__")
            if is_rep and u_id in state["seen_units"]:
                churn += n_ln
                state["churn_units"].add(u_id)
            state["seen_units"].add(u_id)
        state["file_base"][rel] = n_ln
        state["patch_units"][rel] = {}
        return min(n_ln, churn)

    @classmethod
    def applyPatchBlock(
        cls, rel: str, blk: Mapping[str, Any], is_rep: bool, state: Dict[str, Any]
    ) -> Tuple[int, int]:
        """Record one settled PATCH block and return (gross_lines, churn_lines)."""
        state["first_chan"].setdefault(rel, "PATCH")
        p_map = state["patch_units"].setdefault(rel, {})
        gross = churn = 0
        for u in cls.parsePatchUnits(rel, str(blk["body"])):
            op, u_key, sym, u_ln = u["op"], u["unit_key"], u["symbol"], int(u["lines"])
            gross += u_ln
            u_id = (rel, u_key)
            if op == "delete":
                p_map.pop(u_key, None)
                continue
            if is_rep and u_id in state["seen_units"]:
                churn += u_ln
                state["churn_units"].add(u_id)
            state["seen_units"].add(u_id)
            p_map[u_key] = u_ln
            if sym:
                default_op = "add" if op in ("insert_after", "insert_before") else "mod"
                state["sym_ops"].setdefault((rel, sym), default_op)
        state["file_gross"][rel] = state["file_gross"].get(rel, 0) + gross
        return gross, churn

    @classmethod
    def tallyImpact(
        cls, state: Mapping[str, Any], l_created: Set[str], l_writes: Set[str], has_c_meta: bool
    ) -> Dict[str, Any]:
        """Reconcile created vs. patched files, net LOC, and symbol tallies."""
        first_chan: Mapping[str, str] = state["first_chan"]
        all_touched = set(first_chan.keys()) | l_created | l_writes
        if has_c_meta or l_created:
            created = set(l_created) | {
                f for f, ch in first_chan.items()
                if ch == "FILE" and not l_writes and f not in l_writes and not has_c_meta
            }
        else:
            created = {f for f, ch in first_chan.items() if ch == "FILE"}
        patched = all_touched - created
        net_lines = sum(
            min(
                int(f_gross),
                int(state["file_base"].get(rel, 0))
                + sum(int(v) for v in (state["patch_units"].get(rel) or {}).values()),
            )
            for rel, f_gross in state["file_gross"].items()
        )
        cls_add = cls_mod = mth_add = mth_mod = 0
        for (rel, sym), op_kind in state["sym_ops"].items():
            is_new = (rel in created) or (op_kind == "add")
            if cls.isClassSymbol(sym):
                cls_add += 1 if is_new else 0
                cls_mod += 0 if is_new else 1
            else:
                mth_add += 1 if is_new else 0
                mth_mod += 0 if is_new else 1
        return {
            "files_created": len(created), "files_patched": len(patched),
            "created_paths": sorted(created), "patched_paths": sorted(patched),
            "classes_added": cls_add, "classes_modified": cls_mod,
            "methods_added": mth_add, "methods_modified": mth_mod,
            "net_symbols": cls_add + cls_mod + mth_add + mth_mod,
            "net_lines": net_lines,
        }


def _bindParserAliases() -> None:
    """Bind legacy snake_case method descriptors onto ImpactParser."""
    for alias, target in (
        ("norm_rel_path", "normRelPath"),
        ("is_class_symbol", "isClassSymbol"),
        ("extract_blocks", "extractBlocks"),
        ("parse_symbols", "parseSymbols"),
        ("parse_patch_units", "parsePatchUnits"),
        ("extract_ledger_sets", "extractLedgerSets"),
        ("apply_file_block", "applyFileBlock"),
        ("apply_patch_block", "applyPatchBlock"),
        ("tally_impact", "tallyImpact"),
    ):
        setattr(ImpactParser, alias, ImpactParser.__dict__[target])


_bindParserAliases()
