"""Safe temp-snapshot SQLite reader for local Chrome History profiles."""

import datetime
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import tempfile
from typing import Any, Dict, Iterator, List, Mapping, Optional, Set, Tuple

from .UrlScrubber import UrlScrubber


class HistoryReader:
    """Reads Chrome profile History SQLite DBs via isolated temp snapshots."""

    DEFAULT_PROFILE = "primary"
    HISTORY_FILENAME = "History"
    FORM_FEED = "\x0c"
    LOG_FILE_RE = re.compile(r"^log-(\d{8})T(\d{6})Z\.txt$")
    TS_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})(?:\.(\d{1,6}))?Z$")
    SQLITE_MAGIC = b"SQLite format 3\x00"
    WEBKIT_EPOCH_OFFSET_US = 11644473600000000
    MIN_VALID_UNIX_SEC = 946684800.0
    MAX_VALID_UNIX_SEC = 4102444800.0
    COPY_CHUNK_BYTES = 1024 * 1024

    CORE_TRANSITIONS: Dict[int, str] = {
        0: "link", 1: "typed", 2: "auto_bookmark", 3: "auto_subframe", 4: "manual_subframe",
        5: "generated", 6: "auto_toplevel", 7: "form_submit", 8: "reload", 9: "keyword",
        10: "keyword_generated"
    }

    QUALIFIER_MASKS: Tuple[Tuple[int, str], ...] = (
        (0x01000000, "forward_back"), (0x02000000, "from_address_bar"), (0x04000000, "home_page"),
        (0x10000000, "chain_start"), (0x20000000, "chain_end"), (0x40000000, "client_redirect"),
        (0x80000000, "server_redirect")
    )

    VISIT_SOURCES: Dict[int, str] = {
        0: "synced", 1: "browsed", 2: "extension", 3: "firefox_imported", 4: "ie_imported",
        5: "safari_imported"
    }

    @classmethod
    def validateProfile(cls, profile: Optional[str] = None) -> str:
        """Validate a non-traversing Chrome profile name (default primary)."""
        raw = cls.DEFAULT_PROFILE if profile is None else str(profile)
        cleaned = raw.strip()
        if (
            not cleaned
            or cleaned in (".", "..")
            or "/" in cleaned
            or "\\" in cleaned
            or "\x00" in cleaned
        ):
            raise ValueError(f"Invalid Chrome profile name: {profile!r}")
        return cleaned

    @classmethod
    def defaultChromeRoot(cls, paths: Any) -> Path:
        """Return qs/data/raw/chrome path without creating directories."""
        return Path(paths.dataDir()) / "raw" / "chrome"

    @classmethod
    def discoverProfiles(cls, chrome_root: str | Path) -> List[str]:
        """Return sorted profile directory names under chrome_root following symlinks."""
        root = Path(chrome_root).expanduser()
        if not root.is_dir():
            return []
        profiles: List[str] = []
        for entry in sorted(root.iterdir(), key=lambda p: p.name):
            name = entry.name
            if name.startswith((".", "_")) or name.upper() == "README":
                continue
            try:
                if not entry.is_dir():
                    continue
                profiles.append(cls.validateProfile(name))
            except (OSError, ValueError):
                continue
        return profiles

    @classmethod
    def _collectProfileLogs(
        cls, prof_dir: Path, profile: str, rel_prefix: str = ""
    ) -> List[Dict[str, Any]]:
        """Collect non-empty qchrome log-*.txt files inside one profile dir."""
        found: List[Dict[str, Any]] = []
        if not prof_dir.is_dir():
            return found
        for fp in sorted(prof_dir.iterdir(), key=lambda p: p.name):
            if not cls.LOG_FILE_RE.match(fp.name):
                continue
            try:
                if not fp.is_file():
                    continue
                st = fp.stat()
            except OSError:
                continue
            if st.st_size <= 0:
                continue
            rel_path = f"{rel_prefix}/{fp.name}" if rel_prefix else f"{profile}/{fp.name}"
            found.append(
                { "profile": profile, "path": fp, "rel_path": rel_path, "filename": fp.name,
                "size_bytes": int(st.st_size), "mtime_ns": int(st.st_mtime_ns), }
            )
        return found

    @classmethod
    def discoverLogs(
        cls, chrome_root: str | Path, profile: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Discover non-empty log-*.txt files across symlinked profile subdirs."""
        root = Path(chrome_root).expanduser()
        if not root.is_dir():
            return []
        if profile is not None and str(profile).strip():
            eff_prof = cls.validateProfile(profile)
            cand_dir = root / eff_prof
            if cand_dir.is_dir():
                return cls._collectProfileLogs(cand_dir, eff_prof)
            return []
        out: List[Dict[str, Any]] = []
        for prof in cls.discoverProfiles(root):
            out.extend(cls._collectProfileLogs(root / prof, prof))
        return out

    @classmethod
    def parseTimestamp(cls, raw_ts: Any) -> Dict[str, Any]:
        """Parse explicit UTC <YYYYMMDDTHHMMSS.mmmZ> timestamp into ms fields."""
        empty = {
            "valid": False, "timestamp_epoch": 0.0, "timestamp_epoch_ms": 0, "timestamp_utc": "",
            "date_ymd": ""
        }
        text = str(raw_ts or "").strip()
        m = cls.TS_RE.match(text)
        if not m:
            return empty
        yr, mo, dy, hr, mn, sc = (int(m.group(i)) for i in range(1, 7))
        frac = (m.group(7) or "").ljust(6, "0")[:6]
        us = int(frac)
        ms = us // 1000
        try:
            dt = datetime.datetime(yr, mo, dy, hr, mn, sc, us, tzinfo=datetime.timezone.utc)
        except ValueError:
            return empty
        base_sec = int(dt.replace(microsecond=0).timestamp())
        utc_ms = base_sec * 1000 + ms
        epoch_sec = utc_ms / 1000.0
        if epoch_sec < cls.MIN_VALID_UNIX_SEC or epoch_sec > cls.MAX_VALID_UNIX_SEC:
            return empty
        return {
            "valid": True, "timestamp_epoch": round(epoch_sec, 6), "timestamp_epoch_ms": utc_ms,
            "timestamp_utc": f"{dt.strftime('%Y-%m-%dT%H:%M:%S')}.{ms:03d}Z",
            "date_ymd": dt.strftime("%Y-%m-%d")
        }

    @classmethod
    def dedupKey(
        cls, profile: Optional[str], utc_ms: int, scrubbed_url: str
    ) -> Tuple[str, int, str]:
        """Return canonical idempotent (profile, utc_ms, scrubbed_url) tuple."""
        return (cls.validateProfile(profile), int(utc_ms), str(scrubbed_url).strip())

    @classmethod
    def parseLine(
        cls, raw_line: str, profile: Optional[str] = None, *, source_file: str = ""
    ) -> Optional[Dict[str, Any]]:
        """Parse one 3-field form-feed (0x0c) qchrome history line into a visit."""
        clean = str(raw_line or "").rstrip("\r\n")
        if not clean:
            return None
        parts = clean.split(cls.FORM_FEED, 2)
        if len(parts) != 3:
            return None
        ts = cls.parseTimestamp(parts[0])
        if not ts["valid"]:
            return None
        scrubbed = UrlScrubber.scrubUrl(parts[1])
        if not scrubbed["url"]:
            return None
        eff_prof = cls.validateProfile(profile)
        utc_ms = int(ts["timestamp_epoch_ms"])
        d_key = cls.dedupKey(eff_prof, utc_ms, scrubbed["url"])
        seed = json.dumps(
            {"profile": d_key[0], "utc_ms": d_key[1], "url": d_key[2]}, sort_keys=True,
            ensure_ascii=False
        )
        sha = hashlib.sha256(seed.encode("utf-8")).hexdigest()
        eid = f"chv_{sha[:20]}"
        title = parts[2].replace(cls.FORM_FEED, " ").strip()
        return {
            "profile": eff_prof,
            "utc_ms": utc_ms,
            "timestamp_epoch": float(ts["timestamp_epoch"]),
            "timestamp_epoch_ms": utc_ms,
            "timestamp_utc": str(ts["timestamp_utc"]),
            "date_ymd": str(ts["date_ymd"]),
            "visit_duration_us": 0,
            "visit_duration_sec": 0.0,
            "url": scrubbed["url"],
            "scheme": scrubbed["scheme"],
            "domain": scrubbed["domain"],
            "path": scrubbed["path"],
            "title": title,
            "search_query": scrubbed["search_query"],
            "search_param": scrubbed["search_param"],
            "search_engine": scrubbed["search_engine"],
            "is_auth_redirect": bool(scrubbed["is_auth_redirect"]),
            "transition": "",
            "visit_source": "qchrome",
            "source_file": str(source_file or ""),
            "redacted_count": int(scrubbed["redacted_count"]),
            "redacted_params": list(scrubbed["redacted_params"]),
            "content_sha256": sha,
            "event_id": eid,
            "logical_id": eid,
        }

    @classmethod
    def iterLogFile(
        cls, log_path: str | Path, profile: Optional[str] = None, *,
        stats_out: Optional[Dict[str, Any]] = None,
        seen_keys: Optional[Set[Tuple[str, int, str]]] = None
    ) -> Iterator[Dict[str, Any]]:
        """Stream scrubbed visits from one qchrome form-feed log-*.txt file."""
        fp = Path(log_path).expanduser()
        eff_prof = cls.validateProfile(profile or fp.parent.name)
        stats: Dict[str, int] = {
            "lines_read": 0, "records_emitted": 0, "deduplicated": 0, "skipped_malformed": 0,
            "skipped_corrupt_ts": 0, "skipped_empty_url": 0, "redacted_entries": 0,
            "redacted_params": 0, "auth_redirects": 0
        }
        try:
            if not fp.is_file() or fp.stat().st_size <= 0:
                if stats_out is not None:
                    stats_out.update(stats)
                return
        except OSError:
            if stats_out is not None:
                stats_out.update(stats)
            return

        local_seen = seen_keys if seen_keys is not None else set()
        src_lbl = f"{eff_prof}/{fp.name}"
        try:
            with fp.open("r", encoding="utf-8", errors="replace") as fh:
                for raw_line in fh:
                    clean = raw_line.rstrip("\r\n")
                    if not clean:
                        continue
                    stats["lines_read"] += 1
                    parts = clean.split(cls.FORM_FEED, 2)
                    if len(parts) != 3:
                        stats["skipped_malformed"] += 1
                        continue
                    if not cls.parseTimestamp(parts[0])["valid"]:
                        stats["skipped_corrupt_ts"] += 1
                        continue
                    rec = cls.parseLine(clean, profile=eff_prof, source_file=src_lbl)
                    if rec is None:
                        stats["skipped_empty_url"] += 1
                        continue
                    d_key = cls.dedupKey(eff_prof, rec["utc_ms"], rec["url"])
                    if d_key in local_seen:
                        stats["deduplicated"] += 1
                        continue
                    local_seen.add(d_key)
                    stats["records_emitted"] += 1
                    rc = int(rec["redacted_count"])
                    if rc > 0:
                        stats["redacted_entries"] += 1
                        stats["redacted_params"] += rc
                    if rec["is_auth_redirect"]:
                        stats["auth_redirects"] += 1
                    yield rec
        finally:
            if stats_out is not None:
                stats_out.update(stats)

    @classmethod
    def resolveHistoryPath(
        cls, paths: Any, profile: Optional[str] = None,
        explicit_history: Optional[str | Path] = None
    ) -> Path:
        """Resolve literal Chrome History file path following symlinks safely."""
        if explicit_history is not None and str(explicit_history).strip():
            cand = Path(explicit_history).expanduser()
            if cand.is_dir():
                return cand / cls.HISTORY_FILENAME
            return cand
        eff_prof = cls.validateProfile(profile)
        return cls.defaultChromeRoot(paths) / eff_prof / cls.HISTORY_FILENAME

    @classmethod
    def webkitToUtc(cls, webkit_us: Any) -> Dict[str, Any]:
        """Convert Chrome WebKit microseconds since 1601-01-01 to UTC fields."""
        empty = {
            "valid": False, "webkit_us": 0, "unix_us": 0, "timestamp_epoch": 0.0,
            "timestamp_epoch_ms": 0, "timestamp_utc": "", "date_ymd": ""
        }
        try:
            w_us = int(webkit_us)
        except (TypeError, ValueError):
            return empty
        if w_us <= 0:
            return empty
        unix_us = w_us - cls.WEBKIT_EPOCH_OFFSET_US
        epoch_sec = unix_us / 1_000_000.0
        if epoch_sec < cls.MIN_VALID_UNIX_SEC or epoch_sec > cls.MAX_VALID_UNIX_SEC:
            return empty
        try:
            dt = datetime.datetime.fromtimestamp(epoch_sec, tz=datetime.timezone.utc)
        except (OSError, OverflowError, ValueError):
            return empty
        ts_utc = (
            dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ") if dt.microsecond
            else dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        )
        return {
            "valid": True,
            "webkit_us": w_us,
            "unix_us": unix_us,
            "timestamp_epoch": round(epoch_sec, 6),
            "timestamp_epoch_ms": unix_us // 1000,
            "timestamp_utc": ts_utc,
            "date_ymd": dt.strftime("%Y-%m-%d"),
        }

    @classmethod
    def decodeTransition(cls, raw_transition: Any) -> Dict[str, Any]:
        """Decode Chromium core transition mask and qualifier bitflags."""
        try:
            raw_val = int(raw_transition or 0)
        except (TypeError, ValueError):
            raw_val = 0
        unsigned = raw_val & 0xFFFFFFFF
        core_id = unsigned & 0xFF
        core = cls.CORE_TRANSITIONS.get(core_id, f"unknown_{core_id}")
        qualifiers = [label for mask, label in cls.QUALIFIER_MASKS if (unsigned & mask)]
        return {"core": core, "core_id": core_id, "qualifiers": qualifiers, "raw": unsigned}

    @classmethod
    def _copyFile(cls, src: Path, dst: Path) -> None:
        """Stream-copy src into dst in read-only binary chunks."""
        with src.open("rb") as rfh, dst.open("wb") as wfh:
            while True:
                buf = rfh.read(cls.COPY_CHUNK_BYTES)
                if not buf:
                    break
                wfh.write(buf)

    @classmethod
    def _snapshotHistory(cls, history_path: Path, snap_dir: Path) -> Path:
        """Copy History plus adjacent -wal and -shm files into snap_dir."""
        real_src = history_path.resolve()
        if not real_src.is_file():
            raise FileNotFoundError(f"Chrome History file not found: {history_path}")
        snap_db = snap_dir / cls.HISTORY_FILENAME
        cls._copyFile(real_src, snap_db)
        for suffix in ("-wal", "-shm"):
            sidecar = real_src.parent / f"{real_src.name}{suffix}"
            if sidecar.is_file():
                cls._copyFile(sidecar, snap_dir / f"{cls.HISTORY_FILENAME}{suffix}")
        return snap_db

    @staticmethod
    def _openSnapshot(snap_db: Path) -> sqlite3.Connection:
        """Open isolated snapshot DB with PRAGMA query_only enabled."""
        conn = sqlite3.connect(str(snap_db))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON;")
        return conn

    @classmethod
    def inspectSchema(cls, conn: sqlite3.Connection) -> Dict[str, Set[str]]:
        """Inspect available Chromium History tables and columns via PRAGMA."""
        cur = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        tables = {str(r[0]) for r in cur.fetchall()}
        schema: Dict[str, Set[str]] = {}
        for tbl in ("urls", "visits", "visit_source", "keyword_search_terms"):
            if tbl not in tables:
                schema[tbl] = set()
                continue
            cols = conn.execute(f"PRAGMA table_info({tbl})").fetchall()
            schema[tbl] = {str(row[1]) for row in cols}
        return schema

    @classmethod
    def probeHistory(cls, history_path: str | Path) -> Dict[str, Any]:
        """Snapshot and return max_visit_id, last_visit_time_us, and row count."""
        hp = Path(history_path).expanduser()
        if not hp.is_file():
            return {
                "exists": False, "history_path": str(hp), "max_visit_id": 0,
                "last_visit_time_us": 0, "visit_count": 0, "tables": []
            }
        with tempfile.TemporaryDirectory() as tmp:
            snap_db = cls._snapshotHistory(hp, Path(tmp).resolve())
            conn = cls._openSnapshot(snap_db)
            try:
                schema = cls.inspectSchema(conn)
                if not schema.get("visits"):
                    return {
                        "exists": True,
                        "history_path": str(hp.resolve()),
                        "max_visit_id": 0,
                        "last_visit_time_us": 0,
                        "visit_count": 0,
                        "tables": sorted(k for k, v in schema.items() if v),
                    }
                row = conn.execute(
                    "SELECT COALESCE(MAX(id), 0), COALESCE(MAX(visit_time), 0), "
                    "COUNT(*) FROM visits"
                ).fetchone()
                return {
                    "exists": True,
                    "history_path": str(hp.resolve()),
                    "max_visit_id": int(row[0] or 0),
                    "last_visit_time_us": int(row[1] or 0),
                    "visit_count": int(row[2] or 0),
                    "tables": sorted(k for k, v in schema.items() if v),
                }
            finally:
                conn.close()

    @classmethod
    def _buildQuery(
        cls,
        schema: Mapping[str, Set[str]],
        min_visit_id: int,
        min_visit_time_us: int,
    ) -> Tuple[str, List[Any]]:
        """Build schema-adaptive SQL query over visits, urls, and side tables."""
        v_cols = schema.get("visits") or set()
        u_cols = schema.get("urls") or set()
        vs_cols = schema.get("visit_source") or set()
        kw_cols = schema.get("keyword_search_terms") or set()

        def _vcol(name: str, default_sql: str) -> str:
            return f"v.{name}" if name in v_cols else default_sql

        def _ucol(name: str, default_sql: str) -> str:
            return f"u.{name}" if name in u_cols else default_sql

        vs_join = ""
        vs_expr = "NULL"
        if "id" in vs_cols and "source" in vs_cols:
            vs_join = "LEFT JOIN visit_source vs ON vs.id = v.id"
            vs_expr = "vs.source"

        kw_expr = "''"
        if "url_id" in kw_cols:
            if "term" in kw_cols and "normalized_term" in kw_cols:
                term_sql = "COALESCE(NULLIF(k.term, ''), k.normalized_term)"
            elif "term" in kw_cols:
                term_sql = "k.term"
            elif "normalized_term" in kw_cols:
                term_sql = "k.normalized_term"
            else:
                term_sql = "''"
            if term_sql != "''":
                kw_expr = (
                    f"(SELECT {term_sql} FROM keyword_search_terms k "
                    f"WHERE k.url_id = u.id LIMIT 1)"
                )

        where_sql = ""
        params: List[Any] = []
        if min_visit_id > 0 and min_visit_time_us > 0:
            where_sql = "WHERE (v.id > ? OR v.visit_time > ?)"
            params.extend([int(min_visit_id), int(min_visit_time_us)])
        elif min_visit_id > 0:
            where_sql = "WHERE v.id > ?"
            params.append(int(min_visit_id))
        elif min_visit_time_us > 0:
            where_sql = "WHERE v.visit_time > ?"
            params.append(int(min_visit_time_us))

        sql = (
            "SELECT "
            "v.id AS visit_id, "
            "v.url AS url_id, "
            "v.visit_time AS visit_time, "
            f"{_vcol('from_visit', '0')} AS from_visit, "
            f"{_vcol('transition', '0')} AS transition, "
            f"{_vcol('visit_duration', '0')} AS visit_duration, "
            f"{_vcol('opener_visit', '0')} AS opener_visit, "
            f"{_vcol('originating_cache_guid', "''")} AS originating_cache_guid, "
            "u.url AS raw_url, "
            f"{_ucol('title', "''")} AS title, "
            f"{_ucol('visit_count', '0')} AS visit_count, "
            f"{_ucol('typed_count', '0')} AS typed_count, "
            f"{_ucol('hidden', '0')} AS hidden, "
            f"{vs_expr} AS visit_source, "
            f"{kw_expr} AS keyword_term "
            "FROM visits v "
            "JOIN urls u ON u.id = v.url "
            f"{vs_join} "
            f"{where_sql} "
            "ORDER BY v.visit_time ASC, v.id ASC"
        )
        return sql, params

    @classmethod
    def _buildRecord(
        cls,
        row: sqlite3.Row,
        profile: str,
    ) -> Optional[Dict[str, Any]]:
        """Convert one SQLite row into a scrubbed, hashed Chrome visit dict."""
        ts = cls.webkitToUtc(row["visit_time"])
        if not ts["valid"]:
            return None

        scrubbed = UrlScrubber.scrubUrl(
            str(row["raw_url"] or ""),
            keyword_term=str(row["keyword_term"] or ""),
        )
        if not scrubbed["url"]:
            return None

        trans = cls.decodeTransition(row["transition"])
        dur_us = max(0, int(row["visit_duration"] or 0))
        vs_raw = row["visit_source"]
        vs_label = (
            cls.VISIT_SOURCES.get(int(vs_raw), f"source_{int(vs_raw)}")
            if vs_raw is not None
            else ""
        )

        visit_id = int(row["visit_id"])
        rec: Dict[str, Any] = {
            "profile": profile,
            "visit_id": visit_id,
            "url_id": int(row["url_id"]),
            "from_visit": int(row["from_visit"] or 0),
            "opener_visit": int(row["opener_visit"] or 0),
            "originating_cache_guid": str(row["originating_cache_guid"] or ""),
            "visit_time_us": int(ts["webkit_us"]),
            "timestamp_epoch": float(ts["timestamp_epoch"]),
            "timestamp_epoch_ms": int(ts["timestamp_epoch_ms"]),
            "timestamp_utc": str(ts["timestamp_utc"]),
            "date_ymd": str(ts["date_ymd"]),
            "visit_duration_us": dur_us,
            "visit_duration_sec": round(dur_us / 1_000_000.0, 3),
            "url": scrubbed["url"],
            "scheme": scrubbed["scheme"],
            "domain": scrubbed["domain"],
            "path": scrubbed["path"],
            "title": str(row["title"] or "").strip(),
            "search_query": scrubbed["search_query"],
            "search_param": scrubbed["search_param"],
            "search_engine": scrubbed["search_engine"],
            "transition": trans["core"],
            "transition_id": trans["core_id"],
            "transition_qualifiers": trans["qualifiers"],
            "visit_source": vs_label,
            "visit_count": int(row["visit_count"] or 0),
            "typed_count": int(row["typed_count"] or 0),
            "hidden": bool(int(row["hidden"] or 0)),
            "redacted_count": int(scrubbed["redacted_count"]),
            "redacted_params": list(scrubbed["redacted_params"]),
        }

        hash_seed = {
            "profile": rec["profile"],
            "visit_id": rec["visit_id"],
            "visit_time_us": rec["visit_time_us"],
            "url": rec["url"],
            "title": rec["title"],
            "search_query": rec["search_query"],
            "transition": rec["transition"],
            "visit_duration_us": rec["visit_duration_us"],
        }
        canonical = json.dumps(hash_seed, sort_keys=True, ensure_ascii=False)
        sha = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        rec["content_sha256"] = sha
        rec["event_id"] = f"chv_{sha[:20]}"
        return rec

    @classmethod
    def _isSqliteFile(cls, file_path: Path) -> bool:
        """Return True when file_path is a readable SQLite 3 database file."""
        try:
            if not file_path.is_file() or file_path.stat().st_size < len(cls.SQLITE_MAGIC):
                return False
            with file_path.open("rb") as fh:
                return fh.read(len(cls.SQLITE_MAGIC)) == cls.SQLITE_MAGIC
        except OSError:
            return False

    @classmethod
    def _iterDirLogs(
        cls,
        dir_path: Path,
        profile: Optional[str],
        stats_out: Optional[Dict[str, Any]],
    ) -> Iterator[Dict[str, Any]]:
        """Stream deduplicated form-feed visits from a chrome root or profile dir."""
        direct = cls._collectProfileLogs(
            dir_path, cls.validateProfile(profile or dir_path.name)
        )
        targets = direct if direct else cls.discoverLogs(dir_path, profile=profile)
        seen: Set[Tuple[str, int, str]] = set()
        agg: Dict[str, Any] = {
            "files_scanned": len(targets),
            "lines_read": 0,
            "records_emitted": 0,
            "deduplicated": 0,
            "skipped_malformed": 0,
            "skipped_corrupt_ts": 0,
            "skipped_empty_url": 0,
            "redacted_entries": 0,
            "redacted_params": 0,
            "auth_redirects": 0,
        }
        try:
            for item in targets:
                f_stats: Dict[str, Any] = {}
                for rec in cls.iterLogFile(
                    item["path"],
                    profile=item["profile"],
                    stats_out=f_stats,
                    seen_keys=seen,
                ):
                    yield rec
                for k in (
                    "lines_read",
                    "records_emitted",
                    "deduplicated",
                    "skipped_malformed",
                    "skipped_corrupt_ts",
                    "skipped_empty_url",
                    "redacted_entries",
                    "redacted_params",
                    "auth_redirects",
                ):
                    agg[k] += int(f_stats.get(k) or 0)
        finally:
            if stats_out is not None:
                stats_out.update(agg)

    @classmethod
    def _iterSqliteVisits(
        cls,
        hp: Path,
        profile: Optional[str],
        min_visit_id: int,
        min_visit_time_us: int,
        stats_out: Optional[Dict[str, Any]],
    ) -> Iterator[Dict[str, Any]]:
        """Yield scrubbed Chrome visits from a legacy SQLite History snapshot."""
        eff_prof = cls.validateProfile(profile)
        stats = {
            "rows_read": 0,
            "records_emitted": 0,
            "skipped_corrupt_ts": 0,
            "skipped_empty_url": 0,
            "max_visit_id": int(min_visit_id),
            "last_visit_time_us": int(min_visit_time_us),
            "redacted_entries": 0,
            "redacted_params": 0,
        }
        with tempfile.TemporaryDirectory() as tmp:
            snap_db = cls._snapshotHistory(hp, Path(tmp).resolve())
            conn = cls._openSnapshot(snap_db)
            try:
                schema = cls.inspectSchema(conn)
                if not (schema.get("visits") and schema.get("urls")):
                    return
                sql, params = cls._buildQuery(
                    schema, min_visit_id=min_visit_id, min_visit_time_us=min_visit_time_us
                )
                for row in conn.execute(sql, params):
                    stats["rows_read"] += 1
                    vid = int(row["visit_id"])
                    vtime = int(row["visit_time"] or 0)
                    stats["max_visit_id"] = max(stats["max_visit_id"], vid)
                    stats["last_visit_time_us"] = max(stats["last_visit_time_us"], vtime)
                    if not cls.webkitToUtc(vtime)["valid"]:
                        stats["skipped_corrupt_ts"] += 1
                        continue
                    rec = cls._buildRecord(row, eff_prof)
                    if rec is None:
                        stats["skipped_empty_url"] += 1
                        continue
                    stats["records_emitted"] += 1
                    rc = int(rec["redacted_count"])
                    if rc > 0:
                        stats["redacted_entries"] += 1
                        stats["redacted_params"] += rc
                    yield rec
            finally:
                conn.close()
                if stats_out is not None:
                    stats_out.update(stats)

    @classmethod
    def iterVisits(
        cls,
        history_path: str | Path,
        profile: Optional[str] = None,
        min_visit_id: int = 0,
        min_visit_time_us: int = 0,
        stats_out: Optional[Dict[str, Any]] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield scrubbed Chrome visits from qchrome form-feed logs or legacy DB."""
        hp = Path(history_path).expanduser()
        if hp.is_dir():
            yield from cls._iterDirLogs(hp, profile=profile, stats_out=stats_out)
            return
        if not hp.is_file():
            if stats_out is not None:
                stats_out.update({"records_emitted": 0})
            return
        if cls._isSqliteFile(hp):
            yield from cls._iterSqliteVisits(
                hp,
                profile=profile,
                min_visit_id=min_visit_id,
                min_visit_time_us=min_visit_time_us,
                stats_out=stats_out,
            )
            return
        yield from cls.iterLogFile(hp, profile=profile, stats_out=stats_out)

    @classmethod
    def readVisits(
        cls,
        history_path: str | Path,
        profile: Optional[str] = None,
        min_visit_id: int = 0,
        min_visit_time_us: int = 0,
        stats_out: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Read all matching scrubbed Chrome visits into a list."""
        return list(
            cls.iterVisits(
                history_path,
                profile=profile,
                min_visit_id=min_visit_id,
                min_visit_time_us=min_visit_time_us,
                stats_out=stats_out,
            )
        )
