"""Dual-read/write Tier-2 daily ledger adapter for .pbl.gz, .pbl, and .jsonl."""

import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Sequence, Set, Tuple

from .EventFrameStore import EventFrameStore
from mxy.core import workspace  # AtomicFileWriter


class DayLedgerAdapter:
    """Manages Tier-2 days/{YYYY}/{YYYY-MM-DD}.{pbl.gz,pbl,jsonl} ledgers."""

    FMT_PBL_GZ = "pbl.gz"
    FMT_PBL = "pbl"
    FMT_JSONL = "jsonl"
    VALID_FORMATS: Tuple[str, ...] = (FMT_PBL_GZ, FMT_PBL, FMT_JSONL)
    VALID_YMD_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    FILE_YMD_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.(?:pbl\.gz|pbl|jsonl)$")

    def __init__(
        self, days_dir: str | Path, stream: str = "", account: str = ""
    ) -> None:
        """Bind Tier-2 days root directory, default stream slug, and account."""
        self.days_dir: Path = Path(days_dir)
        self.stream: str = str(stream or "").strip()
        self.account: str = str(account or "").strip()

    @classmethod
    def isValidYmd(cls, date_ymd: str) -> bool:
        """Return True when date_ymd is a non-zero YYYY-MM-DD date string."""
        cleaned = str(date_ymd or "").strip()
        return bool(cls.VALID_YMD_RE.match(cleaned)) and cleaned != "0000-00-00"

    @classmethod
    def _validateFormat(cls, fmt: str) -> str:
        """Validate and normalize a daily ledger file format suffix."""
        cleaned = str(fmt or "").strip().lower().lstrip(".")
        if cleaned not in cls.VALID_FORMATS:
            raise ValueError(
                f"Unsupported day ledger format {fmt!r}; expected {cls.VALID_FORMATS}."
            )
        return cleaned

    def dayPath(self, date_ymd: str, fmt: str = FMT_JSONL) -> Path:
        """Return days/{YYYY}/{YYYY-MM-DD}.{fmt} path for a validated date."""
        if not self.isValidYmd(date_ymd):
            raise ValueError(f"Invalid YYYY-MM-DD date string: {date_ymd!r}")
        eff_fmt = self._validateFormat(fmt)
        return self.days_dir / date_ymd[:4] / f"{date_ymd}.{eff_fmt}"

    def existingPaths(self, date_ymd: str) -> List[Path]:
        """Return existing ledger files for date_ymd in precedence order."""
        found: List[Path] = []
        for fmt in self.VALID_FORMATS:
            cand = self.dayPath(date_ymd, fmt)
            if cand.is_file():
                found.append(cand)
        return found

    @staticmethod
    def _readJsonlFile(path: Path) -> List[Dict[str, Any]]:
        """Read non-empty JSON objects from a UTF-8 JSONL ledger file."""
        records: List[Dict[str, Any]] = []
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            stripped = raw_line.strip()
            if stripped:
                records.append(json.loads(stripped))
        return records

    @staticmethod
    def _recordKey(rec: Mapping[str, Any]) -> Tuple[str, str]:
        """Extract deduplication key (kind, id) for a day ledger record."""
        rk = str(rec.get("record_kind") or rec.get("event_kind") or "")
        rid = str(
            rec.get("record_id")
            or rec.get("turn_id")
            or rec.get("event_id")
            or ""
        )
        return rk, rid

    def _readSinglePath(
        self, path: Path, as_day_record: bool, recover_tail: bool
    ) -> List[Dict[str, Any]]:
        """Read records from one .pbl.gz, .pbl, or .jsonl ledger path."""
        if path.name.endswith(".jsonl"):
            return self._readJsonlFile(path)
        return EventFrameStore.readEvents(
            path, recover_tail=recover_tail, as_day_record=as_day_record
        )

    def loadDay(
        self,
        date_ymd: str,
        as_day_record: bool = True,
        merge_all: bool = False,
        recover_tail: bool = True,
    ) -> List[Dict[str, Any]]:
        """Load daily records preferring .pbl.gz then .pbl then .jsonl."""
        paths = self.existingPaths(date_ymd)
        if not paths:
            return []
        if not merge_all or len(paths) == 1:
            return self._readSinglePath(paths[0], as_day_record, recover_tail)
        merged: List[Dict[str, Any]] = []
        seen: Set[Tuple[str, str]] = set()
        for fp in paths:
            for rec in self._readSinglePath(fp, as_day_record, recover_tail):
                key = self._recordKey(rec)
                if key[0] and key[1]:
                    if key in seen:
                        continue
                    seen.add(key)
                merged.append(rec)
        return merged

    def writeDay(
        self,
        date_ymd: str,
        records: Sequence[Mapping[str, Any]],
        fmt: str = FMT_JSONL,
    ) -> Dict[str, Any]:
        """Atomically write daily records in .pbl.gz, .pbl, or .jsonl format."""
        eff_fmt = self._validateFormat(fmt)
        target = self.dayPath(date_ymd, eff_fmt)
        if eff_fmt == self.FMT_JSONL:
            lines = [
                json.dumps(r, ensure_ascii=False, separators=(",", ":"))
                for r in records
            ]
            body = ("\n".join(lines) + "\n") if lines else ""
            workspace.AtomicFileWriter.write_text_atomic(target, body)
            return {
                "path": str(target),
                "format": eff_fmt,
                "record_count": len(records),
                "file_bytes": len(body.encode("utf-8")),
            }
        res = EventFrameStore.writeEvents(
            target, records, stream=self.stream, account=self.account
        )
        return {
            "path": str(target),
            "format": eff_fmt,
            "record_count": int(res["frame_count"]),
            "file_bytes": int(res["file_bytes"]),
        }

    def appendDay(
        self,
        date_ymd: str,
        records: Sequence[Mapping[str, Any]],
        fmt: str = FMT_PBL_GZ,
    ) -> Dict[str, Any]:
        """Append daily records to a .pbl.gz, .pbl, or .jsonl ledger."""
        eff_fmt = self._validateFormat(fmt)
        target = self.dayPath(date_ymd, eff_fmt)
        if eff_fmt == self.FMT_JSONL:
            target.parent.mkdir(parents=True, exist_ok=True)
            lines = [
                json.dumps(r, ensure_ascii=False, separators=(",", ":"))
                for r in records
            ]
            chunk = ("\n".join(lines) + "\n") if lines else ""
            with open(target, "a", encoding="utf-8") as fh:
                fh.write(chunk)
            return {
                "path": str(target),
                "format": eff_fmt,
                "record_count": len(records),
                "file_bytes": target.stat().st_size,
            }
        res = EventFrameStore.appendEvents(
            target, records, stream=self.stream, account=self.account
        )
        return {
            "path": str(target),
            "format": eff_fmt,
            "record_count": int(res["frame_count"]),
            "file_bytes": int(res["file_bytes"]),
        }

    def pruneDay(self, date_ymd: str) -> int:
        """Delete all existing .pbl.gz, .pbl, and .jsonl files for date_ymd."""
        removed = 0
        for fp in self.existingPaths(date_ymd):
            fp.unlink()
            removed += 1
        return removed

    def listDates(self) -> List[str]:
        """Return sorted unique YYYY-MM-DD dates across all ledger formats."""
        if not self.days_dir.is_dir():
            return []
        dates: Set[str] = set()
        for fp in self.days_dir.rglob("*"):
            if not fp.is_file() or fp.name.startswith("."):
                continue
            match = self.FILE_YMD_RE.match(fp.name)
            if match and self.isValidYmd(match.group(1)):
                dates.add(match.group(1))
        return sorted(dates)

    def countDays(self) -> int:
        """Count unique YYYY-MM-DD day ledgers across .pbl.gz, .pbl, and .jsonl."""
        return len(self.listDates())
