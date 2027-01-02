"""Lossless union-merger between Takeout chats and local ChatX mirror captures."""

import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .ChatSyncAuditor import ChatSyncAuditor
from mxy.qs.takeout.gemini import model  # Chat, Prompt, Response


class MirrorMerger:
    """Hydrates local ChatX mirrors and union-merges missing Takeout turns."""

    _SAFE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,127}$")
    _RICH_STR_KEYS = (
        "markdown",
        "thinking_markdown",
        "thoughts",
        "thinking",
        "thought_summary",
        "model",
        "model_slug",
        "gear",
    )
    _RICH_LIST_KEYS = ("emitted_files", "capture_channels")
    _RICH_DICT_KEYS = ("telemetry", "meta")

    @classmethod
    def mirrorChatDir(cls, paths: Any, account: str, chat_id: str) -> Optional[Path]:
        """Return safe mirror directory for chat_id under chatMirrorsDir."""
        cid = str(chat_id or "").strip().lower()
        if not cid or ".." in cid or not cls._SAFE_ID_RE.match(cid):
            return None
        return paths.chatMirrorsDir(account) / cid

    @staticmethod
    def _hydrateTurnFiles(
        mirror_dir: Path, raw_turns: Sequence[Any]
    ) -> List[Dict[str, Any]]:
        """Hydrate per-turn turn_*/turn.json payloads when richer than stubs."""
        by_idx: Dict[int, Dict[str, Any]] = {}
        ordered: List[Dict[str, Any]] = []
        for idx, item in enumerate(raw_turns, start=1):
            if isinstance(item, Mapping):
                rec = dict(item)
                t_idx = int(rec.get("turn_index") or idx)
                by_idx[t_idx] = rec
                ordered.append(rec)

        disk_turns: Dict[int, Dict[str, Any]] = {}
        for t_json in sorted(mirror_dir.glob("turn_*/turn.json")):
            try:
                parsed = json.loads(t_json.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                continue
            if isinstance(parsed, Mapping):
                t_idx = int(parsed.get("turn_index") or (len(disk_turns) + 1))
                disk_turns[t_idx] = dict(parsed)

        if not ordered and disk_turns:
            return [disk_turns[k] for k in sorted(disk_turns)]
        if not disk_turns:
            return ordered

        merged: List[Dict[str, Any]] = []
        seen: set[int] = set()
        for idx, rec in enumerate(ordered, start=1):
            t_idx = int(rec.get("turn_index") or idx)
            seen.add(t_idx)
            d_rec = disk_turns.get(t_idx)
            if d_rec is not None and not rec.get("response") and d_rec.get("response"):
                merged.append(d_rec)
            else:
                merged.append(rec)
        for k in sorted(disk_turns):
            if k not in seen:
                merged.append(disk_turns[k])
        return merged

    @classmethod
    def loadMirrorChat(
        cls, mirror_dir: str | Path, account: str = ""
    ) -> Optional[Any]:
        """Load a local ChatX mirror directory into a model.Chat, or None."""
        m_dir = Path(mirror_dir)
        chat_json = m_dir / "chat.json"
        if not chat_json.is_file():
            return None
        try:
            raw = json.loads(chat_json.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return None
        if not isinstance(raw, Mapping):
            return None
        doc = dict(raw)
        doc.setdefault("chat_id", m_dir.name.lower())
        if account and not doc.get("account"):
            doc["account"] = account
        doc["turns"] = cls._hydrateTurnFiles(m_dir, doc.get("turns") or ())
        return model.Chat.fromDict(doc)

    @staticmethod
    def _normPromptKey(turn: Any) -> str:
        """Compute normalized lowercase prompt text key for turn alignment."""
        raw = str(getattr(turn.prompt, "markdown", "") or "")
        return re.sub(r"\s+", " ", raw.strip()).lower()

    @classmethod
    def _preserveRicherResp(
        cls, m_dict: Mapping[str, Any], r_dict: Dict[str, Any]
    ) -> bool:
        """Restore richer mirror response strings, lists, and telemetry."""
        changed = False
        for key in cls._RICH_STR_KEYS:
            m_val = str(m_dict.get(key) or "")
            r_val = str(r_dict.get(key) or "")
            if m_val and len(m_val) > len(r_val):
                r_dict[key] = m_val
                changed = True
        for key in cls._RICH_LIST_KEYS:
            m_list = list(m_dict.get(key) or ())
            r_list = list(r_dict.get(key) or ())
            if m_list:
                union = list(dict.fromkeys([*m_list, *r_list]))
                if union != r_list:
                    r_dict[key] = union
                    changed = True
        for key in cls._RICH_DICT_KEYS:
            m_map = m_dict.get(key)
            if isinstance(m_map, Mapping) and m_map:
                cur_map = dict(r_dict.get(key) or {}) if isinstance(r_dict.get(key), Mapping) else {}
                updated_map = dict(cur_map)
                for mk, mv in m_map.items():
                    if mv not in (None, "", [], {}) and not updated_map.get(mk):
                        updated_map[mk] = mv
                if updated_map != cur_map:
                    r_dict[key] = updated_map
                    changed = True
        return changed

    @classmethod
    def _preserveRicherTurns(cls, merged: Any, mirror_chat: Any) -> int:
        """Ensure overlapping turns never lose richer ChatX mirror payloads."""
        by_id = {
            str(t.turn_id): t for t in merged.turns if getattr(t, "turn_id", "")
        }
        by_prompt = {
            cls._normPromptKey(t): t for t in merged.turns if cls._normPromptKey(t)
        }
        preserved = 0
        for m_turn in mirror_chat.turns:
            target = by_id.get(str(getattr(m_turn, "turn_id", "")))
            if target is None:
                target = by_prompt.get(cls._normPromptKey(m_turn))
            if target is None:
                continue
            touched = False
            m_pm = str(getattr(m_turn.prompt, "markdown", "") or "")
            t_pm = str(getattr(target.prompt, "markdown", "") or "")
            if m_pm and len(m_pm) > len(t_pm):
                p_dict = target.prompt.toDict()
                p_dict["markdown"] = m_pm
                target.prompt = model.Prompt.fromDict(p_dict)
                touched = True
            r_dict = target.response.toDict()
            if cls._preserveRicherResp(m_turn.response.toDict(), r_dict):
                target.response = model.Response.fromDict(r_dict)
                touched = True
            if touched or len(str(target.response.markdown or "")) >= len(
                str(m_turn.response.markdown or "")
            ):
                preserved += 1
        return preserved

    @classmethod
    def mergeWithMirror(
        cls, takeout_chat: Any, mirror_chat: Any
    ) -> Tuple[Any, Dict[str, Any]]:
        """Union-merge Takeout chat onto mirror chat preserving richer ChatX data."""
        merged = model.Chat.fromDict(mirror_chat.toDict())
        before_turns = len(merged.turns)
        res = merged.mergeChat(takeout_chat)
        preserved = cls._preserveRicherTurns(merged, mirror_chat)
        if not merged.account and getattr(takeout_chat, "account", ""):
            merged.account = takeout_chat.account
        m_title = str(mirror_chat.title() or "").strip()
        if m_title and not str(merged.title() or "").strip():
            merged.applyTitle(m_title)
        added = max(0, len(merged.turns) - before_turns)
        return merged, {
            "chat_id": merged.chat_id,
            "before_turns": before_turns,
            "after_turns": len(merged.turns),
            "historical_turns_added": added,
            "mirror_turns_preserved": preserved,
            "conflicts": list(res.get("conflicts") or ()),
        }

    @classmethod
    def mergeBatch(
        cls,
        paths: Any,
        account: str,
        chats: Sequence[Any],
        *,
        sync_mirror: bool = False,
        dry_run: bool = False,
    ) -> Tuple[List[Any], Dict[str, Any]]:
        """Hydrate matching local ChatX mirrors for a batch of Takeout chats."""
        out: List[Any] = []
        matched = hist_added = preserved = synced = 0
        for inc in chats:
            m_dir = cls.mirrorChatDir(paths, account, getattr(inc, "chat_id", ""))
            m_chat = cls.loadMirrorChat(m_dir, account=account) if m_dir else None
            if m_chat is None:
                out.append(inc)
                continue
            merged, st = cls.mergeWithMirror(inc, m_chat)
            out.append(merged)
            matched += 1
            hist_added += int(st["historical_turns_added"])
            preserved += int(st["mirror_turns_preserved"])
            if sync_mirror and not dry_run and m_dir is not None and st["historical_turns_added"] > 0:
                ChatSyncAuditor.syncMirrorDir(m_dir, merged)
                synced += 1
        return out, {
            "chats_scanned": len(chats),
            "mirrors_matched": matched,
            "historical_turns_added": hist_added,
            "mirror_turns_preserved": preserved,
            "mirrors_synced": synced,
        }
