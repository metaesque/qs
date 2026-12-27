"""Decoupled JSONL/JSONL.GZ reader for distilled hostmon episode files."""

import datetime
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from mxy.qs import streams  # HostLayout


class EpisodeReader:
    """Discovers and parses distilled hostmon episode JSONL files safely."""

    DEFAULT_TZ: str = streams.HostLayout.DEFAULT_TZ
    DEFAULT_HOST: str = "local"
    KIND_APP_FOCUS: str = "app_focus"
    KIND_HID_IDLE: str = "hid_idle"
    KIND_NET_CONTEXT: str = "net_context"
    KIND_COMPUTE_BURST: str = "compute_burst"
    KIND_LISTENER_CHANGE: str = "security_listener_change"
    KNOWN_KINDS = frozenset(
        {
            KIND_APP_FOCUS,
            KIND_HID_IDLE,
            KIND_NET_CONTEXT,
            KIND_COMPUTE_BURST,
            KIND_LISTENER_CHANGE,
        }
    )

    _YM_RE = re.compile(r"^\d{4}-\d{2}$")
    _YMD_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    _HOST_SAFE_RE = re.compile(r"[^a-z0-9._-]+")
    _GENERIC_DIRS = frozenset(
        {
            "",
            ".",
            "/",
            "raw",
            "host",
            "hostmon",
            "episodes",
            "data",
            "tmp",
            "logs",
        }
    )

    @classmethod
    def normHost(cls, raw_host: Any, fallback: str = DEFAULT_HOST) -> str:
        """Normalize a raw host token into a safe lowercase slug."""
        cleaned = str(raw_host or "").strip().lower()
        if cleaned in (".", "..") or "/" in cleaned or "\\" in cleaned:
            cleaned = ""
        cleaned = cls._HOST_SAFE_RE.sub("-", cleaned).strip("._-")
        if cleaned:
            return cleaned
        fb = cls._HOST_SAFE_RE.sub("-", str(fallback or "").strip().lower()).strip("._-")
        return fb or cls.DEFAULT_HOST

    @classmethod
    def inferHost(
        cls, file_path: str | Path, explicit_host: str = ""
    ) -> str:
        """Infer host slug from explicit override or <host>/<YYYY-MM>/ path."""
        if str(explicit_host or "").strip():
            return cls.normHost(explicit_host)
        fp = Path(file_path)
        parent = fp.parent.name.strip()
        if cls._YM_RE.match(parent):
            grand = fp.parent.parent.name.strip()
            if grand.lower() not in cls._GENERIC_DIRS:
                return cls.normHost(grand)
        elif parent.lower() not in cls._GENERIC_DIRS:
            return cls.normHost(parent)
        return cls.DEFAULT_HOST

    @classmethod
    def _isEpisodeFile(cls, name: str) -> bool:
        """Return True for non-hidden *.jsonl or *.jsonl.gz episode files."""
        low = str(name or "").strip().lower()
        if not low or low.startswith("."):
            return False
        if low.endswith((".bak", ".tmp", ".done", ".quarantined")):
            return False
        return low.endswith(".jsonl") or low.endswith(".jsonl.gz")

    @classmethod
    def _walkDir(cls, root: Path, found: Dict[str, Path]) -> None:
        """Walk root symlink-safely collecting matching episode files."""
        visited: Set[Tuple[int, int]] = set()
        for cur_dir, dir_names, file_names in os.walk(root, followlinks=True):
            cur_p = Path(cur_dir)
            try:
                st = cur_p.stat()
            except OSError:
                dir_names[:] = []
                continue
            key = (int(st.st_dev), int(st.st_ino))
            if key in visited:
                dir_names[:] = []
                continue
            visited.add(key)
            dir_names[:] = sorted(
                d for d in dir_names if not d.startswith((".", "_"))
            )
            for fname in sorted(file_names):
                if not cls._isEpisodeFile(fname):
                    continue
                resolved = (cur_p / fname).resolve()
                found[resolved.as_posix()] = resolved

    @classmethod
    def discoverFiles(
        cls,
        sources: Sequence[str | Path],
        host_filter: str = "",
    ) -> List[Path]:
        """Discover sorted unique *.jsonl and *.jsonl.gz files across sources."""
        found: Dict[str, Path] = {}
        for raw_src in sources:
            if not str(raw_src or "").strip():
                continue
            src = Path(raw_src).expanduser()
            if src.is_file():
                if cls._isEpisodeFile(src.name):
                    res = src.resolve()
                    found[res.as_posix()] = res
            elif src.is_dir():
                cls._walkDir(src, found)

        filt = cls.normHost(host_filter, fallback="") if str(host_filter or "").strip() else ""
        ordered = [found[k] for k in sorted(found.keys())]
        if not filt:
            return ordered
        kept: List[Path] = []
        for fp in ordered:
            inferred = cls.inferHost(fp)
            if inferred == filt or inferred == cls.DEFAULT_HOST:
                kept.append(fp)
        return kept

    @classmethod
    def episodeId(
        cls, host: str, kind: str, ts: float, end_ts: float, title: str
    ) -> str:
        """Compute deterministic 24-hex episode_id matching hostmon schema."""
        key = f"{host}|{kind}|{round(ts, 3):.3f}|{round(end_ts, 3):.3f}|{title}"
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]

    @classmethod
    def contentSha(cls, record: Mapping[str, Any]) -> str:
        """Compute canonical SHA-256 content digest for Tier-1 deduplication."""
        stable = {
            "episode_id": str(record.get("episode_id") or ""),
            "host": str(record.get("host") or ""),
            "kind": str(record.get("kind") or ""),
            "ts": round(float(record.get("ts") or 0.0), 6),
            "end_ts": round(float(record.get("end_ts") or 0.0), 6),
            "title": str(record.get("title") or ""),
            "significance": int(record.get("significance") or 50),
            "privacy_tier": str(record.get("privacy_tier") or "private"),
            "tags": list(record.get("tags") or ()),
            "metrics": dict(record.get("metrics") or {}),
            "attrs": dict(record.get("attrs") or {}),
        }
        body = json.dumps(stable, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(body.encode("utf-8")).hexdigest()

    @staticmethod
    def _parseEpoch(raw_ts: Any, raw_iso: Any = "") -> float:
        """Parse float epoch seconds or ISO-8601 string into UTC epoch."""
        if isinstance(raw_ts, (int, float)) and not isinstance(raw_ts, bool):
            val = float(raw_ts)
            if val > 0.0:
                return val
        iso_s = str(raw_iso or "").strip()
        if iso_s:
            if iso_s.endswith("Z"):
                iso_s = iso_s[:-1] + "+00:00"
            try:
                dt = datetime.datetime.fromisoformat(iso_s)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=datetime.timezone.utc)
                val = dt.timestamp()
                if val > 0.0:
                    return val
            except ValueError:
                return 0.0
        return 0.0

    @staticmethod
    def _utcIso(epoch_sec: float) -> str:
        """Format UTC epoch seconds as ISO-8601 Z string."""
        dt = datetime.datetime.fromtimestamp(epoch_sec, tz=datetime.timezone.utc)
        if dt.microsecond:
            return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    @classmethod
    def parseRecord(
        cls,
        raw: Mapping[str, Any],
        *,
        default_host: str = DEFAULT_HOST,
        tz: str = DEFAULT_TZ,
        source_file: str = "",
    ) -> Optional[Dict[str, Any]]:
        """Validate and normalize one raw hostmon episode JSON object."""
        if not isinstance(raw, Mapping):
            return None
        zone = streams.HostLayout.resolveZone(tz)
        kind = str(raw.get("kind") or "").strip().lower()
        if not kind:
            return None

        ts = cls._parseEpoch(raw.get("ts"), raw.get("iso"))
        if ts <= 0.0:
            return None
        raw_end = cls._parseEpoch(raw.get("end_ts"), raw.get("end_iso"))
        raw_dur = raw.get("duration_sec")
        if raw_end >= ts:
            end_ts = raw_end
        elif isinstance(raw_dur, (int, float)) and not isinstance(raw_dur, bool):
            end_ts = ts + max(0.0, float(raw_dur))
        else:
            end_ts = ts
        dur = round(
            max(
                0.0,
                float(raw_dur)
                if isinstance(raw_dur, (int, float)) and not isinstance(raw_dur, bool)
                else (end_ts - ts),
            ),
            3,
        )

        raw_attrs = raw.get("attrs") if isinstance(raw.get("attrs"), Mapping) else {}
        host = cls.normHost(
            raw.get("host") or raw_attrs.get("host") or default_host,
            fallback=default_host,
        )
        title = str(raw.get("title") or f"{kind} ({host})").strip()
        ep_id = str(raw.get("episode_id") or "").strip()
        if not ep_id:
            ep_id = cls.episodeId(host, kind, ts, end_ts, title)

        dt_loc = datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc).astimezone(zone)
        end_loc = datetime.datetime.fromtimestamp(end_ts, tz=datetime.timezone.utc).astimezone(zone)
        raw_ymd = str(raw.get("date_ymd") or "").strip()
        date_ymd = raw_ymd if cls._YMD_RE.match(raw_ymd) else dt_loc.strftime("%Y-%m-%d")
        raw_ym = str(raw.get("ym") or "").strip()
        ym = raw_ym if cls._YM_RE.match(raw_ym) else date_ymd[:7]

        attrs = {str(k): str(v) for k, v in sorted(raw_attrs.items())}
        attrs["host"] = host
        raw_metrics = raw.get("metrics") if isinstance(raw.get("metrics"), Mapping) else {}
        metrics: Dict[str, float] = {}
        for k, v in sorted(raw_metrics.items()):
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                metrics[str(k)] = round(float(v), 4)
        tags = sorted(
            {
                str(t).strip()
                for t in (raw.get("tags") or ())
                if str(t).strip()
            }
        )
        sig_raw = raw.get("significance")
        sig = int(sig_raw) if isinstance(sig_raw, (int, float)) and not isinstance(sig_raw, bool) else 50
        priv = str(raw.get("privacy_tier") or "private").strip().lower() or "private"

        rec: Dict[str, Any] = {
            "episode_id": ep_id,
            "logical_id": f"hostmon:{host}:{ep_id}",
            "host": host,
            "kind": kind,
            "ts": round(ts, 6),
            "end_ts": round(end_ts, 6),
            "start_epoch_ms": int(round(ts * 1000.0)),
            "end_epoch_ms": int(round(end_ts * 1000.0)),
            "timestamp_utc": cls._utcIso(ts),
            "iso": str(raw.get("iso") or "").strip() or dt_loc.isoformat(timespec="seconds"),
            "end_iso": str(raw.get("end_iso") or "").strip() or end_loc.isoformat(timespec="seconds"),
            "duration_sec": dur,
            "ym": ym,
            "date_ymd": date_ymd,
            "tz_assumed": str(tz or cls.DEFAULT_TZ).strip() or cls.DEFAULT_TZ,
            "title": title,
            "significance": sig,
            "privacy_tier": priv,
            "tags": tags,
            "metrics": metrics,
            "attrs": attrs,
            "source_file": str(source_file or ""),
        }
        rec["content_sha256"] = cls.contentSha(rec)
        return rec

    @classmethod
    def readFromOffset(
        cls,
        file_path: str | Path,
        *,
        start_offset: int = 0,
        start_line: int = 1,
        tz: str = DEFAULT_TZ,
        host: str = "",
        host_filter: str = "",
    ) -> Dict[str, Any]:
        """Read and normalize episode JSONL lines from byte offset or gzip file."""
        eff_tz = str(tz or cls.DEFAULT_TZ).strip() or cls.DEFAULT_TZ
        streams.HostLayout.resolveZone(eff_tz)
        fp = Path(file_path).expanduser().resolve()
        inferred = cls.inferHost(fp, explicit_host=host)
        filt = cls.normHost(host_filter, fallback="") if str(host_filter or "").strip() else ""
        is_gz = fp.name.lower().endswith(".gz")

        records: List[Dict[str, Any]] = []
        malformed = 0
        filtered = 0
        line_no = 0 if is_gz else max(0, int(start_line) - 1)
        end_offset = 0

        if is_gz:
            with gzip.open(fp, "rb") as fh:
                for raw_line in fh:
                    line_no += 1
                    rec, is_bad, is_filt = cls._parseLine(
                        raw_line, inferred, eff_tz, fp.as_posix(), filt
                    )
                    malformed += is_bad
                    filtered += is_filt
                    if rec is not None:
                        records.append(rec)
            end_offset = int(fp.stat().st_size)
        else:
            with fp.open("rb") as fh:
                fh.seek(max(0, int(start_offset)))
                for raw_line in fh:
                    line_no += 1
                    rec, is_bad, is_filt = cls._parseLine(
                        raw_line, inferred, eff_tz, fp.as_posix(), filt
                    )
                    malformed += is_bad
                    filtered += is_filt
                    if rec is not None:
                        records.append(rec)
                end_offset = int(fh.tell())

        return {
            "records": records,
            "end_offset": end_offset,
            "line_number": line_no,
            "malformed_lines": malformed,
            "filtered_out": filtered,
        }

    @classmethod
    def _parseLine(
        cls,
        raw_line: bytes,
        default_host: str,
        tz: str,
        source_file: str,
        host_filter: str,
    ) -> Tuple[Optional[Dict[str, Any]], int, int]:
        """Decode one JSONL line and apply optional host filter."""
        text = raw_line.decode("utf-8", errors="replace").strip()
        if not text:
            return None, 0, 0
        try:
            obj = json.loads(text)
        except ValueError:
            return None, 1, 0
        rec = cls.parseRecord(
            obj, default_host=default_host, tz=tz, source_file=source_file
        )
        if rec is None:
            return None, 1, 0
        if host_filter and rec["host"] != host_filter:
            return None, 0, 1
        return rec, 0, 0
