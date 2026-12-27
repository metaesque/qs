"""Parser converting Org-mode daily-<year>.org journals into QS records."""

import datetime
import hashlib
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

from mxy.qs import proto, streams  # EntryCodec, HostLayout


class OrgDayParser:
    """Parses '* Days' sections of Org daily journals into structured records."""

    STREAM_NAME: str = "journal"
    DEFAULT_SCOPE: str = "default"
    DEFAULT_TZ: str = streams.HostLayout.DEFAULT_TZ

    _DAYS_HEADING_RE = re.compile(r"^\*\s+Days\s*$")
    _TOP_HEADING_RE = re.compile(r"^\*\s+")
    _DAY_HEADING_RE = re.compile(
        r"^\*\*\s+([A-Za-z]{2,9})\s+(\d{4}-\d{2}-\d{2})\b"
    )
    _TOPIC_RE = re.compile(r"^-\s+(.*)$")
    _SUBTOPIC_RE = re.compile(r"^  -\s+(.*)$")
    _CLOCK_RE = re.compile(
        r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?"
        r"(?:\s*[-–]\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?)?"
        r"(?=[\s,:;\-–]|$)",
        re.IGNORECASE,
    )
    _URL_TOKEN_RE = re.compile(
        r"\[\[(https?://[^\]\s]+)\](?:\[[^\]]*\])?\]|"
        r"(https?://[^\s<>\"'\[\]]+)"
    )

    @classmethod
    def normScope(cls, raw: Optional[str]) -> str:
        """Normalize an account/scope label to a safe non-empty token."""
        cleaned = str(raw or "").strip()
        return cleaned if cleaned else cls.DEFAULT_SCOPE

    @classmethod
    def _cleanUrl(cls, raw: str) -> str:
        """Strip trailing sentence punctuation while keeping balanced parens."""
        url = str(raw or "").strip()
        while url and url[-1] in ".,;:!?'\"":
            url = url[:-1]
        while url.endswith(")") and url.count(")") > url.count("("):
            url = url[:-1]
        return url

    @classmethod
    def extractUrls(cls, *texts: str) -> List[str]:
        """Extract deduplicated http(s) URLs in order across text fragments."""
        found: List[str] = []
        for text in texts:
            raw = str(text or "")
            if "http" not in raw:
                continue
            for match in cls._URL_TOKEN_RE.finditer(raw):
                u = cls._cleanUrl(match.group(1) or match.group(2) or "")
                if u:
                    found.append(u)
        joined = proto.EntryCodec.joinUrls(found)
        return proto.EntryCodec.splitUrls(joined)

    @staticmethod
    def _to24Hour(hour: int, minute: int, meridiem: str) -> Optional[Tuple[int, int]]:
        """Convert parsed hour/minute and optional am/pm into 24-hour (h, m)."""
        if minute < 0 or minute > 59:
            return None
        mer = meridiem.lower()
        if mer:
            if hour < 1 or hour > 12:
                return None
            if mer == "am":
                hour = 0 if hour == 12 else hour
            else:
                hour = 12 if hour == 12 else hour + 12
            return hour, minute
        if hour < 0 or hour > 23:
            return None
        return hour, minute

    @classmethod
    def parseClockTime(cls, text: str) -> Tuple[Optional[Tuple[int, int]], int]:
        """Parse optional leading clock time or range into ((h, m), dur_sec)."""
        raw = str(text or "").strip()
        match = cls._CLOCK_RE.match(raw)
        if not match:
            return None, 0
        h1_s, m1_s, mer1, h2_s, m2_s, mer2 = match.groups()
        if m1_s is None and not mer1:
            return None, 0
        eff_mer1 = mer1 or (mer2 if (h2_s and not mer1 and mer2) else "")
        start_hm = cls._to24Hour(int(h1_s), int(m1_s or 0), eff_mer1)
        if start_hm is None:
            return None, 0
        dur_sec = 0
        if h2_s is not None:
            eff_mer2 = mer2 or mer1 or ""
            end_hm = cls._to24Hour(int(h2_s), int(m2_s or 0), eff_mer2)
            if end_hm is not None:
                start_min = start_hm[0] * 60 + start_hm[1]
                end_min = end_hm[0] * 60 + end_hm[1]
                if end_min > start_min:
                    dur_sec = (end_min - start_min) * 60
        return start_hm, dur_sec

    @classmethod
    def buildTimestamp(
        cls,
        date_ymd: str,
        clock_hm: Optional[Tuple[int, int]] = None,
        tz: str = DEFAULT_TZ,
    ) -> Tuple[int, str]:
        """Resolve local date and optional (h, m) to (epoch_ms, utc_iso)."""
        yr, mo, dy = (int(tok) for tok in date_ymd.split("-"))
        hr, mn = clock_hm if clock_hm is not None else (0, 0)
        zone = streams.HostLayout.resolveZone(tz)
        local_dt = datetime.datetime(yr, mo, dy, hr, mn, 0, tzinfo=zone)
        utc_dt = local_dt.astimezone(datetime.timezone.utc)
        epoch_ms = int(utc_dt.timestamp()) * 1000
        return epoch_ms, utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _dedentDetails(lines: List[str]) -> str:
        """Trim blank edges and dedent shared leading spaces from detail lines."""
        start = 0
        end = len(lines)
        while start < end and not lines[start].strip():
            start += 1
        while end > start and not lines[end - 1].strip():
            end -= 1
        trimmed = lines[start:end]
        if not trimmed:
            return ""
        non_empty = [ln for ln in trimmed if ln.strip()]
        min_indent = min(len(ln) - len(ln.lstrip(" ")) for ln in non_empty)
        return "\n".join(
            ln[min_indent:] if len(ln) >= min_indent else "" for ln in trimmed
        )

    @classmethod
    def _makeRecord(
        cls,
        *,
        account: str,
        subaccount: str,
        source_file: str,
        date_ymd: str,
        day_abbrev: str,
        seq_index: int,
        src: str,
        src2: str,
        detail_lines: List[str],
        tz: str,
    ) -> Dict[str, Any]:
        """Build one normalized Tier-1 journal record with deterministic SHA."""
        text_body = cls._dedentDetails(detail_lines)
        urls = cls.extractUrls(src, src2, text_body)
        url_str = proto.EntryCodec.joinUrls(urls)
        clock_hm, dur_sec = cls.parseClockTime(src2) if src2 else (None, 0)
        start_ms, ts_utc = cls.buildTimestamp(date_ymd, clock_hm, tz=tz)
        end_ms = start_ms + dur_sec * 1000 if dur_sec > 0 else start_ms
        sha_src = "\x1f".join(
            [
                account,
                subaccount,
                date_ymd,
                str(seq_index),
                src,
                src2,
                text_body,
                url_str,
            ]
        )
        sha = hashlib.sha256(sha_src.encode("utf-8")).hexdigest()
        return {
            "content_sha256": sha,
            "logical_id": f"journal:{account}:{subaccount}:{date_ymd}:{seq_index:04d}",
            "stream": cls.STREAM_NAME,
            "account": account,
            "subaccount": subaccount,
            "date_ymd": date_ymd,
            "day_abbrev": day_abbrev,
            "seq_index": seq_index,
            "start_epoch_ms": start_ms,
            "end_epoch_ms": end_ms,
            "duration_sec": dur_sec,
            "timestamp_utc": ts_utc,
            "src": src,
            "src2": src2,
            "text_body": text_body,
            "url": url_str,
            "source_file": source_file,
        }

    @classmethod
    def _flushEntry(
        cls, state: Dict[str, Any], records: List[Dict[str, Any]]
    ) -> None:
        """Emit pending subtopic or topic-only entry from parser state."""
        if not state["date_ymd"] or state["topic"] is None:
            return
        if state["subtopic"] is None and state["topic_had_sub"]:
            return
        state["seq"] += 1
        records.append(
            cls._makeRecord(
                account=state["account"],
                subaccount=state["subaccount"],
                source_file=state["source_file"],
                date_ymd=state["date_ymd"],
                day_abbrev=state["day_abbrev"],
                seq_index=state["seq"],
                src=state["topic"],
                src2=state["subtopic"] or "",
                detail_lines=state["details"],
                tz=state["tz"],
            )
        )
        state["subtopic"] = None
        state["details"] = []
        state["saw_blank"] = False

    @classmethod
    def _handleBodyLine(cls, raw_line: str, state: Dict[str, Any]) -> None:
        """Route one non-heading line inside a day into topic, subtopic, or text."""
        line = raw_line.rstrip()
        if not line.strip():
            state["saw_blank"] = True
            if state["details"]:
                state["details"].append("")
            return
        indent = len(line) - len(line.lstrip(" "))
        if indent == 0:
            m_top = cls._TOPIC_RE.match(line)
            if m_top:
                cls._flushEntry(state, state["out"])
                state["topic"] = m_top.group(1).strip()
                state["topic_had_sub"] = False
                state["subtopic"] = None
                state["details"] = []
                state["saw_blank"] = False
                return
        if indent == 2:
            m_sub = cls._SUBTOPIC_RE.match(line)
            if m_sub:
                if state["subtopic"] is not None:
                    cls._flushEntry(state, state["out"])
                state["topic_had_sub"] = True
                state["subtopic"] = m_sub.group(1).strip()
                state["details"] = []
                state["saw_blank"] = False
                return
        if state["topic"] is None:
            return
        if indent in (2, 3) and not state["details"] and not state["saw_blank"]:
            piece = line.strip()
            if state["subtopic"] is not None:
                state["subtopic"] = f"{state['subtopic']} {piece}"
            else:
                state["topic"] = f"{state['topic']} {piece}"
            return
        state["details"].append(line)

    @classmethod
    def parseText(
        cls,
        text: str,
        *,
        account: str = "",
        subaccount: str = "",
        source_file: str = "",
        tz: str = DEFAULT_TZ,
    ) -> List[Dict[str, Any]]:
        """Parse Org journal text starting at '* Days' into Tier-1 records."""
        records: List[Dict[str, Any]] = []
        state: Dict[str, Any] = {
            "account": cls.normScope(account),
            "subaccount": str(subaccount or "").strip(),
            "source_file": str(source_file or "").strip(),
            "tz": str(tz or cls.DEFAULT_TZ).strip() or cls.DEFAULT_TZ,
            "date_ymd": "",
            "day_abbrev": "",
            "seq": 0,
            "topic": None,
            "topic_had_sub": False,
            "subtopic": None,
            "details": [],
            "saw_blank": False,
            "out": records,
        }
        in_days = False
        for raw_line in text.splitlines():
            if not in_days:
                if cls._DAYS_HEADING_RE.match(raw_line):
                    in_days = True
                continue
            if cls._TOP_HEADING_RE.match(raw_line):
                break
            m_day = cls._DAY_HEADING_RE.match(raw_line)
            if m_day:
                cls._flushEntry(state, records)
                state["day_abbrev"] = m_day.group(1)
                state["date_ymd"] = m_day.group(2)
                state["seq"] = 0
                state["topic"] = None
                state["topic_had_sub"] = False
                state["subtopic"] = None
                state["details"] = []
                state["saw_blank"] = False
                continue
            if state["date_ymd"]:
                cls._handleBodyLine(raw_line, state)
        cls._flushEntry(state, records)
        return records

    @classmethod
    def parseFile(
        cls,
        file_path: str | Path,
        *,
        account: str = "",
        tz: str = DEFAULT_TZ,
    ) -> List[Dict[str, Any]]:
        """Read and parse one daily-<year>.org file into Tier-1 records."""
        fp = Path(file_path).expanduser().resolve()
        eff_acct = cls.normScope(account or fp.parent.name)
        text = fp.read_text(encoding="utf-8", errors="replace")
        return cls.parseText(
            text,
            account=eff_acct,
            subaccount=fp.stem,
            source_file=fp.name,
            tz=tz,
        )
