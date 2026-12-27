"""Cumulative multi-turn Gemini API cost, KV-cache, and thinking calibrator."""

import statistics
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from mxy import qs  # ProviderSpec
from mxy.qs.takeout.gemini import model  # ThinkingTokenCalibrator

PlanSpecInput = Union[float, int, Tuple[str, float]]

PlanSpecInput = Union[float, int, Tuple[str, float]]


class CostCalibrator:
    """Calibrates hidden reasoning tokens and models uncached vs KV API USD."""

    MAX_CONTEXT_TOKENS: int = 1_048_576
    TIER_THRESHOLD_TOKENS: int = 200_000
    LONG_CONTEXT_MULTIPLIER: float = 2.0
    BILLING_MONTH_DAYS: float = 30.0

    DEFAULT_INPUT_USD_PER_MTOK: float = 2.00
    DEFAULT_OUTPUT_USD_PER_MTOK: float = 12.00
    KV_CACHE_READ_FACTOR: float = 0.25
    DEFAULT_KV_STORAGE_USD_PER_MTOK_HR: float = 4.50

    DEFAULT_STREAM_TOK_PER_SEC: float = 75.0
    MIN_STREAM_TOK_PER_SEC: float = 35.0
    MAX_STREAM_TOK_PER_SEC: float = 220.0
    MIN_SAMPLE_STREAM_MS: int = 500
    MIN_SAMPLE_RESPONSE_TOKENS: int = 40
    PREFILL_TOK_PER_SEC: float = 40_000.0
    BASE_NETWORK_OVERHEAD_SEC: float = 0.75
    MIN_TTFT_THOUGHT_SEC: float = 0.25

    GEAR_HIDDEN_PRIOR_RATIO: Dict[str, float] = {
        "XHIGH": 2.00,
        "HIGH": 1.25,
        "MED": 0.60,
        "LOW": 0.20,
        "NONE": 0.0,
    }
    MODEL_RATE_CARDS: Dict[str, Dict[str, Any]] = {
        "gemini-4-carbon": {
            "input_usd_per_mtok": 4.00,
            "output_usd_per_mtok": 20.00,
            "cached_input_usd_per_mtok": 0.20,
            "cache_min_tokens": 0,
            "default_tok_per_sec": 75.0,
            "is_local": False,
        },
        "gemini-4-neon": {
            "input_usd_per_mtok": 3.00,
            "output_usd_per_mtok": 15.00,
            "cached_input_usd_per_mtok": 0.15,
            "cache_min_tokens": 4096,
            "default_tok_per_sec": 110.0,
            "is_local": False,
        },
        "gemini-4-argon": {
            "input_usd_per_mtok": 1.25,
            "output_usd_per_mtok": 5.00,
            "cached_input_usd_per_mtok": 0.0625,
            "cache_min_tokens": 0,
            "default_tok_per_sec": 140.0,
            "is_local": False,
        },
        "gemini-4-hydrogen": {
            "input_usd_per_mtok": 0.30,
            "output_usd_per_mtok": 1.20,
            "cached_input_usd_per_mtok": 0.015,
            "cache_min_tokens": 0,
            "default_tok_per_sec": 180.0,
            "is_local": False,
        },
        "gemini-4-hydrogen-thinking": {
            "input_usd_per_mtok": 0.30,
            "output_usd_per_mtok": 2.50,
            "cached_input_usd_per_mtok": 0.015,
            "cache_min_tokens": 0,
            "default_tok_per_sec": 180.0,
            "is_local": False,
        },
        "llama-4-scout-109b": {
            "input_usd_per_mtok": 0.0,
            "output_usd_per_mtok": 0.0,
            "cached_input_usd_per_mtok": 0.0,
            "cache_min_tokens": 0,
            "default_tok_per_sec": 65.0,
            "is_local": True,
        },
        "qwen-coder-32b": {
            "input_usd_per_mtok": 0.0,
            "output_usd_per_mtok": 0.0,
            "cached_input_usd_per_mtok": 0.0,
            "cache_min_tokens": 0,
            "default_tok_per_sec": 95.0,
            "is_local": True,
        },
        "gemma-3-27b": {
            "input_usd_per_mtok": 0.0,
            "output_usd_per_mtok": 0.0,
            "cached_input_usd_per_mtok": 0.0,
            "cache_min_tokens": 0,
            "default_tok_per_sec": 105.0,
            "is_local": True,
        },
        "gemini-unverified": {
            "input_usd_per_mtok": DEFAULT_INPUT_USD_PER_MTOK,
            "output_usd_per_mtok": DEFAULT_OUTPUT_USD_PER_MTOK,
            "cached_input_usd_per_mtok": round(
                DEFAULT_INPUT_USD_PER_MTOK * KV_CACHE_READ_FACTOR, 6
            ),
            "cache_min_tokens": 0,
            "default_tok_per_sec": DEFAULT_STREAM_TOK_PER_SEC,
            "is_local": False,
        },
    }
    KNOWN_PLAN_LABELS: Dict[int, str] = {
        20: "AI Pro",
        99: "AI Ultra 99",
        100: "AI Ultra 100",
        199: "AI Ultra 199",
        200: "AI Ultra 200",
    }
    DEFAULT_SUBSCRIPTION_PLANS: Tuple[Tuple[str, float], ...] = (
        ("AI Pro", 20.0),
        ("AI Ultra 99", 99.0),
        ("AI Ultra 199", 199.0),
    )
    CHAT_SUB_PLANS: Tuple[Tuple[str, float], ...] = (
        ("AI Pro", 20.0),
        ("AI Ultra 100", 100.0),
        ("AI Ultra 200", 200.0),
    )

    def __init__(
        self,
        input_usd_per_mtok: float = DEFAULT_INPUT_USD_PER_MTOK,
        output_usd_per_mtok: float = DEFAULT_OUTPUT_USD_PER_MTOK,
        kv_storage_usd_per_mtok_hr: float = DEFAULT_KV_STORAGE_USD_PER_MTOK_HR,
        default_tok_per_sec: float = DEFAULT_STREAM_TOK_PER_SEC,
    ) -> None:
        """Bind base <=200k API token rates, KV hold rate, and stream speed."""
        self.input_usd_per_mtok: float = float(input_usd_per_mtok)
        self.output_usd_per_mtok: float = float(output_usd_per_mtok)
        self.kv_storage_usd_per_mtok_hr: float = float(
            kv_storage_usd_per_mtok_hr
        )
        self.default_tok_per_sec: float = self._clampRate(
            float(default_tok_per_sec)
        )

    @classmethod
    def rateCardFor(cls, model_slug: Optional[str] = None) -> Dict[str, Any]:
        """Return normalized pricing and decode-speed card for model_slug."""
        slug = qs.ProviderSpec.normModelSlug(model_slug)
        card = cls.MODEL_RATE_CARDS.get(slug) or cls.MODEL_RATE_CARDS[
            qs.ProviderSpec.MODEL_UNVERIFIED
        ]
        return {"model_slug": slug, **card}

    @classmethod
    def _clampRate(cls, raw_rate: float) -> float:
        """Clamp decode token rate within realistic streaming bounds."""
        return max(
            cls.MIN_STREAM_TOK_PER_SEC,
            min(cls.MAX_STREAM_TOK_PER_SEC, float(raw_rate)),
        )

    @classmethod
    def calibrateRate(
        cls,
        turns: Sequence[Any],
        default_rate: float = DEFAULT_STREAM_TOK_PER_SEC,
    ) -> Dict[str, Any]:
        """Estimate median output decode tok/sec from streamMs samples."""
        samples: List[float] = []
        for turn in turns:
            s_ms = turn.streamMs
            r_tok = int(turn.response_tokens or 0)
            if (
                s_ms is None
                or s_ms < cls.MIN_SAMPLE_STREAM_MS
                or r_tok < cls.MIN_SAMPLE_RESPONSE_TOKENS
            ):
                continue
            rate = r_tok / (float(s_ms) / 1000.0)
            if 10.0 <= rate <= 300.0:
                samples.append(rate)
        if samples:
            eff_rate = cls._clampRate(float(statistics.median(samples)))
            source = "stopwatch_median"
        else:
            eff_rate = cls._clampRate(float(default_rate))
            source = "default_prior"
        return {
            "tok_per_sec": round(eff_rate, 2),
            "sample_count": len(samples),
            "source": source,
        }

    @classmethod
    def estimateThinking(
        cls,
        turn: Any,
        gear: str,
        cumulative_input_tokens: int,
        tok_per_sec: float = DEFAULT_STREAM_TOK_PER_SEC,
        model_slug: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Calibrate hidden reasoning tokens from stopwatch, model, trace, or gear."""
        eff_rate = cls._clampRate(tok_per_sec)
        return model.ThinkingTokenCalibrator.calibrateTurn(
            turn=turn,
            gear=gear,
            cumulative_input_tokens=cumulative_input_tokens,
            tok_per_sec=eff_rate,
            model_slug=model_slug,
        )

    @classmethod
    def _priceKvInput(
        cls, eff_pre: int, eff_delta: int, in_rate: float,
        uncached_in_usd: float, gap_sec: Optional[float], kv_hold_rate: float,
        cached_in_rate: Optional[float] = None, cache_min_tokens: int = 0,
    ) -> Tuple[bool, float, float]:
        """Compute optimal KV-cached input USD with break-even eviction."""
        if eff_pre <= 0 or eff_pre < max(0, int(cache_min_tokens)):
            return False, uncached_in_usd, 0.0
        eff_cached_rate = (
            float(cached_in_rate)
            if cached_in_rate is not None
            else (in_rate * cls.KV_CACHE_READ_FACTOR)
        )
        read_usd = (eff_pre / 1_000_000.0) * eff_cached_rate + (
            eff_delta / 1_000_000.0
        ) * in_rate
        hold_hr = (
            max(0.0, float(gap_sec) / 3600.0)
            if (gap_sec is not None and float(gap_sec) > 0.0) else 0.0
        )
        storage_usd = (eff_pre / 1_000_000.0) * float(kv_hold_rate) * hold_hr
        if read_usd + storage_usd <= uncached_in_usd + 1e-12:
            return True, read_usd + storage_usd, storage_usd
        return False, uncached_in_usd, 0.0

    @classmethod
    def priceTurn(
        cls, delta_input_tokens: int, cached_prefix_tokens: int,
        visible_output_tokens: int, calibrated_output_tokens: int,
        gap_sec: Optional[float] = None,
        input_usd_per_mtok: float = DEFAULT_INPUT_USD_PER_MTOK,
        output_usd_per_mtok: float = DEFAULT_OUTPUT_USD_PER_MTOK,
        kv_storage_usd_per_mtok_hr: float = DEFAULT_KV_STORAGE_USD_PER_MTOK_HR,
        model_slug: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Compute <=200k vs >200k uncached and optimal KV-cached turn USD."""
        eff_delta = min(cls.MAX_CONTEXT_TOKENS, max(0, int(delta_input_tokens)))
        cum_in = min(cls.MAX_CONTEXT_TOKENS, max(0, int(cached_prefix_tokens)) + eff_delta)
        eff_pre = max(0, cum_in - eff_delta)
        gt_200k = cum_in > cls.TIER_THRESHOLD_TOKENS
        mult = cls.LONG_CONTEXT_MULTIPLIER if gt_200k else 1.0
        card = cls.rateCardFor(model_slug) if model_slug else None
        is_local = bool(card["is_local"]) if card else False
        base_in = float(card["input_usd_per_mtok"]) if card else float(input_usd_per_mtok)
        base_out = float(card["output_usd_per_mtok"]) if card else float(output_usd_per_mtok)
        base_cached = float(card["cached_input_usd_per_mtok"]) if card else (base_in * cls.KV_CACHE_READ_FACTOR)
        cache_min = int(card["cache_min_tokens"]) if card else 0
        hold_rate = 0.0 if is_local else float(kv_storage_usd_per_mtok_hr)
        in_rate, out_rate = base_in * mult, base_out * mult
        uncached_in_usd = (cum_in / 1_000_000.0) * in_rate
        kv_hit, kv_in_usd, kv_storage_usd = cls._priceKvInput(
            eff_pre, eff_delta, in_rate, uncached_in_usd, gap_sec, hold_rate,
            cached_in_rate=base_cached * mult, cache_min_tokens=cache_min,
        )
        vis_out = max(0, int(visible_output_tokens))
        cal_out = max(vis_out, int(calibrated_output_tokens))
        vis_out_usd, cal_out_usd = (vis_out / 1_000_000.0) * out_rate, (cal_out / 1_000_000.0) * out_rate
        tier_splits = model.ThinkingTokenCalibrator.splitTierCosts(
            gt_200k=gt_200k,
            uncached_input_usd=uncached_in_usd,
            kv_cached_input_usd=kv_in_usd,
            visible_output_usd=vis_out_usd,
            calibrated_output_usd=cal_out_usd,
        )
        return {
            "model_slug": card["model_slug"] if card else qs.ProviderSpec.MODEL_UNVERIFIED,
            "is_local_farm": is_local, "cumulative_input_tokens": cum_in,
            "cached_prefix_tokens": eff_pre, "delta_input_tokens": eff_delta,
            "tier_slug": ">200k" if gt_200k else "<=200k", "tier_multiplier": mult,
            "le_200k_input_tokens": 0 if gt_200k else cum_in,
            "gt_200k_input_tokens": cum_in if gt_200k else 0, "kv_cache_hit": kv_hit,
            "kv_storage_usd": round(kv_storage_usd, 6),
            "uncached_input_usd": round(uncached_in_usd, 6),
            "kv_cached_input_usd": round(kv_in_usd, 6),
            "visible_output_usd": round(vis_out_usd, 6),
            "calibrated_output_usd": round(cal_out_usd, 6),
            "uncached_visible_usd": round(uncached_in_usd + vis_out_usd, 6),
            "uncached_calibrated_usd": round(uncached_in_usd + cal_out_usd, 6),
            "kv_cached_visible_usd": round(kv_in_usd + vis_out_usd, 6),
            "kv_cached_calibrated_usd": round(kv_in_usd + cal_out_usd, 6),
            **tier_splits,
        }

    def enrichTurns(
        self, chat: Any, base_rows: Sequence[Mapping[str, Any]],
        tok_per_sec: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """Replay Turn 1..N history to attach cumulative tokens and costs."""
        if len(base_rows) != len(chat.turns):
            raise ValueError("base_rows length must match chat.turns length.")
        running_prefix = 0
        prev_ep: Optional[float] = None
        enriched: List[Dict[str, Any]] = []
        unv_slug = qs.ProviderSpec.MODEL_UNVERIFIED
        for turn, base in zip(chat.turns, base_rows):
            raw_slug = base.get("model_slug") or getattr(turn, "model_slug", None)
            slug = qs.ProviderSpec.normModelSlug(raw_slug)
            has_model = bool(raw_slug and slug != unv_slug)
            card = self.rateCardFor(slug)
            eff_rate = self._clampRate(
                tok_per_sec if tok_per_sec is not None else (
                    float(card["default_tok_per_sec"]) if has_model else self.default_tok_per_sec
                )
            )
            delta_in = max(0, int(base.get("prompt_tokens") or 0)) + max(0, int(base.get("attachment_tokens") or 0))
            r_tok = max(0, int(base.get("response_tokens") or 0))
            cum_probe = min(self.MAX_CONTEXT_TOKENS, running_prefix + delta_in)
            ep = float(base.get("timestamp_epoch") or 0.0)
            gap_sec = (ep - prev_ep) if (ep > 0.0 and prev_ep is not None and ep >= prev_ep) else None
            think_meta = self.estimateThinking(
                turn, str(base.get("gear") or "NONE"), cum_probe,
                tok_per_sec=eff_rate, model_slug=(slug if has_model else None),
            )
            vis_out = think_meta["visible_thinking_tokens"] + r_tok
            cal_out = think_meta["calibrated_thinking_tokens"] + r_tok
            priced = self.priceTurn(
                delta_input_tokens=delta_in, cached_prefix_tokens=running_prefix,
                visible_output_tokens=vis_out, calibrated_output_tokens=cal_out,
                gap_sec=gap_sec, input_usd_per_mtok=self.input_usd_per_mtok,
                output_usd_per_mtok=self.output_usd_per_mtok,
                kv_storage_usd_per_mtok_hr=self.kv_storage_usd_per_mtok_hr,
                model_slug=slug if has_model else None,
            )
            cum_in = int(priced["cumulative_input_tokens"])
            enriched.append({
                **dict(base), "model_slug": slug, "tok_per_sec": round(eff_rate, 2),
                "history_prefix_tokens": int(priced["cached_prefix_tokens"]),
                "inter_turn_gap_sec": round(gap_sec, 1) if gap_sec is not None else None,
                **think_meta, "visible_output_tokens": vis_out, "calibrated_output_tokens": cal_out,
                "cumulative_total_tokens": cum_in + vis_out,
                "calibrated_cumulative_tokens": cum_in + cal_out, **priced,
            })
            running_prefix = min(self.MAX_CONTEXT_TOKENS, running_prefix + delta_in + r_tok)
            if ep > 0.0:
                prev_ep = ep
        return enriched

    @classmethod
    def emptySummary(cls) -> Dict[str, Any]:
        """Construct zeroed cumulative token, tier-split, and API USD dict."""
        return {
            "turn_count": 0, "le_200k_turns": 0, "gt_200k_turns": 0,
            "kv_cache_hits": 0, "peak_input_tokens": 0, "delta_input_tokens": 0,
            "cached_prefix_tokens": 0, "cumulative_input_tokens": 0,
            "le_200k_input_tokens": 0, "gt_200k_input_tokens": 0,
            "visible_thinking_tokens": 0, "summary_floor_tokens": 0,
            "calibrated_thinking_tokens": 0, "hidden_thinking_delta_tokens": 0,
            "response_tokens": 0, "visible_output_tokens": 0,
            "calibrated_output_tokens": 0, "cumulative_total_tokens": 0,
            "calibrated_cumulative_tokens": 0, "uncached_input_usd": 0.0,
            "kv_cached_input_usd": 0.0, "implicit_kv_discount_usd": 0.0,
            "kv_storage_usd": 0.0, "visible_output_usd": 0.0,
            "calibrated_output_usd": 0.0, "thinking_tax_usd": 0.0,
            "uncached_visible_usd": 0.0, "uncached_calibrated_usd": 0.0,
            "kv_cached_visible_usd": 0.0, "kv_cached_calibrated_usd": 0.0,
            "verified_visible_usd": 0.0, "calibrated_thinking_usd": 0.0,
            "stateless_visible_usd": 0.0, "stateless_calibrated_usd": 0.0,
            "le_200k_kv_visible_usd": 0.0, "gt_200k_kv_visible_usd": 0.0,
            "le_200k_kv_calibrated_usd": 0.0, "gt_200k_kv_calibrated_usd": 0.0,
            "le_200k_uncached_visible_usd": 0.0, "gt_200k_uncached_visible_usd": 0.0,
            "le_200k_uncached_calibrated_usd": 0.0, "gt_200k_uncached_calibrated_usd": 0.0,
        }

    @classmethod
    def addCostRow(cls, summary: Dict[str, Any], row: Mapping[str, Any]) -> None:
        """Add one enriched turn row into a mutable cumulative cost summary."""
        gt_200k = str(row.get("tier_slug") or "") == ">200k"
        cum_in = int(row.get("cumulative_input_tokens") or 0)
        summary["turn_count"] += 1
        summary["gt_200k_turns"] += 1 if gt_200k else 0
        summary["le_200k_turns"] += 0 if gt_200k else 1
        summary["kv_cache_hits"] += 1 if bool(row.get("kv_cache_hit")) else 0
        summary["peak_input_tokens"] = max(int(summary.get("peak_input_tokens") or 0), cum_in)
        for int_key in (
            "delta_input_tokens", "cached_prefix_tokens", "cumulative_input_tokens",
            "le_200k_input_tokens", "gt_200k_input_tokens", "visible_thinking_tokens",
            "summary_floor_tokens", "calibrated_thinking_tokens", "hidden_thinking_delta_tokens",
            "response_tokens", "visible_output_tokens", "calibrated_output_tokens",
            "cumulative_total_tokens", "calibrated_cumulative_tokens",
        ):
            summary[int_key] = int(summary.get(int_key) or 0) + int(row.get(int_key) or 0)
        uv_val = float(row.get("uncached_visible_usd") or 0.0)
        uc_val = float(row.get("uncached_calibrated_usd") or uv_val)
        kv_val = float(row.get("kv_cached_visible_usd") or uv_val)
        kc_val = float(row.get("kv_cached_calibrated_usd") or uc_val)
        disc_val = float(
            row["implicit_kv_discount_usd"]
            if "implicit_kv_discount_usd" in row
            else max(0.0, float(row.get("uncached_input_usd") or 0.0) - float(row.get("kv_cached_input_usd") or 0.0))
        )
        tax_val = float(
            row["thinking_tax_usd"]
            if "thinking_tax_usd" in row
            else max(0.0, float(row.get("calibrated_output_usd") or 0.0) - float(row.get("visible_output_usd") or 0.0))
        )
        fallbacks = {
            "implicit_kv_discount_usd": disc_val, "thinking_tax_usd": tax_val,
            "verified_visible_usd": kv_val, "calibrated_thinking_usd": kc_val,
            "stateless_visible_usd": uv_val, "stateless_calibrated_usd": uc_val,
            "le_200k_kv_visible_usd": 0.0 if gt_200k else kv_val,
            "gt_200k_kv_visible_usd": kv_val if gt_200k else 0.0,
            "le_200k_kv_calibrated_usd": 0.0 if gt_200k else kc_val,
            "gt_200k_kv_calibrated_usd": kc_val if gt_200k else 0.0,
            "le_200k_uncached_visible_usd": 0.0 if gt_200k else uv_val,
            "gt_200k_uncached_visible_usd": uv_val if gt_200k else 0.0,
            "le_200k_uncached_calibrated_usd": 0.0 if gt_200k else uc_val,
            "gt_200k_uncached_calibrated_usd": uc_val if gt_200k else 0.0,
        }
        for usd_key in (
            "uncached_input_usd", "kv_cached_input_usd", "kv_storage_usd",
            "visible_output_usd", "calibrated_output_usd", "uncached_visible_usd",
            "uncached_calibrated_usd", "kv_cached_visible_usd", "kv_cached_calibrated_usd",
            *fallbacks.keys(),
        ):
            val = row.get(usd_key)
            eff = float(val) if val is not None else float(fallbacks.get(usd_key, 0.0))
            summary[usd_key] = float(summary.get(usd_key) or 0.0) + eff

    @classmethod
    def summarizeRows(cls, rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """Aggregate enriched turn rows and round USD totals to 4 decimals."""
        out = cls.emptySummary()
        for row in rows:
            cls.addCostRow(out, row)
        for key, val in list(out.items()):
            if key.endswith("_usd"):
                out[key] = round(float(val), 4)
        return out

    @classmethod
    def normPlanSpecs(
        cls, plan_specs: Sequence[PlanSpecInput] = DEFAULT_SUBSCRIPTION_PLANS
    ) -> List[Tuple[str, float]]:
        """Normalize float tiers or (label, monthly_usd) pairs into tuples."""
        normalized: List[Tuple[str, float]] = []
        for item in plan_specs:
            if isinstance(item, tuple) and len(item) == 2:
                label, usd = str(item[0]).strip(), float(item[1])
            else:
                usd = float(item)
                rounded = int(round(usd))
                label = (
                    cls.KNOWN_PLAN_LABELS[rounded]
                    if abs(usd - rounded) < 1e-6 and rounded in cls.KNOWN_PLAN_LABELS
                    else f"Plan {usd :.0f}"
                )
            normalized.append((label, usd))
        return normalized

    @classmethod
    def planRoiMatrix(
        cls, cost_summary: Mapping[str, Any], span_days: float,
        plan_specs: Sequence[PlanSpecInput] = DEFAULT_SUBSCRIPTION_PLANS,
        fallback_total_tokens: int = 0,
    ) -> List[Dict[str, Any]]:
        """Compute pro-rated and 30-day ROI across AI Pro and AI Ultra plans."""
        eff_days = max(1.0 / 24.0, float(span_days))
        pace_mult = cls.BILLING_MONTH_DAYS / eff_days
        unc_vis = float(cost_summary.get("uncached_visible_usd") or 0.0)
        unc_cal = float(cost_summary.get("uncached_calibrated_usd") or unc_vis)
        kv_vis = float(cost_summary.get("kv_cached_visible_usd") or unc_vis)
        kv_cal = float(cost_summary.get("kv_cached_calibrated_usd") or kv_vis)
        cal_tok = int(cost_summary.get("calibrated_cumulative_tokens") or fallback_total_tokens)
        mtok = cal_tok / 1_000_000.0
        plans: List[Dict[str, Any]] = []
        for label, tier_usd in cls.normPlanSpecs(plan_specs):
            prorated = tier_usd * (eff_days / cls.BILLING_MONTH_DAYS)
            d = prorated if prorated > 0.0 else 0.0
            plans.append({
                "plan_label": label, "tier_monthly_usd": round(tier_usd, 2),
                "prorated_sub_usd": round(prorated, 4),
                "uncached_visible_usd": round(unc_vis, 4),
                "uncached_calibrated_usd": round(unc_cal, 4),
                "kv_cached_visible_usd": round(kv_vis, 4),
                "kv_cached_calibrated_usd": round(kv_cal, 4),
                "uncached_vis_roi_mult": round(unc_vis / d, 4) if d else 0.0,
                "uncached_cal_roi_mult": round(unc_cal / d, 4) if d else 0.0,
                "kv_vis_roi_mult": round(kv_vis / d, 4) if d else 0.0,
                "kv_cal_roi_mult": round(kv_cal / d, 4) if d else 0.0,
                "uncached_cal_30d_pace_usd": round(unc_cal * pace_mult, 4),
                "kv_cal_30d_pace_usd": round(kv_cal * pace_mult, 4),
                "uncached_cal_net_savings_usd": round(unc_cal - prorated, 4),
                "kv_cal_net_savings_usd": round(kv_cal - prorated, 4),
                "window_api_usd": round(unc_cal, 4),
                "window_net_savings_usd": round(unc_cal - prorated, 4),
                "monthly_api_pace_usd": round(unc_cal * pace_mult, 4),
                "monthly_net_savings_usd": round((unc_cal * pace_mult) - tier_usd, 4),
                "effective_sub_usd_per_mtok": round(prorated / mtok, 4) if mtok > 0.0 else 0.0,
                "roi_multiplier": round(unc_cal / d, 4) if d else 0.0,
            })
        return plans

    @classmethod
    def chatSubShares(
        cls, cost_summary: Mapping[str, Any],
        plan_specs: Sequence[PlanSpecInput] = CHAT_SUB_PLANS,
    ) -> List[Dict[str, Any]]:
        """Compute chat API USD percentage of 20, 100, and 200 USD plans."""
        unc_vis = float(cost_summary.get("uncached_visible_usd") or 0.0)
        unc_cal = float(cost_summary.get("uncached_calibrated_usd") or unc_vis)
        kv_vis = float(cost_summary.get("kv_cached_visible_usd") or unc_vis)
        kv_cal = float(cost_summary.get("kv_cached_calibrated_usd") or kv_vis)
        shares: List[Dict[str, Any]] = []
        for label, tier_usd in cls.normPlanSpecs(plan_specs):
            d = tier_usd if tier_usd > 0.0 else 0.0
            shares.append({
                "plan_label": label, "tier_monthly_usd": round(tier_usd, 2),
                "kv_cached_usd": round(kv_cal, 4), "uncached_usd": round(unc_cal, 4),
                "kv_pct_of_monthly": round((kv_cal / d) * 100.0, 2) if d else 0.0,
                "uncached_pct_of_monthly": round((unc_cal / d) * 100.0, 2) if d else 0.0,
                "kv_visible_pct_of_monthly": round((kv_vis / d) * 100.0, 2) if d else 0.0,
                "uncached_visible_pct_of_monthly": round((unc_vis / d) * 100.0, 2) if d else 0.0,
            })
        return shares

    @classmethod
    def columnLegend(cls) -> List[str]:
        """Return <=80-col zero-backtick glossary lines for quota reports."""
        return [
            "",
            "Column & Metric Legend (--verbose):",
            "  P / A / VisT / R  --> Delta prompt, attachment, visible think, response tok",
            "  <=200k / >200k 2x --> Turns and cumulative input tok in 1x vs 2x API tiers",
            "  Vis -> Cal (+hid) --> Visible thinking tok vs calibrated tok (+hidden delta)",
            "  In USD            --> Cumulative input USD (tiered <=200k 1x, >200k 2x)",
            "  VisOut / CalOut   --> Output USD for visible vs calibrated thinking + resp",
            "  Vis Tot / Cal Tot --> Total API USD (In USD + VisOut vs In USD + CalOut)",
            "  30d Cal           --> 30-day monthly API USD pace projected from Cal Tot",
            "  Cum In / PeakCtx  --> Cumulative input tok and peak chat context tok",
            "  Vis T / Cal T     --> Visible thinking tok vs calibrated thinking tok",
            "  Cal Th / Resp     --> Calibrated thinking tok and visible response tok",
            "  Cal Out           --> Calibrated output tok (calibrated thinking + resp)",
            "  Unc Cal / Unc USD --> Stateless uncached API USD (calibrated think + resp)",
            "  KV Cal / KV USD   --> OpenClaw KV-cached API USD (75% prefix disc + hold)",
            "  Rk / Trn / Hi     --> Peak window rank, verified turns, and HIGH-gear turns",
            "  H/M/L/N           --> Window turn counts by gear (HIGH / MED / LOW / NONE)",
            "  Prorat            --> Subscription fee pro-rated to the report day span",
            "  UncVis / UncCal   --> Window Stateless API USD (visible vs calibrated)",
            "  KVCal             --> Window OpenClaw KV-cached API USD (calibrated)",
            "  UnROI / KVROI     --> API cost divided by Prorat (UncCal vs KVCal mult)",
            "  KV Sav            --> Net window USD saved vs KVCal (KVCal minus Prorat)",
        ]


def _bindCostAliases() -> None:
    """Bind legacy snake_case method descriptors onto CostCalibrator."""
    for alias, target in (
        ("rate_card_for", "rateCardFor"),
        ("calibrate_stream_rate", "calibrateRate"),
        ("estimate_turn_thinking", "estimateThinking"),
        ("price_turn_usage", "priceTurn"),
        ("enrich_chat_turns", "enrichTurns"),
        ("empty_cost_summary", "emptySummary"),
        ("accumulate_cost_row", "addCostRow"),
        ("summarize_rows", "summarizeRows"),
        ("normalize_plan_specs", "normPlanSpecs"),
        ("compute_plan_roi_matrix", "planRoiMatrix"),
        ("compute_chat_sub_shares", "chatSubShares"),
        ("render_column_legend", "columnLegend"),
        ("_clamp_rate", "_clampRate"),
    ):
        setattr(CostCalibrator, alias, CostCalibrator.__dict__[target])


_bindCostAliases()
