"""O(1)-RAM streaming reader for Google Chat Takeout group_info and messages."""

import datetime
import hashlib
import io
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterator, List, Mapping, Optional, TextIO, Tuple

from mxy.qs import takeout  # ProgressReporter


class ChatStreamer:
    """Streams Takeout/Google Chat/Groups/<group_id>/messages.json in O(1) RAM."""

    GROUP_INFO_FILE = "group_info.json"
    MESSAGES_FILE = "messages.json"
    DEFAULT_CHUNK_CHARS = 262144

    _SAFE_SLUG_RE = re.compile(r"[^A-Za-z0-9_.-]+")
    _WS_COMMA_RE = re.compile(r"[\s,]+")
    _IN_STR_RUN_RE = re.compile(r'[^"\\]+')
    _OUT_STR_RUN_RE = re.compile(r'[^{}"]+')
    _LOCAL_TS_RE = re.compile(
        r"^(?:[A-Za-z]+,\s*)?"
        r"(?P<month>[A-Za-z]+)\s+(?P<day>\d{1,2}),\s+(?P<year>\d{4})\s+"
        r"(?:at\s+)?(?P<hour>\d{1,2}):(?P<minute>\d{2}):(?P<second>\d{2})"
        r"(?:\s*(?P<ampm>AM|PM))?"
        r"(?:\s+(?P<tz>[A-Za-z0-9_:+/-]+))?$",
        re.IGNORECASE,
    )
    _TZ_OFFSETS: Dict[str, int] = {
        "UTC": 0,
        "GMT": 0,
        "Z": 0,
        "EST": -5,
        "EDT": -4,
        "CST": -6,
        "CDT": -5,
        "MST": -7,
        "MDT": -6,
        "PST": -8,
        "PDT": -7,
    }

    @classmethod
    def groupSlug(cls, group_id: str) -> str:
        """Sanitize a Google Chat group directory name into a safe ASCII slug."""
        cleaned = cls._SAFE_SLUG_RE.sub(
            "_", str(group_id or "").strip()
        ).strip("._")
        if not cleaned:
            raise ValueError(f"Invalid empty group_id: {group_id!r}")
        return cleaned[:96].lower()

    @classmethod
    def _resolveTz(cls, tz_token: Optional[str]) -> datetime.timezone:
        """Resolve a timezone abbreviation or numeric offset into tzinfo."""
        raw = str(tz_token or "UTC").strip().upper()
        if raw in cls._TZ_OFFSETS:
            return datetime.timezone(datetime.timedelta(hours=cls._TZ_OFFSETS[raw]))
        m = re.match(r"^(?:UTC|GMT)?([+-])(\d{2}):?(\d{2})$", raw)
        if m:
            sign = 1 if m.group(1) == "+" else -1
            delta = datetime.timedelta(
                hours=int(m.group(2)), minutes=int(m.group(3))
            )
            return datetime.timezone(sign * delta)
        return datetime.timezone.utc

    @classmethod
    def parseTimestamp(cls, raw_ts: Any) -> Dict[str, Any]:
        """Parse localized Google Chat or ISO-8601 UTC dates into epoch ms."""
        raw = str(raw_ts or "").replace("\u202f", " ").replace("\u00a0", " ").strip()
        if not raw:
            return {
                "timestamp_epoch_ms": 0,
                "timestamp_utc": "",
                "date_ymd": "",
                "timestamp_raw": "",
            }
        dt: Optional[datetime.datetime] = None
        iso_cand = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        try:
            parsed = datetime.datetime.fromisoformat(iso_cand)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=datetime.timezone.utc)
            dt = parsed.astimezone(datetime.timezone.utc)
        except ValueError:
            dt = None

        if dt is None:
            m = cls._LOCAL_TS_RE.match(raw)
            if m:
                ampm = (m.group("ampm") or "").upper()
                fmt = "%B %d %Y %I:%M:%S %p" if ampm else "%B %d %Y %H:%M:%S"
                stamp = (
                    f"{m.group('month')} {int(m.group('day'))} {m.group('year')} "
                    f"{int(m.group('hour')):02d}:{m.group('minute')}:{m.group('second')}"
                )
                if ampm:
                    stamp = f"{stamp} {ampm}"
                for mon_fmt in (fmt, fmt.replace("%B", "%b")):
                    try:
                        naive = datetime.datetime.strptime(stamp, mon_fmt)
                        tz = cls._resolveTz(m.group("tz"))
                        dt = naive.replace(tzinfo=tz).astimezone(
                            datetime.timezone.utc
                        )
                        break
                    except ValueError:
                        continue

        if dt is None:
            return {
                "timestamp_epoch_ms": 0,
                "timestamp_utc": "",
                "date_ymd": "",
                "timestamp_raw": raw,
            }
        epoch_ms = int(round(dt.timestamp() * 1000))
        ms_part = epoch_ms % 1000
        utc_str = (
            dt.strftime("%Y-%m-%dT%H:%M:%S")
            + (f".{ms_part:03d}Z" if ms_part else "Z")
        )
        return {
            "timestamp_epoch_ms": epoch_ms,
            "timestamp_utc": utc_str,
            "date_ymd": dt.strftime("%Y-%m-%d"),
            "timestamp_raw": raw,
        }

    @classmethod
    def readGroupInfo(cls, group_dir: str | Path) -> Dict[str, Any]:
        """Read group_info.json if present and normalize group metadata."""
        g_dir = Path(group_dir).expanduser().resolve()
        group_id = g_dir.name
        slug = cls.groupSlug(group_id)
        info_p = g_dir / cls.GROUP_INFO_FILE
        raw: Dict[str, Any] = {}
        if info_p.is_file():
            loaded = json.loads(info_p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                raw = loaded

        members: List[Dict[str, str]] = []
        emails: List[str] = []
        for item in raw.get("members") or ():
            if not isinstance(item, Mapping):
                continue
            email = str(item.get("email") or "").strip().lower()
            name = str(item.get("name") or "").strip()
            utype = str(item.get("user_type") or "Human").strip()
            members.append({"name": name, "email": email, "user_type": utype})
            if email and email not in emails:
                emails.append(email)

        name = str(raw.get("name") or "").strip()
        low_id = group_id.lower()
        if low_id.startswith("space"):
            kind = "space"
        elif low_id.startswith("dm"):
            kind = "dm"
        elif name:
            kind = "space"
        elif len(members) <= 2:
            kind = "dm"
        else:
            kind = "group"

        return {
            "group_id": group_id,
            "group_slug": slug,
            "group_kind": kind,
            "name": name,
            "members": members,
            "member_emails": sorted(emails),
            "raw_group_info": raw,
        }

    @classmethod
    def _normAttachments(cls, raw_msg: Mapping[str, Any]) -> List[Dict[str, str]]:
        """Normalize attached_files metadata entries from one chat message."""
        out: List[Dict[str, str]] = []
        raw_list = raw_msg.get("attached_files") or raw_msg.get("attachments") or ()
        for item in raw_list:
            if isinstance(item, Mapping):
                exp = str(
                    item.get("export_name") or item.get("filename") or ""
                ).strip()
                orig = str(item.get("original_name") or exp).strip()
                if exp or orig:
                    out.append({"export_name": exp, "original_name": orig})
            elif isinstance(item, str) and item.strip():
                val = item.strip()
                out.append({"export_name": val, "original_name": val})
        return out

    @classmethod
    def normalizeMessage(
        cls,
        raw_msg: Mapping[str, Any],
        group_info: Optional[Mapping[str, Any]] = None,
        msg_index: int = 0,
    ) -> Dict[str, Any]:
        """Normalize one raw Google Chat message dict with SHA-256 and logical_id."""
        ginfo = dict(group_info or {})
        group_id = str(ginfo.get("group_id") or "unknown")
        group_slug = str(ginfo.get("group_slug") or cls.groupSlug(group_id))
        creator_raw = raw_msg.get("creator")
        creator = creator_raw if isinstance(creator_raw, Mapping) else {}
        sender_email = str(creator.get("email") or "").strip().lower()
        sender_name = str(creator.get("name") or "").strip()
        sender_type = str(creator.get("user_type") or "Human").strip()

        ts_info = cls.parseTimestamp(raw_msg.get("created_date"))
        upd_info = cls.parseTimestamp(raw_msg.get("updated_date"))
        msg_id = str(raw_msg.get("message_id") or raw_msg.get("id") or "").strip()
        topic_id = str(raw_msg.get("topic_id") or "").strip()
        state = str(raw_msg.get("message_state") or "ACTIVE").strip().upper()
        text = str(raw_msg.get("text") or "")

        if msg_id:
            logical_id = f"gchat:{group_slug}:{msg_id}"
        else:
            seed = f"{group_slug}|{ts_info['timestamp_epoch_ms']}|{sender_email}|{msg_index}"
            logical_id = (
                f"gchat:{group_slug}:idx_{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:16]}"
            )

        canon_raw = json.dumps(
            dict(raw_msg),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        content_sha = hashlib.sha256(canon_raw.encode("utf-8")).hexdigest()
        return {
            "schema_version": 1,
            "content_sha256": content_sha,
            "cell_sha256": content_sha,
            "logical_id": logical_id,
            "message_id": msg_id,
            "topic_id": topic_id,
            "group_id": group_id,
            "group_slug": group_slug,
            "group_name": str(ginfo.get("name") or ""),
            "group_kind": str(ginfo.get("group_kind") or "dm"),
            "sender_email": sender_email,
            "sender_name": sender_name,
            "sender_type": sender_type,
            "timestamp_epoch_ms": ts_info["timestamp_epoch_ms"],
            "timestamp_utc": ts_info["timestamp_utc"],
            "date_ymd": ts_info["date_ymd"],
            "timestamp_raw": ts_info["timestamp_raw"],
            "updated_epoch_ms": upd_info["timestamp_epoch_ms"],
            "updated_utc": upd_info["timestamp_utc"],
            "message_state": state,
            "is_deleted": state == "DELETED",
            "text": text,
            "attached_files": cls._normAttachments(raw_msg),
            "reactions": list(raw_msg.get("reactions") or ()),
            "annotations": list(raw_msg.get("annotations") or ()),
            "msg_index": int(msg_index),
            "raw_message": dict(raw_msg),
        }

    @classmethod
    def _scanObjEnd(
        cls,
        buf: str,
        pos: int,
        depth: int,
        in_string: bool,
        escape: bool,
    ) -> Tuple[int, int, bool, bool]:
        """Advance quote-aware brace framing state until object depth hits 0."""
        n = len(buf)
        while pos < n and depth > 0:
            if in_string:
                if escape:
                    escape = False
                    pos += 1
                    continue
                m_run = cls._IN_STR_RUN_RE.match(buf, pos)
                if m_run is not None:
                    pos = m_run.end()
                    if pos >= n:
                        break
                ch = buf[pos]
                if ch == "\\":
                    escape = True
                elif ch == '"':
                    in_string = False
                pos += 1
            else:
                m_out = cls._OUT_STR_RUN_RE.match(buf, pos)
                if m_out is not None:
                    pos = m_out.end()
                    if pos >= n:
                        break
                ch = buf[pos]
                if ch == '"':
                    in_string = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                pos += 1
        return pos, depth, in_string, escape

    @classmethod
    def _locateMessagesOpen(cls, state: Dict[str, Any]) -> bool:
        """Advance state['buf'] until the messages '[' array opening is consumed."""
        buf = state["buf"]
        pos = state["pos"]
        n = len(buf)
        while pos < n:
            ch = buf[pos]
            if not state["root_kind"]:
                if ch.isspace():
                    pos += 1
                    continue
                if ch == "[":
                    state["root_kind"] = "array"
                    state["buf"], state["pos"], state["opened"] = buf[pos + 1:], 0, True
                    return True
                if ch == "{":
                    state["root_kind"] = "object"
                    pos += 1
                    continue
                raise ValueError(f"Expected '{{' or '[' in messages.json, got {ch!r}.")

            if state["wait_colon"]:
                if ch.isspace():
                    pos += 1
                    continue
                if ch == ":":
                    state["wait_colon"] = False
                    state["wait_bracket"] = True
                    pos += 1
                    continue
                state["wait_colon"] = False
            if state["wait_bracket"]:
                if ch.isspace():
                    pos += 1
                    continue
                if ch == "[":
                    state["buf"], state["pos"], state["opened"] = buf[pos + 1:], 0, True
                    return True
                raise ValueError(f"Expected '[' after messages key, got {ch!r}.")

            if state["hdr_in_str"]:
                if state["hdr_esc"]:
                    state["hdr_esc"] = False
                    state["hdr_token"] += ch
                elif ch == "\\":
                    state["hdr_esc"] = True
                elif ch == '"':
                    state["hdr_in_str"] = False
                    if state["hdr_depth"] == 0 and state["hdr_token"] == "messages":
                        state["wait_colon"] = True
                    state["hdr_token"] = ""
                else:
                    state["hdr_token"] += ch
                pos += 1
                continue

            if ch == '"':
                state["hdr_in_str"] = True
                state["hdr_token"] = ""
            elif ch in "{[":
                state["hdr_depth"] += 1
            elif ch in "}]":
                if state["hdr_depth"] == 0 and ch == "}":
                    state["closed"] = True
                    state["opened"] = True
                    state["buf"], state["pos"] = "", 0
                    return True
                state["hdr_depth"] = max(0, state["hdr_depth"] - 1)
            pos += 1

        state["buf"], state["pos"] = "", 0
        return False

    @classmethod
    def _drainMessages(
        cls,
        state: Dict[str, Any],
        decoder: json.JSONDecoder,
        group_info: Optional[Mapping[str, Any]],
        rep: Any,
        stage_label: str,
    ) -> Iterator[Dict[str, Any]]:
        """Yield framed message dicts from mutable streaming state."""
        while state["pos"] < len(state["buf"]):
            if state["closed"]:
                state["buf"], state["pos"] = "", 0
                break
            if not state["opened"]:
                if not cls._locateMessagesOpen(state):
                    break
                continue
            if state["depth"] == 0:
                m_sep = cls._WS_COMMA_RE.match(state["buf"], state["pos"])
                if m_sep is not None:
                    state["pos"] = m_sep.end()
                if state["pos"] >= len(state["buf"]):
                    state["buf"], state["pos"] = "", 0
                    break
                ch = state["buf"][state["pos"]]
                if ch == "]":
                    state["closed"] = True
                    state["pos"] += 1
                    continue
                if ch != "{":
                    raise ValueError(
                        f"Expected '{{' or ']' in messages.json at {state['idx']}, got {ch!r}."
                    )
                state["buf"] = state["buf"][state["pos"]:]
                state["pos"], state["depth"] = 1, 1
                state["in_str"], state["esc"] = False, False

            pos, depth, in_str, esc = cls._scanObjEnd(
                state["buf"],
                state["pos"],
                state["depth"],
                state["in_str"],
                state["esc"],
            )
            state["pos"], state["depth"] = pos, depth
            state["in_str"], state["esc"] = in_str, esc
            if depth == 0:
                raw_obj = state["buf"][:pos]
                state["buf"], state["pos"] = state["buf"][pos:], 0
                parsed, end_idx = decoder.raw_decode(raw_obj, 0)
                if end_idx != len(raw_obj) or not isinstance(parsed, dict):
                    raise ValueError(
                        f"Malformed message JSON object at index {state['idx']}."
                    )
                msg = cls.normalizeMessage(
                    parsed, group_info=group_info, msg_index=state["idx"]
                )
                state["idx"] += 1
                if rep is not None:
                    rep.recordEntry(stage=stage_label)
                yield msg

    @classmethod
    def iterStream(
        cls,
        stream: TextIO,
        group_info: Optional[Mapping[str, Any]] = None,
        chunk_chars: int = DEFAULT_CHUNK_CHARS,
        progress: Any = None,
        stage_label: str = "messages.json",
    ) -> Iterator[Dict[str, Any]]:
        """Yield normalized Google Chat messages from a UTF-8 stream in O(1) RAM."""
        step = max(1, int(chunk_chars))
        rep = takeout.ProgressReporter.coerce(progress)
        if rep is not None and rep.scanned_entries > 0:
            rep.reset(stage=stage_label)
        decoder = json.JSONDecoder()
        state: Dict[str, Any] = {
            "buf": "",
            "pos": 0,
            "root_kind": "",
            "opened": False,
            "closed": False,
            "hdr_in_str": False,
            "hdr_esc": False,
            "hdr_token": "",
            "hdr_depth": 0,
            "wait_colon": False,
            "wait_bracket": False,
            "depth": 0,
            "in_str": False,
            "esc": False,
            "idx": 0,
        }
        first_chunk = True
        while True:
            chunk = stream.read(step)
            if not chunk:
                break
            if first_chunk:
                if chunk.startswith("\ufeff"):
                    chunk = chunk[1:]
                first_chunk = False
                if not chunk:
                    continue
            state["buf"] += chunk
            yield from cls._drainMessages(
                state, decoder, group_info, rep, stage_label
            )

        if not state["opened"]:
            raise ValueError("Empty or missing messages array in messages.json.")
        if state["depth"] > 0 or state["in_str"] or not state["closed"]:
            raise ValueError("Truncated or unclosed messages array in messages.json.")
        if rep is not None:
            rep.finish(stage=stage_label)

    @classmethod
    def iterFile(
        cls,
        messages_path: str | Path,
        group_info: Optional[Mapping[str, Any]] = None,
        chunk_chars: int = DEFAULT_CHUNK_CHARS,
        progress: Any = None,
    ) -> Iterator[Dict[str, Any]]:
        """Stream messages.json from disk in O(1) RAM with optional group_info."""
        m_path = Path(messages_path).expanduser().resolve()
        if not m_path.is_file():
            raise FileNotFoundError(f"Google Chat messages.json not found: {m_path}")
        eff_info = (
            group_info
            if group_info is not None
            else cls.readGroupInfo(m_path.parent)
        )
        with m_path.open("r", encoding="utf-8") as fh:
            yield from cls.iterStream(
                fh,
                group_info=eff_info,
                chunk_chars=chunk_chars,
                progress=progress,
                stage_label=f"{eff_info['group_slug']}/{m_path.name}",
            )

    @classmethod
    def iterText(
        cls,
        json_text: str,
        group_info: Optional[Mapping[str, Any]] = None,
        chunk_chars: int = DEFAULT_CHUNK_CHARS,
        progress: Any = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield normalized Google Chat messages from an in-memory JSON string."""
        with io.StringIO(str(json_text or "")) as buf_io:
            yield from cls.iterStream(
                buf_io,
                group_info=group_info,
                chunk_chars=chunk_chars,
                progress=progress,
            )

    @classmethod
    def iterGroupDir(
        cls,
        group_dir: str | Path,
        chunk_chars: int = DEFAULT_CHUNK_CHARS,
        progress: Any = None,
    ) -> Iterator[Dict[str, Any]]:
        """Read group_info.json and stream messages.json from a group directory."""
        g_dir = Path(group_dir).expanduser().resolve()
        info = cls.readGroupInfo(g_dir)
        yield from cls.iterFile(
            g_dir / cls.MESSAGES_FILE,
            group_info=info,
            chunk_chars=chunk_chars,
            progress=progress,
        )
