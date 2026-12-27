"""Canonical 12-field Entry codec and CharIndices 0..11 list bridge."""

import datetime
import re
from typing import Any, Dict, List, Mapping, Sequence, Tuple, Union
from zoneinfo import ZoneInfo

from .EventSchema import EventSchema


class EntryCodec:
    """Converts between 25-field QsEvent dicts and 12-field Entry lists."""

    CHAR_INDICES: Tuple[str, ...] = (
        "@",
        ":",
        "%",
        "1",
        "2",
        "$",
        "#",
        "<",
        ",",
        ">",
        ".",
        "&",
    )
    FIELD_NAMES: Tuple[str, ...] = (
        "date",
        "duration",
        "stream",
        "account",
        "subaccount",
        "text",
        "value",
        "src",
        "src2",
        "dest",
        "dest2",
        "url",
    )
    CHAR_TO_INDEX: Dict[str, int] = {
        ch: idx for idx, ch in enumerate(CHAR_INDICES)
    }
    CHAR_TO_FIELD: Dict[str, str] = dict(zip(CHAR_INDICES, FIELD_NAMES))
    FIELD_TO_INDEX: Dict[str, int] = {
        name: idx for idx, name in enumerate(FIELD_NAMES)
    }
    DEFAULT_TZ: str = "UTC"

    _COMPACT_ISO_RE = re.compile(
        r"^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})(?:\.(\d{1,3}))?$"
    )
    _UNESCAPE_MAP: Dict[str, str] = {"n": "\n", "r": "\r", "\\": "\\"}

    @classmethod
    def _resolveZone(cls, tz: str) -> datetime.tzinfo:
        """Resolve an IANA timezone name or UTC into a tzinfo object."""
        clean = str(tz or cls.DEFAULT_TZ).strip() or cls.DEFAULT_TZ
        if clean.upper() in ("UTC", "Z"):
            return datetime.timezone.utc
        return ZoneInfo(clean)

    @classmethod
    def formatDate(cls, epoch_ms: int, tz: str = DEFAULT_TZ) -> str:
        """Format UTC epoch milliseconds as compact ISO YYYYmmddTHHMMSS[.fff]."""
        ms = int(epoch_ms or 0)
        if ms <= 0:
            return ""
        zone = cls._resolveZone(tz)
        sec, rem_ms = divmod(ms, 1000)
        dt = datetime.datetime.fromtimestamp(
            sec, tz=datetime.timezone.utc
        ).astimezone(zone)
        base = dt.strftime("%Y%m%dT%H%M%S")
        return f"{base}.{rem_ms:03d}" if rem_ms else base

    @classmethod
    def parseDate(cls, raw: str, tz: str = DEFAULT_TZ) -> int:
        """Parse compact ISO YYYYmmddTHHMMSS[.fff] into UTC epoch ms."""
        text = str(raw or "").strip()
        if not text:
            return 0
        match = cls._COMPACT_ISO_RE.match(text)
        if not match:
            raise ValueError(
                f"Invalid compact ISO date {raw!r}; expected YYYYmmddTHHMMSS[.fff]."
            )
        yr, mo, dy, hr, mn, sc = (int(match.group(i)) for i in range(1, 7))
        frac = match.group(7) or ""
        ms = int(frac.ljust(3, "0")) if frac else 0
        zone = cls._resolveZone(tz)
        dt = datetime.datetime(yr, mo, dy, hr, mn, sc, tzinfo=zone)
        return int(dt.timestamp()) * 1000 + ms

    @staticmethod
    def escapeText(text: str) -> str:
        """Escape backslashes and line breaks for single-line Entry list form."""
        raw = str(text or "")
        return (
            raw.replace("\\", "\\\\")
            .replace("\r", "\\r")
            .replace("\n", "\\n")
        )

    @classmethod
    def unescapeText(cls, text: str) -> str:
        """Reverse escapeText back into verbatim multi-line text."""
        raw = str(text or "")
        if "\\" not in raw:
            return raw
        out: List[str] = []
        idx = 0
        n = len(raw)
        while idx < n:
            ch = raw[idx]
            if ch == "\\" and idx + 1 < n and raw[idx + 1] in cls._UNESCAPE_MAP:
                out.append(cls._UNESCAPE_MAP[raw[idx + 1]])
                idx += 2
            else:
                out.append(ch)
                idx += 1
        return "".join(out)

    @staticmethod
    def joinUrls(urls: Union[str, Sequence[str], None]) -> str:
        """Normalize, deduplicate in order, and semicolon-join URLs."""
        if urls is None:
            return ""
        raw_items = urls.split(";") if isinstance(urls, str) else list(urls)
        seen = set()
        ordered: List[str] = []
        for item in raw_items:
            cleaned = str(item or "").strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                ordered.append(cleaned)
        return ";".join(ordered)

    @staticmethod
    def splitUrls(raw: str) -> List[str]:
        """Split a semicolon-joined url field into ordered non-empty URLs."""
        text = str(raw or "").strip()
        if not text:
            return []
        return [tok.strip() for tok in text.split(";") if tok.strip()]

    @staticmethod
    def coerceValues(raw: Any) -> List[float]:
        """Coerce None, scalar int/float, or numeric sequence to float list."""
        if raw is None or raw == "":
            return []
        if isinstance(raw, bool):
            raise TypeError("Entry value cannot be a boolean.")
        if isinstance(raw, (int, float)):
            return [float(raw)]
        if isinstance(raw, str):
            tok = raw.strip()
            return [float(tok)] if tok else []
        if isinstance(raw, (list, tuple)):
            out: List[float] = []
            for item in raw:
                if isinstance(item, bool):
                    raise TypeError("Entry value tuple cannot contain booleans.")
                out.append(float(item))
            return out
        raise TypeError(f"Unsupported Entry value type: {type(raw).__name__}")

    @classmethod
    def _packValue(cls, values: Sequence[float]) -> Any:
        """Convert packed repeated double list to None, float, or float tuple."""
        if not values:
            return None
        if len(values) == 1:
            return float(values[0])
        return tuple(float(v) for v in values)

    @classmethod
    def _effectiveDuration(cls, ev: Mapping[str, Any]) -> int:
        """Resolve integer duration_sec from explicit field or start/end span."""
        dur = int(ev.get("duration_sec") or 0)
        if dur != 0:
            return dur
        start_ms = int(ev.get("start_epoch_ms") or 0)
        end_ms = int(ev.get("end_epoch_ms") or 0)
        if start_ms > 0 and end_ms > start_ms:
            return int(round((end_ms - start_ms) / 1000.0))
        return 0

    @classmethod
    def toEntryDict(
        cls, event: Mapping[str, Any], tz: str = DEFAULT_TZ
    ) -> Dict[str, Any]:
        """Project a canonical QsEvent mapping into a 12-field Entry dict."""
        ev = EventSchema.normalizeEvent(event)
        return {
            "date": cls.formatDate(ev["start_epoch_ms"], tz=tz),
            "duration": cls._effectiveDuration(ev),
            "stream": ev["stream"],
            "account": ev["account"],
            "subaccount": ev["subaccount"],
            "text": ev["text_body"],
            "value": cls._packValue(ev["values"]),
            "src": ev["src"],
            "src2": ev["src2"],
            "dest": ev["dest"],
            "dest2": ev["dest2"],
            "url": cls.joinUrls(ev["url"]),
        }

    @classmethod
    def fromEntryDict(
        cls,
        entry: Mapping[str, Any],
        tz: str = DEFAULT_TZ,
        *,
        event_kind: str = "",
        event_id: str = "",
    ) -> Dict[str, Any]:
        """Build a canonical 25-field QsEvent dict from a 12-field Entry dict."""
        if not isinstance(entry, Mapping):
            raise TypeError("Entry input must be a mapping.")
        start_ms = cls.parseDate(str(entry.get("date") or ""), tz=tz)
        raw_dur = entry.get("duration")
        dur_sec = int(raw_dur) if raw_dur not in (None, "") else 0
        end_ms = (
            start_ms + dur_sec * 1000
            if start_ms > 0 and dur_sec > 0
            else start_ms
        )
        date_ymd = ""
        if start_ms > 0:
            zone = cls._resolveZone(tz)
            dt = datetime.datetime.fromtimestamp(
                start_ms / 1000.0, tz=datetime.timezone.utc
            ).astimezone(zone)
            date_ymd = dt.strftime("%Y-%m-%d")
        return EventSchema.normalizeEvent(
            {
                "event_id": str(event_id or ""),
                "event_kind": str(event_kind or ""),
                "stream": str(entry.get("stream") or ""),
                "account": str(entry.get("account") or ""),
                "subaccount": str(entry.get("subaccount") or ""),
                "start_epoch_ms": start_ms,
                "end_epoch_ms": end_ms,
                "duration_sec": dur_sec,
                "date_ymd": date_ymd,
                "text_body": str(entry.get("text") or ""),
                "values": cls.coerceValues(entry.get("value")),
                "src": str(entry.get("src") or ""),
                "src2": str(entry.get("src2") or ""),
                "dest": str(entry.get("dest") or ""),
                "dest2": str(entry.get("dest2") or ""),
                "url": cls.joinUrls(entry.get("url")),
            }
        )

    @classmethod
    def toList(
        cls, event: Mapping[str, Any], tz: str = DEFAULT_TZ
    ) -> List[Any]:
        """Project a QsEvent dict into a 12-element CharIndices 0..11 list."""
        ed = cls.toEntryDict(event, tz=tz)
        return [
            ed["date"],
            ed["duration"],
            ed["stream"],
            ed["account"],
            ed["subaccount"],
            cls.escapeText(ed["text"]),
            ed["value"],
            ed["src"],
            ed["src2"],
            ed["dest"],
            ed["dest2"],
            ed["url"],
        ]

    @classmethod
    def fromList(
        cls,
        items: Sequence[Any],
        tz: str = DEFAULT_TZ,
        *,
        event_kind: str = "",
        event_id: str = "",
    ) -> Dict[str, Any]:
        """Parse a 12-element CharIndices 0..11 list into a canonical QsEvent."""
        if not isinstance(items, (list, tuple)) or len(items) != len(cls.CHAR_INDICES):
            raise ValueError(
                f"Entry list must have exactly {len(cls.CHAR_INDICES)} elements."
            )
        entry = {
            "date": str(items[0] or ""),
            "duration": items[1],
            "stream": str(items[2] or ""),
            "account": str(items[3] or ""),
            "subaccount": str(items[4] or ""),
            "text": cls.unescapeText(str(items[5] or "")),
            "value": items[6],
            "src": str(items[7] or ""),
            "src2": str(items[8] or ""),
            "dest": str(items[9] or ""),
            "dest2": str(items[10] or ""),
            "url": str(items[11] or ""),
        }
        return cls.fromEntryDict(
            entry, tz=tz, event_kind=event_kind, event_id=event_id
        )
