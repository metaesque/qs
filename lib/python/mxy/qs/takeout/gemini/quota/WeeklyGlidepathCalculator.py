"""7-day 90%-cap weekly quota glidepath, carryover, and batch capacity model."""

import datetime
import json
import math
from pathlib import Path
import re
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .SprintQuotaCalibrator import SprintQuotaCalibrator
from mxy import qs  # Paths

_ANCHOR_RE = re.compile(
    r"^\s*([A-Za-z]{3,9})\s+(\d{1,2}):(\d{2})\s*$"
)
_WEEKDAY_MAP: Dict[str, Tuple[int, str]] = {
    "mon": (0, "Mon"),
    "tue": (1, "Tue"),
    "wed": (2, "Wed"),
    "thu": (3, "Thu"),
    "fri": (4, "Fri"),
    "sat": (5, "Sat"),
    "sun": (6, "Sun"),
}


class WeeklyGlidepathCalculator:
    """Models 168-hour weekly quota glidepath, carryover, and batch capacity."""

    CYCLE_DAYS: int = 7
    CYCLE_HOURS: float = 168.0
    DEFAULT_CAP_PCT: float = 90.0
    DEFAULT_5H_CAP_PCT: float = 80.0
    DEFAULT_RESET_ANCHOR: str = "Tue 22:32"
    WEEKLY_FROM_5H_SCALE: float = 0.25
    CAPACITY_TARGETS: Tuple[Tuple[str, str, str, str], ...] = (
        ("4-neon", "MED", "mechanical", "4-neon MED"),
        ("4-neon", "HIGH", "standard", "4-neon HIGH"),
        ("4-carbon", "HIGH", "frontier", "4-carbon HIGH"),
    )

    def __init__(
        self,
        paths: Optional[Any] = None,
        clock_fn: Optional[Callable[[], float]] = None,
        tzinfo: Optional[datetime.tzinfo] = None,
    ) -> None:
        """Bind Paths, injectable epoch clock, and optional local timezone."""
        self.paths: Any = paths if paths is not None else qs.Paths()
        self.clock_fn: Callable[[], float] = (
            clock_fn if clock_fn is not None else time.time
        )
        self.tzinfo: Optional[datetime.tzinfo] = tzinfo

    @staticmethod
    def _coercePct(raw_val: Any) -> Optional[float]:
        """Parse a bounded 0..100 percentage value from number or string."""
        if raw_val is None or isinstance(raw_val, bool):
            return None
        if isinstance(raw_val, (int, float)):
            val = float(raw_val)
        else:
            cleaned = str(raw_val).strip().rstrip("%").strip()
            if not cleaned:
                return None
            try:
                val = float(cleaned)
            except ValueError:
                return None
        if not math.isfinite(val) or val < 0.0 or val > 100.0:
            return None
        return round(val, 4)

    @staticmethod
    def _localTz(explicit: Optional[datetime.tzinfo]) -> datetime.tzinfo:
        """Return explicit tzinfo or host local timezone with UTC fallback."""
        if explicit is not None:
            return explicit
        local = datetime.datetime.now().astimezone().tzinfo
        return local if local is not None else datetime.timezone.utc

    @classmethod
    def parseAnchor(cls, raw_anchor: Optional[str] = None) -> Dict[str, Any]:
        """Parse a weekly reset anchor like 'Tue 22:32' into weekday and time."""
        text = str(raw_anchor or cls.DEFAULT_RESET_ANCHOR).strip()
        match = _ANCHOR_RE.match(text)
        if not match:
            raise ValueError(
                f"Invalid reset anchor {raw_anchor!r}; expected 'Tue 22:32'."
            )
        day_key = match.group(1).lower()[:3]
        if day_key not in _WEEKDAY_MAP:
            raise ValueError(
                f"Unknown weekday in reset anchor {raw_anchor!r}."
            )
        hour, minute = int(match.group(2)), int(match.group(3))
        if hour > 23 or minute > 59:
            raise ValueError(
                f"Out-of-range HH:MM in reset anchor {raw_anchor!r}."
            )
        wd_idx, wd_lbl = _WEEKDAY_MAP[day_key]
        return {
            "weekday": wd_idx,
            "weekday_label": wd_lbl,
            "hour": hour,
            "minute": minute,
            "anchor_label": f"{wd_lbl} {hour:02d}:{minute:02d}",
        }

    @classmethod
    def cycleWindow(
        cls,
        now_epoch: Optional[float] = None,
        reset_anchor: Optional[str] = None,
        tzinfo: Optional[datetime.tzinfo] = None,
    ) -> Dict[str, Any]:
        """Resolve active 168-hour cycle start, end, elapsed hours, and day."""
        anchor = cls.parseAnchor(reset_anchor)
        eff_tz = cls._localTz(tzinfo)
        ep = float(now_epoch if now_epoch is not None else time.time())
        now_dt = datetime.datetime.fromtimestamp(ep, tz=eff_tz)
        days_back = (now_dt.weekday() - anchor["weekday"]) % 7
        cand = now_dt.replace(
            hour=anchor["hour"],
            minute=anchor["minute"],
            second=0,
            microsecond=0,
        ) - datetime.timedelta(days=days_back)
        if cand > now_dt:
            cand -= datetime.timedelta(days=7)
        end_dt = cand + datetime.timedelta(days=cls.CYCLE_DAYS)
        elapsed_h = max(
            0.0,
            min(cls.CYCLE_HOURS, (now_dt - cand).total_seconds() / 3600.0),
        )
        rem_h = max(0.0, cls.CYCLE_HOURS - elapsed_h)
        active_day = min(cls.CYCLE_DAYS, int(elapsed_h // 24.0) + 1)
        return {
            "anchor_label": anchor["anchor_label"],
            "cycle_start_iso": cand.isoformat(timespec="minutes"),
            "cycle_end_iso": end_dt.isoformat(timespec="minutes"),
            "cycle_start_epoch": round(cand.timestamp(), 3),
            "cycle_end_epoch": round(end_dt.timestamp(), 3),
            "now_iso": now_dt.isoformat(timespec="minutes"),
            "elapsed_hours": round(elapsed_h, 3),
            "remaining_hours": round(rem_h, 3),
            "elapsed_days": round(elapsed_h / 24.0, 3),
            "remaining_days": round(rem_h / 24.0, 3),
            "active_day": active_day,
        }

    @classmethod
    def _extractSnapFields(cls, raw: Mapping[str, Any]) -> Dict[str, Any]:
        """Extract weekly and 5-hour quota fields from a raw snapshot mapping."""
        holders: List[Mapping[str, Any]] = [raw]
        for key in ("quota_snapshot", "quotaSnapshot", "quota", "last_quota"):
            sub = raw.get(key)
            if isinstance(sub, Mapping):
                holders.append(sub)
        wk_pct = fh_pct = None
        wk_rst = fh_rst = cap_at = None
        for src in holders:
            for k in ("weeklyPct", "weekly_pct", "weekly_usage_pct"):
                if wk_pct is None:
                    wk_pct = cls._coercePct(src.get(k))
            for k in (
                "fiveHourPct",
                "five_hour_pct",
                "current_5h_pct",
                "five_hour_usage_pct",
                "usage_pct",
            ):
                if fh_pct is None:
                    fh_pct = cls._coercePct(src.get(k))
            for k in ("weeklyResetAt", "weekly_reset_at"):
                if wk_rst is None and src.get(k):
                    wk_rst = str(src.get(k))
            for k in ("fiveHourResetAt", "five_hour_reset_at"):
                if fh_rst is None and src.get(k):
                    fh_rst = str(src.get(k))
            for k in ("capturedAt", "captured_at", "updated_at", "timestamp"):
                if cap_at is None and src.get(k):
                    cap_at = str(src.get(k))
        return {
            "weekly_pct": wk_pct,
            "five_hour_pct": fh_pct,
            "weekly_reset_at": wk_rst,
            "five_hour_reset_at": fh_rst,
            "captured_at": cap_at,
        }

    @classmethod
    def loadSnapshot(cls, paths: Optional[Any] = None) -> Dict[str, Any]:
        """Load latest read-only scraped quota snapshot if present on disk."""
        eff_paths = paths if paths is not None else qs.Paths()
        proj_root = Path(eff_paths.projects_root)
        candidates = (
            Path(eff_paths.dataDir()) / "quota_snapshot.json",
            proj_root / "tasks" / "data" / "quota_snapshot.json",
            proj_root / "tasks" / "data" / ".sync_todos_state.json",
        )
        for cand in candidates:
            if not cand.is_file():
                continue
            try:
                raw = json.loads(cand.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                continue
            if not isinstance(raw, Mapping):
                continue
            fields = cls._extractSnapFields(raw)
            if fields["weekly_pct"] is not None or fields["five_hour_pct"] is not None:
                return {
                    "found": True,
                    "source_rel_path": eff_paths.lexicalRel(cand),
                    **fields,
                }
        return {
            "found": False,
            "source_rel_path": None,
            "weekly_pct": None,
            "five_hour_pct": None,
            "weekly_reset_at": None,
            "five_hour_reset_at": None,
            "captured_at": None,
        }

    @classmethod
    def loadBurnRates(cls, paths: Optional[Any] = None) -> Dict[str, Any]:
        """Load per-batch 5h and weekly burn rates from calibration or priors."""
        eff_paths = paths if paths is not None else qs.Paths()
        cal_path = SprintQuotaCalibrator.calibrationPath(eff_paths)
        cal_doc: Mapping[str, Any] = {}
        cal_source = "tier_prior"
        if cal_path.is_file():
            try:
                parsed = json.loads(cal_path.read_text(encoding="utf-8"))
                if isinstance(parsed, Mapping):
                    cal_doc = parsed
                    cal_source = eff_paths.lexicalRel(cal_path)
            except (OSError, ValueError, TypeError):
                cal_doc = {}
        slug_map = cal_doc.get("by_slug_gear") or {}
        tiers_map = cal_doc.get("tiers") or {}
        rates: Dict[str, Dict[str, Any]] = {}
        for slug, gear, tier, label in cls.CAPACITY_TARGETS:
            key = f"{slug}:{gear}"
            cell = slug_map.get(key) or tiers_map.get(tier) or {}
            if isinstance(cell, Mapping) and cell.get("usage_pct_per_batch"):
                fh_burn = float(cell["usage_pct_per_batch"])
                basis = str(cell.get("calibration_basis") or "calibrated")
                wk_raw = cell.get("weekly_pct_per_batch")
                wk_burn = (
                    float(wk_raw)
                    if wk_raw is not None and float(wk_raw) > 0.0
                    else fh_burn * cls.WEEKLY_FROM_5H_SCALE
                )
            else:
                pt = SprintQuotaCalibrator.PRIOR_PCT_PER_TURN.get(
                    (slug, gear), 1.5
                )
                tpb = SprintQuotaCalibrator.DEFAULT_TURNS_PER_BATCH.get(
                    gear, 1.15
                )
                fh_burn = pt * tpb
                wk_burn = fh_burn * cls.WEEKLY_FROM_5H_SCALE
                basis = "tier_prior"
            rates[key] = {
                "key": key,
                "label": label,
                "slug": slug,
                "gear": gear,
                "tier": tier,
                "five_hour_pct_per_batch": round(max(0.01, fh_burn), 3),
                "weekly_pct_per_batch": round(max(0.01, wk_burn), 3),
                "basis": basis,
            }
        return {"source": cal_source, "rates": rates}

    @classmethod
    def buildSchedule(
        cls,
        window: Mapping[str, Any],
        cap_pct: float = DEFAULT_CAP_PCT,
        actual_weekly_pct: Optional[float] = None,
        daily_rollups: Optional[Sequence[Mapping[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """Build Day 1..7 target vs. actual raw % and carryover schedule."""
        start_dt = datetime.datetime.fromisoformat(str(window["cycle_start_iso"]))
        active_day = int(window["active_day"])
        elapsed_h = float(window["elapsed_hours"])
        pro_rata_now = min(cap_pct, cap_pct * (elapsed_h / cls.CYCLE_HOURS))
        tok_by_ymd: Dict[str, int] = {}
        for row in daily_rollups or ():
            ymd = str(row.get("date_ymd") or "")
            if ymd:
                tok_by_ymd[ymd] = int(row.get("total_tokens") or 0)
        day_ymds = [
            (start_dt + datetime.timedelta(days=idx)).strftime("%Y-%m-%d")
            for idx in range(cls.CYCLE_DAYS)
        ]
        active_toks = [tok_by_ymd.get(day_ymds[i], 0) for i in range(active_day)]
        sum_toks = sum(active_toks)
        rows: List[Dict[str, Any]] = []
        cum_toks = 0
        for idx in range(cls.CYCLE_DAYS):
            day_num = idx + 1
            ymd = day_ymds[idx]
            target_pct = round(min(cap_pct, cap_pct * (day_num / 7.0)), 2)
            status = (
                "active"
                if day_num == active_day
                else ("past" if day_num < active_day else "future")
            )
            actual_val: Optional[float] = None
            if actual_weekly_pct is not None and day_num <= active_day:
                if day_num == active_day:
                    actual_val = round(actual_weekly_pct, 2)
                elif sum_toks > 0:
                    cum_toks += active_toks[idx]
                    actual_val = round(
                        actual_weekly_pct * (cum_toks / float(sum_toks)), 2
                    )
            ref_target = round(pro_rata_now, 2) if status == "active" else target_pct
            carry = (
                round(ref_target - actual_val, 2)
                if actual_val is not None
                else None
            )
            rows.append(
                {
                    "day": day_num,
                    "date_ymd": ymd,
                    "status": status,
                    "target_raw_pct": target_pct,
                    "pro_rata_pct": ref_target,
                    "actual_raw_pct": actual_val,
                    "carryover_pct": carry,
                }
            )
        return rows

    @classmethod
    def batchCapacity(
        cls,
        remaining_weekly_pct: Optional[float],
        burn_rates: Mapping[str, Any],
        five_hour_pct: Optional[float] = None,
        five_hour_cap_pct: float = DEFAULT_5H_CAP_PCT,
    ) -> List[Dict[str, Any]]:
        """Estimate remaining Neon MED, Neon HIGH, and Carbon HIGH batches."""
        rates_map = burn_rates.get("rates") or {}
        fh_headroom = (
            round(max(0.0, float(five_hour_cap_pct) - float(five_hour_pct)), 3)
            if five_hour_pct is not None
            else None
        )
        rows: List[Dict[str, Any]] = []
        for slug, gear, tier, label in cls.CAPACITY_TARGETS:
            key = f"{slug}:{gear}"
            rate = rates_map.get(key) or {}
            wk_unit = float(rate.get("weekly_pct_per_batch") or 0.5)
            fh_unit = float(rate.get("five_hour_pct_per_batch") or 1.5)
            wk_cap = (
                int(math.floor(max(0.0, float(remaining_weekly_pct)) / wk_unit))
                if remaining_weekly_pct is not None
                else None
            )
            fh_cap = (
                int(math.floor(fh_headroom / fh_unit))
                if fh_headroom is not None
                else None
            )
            rows.append(
                {
                    "key": key,
                    "label": label,
                    "slug": slug,
                    "gear": gear,
                    "tier": tier,
                    "weekly_pct_per_batch": round(wk_unit, 3),
                    "five_hour_pct_per_batch": round(fh_unit, 3),
                    "remaining_weekly_batches": wk_cap,
                    "remaining_five_hour_batches": fh_cap,
                    "basis": str(rate.get("basis") or "tier_prior"),
                }
            )
        return rows

    def calculate(
        self,
        weekly_pct: Optional[float] = None,
        five_hour_pct: Optional[float] = None,
        cap_pct: float = DEFAULT_CAP_PCT,
        reset_anchor: Optional[str] = None,
        daily_rollups: Optional[Sequence[Mapping[str, Any]]] = None,
        five_hour_cap_pct: float = DEFAULT_5H_CAP_PCT,
    ) -> Dict[str, Any]:
        """Compute full 7-day weekly glidepath, carryover, and batch capacity."""
        eff_cap = float(cap_pct)
        if not math.isfinite(eff_cap) or eff_cap <= 0.0 or eff_cap > 100.0:
            raise ValueError(f"weekly cap_pct must be in (0, 100]: {cap_pct!r}")
        if weekly_pct is not None and (
            float(weekly_pct) < 0.0 or float(weekly_pct) > 100.0
        ):
            raise ValueError(f"weekly_pct must be in [0, 100]: {weekly_pct!r}")
        if five_hour_pct is not None and (
            float(five_hour_pct) < 0.0 or float(five_hour_pct) > 100.0
        ):
            raise ValueError(
                f"five_hour_pct must be in [0, 100]: {five_hour_pct!r}"
            )
        window = self.cycleWindow(
            now_epoch=self.clock_fn(),
            reset_anchor=reset_anchor,
            tzinfo=self.tzinfo,
        )
        snap = self.loadSnapshot(self.paths)
        eff_wk = (
            round(float(weekly_pct), 2)
            if weekly_pct is not None
            else snap["weekly_pct"]
        )
        eff_fh = (
            round(float(five_hour_pct), 2)
            if five_hour_pct is not None
            else snap["five_hour_pct"]
        )
        wk_src = (
            "cli_override"
            if weekly_pct is not None
            else (snap["source_rel_path"] if snap["weekly_pct"] is not None else "unmeasured")
        )
        daily_budget = round(eff_cap / float(self.CYCLE_DAYS), 4)
        pro_rata = round(
            min(eff_cap, eff_cap * (window["elapsed_hours"] / self.CYCLE_HOURS)),
            2,
        )
        carryover = (
            round(pro_rata - eff_wk, 2) if eff_wk is not None else None
        )
        rem_budget = (
            round(max(0.0, eff_cap - eff_wk), 2) if eff_wk is not None else None
        )
        rem_days = max(0.01, float(window["remaining_days"]))
        rem_pace = (
            round(rem_budget / rem_days, 2) if rem_budget is not None else None
        )
        burn_rates = self.loadBurnRates(self.paths)
        schedule = self.buildSchedule(
            window,
            cap_pct=eff_cap,
            actual_weekly_pct=eff_wk,
            daily_rollups=daily_rollups,
        )
        capacity = self.batchCapacity(
            rem_budget,
            burn_rates,
            five_hour_pct=eff_fh,
            five_hour_cap_pct=five_hour_cap_pct,
        )
        return {
            "window": window,
            "cap_pct": round(eff_cap, 2),
            "reserve_pct": round(100.0 - eff_cap, 2),
            "daily_budget_pct": daily_budget,
            "daily_budget_display_pct": round(daily_budget, 2),
            "pro_rata_target_pct": pro_rata,
            "actual_weekly_pct": eff_wk,
            "actual_five_hour_pct": eff_fh,
            "five_hour_cap_pct": round(float(five_hour_cap_pct), 2),
            "carryover_pct": carryover,
            "remaining_usable_pct": rem_budget,
            "remaining_daily_pace_pct": rem_pace,
            "weekly_source": wk_src,
            "calibration_source": burn_rates["source"],
            "schedule": schedule,
            "capacity": capacity,
        }
