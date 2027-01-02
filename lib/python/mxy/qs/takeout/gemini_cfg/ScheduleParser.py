"""Parser for Takeout/Gemini Scheduled Actions exports."""

import hashlib
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping


class ScheduleParser:
    """Parses Takeout/Gemini Scheduled Actions into canonical schedule dicts."""

    KIND_SCHEDULE = "scheduled_action"
    SUPPORTED_EXTS = frozenset({".json", ".md", ".markdown", ".txt"})

    _SLUG_RE = re.compile(r"[^a-z0-9]+")
    _SCHED_PATH_RE = re.compile(
        r"(?:^|/)(?:scheduled[_ -]?actions?|schedules?)(?:/|\.|_|-|$)",
        re.IGNORECASE,
    )
    _KV_RE = re.compile(r"^([A-Za-z0-9_ -]+)\s*:\s*(.*)$")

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
    def isScheduleFile(cls, rel_path: str) -> bool:
        """Return True when rel_path identifies a Scheduled Actions artifact."""
        return bool(cls._SCHED_PATH_RE.search(str(rel_path or "").replace("\\", "/")))

    @classmethod
    def normCadence(cls, raw_cadence: Any) -> str:
        """Normalize cadence label or cron expression to a compact string."""
        cleaned = cls._normText(raw_cadence).lower()
        if not cleaned:
            return "custom"
        for tok in ("daily", "weekly", "monthly", "hourly", "weekdays", "once"):
            if cleaned == tok or cleaned.startswith(f"every {tok}"):
                return tok
        if cleaned in ("every day", "each day"):
            return "daily"
        if cleaned in ("every week", "each week"):
            return "weekly"
        if cleaned in ("every month", "each month"):
            return "monthly"
        return cleaned

    @classmethod
    def _normBool(cls, raw: Any, default: bool = True) -> bool:
        """Coerce bool, status string, or integer into a strict boolean."""
        if raw is None:
            return default
        if isinstance(raw, bool):
            return raw
        low = str(raw).strip().lower()
        if low in ("false", "0", "no", "disabled", "paused", "inactive"):
            return False
        if low in ("true", "1", "yes", "enabled", "active"):
            return True
        return default

    @classmethod
    def _extractTs(cls, raw: Mapping[str, Any], keys: tuple) -> str:
        """Return first non-empty timestamp string matching candidate keys."""
        for key in keys:
            val = cls._normText(raw.get(key))
            if val:
                return val
        return ""

    @classmethod
    def parseAction(
        cls, raw: Mapping[str, Any], source_rel: str = ""
    ) -> Dict[str, Any]:
        """Normalize one Scheduled Action mapping into canonical schema dict."""
        title = cls._normText(
            raw.get("title") or raw.get("name") or raw.get("displayName") or "Untitled Action"
        )
        prompt = cls._normText(
            raw.get("prompt")
            or raw.get("instructions")
            or raw.get("query")
            or raw.get("body")
            or ""
        )
        cron = cls._normText(raw.get("cron") or raw.get("cron_expression") or raw.get("rrule"))
        cadence_raw = (
            raw.get("cadence")
            or raw.get("schedule")
            or raw.get("recurrence")
            or raw.get("frequency")
            or (f"cron:{cron}" if cron else "")
        )
        cadence = cls.normCadence(cadence_raw)
        tz = cls._normText(raw.get("timezone") or raw.get("time_zone") or raw.get("tz") or "UTC")
        enabled_raw = raw.get("enabled")
        if enabled_raw is None:
            enabled_raw = raw.get("active")
        if enabled_raw is None:
            enabled_raw = raw.get("status")
        enabled = cls._normBool(enabled_raw, default=True)

        raw_id = cls._normText(raw.get("id") or raw.get("action_id") or raw.get("actionId"))
        slug = cls._SLUG_RE.sub("_", (raw_id or title).lower()).strip("_")
        eid = f"{cls.KIND_SCHEDULE}:{slug[:48]}" if slug else (
            f"{cls.KIND_SCHEDULE}:{cls.contentHash(f'{title}:{prompt}')[:12]}"
        )
        fp_src = f"{title}\n{cadence}\n{cron}\n{tz}\n{enabled}\n{prompt}"
        return {
            "entity_id": eid,
            "kind": cls.KIND_SCHEDULE,
            "name": title,
            "title": title,
            "prompt": prompt,
            "instructions": prompt,
            "cadence": cadence,
            "cron": cron,
            "timezone": tz,
            "enabled": enabled,
            "next_run_at": cls._extractTs(
                raw, ("next_run_at", "nextRunAt", "nextRunTime", "next_run")
            ),
            "updated_at": cls._extractTs(
                raw,
                ("updated_at", "updatedAt", "updateTime", "created_at", "createdAt", "timestamp"),
            ),
            "content_sha256": cls.contentHash(fp_src),
            "source_rel": str(source_rel or ""),
        }

    @classmethod
    def _parseText(cls, text: str, rel_path: str) -> List[Dict[str, Any]]:
        """Parse a Markdown or key-value text Scheduled Action file."""
        clean = cls._normText(text)
        if not clean:
            return []
        meta: Dict[str, Any] = {}
        body_lines: List[str] = []
        in_body = False
        for ln in clean.splitlines():
            s = ln.strip()
            if not in_body and s.startswith("#"):
                meta.setdefault("title", s.lstrip("# ").strip())
                continue
            if not in_body:
                m = cls._KV_RE.match(s)
                if m and m.group(1).strip().lower().replace(" ", "_") in (
                    "id",
                    "title",
                    "name",
                    "cadence",
                    "schedule",
                    "cron",
                    "timezone",
                    "tz",
                    "enabled",
                    "status",
                    "updated_at",
                    "next_run_at",
                ):
                    key = m.group(1).strip().lower().replace(" ", "_")
                    meta[key] = m.group(2).strip()
                    continue
                if s == "":
                    if meta:
                        in_body = True
                    continue
                in_body = True
            body_lines.append(ln)
        if body_lines:
            meta["prompt"] = "\n".join(body_lines).strip()
        meta.setdefault("title", Path(rel_path).stem if rel_path else "Untitled Action")
        return [cls.parseAction(meta, source_rel=rel_path)]

    @classmethod
    def parseFile(
        cls, file_path: str | Path, rel_path: str = ""
    ) -> List[Dict[str, Any]]:
        """Parse one Scheduled Actions JSON, Markdown, or text file."""
        fp = Path(file_path)
        if not fp.is_file() or fp.suffix.lower() not in cls.SUPPORTED_EXTS:
            return []
        eff_rel = rel_path or fp.name
        raw_text = fp.read_text(encoding="utf-8", errors="replace")
        if fp.suffix.lower() == ".json":
            try:
                data = json.loads(raw_text)
            except ValueError:
                return []
            items: List[Mapping[str, Any]] = []
            if isinstance(data, list):
                items = [x for x in data if isinstance(x, Mapping)]
            elif isinstance(data, Mapping):
                for key in ("scheduled_actions", "scheduledActions", "actions", "schedules", "items"):
                    if isinstance(data.get(key), list):
                        items = [x for x in data[key] if isinstance(x, Mapping)]
                        break
                if not items and any(k in data for k in ("prompt", "cadence", "schedule", "cron")):
                    items = [data]
            return [cls.parseAction(it, source_rel=eff_rel) for it in items]
        return cls._parseText(raw_text, eff_rel)

    @classmethod
    def parseDir(cls, gemini_dir: str | Path) -> List[Dict[str, Any]]:
        """Recursively parse Scheduled Action files under Takeout/Gemini."""
        root = Path(gemini_dir)
        if not root.is_dir():
            return []
        actions: List[Dict[str, Any]] = []
        for fp in sorted(root.rglob("*"), key=lambda p: p.as_posix()):
            if not fp.is_file() or fp.name.startswith("."):
                continue
            rel = fp.relative_to(root).as_posix()
            if not cls.isScheduleFile(rel):
                continue
            actions.extend(cls.parseFile(fp, rel_path=rel))
        actions.sort(key=lambda a: (a["entity_id"], a["source_rel"]))
        return actions
