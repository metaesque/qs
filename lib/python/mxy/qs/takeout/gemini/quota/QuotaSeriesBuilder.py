"""Time-series data projection and Ultra ROI math for QuotaGraphRenderer."""

import datetime
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .CostCalibrator import CostCalibrator


class QuotaSeriesBuilder:
    """Projects per-chat turns and daily rollups into dual-axis chart series."""

    ULTRA_MONTHLY_USD: float = 199.0
    AVG_DAYS_PER_MONTH: float = 365.25 / 12.0
    MAX_ZERO_FILL_DAYS: int = 62
    OUT_SCALES: Tuple[int, ...] = (1, 2, 4, 5, 10, 20, 25, 50)

    @classmethod
    def ultraBreakEvenUsd(
        cls, monthly_usd: float = ULTRA_MONTHLY_USD
    ) -> float:
        """Compute daily break-even USD for a monthly subscription plan."""
        return round(float(monthly_usd) / cls.AVG_DAYS_PER_MONTH, 2)

    @staticmethod
    def niceCeil(raw_max: float, fallback: float = 1.0) -> float:
        """Round positive axis maxima up to clean 1/1.5/2/2.5/5/10 grid steps."""
        val = float(raw_max)
        if val <= 0.0:
            return float(fallback)
        base = 10.0 ** math.floor(math.log10(val))
        frac = val / base
        for step in (1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0):
            if frac <= step + 1e-9:
                return step * base
        return 10.0 * base

    @classmethod
    def chooseOutScale(cls, peak_in: int, peak_out: int) -> int:
        """Select a clean visual multiplier for Output+Thinking overlays."""
        if peak_in <= 0 or peak_out <= 0:
            return 1
        target = (float(peak_in) * 0.55) / float(peak_out)
        chosen = 1
        for mult in cls.OUT_SCALES:
            if float(mult) <= max(1.0, target):
                chosen = mult
        return chosen

    @staticmethod
    def _fmtGap(gap_sec: Optional[float]) -> str:
        """Format inter-turn elapsed seconds concisely for hover tooltips."""
        if gap_sec is None or float(gap_sec) < 0.0:
            return "start"
        sec = float(gap_sec)
        if sec < 90.0:
            return f"{sec :.0f}s"
        if sec < 5400.0:
            return f"{sec / 60.0 :.1f}m"
        return f"{sec / 3600.0 :.1f}h"

    @classmethod
    def _normTurnPoint(
        cls, row: Mapping[str, Any], pos: int, run_kv: float, run_unc: float
    ) -> Dict[str, Any]:
        """Project one enriched CostCalibrator turn row into a chart point."""
        cum_in = max(0, int(row.get("cumulative_input_tokens") or 0))
        raw_pre = max(0, int(row.get("cached_prefix_tokens") or 0))
        kv_hit = bool(row.get("kv_cache_hit", raw_pre > 0))
        cached_in = min(cum_in, raw_pre) if kv_hit else 0
        uncached_in = max(0, cum_in - cached_in)
        resp_tok = max(0, int(row.get("response_tokens") or 0))
        cal_th = max(
            0, int(row.get("calibrated_thinking_tokens", row.get("thinking_tokens") or 0))
        )
        out_tot = max(resp_tok + cal_th, int(row.get("calibrated_output_tokens") or 0))
        t_kv = float(row.get("kv_cached_calibrated_usd") or 0.0)
        t_unc = float(row.get("uncached_calibrated_usd", t_kv))
        ep = float(row.get("timestamp_epoch") or 0.0)
        utc = datetime.timezone.utc
        ts_lbl = (
            datetime.datetime.fromtimestamp(ep, tz=utc).strftime("%Y-%m-%d %H:%M UTC")
            if ep > 0.0
            else str(row.get("date_ymd") or "unverified")
        )
        return {
            "seq": pos, "turn_index": int(row.get("turn_index") or pos),
            "timestamp_epoch": ep, "timestamp_label": ts_lbl,
            "time_tick": ts_lbl[11 : 16] if "UTC" in ts_lbl else f"T{pos}",
            "gap_label": cls._fmtGap(row.get("inter_turn_gap_sec")),
            "model_slug": str(row.get("model_slug") or "gemini-unverified"),
            "gear": str(row.get("gear") or "NONE"),
            "tier_slug": str(row.get("tier_slug") or "<=200k"),
            "kv_cache_hit": kv_hit, "cached_input_tokens": cached_in,
            "uncached_input_tokens": uncached_in, "total_input_tokens": cum_in,
            "response_tokens": resp_tok, "calibrated_thinking_tokens": cal_th,
            "output_thinking_tokens": out_tot,
            "turn_kv_usd": round(t_kv, 4), "turn_uncached_usd": round(t_unc, 4),
            "cum_kv_usd": round(run_kv + t_kv, 4),
            "cum_uncached_usd": round(run_unc + t_unc, 4),
        }

    @classmethod
    def buildChatSeries(cls, chat_detail: Mapping[str, Any]) -> Dict[str, Any]:
        """Build dual-axis per-turn token and cumulative USD time series."""
        pts: List[Dict[str, Any]] = []
        run_kv, run_unc = 0.0, 0.0
        for idx, row in enumerate(chat_detail.get("turns") or (), start=1):
            pt = cls._normTurnPoint(row, idx, run_kv, run_unc)
            run_kv, run_unc = pt["cum_kv_usd"], pt["cum_uncached_usd"]
            pts.append(pt)
        eps = [p["timestamp_epoch"] for p in pts if p["timestamp_epoch"] > 0.0]
        min_ep = min(eps) if eps else 0.0
        span_ep = (max(eps) - min_ep) if len(eps) >= 2 else 0.0
        n_pts = len(pts)
        peak_in = max((p["total_input_tokens"] for p in pts), default=0)
        peak_out = max((p["output_thinking_tokens"] for p in pts), default=0)
        scale = cls.chooseOutScale(peak_in, peak_out)
        for i, pt in enumerate(pts):
            u_turn = 0.5 if n_pts <= 1 else (float(i) / float(n_pts - 1))
            u_time = (
                ((pt["timestamp_epoch"] - min_ep) / span_ep)
                if (span_ep > 1.0 and pt["timestamp_epoch"] > 0.0)
                else u_turn
            )
            pt["x_turn_norm"] = round(u_turn, 6)
            pt["x_time_norm"] = round(min(1.0, max(0.0, u_time)), 6)
            pt["scaled_output_tokens"] = pt["output_thinking_tokens"] * scale
        max_tok = max(peak_in, max((p["scaled_output_tokens"] for p in pts), default=0), 1000)
        return {
            "chat_id": str(chat_detail.get("chat_id") or ""),
            "title": str(chat_detail.get("title") or "Untitled Chat"),
            "account": str(chat_detail.get("account") or ""),
            "provider": str(chat_detail.get("provider") or "gemini"),
            "first_date_ymd": str(chat_detail.get("first_date_ymd") or ""),
            "last_date_ymd": str(chat_detail.get("last_date_ymd") or ""),
            "output_scale": scale, "span_hours": round(span_ep / 3600.0, 2),
            "left_max_tokens": cls.niceCeil(float(max_tok), 1000.0),
            "right_max_usd": cls.niceCeil(max(run_unc, run_kv, 0.01), 0.05),
            "total_kv_usd": round(run_kv, 4), "total_uncached_usd": round(run_unc, 4),
            "peak_input_tokens": peak_in,
            "subscription_shares": list(chat_detail.get("subscription_shares") or ()),
            "points": pts,
        }

    @classmethod
    def _expandDateAxis(
        cls, raw_days: Sequence[Mapping[str, Any]], bounds: Mapping[str, Any]
    ) -> List[Tuple[str, Optional[Mapping[str, Any]]]]:
        """Build chronological (date_ymd, row_or_none) pairs with zero-fill."""
        by_ymd = {
            str(d.get("date_ymd")): d
            for d in raw_days
            if d.get("date_ymd") and str(d.get("date_ymd")) != "0000-00-00"
        }
        s_raw = str(bounds.get("start_ymd") or (min(by_ymd) if by_ymd else ""))
        e_raw = str(bounds.get("end_ymd") or (max(by_ymd) if by_ymd else ""))
        try:
            s_dt = datetime.date.fromisoformat(s_raw)
            e_dt = datetime.date.fromisoformat(e_raw)
        except ValueError:
            return [(k, by_ymd[k]) for k in sorted(by_ymd)]
        span = (e_dt - s_dt).days
        if 0 <= span < cls.MAX_ZERO_FILL_DAYS:
            return [
                ((s_dt + datetime.timedelta(days=off)).isoformat(),
                 by_ymd.get((s_dt + datetime.timedelta(days=off)).isoformat()))
                for off in range(span + 1)
            ]
        return [(k, by_ymd[k]) for k in sorted(by_ymd)]

    @staticmethod
    def _normDayPoint(
        ymd: str, row: Optional[Mapping[str, Any]], break_even: float
    ) -> Dict[str, Any]:
        """Project one daily rollup row (or zero-filled day) into a chart point."""
        d = row or {}
        cum_in = max(0, int(d.get("cumulative_input_tokens", d.get("input_tokens", 0))))
        cached_in = min(cum_in, max(0, int(d.get("cached_prefix_tokens") or 0)))
        resp_t = max(0, int(d.get("response_tokens") or 0))
        cal_th = max(0, int(d.get("calibrated_thinking_tokens", d.get("thinking_tokens", 0))))
        out_tot = max(
            resp_t + cal_th, int(d.get("calibrated_output_tokens", d.get("output_tokens", 0)))
        )
        kv_u = round(float(d.get("kv_cached_calibrated_usd", d.get("total_api_usd", 0.0))), 4)
        unc_u = round(float(d.get("uncached_calibrated_usd", kv_u)), 4)
        return {
            "date_ymd": ymd, "short_md": ymd[5 : ] if len(ymd) >= 10 else ymd,
            "turn_count": int(d.get("turn_count") or 0),
            "chat_count": int(d.get("chat_count") or 0),
            "cached_input_tokens": cached_in,
            "uncached_input_tokens": max(0, cum_in - cached_in),
            "total_input_tokens": cum_in, "response_tokens": resp_t,
            "calibrated_thinking_tokens": cal_th, "output_thinking_tokens": out_tot,
            "kv_usd": kv_u, "uncached_usd": unc_u,
            "net_vs_ultra_kv_usd": round(kv_u - break_even, 4),
        }

    @classmethod
    def _computeUltraRoi(
        cls,
        report: Mapping[str, Any],
        points: Sequence[Mapping[str, Any]],
        monthly_usd: float,
        break_even: float,
    ) -> Dict[str, Any]:
        """Compute net Google AI Ultra ROI metrics for the daily portfolio."""
        bounds = report.get("bounds") or {}
        span_days = float(bounds.get("span_days") or max(1, len(points)))
        cm = report.get("cost_models") or {
            "kv_cached_calibrated_usd": sum(p["kv_usd"] for p in points),
            "uncached_calibrated_usd": sum(p["uncached_usd"] for p in points),
        }
        ultra = CostCalibrator.planRoiMatrix(
            cost_summary=cm,
            span_days=span_days,
            plan_specs=[("Google AI Ultra", float(monthly_usd))],
        )[0]
        kv_tot = float(ultra["kv_cached_calibrated_usd"])
        unc_tot = float(ultra["uncached_calibrated_usd"])
        pro_sub = float(ultra["prorated_sub_usd"])
        return {
            "plan_label": "Google AI Ultra",
            "monthly_usd": round(float(monthly_usd), 2),
            "daily_break_even_usd": break_even,
            "span_days": round(span_days, 2),
            "active_days": sum(1 for p in points if p["turn_count"] > 0),
            "total_days": len(points),
            "prorated_sub_usd": round(pro_sub, 2),
            "kv_total_usd": round(kv_tot, 2),
            "uncached_total_usd": round(unc_tot, 2),
            "kv_net_roi_usd": round(kv_tot - pro_sub, 2),
            "uncached_net_roi_usd": round(unc_tot - pro_sub, 2),
            "kv_roi_mult": round(float(ultra["kv_cal_roi_mult"]), 2),
            "uncached_roi_mult": round(float(ultra["uncached_cal_roi_mult"]), 2),
            "kv_30d_pace_usd": round(float(ultra["kv_cal_30d_pace_usd"]), 2),
            "uncached_30d_pace_usd": round(float(ultra["uncached_cal_30d_pace_usd"]), 2),
            "kv_break_even_days": sum(1 for p in points if p["kv_usd"] >= break_even),
            "uncached_break_even_days": sum(1 for p in points if p["uncached_usd"] >= break_even),
        }

    @classmethod
    def buildDailySeries(
        cls, report: Mapping[str, Any], ultra_monthly_usd: float = ULTRA_MONTHLY_USD
    ) -> Dict[str, Any]:
        """Build rolling daily token, AI Studio USD, and Ultra ROI series."""
        raw_days = list(report.get("daily_rollups") or ())
        bounds = report.get("bounds") or {}
        break_even = cls.ultraBreakEvenUsd(ultra_monthly_usd)
        pts = [
            cls._normDayPoint(ymd, row, break_even)
            for ymd, row in cls._expandDateAxis(raw_days, bounds)
        ]
        peak_in = max((p["total_input_tokens"] for p in pts), default=0)
        peak_out = max((p["output_thinking_tokens"] for p in pts), default=0)
        scale = cls.chooseOutScale(peak_in, peak_out)
        for pt in pts:
            pt["scaled_output_tokens"] = pt["output_thinking_tokens"] * scale
        max_tok = max(peak_in, max((p["scaled_output_tokens"] for p in pts), default=0), 1000)
        max_usd = max(
            max((p["uncached_usd"] for p in pts), default=0.0),
            max((p["kv_usd"] for p in pts), default=0.0),
            break_even * 1.2,
        )
        return {
            "start_ymd": str(bounds.get("start_ymd") or (pts[0]["date_ymd"] if pts else "")),
            "end_ymd": str(bounds.get("end_ymd") or (pts[-1]["date_ymd"] if pts else "")),
            "output_scale": scale,
            "break_even_usd": break_even,
            "left_max_tokens": cls.niceCeil(float(max_tok), 1000.0),
            "right_max_usd": cls.niceCeil(max_usd, 10.0),
            "roi": cls._computeUltraRoi(report, pts, ultra_monthly_usd, break_even),
            "points": pts,
        }


def _bindSeriesAliases() -> None:
    """Bind legacy snake_case method descriptors onto QuotaSeriesBuilder."""
    for alias, target in (
        ("ultra_break_even_usd", "ultraBreakEvenUsd"),
        ("nice_ceil", "niceCeil"),
        ("choose_out_scale", "chooseOutScale"),
        ("build_chat_series", "buildChatSeries"),
        ("build_daily_series", "buildDailySeries"),
    ):
        setattr(QuotaSeriesBuilder, alias, QuotaSeriesBuilder.__dict__[target])


_bindSeriesAliases()
