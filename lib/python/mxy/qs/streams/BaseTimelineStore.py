"""Reusable Tier-2 daily QsEvent ledger and index.json store base class."""

import datetime
import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import proto  # DayLedgerAdapter


class BaseTimelineStore:
    """Shared Tier-2 DayLedgerAdapter, multi-format write, and index.json base."""

    STREAM_NAME: str = "base"
    FMT_PBL_GZ = proto.DayLedgerAdapter.FMT_PBL_GZ
    FMT_PBL = proto.DayLedgerAdapter.FMT_PBL
    FMT_JSONL = proto.DayLedgerAdapter.FMT_JSONL
    FMT_BOTH = "both"
    VALID_FORMATS: Tuple[str, ...] = (FMT_BOTH, FMT_PBL_GZ, FMT_PBL, FMT_JSONL)
    DEFAULT_DAY_FORMAT: str = FMT_PBL_GZ

    def __init__(
        self,
        paths: Any,
        scope: str = "",
        default_privacy_tier: str = "private",
        day_ledger: Optional[Any] = None,
        day_format: Optional[str] = None,
        clock_fn: Optional[Callable[[], str]] = None,
        *,
        account: str = "",
    ) -> None:
        """Bind Paths, host/account scope, DayLedgerAdapter, and ledger format."""
        self.paths = paths
        eff_scope = str(scope or account or "local").strip() or "local"
        self.scope: str = eff_scope
        self.account: str = eff_scope
        self.default_privacy_tier: str = (
            str(default_privacy_tier or "private").strip() or "private"
        )
        self.store_root: Path = self.paths.streamDir(self.STREAM_NAME, self.scope)
        self.day_ledger: Any = (
            day_ledger
            if day_ledger is not None
            else proto.DayLedgerAdapter(
                self.store_root / "days",
                stream=self.STREAM_NAME,
                account=self.scope,
            )
        )
        eff_fmt = self.DEFAULT_DAY_FORMAT if day_format is None else day_format
        self.day_format: str = self._normFormat(eff_fmt)
        self._clock_fn: Callable[[], str] = clock_fn or self._defaultClock

    @staticmethod
    def _defaultClock() -> str:
        """Return current UTC ISO-8601 timestamp string."""
        return datetime.datetime.now(tz=datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    @classmethod
    def _normFormat(cls, raw_fmt: Optional[str]) -> str:
        """Validate and normalize target day-ledger output format."""
        cleaned = str(raw_fmt or cls.DEFAULT_DAY_FORMAT).strip().lower().lstrip(".")
        if cleaned not in cls.VALID_FORMATS:
            raise ValueError(
                f"Unsupported day_format {raw_fmt!r}; expected {cls.VALID_FORMATS}."
            )
        return cleaned

    def daysDir(self) -> Path:
        """Return Tier-2 days/ directory bound to day_ledger."""
        return self.day_ledger.days_dir

    def indexPath(self) -> Path:
        """Return canonical Tier-2 index.json path under store_root."""
        return self.store_root / "index.json"

    def _targetFormats(self, day_format: Optional[str] = None) -> Tuple[str, ...]:
        """Resolve requested day ledger output format(s) into concrete suffixes."""
        eff = self._normFormat(
            self.day_format if day_format is None else day_format
        )
        if eff == self.FMT_BOTH:
            return (self.FMT_PBL_GZ, self.FMT_JSONL)
        return (eff,)

    def _writeDayLedgers(
        self,
        date_ymd: str,
        events: Sequence[Mapping[str, Any]],
        formats: Sequence[str],
    ) -> List[Path]:
        """Write one day's chronological QsEvent list across configured formats."""
        written: List[Path] = []
        for fmt in formats:
            res = self.day_ledger.writeDay(date_ymd, events, fmt=fmt)
            written.append(Path(res["path"]))
        return written

    def loadIndex(self) -> Optional[Dict[str, Any]]:
        """Load persisted Tier-2 index.json summary manifest or return None."""
        idx_p = self.indexPath()
        if not idx_p.is_file():
            return None
        try:
            data = json.loads(idx_p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return dict(data) if isinstance(data, Mapping) else None

    def writeIndex(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Persist Tier-2 index.json summary atomically and return dict copy."""
        out = dict(payload)
        body = json.dumps(out, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
        workspace.AtomicFileWriter.write_text_atomic(self.indexPath(), body)
        return out

    def resetLedgers(self) -> int:
        """Prune all existing daily ledgers for this scope and return day count."""
        pruned = 0
        for ymd in self.day_ledger.listDates():
            self.day_ledger.pruneDay(ymd)
            pruned += 1
        return pruned

    def _scopedDates(
        self,
        since_ymd: Optional[str] = None,
        until_ymd: Optional[str] = None,
        reverse: bool = True,
    ) -> List[str]:
        """Return day_ledger dates filtered by optional [since_ymd, until_ymd]."""
        ordered = (
            list(reversed(self.day_ledger.listDates()))
            if reverse
            else list(self.day_ledger.listDates())
        )
        return [
            d
            for d in ordered
            if (not since_ymd or d >= since_ymd) and (not until_ymd or d <= until_ymd)
        ]

    def _countDayFormats(self, dates: Sequence[str]) -> Dict[str, int]:
        """Count existing .pbl.gz, .pbl, and .jsonl files across dates."""
        counts: Dict[str, int] = {"pbl.gz": 0, "pbl": 0, "jsonl": 0}
        for ymd in dates:
            for fp in self.day_ledger.existingPaths(ymd):
                for sfx in ("pbl.gz", "pbl", "jsonl"):
                    if fp.name.endswith(f".{sfx}"):
                        counts[sfx] += 1
                        break
        return counts
