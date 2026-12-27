"""Model-family thinking-token and >200k tiered KV-discount calibrator."""

import math
from pathlib import Path
import re
from typing import Any, Dict, Mapping, Optional

from mxy import qs  # ProviderSpec


class ThinkingTokenCalibrator:
    """Calibrates internal thinking tokens and <=200k vs >200k KV API costs."""

    MAX_CONTEXT_TOKENS: int = 1_048_576
    TIER_THRESHOLD_TOKENS: int = 200_000
    LONG_CONTEXT_MULTIPLIER: float = 2.0
    PREFILL_TOK_PER_SEC: float = 40_000.0
    BASE_NETWORK_OVERHEAD_SEC: float = 0.75
    MIN_TTFT_THOUGHT_SEC: float = 0.25
    MIN_THINK_TOK_PER_SEC: float = 35.0
    MAX_THINK_TOK_PER_SEC: float = 260.0
    AUDIO_EXTS = frozenset({".m4a", ".mp3", ".wav", ".ogg", ".opus", ".aac"})
    AUDIO_TOK_PER_SEC: int = 32
    AUDIO_FALLBACK_BYTES_PER_TOK: int = 128
    AUDIO_SPAN_RE = re.compile(
        r"_(\d{2})h(\d{2})m(\d{2})s_to_(\d{2})h(\d{2})m(\d{2})s",
        re.IGNORECASE,
    )

    FAMILY_SPECS: Dict[str, Dict[str, Any]] = {
        "4-carbon": {
            "think_tok_per_sec": 92.0,
            "summary_expansion": 3.40,
            "gear_effort": {"XHIGH": 1.35, "HIGH": 1.15, "MED": 0.95, "LOW": 0.65, "NONE": 0.0},
            "gear_prior": {"XHIGH": 2.40, "HIGH": 1.50, "MED": 0.75, "LOW": 0.25, "NONE": 0.0},
        },
        "4-neon": {
            "think_tok_per_sec": 125.0,
            "summary_expansion": 2.60,
            "gear_effort": {"XHIGH": 1.25, "HIGH": 1.10, "MED": 0.95, "LOW": 0.65, "NONE": 0.0},
            "gear_prior": {"XHIGH": 2.00, "HIGH": 1.25, "MED": 0.65, "LOW": 0.20, "NONE": 0.0},
        },
        "4-hydrogen": {
            "think_tok_per_sec": 180.0,
            "summary_expansion": 1.90,
            "gear_effort": {"XHIGH": 1.15, "HIGH": 1.00, "MED": 0.85, "LOW": 0.55, "NONE": 0.0},
            "gear_prior": {"XHIGH": 1.35, "HIGH": 0.85, "MED": 0.45, "LOW": 0.15, "NONE": 0.0},
        },
        "4-argon": {
            "think_tok_per_sec": 140.0,
            "summary_expansion": 2.10,
            "gear_effort": {"XHIGH": 1.20, "HIGH": 1.05, "MED": 0.90, "LOW": 0.60, "NONE": 0.0},
            "gear_prior": {"XHIGH": 1.60, "HIGH": 1.00, "MED": 0.50, "LOW": 0.15, "NONE": 0.0},
        },
        "local-farm": {
            "think_tok_per_sec": 75.0,
            "summary_expansion": 1.00,
            "gear_effort": {"XHIGH": 1.0, "HIGH": 1.0, "MED": 1.0, "LOW": 1.0, "NONE": 0.0},
            "gear_prior": {"XHIGH": 1.0, "HIGH": 0.75, "MED": 0.35, "LOW": 0.10, "NONE": 0.0},
        },
        "unverified": {
            "think_tok_per_sec": 75.0,
            "summary_expansion": 1.00,
            "gear_effort": {"XHIGH": 1.0, "HIGH": 1.0, "MED": 1.0, "LOW": 1.0, "NONE": 0.0},
            "gear_prior": {"XHIGH": 2.00, "HIGH": 1.25, "MED": 0.60, "LOW": 0.20, "NONE": 0.0},
        },
    }
    SUMMARY_GEAR_SCALE: Dict[str, float] = {
        "XHIGH": 1.30,
        "HIGH": 1.10,
        "MED": 0.90,
        "LOW": 0.65,
        "NONE": 1.00,
    }

    @classmethod
    def resolveFamily(cls, raw_model: Optional[str] = None) -> str:
        """Map raw model label or slug to 4-carbon, 4-neon, 4-hydrogen, or fallback."""
        raw_clean = str(raw_model or "").strip()
        if not raw_clean:
            return "unverified"
        if qs.ProviderSpec.isLocalFarmModel(raw_clean):
            return "local-farm"
        slug = qs.ProviderSpec.normModelSlug(raw_clean)
        probe = f"{raw_clean.lower()} {slug}"
        if "unverified" in raw_clean.lower():
            return "unverified"
        if "carbon" in probe:
            return "4-carbon"
        if "neon" in probe:
            return "4-neon"
        if "hydrogen" in probe:
            return "4-hydrogen"
        if "argon" in probe:
            return "4-argon"
        return "unverified"

    @classmethod
    def normGear(cls, raw_gear: Optional[str]) -> str:
        """Normalize thinking gear string into XHIGH, HIGH, MED, LOW, or NONE."""
        cand = str(raw_gear or "NONE").strip().upper()
        return cand if cand in ("XHIGH", "HIGH", "MED", "LOW", "NONE") else "NONE"

    @classmethod
    def extractThoughtSec(
        cls, turn: Any, gear: str, cumulative_input_tokens: int
    ) -> Dict[str, Any]:
        """Derive effective reasoning seconds from thought_duration_sec or 4-phase TTFT."""
        norm_gear = cls.normGear(gear)
        raw_dur = getattr(turn, "thought_duration_sec", None)
        if raw_dur is not None and float(raw_dur) > 0.0:
            return {"effective_thought_sec": float(raw_dur), "source": "thought_duration_sec"}
        ttft_attr = getattr(turn, "ttftMs", None)
        ttft_ms = ttft_attr() if callable(ttft_attr) else ttft_attr
        if ttft_ms is None:
            s_ms = getattr(turn, "sent_at_ms", None)
            f_ms = getattr(turn, "first_chunk_at_ms", None)
            if s_ms is not None and f_ms is not None and int(f_ms) >= int(s_ms):
                ttft_ms = int(f_ms) - int(s_ms)
        if ttft_ms is not None and norm_gear != "NONE":
            prefill_sec = cls.BASE_NETWORK_OVERHEAD_SEC + (
                max(0, int(cumulative_input_tokens)) / cls.PREFILL_TOK_PER_SEC
            )
            net_sec = max(0.0, (float(ttft_ms) / 1000.0) - prefill_sec)
            if net_sec >= cls.MIN_TTFT_THOUGHT_SEC:
                return {"effective_thought_sec": net_sec, "source": "ttft_stopwatch"}
        return {"effective_thought_sec": None, "source": "none"}

    @classmethod
    def summaryFloorTokens(
        cls,
        visible_thinking_tokens: int,
        thinking_markdown: Optional[str],
        family: str,
        gear: str,
    ) -> int:
        """Estimate minimum internal thinking tokens from visible summary length."""
        vis_tok = max(0, int(visible_thinking_tokens))
        if vis_tok <= 0 and thinking_markdown:
            vis_tok = max(0, len(str(thinking_markdown).strip()) // 4)
        if vis_tok <= 0:
            return 0
        spec = cls.FAMILY_SPECS.get(family, cls.FAMILY_SPECS["unverified"])
        exp = float(spec["summary_expansion"])
        if exp <= 1.0:
            return vis_tok
        g_scale = cls.SUMMARY_GEAR_SCALE.get(cls.normGear(gear), 1.0)
        line_n = len([ln for ln in str(thinking_markdown or "").splitlines() if ln.strip()])
        step_bonus = min(0.25, line_n * 0.015) if line_n > 1 else 0.0
        return max(vis_tok, int(round(vis_tok * exp * g_scale * (1.0 + step_bonus))))

    @classmethod
    def calibrateTurn(
        cls,
        turn: Any,
        gear: str,
        cumulative_input_tokens: int,
        tok_per_sec: float = 75.0,
        model_slug: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Calibrate billed internal thinking tokens across stopwatch, model, and summary."""
        norm_gear = cls.normGear(gear)
        raw_model = model_slug if model_slug is not None else getattr(turn, "model_slug", None)
        if not raw_model:
            resp = getattr(turn, "response", None)
            tel = getattr(resp, "telemetry", None)
            if isinstance(tel, Mapping):
                raw_model = tel.get("model_slug") or tel.get("model")
        family = cls.resolveFamily(raw_model)
        spec = cls.FAMILY_SPECS[family]
        vis_tok = max(0, int(getattr(turn, "thinking_tokens", 0) or 0))
        resp_tok = max(0, int(getattr(turn, "response_tokens", 0) or 0))
        think_md = getattr(turn, "thinking_markdown", None)
        sum_floor = cls.summaryFloorTokens(vis_tok, think_md, family, norm_gear)
        base_rate = float(tok_per_sec) if family == "unverified" else max(
            float(tok_per_sec), float(spec["think_tok_per_sec"])
        )
        clamped_rate = max(cls.MIN_THINK_TOK_PER_SEC, min(cls.MAX_THINK_TOK_PER_SEC, base_rate))
        effort_mult = float(spec["gear_effort"].get(norm_gear, 1.0))
        eff_think_tps = clamped_rate if family == "unverified" else (clamped_rate * max(0.35, effort_mult))
        sw_info = cls.extractThoughtSec(turn, norm_gear, cumulative_input_tokens)
        eff_sec = sw_info["effective_thought_sec"]
        if eff_sec is not None:
            basis = str(sw_info["source"])
            cal_tok = max(vis_tok, sum_floor, int(round(float(eff_sec) * eff_think_tps)))
        elif vis_tok > 0 or sum_floor > 0:
            cal_tok = max(vis_tok, sum_floor)
            basis = "thought_summary_scaled" if (family != "unverified" and cal_tok > vis_tok) else "visible_markdown"
        else:
            prior_ratio = float(spec["gear_prior"].get(norm_gear, 0.0))
            cal_tok = int(round(resp_tok * prior_ratio))
            basis = "gear_prior" if cal_tok > 0 else "none"
        return {
            "model_family": family,
            "visible_thinking_tokens": vis_tok,
            "summary_floor_tokens": sum_floor,
            "calibrated_thinking_tokens": cal_tok,
            "hidden_thinking_delta_tokens": max(0, cal_tok - vis_tok),
            "effective_thought_sec": round(float(eff_sec), 3) if eff_sec is not None else None,
            "thinking_tok_per_sec": round(eff_think_tps, 2),
            "calibration_basis": basis,
        }

    @classmethod
    def splitTierCosts(
        cls,
        gt_200k: bool,
        uncached_input_usd: float,
        kv_cached_input_usd: float,
        visible_output_usd: float,
        calibrated_output_usd: float,
    ) -> Dict[str, float]:
        """Split <=200k vs >200k tiered USD and implicit KV-cache hit discount."""
        unc_in = float(uncached_input_usd)
        kv_in = float(kv_cached_input_usd)
        vis_out = float(visible_output_usd)
        cal_out = float(calibrated_output_usd)
        unc_vis = unc_in + vis_out
        unc_cal = unc_in + cal_out
        kv_vis = kv_in + vis_out
        kv_cal = kv_in + cal_out
        kv_disc = max(0.0, unc_in - kv_in)
        think_tax = max(0.0, cal_out - vis_out)
        return {
            "implicit_kv_discount_usd": round(kv_disc, 6),
            "thinking_tax_usd": round(think_tax, 6),
            "verified_visible_usd": round(kv_vis, 6),
            "calibrated_thinking_usd": round(kv_cal, 6),
            "stateless_visible_usd": round(unc_vis, 6),
            "stateless_calibrated_usd": round(unc_cal, 6),
            "le_200k_kv_visible_usd": 0.0 if gt_200k else round(kv_vis, 6),
            "gt_200k_kv_visible_usd": round(kv_vis, 6) if gt_200k else 0.0,
            "le_200k_kv_calibrated_usd": 0.0 if gt_200k else round(kv_cal, 6),
            "gt_200k_kv_calibrated_usd": round(kv_cal, 6) if gt_200k else 0.0,
            "le_200k_uncached_visible_usd": 0.0 if gt_200k else round(unc_vis, 6),
            "gt_200k_uncached_visible_usd": round(unc_vis, 6) if gt_200k else 0.0,
            "le_200k_uncached_calibrated_usd": 0.0 if gt_200k else round(unc_cal, 6),
            "gt_200k_uncached_calibrated_usd": round(unc_cal, 6) if gt_200k else 0.0,
        }

    @classmethod
    def attachmentExt(cls, attachment: Any) -> str:
        """Resolve normalized lowercase extension across attachment fields."""
        ext = str(getattr(attachment, "canonical_ext", "") or "").strip().lower()
        if ext:
            return ext
        for attr in ("logical_name", "resolved_filename", "display_name", "href"):
            cand = getattr(attachment, attr, "")
            if cand:
                suff = Path(str(cand)).suffix.lower()
                if suff:
                    return suff
        return ""

    @classmethod
    def parseAudioSpanSec(cls, raw_name: Optional[str]) -> Optional[float]:
        """Parse _HHhMMmSSs_to_HHhMMmSSs chunk duration in seconds or None."""
        text = str(raw_name or "").strip()
        if not text:
            return None
        match = cls.AUDIO_SPAN_RE.search(text)
        if not match:
            return None
        h1, m1, s1, h2, m2, s2 = (int(g) for g in match.groups())
        start_sec = h1 * 3600 + m1 * 60 + s1
        end_sec = h2 * 3600 + m2 * 60 + s2
        return float(end_sec - start_sec) if end_sec > start_sec else None

    @classmethod
    def estimateAudioTokens(cls, attachment: Any) -> Optional[int]:
        """Estimate 32-tok/sec audio tokens or return None for non-audio."""
        if cls.attachmentExt(attachment) not in cls.AUDIO_EXTS:
            return None
        for attr in ("logical_name", "resolved_filename", "display_name", "href"):
            span_sec = cls.parseAudioSpanSec(getattr(attachment, attr, ""))
            if span_sec is not None and span_sec > 0.0:
                return max(1, int(math.ceil(span_sec * cls.AUDIO_TOK_PER_SEC)))
        raw_size = getattr(attachment, "size_bytes", None)
        if raw_size is not None and int(raw_size) > 0:
            return max(
                1,
                int(math.ceil(int(raw_size) / cls.AUDIO_FALLBACK_BYTES_PER_TOK)),
            )
        return 0


def _bindThinkingCalAliases() -> None:
    """Bind legacy snake_case method descriptors onto ThinkingTokenCalibrator."""
    for alias, target in (
        ("resolve_family", "resolveFamily"),
        ("norm_gear", "normGear"),
        ("extract_thought_sec", "extractThoughtSec"),
        ("summary_floor_tokens", "summaryFloorTokens"),
        ("calibrate_turn", "calibrateTurn"),
        ("split_tier_costs", "splitTierCosts"),
        ("attachment_ext", "attachmentExt"),
        ("parse_audio_span_sec", "parseAudioSpanSec"),
        ("estimate_audio_tokens", "estimateAudioTokens"),
    ):
        setattr(ThinkingTokenCalibrator, alias, ThinkingTokenCalibrator.__dict__[target])


_bindThinkingCalAliases()
