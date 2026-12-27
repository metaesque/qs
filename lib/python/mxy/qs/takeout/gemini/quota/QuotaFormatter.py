"""Compact <=80-column zero-backtick ASCII formatter for QuotaReporter."""

from typing import Any, List, Mapping, Sequence, Tuple

from .CostCalibrator import CostCalibrator
from mxy import qs  # ProviderSpec


class QuotaFormatter:
    """Renders <=80-column quota, per-chat, single-chat, and ROI tables."""

    BILLING_MONTH_DAYS: float = 30.0

    @staticmethod
    def _sanitizeLines(lines: Sequence[str]) -> str:
        """Sanitize backticks, dollar signs, and dashes within <=80 columns."""
        tick = "\x60"
        return "\n".join(
            ln.replace(tick, "")
            .replace("\x24", "USD ")
            .replace("\u2014", "--")
            .replace("\u2013", "-")[ : 80]
            for ln in lines
        )

    @staticmethod
    def _cleanTitle(raw_title: Any, max_len: int) -> str:
        """Collapse whitespace and strip forbidden glyphs from chat titles."""
        txt = " ".join(str(raw_title or "").split())
        txt = (
            txt.replace("\x60", "'")
            .replace("\x24", "USD ")
            .replace("\u2014", "-")
            .replace("\u2013", "-")
        )
        if not txt:
            txt = "Untitled"
        if len(txt) <= max_len:
            return txt
        return (txt[ : max(1, max_len - 2)].rstrip() + "..")[ : max_len]

    @staticmethod
    def fmtTok(count: int) -> str:
        """Format an integer token count into a compact <=6-char ASCII label."""
        val = max(0, int(count))
        if val >= 100_000_000:
            return f"{val / 1_000_000 :.0f}M"
        if val >= 1_000_000:
            return f"{val / 1_000_000 :.2f}M"
        if val >= 100_000:
            return f"{val / 1_000 :.0f}k"
        if val >= 10_000:
            return f"{val / 1_000 :.1f}k"
        return str(val)

    @classmethod
    def renderProviders(cls, report: Mapping[str, Any]) -> List[str]:
        """Render <=80-column per-provider chat, turn, token, and USD rows."""
        rows = list(report.get("provider_breakdown") or ())
        if not rows:
            return []
        active = [r for r in rows if int(r.get("turn_count") or 0) > 0]
        shown = active if active else rows[ : 1]
        lines: List[str] = [
            "",
            "Provider Breakdown:",
            "Provider | Chats | Turns |  Cum In |   Cal T |    Resp | Unc Cal |  KV Cal",
            "---------+-------+-------+---------+---------+---------+---------+--------",
        ]
        for row in shown:
            prov = qs.ProviderSpec.normalize(str(row.get("provider") or ""))
            cum_in = int(row.get("cumulative_input_tokens", row.get("input_tokens", 0)))
            cal_t = int(row.get("calibrated_thinking_tokens", row.get("thinking_tokens", 0)))
            resp_t = int(row.get("response_tokens") or 0)
            unc_u = float(row.get("uncached_calibrated_usd", row.get("total_api_usd", 0.0)))
            kv_u = float(row.get("kv_cached_calibrated_usd", unc_u))
            lines.append(
                f"{prov :8s} | {int(row.get('chat_count') or 0) :5d} | "
                f"{int(row.get('turn_count') or 0) :5d} | {cls.fmtTok(cum_in) :>7s} | "
                f"{cls.fmtTok(cal_t) :>7s} | {cls.fmtTok(resp_t) :>7s} | "
                f"{unc_u :7.2f} | {kv_u :7.2f}"
            )
        return lines

    @classmethod
    def renderByModel(cls, report: Mapping[str, Any]) -> List[str]:
        """Render <=80-column per-model turn, token, tok/s, and USD table."""
        rows = list(report.get("model_breakdown") or ())
        lines: List[str] = [
            "",
            "Per-Model Gemini 4 & Farm Breakdown:",
            "Model Slug               | Trn |  Cum In | Cal Out | Tok/s | Unc USD |  KV USD",
            "-------------------------+-----+---------+---------+-------+---------+--------",
        ]
        if not rows:
            lines.append("   (no verified model turns in selected date span)")
            return lines
        for row in rows:
            slug = str(row.get("model_slug") or "gemini-unverified")[ : 24]
            trn = int(row.get("turn_count") or 0)
            cum_in = int(row.get("cumulative_input_tokens", row.get("input_tokens", 0)))
            cal_out = int(row.get("calibrated_output_tokens", row.get("output_tokens", 0)))
            tps = float(row.get("tok_per_sec") or 0.0)
            unc_u = float(row.get("uncached_calibrated_usd", row.get("total_api_usd", 0.0)))
            kv_u = float(row.get("kv_cached_calibrated_usd", unc_u))
            lines.append(
                f"{slug :24s} | {trn :3d} | {cls.fmtTok(cum_in) :>7s} | "
                f"{cls.fmtTok(cal_out) :>7s} | {tps :5.1f} | {unc_u :7.2f} | {kv_u :7.2f}"
            )
        return lines

    @classmethod
    def renderWindows(cls, report: Mapping[str, Any]) -> List[str]:
        """Render <=80-column peak rolling window and daily rollup tables."""
        win_h, lim = float(report["window_hours"]), report["top_windows_limit"]
        lines: List[str] = [
            "",
            f"Top {win_h :.1f}h Non-Overlapping Windows (limit {lim}):",
            "Rk | Window Start UTC | Trn | H/M/L/N   |  Cum In | Cal Out | Unc USD |  KV USD",
            "---+------------------+-----+-----------+---------+---------+---------+--------",
        ]
        peaks = report.get("peak_windows") or []
        if not peaks:
            lines.append("   (no verified turns in selected date span)")
        for win in peaks:
            gt = win["gear_turns"]
            hi_cnt = int(gt.get("XHIGH", 0)) + int(gt.get("HIGH", 0))
            g_str = f"{hi_cnt}/{gt.get('MED', 0)}/{gt.get('LOW', 0)}/{gt.get('NONE', 0)}"[ : 9]
            cum_in = int(win.get("cumulative_input_tokens", win["input_tokens"]))
            cal_out = int(win.get("calibrated_output_tokens", win["output_tokens"]))
            unc_u = float(win.get("uncached_calibrated_usd", win["total_api_usd"]))
            kv_u = float(win.get("kv_cached_calibrated_usd", unc_u))
            lines.append(
                f"{int(win['rank']) :2d} | {str(win['window_start_utc']) :16s} | "
                f"{int(win['turn_count']) :3d} | {g_str :9s} | "
                f"{cls.fmtTok(cum_in) :>7s} | {cls.fmtTok(cal_out) :>7s} | "
                f"{unc_u :7.2f} | {kv_u :7.2f}"
            )
        lines.extend([
            "",
            "Daily Chronological Rollup:",
            "Date       | Trn |  Hi |  Cum In |  Cal Th |   Resp |  UncCal |   KVCal",
            "-----------+-----+-----+---------+---------+--------+---------+--------",
        ])
        days = report.get("daily_rollups") or []
        if not days:
            lines.append("   (no verified daily activity in selected date span)")
        for day in days:
            cum_in = int(day.get("cumulative_input_tokens", day["input_tokens"]))
            cal_th = int(day.get("calibrated_thinking_tokens", day["thinking_tokens"]))
            hi_day = int(day["gear_turns"].get("XHIGH", 0)) + int(day["gear_turns"].get("HIGH", 0))
            unc_u = float(day.get("uncached_calibrated_usd", day["total_api_usd"]))
            kv_u = float(day.get("kv_cached_calibrated_usd", unc_u))
            lines.append(
                f"{str(day['date_ymd']) :10s} | {int(day['turn_count']) :3d} | "
                f"{hi_day :3d} | {cls.fmtTok(cum_in) :>7s} | "
                f"{cls.fmtTok(cal_th) :>7s} | {cls.fmtTok(day['response_tokens']) :>6s} | "
                f"{unc_u :7.2f} | {kv_u :7.2f}"
            )
        return lines

    @staticmethod
    def _formatRoiRow(tier: Mapping[str, Any]) -> str:
        """Format one subscription ROI row within <=80 ASCII columns."""
        mo_u = float(tier["tier_monthly_usd"])
        name = "AI Pro" if abs(mo_u - 20.0) < 0.5 else "AI Ultra"
        lbl = f"{name} ({mo_u :.0f})"[ : 14]
        u_vis = float(tier.get("uncached_visible_usd", tier["window_api_usd"]))
        u_cal = float(tier.get("uncached_calibrated_usd", tier["window_api_usd"]))
        k_cal = float(tier.get("kv_cached_calibrated_usd", u_cal))
        u_roi = float(tier.get("uncached_cal_roi_mult", tier["roi_multiplier"]))
        k_roi = float(tier.get("kv_cal_roi_mult", u_roi))
        k_sav = float(tier.get("kv_cal_net_savings_usd", tier["window_net_savings_usd"]))
        u_str = f"{u_roi :4.0f}x" if u_roi >= 100.0 else f"{u_roi :4.1f}x"
        k_str = f"{k_roi :4.0f}x" if k_roi >= 100.0 else f"{k_roi :4.1f}x"
        s_str = f"{k_sav :+8.0f}" if abs(k_sav) >= 10000.0 else f"{k_sav :+8.2f}"
        return (
            f"{lbl :14s} | {float(tier['prorated_sub_usd']) :6.2f} | "
            f"{u_vis :7.2f} | {u_cal :7.2f} | {k_cal :7.2f} | "
            f"{u_str :>5s} | {k_str :>5s} | {s_str :>8s}"
        )

    @classmethod
    def _dualCostLines(
        cls, cm: Mapping[str, Any], fallback_usd: float = 0.0, places: int = 2
    ) -> List[str]:
        """Format <=80-col Verified Visible vs Calibrated Thinking cost lines."""
        uv_t = float(cm.get("uncached_visible_usd", fallback_usd) or 0.0)
        uc_t = float(cm.get("uncached_calibrated_usd", uv_t) or 0.0)
        kv_t = float(cm.get("verified_visible_usd", cm.get("kv_cached_visible_usd", uv_t)) or 0.0)
        kc_t = float(cm.get("calibrated_thinking_usd", cm.get("kv_cached_calibrated_usd", uc_t)) or 0.0)
        unc_in = float(cm.get("uncached_input_usd") or 0.0)
        kv_in = float(cm.get("kv_cached_input_usd") or 0.0)
        disc = float(cm.get("implicit_kv_discount_usd", max(0.0, unc_in - kv_in)) or 0.0)
        gt_turns = int(cm.get("gt_200k_turns") or 0)
        le_c = float(cm.get("le_200k_kv_calibrated_usd", 0.0 if gt_turns else kc_t) or 0.0)
        gt_c = float(cm.get("gt_200k_kv_calibrated_usd", kc_t - le_c if gt_turns else 0.0) or 0.0)
        p = max(2, min(4, int(places)))
        return [
            f"  Verified Visible-Token Cost: KV {kv_t :.{p}f} | Stateless {uv_t :.{p}f} USD",
            f"  Calibrated Thinking-Adjusted API Cost: KV {kc_t :.{p}f} | Unc {uc_t :.{p}f} USD",
            f"  Tier Split & KV Disc: <=200k {le_c :.{p}f} | >200k {gt_c :.{p}f} | Disc -{disc :.{p}f}",
        ]

    @classmethod
    def renderCostRoi(cls, report: Mapping[str, Any]) -> Tuple[List[str], List[str]]:
        """Render <=80-col Cumulative API Cost Matrix and Tier ROI tables."""
        tot = report["totals"]
        cm = report.get("cost_models") or CostCalibrator.emptySummary()
        span = max(1.0 / 24.0, float(report["bounds"]["span_days"]))
        pace = cls.BILLING_MONTH_DAYS / span
        fb_u = float(tot.get("total_api_usd", 0.0) or 0.0)
        unc_in, kv_in = float(cm.get("uncached_input_usd", 0.0)), float(cm.get("kv_cached_input_usd", 0.0))
        vo_u, co_u = float(cm.get("visible_output_usd", 0.0)), float(cm.get("calibrated_output_usd", 0.0))
        uv_t = float(cm.get("uncached_visible_usd", fb_u))
        uc_t = float(cm.get("uncached_calibrated_usd", uv_t))
        kv_t = float(cm.get("kv_cached_visible_usd", uv_t))
        kc_t = float(cm.get("kv_cached_calibrated_usd", uc_t))
        cost_lines = [
            "",
            *cls._dualCostLines(cm, fallback_usd=fb_u, places=2),
            "",
            "Cumulative API Cost Matrix (<=200k 1x vs >200k 2x Tiered Pricing):",
            "Mode                |  In USD | VisOut | CalOut | Vis Tot | Cal Tot | 30d Cal",
            "--------------------+---------+--------+--------+---------+---------+--------",
            f"{'Stateless Uncached' :19s} | {unc_in :7.2f} | {vo_u :6.2f} | {co_u :6.2f} | {uv_t :7.2f} | {uc_t :7.2f} | {uc_t * pace :7.2f}",
            f"{'OpenClaw KV-Cached' :19s} | {kv_in :7.2f} | {vo_u :6.2f} | {co_u :6.2f} | {kv_t :7.2f} | {kc_t :7.2f} | {kc_t * pace :7.2f}",
        ]
        roi_lines = [
            "",
            "Subscription Tier ROI (AI Pro 20 vs AI Ultra 99 / 199 USD Monthly):",
            "Plan (USD/Mo)  | Prorat |  UncVis |  UncCal |   KVCal | UnROI | KVROI |   KV Sav",
            "---------------+--------+---------+---------+---------+-------+-------+---------",
            *(cls._formatRoiRow(t) for t in (report.get("subscription_roi") or ())),
        ]
        return cost_lines, roi_lines

    @classmethod
    def renderByChat(cls, report: Mapping[str, Any]) -> List[str]:
        """Render <=80-col ranked per-chat AI Studio cost rollup table."""
        rows = list(report.get("chat_rollups") or ())
        top_lim = int(report.get("top_chats_limit") or len(rows) or 20)
        total_chats = int(report.get("matched_chat_count") or len(rows))
        lines: List[str] = [
            "",
            f"Ranked Per-Chat AI Studio Costs (showing {len(rows)} of {total_chats}, top {top_lim}):",
            "Date       | Chat ID  | Trn | PeakCtx |  Vis KV |  KV USD | Unc USD | Title",
            "-----------+----------+-----+---------+---------+---------+---------+----------",
        ]
        if not rows:
            lines.append("   (no verified chats in selected date span)")
            return lines
        for item in rows:
            ymd = str(item.get("date_ymd") or "undated")[ : 10]
            cid8 = str(item.get("chat_id") or "")[ : 8]
            trn = int(item.get("turn_count") or 0)
            peak = int(item.get("peak_input_tokens") or 0)
            kv_u = float(item.get("kv_cached_calibrated_usd") or 0.0)
            vis_u = float(item.get("kv_cached_visible_usd", kv_u) or 0.0)
            unc_u = float(item.get("uncached_calibrated_usd") or 0.0)
            lines.append(
                f"{ymd :10s} | {cid8 :8s} | {trn :3d} | {cls.fmtTok(peak) :>7s} | "
                f"{vis_u :7.2f} | {kv_u :7.2f} | {unc_u :7.2f} | "
                f"{cls._cleanTitle(item.get('title'), 9)}"
            )
        return lines

    @classmethod
    def _formatTurnRows(cls, turns: Sequence[Mapping[str, Any]]) -> List[str]:
        """Render per-turn cost table lines for _renderSingleChatCard."""
        if not turns:
            return ["   (chat has zero turns)"]
        rows: List[str] = []
        for row in turns:
            t_idx = int(row.get("turn_index") or 0)
            gear = str(row.get("gear") or "NONE")[ : 4]
            cum_in = int(row.get("cumulative_input_tokens") or 0)
            tier = ">200k" if str(row.get("tier_slug") or "") == ">200k" else "<=200"
            vis_r = int(row.get("response_tokens") or 0)
            cal_th = int(row.get("calibrated_thinking_tokens") or 0)
            out_lbl = f"{cls.fmtTok(vis_r)}+{cls.fmtTok(cal_th)}"
            kv_u = float(row.get("kv_cached_calibrated_usd") or 0.0)
            unc_u = float(row.get("uncached_calibrated_usd") or 0.0)
            rows.append(
                f"{t_idx :3d} | {gear :4s} | {cls.fmtTok(cum_in) :>7s} | "
                f"{tier :5s} | {out_lbl :>10s} | {kv_u :9.4f} | {unc_u :9.4f}"
            )
        return rows

    @classmethod
    def _renderSingleChatCard(cls, detail: Mapping[str, Any]) -> List[str]:
        """Render <=80-col Turn 1..N cost table and monthly plan shares."""
        cid = str(detail.get("chat_id") or "")
        acct = str(detail.get("account") or "")
        prov = str(detail.get("provider") or "gemini")
        f_ymd = str(detail.get("first_date_ymd") or "undated")
        l_ymd = str(detail.get("last_date_ymd") or f_ymd)
        span_lbl = f_ymd if f_ymd == l_ymd else f"{f_ymd}..{l_ymd}"
        cm = detail.get("cost_summary") or CostCalibrator.emptySummary()
        turns = list(detail.get("turns") or ())
        peak = int(cm.get("peak_input_tokens") or 0)
        kv_tot = float(cm.get("kv_cached_calibrated_usd") or 0.0)
        unc_tot = float(cm.get("uncached_calibrated_usd") or 0.0)
        tot_out = (
            f"{cls.fmtTok(int(cm.get('response_tokens') or 0))}+"
            f"{cls.fmtTok(int(cm.get('calibrated_thinking_tokens') or 0))}"
        )
        gt_cnt = int(cm.get("gt_200k_turns") or 0)
        tier_tot = f"{gt_cnt}x2x" if gt_cnt > 0 else "1x"
        shares = list(detail.get("subscription_shares") or CostCalibrator.chatSubShares(cm))
        by_t = {int(round(float(s["tier_monthly_usd"]))): s for s in shares}
        p20, p100, p200 = by_t.get(20, {}), by_t.get(100, {}), by_t.get(200, {})
        return [
            f"=== Single-Chat AI Studio Cost: {cid[ : 24]} ({prov}) ===",
            f"  Title : {cls._cleanTitle(detail.get('title'), 68)}",
            f"  Scope : {acct[ : 24]} | {span_lbl} | {len(turns)} turns | Peak {cls.fmtTok(peak)}",
            *cls._dualCostLines(cm, places=4),
            "",
            "Trn | Gear |  Cum In | Tier  | Out+CalThk |    KV USD |   Unc USD",
            "----+------+---------+-------+------------+-----------+----------",
            *cls._formatTurnRows(turns),
            "----+------+---------+-------+------------+-----------+----------",
            (
                f"TOT |  ALL | {cls.fmtTok(int(cm.get('cumulative_input_tokens') or 0)) :>7s} | "
                f"{tier_tot :5s} | {tot_out :>10s} | {kv_tot :9.4f} | {unc_tot :9.4f}"
            ),
            "",
            "Monthly Subscription Share (20 AI Pro / 100 & 200 AI Ultra USD):",
            (
                f"  KV-Cached ({kv_tot :.2f} USD): "
                f"Pro20 {float(p20.get('kv_pct_of_monthly') or 0.0) :.1f}% | "
                f"Ult100 {float(p100.get('kv_pct_of_monthly') or 0.0) :.1f}% | "
                f"Ult200 {float(p200.get('kv_pct_of_monthly') or 0.0) :.1f}%"
            ),
            (
                f"  Stateless ({unc_tot :.2f} USD): "
                f"Pro20 {float(p20.get('uncached_pct_of_monthly') or 0.0) :.1f}% | "
                f"Ult100 {float(p100.get('uncached_pct_of_monthly') or 0.0) :.1f}% | "
                f"Ult200 {float(p200.get('uncached_pct_of_monthly') or 0.0) :.1f}%"
            ),
        ]

    @classmethod
    def renderChatTurns(
        cls, report: Mapping[str, Any], verbose: bool = False
    ) -> str:
        """Render <=80-col single- or multi-chat turn-by-turn cost report."""
        details = list(report.get("selected_chats") or ())
        if not details and isinstance(report.get("chat_id"), str):
            details = [report]
        lines: List[str] = []
        for idx, item in enumerate(details):
            if idx > 0:
                lines.extend(["", "-" * 79, ""])
            lines.extend(cls._renderSingleChatCard(item))
        if len(details) > 1 and isinstance(report.get("cost_models"), Mapping):
            cm = report["cost_models"]
            lines.extend([
                "",
                (
                    f"Combined ({len(details)} chats, {int(cm.get('turn_count') or 0)} turns): "
                    f"KV {float(cm.get('kv_cached_calibrated_usd') or 0.0) :.2f} USD | "
                    f"Stateless {float(cm.get('uncached_calibrated_usd') or 0.0) :.2f} USD"
                ),
            ])
        if verbose:
            lines.extend(CostCalibrator.columnLegend())
        return cls._sanitizeLines(lines)

    @classmethod
    def _renderGearSection(cls, report: Mapping[str, Any]) -> List[str]:
        """Render <=80-column Gear Breakdown rows for aggregate reports."""
        lines: List[str] = [
            "",
            "Gear Breakdown:",
            "Gear  | Turns |  Cum In |   Vis T |   Cal T |    Resp | Unc Cal |  KV Cal",
            "------+-------+---------+---------+---------+---------+---------+--------",
        ]
        for gear in report.get("gear_breakdown") or ():
            g_lbl = str(gear["gear"])
            if g_lbl == "XHIGH" and int(gear.get("turn_count") or 0) == 0:
                continue
            cum_g = gear.get("cumulative_input_tokens", gear["input_tokens"])
            cal_g = gear.get("calibrated_thinking_tokens", gear["thinking_tokens"])
            unc_g = float(gear.get("uncached_calibrated_usd", gear["total_api_usd"]))
            kv_g = float(gear.get("kv_cached_calibrated_usd", gear["total_api_usd"]))
            lines.append(
                f"{g_lbl :5s} | {int(gear['turn_count']) :5d} | "
                f"{cls.fmtTok(cum_g) :>7s} | {cls.fmtTok(gear['thinking_tokens']) :>7s} | "
                f"{cls.fmtTok(cal_g) :>7s} | {cls.fmtTok(gear['response_tokens']) :>7s} | "
                f"{unc_g :7.2f} | {kv_g :7.2f}"
            )
        return lines

    @classmethod
    def _renderCapacity(cls, gp: Mapping[str, Any]) -> List[str]:
        """Render <=80-col remaining Neon MED/HIGH and Carbon HIGH batch table."""
        lines: List[str] = [
            "Remaining Batch Capacity (Weekly Usable vs 5h 80%-Cap Headroom):",
            "Worker Tier    | Wk %/b | 5h %/b | Rem Wk | Rem 5h | Basis",
            "---------------+--------+--------+--------+--------+---------",
        ]
        for cap in gp.get("capacity") or ():
            rw = cap.get("remaining_weekly_batches")
            rf = cap.get("remaining_five_hour_batches")
            rw_s = str(int(rw)) if rw is not None else "n/a"
            rf_s = str(int(rf)) if rf is not None else "n/a"
            lines.append(
                f"{str(cap.get('label') or '')[:14]:14s} | "
                f"{float(cap.get('weekly_pct_per_batch') or 0.0):6.2f} | "
                f"{float(cap.get('five_hour_pct_per_batch') or 0.0):6.2f} | "
                f"{rw_s:>6s} | {rf_s:>6s} | {str(cap.get('basis') or '')[:9]:9s}"
            )
        return lines

    @classmethod
    def renderGlidepath(cls, report: Mapping[str, Any]) -> List[str]:
        """Render <=80-col 7-day 90%-cap weekly glidepath and batch capacity."""
        gp = report.get("weekly_glidepath")
        if not isinstance(gp, Mapping):
            return []
        win = gp.get("window") or {}
        cap_pct = float(gp.get("cap_pct") or 90.0)
        day_bgt = float(gp.get("daily_budget_display_pct") or 12.86)
        anchor = str(win.get("anchor_label") or "Tue 22:32")
        act_wk, act_fh = gp.get("actual_weekly_pct"), gp.get("actual_five_hour_pct")
        tgt_now = float(gp.get("pro_rata_target_pct") or 0.0)
        fh_s = f"{float(act_fh):.1f}%" if act_fh is not None else "n/a"
        src_s = str(gp.get("weekly_source") or "unmeasured")[-24:]
        lines: List[str] = [
            "",
            f"Weekly Quota Glidepath ({cap_pct:.0f}% Cap = {day_bgt:.2f}%/d | Reset {anchor}):",
        ]
        if act_wk is not None:
            carry = float(gp.get("carryover_pct") or 0.0)
            rem_u = float(gp.get("remaining_usable_pct") or 0.0)
            pace = float(gp.get("remaining_daily_pace_pct") or 0.0)
            lines.append(
                f"  Day {int(win.get('active_day') or 1)}/7 ({float(win.get('elapsed_hours') or 0.0):.1f}h) | "
                f"Act {float(act_wk):.1f}% vs Tgt {tgt_now:.1f}% | Carry {carry:+.1f}%"
            )
            lines.append(f"  Usable Rem: {rem_u:.1f}% ({pace:.2f}%/d) | 5h: {fh_s} | Src: {src_s}")
        else:
            lines.append(
                f"  Day {int(win.get('active_day') or 1)}/7 ({float(win.get('elapsed_hours') or 0.0):.1f}h) | "
                f"Tgt {tgt_now:.1f}% | Act n/a (--weekly-pct)"
            )
            lines.append(f"  5h Usage  : {fh_s} | Src: unmeasured")
        lines.extend([
            "Day | Date       | Status | Target % | Actual % | Carryover",
            "----+------------+--------+----------+----------+----------",
        ])
        for row in gp.get("schedule") or ():
            a_val, c_val = row.get("actual_raw_pct"), row.get("carryover_pct")
            a_txt = f"{float(a_val):7.2f}%" if a_val is not None else "     n/a"
            c_txt = f"{float(c_val):+8.2f}%" if c_val is not None else "      n/a"
            lines.append(
                f"D{int(row.get('day') or 0)}  | {str(row.get('date_ymd') or '')[:10]:10s} | "
                f"{str(row.get('status') or '')[:6]:6s} | {float(row.get('target_raw_pct') or 0.0):7.2f}% | "
                f"{a_txt:>8s} | {c_txt:>9s}"
            )
        lines.extend(cls._renderCapacity(gp))
        return lines

    @classmethod
    def formatReport(
        cls, report: Mapping[str, Any], verbose: bool = False
    ) -> str:
        """Render strictly <=80-column, zero-backtick quota and cost report."""
        if report.get("mode") == "single_chat" or report.get("selected_chats"):
            return cls.renderChatTurns(report, verbose=verbose)
        bnd, tot = report["bounds"], report["totals"]
        cm = report.get("cost_models") or CostCalibrator.emptySummary()
        cal = report.get("calibration") or {"tok_per_sec": 75.0, "sample_count": 0}
        accts = ", ".join(report.get("accounts") or ()) or "(none)"
        accts = (accts[ : 27] + "...") if len(accts) > 30 else accts
        prov_f = str(report.get("provider") or "all")
        mod_f = str(report.get("model_filter") or "")
        prov_sfx = f" | prov={prov_f}" if prov_f != "all" else ""
        mod_sfx = f" | mod={mod_f}" if mod_f else ""
        cost_lines, roi_lines = cls.renderCostRoi(report)
        lines: List[str] = [
            f"=== QS Gemini Quota & ROI ({bnd['start_ymd']} .. {bnd['end_ymd']} | {bnd['span_days'] :.1f}d) ===",
            f"  Accounts  : {accts} ({report['matched_chat_count']} chats | {tot['turn_count']} turns{prov_sfx}{mod_sfx})",
            f"  Unverified: {report['unverified_turn_count']} turns ({cls.fmtTok(report['unverified_tokens'])} tok skipped, epoch<=0)",
            (
                f"  Delta Tok : {cls.fmtTok(tot['total_tokens'])} tot "
                f"(P:{cls.fmtTok(tot['prompt_tokens'])} A:{cls.fmtTok(tot['attachment_tokens'])} "
                f"VisT:{cls.fmtTok(tot['thinking_tokens'])} R:{cls.fmtTok(tot['response_tokens'])})"
            ),
            (
                f"  Cumul In  : {cls.fmtTok(cm.get('cumulative_input_tokens', tot['input_tokens']))} tok "
                f"(<=200k {cls.fmtTok(cm.get('le_200k_input_tokens', 0))}/{cm.get('le_200k_turns', 0)}t | "
                f">200k 2x {cls.fmtTok(cm.get('gt_200k_input_tokens', 0))}/{cm.get('gt_200k_turns', 0)}t)"
            ),
            (
                f"  Thinking  : Vis {cls.fmtTok(cm.get('visible_thinking_tokens', tot['thinking_tokens']))} -> "
                f"Cal {cls.fmtTok(cm.get('calibrated_thinking_tokens', tot['thinking_tokens']))} "
                f"(+{cls.fmtTok(cm.get('hidden_thinking_delta_tokens', 0))} hid | "
                f"{float(cal['tok_per_sec']) :.1f} tok/s, {int(cal['sample_count'])} smp)"
            ),
            (
                f"  KV Cache  : {int(cm.get('kv_cache_hits', 0))} hits | "
                f"Hold {float(cm.get('kv_storage_usd', 0.0)) :.2f} USD (75% prefix disc + 4.50/1M-hr)"
            ),
            *cost_lines,
            *cls.renderProviders(report),
        ]
        if bool(report.get("by_model")):
            lines.extend(cls.renderByModel(report))
        if bool(report.get("by_chat")):
            lines.extend(cls.renderByChat(report))
        elif not bool(report.get("by_model")):
            lines.extend(cls._renderGearSection(report))
            lines.extend(cls.renderWindows(report))
        lines.extend(cls.renderGlidepath(report))
        lines.extend(roi_lines)
        if verbose:
            lines.extend(CostCalibrator.columnLegend())
        return cls._sanitizeLines(lines)


def _bindQuotaFmtAliases() -> None:
    """Bind legacy snake_case method descriptors onto QuotaFormatter."""
    for alias, target in (
        ("fmt_tok", "fmtTok"),
        ("render_provider_breakdown", "renderProviders"),
        ("render_by_model", "renderByModel"),
        ("render_windows_and_daily", "renderWindows"),
        ("render_cost_and_roi_tables", "renderCostRoi"),
        ("render_by_chat", "renderByChat"),
        ("render_chat_turns", "renderChatTurns"),
        ("render_weekly_glidepath", "renderGlidepath"),
        ("format_report", "formatReport"),
    ):
        setattr(QuotaFormatter, alias, QuotaFormatter.__dict__[target])


_bindQuotaFmtAliases()
