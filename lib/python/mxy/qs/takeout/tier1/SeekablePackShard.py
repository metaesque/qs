"""O(1) seekable multi-member gzip pack-shard store partitioned by UTC time."""

import gzip
import json
from pathlib import Path, PurePosixPath
import re
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Set, Tuple


class SeekablePackShard:
    """Stores deduplicated JSON records in seekable UTC-partitioned gzip shards."""

    INDEX_FILENAME = "index.jsonl"
    PACKS_DIRNAME = "packs"
    DEFAULT_MAX_SHARD_BYTES = 64 * 1024 * 1024
    DEFAULT_DAY_PROMOTE_BYTES = 128 * 1024 * 1024
    DEFAULT_DAY_PROMOTE_COUNT = 50000
    GRANULARITIES = frozenset({"auto", "month", "day"})

    _ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
    _PART_RE = re.compile(r"_p(\d{3,})\.jsonl\.gz$")

    def __init__(
        self,
        root_dir: str | Path,
        max_shard_bytes: int = DEFAULT_MAX_SHARD_BYTES,
        day_promote_bytes: int = DEFAULT_DAY_PROMOTE_BYTES,
        day_promote_count: int = DEFAULT_DAY_PROMOTE_COUNT,
        granularity: str = "auto",
        compress_level: int = 6,
        daily_burst_count: Optional[int] = None,
    ) -> None:
        """Bind shard root directory, rollover caps, and UTC granularity."""
        norm_gran = str(granularity or "auto").strip().lower()
        if norm_gran not in self.GRANULARITIES:
            raise ValueError(
                f"Unsupported granularity {granularity!r}; expected {sorted(self.GRANULARITIES)}."
            )
        self.root_dir: Path = Path(root_dir).expanduser().resolve()
        self.max_shard_bytes: int = max(256, int(max_shard_bytes))
        self.day_promote_bytes: int = max(256, int(day_promote_bytes))
        self.day_promote_count: int = max(1, int(day_promote_count))
        self.daily_burst_count: Optional[int] = (
            max(1, int(daily_burst_count))
            if daily_burst_count is not None
            else None
        )
        self.granularity: str = norm_gran
        self.compress_level: int = max(1, min(9, int(compress_level)))
        self._index: Dict[str, Dict[str, Any]] = {}
        self._month_bytes: Dict[str, int] = {}
        self._month_counts: Dict[str, int] = {}
        self._day_counts: Dict[str, int] = {}
        self._promoted_months: Set[str] = set()
        self._active_part: Dict[Tuple[str, str], int] = {}
        self._loadIndex()

    def indexPath(self) -> Path:
        """Return canonical append-only index.jsonl path under root_dir."""
        return self.root_dir / self.INDEX_FILENAME

    def packsDir(self) -> Path:
        """Return canonical packs/ directory path under root_dir."""
        return self.root_dir / self.PACKS_DIRNAME

    @classmethod
    def _parseUtcParts(cls, utc_ts: str) -> Tuple[str, str, str]:
        """Extract (YYYY, YYYY-MM, YYYY-MM-DD) from an ISO-8601 UTC string."""
        raw = str(utc_ts or "").strip()
        m = cls._ISO_DATE_RE.match(raw)
        if not m:
            return "0000", "0000-00", "0000-00-00"
        yyyy, mm, dd = m.group(1), m.group(2), m.group(3)
        return yyyy, f"{yyyy}-{mm}", f"{yyyy}-{mm}-{dd}"

    @classmethod
    def _normSha(cls, content_sha256: str) -> str:
        """Validate and normalize a non-empty content_sha256 key."""
        sha = str(content_sha256 or "").strip().lower()
        if not sha:
            raise ValueError("content_sha256 must be a non-empty string.")
        return sha

    def _trackEntry(self, entry: Mapping[str, Any]) -> None:
        """Register an index entry in memory and update partition counters."""
        sha = str(entry["content_sha256"])
        self._index[sha] = dict(entry)
        _, ym, ymd = self._parseUtcParts(str(entry.get("utc_ts") or ""))
        length = int(entry.get("length") or 0)
        self._month_bytes[ym] = self._month_bytes.get(ym, 0) + length
        self._month_counts[ym] = self._month_counts.get(ym, 0) + 1
        self._day_counts[ymd] = self._day_counts.get(ymd, 0) + 1
        shard_rel = str(entry.get("shard_rel") or "")
        parts = PurePosixPath(shard_rel).parts
        if len(parts) >= 4 and parts[0] == self.PACKS_DIRNAME:
            self._promoted_months.add(ym)
            part_m = self._PART_RE.search(parts[-1])
            if part_m:
                key = ("day", ymd)
                self._active_part[key] = max(
                    self._active_part.get(key, 1), int(part_m.group(1))
                )
        elif len(parts) == 3 and parts[0] == self.PACKS_DIRNAME:
            part_m = self._PART_RE.search(parts[-1])
            if part_m:
                key = ("month", ym)
                self._active_part[key] = max(
                    self._active_part.get(key, 1), int(part_m.group(1))
                )

    def _loadIndex(self) -> None:
        """Hydrate in-memory offset map from index.jsonl if present."""
        idx_path = self.indexPath()
        if not idx_path.is_file():
            return
        with idx_path.open("r", encoding="utf-8") as fh:
            for raw_line in fh:
                stripped = raw_line.strip()
                if not stripped:
                    continue
                row = json.loads(stripped)
                sha = str(row.get("content_sha256") or "").strip().lower()
                if not sha or sha in self._index:
                    continue
                row["content_sha256"] = sha
                self._trackEntry(row)

    def _shouldUseDay(self, ym: str, ymd: str = "") -> bool:
        """Return True when partition ym should write to UTC-Day shards."""
        if self.granularity == "day":
            return True
        if self.granularity == "month":
            return False
        if ym in self._promoted_months:
            return True
        if self._month_bytes.get(ym, 0) >= self.day_promote_bytes:
            self._promoted_months.add(ym)
            return True
        if self._month_counts.get(ym, 0) >= self.day_promote_count:
            self._promoted_months.add(ym)
            return True
        if (
            self.daily_burst_count is not None
            and ymd
            and self._day_counts.get(ymd, 0) >= self.daily_burst_count
        ):
            self._promoted_months.add(ym)
            return True
        return False

    def _shardPath(
        self, yyyy: str, ym: str, ymd: str, use_day: bool, part_num: int
    ) -> Tuple[Path, str]:
        """Build (abs_path, posix_rel) for a month or day shard part."""
        if use_day:
            rel = f"{self.PACKS_DIRNAME}/{yyyy}/{ym}/{ymd}_p{part_num:03d}.jsonl.gz"
        else:
            rel = f"{self.PACKS_DIRNAME}/{yyyy}/{ym}_p{part_num:03d}.jsonl.gz"
        return self.root_dir.joinpath(*rel.split("/")), rel

    def _resolveShard(self, utc_ts: str, frame_len: int) -> Tuple[Path, str]:
        """Select active shard path and roll over part index if size exceeds cap."""
        yyyy, ym, ymd = self._parseUtcParts(utc_ts)
        use_day = self._shouldUseDay(ym, ymd)
        bucket_key = ("day", ymd) if use_day else ("month", ym)
        part_num = self._active_part.get(bucket_key, 1)

        while True:
            shard_p, shard_rel = self._shardPath(
                yyyy, ym, ymd, use_day, part_num
            )
            cur_size = shard_p.stat().st_size if shard_p.is_file() else 0
            if cur_size == 0 or (cur_size + frame_len) <= self.max_shard_bytes:
                self._active_part[bucket_key] = part_num
                return shard_p, shard_rel
            part_num += 1

    def _encodeFrame(self, record: Mapping[str, Any]) -> bytes:
        """Encode one JSON record as a standalone RFC 1952 gzip member."""
        line = (
            json.dumps(
                dict(record),
                ensure_ascii=False,
                separators=(",", ":"),
            )
            + "\n"
        ).encode("utf-8")
        return gzip.compress(line, compresslevel=self.compress_level)

    @staticmethod
    def _appendFrame(shard_path: Path, frame: bytes) -> Tuple[int, int]:
        """Append one compressed frame to shard_path and return (offset, len)."""
        shard_path.parent.mkdir(parents=True, exist_ok=True)
        with shard_path.open("ab") as fh:
            offset = fh.tell()
            fh.write(frame)
            fh.flush()
        return offset, len(frame)

    def _appendIndexRows(self, rows: Sequence[Mapping[str, Any]]) -> None:
        """Append one or more index rows to index.jsonl safely."""
        if not rows:
            return
        idx_path = self.indexPath()
        idx_path.parent.mkdir(parents=True, exist_ok=True)
        payload = "".join(
            json.dumps(dict(r), ensure_ascii=False, separators=(",", ":"))
            + "\n"
            for r in rows
        )
        with idx_path.open("a", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()

    def _safeShardPath(self, shard_rel: str) -> Path:
        """Validate shard_rel stays inside root_dir without path traversal."""
        raw = str(shard_rel or "").strip()
        if not raw or "\\" in raw or "\x00" in raw:
            raise ValueError(f"Unsafe shard relative path: {shard_rel!r}")
        posix = PurePosixPath(raw)
        if posix.is_absolute() or ".." in posix.parts:
            raise ValueError(f"Traversal rejected in shard_rel: {shard_rel!r}")
        resolved = self.root_dir.joinpath(*posix.parts).resolve()
        try:
            resolved.relative_to(self.root_dir)
        except ValueError as exc:
            raise ValueError(
                f"Shard path escapes root_dir: {shard_rel!r}"
            ) from exc
        return resolved

    def hasSha(self, content_sha256: str) -> bool:
        """Return True iff content_sha256 is already indexed in this store."""
        sha = str(content_sha256 or "").strip().lower()
        return bool(sha and sha in self._index)

    def lookupSha(self, content_sha256: str) -> Optional[Dict[str, Any]]:
        """Return a copy of the offset index entry for content_sha256 or None."""
        sha = str(content_sha256 or "").strip().lower()
        entry = self._index.get(sha)
        return dict(entry) if entry is not None else None

    def putRecord(
        self,
        content_sha256: str,
        record: Mapping[str, Any],
        utc_ts: str = "",
        logical_id: str = "",
    ) -> Dict[str, Any]:
        """Store one novel record as a seekable gzip frame or deduplicate."""
        sha = self._normSha(content_sha256)
        existing = self._index.get(sha)
        if existing is not None:
            return {
                "status": "deduplicated",
                "novel": False,
                "entry": dict(existing),
            }

        frame = self._encodeFrame(record)
        shard_p, shard_rel = self._resolveShard(utc_ts, len(frame))
        offset, length = self._appendFrame(shard_p, frame)
        entry = {
            "content_sha256": sha,
            "shard_rel": shard_rel,
            "offset": offset,
            "length": length,
            "utc_ts": str(utc_ts or "").strip(),
            "logical_id": str(logical_id or "").strip(),
        }
        self._appendIndexRows([entry])
        self._trackEntry(entry)
        return {"status": "stored", "novel": True, "entry": dict(entry)}

    def putBatch(self, items: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """Store a batch of records with single-flush index appends and dedup."""
        novel_rows: List[Dict[str, Any]] = []
        out_entries: List[Dict[str, Any]] = []
        dedup_count = 0

        for item in items:
            sha = self._normSha(str(item.get("content_sha256") or ""))
            existing = self._index.get(sha)
            if existing is not None:
                dedup_count += 1
                out_entries.append(dict(existing))
                continue
            record = item.get("record")
            if not isinstance(record, Mapping):
                raise ValueError(f"Batch record for {sha} must be a mapping.")
            utc_ts = str(item.get("utc_ts") or "").strip()
            logical_id = str(item.get("logical_id") or "").strip()
            frame = self._encodeFrame(record)
            shard_p, shard_rel = self._resolveShard(utc_ts, len(frame))
            offset, length = self._appendFrame(shard_p, frame)
            entry = {
                "content_sha256": sha,
                "shard_rel": shard_rel,
                "offset": offset,
                "length": length,
                "utc_ts": utc_ts,
                "logical_id": logical_id,
            }
            self._trackEntry(entry)
            novel_rows.append(entry)
            out_entries.append(dict(entry))

        if novel_rows:
            self._appendIndexRows(novel_rows)
        return {
            "total": len(items),
            "novel": len(novel_rows),
            "deduplicated": dedup_count,
            "entries": out_entries,
        }

    def readFrame(
        self, shard_rel: str, offset: int, length: int
    ) -> Dict[str, Any]:
        """Seek to exact byte offset in shard_rel and decompress one JSON row."""
        if int(offset) < 0 or int(length) <= 0:
            raise ValueError(
                f"Invalid frame span offset={offset}, length={length}."
            )
        shard_p = self._safeShardPath(shard_rel)
        if not shard_p.is_file():
            raise FileNotFoundError(f"Pack shard not found: {shard_p}")
        with shard_p.open("rb") as fh:
            fh.seek(int(offset))
            raw_frame = fh.read(int(length))
        if len(raw_frame) != int(length):
            raise IOError(
                f"Truncated frame in {shard_rel} at {offset}: "
                f"expected {length}B, got {len(raw_frame)}B."
            )
        decoded = gzip.decompress(raw_frame).decode("utf-8").strip()
        parsed = json.loads(decoded)
        if not isinstance(parsed, dict):
            raise ValueError(f"Expected JSON object frame in {shard_rel}.")
        return parsed

    def readBySha(self, content_sha256: str) -> Optional[Dict[str, Any]]:
        """Read one record in O(1) seek time by content_sha256, or None."""
        entry = self.lookupSha(content_sha256)
        if entry is None:
            return None
        return self.readFrame(
            entry["shard_rel"], int(entry["offset"]), int(entry["length"])
        )

    def iterRecords(
        self, wanted_shas: Optional[Set[str]] = None
    ) -> Iterator[Dict[str, Any]]:
        """Yield stored records in index order, optionally filtered by SHA set."""
        norm_wanted = (
            {str(s).strip().lower() for s in wanted_shas}
            if wanted_shas is not None
            else None
        )
        for sha, entry in self._index.items():
            if norm_wanted is not None and sha not in norm_wanted:
                continue
            yield self.readFrame(
                entry["shard_rel"], int(entry["offset"]), int(entry["length"])
            )

    def stats(self) -> Dict[str, Any]:
        """Return shard count, total records, compressed bytes, and promotion info."""
        shards: Set[str] = set()
        total_bytes = 0
        for entry in self._index.values():
            shards.add(str(entry["shard_rel"]))
            total_bytes += int(entry.get("length") or 0)
        out: Dict[str, Any] = {
            "root_dir": str(self.root_dir),
            "record_count": len(self._index),
            "shard_count": len(shards),
            "shards": sorted(shards),
            "compressed_bytes": total_bytes,
            "promoted_months": sorted(self._promoted_months),
            "granularity": self.granularity,
        }
        if self.daily_burst_count is not None:
            out["daily_burst_count"] = self.daily_burst_count
        return out
