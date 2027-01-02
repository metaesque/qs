"""Parser for Takeout/Gemini Gems, Skills, and Saved Info directives."""

import hashlib
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple


class GemSkillParser:
    """Parses Takeout/Gemini Gems, Skills, and Saved Info into canonical dicts."""

    KIND_GEM = "gem"
    KIND_SKILL = "skill"
    KIND_SAVED_INFO = "saved_info"
    SUPPORTED_EXTS = frozenset({".json", ".md", ".markdown", ".txt"})

    _SLUG_RE = re.compile(r"[^a-z0-9]+")
    _SCHEDULE_HINT_RE = re.compile(
        r"(?:^|/)(?:scheduled[_ -]?actions?|schedules?)(?:/|\.|$)",
        re.IGNORECASE,
    )
    _SKILL_HINT_RE = re.compile(r"(?:^|/)skills?(?:/|\.|_|-|$)", re.IGNORECASE)
    _SAVED_HINT_RE = re.compile(
        r"(?:^|/)(?:saved[_ -]?info|saved[_ -]?instructions?|preferences|memories)(?:/|\.|_|-|$)",
        re.IGNORECASE,
    )
    _FM_LINE_RE = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$")

    @staticmethod
    def _normText(raw: Any) -> str:
        """Normalize line endings and strip outer whitespace."""
        if raw is None:
            return ""
        return str(raw).replace("\r\n", "\n").replace("\r", "\n").strip()

    @classmethod
    def contentHash(cls, text: str) -> str:
        """Return lowercase SHA-256 hex digest for normalized UTF-8 text."""
        return hashlib.sha256(cls._normText(text).encode("utf-8")).hexdigest()

    @classmethod
    def normId(cls, raw_id: Any, kind: str, name: str) -> str:
        """Build a deterministic lowercase entity_id for a Gem, Skill, or rule."""
        cleaned = cls._SLUG_RE.sub("_", str(raw_id or "").strip().lower()).strip("_")
        if cleaned:
            return f"{kind}:{cleaned[:48]}"
        slug = cls._SLUG_RE.sub("_", str(name or "").strip().lower()).strip("_")
        if slug:
            return f"{kind}:{slug[:48]}"
        return f"{kind}:{cls.contentHash(f'{kind}:{name}')[:12]}"

    @classmethod
    def _extractTs(cls, raw: Mapping[str, Any]) -> str:
        """Extract best available ISO timestamp from a raw entity mapping."""
        for key in (
            "updated_at",
            "updatedAt",
            "updateTime",
            "modified_at",
            "modifiedAt",
            "created_at",
            "createdAt",
            "createTime",
            "timestamp",
        ):
            val = cls._normText(raw.get(key))
            if val:
                return val
        return ""

    @classmethod
    def _normStrList(cls, raw: Any) -> List[str]:
        """Coerce a string or iterable of strings/dicts into clean unique list."""
        if raw is None:
            return []
        if isinstance(raw, str):
            items = [p.strip() for p in re.split(r"[\n,;]+", raw) if p.strip()]
            return list(dict.fromkeys(items))
        out: List[str] = []
        if isinstance(raw, Sequence):
            for item in raw:
                if isinstance(item, Mapping):
                    txt = cls._normText(
                        item.get("name")
                        or item.get("title")
                        or item.get("path")
                        or item.get("uri")
                        or item.get("text")
                    )
                else:
                    txt = cls._normText(item)
                if txt and txt not in out:
                    out.append(txt)
        return out

    @classmethod
    def inferKind(
        cls,
        rel_path: str = "",
        payload: Optional[Mapping[str, Any]] = None,
    ) -> str:
        """Infer canonical entity kind ('gem', 'skill', or 'saved_info')."""
        if isinstance(payload, Mapping):
            raw_kind = cls._normText(
                payload.get("kind") or payload.get("type") or payload.get("entity_type")
            ).lower()
            if raw_kind in ("gem", "custom_gem"):
                return cls.KIND_GEM
            if raw_kind in ("skill", "agent_skill"):
                return cls.KIND_SKILL
            if raw_kind in ("saved_info", "savedinfo", "preference", "memory"):
                return cls.KIND_SAVED_INFO
            if "triggers" in payload or "trigger" in payload:
                return cls.KIND_SKILL
            if "saved_info" in payload or "savedInfo" in payload:
                return cls.KIND_SAVED_INFO
        rel_norm = str(rel_path or "").replace("\\", "/")
        if cls._SAVED_HINT_RE.search(rel_norm):
            return cls.KIND_SAVED_INFO
        if cls._SKILL_HINT_RE.search(rel_norm):
            return cls.KIND_SKILL
        return cls.KIND_GEM

    @classmethod
    def parseGem(
        cls, raw: Mapping[str, Any], source_rel: str = ""
    ) -> Dict[str, Any]:
        """Normalize one raw Gem mapping into a canonical gem entity dict."""
        name = cls._normText(
            raw.get("name") or raw.get("displayName") or raw.get("title") or "Untitled Gem"
        )
        desc = cls._normText(raw.get("description") or raw.get("summary") or "")
        instr = cls._normText(
            raw.get("system_instructions")
            or raw.get("systemInstructions")
            or raw.get("instructions")
            or raw.get("prompt")
            or raw.get("content")
            or ""
        )
        k_refs = cls._normStrList(
            raw.get("knowledge_refs")
            or raw.get("knowledge")
            or raw.get("files")
            or raw.get("attachments")
        )
        raw_id = raw.get("id") or raw.get("gem_id") or raw.get("gemId") or ""
        eid = cls.normId(raw_id, cls.KIND_GEM, name)
        return {
            "entity_id": eid,
            "kind": cls.KIND_GEM,
            "name": name,
            "description": desc,
            "instructions": instr,
            "knowledge_refs": k_refs,
            "updated_at": cls._extractTs(raw),
            "content_sha256": cls.contentHash(instr or desc or name),
            "source_rel": str(source_rel or ""),
        }

    @classmethod
    def parseSkill(
        cls, raw: Mapping[str, Any], source_rel: str = ""
    ) -> Dict[str, Any]:
        """Normalize one raw Skill mapping into a canonical skill entity dict."""
        name = cls._normText(
            raw.get("name") or raw.get("displayName") or raw.get("title") or "Untitled Skill"
        )
        desc = cls._normText(raw.get("description") or raw.get("summary") or "")
        instr = cls._normText(
            raw.get("instructions")
            or raw.get("system_instructions")
            or raw.get("prompt")
            or raw.get("body")
            or raw.get("content")
            or ""
        )
        triggers = cls._normStrList(raw.get("triggers") or raw.get("trigger"))
        raw_id = raw.get("id") or raw.get("skill_id") or raw.get("skillId") or ""
        eid = cls.normId(raw_id, cls.KIND_SKILL, name)
        return {
            "entity_id": eid,
            "kind": cls.KIND_SKILL,
            "name": name,
            "description": desc,
            "triggers": triggers,
            "instructions": instr,
            "updated_at": cls._extractTs(raw),
            "content_sha256": cls.contentHash(instr or desc or name),
            "source_rel": str(source_rel or ""),
        }

    @classmethod
    def parseSavedInfo(
        cls, raw: Any, source_rel: str = ""
    ) -> List[Dict[str, Any]]:
        """Normalize Saved Info payload (string, list, or dict) into entity list."""
        items: List[Any] = []
        if isinstance(raw, Mapping):
            for key in ("saved_info", "savedInfo", "items", "entries", "memories", "instructions"):
                val = raw.get(key)
                if isinstance(val, list):
                    items = val
                    break
            if not items:
                items = [raw]
        elif isinstance(raw, list):
            items = raw
        elif isinstance(raw, str):
            items = [ln.lstrip("-* ").strip() for ln in raw.splitlines() if ln.strip()]

        results: List[Dict[str, Any]] = []
        for idx, entry in enumerate(items, start=1):
            if isinstance(entry, Mapping):
                text = cls._normText(
                    entry.get("text")
                    or entry.get("content")
                    or entry.get("instruction")
                    or entry.get("instructions")
                    or entry.get("value")
                    or ""
                )
                if not text:
                    continue
                name = cls._normText(
                    entry.get("name") or entry.get("title") or text.splitlines()[0][:64]
                )
                cat = cls._normText(entry.get("category") or "general").lower()
                raw_id = entry.get("id") or entry.get("rule_id") or cls.contentHash(text)[:12]
                ts = cls._extractTs(entry)
            else:
                text = cls._normText(entry)
                if not text:
                    continue
                name = text.splitlines()[0][:64]
                cat = "general"
                raw_id = cls.contentHash(f"{idx}:{text}")[:12]
                ts = ""
            results.append(
                {
                    "entity_id": cls.normId(raw_id, cls.KIND_SAVED_INFO, name),
                    "kind": cls.KIND_SAVED_INFO,
                    "name": name,
                    "category": cat,
                    "instructions": text,
                    "updated_at": ts,
                    "content_sha256": cls.contentHash(text),
                    "source_rel": str(source_rel or ""),
                }
            )
        return results

    @classmethod
    def _parseMarkdown(cls, text: str, rel_path: str) -> List[Dict[str, Any]]:
        """Parse a Markdown or plain-text Gem, Skill, or Saved Info file."""
        clean = cls._normText(text)
        if not clean:
            return []
        meta: Dict[str, str] = {}
        body = clean
        if clean.startswith("---\n"):
            parts = clean.split("\n---", 1)
            if len(parts) == 2:
                for ln in parts[0].splitlines()[1:]:
                    m = cls._FM_LINE_RE.match(ln.strip())
                    if m:
                        meta[m.group(1).strip().lower()] = m.group(2).strip().strip("\"'")
                body = parts[1].lstrip("\n").strip()

        kind = cls.inferKind(rel_path, meta)
        if kind == cls.KIND_SAVED_INFO:
            return cls.parseSavedInfo(body, source_rel=rel_path)

        heading = ""
        lines = body.splitlines()
        if lines and lines[0].lstrip().startswith("#"):
            heading = lines[0].lstrip("# ").strip()
            body = "\n".join(lines[1:]).strip()
        stem = Path(rel_path).stem if rel_path else "untitled"
        payload: Dict[str, Any] = {
            **meta,
            "name": meta.get("name") or meta.get("title") or heading or stem,
            "instructions": body,
        }
        if kind == cls.KIND_SKILL:
            return [cls.parseSkill(payload, source_rel=rel_path)]
        return [cls.parseGem(payload, source_rel=rel_path)]

    @classmethod
    def _parseJsonObj(cls, data: Any, rel_path: str) -> List[Dict[str, Any]]:
        """Dispatch parsed JSON object or list into canonical entity dicts."""
        out: List[Dict[str, Any]] = []
        if isinstance(data, Mapping):
            matched_group = False
            for k, fn in (
                ("gems", cls.parseGem),
                ("custom_gems", cls.parseGem),
                ("skills", cls.parseSkill),
            ):
                if isinstance(data.get(k), list):
                    matched_group = True
                    for item in data[k]:
                        if isinstance(item, Mapping):
                            out.append(fn(item, source_rel=rel_path))
            for k in ("saved_info", "savedInfo", "memories", "preferences"):
                if k in data and isinstance(data[k], (list, str)):
                    matched_group = True
                    out.extend(cls.parseSavedInfo(data[k], source_rel=rel_path))
            if matched_group:
                return out
            if isinstance(data.get("items"), list):
                return cls._parseJsonObj(data["items"], rel_path)
            kind = cls.inferKind(rel_path, data)
            if kind == cls.KIND_SAVED_INFO:
                return cls.parseSavedInfo(data, source_rel=rel_path)
            if kind == cls.KIND_SKILL:
                return [cls.parseSkill(data, source_rel=rel_path)]
            return [cls.parseGem(data, source_rel=rel_path)]

        if isinstance(data, list):
            for item in data:
                if isinstance(item, Mapping):
                    kind = cls.inferKind(rel_path, item)
                    if kind == cls.KIND_SAVED_INFO:
                        out.extend(cls.parseSavedInfo(item, source_rel=rel_path))
                    elif kind == cls.KIND_SKILL:
                        out.append(cls.parseSkill(item, source_rel=rel_path))
                    else:
                        out.append(cls.parseGem(item, source_rel=rel_path))
                elif isinstance(item, str) and item.strip():
                    out.extend(cls.parseSavedInfo(item, source_rel=rel_path))
        return out

    @classmethod
    def parseFile(
        cls, file_path: str | Path, rel_path: str = ""
    ) -> List[Dict[str, Any]]:
        """Parse one Takeout/Gemini Gem, Skill, or Saved Info file."""
        fp = Path(file_path)
        if not fp.is_file() or fp.suffix.lower() not in cls.SUPPORTED_EXTS:
            return []
        eff_rel = rel_path or fp.name
        if cls._SCHEDULE_HINT_RE.search(eff_rel.replace("\\", "/")):
            return []
        raw_text = fp.read_text(encoding="utf-8", errors="replace")
        if fp.suffix.lower() == ".json":
            try:
                parsed = json.loads(raw_text)
            except ValueError:
                return []
            return cls._parseJsonObj(parsed, eff_rel)
        return cls._parseMarkdown(raw_text, eff_rel)

    @classmethod
    def parseDir(cls, gemini_dir: str | Path) -> List[Dict[str, Any]]:
        """Recursively parse all Gems, Skills, and Saved Info under Takeout/Gemini."""
        root = Path(gemini_dir)
        if not root.is_dir():
            return []
        entities: List[Dict[str, Any]] = []
        for fp in sorted(root.rglob("*"), key=lambda p: p.as_posix()):
            if not fp.is_file() or fp.name.startswith("."):
                continue
            rel = fp.relative_to(root).as_posix()
            if cls._SCHEDULE_HINT_RE.search(rel):
                continue
            entities.extend(cls.parseFile(fp, rel_path=rel))
        entities.sort(key=lambda e: (e["kind"], e["entity_id"], e["source_rel"]))
        return entities
