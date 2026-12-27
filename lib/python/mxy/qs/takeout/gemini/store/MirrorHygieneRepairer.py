"""O(1) archived-turn lookup and idempotent virtual-scroll mirror repairer."""

import json
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .DateShadowHealer import DateShadowHealer
from .IntermediaryStore import IntermediaryStore
from .ProvenanceStore import ProvenanceStore
from mxy import qs  # Paths
from mxy.core import log, workspace  # AtomicFileWriter, ProgressColumn
from mxy.qs import takeout  # ProgressReporter
from mxy.qs.takeout.gemini import model  # Chat, Prompt, Response, Turn, TurnMergePolicy


class MirrorHygieneRepairer:
    """Provides O(1) turn lookups and repairs virtual-scroll mirror hygiene."""

    SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
    FENCE_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})")
    INLINE_CODE_SPLIT_RE = re.compile(r"(`+[^`\n]+`+)")
    BOLD_DUNDER_RE = re.compile(r"\*\*([A-Za-z][A-Za-z0-9_]{1,28})\*\*")
    DUP_CHIP_SUFFIX_RE = re.compile(r"\s+\(\d+\)(?=\.[A-Za-z0-9]{1,10}$|$)")
    GENERIC_CHIP_LINE_RE = re.compile(
        r"^[A-Za-z0-9_.-]{1,96}(?:\s+\(\d+\))?\."
        r"(?:txt|md|markdown|py|js|mjs|cjs|ts|json|jsonl|pdf|csv|html|css|sh|yml|yaml|zip)$",
        re.IGNORECASE,
    )
    CHIP_BADGE_RE = re.compile(
        r"^(?:TXT|TEXT|PLAIN\s+TEXT|MD|MARKDOWN|PDF|JSON|JSONL|PY|PYTHON|JS|"
        r"JAVASCRIPT|TS|CSV|HTML|CSS|YAML|YML|ZIP|CODE|DOCUMENT|FILE|IMAGE|"
        r"SPREADSHEET|\d+(?:\.\d+)?\s*(?:B|KB|MB|GB))$",
        re.IGNORECASE,
    )
    KV_TURN_RE = re.compile(r"\[WMC-KV\b[^\]]*\bt=(\d+)\b")

    CODE_ONLY_DUNDERS: Set[str] = {
        "init", "init_subclass", "post_init", "getattr", "getattribute",
        "setattr", "delattr", "getitem", "setitem", "delitem", "repr",
        "iter", "aiter", "anext", "aenter", "aexit", "len", "hash", "bool",
        "eq", "ne", "lt", "le", "gt", "ge", "contains", "missing", "dir",
        "slots", "weakref", "qualname", "module", "annotations", "wrapped",
        "traceback", "cause", "context", "subclasses", "mro", "bases",
        "class_getitem", "set_name", "prepare", "sizeof", "reduce",
        "reduce_ex", "getstate", "setstate", "deepcopy", "fspath", "bytes",
        "int", "float", "index", "matmul", "rmatmul", "iadd", "isub",
        "pycache", "imports", "version", "author", "spec", "loader",
        "package", "cached", "builtins", "future", "proto",
    }
    CONTEXT_DUNDERS: Set[str] = {
        "all", "name", "main", "call", "dict", "class", "file", "path",
        "new", "str", "doc", "enter", "exit", "next", "add", "sub", "mul",
        "mod", "pow", "and", "or", "xor", "abs", "pos", "neg", "copy",
        "format",
    }

    _TURN_CACHE: Dict[Tuple[str, str], Tuple[Tuple[Any, ...], Tuple[int, ...]]] = {}

    @classmethod
    def clearTurnCache(cls) -> None:
        """Clear in-memory stat-signature archived-turn lookup entries."""
        cls._TURN_CACHE.clear()

    @classmethod
    def captureSlotMap(cls, turns_or_raw: Sequence[Any]) -> Dict[Tuple[str, str], int]:
        """Snapshot unique (turn_id, prompt_sha256) -> turn_index before Chat init."""
        mapping: Dict[Tuple[str, str], int] = {}
        used_slots: Set[int] = set()
        for pos, item in enumerate(turns_or_raw or (), start=1):
            if isinstance(item, Mapping):
                p_obj = item.get("prompt")
                psha = str(p_obj.get("sha256") or "") if isinstance(p_obj, Mapping) else ""
                tid = str(item.get("turn_id") or "")
                raw_idx = item.get("turn_index")
            else:
                psha = str(getattr(getattr(item, "prompt", None), "sha256", "") or "")
                tid = str(getattr(item, "turn_id", "") or "")
                raw_idx = getattr(item, "turn_index", None)
            slot = int(raw_idx) if (raw_idx is not None and int(raw_idx) >= 1) else pos
            key = (tid, psha)
            if not psha or key in mapping or slot in used_slots:
                return {}
            mapping[key] = slot
            used_slots.add(slot)
        return mapping

    @classmethod
    def dedupKeepSlots(
        cls,
        chat_obj: Any,
        slot_map: Optional[Mapping[Tuple[str, str], int]] = None,
    ) -> Dict[str, Any]:
        """Deduplicate twin turns while keeping explicit sparse slots."""
        by_key = dict(slot_map) if slot_map is not None else cls.captureSlotMap(chat_obj.turns)
        res = chat_obj.dedupTurns()
        if int(res.get("removed") or 0) == 0 and by_key and len(chat_obj.turns) == len(by_key):
            if all((t.turn_id, t.prompt.sha256) in by_key for t in chat_obj.turns):
                for turn in chat_obj.turns:
                    turn.turn_index = int(by_key[(turn.turn_id, turn.prompt.sha256)])
        return res

    @classmethod
    def _cleanChatId(cls, raw_chat_id: str) -> str:
        """Normalize and validate chat_id into a lowercase safe stem."""
        cleaned = str(raw_chat_id or "").strip().lower()
        if not cleaned or not cls.SAFE_ID_RE.match(cleaned) or ".." in cleaned:
            raise ValueError(f"Invalid chat_id: {raw_chat_id!r}")
        return cleaned

    @staticmethod
    def _statTuple(target: Path) -> Tuple[int, int, int]:
        """Return (mtime_ns, size, nlink) for target or zeros when absent."""
        try:
            st = os.stat(target)
            return (int(st.st_mtime_ns), int(st.st_size), int(st.st_nlink))
        except OSError:
            return (0, 0, 0)

    @classmethod
    def _resolveTargetPaths(
        cls, paths: Any, clean_cid: str, account: str = ""
    ) -> Tuple[Optional[Path], Optional[Path]]:
        """Resolve (mirror_dir, fallback_chat_json) without hydration."""
        has_mirror = lambda d: d.is_dir() and (
            (d / "turns").is_dir() or (d / "chat.json").is_file()
        )
        acct_str = str(account or "").strip()
        if acct_str:
            m_dir = paths.chatMirrorsDir(acct_str) / clean_cid
            if has_mirror(m_dir):
                i_fb = IntermediaryStore(paths, acct_str).chatPath(clean_cid)
                c_js = m_dir / "chat.json"
                return m_dir, (c_js if c_js.is_file() else (i_fb if i_fb.is_file() else c_js))
            i_json = IntermediaryStore(paths, acct_str).chatPath(clean_cid)
            if i_json.is_file():
                return None, i_json
        direct = paths.dataDir() / "gemini" / "mirrors" / clean_cid / "chat.json"
        if direct.is_symlink() and direct.resolve().is_file():
            res = direct.resolve()
            return res.parent, res
        if direct.is_file():
            raw = json.loads(direct.read_text(encoding="utf-8"))
            rel_ptr = raw.get("canonical_rel_path") if isinstance(raw, Mapping) else None
            ptr = (direct.parent / str(rel_ptr)).resolve() if rel_ptr else None
            return (ptr.parent, ptr) if (ptr and ptr.is_file()) else (direct.parent, direct)
        if not acct_str:
            cands = list(paths.accounts())
            inter_root = paths.streamDir(qs.Paths.STREAM_GEMINI)
            if inter_root.is_dir():
                cands.extend(
                    p.name for p in sorted(inter_root.iterdir(), key=lambda x: x.name)
                    if p.is_dir() and not p.name.startswith((".", "_")) and p.name not in cands
                )
            for cand in cands:
                m_cand = paths.chatMirrorsDir(cand) / clean_cid
                if has_mirror(m_cand):
                    return m_cand, m_cand / "chat.json"
                i_cand = IntermediaryStore(paths, cand).chatPath(clean_cid)
                if i_cand.is_file():
                    return None, i_cand
        return None, None

    @staticmethod
    def _scanRawJsonTurnNums(chat_json: Path) -> Tuple[int, ...]:
        """Extract sorted 1-based turn numbers from raw JSON without models."""
        if not chat_json.is_file():
            return ()
        raw = json.loads(chat_json.read_text(encoding="utf-8"))
        if not isinstance(raw, Mapping):
            return ()
        turns_raw = raw.get("turns")
        if not isinstance(turns_raw, list):
            return ()
        nums: Set[int] = set()
        for pos, item in enumerate(turns_raw, start=1):
            t_idx = item.get("turn_index") if isinstance(item, Mapping) else None
            val = int(t_idx) if (t_idx is not None and int(t_idx) >= 1) else pos
            nums.add(val)
        return tuple(sorted(nums))

    @classmethod
    def archivedTurnNums(
        cls, paths: Any, chat_id: str, account: str = ""
    ) -> List[int]:
        """Return sorted 1-based archived turn numbers in O(1) via stat cache."""
        clean_cid = cls._cleanChatId(chat_id)
        cache_key = (f"{paths.dataDir()}::{account}", clean_cid)
        m_dir, chat_json = cls._resolveTargetPaths(paths, clean_cid, account=account)
        if m_dir is None and chat_json is None:
            cls._TURN_CACHE.pop(cache_key, None)
            return []
        turns_dir = (m_dir / "turns") if m_dir is not None else None
        sig = (
            str(m_dir or ""),
            str(chat_json or ""),
            cls._statTuple(turns_dir) if turns_dir is not None else (0, 0, 0),
            cls._statTuple(chat_json) if chat_json is not None else (0, 0, 0),
        )
        hit = cls._TURN_CACHE.get(cache_key)
        if hit is not None and hit[0] == sig:
            return list(hit[1])
        found: Set[int] = set()
        if turns_dir is not None and turns_dir.is_dir():
            with os.scandir(turns_dir) as it:
                for entry in it:
                    if entry.name.isdigit() and entry.is_dir(follow_symlinks=False):
                        idx = int(entry.name)
                        if idx >= 1:
                            found.add(idx)
        if not found and chat_json is not None:
            found.update(cls._scanRawJsonTurnNums(chat_json))
        ordered = tuple(sorted(found))
        cls._TURN_CACHE[cache_key] = (sig, ordered)
        return list(ordered)

    @classmethod
    def hudTurnStatus(
        cls, paths: Any, chat_id: str,
        expected_total: Optional[int] = None, account: str = "",
    ) -> Dict[str, Any]:
        """Build O(1) HUD T{k}/{N} status badge dictionary for chat_id."""
        clean_cid = cls._cleanChatId(chat_id)
        turns = cls.archivedTurnNums(paths, clean_cid, account=account)
        archived_n, max_turn = len(turns), (turns[-1] if turns else 0)
        total_n = (
            max(max_turn, max(0, int(expected_total)))
            if expected_total is not None else max_turn
        )
        missing = [i for i in range(1, total_n + 1) if i not in set(turns)]
        return {
            "chat_id": clean_cid, "archived_turns": turns,
            "archived_count": archived_n, "max_turn": max_turn,
            "expected_total": total_n, "missing_turns": missing,
            "has_gaps": bool(missing),
            "complete": (archived_n == total_n and not missing),
            "badge": f"T{archived_n}/{total_n}",
        }

    @classmethod
    def _normChipNames(cls, chip_names: Sequence[str]) -> Set[str]:
        """Build lowercase exact and dup-stripped attachment chip name set."""
        out: Set[str] = set()
        for raw in chip_names:
            name = Path(str(raw or "").strip()).name.lower()
            if name:
                out.add(name)
                out.add(cls.DUP_CHIP_SUFFIX_RE.sub("", name))
        return out

    @classmethod
    def stripChipLines(
        cls, response_md: str, chip_names: Sequence[str] = ()
    ) -> Tuple[str, List[str]]:
        """Strip standalone leaked attachment-chip lines outside fences."""
        if not response_md:
            return response_md, []
        known = cls._normChipNames(chip_names)
        lines = response_md.replace("\r\n", "\n").split("\n")
        kept, removed, fence_marker = [], [], None
        i, n_lines = 0, len(lines)
        while i < n_lines:
            line = lines[i]
            f_match = cls.FENCE_RE.match(line)
            if f_match:
                tok = f_match.group(1)
                if fence_marker is None:
                    fence_marker = tok
                elif tok[0] == fence_marker[0] and len(tok) >= len(fence_marker):
                    fence_marker = None
                kept.append(line)
                i += 1
                continue
            if fence_marker is not None:
                kept.append(line)
                i += 1
                continue
            stripped = line.strip()
            norm_cand = cls.DUP_CHIP_SUFFIX_RE.sub("", stripped.lower())
            next_str = lines[i + 1].strip() if (i + 1) < n_lines else ""
            has_badge = bool(next_str and cls.CHIP_BADGE_RE.match(next_str))
            if stripped and (
                norm_cand in known
                or (has_badge and cls.GENERIC_CHIP_LINE_RE.match(stripped))
            ):
                removed.append(stripped)
                i += 2 if has_badge else 1
                while not kept and i < n_lines and not lines[i].strip():
                    i += 1
                continue
            kept.append(line)
            i += 1
        return "\n".join(kept), removed

    @classmethod
    def _shouldRestoreProseDunder(
        cls, name: str, seg: str, start: int, end: int, line_has_code_dunder: bool
    ) -> bool:
        """Return True when bold **name** in prose is a corrupted dunder."""
        low = name.lower()
        if low in cls.CODE_ONLY_DUNDERS and name == low:
            return True
        if low not in cls.CONTEXT_DUNDERS or name != low:
            return False
        before = seg[ : start]
        after = seg[end : ]
        if before.endswith((".", "def ", "class ", "'", '"', "(", "[")):
            if after.startswith(("(", "[", ".", "'", '"', ",", ")")) or before.endswith((".", "def ")):
                return True
        if after.startswith(("(", "[", ".")):
            return True
        if re.match(r"^\s*(?:==|!=|=|:)\s*", after):
            return True
        return line_has_code_dunder

    @classmethod
    def _restoreLineDunders(
        cls, line: str, in_fence: bool, restored_out: List[str]
    ) -> str:
        """Restore bold-corrupted dunders on one Markdown line safely."""
        if "**" not in line:
            return line

        def _codeRepl(match: re.Match[str]) -> str:
            cand = match.group(1)
            low = cand.lower()
            if cand == low and (low in cls.CODE_ONLY_DUNDERS or low in cls.CONTEXT_DUNDERS):
                tok = f"__{cand}__"
                restored_out.append(tok)
                return tok
            return match.group(0)

        if in_fence:
            return cls.BOLD_DUNDER_RE.sub(_codeRepl, line)
        line_has_code = bool(re.search(r"__[a-z][a-z0-9_]*__", line)) or any(
            m.group(1) in cls.CODE_ONLY_DUNDERS for m in cls.BOLD_DUNDER_RE.finditer(line)
        )
        parts = cls.INLINE_CODE_SPLIT_RE.split(line)
        out_parts: List[str] = []
        for idx, seg in enumerate(parts):
            if idx % 2 == 1:
                out_parts.append(cls.BOLD_DUNDER_RE.sub(_codeRepl, seg))
                continue

            def _proseRepl(match: re.Match[str], s: str = seg) -> str:
                cand = match.group(1)
                if cls._shouldRestoreProseDunder(
                    cand, s, match.start(), match.end(), line_has_code
                ):
                    tok = f"__{cand}__"
                    restored_out.append(tok)
                    return tok
                return match.group(0)

            out_parts.append(cls.BOLD_DUNDER_RE.sub(_proseRepl, seg))
        return "".join(out_parts)

    @classmethod
    def restoreDunders(cls, markdown_text: str) -> Tuple[str, List[str]]:
        """Restore bold-corrupted dunder identifiers (**init** -> __init__)."""
        if not markdown_text or "**" not in markdown_text:
            return markdown_text, []
        lines = markdown_text.replace("\r\n", "\n").split("\n")
        restored: List[str] = []
        out_lines: List[str] = []
        fence_marker: Optional[str] = None
        for line in lines:
            f_match = cls.FENCE_RE.match(line)
            if f_match:
                tok = f_match.group(1)
                if fence_marker is None:
                    fence_marker = tok
                elif tok[0] == fence_marker[0] and len(tok) >= len(fence_marker):
                    fence_marker = None
                out_lines.append(line)
                continue
            out_lines.append(
                cls._restoreLineDunders(line, fence_marker is not None, restored)
            )
        return "\n".join(out_lines), restored

    @classmethod
    def _hintedTurnSlot(cls, turn: Any) -> Optional[int]:
        """Extract explicit 1-based turn anchor from telemetry or KV stamp."""
        tel = turn.response.telemetry if isinstance(turn.response.telemetry, Mapping) else None
        if tel is not None and tel.get("turn") is not None:
            t_val = int(tel["turn"])
            if t_val >= 1:
                return t_val
        kv_m = cls.KV_TURN_RE.search(turn.prompt.markdown or "")
        if kv_m:
            return max(1, int(kv_m.group(1)))
        return None

    @classmethod
    def _loadSlotRecords(cls, mirror_dir: Path) -> List[Dict[str, Any]]:
        """Load raw turns/{NNN} folder records via DateShadowHealer."""
        return DateShadowHealer.loadSlotRecords(mirror_dir)

    @classmethod
    def detectSlotShifts(
        cls, mirror_dir: Path, inter_chat: Optional[Any] = None,
        prov_doc: Optional[Mapping[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Detect virtual-scroll shifted live turn slots in mirror_dir."""
        slots = cls._loadSlotRecords(mirror_dir)
        if not slots:
            return []
        shifts: List[Dict[str, Any]] = []
        dir_nums = [s["dir_slot"] for s in slots]
        exp_nums = list(range(1, len(slots) + 1))
        if dir_nums != exp_nums or any(s["dir_name"] != f"{s['dir_slot'] :03d}" for s in slots):
            shifts.append({"reason": "non_contiguous_turn_dirs", "observed_slots": dir_nums, "expected_slots": exp_nums})
        inter_turns = list(inter_chat.turns) if inter_chat is not None else []
        prov_slots = (prov_doc.get("turns") or {}) if isinstance(prov_doc, Mapping) else {}
        prev_ep: Optional[float] = None
        prev_slot: Optional[int] = None
        for rec in slots:
            d_slot, j_idx, t_obj = rec["dir_slot"], rec["json_turn_index"], rec["turn"]
            if j_idx != d_slot:
                shifts.append({"reason": "json_slot_index_mismatch", "from_slot": d_slot, "to_slot": j_idx})
            is_live = t_obj.capture_source != model.Turn.CAPTURE_TAKEOUT
            if is_live and inter_turns:
                twin, _ = model.TurnMergePolicy.selectBestTwin(inter_turns, t_obj, allow_index_shift=True)
                if twin is not None and int(twin.turn_index or (inter_turns.index(twin) + 1)) != d_slot:
                    shifts.append({"reason": "virtual_scroll_inter_shift", "from_slot": d_slot, "to_slot": int(twin.turn_index or (inter_turns.index(twin) + 1))})
            hint_idx = cls._hintedTurnSlot(t_obj)
            if is_live and hint_idx is not None and hint_idx != d_slot:
                if len(inter_turns) >= hint_idx or len(prov_slots) >= hint_idx or dir_nums != exp_nums:
                    shifts.append({"reason": "virtual_scroll_anchor_shift", "from_slot": d_slot, "to_slot": hint_idx})
            ep = float(t_obj.timestamp_epoch or 0.0)
            if is_live and ep > 0.0:
                if prev_ep is not None and ep + 2.0 < prev_ep:
                    shifts.append({"reason": "live_epoch_inversion", "from_slot": d_slot, "prior_slot": prev_slot})
                prev_ep, prev_slot = ep, d_slot
        return shifts

    @classmethod
    def _cleanTurnHygiene(cls, turn: Any) -> Tuple[Any, List[str], List[str]]:
        """Clean leaked chips and bold dunders on one Turn model read-only."""
        chip_names = [
            n for att in turn.prompt.attachments
            for n in (att.logical_name, att.display_name, att.resolved_filename, att.href)
            if n
        ]
        resp_clean, stripped = cls.stripChipLines(turn.response.markdown, chip_names)
        resp_clean, resp_dunders = cls.restoreDunders(resp_clean)
        th_orig = turn.thinking_markdown or ""
        th_clean, th_dunders = cls.restoreDunders(th_orig) if th_orig else ("", [])
        dunders = [*resp_dunders, *th_dunders]
        if resp_clean == turn.response.markdown and th_clean == th_orig:
            return turn, [], []
        raw_d = turn.toDict()
        raw_d["response"] = model.Response(
            markdown=resp_clean, media_attachments=turn.response.media_attachments
        ).toDict()
        raw_d["thinking_markdown"] = th_clean if th_clean else None
        for k in ("prompt_tokens", "thinking_tokens", "response_tokens", "total_tokens"):
            raw_d[k] = None
        raw_d["token_count_source"] = None
        return model.Turn.fromDict(raw_d), stripped, dunders

    @classmethod
    def inspectChatDir(
        cls,
        mirror_dir: Path,
        inter_chat: Optional[Any] = None,
        prov_doc: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Audit one mirror directory for shifts, chips, dunders, shadows, and ghosts."""
        slots = cls._loadSlotRecords(mirror_dir)
        shifts = cls.detectSlotShifts(mirror_dir, inter_chat=inter_chat, prov_doc=prov_doc)
        shadows = DateShadowHealer.findShadows(
            [rec["turn"] for rec in slots], inter_chat=inter_chat, prov_doc=prov_doc
        )
        ghosts = DateShadowHealer.findGhostDuplicates(slots, prov_doc=prov_doc)
        chip_hits: List[Dict[str, Any]] = []
        dunder_hits: List[Dict[str, Any]] = []
        for rec in slots:
            _clean_t, chips, dunders = cls._cleanTurnHygiene(rec["turn"])
            if chips:
                chip_hits.append({"turn_index": rec["dir_slot"], "lines": chips})
            if dunders:
                dunder_hits.append({"turn_index": rec["dir_slot"], "tokens": dunders})
        chat_id = inter_chat.chat_id if inter_chat is not None else mirror_dir.name
        return {
            "chat_id": chat_id, "turn_dir_count": len(slots),
            "slot_shifts": shifts, "shifted_slot_count": len(shifts),
            "chip_leaks": chip_hits,
            "stripped_chip_line_count": sum(len(x["lines"]) for x in chip_hits),
            "dunder_corruptions": dunder_hits,
            "restored_dunder_count": sum(len(x["tokens"]) for x in dunder_hits),
            "date_shadows": shadows, "healed_date_shadow_count": len(shadows),
            "ghost_duplicates": ghosts, "ghost_duplicate_count": len(ghosts),
            "suffix_duplicate_count": sum(1 for g in ghosts if g.get("reason") == "shifted_suffix_duplicate"),
            "needs_repair": bool(shifts or chip_hits or dunder_hits or shadows or ghosts),
        }

    @classmethod
    def _writeCleanMirror(
        cls, mirror_dir: Path, chat_obj: Any, dirty_slots: Set[int], full_rewrite: bool
    ) -> int:
        """Persist repaired chat.json and turns/{NNN} files atomically."""
        writer = workspace.AtomicFileWriter
        mirror_dir.mkdir(parents=True, exist_ok=True)
        for pos, turn in enumerate(chat_obj.turns, start=1):
            turn.turn_index = pos
            if not full_rewrite and pos not in dirty_slots:
                continue
            t_dir = mirror_dir / "turns" / f"{pos :03d}"
            t_dir.mkdir(parents=True, exist_ok=True)
            writer.write_text_atomic(t_dir / "prompt.md", turn.prompt.markdown.rstrip("\n") + "\n")
            writer.write_text_atomic(t_dir / "response.md", turn.response.markdown.rstrip("\n") + "\n")
            th_p = t_dir / "thinking.md"
            if turn.thinking_markdown:
                writer.write_text_atomic(th_p, turn.thinking_markdown.rstrip("\n") + "\n")
            elif th_p.exists():
                th_p.unlink()
            writer.write_json_atomic(t_dir / "turn.json", turn.toDict())
        writer.write_json_atomic(mirror_dir / "chat.json", chat_obj.toDict())
        pruned, turns_root, cap = 0, mirror_dir / "turns", len(chat_obj.turns)
        for child in sorted(turns_root.iterdir(), key=lambda p: p.name) if turns_root.is_dir() else ():
            if child.is_dir() and child.name.isdigit() and (int(child.name) < 1 or int(child.name) > cap or child.name != f"{int(child.name) :03d}"):
                for leaf in sorted(child.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                    leaf.unlink() if (leaf.is_symlink() or leaf.is_file()) else leaf.rmdir()
                child.rmdir()
                pruned += 1
        cls.clearTurnCache()
        return pruned

    @classmethod
    def repairChatDir(
        cls, mirror_dir: Path, inter_chat: Optional[Any] = None,
        prov_doc: Optional[Mapping[str, Any]] = None, dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Repair or dry-run simulate slot shifts, chips, dunders, dates, and ghosts."""
        report = cls.inspectChatDir(mirror_dir, inter_chat=inter_chat, prov_doc=prov_doc)
        if not report["needs_repair"]:
            return {
                **report, "dry_run": bool(dry_run), "repaired": False,
                "archived_ghosts": [], "archived_ghost_count": 0, "chat": None,
            }
        chat_obj, dirty_slots = DateShadowHealer.assembleChat(
            mirror_dir, report, inter_chat, prov_doc,
            clean_turn_fn=cls._cleanTurnHygiene, hint_slot_fn=cls._hintedTurnSlot,
        )
        ghost_recs = report.get("ghost_duplicates") or ()
        if dry_run:
            preview = DateShadowHealer.archiveGhostSlots(
                mirror_dir, ghost_recs, dry_run=True, valid_turn_count=len(chat_obj.turns)
            )
            return {
                **report, "dry_run": True, "repaired": False,
                "archived_ghosts": preview, "archived_ghost_count": 0,
                "orphan_dirs_pruned": 0, "repaired_turn_count": len(chat_obj.turns), "chat": chat_obj,
            }
        archived = DateShadowHealer.archiveGhostSlots(
            mirror_dir, ghost_recs, dry_run=False, valid_turn_count=len(chat_obj.turns)
        )
        full_rw = bool(report["slot_shifts"] or report["date_shadows"] or ghost_recs)
        pruned = cls._writeCleanMirror(mirror_dir, chat_obj, dirty_slots, full_rewrite=full_rw)
        return {
            **report, "dry_run": False, "repaired": True,
            "archived_ghosts": archived, "archived_ghost_count": len(archived),
            "orphan_dirs_pruned": pruned, "repaired_turn_count": len(chat_obj.turns), "chat": chat_obj,
        }

    @classmethod
    def repairAccount(
        cls, paths: Any, account: str, mirror_root: Optional[Path] = None,
        dry_run: bool = False, sync_intermediary: bool = True,
        inter_by_id: Optional[Dict[str, Any]] = None,
        progress: Any = None, progress_every: Optional[int] = None,
        simulated_out: Optional[Dict[str, Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Audit, dry-run simulate, or repair mirrors without touching CAS."""
        eff_mirror = Path(mirror_root).expanduser().resolve() if mirror_root else paths.chatMirrorsDir(account)
        rep = takeout.ProgressReporter.coerce(progress, use_scoped_default=False)
        every = max(1, int(progress_every)) if progress_every is not None else None
        istore, pstore = IntermediaryStore(paths, account), ProvenanceStore(paths, account)
        eff_inter: Dict[str, Any] = inter_by_id if inter_by_id is not None else {}
        cands = [
            p for p in (sorted(eff_mirror.iterdir(), key=lambda x: x.name) if eff_mirror.is_dir() else ())
            if p.is_dir() and not p.name.startswith((".", "_"))
            and ((p / "chat.json").is_file() or (p / "turns").is_dir())
        ]
        per_chat, repaired_chats, sim_count, total_m = [], [], 0, len(cands)
        cols = [log.ProgressColumn.uidColumn(), log.ProgressColumn.counterColumn("dirty", width=5)]
        title = f"Hygiene {'dry-run' if dry_run else 'repair'} mirrors"
        tbl = rep.startTable(title, total_m, columns=cols, every=every) if rep is not None else None
        for child in cands:
            i_orig = eff_inter.get(child.name) if inter_by_id is not None else istore.loadChat(child.name)
            if inter_by_id is None and i_orig is not None:
                eff_inter[child.name] = i_orig
            res = cls.repairChatDir(child, inter_chat=i_orig, prov_doc=pstore.loadProv(child.name), dry_run=dry_run)
            if res["needs_repair"]:
                c_obj = res.get("chat")
                if c_obj is not None:
                    c_obj.account = account
                    sim_count += 1
                    if dry_run and simulated_out is not None:
                        sim_i = DateShadowHealer.syncInterChat(account, c_obj, i_orig, cls._cleanTurnHygiene) if i_orig else None
                        simulated_out[c_obj.chat_id] = {"mirror_dir": child, "mirror_chat": c_obj, "inter_chat": sim_i, "simulated": True}
                    elif not dry_run:
                        repaired_chats.append(c_obj)
                per_chat.append({k: v for k, v in res.items() if k != "chat"})
            if tbl is not None:
                tbl.step(uid=child.name[ : 8], dirty=len(per_chat))
        for rep_chat in ([] if dry_run else repaired_chats):
            merged_i = DateShadowHealer.syncInterChat(account, rep_chat, eff_inter.get(rep_chat.chat_id), cls._cleanTurnHygiene)
            eff_inter[rep_chat.chat_id] = merged_i
            if sync_intermediary:
                workspace.AtomicFileWriter.write_json_atomic(istore.chatPath(rep_chat.chat_id), merged_i.toDict())
        if repaired_chats and not dry_run and sync_intermediary:
            istore.rebuildIndex()
        return {
            "account": account, "dry_run": bool(dry_run), "scanned_mirror_count": total_m,
            "dirty_chat_count": len(per_chat), "repaired_chat_count": len(repaired_chats), "simulated_chat_count": sim_count,
            "shifted_slot_count": sum(int(r["shifted_slot_count"]) for r in per_chat),
            "stripped_chip_line_count": sum(int(r["stripped_chip_line_count"]) for r in per_chat),
            "restored_dunder_count": sum(int(r["restored_dunder_count"]) for r in per_chat),
            "healed_date_shadow_count": sum(int(r.get("healed_date_shadow_count") or 0) for r in per_chat),
            "ghost_duplicate_count": sum(int(r.get("ghost_duplicate_count") or 0) for r in per_chat),
            "chats": per_chat,
        }


def _bindHygieneAliases() -> None:
    """Bind legacy snake_case method descriptors onto MirrorHygieneRepairer."""
    for alias, target in (
        ("clear_turn_cache", "clearTurnCache"),
        ("capture_slot_map", "captureSlotMap"),
        ("dedup_keep_slots", "dedupKeepSlots"),
        ("archived_turn_nums", "archivedTurnNums"),
        ("hud_turn_status", "hudTurnStatus"),
        ("strip_chip_lines", "stripChipLines"),
        ("restore_dunders", "restoreDunders"),
        ("detect_slot_shifts", "detectSlotShifts"),
        ("inspect_chat_dir", "inspectChatDir"),
        ("repair_chat_dir", "repairChatDir"),
        ("repair_account", "repairAccount"),
    ):
        setattr(MirrorHygieneRepairer, alias, MirrorHygieneRepairer.__dict__[target])


_bindHygieneAliases()
