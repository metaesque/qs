"""O(1)-RAM multi-format Emacs buffer-switch and command log reader."""

import datetime
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
from typing import Any, BinaryIO, Dict, Iterator, List, Mapping, Optional, Sequence, TextIO

from .BufferScrubber import BufferScrubber
from mxy.qs import streams  # HostLayout


class EmacsLogReader:
    """Streams JSONL, TSV, pipe, and bracketed Emacs telemetry logs in O(1) RAM."""

    EVENT_SWITCH = "buffer_switch"
    EVENT_COMMAND = "command"
    EVENT_SESSION_START = "session_start"
    EVENT_SESSION_END = "session_end"
    EVENT_IDLE_START = "idle_start"
    EVENT_IDLE_END = "idle_end"
    EVENT_FOCUS_OUT = "focus_out"
    EVENT_FOCUS_IN = "focus_in"
    DELIMITER = "\x0c"
    RECORD_TAG = "E"
    TARGET_FILE = "file"
    TARGET_PROCESS_DIR = "process_dir"
    TARGET_NON_FILE = "non_file"
    DEFAULT_TZ = streams.HostLayout.DEFAULT_TZ

    _EVENT_ALIASES: Dict[str, str] = {
        "buffer_switch": EVENT_SWITCH,
        "switch": EVENT_SWITCH,
        "buf_switch": EVENT_SWITCH,
        "buffer": EVENT_SWITCH,
        "focus": EVENT_SWITCH,
        "command": EVENT_COMMAND,
        "cmd": EVENT_COMMAND,
        "exec": EVENT_COMMAND,
        "post_command": EVENT_COMMAND,
        "session_start": EVENT_SESSION_START,
        "start": EVENT_SESSION_START,
        "startup": EVENT_SESSION_START,
        "init": EVENT_SESSION_START,
        "session_end": EVENT_SESSION_END,
        "end": EVENT_SESSION_END,
        "exit": EVENT_SESSION_END,
        "quit": EVENT_SESSION_END,
        "kill_emacs": EVENT_SESSION_END,
        "idle_start": EVENT_IDLE_START,
        "idle": EVENT_IDLE_START,
        "away": EVENT_IDLE_START,
        "idle_end": EVENT_IDLE_END,
        "resume": EVENT_IDLE_END,
        "active": EVENT_IDLE_END,
        "focus_out": EVENT_FOCUS_OUT,
        "blur": EVENT_FOCUS_OUT,
        "frame_blur": EVENT_FOCUS_OUT,
        "unfocus": EVENT_FOCUS_OUT,
        "focus_in": EVENT_FOCUS_IN,
        "frame_focus": EVENT_FOCUS_IN,
        "refocus": EVENT_FOCUS_IN,
    }

    _ALLOWED_EXTS = frozenset({".jsonl", ".json", ".log", ".tsv", ".txt", ".gz", ""})

    @classmethod
    def normEvent(cls, raw_event: Any) -> str:
        """Normalize raw Emacs event labels into canonical event types."""
        token = str(raw_event or "").strip().lower().replace("-", "_")
        return cls._EVENT_ALIASES.get(token, cls.EVENT_SWITCH)

    @classmethod
    def parseTimestamp(
        cls, raw_ts: Any, tz: str = DEFAULT_TZ
    ) -> Dict[str, Any]:
        """Parse MetaQS local/UTC timestamp (with temp epoch/ISO fallback)."""
        meta = streams.HostLayout.parseMetaTs(raw_ts, tz_name=tz)
        if meta["timestamp_epoch_ms"] > 0:
            return meta

        empty = {
            "timestamp_epoch": 0.0,
            "timestamp_epoch_ms": 0,
            "timestamp_utc": "",
            "date_ymd": "",
            "local_ts": "",
            "tz_assumed": "",
        }
        if raw_ts is None or raw_ts == "":
            return empty
        epoch_sec: Optional[float] = None
        if isinstance(raw_ts, (int, float)) and not isinstance(raw_ts, bool):
            val = float(raw_ts)
            epoch_sec = val / 1000.0 if val >= 1e11 else val
        else:
            txt = str(raw_ts).strip()
            if re.fullmatch(r"\d+(?:\.\d+)?", txt):
                val = float(txt)
                epoch_sec = val / 1000.0 if val >= 1e11 else val
            else:
                iso_s = txt[:-1] + "+00:00" if txt.endswith("Z") else txt
                try:
                    dt = datetime.datetime.fromisoformat(iso_s)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=datetime.timezone.utc)
                    epoch_sec = dt.astimezone(datetime.timezone.utc).timestamp()
                except ValueError:
                    epoch_sec = None

        if epoch_sec is None or epoch_sec <= 0:
            return empty
        dt_utc = datetime.datetime.fromtimestamp(
            epoch_sec, tz=datetime.timezone.utc
        )
        return {
            "timestamp_epoch": round(epoch_sec, 6),
            "timestamp_epoch_ms": int(round(epoch_sec * 1000.0)),
            "timestamp_utc": dt_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")[:-4] + "Z",
            "date_ymd": dt_utc.strftime("%Y-%m-%d"),
            "local_ts": str(raw_ts).strip(),
            "tz_assumed": "UTC",
        }

    @classmethod
    def inferMeta(
        cls,
        path: str | Path,
        default_host: str = "",
        default_session: str = "",
    ) -> Dict[str, str]:
        """Infer host from v1 emacs.log or v2 emacs/YYYY-MM.jsonl path."""
        p = Path(path)
        name = p.name.lower()
        if name in ("emacs.log", "emacs.log.gz") or name.endswith(
            (".jsonl", ".jsonl.gz")
        ):
            host = streams.HostLayout.inferEmacsHost(p, default_host=default_host)
            sess = str(default_session or "").strip() or "default"
            return {"host": host.lower()[:32], "session_id": sess.lower()[:48]}

        stem = p.name[:-3] if p.name.endswith(".gz") else p.name
        stem = Path(stem).stem
        clean = re.sub(r"^emacs[_-]?", "", stem, flags=re.IGNORECASE)
        parts = [tok for tok in re.split(r"[_-]+", clean) if tok]
        host = str(default_host or "").strip()
        session = str(default_session or "").strip()
        if not host:
            host = parts[0] if parts else "local"
        if not session:
            session = "_".join(parts[1:]) if len(parts) > 1 else "default"
        return {"host": host.lower()[:32], "session_id": session.lower()[:48]}

    @staticmethod
    def _coerceNonNegInt(raw_val: Any) -> Optional[int]:
        """Coerce optional non-negative integer field to int or None."""
        if raw_val is None or isinstance(raw_val, bool) or str(raw_val).strip() == "":
            return None
        try:
            return max(0, int(str(raw_val).strip()))
        except ValueError:
            return None

    @classmethod
    def parseV2Line(cls, line: str) -> Optional[Dict[str, Any]]:
        """Parse one MetaQS v2 Emacs JSONL line into a raw entry dictionary."""
        raw = str(line or "").strip()
        if not raw.startswith("{"):
            return None
        try:
            obj = json.loads(raw)
        except ValueError:
            return None
        if not isinstance(obj, Mapping):
            return None
        ts_val = obj.get("ts")
        iso_val = str(obj.get("iso") or "").strip()
        if ts_val in (None, "") and not iso_val:
            return None
        fpath = str(obj.get("file_path") or obj.get("file") or "").strip()
        cwd = str(obj.get("cwd") or "").strip()
        tk = str(obj.get("target_kind") or "").strip().lower()
        if not tk:
            tk = (
                cls.TARGET_FILE
                if fpath
                else (cls.TARGET_PROCESS_DIR if cwd else cls.TARGET_NON_FILE)
            )
        tramp_raw = obj.get("tramp")
        return {
            "ts": ts_val,
            "iso": iso_val,
            "event_type": obj.get("event") or obj.get("event_type") or cls.EVENT_SWITCH,
            "buffer": str(obj.get("buffer") or ""),
            "prev_buffer": str(obj.get("prev_buffer") or ""),
            "target_kind": tk,
            "file_path": fpath,
            "cwd": cwd,
            "major_mode": str(obj.get("major_mode") or ""),
            "project": str(obj.get("project") or ""),
            "command": str(obj.get("command") or ""),
            "host": str(obj.get("host") or ""),
            "pid": obj.get("pid"),
            "session_id": str(obj.get("session_id") or ""),
            "edit_ticks": cls._coerceNonNegInt(obj.get("edit_ticks")),
            "prev_edit_ticks": cls._coerceNonNegInt(obj.get("prev_edit_ticks")),
            "tramp": dict(tramp_raw) if isinstance(tramp_raw, Mapping) else {},
            "org_heading": str(obj.get("org_heading") or ""),
            "format_kind": "metaqs_v2",
        }

    @classmethod
    def parseLine(cls, line: str) -> Optional[Dict[str, Any]]:
        """Auto-detect and parse one v2 JSONL or v1 0x0c Emacs telemetry line."""
        raw = str(line or "").rstrip("\r\n")
        if raw.lstrip().startswith("{"):
            return cls.parseV2Line(raw)
        if not raw.strip() or cls.DELIMITER not in raw:
            return None
        parts = raw.split(cls.DELIMITER, 3)
        if len(parts) != 4:
            return None
        ts_raw = parts[0].strip()
        tag = parts[1].strip()
        if not ts_raw or tag != cls.RECORD_TAG:
            return None
        buf_name = parts[2].rstrip("\r")
        target = parts[3].rstrip("\r")
        if target.startswith("%"):
            tk, fpath, cwd = cls.TARGET_PROCESS_DIR, "", target[1:]
        elif not target or target == "?":
            tk, fpath, cwd = cls.TARGET_NON_FILE, "", ""
        else:
            tk, fpath, cwd = cls.TARGET_FILE, target, ""
        return {
            "ts": ts_raw,
            "event_type": cls.EVENT_SWITCH,
            "buffer": buf_name,
            "target_kind": tk,
            "file_path": fpath,
            "cwd": cwd,
            "major_mode": "",
            "project": "",
            "command": "",
            "host": "",
            "pid": None,
            "session_id": "",
            "format_kind": "metaqs",
        }

    @classmethod
    def buildRecord(
        cls,
        raw: Mapping[str, Any],
        host: str = "",
        session_id: str = "",
        source_file: str = "",
        line_number: int = 0,
        tz: str = DEFAULT_TZ,
    ) -> Optional[Dict[str, Any]]:
        """Scrub one parsed v1/v2 entry pre-hash and compute deterministic ID."""
        fmt_kind = str(raw.get("format_kind") or "metaqs")
        if fmt_kind == "metaqs_v2" or raw.get("iso"):
            ts_info = streams.HostLayout.parseV2Ts(raw.get("ts"), raw.get("iso"))
        else:
            ts_info = cls.parseTimestamp(raw.get("ts"), tz=tz)
        if ts_info["timestamp_epoch_ms"] <= 0:
            return None

        cleaned = BufferScrubber.scrubEntry(raw)
        ev_type = cls.normEvent(raw.get("event_type"))
        eff_host = str(raw.get("host") or host or "local").strip().lower() or "local"
        eff_sess = (
            str(raw.get("session_id") or session_id or "default").strip() or "default"
        )
        pid_val = cls._coerceNonNegInt(raw.get("pid"))
        edit_ticks = cls._coerceNonNegInt(raw.get("edit_ticks"))
        prev_ticks = cls._coerceNonNegInt(raw.get("prev_edit_ticks"))

        digest_payload: Dict[str, Any] = {
            "ts_ms": ts_info["timestamp_epoch_ms"],
            "event_type": ev_type,
            "host": eff_host,
            "session_id": eff_sess,
            "pid": pid_val,
            "buffer": cleaned["buffer"],
            "target_kind": cleaned["target_kind"],
            "file_path": cleaned["file_path"],
            "cwd": cleaned["cwd"],
            "major_mode": cleaned["major_mode"],
            "project": cleaned["project"],
            "command": cleaned["command"],
        }
        if fmt_kind == "metaqs_v2":
            digest_payload["org_heading"] = cleaned["org_heading"]
            digest_payload["tramp"] = cleaned["tramp"]
            digest_payload["edit_ticks"] = edit_ticks
            digest_payload["prev_edit_ticks"] = prev_ticks
        canonical = json.dumps(digest_payload, sort_keys=True, ensure_ascii=False)
        sha = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

        return {
            "event_id": sha[:24],
            "content_sha256": sha,
            "event_type": ev_type,
            "timestamp_epoch": ts_info["timestamp_epoch"],
            "timestamp_epoch_ms": ts_info["timestamp_epoch_ms"],
            "timestamp_utc": ts_info["timestamp_utc"],
            "date_ymd": ts_info["date_ymd"],
            "local_ts": ts_info["local_ts"],
            "tz_assumed": ts_info["tz_assumed"],
            "buffer": cleaned["buffer"],
            "prev_buffer": cleaned["prev_buffer"],
            "target_kind": cleaned["target_kind"],
            "file_path": cleaned["file_path"],
            "cwd": cleaned["cwd"],
            "major_mode": cleaned["major_mode"],
            "project": cleaned["project"],
            "category": cleaned["category"],
            "significance": int(cleaned["significance"]),
            "command": cleaned["command"],
            "edit_ticks": edit_ticks,
            "prev_edit_ticks": prev_ticks,
            "org_heading": cleaned["org_heading"],
            "tramp": cleaned["tramp"],
            "tramp_method": cleaned["tramp_method"],
            "tramp_host": cleaned["tramp_host"],
            "tramp_user": cleaned["tramp_user"],
            "host": eff_host,
            "pid": pid_val,
            "session_id": eff_sess,
            "source_file": str(source_file or ""),
            "line_number": int(line_number),
            "format_kind": fmt_kind,
            "redacted_count": int(cleaned["redacted_count"]),
            "redacted_categories": list(cleaned["redacted_categories"]),
        }

    @classmethod
    def iterStream(
        cls,
        stream: TextIO,
        host: str = "",
        session_id: str = "",
        source_file: str = "",
        start_line: int = 1,
        tz: str = DEFAULT_TZ,
        stats_out: Optional[Dict[str, Any]] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield scrubbed Emacs log records from a text stream in O(1) RAM."""
        line_no = max(1, int(start_line))
        parsed_cnt = 0
        skipped_cnt = 0
        for raw_line in stream:
            parsed = cls.parseLine(raw_line)
            if parsed is None:
                if raw_line.strip() and not raw_line.lstrip().startswith("#"):
                    skipped_cnt += 1
                line_no += 1
                continue
            rec = cls.buildRecord(
                parsed,
                host=host,
                session_id=session_id,
                source_file=source_file,
                line_number=line_no,
                tz=tz,
            )
            line_no += 1
            if rec is None:
                skipped_cnt += 1
                continue
            parsed_cnt += 1
            yield rec
        if stats_out is not None:
            stats_out["lines_read"] = line_no - max(1, int(start_line))
            stats_out["last_line"] = line_no - 1
            stats_out["records_parsed"] = parsed_cnt
            stats_out["lines_skipped"] = skipped_cnt

    @classmethod
    def _iterBinary(
        cls,
        raw_fh: BinaryIO,
        host: str,
        session_id: str,
        source_file: str,
        start_offset: int,
        start_line: int,
        tz: str,
        stats_out: Optional[Dict[str, Any]],
    ) -> Iterator[Dict[str, Any]]:
        """Read plain logs in binary readline mode without advancing past partial EOF."""
        if start_offset > 0:
            raw_fh.seek(int(start_offset))
        safe_offset = raw_fh.tell()
        line_no = max(1, int(start_line))
        parsed_cnt = 0
        skipped_cnt = 0
        incomplete_tail = False

        while True:
            raw_bytes = raw_fh.readline()
            if not raw_bytes:
                break
            if not raw_bytes.endswith(b"\n"):
                incomplete_tail = True
                break
            text_line = raw_bytes.decode("utf-8", errors="replace")
            parsed = cls.parseLine(text_line)
            line_end = raw_fh.tell()
            if parsed is None:
                if text_line.strip() and not text_line.lstrip().startswith("#"):
                    skipped_cnt += 1
                line_no += 1
                safe_offset = line_end
                continue
            rec = cls.buildRecord(
                parsed,
                host=host,
                session_id=session_id,
                source_file=source_file,
                line_number=line_no,
                tz=tz,
            )
            line_no += 1
            safe_offset = line_end
            if rec is None:
                skipped_cnt += 1
                continue
            parsed_cnt += 1
            yield rec

        if stats_out is not None:
            stats_out["lines_read"] = line_no - max(1, int(start_line))
            stats_out["last_line"] = line_no - 1
            stats_out["records_parsed"] = parsed_cnt
            stats_out["lines_skipped"] = skipped_cnt
            stats_out["end_offset"] = safe_offset
            stats_out["incomplete_tail"] = incomplete_tail

    @classmethod
    def iterFile(
        cls,
        file_path: str | Path,
        host: str = "",
        session_id: str = "",
        start_offset: int = 0,
        start_line: int = 1,
        tz: str = DEFAULT_TZ,
        source_file: str = "",
        stats_out: Optional[Dict[str, Any]] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Stream a plain or gzipped v1/v2 Emacs log from start_offset in O(1) RAM."""
        fp = Path(file_path).expanduser().resolve()
        inferred = cls.inferMeta(fp, default_host=host, default_session=session_id)
        eff_host = inferred["host"]
        eff_sess = inferred["session_id"]
        is_v2 = fp.name.endswith((".jsonl", ".jsonl.gz"))
        default_src = (
            streams.HostLayout.emacsWatermarkKey(
                eff_host, fp.name, subdir=streams.HostLayout.EMACS_SUBDIR
            )
            if is_v2
            else streams.HostLayout.emacsWatermarkKey(eff_host, fp.name)
        )
        eff_src = str(source_file or default_src)

        if fp.name.endswith(".gz"):
            with gzip.open(fp, "rt", encoding="utf-8", errors="replace") as fh:
                yield from cls.iterStream(
                    fh,
                    host=eff_host,
                    session_id=eff_sess,
                    source_file=eff_src,
                    start_line=1,
                    tz=tz,
                    stats_out=stats_out,
                )
            if stats_out is not None:
                stats_out["end_offset"] = fp.stat().st_size
                stats_out["incomplete_tail"] = False
            return

        with fp.open("rb") as raw_fh:
            yield from cls._iterBinary(
                raw_fh,
                host=eff_host,
                session_id=eff_sess,
                source_file=eff_src,
                start_offset=int(start_offset),
                start_line=int(start_line),
                tz=tz,
                stats_out=stats_out,
            )

    @classmethod
    def iterText(
        cls,
        text: str,
        host: str = "local",
        session_id: str = "default",
        source_file: str = "<memory>",
        tz: str = DEFAULT_TZ,
    ) -> Iterator[Dict[str, Any]]:
        """Yield scrubbed Emacs log records from an in-memory log string."""
        yield from cls.iterStream(
            io.StringIO(str(text or "")),
            host=host,
            session_id=session_id,
            source_file=source_file,
            tz=tz,
        )

    @classmethod
    def discoverFiles(
        cls, sources: Sequence[str | Path], host_filter: str = ""
    ) -> List[Path]:
        """Discover symlink-safe <host>/emacs.log files via HostLayout."""
        hits = streams.HostLayout.discoverEmacs(
            sources, host_filter=host_filter
        )
        return [item["path"] for item in hits]
