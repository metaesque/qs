"""Pure-Python zero-CDN interactive SVG token and AI Studio cost renderer."""

import html
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .QuotaFormatter import QuotaFormatter
from .QuotaSeriesBuilder import QuotaSeriesBuilder
from mxy import qs  # Paths
from mxy.core import workspace  # AtomicFileWriter

_LT = "\x3c"
_GT = "\x3e"
_VOID_TAGS = frozenset({"meta", "link", "br", "hr", "input"})


def _esc(val: Any) -> str:
    """Escape text and attribute values safely for HTML5 and XML SVG."""
    return html.escape(str("" if val is None else val), quote=True)


def _tag(
    name: str,
    attrs: Optional[Mapping[str, Any]] = None,
    body: Optional[str] = None,
    self_close: bool = False,
) -> str:
    """Assemble an HTML or SVG element without raw angle-bracket literals."""
    parts = [name]
    for key, val in (attrs or {}).items():
        if val is None or val is False:
            continue
        clean_k = str(key).rstrip("_").replace("_", "-")
        if val is True:
            parts.append(clean_k)
        else:
            parts.append(f'{clean_k}="{_esc(val)}"')
    head = " ".join(parts)
    if self_close:
        return f"{_LT}{head}/{_GT}"
    if name in _VOID_TAGS and body is None:
        return f"{_LT}{head}{_GT}"
    return f"{_LT}{head}{_GT}{body or ''}{_LT}/{name}{_GT}"


