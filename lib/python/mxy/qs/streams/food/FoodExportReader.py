"""Zero-coupling reader and validator for MetaFood JSONL export streams."""

import datetime
import gzip
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class FoodExportReader:
    """Parses plain or gzipped MetaFood JSONL exports into normalized dicts."""

    DEFAULT_TZ: str = "America/Edmonton"
    DEFAULT_SCOPE: str = "default"
    VALID_KINDS = frozenset({"food_meal", "food_day"})
    _DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    _TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")
    _SHA_RE = re.compile(r"^[0-9a-f]{64}$")

    @classmethod
    def normScope(cls, raw_scope: Optional[str]) -> str:
        """Normalize an optional scope/account token into a safe slug."""
        cleaned = str(raw_scope or "").strip()
        if not cleaned:
            return cls.DEFAULT_SCOPE
        safe = re.sub(r"[^a-zA-Z0-9._@-]+", "_", cleaned).strip("_")
        if not safe or safe in (".", ".."):
            return cls.DEFAULT_SCOPE
        return safe

    @classmethod
    def toUtcIso(
        cls,
        date_ymd: str,
        time_hm: Optional[str] = None,
        tz: str = DEFAULT_TZ,
    ) -> Tuple[str, int]:
        """Convert local date_ymd and HH:MM to UTC ISO-8601 and epoch ms."""
        ymd = str(date_ymd or "").strip()
        if not cls._DATE_RE.match(ymd):
            raise ValueError(f"Invalid date_ymd {date_ymd!r}; expected YYYY-MM-DD.")
        try:
            zone = ZoneInfo(str(tz or cls.DEFAULT_TZ).strip() or cls.DEFAULT_TZ)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unknown IANA timezone: {tz!r}") from exc

        hh, mm = 12, 0
        raw_t = str(time_hm or "").strip()
        if raw_t:
            m_t = cls._TIME_RE.match(raw_t)
            if not m_t:
                raise ValueError(f"Invalid time_hm {time_hm!r}; expected HH:MM.")
            hh, mm = int(m_t.group(1)), int(m_t.group(2))
            if not (0 <= hh <= 23 and 0 <= mm <= 59):
                raise ValueError(f"Out-of-range time_hm {time_hm!r}.")

        year, month, day = (int(p) for p in ymd.split("-"))
        local_dt = datetime.datetime(year, month, day, hh, mm, 0, tzinfo=zone)
        utc_dt = local_dt.astimezone(datetime.timezone.utc)
        iso_str = utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        epoch_ms = int(round(utc_dt.timestamp() * 1000.0))
        return iso_str, epoch_ms

    @classmethod
    def _resolveSha(cls, raw: Mapping[str, Any]) -> str:
        """Return existing 64-hex content_sha256 or compute canonical SHA-256."""
        existing = str(raw.get("content_sha256") or "").strip().lower()
        if cls._SHA_RE.match(existing):
            return existing
        base = {k: v for k, v in raw.items() if k != "content_sha256"}
        canon = json.dumps(
            base, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        )
        return hashlib.sha256(canon.encode("utf-8")).hexdigest()

    @classmethod
    def parseLine(
        cls,
        raw_line: str,
        *,
        tz: str = DEFAULT_TZ,
        default_scope: str = DEFAULT_SCOPE,
        source_file: str = "",
        line_no: int = 0,
    ) -> Optional[Dict[str, Any]]:
        """Validate and normalize one MetaFood JSONL export line."""
        text = str(raw_line or "").strip()
        if not text:
            return None
        try:
            raw = json.loads(text)
        except ValueError as exc:
            raise ValueError(f"Malformed JSONL record: {exc}") from exc
        if not isinstance(raw, Mapping):
            raise ValueError("Expected JSON object per JSONL line.")

        kind = str(raw.get("record_kind") or "").strip().lower()
        if kind not in cls.VALID_KINDS:
            raise ValueError(
                f"Unsupported record_kind {kind!r}; expected {sorted(cls.VALID_KINDS)}."
            )
        ymd = str(raw.get("date_ymd") or "").strip()
        default_hm = "23:59" if kind == "food_day" else "12:00"
        time_hm = str(raw.get("time_hm") or default_hm).strip() or default_hm
        utc_iso, epoch_ms = cls.toUtcIso(ymd, time_hm, tz=tz)
        scope = cls.normScope(str(raw.get("scope") or default_scope))
        sha = cls._resolveSha(raw)
        meal_name = str(
            raw.get("meal_name")
            or ("daily_total" if kind == "food_day" else "meal")
        ).strip()
        logical_id = str(raw.get("logical_id") or "").strip() or (
            f"food:{scope}:{ymd}:{meal_name}:{sha[:8]}"
        )
        totals_raw = raw.get("totals")
        totals = (
            {str(k): round(float(v or 0.0), 4) for k, v in totals_raw.items()}
            if isinstance(totals_raw, Mapping)
            else {}
        )
        items_raw = raw.get("items")
        items = (
            [dict(it) for it in items_raw if isinstance(it, Mapping)]
            if isinstance(items_raw, list)
            else []
        )
        notes = [str(n) for n in (raw.get("notes") or ()) if str(n).strip()]
        unresolved = [
            str(u) for u in (raw.get("unresolved") or ()) if str(u).strip()
        ]
        return {
            "schema_version": int(raw.get("schema_version") or 1),
            "record_kind": kind,
            "scope": scope,
            "date_ymd": ymd,
            "time_hm": time_hm,
            "timestamp_utc": utc_iso,
            "epoch_ms": epoch_ms,
            "tz_assumed": str(tz or cls.DEFAULT_TZ),
            "meal_name": meal_name,
            "location": str(raw.get("location") or "").strip(),
            "notes": notes,
            "total_grams": round(float(raw.get("total_grams") or 0.0), 2),
            "meal_count": int(raw.get("meal_count") or 0),
            "totals": totals,
            "items": items,
            "unresolved": unresolved,
            "logical_id": logical_id,
            "content_sha256": sha,
            "source_file": str(source_file or ""),
            "line_no": int(line_no or 0),
        }

    @classmethod
    def readFromOffset(
        cls,
        file_path: str | Path,
        *,
        start_offset: int = 0,
        start_line: int = 1,
        tz: str = DEFAULT_TZ,
        scope_filter: str = "",
    ) -> Dict[str, Any]:
        """Read JSONL or JSONL.GZ records from byte offset skipping bad lines."""
        fp = Path(file_path).expanduser().resolve()
        is_gz = fp.name.endswith(".gz")
        filt = cls.normScope(scope_filter).lower() if str(scope_filter or "").strip() else ""
        records: List[Dict[str, Any]] = []
        lines_read = 0
        malformed = 0
        filtered = 0
        line_no = 0 if is_gz else max(0, int(start_line) - 1)

        if is_gz:
            with gzip.open(fp, "rb") as fh:
                for raw_b in fh:
                    line_no += 1
                    lines_read += 1
                    try:
                        rec = cls.parseLine(
                            raw_b.decode("utf-8", errors="replace"),
                            tz=tz,
                            source_file=str(fp),
                            line_no=line_no,
                        )
                    except ValueError:
                        malformed += 1
                        continue
                    if rec is None:
                        continue
                    if filt and rec["scope"].lower() != filt:
                        filtered += 1
                        continue
                    records.append(rec)
            end_offset = int(fp.stat().st_size)
        else:
            with fp.open("rb") as fh:
                fh.seek(max(0, int(start_offset)))
                for raw_b in fh:
                    line_no += 1
                    lines_read += 1
                    try:
                        rec = cls.parseLine(
                            raw_b.decode("utf-8", errors="replace"),
                            tz=tz,
                            source_file=str(fp),
                            line_no=line_no,
                        )
                    except ValueError:
                        malformed += 1
                        continue
                    if rec is None:
                        continue
                    if filt and rec["scope"].lower() != filt:
                        filtered += 1
                        continue
                    records.append(rec)
                end_offset = int(fh.tell())

        return {
            "records": records,
            "end_offset": end_offset,
            "line_number": line_no,
            "lines_read": lines_read,
            "malformed_lines": malformed,
            "filtered_out": filtered,
        }

    @classmethod
    def readFile(
        cls,
        file_path: str | Path,
        *,
        tz: str = DEFAULT_TZ,
        scope_filter: str = "",
    ) -> List[Dict[str, Any]]:
        """Read all validated MetaFood export records from file_path."""
        return cls.readFromOffset(
            file_path, tz=tz, scope_filter=scope_filter
        )["records"]

    @classmethod
    def discoverFiles(cls, sources: Sequence[str | Path]) -> List[Path]:
        """Discover sorted unique *.jsonl and *.jsonl.gz files across sources."""
        found: List[Path] = []
        seen = set()
        for raw_src in sources:
            p = Path(raw_src).expanduser()
            if not p.exists():
                continue
            cands = (
                [p]
                if p.is_file()
                else sorted(
                    c
                    for c in p.rglob("*")
                    if c.is_file()
                    and not c.name.startswith(".")
                    and (c.name.endswith(".jsonl") or c.name.endswith(".jsonl.gz"))
                )
            )
            for cand in cands:
                res = cand.resolve()
                if res not in seen:
                    seen.add(res)
                    found.append(res)
        return sorted(found, key=lambda item: str(item))
