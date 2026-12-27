"""Wire-exact streaming parser for WMH Python VLC wrapper vlc.log files."""

import datetime
import gzip
import hashlib
from pathlib import Path
import posixpath
import re
import shlex
from typing import Any, Dict, Iterator, List, Mapping, Optional, Tuple
import urllib.parse

from mxy.qs import streams  # HostLayout


class VlcLogReader:
    """Parses vlc.log envelopes, dual UTC/local timestamps, and 5 templates."""

    DEFAULT_HOST = "default"
    DEFAULT_LEGACY_TZ = "Asia/Makassar"
    UTC_CUTOFF_ISO = "2023-04-02T14:00:00Z"

    KIND_COMMAND = "command"
    KIND_START = "start"
    KIND_PERCENT_JUMP = "percent_jump"
    KIND_SIMPLE = "simple"
    KIND_SPECIAL = "special"
    KIND_UNKNOWN = "unknown"

    SPECIAL_COMMANDS = frozenset(
        {
            "INFO",
            "NOTE",
            "SHOW_NOTES",
            "NEXT_SCENE",
            "PREV_SCENE",
            "NEXT_NOTE",
            "PREV_NOTE",
            "EDIT",
            "DOWNLOAD",
            "RATING",
            "URL",
            "SYMLINK",
            "ADD_TAG",
        }
    )

    _ENVELOPE_RE = re.compile(
        r"^(?P<ts>\d{8}\.\d{6}Z?)\s+pid=(?P<pid>\d+) (?P<action>.+)$"
    )
    _TS_RE = re.compile(
        r"^(\d{4})(\d{2})(\d{2})\.(\d{2})(\d{2})(\d{2})(Z)?$"
    )
    _COMMAND_RE = re.compile(r"^COMMAND:\s*(?P<args>.*)$")
    _START_RE = re.compile(
        r"^started watching (?P<url>.+) with duration (?P<dur>-?\d+)$"
    )
    _PERCENT_JUMP_RE = re.compile(
        r"^jump from (?P<from>-?\d+)s to (?P<to>-?\d+)s$"
    )
    _SIMPLE_RE = re.compile(r"^simple (?P<key>.) (?P<cmd>.+)$")
    _SPECIAL_RE = re.compile(r"^special (?P<cmd>.+)$")
    _SPECIAL_JUMP_RE = re.compile(r"^jump\s+(?P<delta>[+-]?\d+)$")

    _VALUE_FLAGS = frozenset(
        {
            "--rate",
            "--start-time",
            "--stop-time",
            "--run-time",
            "--rc-host",
            "--intf",
            "--extraintf",
            "--sout",
            "--sub-file",
            "--logfile",
            "--config",
            "-I",
        }
    )
    _GENERIC_PARENTS = frozenset(
        {"", ".", "/", "raw", "host", "vlc", "logs", "tmp"}
    )

    @classmethod
    def parseTs(
        cls,
        raw_ts: Any,
        legacy_tz: str = DEFAULT_LEGACY_TZ,
        tz_overrides: Optional[Mapping[str, str]] = None,
    ) -> Dict[str, Any]:
        """Parse YYYYMMDD.HHMMSS[Z] using UTC for Z or legacy_tz/overrides."""
        empty = {
            "timestamp_epoch": 0.0,
            "timestamp_epoch_ms": 0,
            "timestamp_utc": "",
            "date_ymd": "",
            "local_ts": "",
            "tz_assumed": "",
            "is_utc_explicit": False,
        }
        cleaned = str(raw_ts or "").strip()
        m = cls._TS_RE.match(cleaned)
        if not m:
            return empty

        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hour, minute, sec = int(m.group(4)), int(m.group(5)), int(m.group(6))
        is_utc = bool(m.group(7))
        local_ymd = f"{year:04d}-{month:02d}-{day:02d}"

        if is_utc:
            tz_obj: datetime.tzinfo = datetime.timezone.utc
            tz_assumed = "UTC"
        else:
            ov_tz = (tz_overrides or {}).get(local_ymd)
            eff_tz = str(ov_tz or legacy_tz or cls.DEFAULT_LEGACY_TZ).strip()
            eff_tz = eff_tz or cls.DEFAULT_LEGACY_TZ
            tz_obj = streams.HostLayout.resolveZone(eff_tz)
            tz_assumed = eff_tz

        try:
            dt_local = datetime.datetime(
                year, month, day, hour, minute, sec, tzinfo=tz_obj
            )
        except ValueError:
            return empty

        dt_utc = dt_local.astimezone(datetime.timezone.utc)
        epoch_sec = dt_utc.timestamp()
        if epoch_sec <= 0:
            return empty
        return {
            "timestamp_epoch": round(epoch_sec, 6),
            "timestamp_epoch_ms": int(round(epoch_sec * 1000.0)),
            "timestamp_utc": dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "date_ymd": dt_utc.strftime("%Y-%m-%d"),
            "local_ts": cleaned,
            "tz_assumed": tz_assumed,
            "is_utc_explicit": is_utc,
        }

    @classmethod
    def decodeMedia(cls, raw_url: str) -> Dict[str, Any]:
        """Keep verbatim media_url while decoding file:/// path and media_dir."""
        url = str(raw_url or "").strip()
        if not url or url == "?":
            return {
                "media_url": url or "?",
                "media_path": "",
                "media_dir": "",
                "media_name": "",
                "is_unknown_media": True,
            }
        if url.startswith("file://"):
            parsed = urllib.parse.urlparse(url)
            decoded = urllib.parse.unquote(parsed.path)
            if parsed.netloc and parsed.netloc.lower() != "localhost":
                decoded = f"/{parsed.netloc}{decoded}"
            return {
                "media_url": url,
                "media_path": decoded,
                "media_dir": posixpath.dirname(decoded),
                "media_name": posixpath.basename(decoded),
                "is_unknown_media": False,
            }
        if "://" in url:
            parsed = urllib.parse.urlparse(url)
            dec_path = urllib.parse.unquote(parsed.path)
            dir_part = posixpath.dirname(dec_path)
            return {
                "media_url": url,
                "media_path": "",
                "media_dir": f"{parsed.scheme}://{parsed.netloc}{dir_part}",
                "media_name": posixpath.basename(dec_path) or parsed.netloc,
                "is_unknown_media": False,
            }
        return {
            "media_url": url,
            "media_path": url,
            "media_dir": posixpath.dirname(url),
            "media_name": posixpath.basename(url),
            "is_unknown_media": False,
        }

    @classmethod
    def _parseCommand(cls, raw_args: str) -> Dict[str, Any]:
        """Parse COMMAND: launch args extracting --rate and source paths."""
        try:
            tokens = shlex.split(raw_args)
        except ValueError:
            tokens = raw_args.split()
        rate: Optional[float] = None
        sources: List[str] = []
        idx = 0
        while idx < len(tokens):
            tok = tokens[idx]
            if tok == "--rate" and idx + 1 < len(tokens):
                rate = cls._parseFloat(tokens[idx + 1])
                idx += 2
                continue
            if tok.startswith("--rate="):
                rate = cls._parseFloat(tok.split("=", 1)[1])
                idx += 1
                continue
            if tok in cls._VALUE_FLAGS:
                idx += 2
                continue
            if tok.startswith("-"):
                idx += 1
                continue
            sources.append(tok)
            idx += 1
        out: Dict[str, Any] = {
            "action_kind": cls.KIND_COMMAND,
            "cli_args": raw_args,
            "initial_sources": sources,
        }
        if rate is not None and rate > 0:
            out["rate"] = rate
        return out

    @staticmethod
    def _parseFloat(raw: str) -> Optional[float]:
        """Parse finite positive float token or return None."""
        try:
            val = float(raw)
        except (TypeError, ValueError):
            return None
        return val if val > 0 else None

    @classmethod
    def _parseSimple(cls, key: str, cmd: str) -> Dict[str, Any]:
        """Parse single-char simple command preserving literal spacebar key."""
        clean_cmd = cmd.strip()
        parts = clean_cmd.split(None, 1)
        cmd_name = parts[0] if parts else ""
        cmd_arg = parts[1].strip() if len(parts) > 1 else ""
        return {
            "action_kind": cls.KIND_SIMPLE,
            "key": key,
            "vlc_cmd": clean_cmd,
            "vlc_cmd_name": cmd_name,
            "vlc_cmd_arg": cmd_arg,
        }

    @classmethod
    def _parseSpecial(cls, cmd: str) -> Dict[str, Any]:
        """Parse special wrapper command including relative jump +/-N."""
        clean_cmd = cmd.strip()
        m_jump = cls._SPECIAL_JUMP_RE.match(clean_cmd)
        if m_jump:
            return {
                "action_kind": cls.KIND_SPECIAL,
                "special_cmd": clean_cmd,
                "special_name": "jump",
                "jump_delta_sec": int(m_jump.group("delta")),
            }
        parts = clean_cmd.split(None, 1)
        return {
            "action_kind": cls.KIND_SPECIAL,
            "special_cmd": clean_cmd,
            "special_name": parts[0] if parts else "",
        }

    @classmethod
    def parseAction(cls, raw_action: str) -> Dict[str, Any]:
        """Classify and parse one action payload across all 5 wrapper forms."""
        m_cmd = cls._COMMAND_RE.match(raw_action)
        if m_cmd:
            return cls._parseCommand(m_cmd.group("args").strip())

        m_start = cls._START_RE.match(raw_action)
        if m_start:
            media = cls.decodeMedia(m_start.group("url"))
            return {
                "action_kind": cls.KIND_START,
                "duration_sec": int(m_start.group("dur")),
                **media,
            }

        m_pct = cls._PERCENT_JUMP_RE.match(raw_action)
        if m_pct:
            from_s = int(m_pct.group("from"))
            to_s = int(m_pct.group("to"))
            return {
                "action_kind": cls.KIND_PERCENT_JUMP,
                "from_sec": from_s,
                "to_sec": to_s,
                "jump_delta_sec": to_s - from_s,
            }

        m_simple = cls._SIMPLE_RE.match(raw_action)
        if m_simple:
            return cls._parseSimple(m_simple.group("key"), m_simple.group("cmd"))

        m_spec = cls._SPECIAL_RE.match(raw_action)
        if m_spec:
            return cls._parseSpecial(m_spec.group("cmd"))

        return {"action_kind": cls.KIND_UNKNOWN}

    @classmethod
    def parseLine(
        cls,
        line: str,
        host: str = DEFAULT_HOST,
        legacy_tz: str = DEFAULT_LEGACY_TZ,
        tz_overrides: Optional[Mapping[str, str]] = None,
        source_file: str = "",
        line_number: int = 0,
        seq: int = 0,
    ) -> Optional[Dict[str, Any]]:
        """Parse one vlc.log line into a canonical Tier-1 record or None."""
        raw = str(line or "").rstrip("\r\n")
        if not raw.strip():
            return None
        m = cls._ENVELOPE_RE.match(raw)
        if not m:
            return None

        raw_ts = m.group("ts")
        pid = int(m.group("pid"))
        raw_action = m.group("action")
        ts_meta = cls.parseTs(
            raw_ts, legacy_tz=legacy_tz, tz_overrides=tz_overrides
        )
        if ts_meta["timestamp_epoch_ms"] <= 0:
            return None

        eff_host = str(host or cls.DEFAULT_HOST).strip() or cls.DEFAULT_HOST
        action_meta = cls.parseAction(raw_action)
        digest_src = f"{eff_host}\x00{raw_ts}\x00{pid}\x00{raw_action}\x00{seq}"
        sha = hashlib.sha256(digest_src.encode("utf-8")).hexdigest()
        eid = f"vlc:{sha[:16]}"

        rec: Dict[str, Any] = {
            "event_id": eid,
            "logical_id": eid,
            "content_sha256": sha,
            "host": eff_host,
            "pid": pid,
            "raw_action": raw_action,
            "source_file": str(source_file or ""),
            "line_number": int(line_number),
            **ts_meta,
            **action_meta,
        }
        return rec

    @classmethod
    def iterText(
        cls,
        text: str,
        host: str = DEFAULT_HOST,
        legacy_tz: str = DEFAULT_LEGACY_TZ,
        tz_overrides: Optional[Mapping[str, str]] = None,
        source_file: str = "",
        start_line: int = 1,
        stats_out: Optional[Dict[str, Any]] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield parsed Tier-1 records from in-memory vlc.log text."""
        seen_keys: Dict[Tuple[str, int, str], int] = {}
        parsed = skipped = legacy_n = utc_n = 0
        line_no = int(start_line) - 1
        for raw_line in text.splitlines():
            line_no += 1
            if not raw_line.strip():
                continue
            m = cls._ENVELOPE_RE.match(raw_line.rstrip("\r\n"))
            if not m:
                skipped += 1
                continue
            dup_key = (m.group("ts"), int(m.group("pid")), m.group("action"))
            seq = seen_keys.get(dup_key, 0)
            seen_keys[dup_key] = seq + 1
            rec = cls.parseLine(
                raw_line,
                host=host,
                legacy_tz=legacy_tz,
                tz_overrides=tz_overrides,
                source_file=source_file,
                line_number=line_no,
                seq=seq,
            )
            if rec is None:
                skipped += 1
                continue
            parsed += 1
            if rec["is_utc_explicit"]:
                utc_n += 1
            else:
                legacy_n += 1
            yield rec

        if stats_out is not None:
            stats_out.update(
                {
                    "records_parsed": parsed,
                    "skipped_lines": skipped,
                    "legacy_ts_count": legacy_n,
                    "utc_ts_count": utc_n,
                    "last_line": line_no,
                }
            )

    @classmethod
    def iterFile(
        cls,
        file_path: str | Path,
        host: str = DEFAULT_HOST,
        start_offset: int = 0,
        start_line: int = 1,
        legacy_tz: str = DEFAULT_LEGACY_TZ,
        tz_overrides: Optional[Mapping[str, str]] = None,
        source_file: str = "",
        stats_out: Optional[Dict[str, Any]] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Stream vlc.log[.gz] from byte offset without advancing past partial EOF."""
        fp = Path(file_path).expanduser().resolve()
        is_gz = fp.name.endswith(".gz")
        seen_keys: Dict[Tuple[str, int, str], int] = {}
        parsed = skipped = legacy_n = utc_n = 0
        line_no = int(start_line) - 1
        end_off = int(start_offset) if not is_gz else 0

        opener = gzip.open if is_gz else open
        with opener(fp, "rb") as fh:
            if not is_gz and start_offset > 0:
                fh.seek(int(start_offset))
                end_off = fh.tell()
            while True:
                line_start = fh.tell() if not is_gz else 0
                raw_b = fh.readline()
                if not raw_b:
                    break
                if not is_gz and not raw_b.endswith(b"\n"):
                    end_off = line_start
                    break
                line_no += 1
                if not is_gz:
                    end_off = fh.tell()
                text_line = raw_b.decode("utf-8", errors="replace")
                if not text_line.strip():
                    continue
                m = cls._ENVELOPE_RE.match(text_line.rstrip("\r\n"))
                if not m:
                    skipped += 1
                    continue
                dup_key = (m.group("ts"), int(m.group("pid")), m.group("action"))
                seq = seen_keys.get(dup_key, 0)
                seen_keys[dup_key] = seq + 1
                rec = cls.parseLine(
                    text_line,
                    host=host,
                    legacy_tz=legacy_tz,
                    tz_overrides=tz_overrides,
                    source_file=source_file or fp.name,
                    line_number=line_no,
                    seq=seq,
                )
                if rec is None:
                    skipped += 1
                    continue
                parsed += 1
                if rec["is_utc_explicit"]:
                    utc_n += 1
                else:
                    legacy_n += 1
                yield rec

        if stats_out is not None:
            stats_out.update(
                {
                    "end_offset": fp.stat().st_size if is_gz else end_off,
                    "last_line": line_no,
                    "records_parsed": parsed,
                    "skipped_lines": skipped,
                    "legacy_ts_count": legacy_n,
                    "utc_ts_count": utc_n,
                }
            )

    @classmethod
    def inferHost(cls, path: str | Path, default_host: str = "") -> str:
        """Infer host scope from path or fall back to default_host/'default'."""
        exp = str(default_host or "").strip()
        if exp:
            return exp
        p = Path(path)
        parent = p.parent.name.strip()
        grand = p.parent.parent.name.strip() if p.parent.parent else ""
        if parent.lower() == "vlc" and grand.lower() not in cls._GENERIC_PARENTS:
            return grand
        if parent and parent.lower() not in cls._GENERIC_PARENTS:
            return parent
        return cls.DEFAULT_HOST