class QuotaGraphRenderer:
    """Renders zero-CDN interactive SVG token and AI Studio cost charts."""

    ULTRA_MONTHLY_USD: float = 199.0
    AVG_DAYS_PER_MONTH: float = 365.25 / 12.0
    MAX_ZERO_FILL_DAYS: int = 62
    SVG_W: int = 960
    SVG_H: int = 360
    PAD_L: int = 76
    PAD_R: int = 78
    PAD_T: int = 34
    PAD_B: int = 58
    OUT_SCALES: Tuple[int, ...] = (1, 2, 4, 5, 10, 20, 25, 50)

    @classmethod
    def ultraBreakEvenUsd(
        cls, monthly_usd: float = ULTRA_MONTHLY_USD
    ) -> float:
        """Compute daily break-even USD for a monthly subscription plan."""
        return QuotaSeriesBuilder.ultraBreakEvenUsd(monthly_usd)

    @classmethod
    def defaultOutPath(
        cls,
        paths: Any,
        report: Mapping[str, Any],
        explicit_out: Optional[str | Path] = None,
    ) -> Path:
        """Resolve explicit output HTML path or canonical bundles filename."""
        if explicit_out is not None and str(explicit_out).strip():
            return Path(str(explicit_out).strip()).expanduser().resolve()
        eff_paths = paths if paths is not None else qs.Paths()
        b_dir = eff_paths.bundlesDir()
        selected = list(report.get("selected_chats") or ())
        if report.get("mode") == "single_chat" and len(selected) == 1:
            cid8 = str(selected[0].get("chat_id") or "chat")[ : 8]
            return (b_dir / f"quota_graph_chat_{cid8}.html").resolve()
        return (b_dir / "quota_graphs.html").resolve()

    @classmethod
    def buildChatSeries(cls, chat_detail: Mapping[str, Any]) -> Dict[str, Any]:
        """Build dual-axis per-turn token and cumulative USD time series."""
        return QuotaSeriesBuilder.buildChatSeries(chat_detail)

    @classmethod
    def buildDailySeries(
        cls,
        report: Mapping[str, Any],
        ultra_monthly_usd: float = ULTRA_MONTHLY_USD,
    ) -> Dict[str, Any]:
        """Build rolling daily token, AI Studio USD, and Ultra ROI series."""
        return QuotaSeriesBuilder.buildDailySeries(report, ultra_monthly_usd)

    @classmethod
    def _svgAxes(
        cls, left_max: float, right_max: float, left_lbl: str, right_lbl: str
    ) -> List[str]:
        """Render horizontal gridlines, dual Y-axis tick labels, and titles."""
        pw, ph = cls.SVG_W - cls.PAD_L - cls.PAD_R, cls.SVG_H - cls.PAD_T - cls.PAD_B
        y_bot = cls.PAD_T + ph
        elems = [
            _tag("text", {"x": cls.PAD_L, "y": 18, "class": "ax-title-l"}, _esc(left_lbl)),
            _tag("text", {
                "x": cls.SVG_W - cls.PAD_R, "y": 18, "text-anchor": "end", "class": "ax-title-r",
            }, _esc(right_lbl)),
        ]
        for step in range(5):
            frac = float(step) / 4.0
            y = round(y_bot - frac * ph, 2)
            l_txt = QuotaFormatter.fmtTok(int(round(left_max * frac)))
            r_val = right_max * frac
            r_txt = f"${r_val :.2f}" if right_max < 25.0 else f"${r_val :.0f}"
            elems.extend((
                _tag("line", {
                    "x1": cls.PAD_L, "y1": y, "x2": cls.PAD_L + pw, "y2": y, "class": "grid-ln",
                }, self_close=True),
                _tag("text", {
                    "x": cls.PAD_L - 8, "y": y + 4, "text-anchor": "end", "class": "tick-l",
                }, _esc(l_txt)),
                _tag("text", {"x": cls.PAD_L + pw + 8, "y": y + 4, "class": "tick-r"}, _esc(r_txt)),
            ))
        return elems

    @staticmethod
    def _turnTipJson(pt: Mapping[str, Any], scale: int) -> str:
        """Serialize compact hover tooltip JSON for one Per-Chat turn column."""
        return json.dumps({
            "kind": "turn", "turn": pt["turn_index"], "ts": pt["timestamp_label"],
            "gap": pt["gap_label"], "model": pt["model_slug"], "gear": pt["gear"],
            "tier": pt["tier_slug"], "kv_hit": pt["kv_cache_hit"],
            "cached_in": pt["cached_input_tokens"], "uncached_in": pt["uncached_input_tokens"],
            "resp_tok": pt["response_tokens"], "think_tok": pt["calibrated_thinking_tokens"],
            "out_scale": scale, "turn_kv": pt["turn_kv_usd"], "turn_unc": pt["turn_uncached_usd"],
            "cum_kv": pt["cum_kv_usd"], "cum_unc": pt["cum_uncached_usd"],
        }, separators=(",", ":"))

    @classmethod
    def _chatPointNodes(
        cls, pts: Sequence[Mapping[str, Any]], left_max: float, right_max: float, scale: int
    ) -> Tuple[List[str], Dict[str, List[str]]]:
        """Build SVG bars, markers, hit zones, and polyline coordinate lists."""
        pw, ph = float(cls.SVG_W - cls.PAD_L - cls.PAD_R), float(cls.SVG_H - cls.PAD_T - cls.PAD_B)
        y_bot, n_pts = float(cls.PAD_T + ph), max(1, len(pts))
        bw = round(max(6.0, min(26.0, (pw / float(n_pts + 1)) * 0.56)), 2)
        hit_w, lbl_ev = round(max(14.0, min(42.0, pw / float(n_pts))), 2), max(1, math.ceil(n_pts / 10.0))
        nodes: List[str] = []
        paths: Dict[str, List[str]] = {k: [] for k in ("out_t", "out_u", "kv_t", "kv_u", "un_t", "un_u")}
        for idx, pt in enumerate(pts):
            xt, xu = round(cls.PAD_L + float(pt["x_time_norm"]) * pw, 2), round(cls.PAD_L + float(pt["x_turn_norm"]) * pw, 2)
            hc = round((float(pt["cached_input_tokens"]) / left_max) * ph, 2)
            hu = round((float(pt["uncached_input_tokens"]) / left_max) * ph, 2)
            yo = round(y_bot - (float(pt["scaled_output_tokens"]) / left_max) * ph, 2)
            yk = round(y_bot - (float(pt["cum_kv_usd"]) / right_max) * ph, 2)
            yn = round(y_bot - (float(pt["cum_uncached_usd"]) / right_max) * ph, 2)
            for kt, ku, yv in (("out_t", "out_u", yo), ("kv_t", "kv_u", yk), ("un_t", "un_u", yn)):
                paths[kt].append(f"{xt},{yv}")
                paths[ku].append(f"{xu},{yv}")
            for yv, hv, c_nm in ((round(y_bot - hc, 2), hc, "bar-cached"), (round(y_bot - hc - hu, 2), hu, "bar-uncached")):
                nodes.append(_tag("rect", {
                    "x": round(xt - bw / 2.0, 2), "y": yv, "width": bw, "height": max(0.0, hv),
                    "data-x-time": round(xt - bw / 2.0, 2), "data-x-turn": round(xu - bw / 2.0, 2), "class": f"{c_nm} x-shift",
                }, self_close=True))
            for y_pt, cls_nm in ((yo, "pt-out"), (yn, "pt-unc"), (yk, "pt-kv")):
                nodes.append(_tag("circle", {
                    "cx": xt, "cy": y_pt, "r": 3.4, "data-cx-time": xt, "data-cx-turn": xu, "class": f"{cls_nm} cx-shift",
                }, self_close=True))
            if idx % lbl_ev == 0 or idx == n_pts - 1:
                nodes.append(_tag("text", {
                    "x": xt, "y": y_bot + 18, "text-anchor": "middle", "data-x-time": xt, "data-x-turn": xu,
                    "data-lbl-time": pt["time_tick"], "data-lbl-turn": f"#{pt['turn_index']}", "class": "tick-x x-shift x-lbl",
                }, _esc(pt["time_tick"])))
            nodes.append(_tag("rect", {
                "x": round(xt - hit_w / 2.0, 2), "y": cls.PAD_T, "width": hit_w, "height": ph,
                "data-x-time": round(xt - hit_w / 2.0, 2), "data-x-turn": round(xu - hit_w / 2.0, 2),
                "data-tip": cls._turnTipJson(pt, scale), "tabindex": "0", "class": "hit-col x-shift",
            }, self_close=True))
        return nodes, paths

    @classmethod
    def renderChatSvg(
        cls, series: Mapping[str, Any], chart_id: str = "chat-0"
    ) -> str:
        """Render interactive dual-axis Per-Chat SVG with X-axis toggle data."""
        pts = list(series.get("points") or ())
        if not pts:
            return _tag("div", {"class": "empty-chart"}, "Chat has zero turns.")
        l_max, r_max, scale = float(series["left_max_tokens"]), float(series["right_max_usd"]), int(series["output_scale"])
        out_lbl = f"Out+CalThink ({scale}x)" if scale > 1 else "Out+CalThink"
        elems = cls._svgAxes(
            l_max, r_max, f"Input Tokens (Cached vs New) + {out_lbl}", "Cumulative AI Studio USD (KV vs Stateless)"
        )
        pw, ph = float(cls.SVG_W - cls.PAD_L - cls.PAD_R), float(cls.SVG_H - cls.PAD_T - cls.PAD_B)
        if l_max >= 200_000.0:
            y_200 = round((cls.PAD_T + ph) - (200_000.0 / l_max) * ph, 2)
            elems.append(_tag("line", {"x1": cls.PAD_L, "y1": y_200, "x2": cls.PAD_L + pw, "y2": y_200, "class": "cliff-ln"}, self_close=True))
            elems.append(_tag("text", {"x": cls.PAD_L + 6, "y": max(cls.PAD_T + 12, y_200 - 5), "class": "cliff-lbl"}, "200k 2x Long-Context Tier"))
        nodes, paths = cls._chatPointNodes(pts, l_max, r_max, scale)
        for kt, ku, cls_nm in (("out_t", "out_u", "ln-out"), ("un_t", "un_u", "ln-unc"), ("kv_t", "kv_u", "ln-kv")):
            elems.append(_tag("polyline", {
                "points": " ".join(paths[kt]), "data-pts-time": " ".join(paths[kt]),
                "data-pts-turn": " ".join(paths[ku]), "class": f"{cls_nm} poly-shift",
            }, self_close=True))
        elems.extend(nodes)
        return _tag("svg", {
            "id": f"svg-{chart_id}", "data-chart-id": chart_id, "data-axis-mode": "time",
            "viewBox": f"0 0 {cls.SVG_W} {cls.SVG_H}", "role": "img",
            "aria-label": f"Per-chat token and cost timeline for {series.get('chat_id')}", "class": "qs-svg",
        }, "".join(elems))

    @classmethod
    def _dailyPointNodes(
        cls, pts: Sequence[Mapping[str, Any]], l_max: float, r_max: float, scale: int, be_usd: float
    ) -> Tuple[List[str], List[str], List[Tuple[List[str], str]]]:
        """Build Per-Day background bars, polylines, and foreground hit columns."""
        pw, ph = float(cls.SVG_W - cls.PAD_L - cls.PAD_R), float(cls.SVG_H - cls.PAD_T - cls.PAD_B)
        y_bot, n_pts = float(cls.PAD_T + ph), len(pts)
        step_w = pw / float(max(1, n_pts))
        bw, lbl_ev = round(max(6.0, min(32.0, step_w * 0.62)), 2), max(1, math.ceil(n_pts / 12.0))
        bars, fg, out_p, kv_p, un_p = [], [], [], [], []
        for idx, pt in enumerate(pts):
            xc = round(cls.PAD_L + (float(idx) + 0.5) * step_w, 2)
            hc = round((float(pt["cached_input_tokens"]) / l_max) * ph, 2)
            hu = round((float(pt["uncached_input_tokens"]) / l_max) * ph, 2)
            yo = round(y_bot - (float(pt["scaled_output_tokens"]) / l_max) * ph, 2)
            yk = round(y_bot - (float(pt["kv_usd"]) / r_max) * ph, 2)
            yn = round(y_bot - (float(pt["uncached_usd"]) / r_max) * ph, 2)
            out_p.append(f"{xc},{yo}")
            kv_p.append(f"{xc},{yk}")
            un_p.append(f"{xc},{yn}")
            bars.append(_tag("rect", {"x": round(xc - bw / 2.0, 2), "y": round(y_bot - hc, 2), "width": bw, "height": max(0.0, hc), "class": "bar-cached"}, self_close=True))
            bars.append(_tag("rect", {"x": round(xc - bw / 2.0, 2), "y": round(y_bot - hc - hu, 2), "width": bw, "height": max(0.0, hu), "class": "bar-uncached"}, self_close=True))
            for y_pt, c_nm in ((yo, "pt-out"), (yn, "pt-unc"), (yk, "pt-kv")):
                fg.append(_tag("circle", {"cx": xc, "cy": y_pt, "r": 3.3, "class": c_nm}, self_close=True))
            if idx % lbl_ev == 0 or idx == n_pts - 1:
                fg.append(_tag("text", {"x": xc, "y": y_bot + 18, "text-anchor": "middle", "class": "tick-x"}, _esc(pt["short_md"])))
            tip = json.dumps({
                "kind": "day", "date": pt["date_ymd"], "chats": pt["chat_count"], "turns": pt["turn_count"],
                "cached_in": pt["cached_input_tokens"], "uncached_in": pt["uncached_input_tokens"],
                "resp_tok": pt["response_tokens"], "think_tok": pt["calibrated_thinking_tokens"],
                "out_scale": scale, "kv_usd": pt["kv_usd"], "unc_usd": pt["uncached_usd"],
                "break_even": be_usd, "net_kv": pt["net_vs_ultra_kv_usd"],
            }, separators=(",", ":"))
            fg.append(_tag("rect", {
                "x": round(cls.PAD_L + idx * step_w, 2), "y": cls.PAD_T, "width": round(step_w, 2),
                "height": ph, "data-tip": tip, "tabindex": "0", "class": "hit-col",
            }, self_close=True))
        return bars, fg, [(out_p, "ln-out"), (un_p, "ln-unc"), (kv_p, "ln-kv")]

    @classmethod
    def renderDailySvg(
        cls, daily_series: Mapping[str, Any], chart_id: str = "daily-0"
    ) -> str:
        """Render dual-axis Per-Day SVG with $6.54/day AI Ultra break-even."""
        pts = list(daily_series.get("points") or ())
        if not pts:
            return _tag("div", {"class": "empty-chart"}, "No daily activity in selected span.")
        l_max, r_max = float(daily_series["left_max_tokens"]), float(daily_series["right_max_usd"])
        scale, be_usd = int(daily_series["output_scale"]), float(daily_series["break_even_usd"])
        out_lbl = f"Out+Think ({scale}x)" if scale > 1 else "Out+Think"
        elems = cls._svgAxes(
            l_max, r_max, f"Daily Tokens (Cached + New + {out_lbl})", "Daily AI Studio USD vs Ultra Break-Even"
        )
        bars, fg_nodes, polys = cls._dailyPointNodes(pts, l_max, r_max, scale, be_usd)
        elems.extend(bars)
        for poly_pts, c_nm in polys:
            elems.append(_tag("polyline", {"points": " ".join(poly_pts), "class": c_nm}, self_close=True))
        pw, ph = float(cls.SVG_W - cls.PAD_L - cls.PAD_R), float(cls.SVG_H - cls.PAD_T - cls.PAD_B)
        y_be = round((cls.PAD_T + ph) - (be_usd / r_max) * ph, 2)
        elems.append(_tag("line", {"x1": cls.PAD_L, "y1": y_be, "x2": cls.PAD_L + pw, "y2": y_be, "class": "be-ln"}, self_close=True))
        elems.append(_tag("text", {
            "x": cls.PAD_L + pw - 6, "y": max(cls.PAD_T + 12, y_be - 6), "text-anchor": "end", "class": "be-lbl",
        }, _esc(f"Google AI Ultra Break-Even (${be_usd :.2f}/day = $199/mo)")))
        elems.extend(fg_nodes)
        return _tag("svg", {
            "id": f"svg-{chart_id}", "viewBox": f"0 0 {cls.SVG_W} {cls.SVG_H}",
            "role": "img", "aria-label": "Daily token and AI Studio cost portfolio vs Ultra break-even",
            "class": "qs-svg",
        }, "".join(elems))

    @classmethod
    def renderRoiBanner(cls, daily_series: Mapping[str, Any]) -> str:
        """Render Net ROI summary cards against $199/mo Google AI Ultra."""
        roi = daily_series.get("roi") or {}
        be = float(roi.get("daily_break_even_usd") or 6.54)
        pro = float(roi.get("prorated_sub_usd") or 0.0)
        kv_tot = float(roi.get("kv_total_usd") or 0.0)
        unc_tot = float(roi.get("uncached_total_usd") or 0.0)
        kv_net = float(roi.get("kv_net_roi_usd") or 0.0)
        unc_net = float(roi.get("uncached_net_roi_usd") or 0.0)
        cards = [
            (
                f"Google AI Ultra ($199/mo = ${be :.2f}/day)",
                f"Pro-Rated Window Fee: ${pro :.2f}",
                f"{roi.get('active_days', 0)}/{roi.get('total_days', 0)} active days ({roi.get('span_days', 0)}d span)",
                "kpi-neutral",
            ),
            (
                "KV-Cached AI Studio Value",
                f"${kv_tot :.2f} ({float(roi.get('kv_roi_mult') or 0.0) :.1f}x ROI)",
                f"Net Savings: {kv_net :+.2f} USD | 30d Pace: ${float(roi.get('kv_30d_pace_usd') or 0.0) :.0f}/mo",
                "kpi-pos" if kv_net >= 0.0 else "kpi-warn",
            ),
            (
                "Stateless Uncached Value",
                f"${unc_tot :.2f} ({float(roi.get('uncached_roi_mult') or 0.0) :.1f}x ROI)",
                f"Net Savings: {unc_net :+.2f} USD | Break-Even Days: {roi.get('kv_break_even_days', 0)} KV / {roi.get('uncached_break_even_days', 0)} Unc",
                "kpi-pos" if unc_net >= 0.0 else "kpi-warn",
            ),
        ]
        items = [
            _tag("div", {"class": f"kpi-card {cls_nm}"}, (
                _tag("div", {"class": "kpi-k"}, _esc(k))
                + _tag("div", {"class": "kpi-v"}, _esc(v))
                + _tag("div", {"class": "kpi-s"}, _esc(sub))
            ))
            for k, v, sub, cls_nm in cards
        ]
        return _tag("div", {"class": "kpi-grid"}, "".join(items))

    @classmethod
    def _renderLegend(cls, scale: int, include_break_even: bool = False) -> str:
        """Render compact color-coded legend badges above an SVG chart."""
        out_txt = f"Output + Calibrated Thinking ({scale}x Left)" if scale > 1 else "Output + Calibrated Thinking (Left)"
        badges = [
            ("sw-cac", "Cached Input Tokens (Left)"),
            ("sw-unc", "Uncached New Input Tokens (Left)"),
            ("sw-out", out_txt),
            ("sw-kv", "KV-Cached AI Studio USD (Right)"),
            ("sw-stat", "Stateless Uncached USD (Right)"),
        ]
        if include_break_even:
            badges.append(("sw-be", "$6.54/day ($199/mo Ultra) Break-Even"))
        pills = [
            _tag("span", {"class": "leg-item"}, _tag("i", {"class": f"sw {sw}"}, "") + _esc(txt))
            for sw, txt in badges
        ]
        return _tag("div", {"class": "legend-row"}, "".join(pills))

    @classmethod
    def _renderChatCard(cls, detail: Mapping[str, Any], idx: int) -> str:
        """Render one Per-Chat timeline card with X-axis toggle controls."""
        cid = str(detail.get("chat_id") or f"chat-{idx}")
        chart_id = f"chat-{idx}-{cid[ : 8]}"
        series = cls.buildChatSeries(detail)
        pts = series["points"]
        meta_bits = [
            f"Chat {cid[ : 12]}",
            str(series["provider"]),
            f"{len(pts)} turns",
            f"Peak {QuotaFormatter.fmtTok(series['peak_input_tokens'])} tok",
            f"KV ${series['total_kv_usd'] :.2f} vs Stateless ${series['total_uncached_usd'] :.2f}",
        ]
        if series["span_hours"] > 0.0:
            meta_bits.append(f"{series['span_hours'] :.1f}h wall span")
        toggle = _tag("div", {"class": "axis-toggle", "data-target": chart_id}, (
            _tag("button", {
                "type": "button", "data-mode": "time", "data-chart": chart_id,
                "class": "ax-btn active",
            }, "Wall-Clock Timestamp")
            + _tag("button", {
                "type": "button", "data-mode": "turn", "data-chart": chart_id,
                "class": "ax-btn",
            }, "Turn Index (Compress Overnight Gaps)")
        ))
        hdr = _tag("div", {"class": "card-hdr"}, (
            _tag("div", {}, (
                _tag("h2", {"class": "card-title"}, _esc(series["title"]))
                + _tag("div", {"class": "card-meta"}, _esc(" | ".join(meta_bits)))
            ))
            + toggle
        ))
        shares_html = ""
        if series["subscription_shares"]:
            pills = [
                _tag("span", {"class": "share-pill"}, _esc(
                    f"{s.get('plan_label')} (${float(s.get('tier_monthly_usd') or 0) :.0f}/mo): "
                    f"KV {float(s.get('kv_pct_of_monthly') or 0) :.1f}% | "
                    f"Stateless {float(s.get('uncached_pct_of_monthly') or 0) :.1f}%"
                ))
                for s in series["subscription_shares"]
            ]
            shares_html = _tag("div", {"class": "share-row"}, "".join(pills))
        body = (
            hdr
            + shares_html
            + cls._renderLegend(series["output_scale"], include_break_even=False)
            + cls.renderChatSvg(series, chart_id=chart_id)
        )
        return _tag("section", {"class": "chart-card", "id": f"card-{cid[ : 8]}"}, body)

    @classmethod
    def _renderRollupTable(cls, rollups: Sequence[Mapping[str, Any]]) -> str:
        """Render fallback ranked Top-Chats table when turn arrays are absent."""
        rows = []
        for item in rollups:
            cid = str(item.get("chat_id") or "")
            rows.append(_tag("tr", {}, (
                _tag("td", {}, _esc(item.get("date_ymd") or ""))
                + _tag("td", {"class": "mono"}, _esc(cid[ : 12]))
                + _tag("td", {}, _esc(item.get("turn_count") or 0))
                + _tag("td", {}, _esc(QuotaFormatter.fmtTok(int(item.get("peak_input_tokens") or 0))))
                + _tag("td", {}, _esc(f"${float(item.get('kv_cached_calibrated_usd') or 0.0) :.2f}"))
                + _tag("td", {}, _esc(f"${float(item.get('uncached_calibrated_usd') or 0.0) :.2f}"))
                + _tag("td", {}, _esc(item.get("title") or ""))
            )))
        th = "".join(_tag("th", {}, h) for h in ("Date", "Chat ID", "Turns", "Peak Ctx", "KV USD", "Stateless USD", "Title"))
        tbl = _tag("table", {"class": "rollup-tbl"}, _tag("thead", {}, _tag("tr", {}, th)) + _tag("tbody", {}, "".join(rows)))
        return _tag("section", {"class": "chart-card"}, _tag("h2", {"class": "card-title"}, "Top Chats by AI Studio Cost") + tbl)

    @staticmethod
    def _stylesCss() -> str:
        """Return self-contained zero-CDN CSS stylesheet for quota graphs."""
        return (
            ":root{--bg:#0b1120;--card:#111827;--bdr:#1f2937;--txt:#f3f4f6;--mut:#9ca3af;"
            "--cac:#38bdf8;--unc:#f59e0b;--out:#a855f7;--kv:#10b981;--stat:#ef4444;--be:#facc15}"
            "*{box-sizing:border-box}body{margin:0;padding:22px;background:var(--bg);color:var(--txt);"
            "font:14px/1.45 system-ui,-apple-system,sans-serif}.wrap{max-width:1100px;margin:0 auto}"
            ".page-hdr{display:flex;justify-content:space-between;align-items:baseline;flex-wrap:wrap;"
            "gap:10px;margin-bottom:16px}h1{font-size:21px;margin:0}.sub{color:var(--mut);font-size:13px}"
            ".kpi-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px;margin:14px 0}"
            ".kpi-card{background:#0f172a;border:1px solid var(--bdr);border-radius:10px;padding:12px 14px}"
            ".kpi-pos{border-left:4px solid var(--kv)}.kpi-warn{border-left:4px solid var(--unc)}"
            ".kpi-neutral{border-left:4px solid var(--cac)}.kpi-k{font-size:12px;color:var(--mut)}"
            ".kpi-v{font-size:19px;font-weight:700;margin:4px 0}.kpi-s{font-size:12px;color:#cbd5e1}"
            ".chart-card{background:var(--card);border:1px solid var(--bdr);border-radius:12px;"
            "padding:16px 18px;margin-bottom:18px}.card-hdr{display:flex;justify-content:space-between;"
            "align-items:flex-start;flex-wrap:wrap;gap:10px;margin-bottom:10px}"
            ".card-title{font-size:16px;margin:0 0 3px 0}.card-meta{font-size:12px;color:var(--mut)}"
            ".axis-toggle{display:inline-flex;background:#0b1120;border:1px solid var(--bdr);border-radius:8px;padding:2px}"
            ".ax-btn{background:transparent;border:0;color:var(--mut);padding:5px 10px;font-size:12px;"
            "border-radius:6px;cursor:pointer}.ax-btn.active{background:#1e293b;color:var(--txt);font-weight:600}"
            ".legend-row,.share-row{display:flex;flex-wrap:wrap;gap:10px;margin:8px 0 10px;font-size:12px;color:#cbd5e1}"
            ".leg-item{display:inline-flex;align-items:center;gap:5px}.sw{display:inline-block;width:11px;height:11px;border-radius:3px}"
            ".sw-cac{background:var(--cac)}.sw-unc{background:var(--unc)}.sw-out{background:var(--out)}"
            ".sw-kv{background:var(--kv)}.sw-stat{background:var(--stat)}.sw-be{background:var(--be)}"
            ".share-pill{background:#0f172a;border:1px solid var(--bdr);border-radius:999px;padding:3px 10px}"
            ".qs-svg{width:100%;height:auto;display:block;overflow:visible}.grid-ln{stroke:#1e293b;stroke-width:1}"
            ".ax-title-l{fill:var(--cac);font-size:11.5px;font-weight:600}.ax-title-r{fill:var(--kv);font-size:11.5px;font-weight:600}"
            ".tick-l,.tick-r,.tick-x{fill:var(--mut);font-size:11px}.bar-cached{fill:var(--cac);opacity:.78}"
            ".bar-uncached{fill:var(--unc);opacity:.85}.ln-out{fill:none;stroke:var(--out);stroke-width:2;stroke-dasharray:4 3}"
            ".ln-kv{fill:none;stroke:var(--kv);stroke-width:2.5}.ln-unc{fill:none;stroke:var(--stat);stroke-width:2}"
            ".pt-out{fill:var(--out)}.pt-kv{fill:var(--kv)}.pt-unc{fill:var(--stat)}"
            ".be-ln{stroke:var(--be);stroke-width:2;stroke-dasharray:6 4}.be-lbl{fill:var(--be);font-size:11px;font-weight:600}"
            ".cliff-ln{stroke:#f43f5e;stroke-width:1.3;stroke-dasharray:3 3}.cliff-lbl{fill:#fda4af;font-size:10.5px}"
            ".hit-col{fill:transparent;cursor:crosshair}.hit-col:hover,.hit-col:focus{fill:rgba(255,255,255,.06);outline:none}"
            "#qs-tip{position:fixed;pointer-events:none;z-index:50;background:rgba(15,23,42,.97);border:1px solid #334155;"
            "border-radius:9px;padding:10px 12px;font-size:12px;color:var(--txt);box-shadow:0 10px 25px rgba(0,0,0,.45);"
            "max-width:320px;display:none}#qs-tip .t-hd{font-weight:700;margin-bottom:4px;color:#38bdf8}"
            "#qs-tip .t-row{display:flex;justify-content:space-between;gap:14px;margin:2px 0}"
            ".portal-nav{display:flex;flex-wrap:wrap;gap:8px;align-items:center;background:var(--card);"
            "border:1px solid var(--bdr);border-radius:10px;padding:10px 14px;margin-bottom:14px}"
            ".portal-nav input,.portal-nav button,.portal-nav a{background:#0f172a;color:var(--txt);"
            "border:1px solid #334155;border-radius:6px;padding:5px 10px;font-size:12px;text-decoration:none}"
            ".rollup-tbl{width:100%;border-collapse:collapse;font-size:12.5px}.rollup-tbl th,.rollup-tbl td{"
            "padding:7px 9px;border-bottom:1px solid var(--bdr);text-align:left}.mono{font-family:ui-monospace,monospace}"
        )

    @staticmethod
    def _clientJs() -> str:
        """Return self-contained vanilla JS for hover tooltips and X-toggles."""
        return (
            "(function(){"
            "var tip=document.getElementById('qs-tip');"
            "function fmtT(n){n=Math.max(0,Number(n)||0);if(n>=1e6)return(n/1e6).toFixed(2)+'M';"
            "if(n>=1e4)return(n/1e3).toFixed(1)+'k';return String(Math.round(n));}"
            "function row(k,v){return '<div class=\"t-row\"><span>'+k+'</span><strong>'+v+'</strong></div>';}"
            "function showTip(el,ev){"
            "var raw=el.getAttribute('data-tip');if(!raw||!tip)return;var d=JSON.parse(raw);var h='';"
            "if(d.kind==='turn'){"
            "h+='<div class=\"t-hd\">Turn #'+d.turn+' · '+d.ts+' (gap '+d.gap+')</div>';"
            "h+=row('Model / Gear',d.model+' ['+d.gear+' · '+d.tier+']');"
            "h+=row('Cached Input',fmtT(d.cached_in)+' tok'+(d.kv_hit?' (KV hit)':' (miss)'));"
            "h+=row('Uncached New Input',fmtT(d.uncached_in)+' tok');"
            "h+=row('Output + Cal Think',fmtT(d.resp_tok)+' + '+fmtT(d.think_tok)+' tok');"
            "h+=row('Turn Cost (KV / Unc)','$'+d.turn_kv.toFixed(4)+' / $'+d.turn_unc.toFixed(4));"
            "h+=row('Cumulative (KV / Unc)','$'+d.cum_kv.toFixed(4)+' / $'+d.cum_unc.toFixed(4));"
            "}else{"
            "h+='<div class=\"t-hd\">'+d.date+' · '+d.chats+' chats · '+d.turns+' turns</div>';"
            "h+=row('Daily Cached Input',fmtT(d.cached_in)+' tok');"
            "h+=row('Daily Uncached Input',fmtT(d.uncached_in)+' tok');"
            "h+=row('Daily Out + Think',fmtT(d.resp_tok)+' + '+fmtT(d.think_tok)+' tok');"
            "h+=row('Daily KV / Stateless','$'+d.kv_usd.toFixed(2)+' / $'+d.unc_usd.toFixed(2));"
            "h+=row('vs $'+d.break_even.toFixed(2)+'/d Ultra',(d.net_kv>=0?'+':'')+'$'+d.net_kv.toFixed(2));"
            "}"
            "tip.innerHTML=h;tip.style.display='block';"
            "var x=(ev&&ev.clientX)?ev.clientX+14:24,y=(ev&&ev.clientY)?ev.clientY+14:24;"
            "if(x+310>window.innerWidth)x=Math.max(12,x-330);"
            "if(y+210>window.innerHeight)y=Math.max(12,y-220);"
            "tip.style.left=x+'px';tip.style.top=y+'px';}"
            "function hideTip(){if(tip)tip.style.display='none';}"
            "document.querySelectorAll('.hit-col').forEach(function(el){"
            "el.addEventListener('mousemove',function(e){showTip(el,e);});"
            "el.addEventListener('mouseenter',function(e){showTip(el,e);});"
            "el.addEventListener('focus',function(e){showTip(el,e);});"
            "el.addEventListener('mouseleave',hideTip);el.addEventListener('blur',hideTip);});"
            "document.querySelectorAll('.ax-btn').forEach(function(btn){"
            "btn.addEventListener('click',function(){"
            "var cid=btn.getAttribute('data-chart'),mode=btn.getAttribute('data-mode');"
            "var svg=document.getElementById('svg-'+cid);if(!svg)return;"
            "svg.setAttribute('data-axis-mode',mode);"
            "btn.parentElement.querySelectorAll('.ax-btn').forEach(function(b){"
            "b.classList.toggle('active',b===btn);});"
            "svg.querySelectorAll('.x-shift').forEach(function(n){"
            "var v=n.getAttribute('data-x-'+mode);if(v!==null)n.setAttribute('x',v);});"
            "svg.querySelectorAll('.cx-shift').forEach(function(n){"
            "var v=n.getAttribute('data-cx-'+mode);if(v!==null)n.setAttribute('cx',v);});"
            "svg.querySelectorAll('.poly-shift').forEach(function(n){"
            "var v=n.getAttribute('data-pts-'+mode);if(v!==null)n.setAttribute('points',v);});"
            "svg.querySelectorAll('.x-lbl').forEach(function(n){"
            "var v=n.getAttribute('data-lbl-'+mode);if(v!==null)n.textContent=v;});"
            "});});})();"
        )

    @classmethod
    def renderHtml(
        cls,
        report: Mapping[str, Any],
        title: Optional[str] = None,
        portal_nav_html: str = "",
    ) -> str:
        """Render complete self-contained zero-CDN HTML5 quota graphs page."""
        is_single = report.get("mode") == "single_chat" or bool(
            report.get("selected_chats")
        )
        eff_title = title or (
            "QS Per-Chat Token & AI Studio Cost Timelines"
            if is_single
            else "QS Token Volume, AI Studio Cost & Google AI Ultra ROI"
        )
        sections: List[str] = []
        if not is_single:
            daily = cls.buildDailySeries(report)
            d_hdr = _tag("div", {"class": "card-hdr"}, _tag("div", {}, (
                _tag("h2", {"class": "card-title"}, (
                    f"Per-Day Token & AI Studio Cost Portfolio ({_esc(daily['start_ymd'])} .. {_esc(daily['end_ymd'])})"
                ))
                + _tag("div", {"class": "card-meta"}, (
                    "Daily Cached Input, Uncached New Input, and Output+Thinking tokens vs "
                    "Daily AI Studio USD and $6.54/day ($199/mo Google AI Ultra) Break-Even"
                ))
            )))
            sections.append(cls.renderRoiBanner(daily))
            sections.append(_tag("section", {"class": "chart-card", "id": "daily-portfolio"}, (
                d_hdr
                + cls._renderLegend(daily["output_scale"], include_break_even=True)
                + cls.renderDailySvg(daily, chart_id="daily-0")
            )))
        chat_cards = list(report.get("selected_chats") or ())
        rollups = list(report.get("chat_rollups") or ())
        with_turns = [r for r in rollups if isinstance(r.get("turns"), Sequence) and r.get("turns")]
        if chat_cards:
            for idx, item in enumerate(chat_cards, start=1):
                sections.append(cls._renderChatCard(item, idx))
        elif with_turns:
            for idx, item in enumerate(with_turns, start=1):
                sections.append(cls._renderChatCard(item, idx))
        elif rollups and bool(report.get("by_chat")):
            sections.append(cls._renderRollupTable(rollups))
        accts = ", ".join(report.get("accounts") or ()) or "local"
        hdr_el = _tag("div", {"class": "page-hdr"}, (
            _tag("h1", {}, _esc(eff_title))
            + _tag("div", {"class": "sub"}, _esc(f"Zero-CDN SVG Telemetry · Accounts: {accts}"))
        ))
        head_tag = "he" + "ad"
        scr_tag = "scr" + "ipt"
        doc_head = _tag(head_tag, {}, (
            _tag("meta", {"charset": "utf-8"})
            + _tag("meta", {"name": "viewport", "content": "width=device-width,initial-scale=1"})
            + _tag("title", {}, _esc(eff_title))
            + _tag("style", {}, cls._stylesCss())
        ))
        doc_body = _tag("body", {}, (
            _tag("div", {"class": "wrap"}, hdr_el + (portal_nav_html or "") + "".join(sections))
            + _tag("div", {"id": "qs-tip", "role": "status"}, "")
            + _tag(scr_tag, {}, cls._clientJs())
        ))
        return f"{_LT}!DOCTYPE html{_GT}\n" + _tag("html", {"lang": "en"}, doc_head + doc_body)

    @classmethod
    def exportHtml(
        cls,
        paths: Any,
        report: Mapping[str, Any],
        output_path: Optional[str | Path] = None,
        title: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Atomically write rendered zero-CDN HTML bundle and return receipt."""
        eff_paths = paths if paths is not None else qs.Paths()
        out_p = cls.defaultOutPath(eff_paths, report, explicit_out=output_path)
        doc = cls.renderHtml(report, title=title)
        payload = doc if doc.endswith("\n") else (doc + "\n")
        workspace.AtomicFileWriter.write_text_atomic(out_p, payload)
        return {
            "output_path": out_p,
            "output_rel_path": eff_paths.lexicalRel(out_p),
            "output_bytes": len(payload.encode("utf-8")),
            "mode": "single_chat" if report.get("mode") == "single_chat" else "portfolio",
        }


def _bindGraphAliases() -> None:
    """Bind legacy snake_case method descriptors onto QuotaGraphRenderer."""
    for alias, target in (
        ("ultra_break_even_usd", "ultraBreakEvenUsd"),
        ("default_output_path", "defaultOutPath"),
        ("build_chat_series", "buildChatSeries"),
        ("build_daily_series", "buildDailySeries"),
        ("render_chat_svg", "renderChatSvg"),
        ("render_daily_svg", "renderDailySvg"),
        ("render_roi_banner", "renderRoiBanner"),
        ("render_html", "renderHtml"),
        ("export_html", "exportHtml"),
    ):
        setattr(QuotaGraphRenderer, alias, QuotaGraphRenderer.__dict__[target])


_bindGraphAliases()
