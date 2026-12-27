"""Bounded-memory parser and redactor for Chrome Takeout metadata JSON."""

import hashlib
import io
import json
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, TextIO, Tuple

from mxy.qs.streams import chrome  # UrlScrubber


class ChromeMetaParser:
    """Parses Extensions.json and SyncSettings.json with pre-hash scrubbing."""

    EXTENSIONS_FILE = "Extensions.json"
    SYNC_SETTINGS_FILE = "SyncSettings.json"
    KIND_EXTENSION = "chrome_extension"
    KIND_SETTING = "chrome_setting"
    REDACTED_VALUE = "[REDACTED]"
    DEFAULT_MAX_BYTES = 32 * 1024 * 1024

    _SENSITIVE_TOKENS: Tuple[str, ...] = (
        "token",
        "secret",
        "password",
        "passwd",
        "pwd",
        "cookie",
        "credential",
        "oauth",
        "auth",
        "session",
        "jwt",
        "csrf",
        "api_key",
        "apikey",
        "private_key",
        "access_key",
        "bearer",
        "signature",
        "rapt",
        "sidt",
        "osidt",
    )
    _URL_SCHEMES: Tuple[str, ...] = ("http://", "https://", "chrome://")

    @classmethod
    def findMetaFiles(cls, chrome_dir: Path) -> Dict[str, Optional[Path]]:
        """Locate Extensions.json and SyncSettings.json inside chrome_dir."""
        root = Path(chrome_dir)
        ext_p = root / cls.EXTENSIONS_FILE
        sync_p = root / cls.SYNC_SETTINGS_FILE
        return {
            "extensions": ext_p if ext_p.is_file() else None,
            "sync_settings": sync_p if sync_p.is_file() else None,
        }

    @classmethod
    def isSensitiveKey(cls, key: str) -> bool:
        """Return True when a preference or setting key may hold secrets."""
        cleaned = str(key or "").strip().lower()
        if not cleaned:
            return False
        return any(tok in cleaned for tok in cls._SENSITIVE_TOKENS)

    @classmethod
    def _scrubString(cls, text: str) -> Tuple[str, int]:
        """Scrub embedded URL strings via UrlScrubber while keeping plain text."""
        stripped = text.strip()
        lower = stripped.lower()
        if any(lower.startswith(prefix) for prefix in cls._URL_SCHEMES):
            res = chrome.UrlScrubber.scrubUrl(stripped)
            return res["url"], int(res["redacted_count"])
        return text, 0

    @classmethod
    def scrubValue(cls, value: Any, key: str = "") -> Tuple[Any, int]:
        """Recursively redact sensitive keys and scrub embedded URL values."""
        if key and cls.isSensitiveKey(key):
            return cls.REDACTED_VALUE, 1
        if isinstance(value, Mapping):
            clean_map: Dict[str, Any] = {}
            total = 0
            for raw_k, raw_v in value.items():
                k_str = str(raw_k)
                if cls.isSensitiveKey(k_str):
                    clean_map[k_str] = cls.REDACTED_VALUE
                    total += 1
                else:
                    sub_v, sub_cnt = cls.scrubValue(raw_v)
                    clean_map[k_str] = sub_v
                    total += sub_cnt
            return clean_map, total
        if isinstance(value, list):
            clean_list: List[Any] = []
            total = 0
            for item in value:
                sub_v, sub_cnt = cls.scrubValue(item)
                clean_list.append(sub_v)
                total += sub_cnt
            return clean_list, total
        if isinstance(value, str):
            return cls._scrubString(value)
        return value, 0

    @classmethod
    def _digestPayload(cls, payload: Mapping[str, Any]) -> str:
        """Compute deterministic SHA-256 hex digest over canonical JSON."""
        raw = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @classmethod
    def normExtension(
        cls,
        raw: Mapping[str, Any],
        *,
        account: str = "",
        source_file: str = EXTENSIONS_FILE,
    ) -> Optional[Dict[str, Any]]:
        """Normalize one Extensions.json entry and scrub update_url."""
        if not isinstance(raw, Mapping):
            return None
        ext_id = str(raw.get("id") or "").strip()
        name = " ".join(str(raw.get("name") or "").split())
        if not ext_id and not name:
            return None
        version = str(raw.get("version") or "").strip()
        enabled = bool(raw.get("enabled", True))
        incognito = bool(raw.get("incognito_enabled", False))
        raw_url = str(raw.get("update_url") or "").strip()
        redacted = 0
        update_url = ""
        if raw_url:
            sc = chrome.UrlScrubber.scrubUrl(raw_url)
            update_url = sc["url"]
            redacted += int(sc["redacted_count"])
        reasons_raw = raw.get("disable_reasons")
        reasons = (
            [str(r).strip() for r in reasons_raw if str(r).strip()]
            if isinstance(reasons_raw, list)
            else []
        )
        digest = cls._digestPayload(
            {
                "disable_reasons": reasons,
                "enabled": enabled,
                "id": ext_id,
                "incognito_enabled": incognito,
                "name": name,
                "update_url": update_url,
                "version": version,
            }
        )
        return {
            "record_kind": cls.KIND_EXTENSION,
            "account": str(account or "").strip(),
            "source_file": str(source_file or cls.EXTENSIONS_FILE).strip(),
            "extension_id": ext_id,
            "name": name,
            "version": version,
            "enabled": enabled,
            "incognito_enabled": incognito,
            "disable_reasons": reasons,
            "update_url": update_url,
            "redacted_count": redacted,
            "content_sha256": digest,
            "event_id": f"tko_che_{digest[:16]}",
        }

    @classmethod
    def normSetting(
        cls,
        section: str,
        raw: Any,
        *,
        account: str = "",
        source_file: str = SYNC_SETTINGS_FILE,
        setting_key: str = "",
    ) -> Optional[Dict[str, Any]]:
        """Normalize and redact one SyncSettings.json entry before hashing."""
        sec_clean = " ".join(str(section or "general").split()).lower()
        if isinstance(raw, Mapping):
            key = str(
                setting_key
                or raw.get("name")
                or raw.get("short_name")
                or raw.get("keyword")
                or raw.get("id")
                or ""
            ).strip()
            if "value" in raw and len(raw) <= 3 and "name" in raw:
                val, red_cnt = cls.scrubValue(raw.get("value"), key=key)
            else:
                val, red_cnt = cls.scrubValue(raw)
                if key and cls.isSensitiveKey(key):
                    val = cls.REDACTED_VALUE
                    red_cnt = max(red_cnt, 1)
        else:
            key = str(setting_key or "").strip()
            val, red_cnt = cls.scrubValue(raw, key=key)
        if not key and (val is None or val == "" or val == {}):
            return None
        digest = cls._digestPayload(
            {"key": key, "section": sec_clean, "value": val}
        )
        return {
            "record_kind": cls.KIND_SETTING,
            "account": str(account or "").strip(),
            "source_file": str(source_file or cls.SYNC_SETTINGS_FILE).strip(),
            "section": sec_clean,
            "setting_key": key,
            "value": val,
            "redacted_count": red_cnt,
            "content_sha256": digest,
            "event_id": f"tko_chs_{digest[:16]}",
        }

    @classmethod
    def _readBoundedJson(
        cls,
        path: str | Path,
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> Any:
        """Read UTF-8 JSON file with BOM stripping and max-bytes ceiling."""
        target = Path(path)
        if not target.is_file():
            raise FileNotFoundError(f"Chrome metadata file not found: {target}")
        limit = max(1, int(max_bytes))
        size = target.stat().st_size
        if size > limit:
            raise ValueError(
                f"{target.name} ({size} B) exceeds max_bytes ({limit} B)."
            )
        text = target.read_text(encoding="utf-8")
        if text.startswith("\ufeff"):
            text = text[1:]
        if not text.strip():
            return {}
        return json.loads(text)

    @classmethod
    def iterExtensions(
        cls,
        stream: TextIO,
        *,
        account: str = "",
        source_file: str = EXTENSIONS_FILE,
    ) -> Iterator[Dict[str, Any]]:
        """Yield normalized extension records from a JSON text stream."""
        text = stream.read()
        if text.startswith("\ufeff"):
            text = text[1:]
        if not text.strip():
            return
        doc = json.loads(text)
        if isinstance(doc, list):
            items = doc
        elif isinstance(doc, Mapping):
            raw_list = doc.get("Extensions")
            if raw_list is None:
                raw_list = doc.get("extensions", [])
            if not isinstance(raw_list, list):
                raise ValueError("Extensions.json must contain a list.")
            items = raw_list
        else:
            raise ValueError("Extensions.json root must be object or array.")
        for entry in items:
            norm = cls.normExtension(
                entry, account=account, source_file=source_file
            )
            if norm is not None:
                yield norm

    @classmethod
    def iterSyncSettings(
        cls,
        stream: TextIO,
        *,
        account: str = "",
        source_file: str = SYNC_SETTINGS_FILE,
    ) -> Iterator[Dict[str, Any]]:
        """Yield redacted SyncSettings records from a JSON text stream."""
        text = stream.read()
        if text.startswith("\ufeff"):
            text = text[1:]
        if not text.strip():
            return
        doc = json.loads(text)
        if isinstance(doc, list):
            for entry in doc:
                norm = cls.normSetting(
                    "general", entry, account=account, source_file=source_file
                )
                if norm is not None:
                    yield norm
            return
        if not isinstance(doc, Mapping):
            raise ValueError("SyncSettings.json root must be object or array.")
        for section, payload in sorted(doc.items()):
            if isinstance(payload, list):
                for entry in payload:
                    norm = cls.normSetting(
                        section, entry, account=account, source_file=source_file
                    )
                    if norm is not None:
                        yield norm
            elif isinstance(payload, Mapping):
                for key, val in sorted(payload.items()):
                    norm = cls.normSetting(
                        section,
                        val,
                        account=account,
                        source_file=source_file,
                        setting_key=str(key),
                    )
                    if norm is not None:
                        yield norm
            else:
                norm = cls.normSetting(
                    section,
                    payload,
                    account=account,
                    source_file=source_file,
                    setting_key=str(section),
                )
                if norm is not None:
                    yield norm

    @classmethod
    def parseExtensions(
        cls,
        path: str | Path,
        *,
        account: str = "",
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> List[Dict[str, Any]]:
        """Parse Extensions.json on disk into normalized extension records."""
        doc = cls._readBoundedJson(path, max_bytes=max_bytes)
        buf = io.StringIO(json.dumps(doc))
        return list(
            cls.iterExtensions(
                buf, account=account, source_file=Path(path).name
            )
        )

    @classmethod
    def parseSyncSettings(
        cls,
        path: str | Path,
        *,
        account: str = "",
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> List[Dict[str, Any]]:
        """Parse SyncSettings.json on disk into redacted setting records."""
        doc = cls._readBoundedJson(path, max_bytes=max_bytes)
        buf = io.StringIO(json.dumps(doc))
        return list(
            cls.iterSyncSettings(
                buf, account=account, source_file=Path(path).name
            )
        )
