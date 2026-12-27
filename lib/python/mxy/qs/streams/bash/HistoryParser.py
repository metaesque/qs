"""O(1)-RAM named-terminal Bash history parser with pre-hash redaction."""

import gzip
import hashlib
import io
import json
from pathlib import Path
import re
from typing import Any, BinaryIO, Dict, Iterator, List, Mapping, Optional, Sequence, TextIO

from .CommandClassifier import CommandClassifier
from .SecretRedactor import SecretRedactor
from mxy.qs import streams  # HostLayout


class HistoryParser:
    """Streams multi-format named-terminal Bash logs into redacted records."""

    DELIMITER = "\x0c"
    RECORD_TAG = "B"
    DEFAULT_TZ = streams.HostLayout.DEFAULT_TZ
    _SESSION_HDR_RE = re.compile(
        r"^#\s*HOST:\s*(\S+)\s+USER:\s*(\S+)\s+PID:\s*(\S+)\s+"
        r"SHELL:\s*(\S+)\s+DATE:\s*(\S+)\s+PWD:\s*(.*?)\s*$"
    )
    _META_CMD_RE = re.compile(r"^(\d{8}-\d{6}(?:\.\d{1,6})?Z?)\x0cB\x0c(-?\d*)\x0c(.*)$")
    _META_PREFIX_RE = re.compile(r"^\d{8}-\d{6}(?:\.\d{1,6})?Z?\x0cB\x0c")

    @classmethod
    def parseTimestamp(
        cls, raw_ts: Any, tz: str = DEFAULT_TZ
    ) -> Dict[str, Any]:
        """Parse MetaQS 15/22-char timestamp (optional Z) into UTC fields."""
        return streams.HostLayout.parseMetaTs(raw_ts, tz_name=tz)

    @classmethod
    def inferMeta(
        cls,
        path: str | Path,
        default_host: str = "",
        default_terminal: str = "",
        default_shell: str = "",
    ) -> Dict[str, str]:
        """Infer host and exact-case shell from <host>/bash/<shell>.log."""
        eff_shell = str(default_shell or default_terminal or "").strip()
        meta = streams.HostLayout.inferBashMeta(
            path, default_host=default_host, default_shell=eff_shell
        )
        return {
            "host": meta["host"],
            "shell": meta["shell"],
            "terminal": meta["shell"],
        }

    @classmethod
    def _coerceInt(cls, raw_val: Any) -> Optional[int]:
        """Coerce an optional integer string or number to int or None."""
        if raw_val is None or raw_val == "":
            return None
        try:
            return int(str(raw_val).strip())
        except ValueError:
            return None

    @classmethod
    def parseSessionHeader(cls, line: str) -> Optional[Dict[str, Any]]:
        """Parse metaqs.sh '# HOST: ... USER: ... PID: ... SHELL: ... DATE: ... PWD: ...' header."""
        raw = str(line or "").rstrip("\r\n")
        m = cls._SESSION_HDR_RE.match(raw)
        if not m:
            return None
        return {
            "host": m.group(1).strip(), "user": m.group(2).strip(),
            "session_pid": cls._coerceInt(m.group(3)), "shell": m.group(4).strip(),
            "session_date": m.group(5).strip(), "initial_pwd": m.group(6).rstrip("\r").strip()
        }

    @classmethod
    def parseMetaCommand(cls, line: str) -> Optional[Dict[str, Any]]:
        """Parse one metaqs.sh '<ts>\\x0cB\\x0c<rc>\\x0c<cmd>' command record header."""
        raw = str(line or "").rstrip("\r\n")
        if cls.DELIMITER not in raw:
            return None
        m = cls._META_CMD_RE.match(raw)
        if not m:
            return None
        return {
            "format_kind": "metaqs", "timestamp_raw": m.group(1),
            "exit_code": cls._coerceInt(m.group(2)), "command": m.group(3).rstrip("\r")
        }

    @classmethod
    def parseV2Line(cls, line: str) -> Optional[Dict[str, Any]]:
        """Parse one MetaQS v2 JSONL line into a cmd or session event dict."""
        raw = str(line or "").strip()
        if not raw.startswith("{"):
            return None
        try:
            obj = json.loads(raw)
        except ValueError:
            return None
        if not isinstance(obj, Mapping):
            return None
        ev = str(obj.get("event") or "cmd").strip().lower()
        if ev == "session_start":
            return {
                "_v2_kind": "session_start",
                "host": str(obj.get("host") or "").strip(),
                "user": str(obj.get("user") or "").strip(),
                "session_pid": cls._coerceInt(obj.get("pid")),
                "shell": str(obj.get("shell") or "").strip(),
                "initial_pwd": str(obj.get("pwd") or obj.get("cwd") or "").strip(),
            }
        if ev == "session_end":
            return {"_v2_kind": "session_end"}
        if ev not in ("cmd", "command"):
            return None
        cmd_raw = str(obj.get("cmd") or obj.get("command") or "")
        if not cmd_raw.strip():
            return None
        dur = cls._coerceInt(obj.get("dur_ms"))
        return {
            "_v2_kind": "cmd",
            "format_kind": "metaqs_v2",
            "ts_val": obj.get("ts"),
            "iso_val": str(obj.get("iso") or "").strip(),
            "command": cmd_raw,
            "cwd": str(obj.get("pwd") or obj.get("cwd") or "").strip(),
            "exit_code": cls._coerceInt(
                obj.get("rc") if obj.get("rc") is not None else obj.get("exit_code")
            ),
            "dur_ms": max(0, dur) if dur is not None else None,
            "pid": cls._coerceInt(obj.get("pid")),
            "host": str(obj.get("host") or "").strip(),
            "shell": str(obj.get("shell") or "").strip(),
            "user": str(obj.get("user") or "").strip(),
            "inside_emacs": str(obj.get("inside_emacs") or "").strip(),
            "ssh": str(obj.get("ssh") or "").strip(),
        }

    @classmethod
    def buildRecord(
        cls,
        command: str,
        timestamp_raw: Any = None,
        terminal: str = "",
        host: str = "",
        cwd: str = "",
        exit_code: Optional[int] = None,
        pid: Optional[int] = None,
        user: str = "",
        source_file: str = "",
        line_number: int = 0,
        format_kind: str = "metaqs",
        shell: str = "",
        session_pid: Optional[int] = None,
        initial_pwd: str = "",
        tz: str = DEFAULT_TZ,
        dur_ms: Optional[int] = None,
        inside_emacs: str = "",
        ssh: str = "",
        ts_override: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Redact command and pwd, classify verbs, and compute post-redaction SHA."""
        red = SecretRedactor.redact(command)
        clean_cmd = str(red["text"]).strip()
        cwd_red = SecretRedactor.redact(str(cwd or "").strip())
        clean_cwd = str(cwd_red["text"]).strip()
        red_cnt = int(red["redacted_count"]) + int(cwd_red["redacted_count"])
        red_cats = sorted(set(red["categories"]) | set(cwd_red["categories"]))
        ts = (
            dict(ts_override)
            if ts_override is not None
            else cls.parseTimestamp(timestamp_raw, tz=tz)
        )
        eff_host = str(host or "local").strip() or "local"
        eff_shell = str(shell or terminal or "default").strip() or "default"
        eff_init_pwd = str(initial_pwd or "").strip()
        eff_rc = cls._coerceInt(exit_code)
        eff_pid = cls._coerceInt(session_pid if session_pid is not None else pid)
        eff_dur = max(0, int(dur_ms)) if dur_ms is not None else None
        cls_info = CommandClassifier.classify(clean_cmd)

        hash_obj: Dict[str, Any] = {
            "ts_ms": ts["timestamp_epoch_ms"],
            "host": eff_host,
            "shell": eff_shell,
            "cwd": clean_cwd,
            "initial_pwd": eff_init_pwd,
            "exit_code": eff_rc,
            "session_pid": eff_pid,
            "command": clean_cmd,
        }
        if eff_dur is not None:
            hash_obj["dur_ms"] = eff_dur
        hash_payload = json.dumps(
            hash_obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        sha = hashlib.sha256(hash_payload.encode("utf-8")).hexdigest()
        return {
            "content_sha256": sha,
            "event_id": f"bash_{sha[:20]}",
            "logical_id": f"bash:{eff_host}:{eff_shell}:{ts['timestamp_epoch_ms']}:{sha[:12]}",
            "timestamp_epoch": ts["timestamp_epoch"],
            "timestamp_epoch_ms": ts["timestamp_epoch_ms"],
            "timestamp_utc": ts["timestamp_utc"],
            "date_ymd": ts["date_ymd"],
            "local_ts": ts["local_ts"],
            "tz_assumed": ts["tz_assumed"],
            "host": eff_host,
            "shell": eff_shell,
            "terminal": eff_shell,
            "cwd": clean_cwd,
            "initial_pwd": eff_init_pwd,
            "exit_code": eff_rc,
            "dur_ms": eff_dur,
            "session_pid": eff_pid,
            "pid": eff_pid,
            "user": str(user or "").strip(),
            "inside_emacs": str(inside_emacs or "").strip(),
            "ssh": str(ssh or "").strip(),
            "command": clean_cmd,
            "redacted_count": red_cnt,
            "redacted_categories": red_cats,
            "source_file": str(source_file or ""),
            "line_number": int(line_number),
            "format_kind": str(format_kind or "metaqs"),
            **cls_info,
        }

    @classmethod
    def _flushPending(
        cls, pending: Optional[Dict[str, Any]], def_host: str, def_shell: str, source_file: str,
        tz: str = DEFAULT_TZ
    ) -> Optional[Dict[str, Any]]:
        """Convert pending multiline buffer into a finalized redacted record."""
        if not pending:
            return None
        cmd = "\n".join(pending["lines"]).strip()
        if not cmd:
            return None
        return cls.buildRecord(
            command=cmd, timestamp_raw=pending.get("timestamp_raw"),
            shell=pending.get("shell") or pending.get("terminal") or def_shell,
            host=pending.get("host") or def_host, cwd=pending.get("cwd") or "",
            exit_code=pending.get("exit_code"),
            session_pid=pending.get("session_pid", pending.get("pid")),
            initial_pwd=pending.get("initial_pwd") or "", user=pending.get("user") or "",
            source_file=source_file, line_number=int(pending.get("line_number") or 0),
            format_kind=str(pending.get("format_kind") or "metaqs"), tz=tz
        )

    @staticmethod
    def _metaPending(
        parsed: Mapping[str, Any], session: Mapping[str, Any], def_host: str, def_shell: str,
        line_no: int, start_offset: int = 0
    ) -> Dict[str, Any]:
        """Build mutable pending MetaQS command dict carrying active session meta."""
        sess_shell = str(session.get("shell") or "").strip()
        eff_shell = (
            sess_shell if (sess_shell and "/" not in sess_shell)
            else (def_shell or sess_shell or "default")
        )
        return {
            "format_kind": "metaqs", "timestamp_raw": parsed["timestamp_raw"],
            "exit_code": parsed["exit_code"],
            "host": str(session.get("host") or def_host or "local"), "shell": eff_shell,
            "user": str(session.get("user") or ""), "session_pid": session.get("session_pid"),
            "initial_pwd": str(session.get("initial_pwd") or ""), "line_number": int(line_no),
            "start_offset": int(start_offset), "lines": [str(parsed.get("command") or "")]
        }

    @staticmethod
    def _hasTrailingBackslash(lines: Sequence[str]) -> bool:
        """Return True when the last buffered line ends with an odd backslash run."""
        if not lines:
            return False
        last = lines[-1]
        return ((len(last) - len(last.rstrip("\\"))) % 2) == 1

    @classmethod
    def _handleHashLine(
        cls,
        state: Dict[str, Any],
        line: str,
        line_no: int,
        line_start: int,
        line_end: int,
        host: str,
        shell: str,
        source_file: str,
        tz: str,
    ) -> List[Dict[str, Any]]:
        """Flush pending command on '#' line and update active session header."""
        out: List[Dict[str, Any]] = []
        if state["pending"] is not None:
            rec = cls._flushPending(
                state["pending"], host, shell, source_file, tz=tz
            )
            state["pending"] = None
            if rec is not None:
                out.append(rec)
        hdr = cls.parseSessionHeader(line)
        if hdr is not None:
            state["session"].update(hdr)
        state["safe_offset"] = line_end
        state["safe_line"] = line_no
        return out

    @classmethod
    def _handleV2Line(
        cls,
        state: Dict[str, Any],
        v2: Mapping[str, Any],
        line_no: int,
        line_end: int,
        host: str,
        shell: str,
        source_file: str,
        tz: str,
    ) -> List[Dict[str, Any]]:
        """Flush any v1 pending buffer and process one parsed v2 JSONL event."""
        out: List[Dict[str, Any]] = []
        if state["pending"] is not None:
            rec = cls._flushPending(
                state["pending"], host, shell, source_file, tz=tz
            )
            state["pending"] = None
            if rec is not None:
                out.append(rec)
        kind = v2.get("_v2_kind")
        if kind == "session_start":
            state["session"].update(
                {k: v for k, v in v2.items() if k != "_v2_kind" and v not in ("", None)}
            )
        elif kind == "cmd":
            ts = streams.HostLayout.parseV2Ts(v2.get("ts_val"), v2.get("iso_val"))
            if ts["timestamp_epoch_ms"] > 0:
                sess = state["session"]
                eff_shell = (
                    str(v2.get("shell") or "").strip()
                    or str(sess.get("shell") or "").strip()
                    or shell
                )
                out.append(
                    cls.buildRecord(
                        command=str(v2.get("command") or ""),
                        host=str(v2.get("host") or sess.get("host") or host),
                        shell=eff_shell,
                        cwd=str(v2.get("cwd") or ""),
                        exit_code=v2.get("exit_code"),
                        session_pid=v2.get("pid") if v2.get("pid") is not None else sess.get("session_pid"),
                        initial_pwd=str(sess.get("initial_pwd") or ""),
                        user=str(v2.get("user") or sess.get("user") or ""),
                        source_file=source_file,
                        line_number=line_no,
                        format_kind="metaqs_v2",
                        tz=tz,
                        dur_ms=v2.get("dur_ms"),
                        inside_emacs=str(v2.get("inside_emacs") or ""),
                        ssh=str(v2.get("ssh") or ""),
                        ts_override=ts,
                    )
                )
        state["safe_offset"] = line_end
        state["safe_line"] = line_no
        return out

    @classmethod
    def _stepLine(
        cls,
        state: Dict[str, Any],
        line: str,
        line_no: int,
        line_start: int,
        line_end: int,
        host: str,
        shell: str,
        source_file: str,
        tz: str,
    ) -> List[Dict[str, Any]]:
        """Advance dual v1/v2 Bash parser state by one complete line."""
        if line.lstrip().startswith("{"):
            v2 = cls.parseV2Line(line)
            if v2 is not None:
                return cls._handleV2Line(
                    state, v2, line_no, line_end, host, shell, source_file, tz
                )

        out: List[Dict[str, Any]] = []
        meta_cmd = cls.parseMetaCommand(line)
        if meta_cmd is not None:
            rec = cls._flushPending(
                state["pending"], host, shell, source_file, tz=tz
            )
            if rec is not None:
                out.append(rec)
            state["safe_offset"] = line_start
            state["safe_line"] = line_no - 1
            state["pending"] = cls._metaPending(
                meta_cmd, state["session"], host, shell, line_no, line_start
            )
            return out

        if line.startswith("#"):
            return cls._handleHashLine(
                state, line, line_no, line_start, line_end, host, shell, source_file, tz
            )

        if state["pending"] is not None:
            state["pending"]["lines"].append(line)
            return out

        state["safe_offset"] = line_end
        state["safe_line"] = line_no
        return out

    @classmethod
    def _iterBinary(
        cls,
        raw_fh: BinaryIO,
        host: str,
        shell: str,
        source_file: str,
        start_offset: int,
        start_line: int,
        tz: str,
        initial_session: Optional[Mapping[str, Any]],
        stats_out: Optional[Dict[str, Any]],
    ) -> Iterator[Dict[str, Any]]:
        """Stream plain metaqs.sh logs in binary mode without partial-EOF advance."""
        if start_offset > 0:
            raw_fh.seek(int(start_offset))
        line_no = max(1, int(start_line)) - 1
        state: Dict[str, Any] = {
            "session": dict(initial_session or {}),
            "pending": None,
            "safe_offset": raw_fh.tell(),
            "safe_line": line_no,
        }
        emitted = 0
        incomplete_tail = False

        while True:
            line_start = raw_fh.tell()
            raw_bytes = raw_fh.readline()
            if not raw_bytes:
                break
            line_end = raw_fh.tell()
            line_no += 1
            line = raw_bytes.decode("utf-8", errors="replace").rstrip("\r\n")
            if not raw_bytes.endswith(b"\n"):
                starts_new = bool(cls._META_PREFIX_RE.match(line)) or line.startswith("#")
                if state["pending"] is not None and starts_new:
                    rec = cls._flushPending(
                        state["pending"], host, shell, source_file, tz=tz
                    )
                    state["pending"] = None
                    state["safe_offset"] = line_start
                    state["safe_line"] = line_no - 1
                    if rec is not None:
                        emitted += 1
                        yield rec
                incomplete_tail = True
                break
            for rec in cls._stepLine(
                state, line, line_no, line_start, line_end, host, shell, source_file, tz
            ):
                emitted += 1
                yield rec

        pending = state["pending"]
        if not incomplete_tail and pending is not None:
            if cls._hasTrailingBackslash(pending["lines"]):
                incomplete_tail = True
            else:
                rec = cls._flushPending(pending, host, shell, source_file, tz=tz)
                state["safe_offset"] = raw_fh.tell()
                state["safe_line"] = line_no
                if rec is not None:
                    emitted += 1
                    yield rec

        if stats_out is not None:
            stats_out.update(
                {
                    "source_file": source_file,
                    "host": str(state["session"].get("host") or host or "local"),
                    "shell": shell,
                    "terminal": shell,
                    "start_offset": int(start_offset),
                    "end_offset": int(state["safe_offset"]),
                    "end_line": int(state["safe_line"]),
                    "records_emitted": emitted,
                    "incomplete_tail": incomplete_tail,
                    "session_meta": state["session"],
                }
            )

    @classmethod
    def iterStream(
        cls,
        stream: TextIO,
        terminal: str = "",
        host: str = "",
        source_file: str = "",
        start_line: int = 1,
        default_ts: Any = None,
        shell: str = "",
        tz: str = DEFAULT_TZ,
        initial_session: Optional[Mapping[str, Any]] = None,
        stats_out: Optional[Dict[str, Any]] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield redacted metaqs.sh command records from a text stream in O(1) RAM."""
        eff_shell = str(shell or terminal or "").strip()
        line_no = max(1, int(start_line)) - 1
        state: Dict[str, Any] = {
            "session": dict(initial_session or {}),
            "pending": None,
            "safe_offset": 0,
            "safe_line": line_no,
        }
        emitted = 0
        for raw_line in stream:
            line_no += 1
            line = raw_line.rstrip("\r\n")
            for rec in cls._stepLine(
                state, line, line_no, 0, 0, host, eff_shell, source_file, tz
            ):
                emitted += 1
                yield rec
        rec = cls._flushPending(state["pending"], host, eff_shell, source_file, tz=tz)
        if rec is not None:
            emitted += 1
            yield rec
        if stats_out is not None:
            stats_out.update(
                {
                    "end_line": line_no,
                    "records_emitted": emitted,
                    "session_meta": state["session"],
                }
            )

    @classmethod
    def iterFile(
        cls,
        file_path: str | Path,
        terminal: str = "",
        host: str = "",
        start_offset: int = 0,
        start_line: int = 1,
        shell: str = "",
        tz: str = DEFAULT_TZ,
        source_file: str = "",
        initial_session: Optional[Mapping[str, Any]] = None,
        stats_out: Optional[Dict[str, Any]] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Stream a plain or gzipped v1/v2 Bash log from start_offset in O(1) RAM."""
        fp = Path(file_path).expanduser().resolve()
        inferred = cls.inferMeta(
            fp, default_host=host, default_terminal=terminal, default_shell=shell
        )
        eff_host = inferred["host"]
        eff_shell = inferred["shell"]
        is_v2 = fp.name.endswith((".jsonl", ".jsonl.gz"))
        default_src = (
            streams.HostLayout.bashWatermarkKey(eff_host, eff_shell, filename=fp.name)
            if is_v2
            else streams.HostLayout.bashWatermarkKey(eff_host, eff_shell)
        )
        eff_src = str(source_file or default_src)

        if fp.name.endswith(".gz"):
            gz_stats: Dict[str, Any] = {}
            with gzip.open(fp, "rt", encoding="utf-8", errors="replace") as fh:
                yield from cls.iterStream(
                    fh,
                    host=eff_host,
                    shell=eff_shell,
                    source_file=eff_src,
                    start_line=1,
                    tz=tz,
                    initial_session=initial_session,
                    stats_out=gz_stats,
                )
            if stats_out is not None:
                stats_out.update(
                    {
                        "source_file": eff_src,
                        "host": eff_host,
                        "shell": eff_shell,
                        "terminal": eff_shell,
                        "start_offset": 0,
                        "end_offset": fp.stat().st_size,
                        "end_line": int(gz_stats.get("end_line") or 0),
                        "records_emitted": int(gz_stats.get("records_emitted") or 0),
                        "incomplete_tail": False,
                        "session_meta": gz_stats.get("session_meta") or {},
                    }
                )
            return

        with fp.open("rb") as raw_fh:
            yield from cls._iterBinary(
                raw_fh,
                host=eff_host,
                shell=eff_shell,
                source_file=eff_src,
                start_offset=int(start_offset),
                start_line=int(start_line),
                tz=tz,
                initial_session=initial_session,
                stats_out=stats_out,
            )

    @classmethod
    def iterText(
        cls,
        text: str,
        terminal: str = "",
        host: str = "",
        source_file: str = "<memory>",
        shell: str = "",
        tz: str = DEFAULT_TZ,
        initial_session: Optional[Mapping[str, Any]] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield redacted Bash command records from an in-memory log string."""
        yield from cls.iterStream(
            io.StringIO(text),
            terminal=terminal,
            host=host,
            shell=shell,
            source_file=source_file,
            tz=tz,
            initial_session=initial_session,
        )

    @classmethod
    def discoverFiles(
        cls,
        sources: Sequence[str | Path],
        host_filter: str = "",
        shell_filter: str = "",
    ) -> List[Path]:
        """Discover symlink-safe <host>/bash/<shell>.log files via HostLayout."""
        hits = streams.HostLayout.discoverBash(
            sources, host_filter=host_filter, shell_filter=shell_filter
        )
        return [item["path"] for item in hits]
