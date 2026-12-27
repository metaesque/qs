"""Symlink-safe per-host MetaQS log discovery and local timestamp parser."""

import datetime
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Sequence, Set, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class HostLayout:
    """Resolves qs/data/raw/host layouts and MetaQS local/UTC timestamps."""

    DEFAULT_TZ = "America/Edmonton"
    EMACS_LOG_NAME = "emacs.log"
    BASH_SUBDIR = "bash"
    EMACS_SUBDIR = "emacs"
    FORMAT_V1 = "v1"
    FORMAT_V2 = "v2"
    _V2_JSONL_RE = re.compile(r"^\d{4}-\d{2}\.jsonl(?:\.gz)?$")
    _ISO_OFFSET_RE = re.compile(r"(Z|[+-]\d{2}:?\d{2})$")

    _META_TS_RE = re.compile(
        r"^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})(?:\.(\d{1,6}))?(Z)?$"
    )
    _GENERIC_PARENTS = frozenset(
        {"", ".", "/", "raw", "host", "emacs", "bash", "logs", "tmp"}
    )

    @classmethod
    def defaultHostRoot(cls, paths: Any) -> Path:
        """Return qs/data/raw/host path via paths.rawHostDir without mkdir."""
        if hasattr(paths, "rawHostDir"):
            return Path(paths.rawHostDir())
        return Path(paths.dataDir()) / "raw" / "host"

    @classmethod
    def resolveZone(cls, tz_name: str = DEFAULT_TZ) -> ZoneInfo:
        """Resolve an IANA timezone name or raise ValueError when unknown."""
        clean = str(tz_name or cls.DEFAULT_TZ).strip() or cls.DEFAULT_TZ
        try:
            return ZoneInfo(clean)
        except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
            raise ValueError(f"Unknown timezone: {clean!r}") from exc

    @classmethod
    def parseMetaTs(
        cls, raw_ts: Any, tz_name: str = DEFAULT_TZ
    ) -> Dict[str, Any]:
        """Parse 15- or 22-char MetaQS timestamp (optional Z) into UTC fields."""
        empty = {
            "timestamp_epoch": 0.0,
            "timestamp_epoch_ms": 0,
            "timestamp_utc": "",
            "date_ymd": "",
            "local_ts": "",
            "tz_assumed": "",
        }
        cleaned = str(raw_ts or "").strip()
        if not cleaned:
            return empty
        match = cls._META_TS_RE.match(cleaned)
        if not match:
            return empty

        year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
        hour, minute, sec = int(match.group(4)), int(match.group(5)), int(match.group(6))
        frac = match.group(7) or ""
        usec = int(frac.ljust(6, "0")) if frac else 0
        is_utc = bool(match.group(8))

        if is_utc:
            tz_obj: datetime.tzinfo = datetime.timezone.utc
            tz_assumed = "UTC"
        else:
            eff_tz = str(tz_name or cls.DEFAULT_TZ).strip() or cls.DEFAULT_TZ
            tz_obj = cls.resolveZone(eff_tz)
            tz_assumed = eff_tz

        try:
            dt_local = datetime.datetime(
                year, month, day, hour, minute, sec, usec, tzinfo=tz_obj
            )
        except ValueError:
            return empty

        dt_utc = dt_local.astimezone(datetime.timezone.utc)
        epoch_sec = dt_utc.timestamp()
        if epoch_sec <= 0:
            return empty
        ts_utc = (
            dt_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            if dt_utc.microsecond
            else dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        )
        return {
            "timestamp_epoch": round(epoch_sec, 6),
            "timestamp_epoch_ms": int(round(epoch_sec * 1000.0)),
            "timestamp_utc": ts_utc,
            "date_ymd": dt_utc.strftime("%Y-%m-%d"),
            "local_ts": cleaned,
            "tz_assumed": tz_assumed,
        }

    @classmethod
    def parseV2Ts(
        cls, ts_val: Any = None, iso_val: Any = ""
    ) -> Dict[str, Any]:
        """Parse v2 float UTC epoch ts and local iso numeric UTC offset."""
        empty = {
            "timestamp_epoch": 0.0,
            "timestamp_epoch_ms": 0,
            "timestamp_utc": "",
            "date_ymd": "",
            "local_ts": "",
            "tz_assumed": "",
        }
        iso_clean = str(iso_val or "").strip()
        epoch_sec: float = 0.0
        if isinstance(ts_val, (int, float)) and not isinstance(ts_val, bool):
            val = float(ts_val)
            epoch_sec = val / 1000.0 if val >= 1e11 else val
        elif isinstance(ts_val, str) and re.fullmatch(r"\d+(?:\.\d+)?", ts_val.strip()):
            val = float(ts_val.strip())
            epoch_sec = val / 1000.0 if val >= 1e11 else val

        tz_label = "UTC"
        if iso_clean:
            m_off = cls._ISO_OFFSET_RE.search(iso_clean)
            if m_off:
                off_tok = m_off.group(1)
                tz_label = "UTC" if off_tok == "Z" else off_tok
            if epoch_sec <= 0.0:
                iso_norm = (
                    iso_clean[:-1] + "+00:00"
                    if iso_clean.endswith("Z")
                    else re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", iso_clean)
                )
                try:
                    dt_p = datetime.datetime.fromisoformat(iso_norm)
                    if dt_p.tzinfo is None:
                        dt_p = dt_p.replace(tzinfo=datetime.timezone.utc)
                    epoch_sec = dt_p.astimezone(datetime.timezone.utc).timestamp()
                except ValueError:
                    epoch_sec = 0.0

        if epoch_sec <= 0.0:
            return empty
        dt_utc = datetime.datetime.fromtimestamp(
            epoch_sec, tz=datetime.timezone.utc
        )
        ts_utc = (
            dt_utc.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            if dt_utc.microsecond
            else dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        )
        return {
            "timestamp_epoch": round(epoch_sec, 6),
            "timestamp_epoch_ms": int(round(epoch_sec * 1000.0)),
            "timestamp_utc": ts_utc,
            "date_ymd": dt_utc.strftime("%Y-%m-%d"),
            "local_ts": iso_clean or ts_utc,
            "tz_assumed": tz_label,
        }

    @staticmethod
    def _stripLogExt(filename: str) -> str:
        """Strip trailing .log.gz or .log suffix while preserving stem case."""
        name = str(filename or "").strip()
        if name.endswith(".log.gz") and len(name) > 7:
            return name[:-7]
        if name.endswith(".log") and len(name) > 4:
            return name[:-4]
        if name.endswith(".gz") and len(name) > 3:
            return name[:-3]
        return Path(name).stem if name else ""

    @staticmethod
    def _matchesFilter(value: str, filt: str) -> bool:
        """Return True when filt is empty or matches value case-insensitively."""
        clean = str(filt or "").strip().lower()
        return (not clean) or (str(value or "").strip().lower() == clean)

    @staticmethod
    def _safeResolve(path: Path) -> Path:
        """Resolve symlinks safely without failing on unresolvable leaves."""
        try:
            return path.resolve()
        except OSError:
            return path

    @classmethod
    def emacsWatermarkKey(
        cls,
        host: str,
        filename: str = EMACS_LOG_NAME,
        *,
        subdir: str = "",
    ) -> str:
        """Return canonical <host>/emacs.log or <host>/emacs/<file> key."""
        eff_host = str(host or "local").strip() or "local"
        eff_file = str(filename or cls.EMACS_LOG_NAME).strip() or cls.EMACS_LOG_NAME
        clean_sub = str(subdir or "").strip().strip("/")
        if clean_sub:
            return f"{eff_host}/{clean_sub}/{eff_file}"
        return f"{eff_host}/{eff_file}"

    @classmethod
    def bashWatermarkKey(
        cls, host: str, shell: str, filename: str = ""
    ) -> str:
        """Return canonical v1 <host>/bash/<shell>.log or v2 monthly key."""
        eff_host = str(host or "local").strip() or "local"
        eff_shell = (
            cls._stripLogExt(shell)
            if str(shell or "").endswith((".log", ".log.gz"))
            else str(shell or "").strip()
        )
        eff_shell = eff_shell or "default"
        clean_fn = str(filename or "").strip()
        if clean_fn:
            return f"{eff_host}/{cls.BASH_SUBDIR}/{eff_shell}/{clean_fn}"
        return f"{eff_host}/{cls.BASH_SUBDIR}/{eff_shell}.log"

    @classmethod
    def inferEmacsHost(
        cls, path: str | Path, default_host: str = ""
    ) -> str:
        """Infer host from <host>/emacs.log or <host>/emacs/YYYY-MM.jsonl."""
        exp = str(default_host or "").strip()
        if exp:
            return exp
        p = Path(path)
        parent = p.parent.name.strip()
        if parent.lower() == cls.EMACS_SUBDIR:
            grand = p.parent.parent.name.strip() if p.parent.parent else ""
            if grand and grand.lower() not in cls._GENERIC_PARENTS:
                return grand
            return "local"
        if parent and parent.lower() not in cls._GENERIC_PARENTS:
            return parent
        return "local"

    @classmethod
    def inferBashMeta(
        cls,
        path: str | Path,
        default_host: str = "",
        default_shell: str = "",
    ) -> Dict[str, str]:
        """Infer host and exact-case shell from v1 or v2 monthly Bash path."""
        p = Path(path)
        parent = p.parent.name.strip()
        grand = p.parent.parent.name.strip() if p.parent.parent else ""
        great = (
            p.parent.parent.parent.name.strip()
            if (p.parent.parent and p.parent.parent.parent)
            else ""
        )
        is_v2 = p.name.endswith((".jsonl", ".jsonl.gz"))
        if is_v2 and grand.lower() == cls.BASH_SUBDIR:
            shell = str(default_shell or "").strip() or parent or "default"
            host = str(default_host or "").strip()
            if not host and great.lower() not in cls._GENERIC_PARENTS:
                host = great
            return {"host": host or "local", "shell": shell}

        shell = str(default_shell or "").strip() or cls._stripLogExt(p.name) or "default"
        host = str(default_host or "").strip()
        if not host:
            if parent.lower() == cls.BASH_SUBDIR and grand.lower() not in cls._GENERIC_PARENTS:
                host = grand
            elif parent.lower() not in cls._GENERIC_PARENTS:
                host = parent
        return {"host": host or "local", "shell": shell}

    @classmethod
    def _iterHostDirs(
        cls, root: Path, host_filter: str = ""
    ) -> List[Tuple[str, Path]]:
        """List (host, path) under root, deduplicating intra-root symlink aliases."""
        try:
            entries = sorted(os.scandir(root), key=lambda e: e.name)
        except OSError:
            return []
        real_ents = []
        link_ents = []
        for ent in entries:
            if ent.name.startswith(".") or not cls._matchesFilter(ent.name, host_filter):
                continue
            if ent.is_symlink():
                if ent.is_dir(follow_symlinks=True):
                    link_ents.append(ent)
            elif ent.is_dir(follow_symlinks=False):
                real_ents.append(ent)

        seen_real: Set[Path] = set()
        found: List[Tuple[str, Path]] = []
        for ent in (*real_ents, *link_ents):
            cand = Path(ent.path)
            real_dir = cls._safeResolve(cand)
            if real_dir in seen_real:
                continue
            seen_real.add(real_dir)
            found.append((ent.name, cand))
        return found

    @classmethod
    def _appendEmacs(
        cls,
        host: str,
        file_path: Path,
        seen_files: Set[Path],
        out: List[Dict[str, Any]],
        *,
        rel_key: str = "",
        format_version: str = FORMAT_V1,
    ) -> None:
        """Append one deduplicated Emacs v1 or v2 log target descriptor."""
        real_fp = cls._safeResolve(file_path)
        if real_fp in seen_files or not file_path.is_file():
            return
        seen_files.add(real_fp)
        key = rel_key or cls.emacsWatermarkKey(host, cls.EMACS_LOG_NAME)
        out.append(
            {
                "host": host,
                "path": real_fp,
                "rel_key": key,
                "format_version": format_version,
            }
        )

    @classmethod
    def _scanEmacsV2Dir(
        cls,
        host: str,
        emacs_dir: Path,
        seen_files: Set[Path],
        out: List[Dict[str, Any]],
    ) -> None:
        """Scan <host>/emacs/ for chronologically sorted YYYY-MM.jsonl[.gz] files."""
        try:
            entries = sorted(os.scandir(emacs_dir), key=lambda e: e.name)
        except OSError:
            return
        for ent in entries:
            if ent.name.startswith(".") or not ent.is_file(follow_symlinks=True):
                continue
            if not cls._V2_JSONL_RE.match(ent.name):
                continue
            cls._appendEmacs(
                host,
                Path(ent.path),
                seen_files,
                out,
                rel_key=cls.emacsWatermarkKey(host, ent.name, subdir=cls.EMACS_SUBDIR),
                format_version=cls.FORMAT_V2,
            )

    @classmethod
    def _scanEmacsHostDir(
        cls,
        host: str,
        host_dir: Path,
        seen_files: Set[Path],
        out: List[Dict[str, Any]],
    ) -> bool:
        """Scan one <host>/ dir for v1 emacs.log[.gz] and v2 emacs/YYYY-MM.jsonl[.gz]."""
        found_any = False
        for fname in (cls.EMACS_LOG_NAME, f"{cls.EMACS_LOG_NAME}.gz"):
            cand = host_dir / fname
            if cand.is_file():
                cls._appendEmacs(
                    host,
                    cand,
                    seen_files,
                    out,
                    rel_key=cls.emacsWatermarkKey(host, fname),
                    format_version=cls.FORMAT_V1,
                )
                found_any = True
        v2_dir = host_dir / cls.EMACS_SUBDIR
        if v2_dir.is_dir():
            before = len(out)
            cls._scanEmacsV2Dir(host, v2_dir, seen_files, out)
            found_any = found_any or (len(out) > before)
        return found_any

    @classmethod
    def discoverEmacs(
        cls,
        sources: Sequence[str | Path],
        host_filter: str = "",
    ) -> List[Dict[str, Any]]:
        """Discover v1 emacs.log[.gz] and v2 emacs/YYYY-MM.jsonl[.gz] files."""
        out: List[Dict[str, Any]] = []
        seen_files: Set[Path] = set()

        for raw_src in sources:
            src = Path(raw_src).expanduser()
            if src.is_file():
                host = cls.inferEmacsHost(src)
                if cls._matchesFilter(host, host_filter):
                    is_v2 = src.name.endswith((".jsonl", ".jsonl.gz"))
                    key = (
                        cls.emacsWatermarkKey(host, src.name, subdir=cls.EMACS_SUBDIR)
                        if is_v2
                        else cls.emacsWatermarkKey(host, src.name)
                    )
                    cls._appendEmacs(
                        host,
                        src,
                        seen_files,
                        out,
                        rel_key=key,
                        format_version=cls.FORMAT_V2 if is_v2 else cls.FORMAT_V1,
                    )
                continue
            if not src.is_dir():
                continue
            if src.name.lower() == cls.EMACS_SUBDIR:
                parent = src.parent.name.strip()
                host = parent if parent.lower() not in cls._GENERIC_PARENTS else "local"
                if cls._matchesFilter(host, host_filter):
                    cls._scanEmacsV2Dir(host, src, seen_files, out)
                continue
            has_direct = (
                (src / cls.EMACS_LOG_NAME).is_file()
                or (src / f"{cls.EMACS_LOG_NAME}.gz").is_file()
                or (src / cls.EMACS_SUBDIR).is_dir()
            )
            if has_direct:
                host = src.name or "local"
                if cls._matchesFilter(host, host_filter):
                    cls._scanEmacsHostDir(host, src, seen_files, out)
                continue
            for host, host_dir in cls._iterHostDirs(src, host_filter=host_filter):
                cls._scanEmacsHostDir(host, host_dir, seen_files, out)

        out.sort(
            key=lambda item: (
                item["host"].lower(),
                0 if item.get("format_version") == cls.FORMAT_V1 else 1,
                item["rel_key"],
            )
        )
        return out

    @classmethod
    def _scanBashShellDir(
        cls,
        host: str,
        shell: str,
        shell_dir: Path,
        seen_files: Set[Path],
        out: List[Dict[str, Any]],
    ) -> None:
        """Scan <host>/bash/<shell>/ for chronological YYYY-MM.jsonl[.gz] logs."""
        try:
            entries = sorted(os.scandir(shell_dir), key=lambda e: e.name)
        except OSError:
            return
        for ent in entries:
            if ent.name.startswith(".") or not ent.is_file(follow_symlinks=True):
                continue
            if not cls._V2_JSONL_RE.match(ent.name):
                continue
            real_fp = cls._safeResolve(Path(ent.path))
            if real_fp in seen_files:
                continue
            seen_files.add(real_fp)
            out.append(
                {
                    "host": host,
                    "shell": shell,
                    "path": real_fp,
                    "rel_key": cls.bashWatermarkKey(host, shell, filename=ent.name),
                    "format_version": cls.FORMAT_V2,
                }
            )

    @classmethod
    def _scanBashDir(
        cls,
        host: str,
        bash_dir: Path,
        shell_filter: str,
        seen_files: Set[Path],
        out: List[Dict[str, Any]],
    ) -> None:
        """Scan <host>/bash/ for v1 <shell>.log[.gz] and v2 <shell>/YYYY-MM.jsonl[.gz]."""
        try:
            entries = sorted(os.scandir(bash_dir), key=lambda e: e.name)
        except OSError:
            return
        for ent in entries:
            if ent.name.startswith("."):
                continue
            if ent.is_dir(follow_symlinks=True):
                shell = ent.name.strip()
                if shell and cls._matchesFilter(shell, shell_filter):
                    cls._scanBashShellDir(host, shell, Path(ent.path), seen_files, out)
                continue
            if not ent.is_file(follow_symlinks=True):
                continue
            if not ent.name.endswith((".log", ".log.gz")):
                continue
            shell = cls._stripLogExt(ent.name)
            if not shell or not cls._matchesFilter(shell, shell_filter):
                continue
            real_fp = cls._safeResolve(Path(ent.path))
            if real_fp in seen_files:
                continue
            seen_files.add(real_fp)
            out.append(
                {
                    "host": host,
                    "shell": shell,
                    "path": real_fp,
                    "rel_key": cls.bashWatermarkKey(host, shell),
                    "format_version": cls.FORMAT_V1,
                }
            )

    @classmethod
    def discoverBash(
        cls,
        sources: Sequence[str | Path],
        host_filter: str = "",
        shell_filter: str = "",
    ) -> List[Dict[str, Any]]:
        """Discover v1 <shell>.log[.gz] and v2 <shell>/YYYY-MM.jsonl[.gz] logs."""
        out: List[Dict[str, Any]] = []
        seen_files: Set[Path] = set()

        for raw_src in sources:
            src = Path(raw_src).expanduser()
            if src.is_file():
                meta = cls.inferBashMeta(src)
                if cls._matchesFilter(meta["host"], host_filter) and cls._matchesFilter(
                    meta["shell"], shell_filter
                ):
                    real_fp = cls._safeResolve(src)
                    if real_fp not in seen_files:
                        seen_files.add(real_fp)
                        is_v2 = src.name.endswith((".jsonl", ".jsonl.gz"))
                        key = (
                            cls.bashWatermarkKey(meta["host"], meta["shell"], filename=src.name)
                            if is_v2
                            else cls.bashWatermarkKey(meta["host"], meta["shell"])
                        )
                        out.append(
                            {
                                "host": meta["host"],
                                "shell": meta["shell"],
                                "path": real_fp,
                                "rel_key": key,
                                "format_version": cls.FORMAT_V2 if is_v2 else cls.FORMAT_V1,
                            }
                        )
                continue
            if not src.is_dir():
                continue
            direct_bash = src / cls.BASH_SUBDIR
            if direct_bash.is_dir():
                host = src.name or "local"
                if cls._matchesFilter(host, host_filter):
                    cls._scanBashDir(host, direct_bash, shell_filter, seen_files, out)
                continue
            if src.name.lower() == cls.BASH_SUBDIR:
                parent = src.parent.name.strip()
                host = parent if parent.lower() not in cls._GENERIC_PARENTS else "local"
                if cls._matchesFilter(host, host_filter):
                    cls._scanBashDir(host, src, shell_filter, seen_files, out)
                continue
            if src.parent.name.lower() == cls.BASH_SUBDIR:
                grand = src.parent.parent.name.strip() if src.parent.parent else ""
                host = grand if grand.lower() not in cls._GENERIC_PARENTS else "local"
                shell = src.name.strip()
                if cls._matchesFilter(host, host_filter) and cls._matchesFilter(
                    shell, shell_filter
                ):
                    cls._scanBashShellDir(host, shell, src, seen_files, out)
                continue
            for host, host_dir in cls._iterHostDirs(src, host_filter=host_filter):
                bash_dir = host_dir / cls.BASH_SUBDIR
                if bash_dir.is_dir():
                    cls._scanBashDir(host, bash_dir, shell_filter, seen_files, out)

        out.sort(
            key=lambda item: (
                item["host"].lower(),
                item["shell"].lower(),
                0 if item.get("format_version") == cls.FORMAT_V1 else 1,
                item["rel_key"],
            )
        )
        return out
