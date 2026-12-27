"""O(1)-RAM streaming parser for Google Takeout Chrome History.json files."""

import datetime
import hashlib
import io
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterator, Mapping, Optional, TextIO, Tuple

from mxy.qs import takeout  # ProgressReporter
from mxy.qs.streams import chrome  # UrlScrubber


class ChromeHistoryStreamer:
    """Streams Takeout/Chrome/History.json in O(1) RAM with pre-hash scrubbing."""

    HISTORY_FILES: Tuple[str, ...] = ("History.json", "BrowserHistory.json")
    ARRAY_KEY = "Browser History"
    DEFAULT_CHUNK_CHARS = 65536
    WEBKIT_OFFSET_US = 11644473600000000
    MAX_UNIX_US = 7258118400000000
    RECORD_KIND = "history_visit"

    _TRANSITION_MAP: Dict[str, str] = {
        "link": "link",
        "typed": "typed",
        "auto_bookmark": "auto_bookmark",
        "auto_subframe": "auto_subframe",
        "manual_subframe": "manual_subframe",
        "generated": "generated",
        "auto_toplevel": "auto_toplevel",
        "start_page": "start_page",
        "form_submit": "form_submit",
        "reload": "reload",
        "keyword": "keyword",
        "keyword_generated": "keyword_generated",
    }

    _WS_COMMA_RE = re.compile(r"[\s,]+")
    _IN_STR_RUN_RE = re.compile(r'[^"\\]+')
    _OUT_STR_RUN_RE = re.compile(r'[^{}"]+')
    _KEY_ARRAY_RE = re.compile(r'"Browser History"\s*:\s*\[')

    @classmethod
    def findHistoryFile(cls, chrome_dir: Path) -> Optional[Path]:
        """Locate History.json or BrowserHistory.json inside chrome_dir."""
        root = Path(chrome_dir)
        if not root.is_dir():
            return None
        for name in cls.HISTORY_FILES:
            cand = root / name
            if cand.is_file():
                return cand
        return None

    @classmethod
    def normTimestamp(cls, raw_usec: Any) -> Dict[str, Any]:
        """Convert Unix or WebKit microsecond timestamp into UTC fields."""
        try:
            usec = int(raw_usec)
        except (TypeError, ValueError):
            usec = 0
        if usec <= 0:
            return {
                "time_usec": 0,
                "utc_ms": 0,
                "timestamp_epoch": 0.0,
                "timestamp_utc": "",
                "date_ymd": "",
                "utc_month": "",
            }
        if usec > cls.MAX_UNIX_US and usec >= cls.WEBKIT_OFFSET_US:
            usec -= cls.WEBKIT_OFFSET_US
        utc_ms = usec // 1000
        epoch_sec = usec / 1_000_000.0
        dt = datetime.datetime.fromtimestamp(
            epoch_sec, tz=datetime.timezone.utc
        )
        return {
            "time_usec": usec,
            "utc_ms": utc_ms,
            "timestamp_epoch": round(epoch_sec, 6),
            "timestamp_utc": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "date_ymd": dt.strftime("%Y-%m-%d"),
            "utc_month": dt.strftime("%Y-%m"),
        }

    @classmethod
    def normTransition(cls, raw_trans: Any) -> str:
        """Normalize Chrome Takeout page_transition to a lowercase slug."""
        cleaned = str(raw_trans or "").strip().lower()
        return cls._TRANSITION_MAP.get(cleaned, "link")

    @classmethod
    def _buildDigest(
        cls,
        utc_ms: int,
        url: str,
        title: str,
        transition: str,
        client_id: str,
    ) -> str:
        """Compute deterministic SHA-256 hex digest from scrubbed visit fields."""
        canonical = json.dumps(
            {
                "client_id": client_id,
                "title": title,
                "transition": transition,
                "url": url,
                "utc_ms": utc_ms,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @classmethod
    def normalizeItem(
        cls,
        raw: Mapping[str, Any],
        *,
        account: str = "",
        source_file: str = "History.json",
    ) -> Optional[Dict[str, Any]]:
        """Scrub OAuth tokens and normalize one Takeout history dict."""
        if not isinstance(raw, Mapping):
            return None
        raw_url = str(raw.get("url") or "").strip()
        if not raw_url:
            return None
        scrubbed = chrome.UrlScrubber.scrubUrl(raw_url)
        clean_url = scrubbed["url"]
        if not clean_url:
            return None
        ts = cls.normTimestamp(raw.get("time_usec"))
        title = " ".join(str(raw.get("title") or "").split())
        transition = cls.normTransition(raw.get("page_transition"))
        client_id = str(raw.get("client_id") or "").strip()
        raw_fav = str(raw.get("favicon_url") or "").strip()
        clean_fav = chrome.UrlScrubber.scrubUrl(raw_fav)["url"] if raw_fav else ""
        digest = cls._buildDigest(
            ts["utc_ms"], clean_url, title, transition, client_id
        )
        return {
            "record_kind": cls.RECORD_KIND,
            "account": str(account or "").strip(),
            "source_file": str(source_file or "History.json").strip(),
            "url": clean_url,
            "scheme": scrubbed["scheme"],
            "domain": scrubbed["domain"],
            "path": scrubbed["path"],
            "title": title,
            "time_usec": ts["time_usec"],
            "utc_ms": ts["utc_ms"],
            "timestamp_epoch": ts["timestamp_epoch"],
            "timestamp_utc": ts["timestamp_utc"],
            "date_ymd": ts["date_ymd"],
            "utc_month": ts["utc_month"],
            "transition": transition,
            "client_id": client_id,
            "favicon_url": clean_fav,
            "search_query": scrubbed["search_query"],
            "search_param": scrubbed["search_param"],
            "search_engine": scrubbed["search_engine"],
            "is_auth_redirect": scrubbed["is_auth_redirect"],
            "redacted_count": scrubbed["redacted_count"],
            "redacted_params": scrubbed["redacted_params"],
            "content_sha256": digest,
            "event_id": f"tko_chv_{digest[:16]}",
        }

    @classmethod
    def _scanObjEnd(
        cls,
        buf: str,
        pos: int,
        depth: int,
        in_str: bool,
        esc: bool,
    ) -> Tuple[int, int, bool, bool]:
        """Advance quote-aware brace framing state until object depth hits 0."""
        size = len(buf)
        while pos < size and depth > 0:
            if in_str:
                if esc:
                    esc = False
                    pos += 1
                    continue
                m_run = cls._IN_STR_RUN_RE.match(buf, pos)
                if m_run is not None:
                    pos = m_run.end()
                    if pos >= size:
                        break
                ch = buf[pos]
                if ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                pos += 1
            else:
                m_out = cls._OUT_STR_RUN_RE.match(buf, pos)
                if m_out is not None:
                    pos = m_out.end()
                    if pos >= size:
                        break
                ch = buf[pos]
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                pos += 1
        return pos, depth, in_str, esc

    @classmethod
    def _seekArrayOpen(cls, state: Dict[str, Any]) -> bool:
        """Advance buffer until Browser History array or top-level '[' opens."""
        buf = state["buf"]
        if state["root_kind"] is None:
            lead = buf.lstrip()
            if not lead:
                state["buf"] = ""
                return False
            if lead[0] == "[":
                state["root_kind"] = "array"
                state["buf"] = lead[1:]
                state["pos"] = 0
                state["opened"] = True
                return True
            if lead[0] != "{":
                raise ValueError(
                    f"Expected JSON object or array in History.json, got {lead[0]!r}."
                )
            state["root_kind"] = "object"
            buf = lead
        match = cls._KEY_ARRAY_RE.search(buf)
        if match is not None:
            state["buf"] = buf[match.end():]
            state["pos"] = 0
            state["opened"] = True
            return True
        keep = min(len(buf), 64)
        state["buf"] = buf[-keep:] if keep else ""
        return False

    @classmethod
    def _drainBuffer(
        cls,
        state: Dict[str, Any],
        decoder: json.JSONDecoder,
        account: str,
        source_file: str,
        rep: Any,
    ) -> Iterator[Dict[str, Any]]:
        """Yield normalized visit dicts from buffered chunk state."""
        while state["pos"] < len(state["buf"]):
            if state["closed"]:
                state["buf"], state["pos"] = "", 0
                break
            if not state["opened"]:
                if not cls._seekArrayOpen(state):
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
                        f"Expected '{{' or ']' in History.json at item {state['idx']}, got {ch!r}."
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
                        f"Malformed JSON object in History.json at item {state['idx']}."
                    )
                state["idx"] += 1
                item = cls.normalizeItem(
                    parsed, account=account, source_file=source_file
                )
                if rep is not None:
                    rep.recordEntry(stage=source_file)
                if item is not None:
                    yield item

    @classmethod
    def iterStream(
        cls,
        stream: TextIO,
        *,
        account: str = "",
        source_file: str = "History.json",
        chunk_chars: int = DEFAULT_CHUNK_CHARS,
        progress: Any = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield scrubbed visit records from a UTF-8 History.json stream."""
        step = max(1, int(chunk_chars))
        rep = takeout.ProgressReporter.coerce(progress)
        if rep is not None and rep.scanned_entries > 0:
            rep.reset(stage=source_file)
        decoder = json.JSONDecoder()
        state: Dict[str, Any] = {
            "buf": "",
            "pos": 0,
            "root_kind": None,
            "opened": False,
            "closed": False,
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
            yield from cls._drainBuffer(
                state, decoder, account, source_file, rep
            )
        if not state["opened"]:
            raise ValueError(
                f"Missing '{cls.ARRAY_KEY}' array in {source_file}."
            )
        if state["depth"] > 0 or state["in_str"] or not state["closed"]:
            raise ValueError(
                f"Truncated or unclosed '{cls.ARRAY_KEY}' array in {source_file}."
            )
        if rep is not None:
            rep.finish(stage=source_file)

    @classmethod
    def iterText(
        cls,
        text: str,
        *,
        account: str = "",
        source_file: str = "History.json",
        chunk_chars: int = DEFAULT_CHUNK_CHARS,
        progress: Any = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield scrubbed visit records from an in-memory JSON string."""
        yield from cls.iterStream(
            io.StringIO(text),
            account=account,
            source_file=source_file,
            chunk_chars=chunk_chars,
            progress=progress,
        )

    @classmethod
    def iterFile(
        cls,
        history_path: str | Path,
        *,
        account: str = "",
        chunk_chars: int = DEFAULT_CHUNK_CHARS,
        progress: Any = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield scrubbed visit records from History.json on disk in O(1) RAM."""
        path = Path(history_path)
        if not path.is_file():
            raise FileNotFoundError(f"Chrome history file not found: {path}")
        with path.open("r", encoding="utf-8") as fh:
            yield from cls.iterStream(
                fh,
                account=account,
                source_file=path.name,
                chunk_chars=chunk_chars,
                progress=progress,
            )
