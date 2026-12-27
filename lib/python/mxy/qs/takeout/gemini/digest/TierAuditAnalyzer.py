"""Empirical batch tier-efficiency, repair-tax, and model_tiers.json analyzer."""

import json
from pathlib import Path
import re
import statistics
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from mxy import qs  # ProviderSpec
from mxy.qs.takeout.gemini import quota  # CostCalibrator
_SLASH_HEADER_RE = re.compile(
    r"^/(carbon|neon|hydrogen|argon|auto)"
    r"(?:[ \t]+(?:xhigh|high|medium|med|low|none))?(?:[ \t]*$|[ \t]+)",
    re.IGNORECASE,
)
_SEMVER_RE = re.compile(r"v?(\d+)\.(\d+)(?:\.(\d+))?")
_STRIKE_PROMPT_RE = re.compile(
    r"(?:TRACEBACK\s+REPAIR|SYNTAX\s*/\s*SCHEMA\s+QUARANTINE"
    r"|MODE\s+B\s+422\s+QUARANTINE|QUARANTINE\s+(?:SELF-HEAL|AUTO-REPAIR|ERROR)"
    r"|SEND\s+ERROR\s+TO\s+FIX|RETRYING\s+ABORTED)",
    re.IGNORECASE,
)
_CLOSED_SLASH_SLUGS: Dict[str, str] = {
    "carbon": "gemini-4-carbon",
    "neon": "gemini-4-neon",
    "hydrogen": "gemini-4-hydrogen",
    "argon": "gemini-4-argon",
    "auto": "gemini-auto",
}
_BUILTIN_TIER_SLUGS: Dict[str, str] = {
    "frontier": "gemini-4-carbon",
    "standard": "gemini-4-neon",
    "mechanical": "gemini-4-neon",
    "fast": "gemini-4-hydrogen",
}
_BUILTIN_ROUTINE_TIER: Dict[str, str] = {
    "impl": "mechanical",
    "design": "standard",
    "audit": "standard",
    "corpus": "mechanical",
}
_POST_LADDER_CUTOFF = (1, 13, 37)
def _parseSemver(raw_ver: Optional[str]) -> Optional[Tuple[int, int, int]]:
    """Extract a (major, minor, patch) tuple from a version string."""
    m = _SEMVER_RE.search(str(raw_ver or ""))
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0))
def _isPostV11337(engine_version: Optional[str]) -> bool:
    """Return True when engine_version is at or above v1.13.37."""
    parsed = _parseSemver(engine_version)
    return parsed is not None and parsed >= _POST_LADDER_CUTOFF
def _normConfigModel(raw_val: Any) -> str:
    """Normalize a tier config or slash model label into a canonical slug."""
    txt = str(raw_val or "").strip()
    if not txt:
        return qs.ProviderSpec.MODEL_UNVERIFIED
    low = re.sub(r"[\s_]+", "-", txt.lower())
    for tok, slug in _CLOSED_SLASH_SLUGS.items():
        if low in (tok, f"4-{tok}", f"gemini-{tok}", f"gemini-4-{tok}"):
            return slug
    return qs.ProviderSpec.normModelSlug(txt)
def _parseSlashHeaderModel(prompt_md: str) -> Optional[str]:
    """Extract canonical model_slug from line-1 column-0 /{model} slash header."""
    if not prompt_md:
        return None
    first_ln = prompt_md.splitlines()[0]
    m = _SLASH_HEADER_RE.match(first_ln)
    if not m:
        return None
    return _CLOSED_SLASH_SLUGS.get(m.group(1).lower())
def _resolveTierSlug(
    tier_name: Optional[str], tier_cfg: Optional[Mapping[str, Any]] = None
) -> str:
    """Resolve a capability tier name to its canonical model_slug."""
    key = str(tier_name or "").strip().lower()
    if not key:
        return qs.ProviderSpec.MODEL_UNVERIFIED
    defaults = (tier_cfg or {}).get("tier_defaults")
    if isinstance(defaults, Mapping) and isinstance(defaults.get(key), Mapping):
        entry = defaults[key]
        cand = entry.get("slug") or entry.get("model")
        normed = _normConfigModel(cand)
        if normed != qs.ProviderSpec.MODEL_UNVERIFIED:
            return normed
    return _BUILTIN_TIER_SLUGS.get(key, qs.ProviderSpec.MODEL_UNVERIFIED)
def _isRepairStrikePrompt(prompt_md: str) -> bool:
    """Return True when prompt_md represents a test or 422 repair strike."""
    return bool(_STRIKE_PROMPT_RE.search(str(prompt_md or "")))

def _resolvePostLadderSlug(
    turn: Any, cfg: Mapping[str, Any], sprint_kind: str
) -> str:
    """Resolve post-v1.13.37 fast-gear or routine_defaults model_slug."""
    unver = qs.ProviderSpec.MODEL_UNVERIFIED
    gear = str(getattr(getattr(turn, "prompt", None), "prompt_gear", None) or "").upper()
    if gear in ("LOW", "NONE"):
        g_map = cfg.get("gear_to_tier")
        g_tier = g_map.get(gear, "fast") if isinstance(g_map, Mapping) else "fast"
        g_slug = _resolveTierSlug(str(g_tier), cfg)
        if g_slug != unver:
            return g_slug
    r_defs = cfg.get("routine_defaults")
    kind_key = str(sprint_kind or "impl").strip().lower()
    kind_row = r_defs.get(kind_key) if isinstance(r_defs, Mapping) else None
    b_tier = (
        str(kind_row.get("batch_tier") or "")
        if isinstance(kind_row, Mapping)
        else _BUILTIN_ROUTINE_TIER.get(kind_key, "mechanical")
    )
    return _resolveTierSlug(b_tier or "mechanical", cfg)


class TierAuditAnalyzer:
    """Groups sprint batch episodes by model, gear, file bucket, and edit mode."""

    REPORT_FILENAME = "tier_audit_report.md"
    _WRITE_CHANNEL_RE = re.compile(
        r"^\[(FILE|PATCH|APPEND)(?::[^\]]+)?\]\s*$",
        re.IGNORECASE | re.MULTILINE,
    )
    _WRITE_TARGET_RE = re.compile(
        r"^\[(?:FILE|PATCH|APPEND):([^\s\]\r\n]+)(?:\s+PART=\d+/\d+)?\]\s*$",
        re.IGNORECASE | re.MULTILINE,
    )
    _VIOLATION_RE = re.compile(
        r"\b(?:HTTP\s*422|422\b|QUARANTINE|OoGranularityVerifier|"
        r"OrwStyleVerifier|TestMethodAnchorVerifier|RULE_VIOLATION)\b",
        re.IGNORECASE,
    )
    WORKER_COHORTS: Tuple[Tuple[str, str, str, str], ...] = (
        ("gemini-4-neon", "4-neon", "MED", "4-neon MED"),
        ("gemini-4-neon", "4-neon", "HIGH", "4-neon HIGH"),
        ("gemini-4-carbon", "4-carbon", "MED", "4-carbon MED"),
        ("gemini-4-carbon", "4-carbon", "HIGH", "4-carbon HIGH"),
        ("gemini-4-hydrogen", "4-hydrogen", "LOW", "4-hydrogen LOW"),
    )

    @staticmethod
    def fileCountBucket(file_count: int) -> str:
        """Bucket expected or emitted file count into 1-2, 3-4, or 5+."""
        cnt = max(0, int(file_count))
        if cnt <= 2:
            return "1-2"
        if cnt <= 4:
            return "3-4"
        return "5+"

    @staticmethod
    def classifyPatchVsFile(channels: Sequence[str]) -> str:
        """Classify episode write channels into PATCH, FILE, MIXED, or NONE."""
        upper = {str(c or "").strip().upper() for c in channels}
        has_patch = "PATCH" in upper
        has_file = "FILE" in upper or "APPEND" in upper
        if has_patch and has_file:
            return "MIXED"
        if has_patch:
            return "PATCH"
        if has_file:
            return "FILE"
        return "NONE"

    @classmethod
    def _extractWriteChannels(cls, markdown: str) -> List[str]:
        """Extract uppercase FILE, PATCH, or APPEND tags from response text."""
        found: List[str] = []
        for match in cls._WRITE_CHANNEL_RE.finditer(str(markdown or "")):
            tag = match.group(1).upper()
            if tag not in found:
                found.append(tag)
        return found

    @classmethod
    def _extractWriteTargets(cls, markdown: str) -> List[str]:
        """Extract unique relative paths from FILE, PATCH, or APPEND headers."""
        found: List[str] = []
        for match in cls._WRITE_TARGET_RE.finditer(str(markdown or "")):
            rel = match.group(1).strip()
            while rel.startswith("./"):
                rel = rel[2:]
            if rel and rel not in found:
                found.append(rel)
        return found

    @classmethod
    def inferTurnModel(
        cls,
        turn: Any,
        batch_spec: Optional[Mapping[str, Any]] = None,
        tier_cfg: Optional[Mapping[str, Any]] = None,
        engine_version: str = "",
        sprint_kind: str = "impl",
        consecutive_strikes: int = 0,
    ) -> Tuple[str, str]:
        """Resolve (model_slug, provenance_source) from turn, slash, and ledger."""
        unver = qs.ProviderSpec.MODEL_UNVERIFIED
        resp = getattr(turn, "response", None)
        tel_raw = getattr(resp, "telemetry", None)
        tel = tel_raw if isinstance(tel_raw, Mapping) else {}
        resp_md = str(getattr(resp, "markdown", "") or "")
        prompt_md = str(getattr(getattr(turn, "prompt", None), "markdown", "") or "")
        cand_slug = getattr(turn, "model_slug", None) or tel.get("model_slug")
        norm_s = qs.ProviderSpec.normModelSlug(cand_slug)
        if norm_s == unver:
            m_mod = re.search(r"\bModel:\s*([^|\r\n]+)", resp_md)
            if m_mod:
                norm_s = qs.ProviderSpec.normModelSlug(m_mod.group(1).strip())
        if norm_s != unver:
            return norm_s, "verified"
        slash_slug = _parseSlashHeaderModel(prompt_md)
        if slash_slug:
            return slash_slug, "ledger_inferred"
        cfg = tier_cfg if isinstance(tier_cfg, Mapping) else {}
        post_ladder = _isPostV11337(engine_version)
        esc = cfg.get("repair_escalation")
        esc_map = esc if isinstance(esc, Mapping) else {}
        strike_cap = int(esc_map.get("consecutive_strikes") or 2)
        if post_ladder and int(consecutive_strikes or 0) >= strike_cap:
            esc_slug = _normConfigModel(
                esc_map.get("target_slug") or esc_map.get("target_model") or "4-carbon"
            )
            if esc_slug != unver:
                return esc_slug, "ledger_inferred"
        spec = batch_spec if isinstance(batch_spec, Mapping) else {}
        if spec.get("model"):
            m_slug = _normConfigModel(spec.get("model"))
            if m_slug != unver:
                return m_slug, "ledger_inferred"
        if spec.get("tier"):
            t_slug = _resolveTierSlug(str(spec.get("tier")), cfg)
            if t_slug != unver:
                return t_slug, "ledger_inferred"
        if post_ladder:
            r_slug = _resolvePostLadderSlug(turn, cfg, sprint_kind)
            if r_slug != unver:
                return r_slug, "ledger_inferred"
        return unver, "unverified"

    @classmethod
    def _extractTurnSignals(
        cls,
        turns: Sequence[Any],
        batch_spec: Optional[Mapping[str, Any]] = None,
        tier_cfg: Optional[Mapping[str, Any]] = None,
        engine_version: str = "",
        sprint_kind: str = "impl",
    ) -> Dict[str, Any]:
        """Extract model_slug, provenance, channels, files, TTFT, tok/s, and 422."""
        unver = qs.ProviderSpec.MODEL_UNVERIFIED
        slug, prov = unver, "unverified"
        channels: List[str] = []
        emitted: List[str] = []
        tps_samples: List[float] = []
        ttft_samples: List[float] = []
        turn_models: List[str] = []
        wall_ms_total, strikes = 0, 0
        has_wall = has_viol = escalated = False
        for turn in turns:
            resp_md = str(getattr(turn.response, "markdown", "") or "")
            prompt_md = str(getattr(getattr(turn, "prompt", None), "markdown", "") or "")
            if cls._VIOLATION_RE.search(prompt_md):
                has_viol = True
            strikes = (strikes + 1) if _isRepairStrikePrompt(prompt_md) else 0
            t_slug, t_prov = cls.inferTurnModel(
                turn, batch_spec=batch_spec, tier_cfg=tier_cfg,
                engine_version=engine_version, sprint_kind=sprint_kind,
                consecutive_strikes=strikes,
            )
            turn_models.append(t_slug)
            if strikes >= 2 and t_slug == "gemini-4-carbon":
                escalated = True
            if slug == unver and t_slug != unver:
                slug, prov = t_slug, t_prov
            channels.extend(turn.response.capture_channels or ())
            channels.extend(cls._extractWriteChannels(resp_md))
            emitted.extend(turn.response.emitted_files or ())
            emitted.extend(cls._extractWriteTargets(resp_md))
            r_tok = max(0, int(getattr(turn, "response_tokens", 0) or 0))
            s_raw = getattr(turn, "streamMs", getattr(turn, "stream_ms", None))
            s_ms = s_raw() if callable(s_raw) else s_raw
            if s_ms is not None and int(s_ms) >= 250 and r_tok > 0:
                tps_samples.append(r_tok / (float(s_ms) / 1000.0))
            t_raw = getattr(turn, "ttftMs", getattr(turn, "ttft_ms", None))
            t_ms = t_raw() if callable(t_raw) else t_raw
            if t_ms is not None and int(t_ms) >= 0:
                ttft_samples.append(float(t_ms) / 1000.0)
            w_raw = getattr(turn, "turnWallMs", getattr(turn, "turn_wall_ms", None))
            w_ms = w_raw() if callable(w_raw) else w_raw
            if w_ms is not None and int(w_ms) > 0:
                wall_ms_total += int(w_ms)
                has_wall = True
        return {
            "slug": slug, "provenance_source": prov, "turn_models": turn_models,
            "escalated_to_frontier": escalated, "channels": channels,
            "emitted": emitted, "tps_samples": tps_samples, "ttft_samples": ttft_samples,
            "wall_sec": round(wall_ms_total / 1000.0, 2) if has_wall else None,
            "has_violation": has_viol,
        }

    @classmethod
    def enrichEpisode(
        cls,
        episode: Mapping[str, Any],
        batch_spec: Optional[Mapping[str, Any]] = None,
        tier_cfg: Optional[Mapping[str, Any]] = None,
        engine_version: str = "",
        sprint_kind: str = "impl",
        ledger: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Attach model_slug, provenance, AST impact, TTFT, tok/s, 422, and USD."""
        turns = [t[1] if isinstance(t, tuple) and len(t) == 2 else t for t in (episode.get("turns") or ())]
        spec = batch_spec or {}
        l_map = ledger if isinstance(ledger, Mapping) else {}
        eff_ver = str(engine_version or l_map.get("engine_version") or episode.get("engine_version") or "")
        eff_kind = str(sprint_kind or l_map.get("kind") or episode.get("sprint_kind") or "impl")
        sig = cls._extractTurnSignals(
            turns, batch_spec=spec, tier_cfg=tier_cfg,
            engine_version=eff_ver, sprint_kind=eff_kind,
        )
        slug, prov = sig["slug"], sig["provenance_source"]
        if slug == qs.ProviderSpec.MODEL_UNVERIFIED and episode.get("model_slug"):
            slug = qs.ProviderSpec.normModelSlug(episode.get("model_slug"))
            if slug != qs.ProviderSpec.MODEL_UNVERIFIED:
                prov = str(episode.get("provenance_source") or "verified")
        exp_files = list(spec.get("expected_files") or episode.get("expected_files") or ())
        eff_files = list(dict.fromkeys(sig["emitted"])) if sig["emitted"] else exp_files
        file_cnt = len(eff_files) if eff_files else int(episode.get("file_count") or 0)
        card = quota.CostCalibrator.rateCardFor(slug)
        if sig["tps_samples"]:
            med_tps = round(statistics.median(sig["tps_samples"]), 2)
        elif episode.get("tok_per_sec") is not None:
            med_tps = round(float(episode["tok_per_sec"]), 2)
        else:
            med_tps = float(card["default_tok_per_sec"])
        ep_ttft = episode.get("ttft_sec")
        ttft_sec = round(statistics.median(sig["ttft_samples"]), 2) if sig["ttft_samples"] else (round(float(ep_ttft), 2) if ep_ttft is not None else None)
        wall_sec = sig["wall_sec"] if sig["wall_sec"] is not None else episode.get("wall_sec")
        kv_usd = (
            cls._episodeKvUsd(turns, slug, med_tps, turn_model_slugs=sig["turn_models"])
            if turns else round(float(episode.get("kv_cached_calibrated_usd") or 0.0), 4)
        )
        imp = quota.WorkImpactScorer.scoreEpisode(episode) if turns else {}
        net_mth = int(imp.get("net_methods", episode.get("net_methods") or 0))
        act_hrs = imp.get("active_hours")
        if act_hrs is None and episode.get("active_hours") is not None:
            act_hrs = round(float(episode["active_hours"]), 6)
        elif act_hrs is None and wall_sec is not None and float(wall_sec) > 0.0:
            act_hrs = round(float(wall_sec) / 3600.0, 6)
        has_viol = bool(
            sig["has_violation"] or episode.get("rule_violation")
            or episode.get("http_422_tags") or episode.get("failing_verifiers")
            or int(episode.get("http_422_count") or 0) > 0
        )
        mode = cls.classifyPatchVsFile(sig["channels"]) if sig["channels"] else str(episode.get("patch_vs_file") or "NONE").upper()
        return {
            **dict(episode), "model_slug": slug, "provenance_source": prov,
            "turn_model_slugs": sig["turn_models"],
            "escalated_to_frontier": sig["escalated_to_frontier"],
            "file_count": file_cnt, "file_count_bucket": cls.fileCountBucket(file_cnt),
            "patch_vs_file": mode, "ttft_sec": ttft_sec, "tok_per_sec": med_tps,
            "wall_sec": wall_sec, "kv_cached_calibrated_usd": kv_usd,
            "net_methods": net_mth,
            "net_classes": int(imp.get("net_classes", episode.get("net_classes") or 0)),
            "active_hours": act_hrs, "rule_violation": has_viol,
        }

    @staticmethod
    def _episodeKvUsd(
        turns: Sequence[Any],
        model_slug: str,
        tok_per_sec: float,
        turn_model_slugs: Optional[Sequence[str]] = None,
    ) -> float:
        """Compute total KV-cached calibrated USD across turns in one episode."""
        total_usd = 0.0
        prefix_tok = 0
        for idx, turn in enumerate(turns):
            p_tok = max(0, int(getattr(turn, "prompt_tokens", 0) or 0))
            r_tok = max(0, int(getattr(turn, "response_tokens", 0) or 0))
            gear = str(getattr(turn.prompt, "prompt_gear", None) or "MED")
            eff_slug = (
                str(turn_model_slugs[idx])
                if (turn_model_slugs and idx < len(turn_model_slugs) and turn_model_slugs[idx])
                else model_slug
            )
            th_meta = quota.CostCalibrator.estimateThinking(
                turn, gear, prefix_tok + p_tok, tok_per_sec=tok_per_sec, model_slug=eff_slug
            )
            priced = quota.CostCalibrator.priceTurn(
                delta_input_tokens=p_tok,
                cached_prefix_tokens=prefix_tok,
                visible_output_tokens=th_meta["visible_thinking_tokens"] + r_tok,
                calibrated_output_tokens=th_meta["calibrated_thinking_tokens"] + r_tok,
                gap_sec=30.0,
                model_slug=eff_slug,
            )
            total_usd += float(priced["kv_cached_calibrated_usd"])
            prefix_tok += p_tok + r_tok
        return round(total_usd, 4)

    @classmethod
    def loadTierConfig(cls, projects_root: Optional[Path] = None) -> Dict[str, Any]:
        """Read config/model_tiers.json read-only when present on disk."""
        if projects_root is None:
            return {}
        cfg_path = Path(projects_root) / "config" / "model_tiers.json"
        if not cfg_path.is_file():
            return {}
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            return dict(raw) if isinstance(raw, Mapping) else {}
        except (OSError, ValueError, TypeError):
            return {}

    @classmethod
    def recommendTiers(
        cls,
        bucket_rows: Sequence[Mapping[str, Any]],
        current_config: Optional[Mapping[str, Any]] = None,
    ) -> List[str]:
        """Generate zero-backtick config/model_tiers.json tuning recommendations."""
        recs: List[str] = []
        has_cfg = bool(current_config)
        for row in bucket_rows:
            slug = str(row["model_slug"])
            gear = str(row["gear"]).upper()
            fb = str(row["file_count_bucket"])
            mode = str(row["patch_vs_file"])
            ep_cnt = int(row["episode_count"])
            rate = float(row["one_shot_rate"])
            rep = float(row["mean_repair_turns"])
            is_neon_med = slug == "gemini-4-neon" and gear == "MED"
            is_carbon_high = slug == "gemini-4-carbon" and gear == "HIGH"
            if is_neon_med:
                needs_promote = rate < 0.65 and rep > 0.50
            else:
                needs_promote = (not is_carbon_high) and (rate < 0.70 or rep >= 0.50)
            if needs_promote:
                recs.append(
                    f"Promote {slug} {gear} ({fb}f {mode}, {rate * 100.0 :.0f}% 1-shot) "
                    "-> gemini-4-carbon HIGH"
                )
            elif slug == "gemini-4-carbon" and ep_cnt >= 2 and rate >= 0.90 and fb == "1-2" and mode == "FILE":
                recs.append(
                    f"Downshift {slug} {gear} ({fb}f {mode}, {rate * 100.0 :.0f}%) "
                    "-> gemini-4-neon MED"
                )
        if not recs:
            src_note = "config/model_tiers.json" if has_cfg else "built-in defaults"
            recs.append(f"All observed buckets meet target thresholds under {src_note}; no tier shifts needed.")
        return recs

    @classmethod
    def _loadQuotaBurnMap(
        cls, projects_root: Optional[Path] = None
    ) -> Tuple[Dict[Tuple[str, str], float], str]:
        """Load per-batch 5h quota burn % from calibration JSON or priors."""
        cal_doc: Mapping[str, Any] = {}
        source = "tier_prior"
        if projects_root is not None:
            cal_p = Path(projects_root) / "qs" / "data" / "quota_calibration.json"
            if cal_p.is_file():
                try:
                    raw = json.loads(cal_p.read_text(encoding="utf-8"))
                    if isinstance(raw, Mapping):
                        cal_doc = raw
                        source = "qs/data/quota_calibration.json"
                except (OSError, ValueError, TypeError):
                    cal_doc = {}
        slug_map = cal_doc.get("by_slug_gear") or {}
        cal_cls = quota.SprintQuotaCalibrator
        burns: Dict[Tuple[str, str], float] = {}
        for _ms, p_slug, gear, _lbl in cls.WORKER_COHORTS:
            cell = slug_map.get(f"{p_slug}:{gear}") or {}
            if isinstance(cell, Mapping) and cell.get("usage_pct_per_batch"):
                burns[(p_slug, gear)] = round(float(cell["usage_pct_per_batch"]), 3)
            else:
                pt = cal_cls.PRIOR_PCT_PER_TURN.get((p_slug, gear), 1.5)
                tpb = cal_cls.DEFAULT_TURNS_PER_BATCH.get(gear, 1.15)
                burns[(p_slug, gear)] = round(pt * tpb, 3)
        return burns, source

    @classmethod
    def _buildWorkerScorecard(
        cls,
        enriched: Sequence[Mapping[str, Any]],
        projects_root: Optional[Path] = None,
    ) -> Tuple[List[Dict[str, Any]], str]:
        """Aggregate 5 canonical worker cohorts on velocity, compliance, and cost."""
        burns, burn_src = cls._loadQuotaBurnMap(projects_root)
        by_cohort: Dict[Tuple[str, str], List[Mapping[str, Any]]] = {}
        for ep in enriched:
            key = (qs.ProviderSpec.normModelSlug(ep.get("model_slug")), str(ep.get("gear") or "MED").upper())
            by_cohort.setdefault(key, []).append(ep)
        rows: List[Dict[str, Any]] = []
        for m_slug, p_slug, gear, label in cls.WORKER_COHORTS:
            items = by_cohort.get((m_slug, gear)) or []
            ep_cnt = len(items)
            ttfts = [float(i["ttft_sec"]) for i in items if i.get("ttft_sec") is not None]
            tps_v = [float(i["tok_per_sec"]) for i in items if i.get("tok_per_sec") is not None]
            one_s = sum(1 for i in items if bool(i.get("one_shot")))
            viols = sum(1 for i in items if bool(i.get("rule_violation")))
            net_m = sum(int(i.get("net_methods") or 0) for i in items)
            hrs = sum(float(i["active_hours"]) for i in items if i.get("active_hours") is not None and float(i["active_hours"]) > 0.0)
            tot_u = round(sum(float(i.get("kv_cached_calibrated_usd") or 0.0) for i in items), 4)
            q_burn = round(ep_cnt * float(burns.get((p_slug, gear), 1.5)), 3)
            rows.append({
                "cohort": label,
                "model_slug": m_slug,
                "picker_slug": p_slug,
                "gear": gear,
                "episode_count": ep_cnt,
                "median_ttft_sec": round(statistics.median(ttfts), 2) if ttfts else None,
                "median_tok_per_sec": round(statistics.median(tps_v), 1) if tps_v else None,
                "one_shot_rate": round(one_s / float(ep_cnt), 4) if ep_cnt > 0 else None,
                "violation_rate": round(viols / float(ep_cnt), 4) if ep_cnt > 0 else None,
                "net_methods": net_m,
                "active_hours": round(hrs, 4),
                "methods_per_active_hr": round(net_m / hrs, 2) if hrs > 0.0 else None,
                "total_kv_usd": tot_u,
                "usd_per_method": round(tot_u / float(net_m), 4) if net_m > 0 else None,
                "total_quota_burn_pct": q_burn,
                "quota_burn_per_method": round(q_burn / float(net_m), 4) if net_m > 0 else None,
            })
        return rows, burn_src

    @classmethod
    def auditEpisodes(
        cls,
        episodes: Sequence[Mapping[str, Any]],
        projects_root: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Group enriched episodes by bucket and 5 canonical worker cohorts."""
        enriched: List[Dict[str, Any]] = []
        grouped: Dict[Tuple[str, str, str, str], List[Dict[str, Any]]] = {}
        for raw_ep in episodes:
            ep = dict(raw_ep) if ("file_count_bucket" in raw_ep and "rule_violation" in raw_ep) else cls.enrichEpisode(raw_ep)
            enriched.append(ep)
            key = (
                qs.ProviderSpec.normModelSlug(ep.get("model_slug")),
                str(ep.get("gear") or "MED").upper(),
                str(ep.get("file_count_bucket") or cls.fileCountBucket(int(ep.get("file_count") or 0))),
                str(ep.get("patch_vs_file") or "NONE").upper(),
            )
            grouped.setdefault(key, []).append(ep)
        rows: List[Dict[str, Any]] = []
        for (slug, gear, fb, mode), items in grouped.items():
            ep_cnt = len(items)
            one_shots = sum(1 for it in items if bool(it.get("one_shot")))
            repairs = [
                int(it["repair_turns"]) if it.get("repair_turns") is not None else max(0, len(it.get("turns") or ()) - 1)
                for it in items
            ]
            tps_vals = [float(it["tok_per_sec"]) for it in items if it.get("tok_per_sec") is not None]
            wall_vals = [float(it["wall_sec"]) for it in items if it.get("wall_sec") is not None]
            usd_vals = [float(it.get("kv_cached_calibrated_usd") or 0.0) for it in items]
            card = quota.CostCalibrator.rateCardFor(slug)
            rows.append({
                "model_slug": slug,
                "gear": gear,
                "file_count_bucket": fb,
                "patch_vs_file": mode,
                "episode_count": ep_cnt,
                "one_shot_count": one_shots,
                "one_shot_rate": round(one_shots / float(max(1, ep_cnt)), 4),
                "mean_repair_turns": round(sum(repairs) / float(max(1, ep_cnt)), 2),
                "median_tok_per_sec": round(statistics.median(tps_vals), 1) if tps_vals else float(card["default_tok_per_sec"]),
                "mean_wall_sec": round(sum(wall_vals) / float(len(wall_vals)), 1) if wall_vals else None,
                "mean_kv_usd": round(sum(usd_vals) / float(max(1, ep_cnt)), 4),
            })
        rows.sort(key=lambda r: (-int(r["episode_count"]), str(r["model_slug"]), str(r["gear"]), str(r["file_count_bucket"])))
        cfg = cls.loadTierConfig(projects_root)
        scorecard, burn_src = cls._buildWorkerScorecard(enriched, projects_root=projects_root)
        return {
            "episode_count": len(episodes),
            "bucket_count": len(rows),
            "buckets": rows,
            "worker_scorecard": scorecard,
            "quota_burn_source": burn_src,
            "recommendations": cls.recommendTiers(rows, current_config=cfg),
        }

    @classmethod
    def renderWorkerCard(cls, audit_report: Mapping[str, Any]) -> str:
        """Render <=80-col 4-Neon vs. 4-Carbon Worker Velocity Scorecard."""
        rows = list(audit_report.get("worker_scorecard") or ())
        src = str(audit_report.get("quota_burn_source") or "tier_prior")
        lines: List[str] = [
            "## 4-Neon vs. 4-Carbon Worker Velocity & Compliance Scorecard",
            "",
            f"- Episodes: {int(audit_report.get('episode_count') or 0)} | Quota Burn Src: {src}",
            "",
            "Cohort         | Ep | TTFT | Tok/s | 1Sht | 422% | Mth/h | USD/M | Q%/M",
            "---------------+----+------+-------+------+------+-------+-------+------",
        ]
        for r in rows:
            ep = int(r.get("episode_count") or 0)
            ttft = r.get("median_ttft_sec")
            ttft_s = (f"{float(ttft):3.0f}s" if float(ttft) >= 10.0 else f"{float(ttft):3.1f}s") if ttft is not None else "n/a"
            tps = r.get("median_tok_per_sec")
            tps_s = f"{float(tps):5.1f}" if tps is not None else "n/a"
            osr = r.get("one_shot_rate")
            osr_s = f"{float(osr) * 100.0:3.0f}%" if osr is not None else "n/a"
            vr = r.get("violation_rate")
            vr_s = f"{float(vr) * 100.0:3.0f}%" if vr is not None else "n/a"
            mph = r.get("methods_per_active_hr")
            mph_s = f"{float(mph):5.1f}" if mph is not None else "n/a"
            upm = r.get("usd_per_method")
            upm_s = f"{float(upm):5.2f}" if upm is not None else "n/a"
            qpm = r.get("quota_burn_per_method")
            qpm_s = f"{float(qpm):5.2f}" if qpm is not None else "n/a"
            lines.append(
                f"{str(r.get('cohort') or '')[:14]:14s} | {ep:2d} | {ttft_s:>4s} | "
                f"{tps_s:>5s} | {osr_s:>4s} | {vr_s:>4s} | {mph_s:>5s} | {upm_s:>5s} | {qpm_s:>5s}"
            )
        clean = [
            ln.replace("\x60", "").replace("\x24", "USD ").replace("\u2014", "--")[:80]
            for ln in lines
        ]
        return "\n".join(clean) + "\n"

    @classmethod
    def renderAuditTable(cls, audit_report: Mapping[str, Any]) -> str:
        """Render <=80-column zero-backtick empirical tier-audit Markdown report."""
        buckets = list(audit_report.get("buckets") or ())
        lines: List[str] = [
            "# Empirical Batch Tier-Efficiency & Repair-Tax Audit",
            "",
            f"- Episodes Analyzed: {int(audit_report.get('episode_count') or 0)} | "
            f"Buckets: {int(audit_report.get('bucket_count') or len(buckets))}",
            "",
            "Model            | Gear  | F | Mode  | Ep | 1Shot | Rep  | Tok/s | Wall  | KV USD",
            "-----------------+-------+---+-------+----+-------+------+-------+-------+-------",
        ]
        if not buckets:
            lines.append("   (no post-setup batch episodes recorded)")
        for row in buckets:
            slug = str(row["model_slug"])[ : 16]
            gear = str(row["gear"])[ : 5]
            fb = str(row["file_count_bucket"])[ : 3]
            mode = str(row["patch_vs_file"])[ : 5]
            ep = int(row["episode_count"])
            pct = f"{float(row['one_shot_rate']) * 100.0 :3.0f}%"
            rep = f"{float(row['mean_repair_turns']) :4.2f}"
            tps = f"{float(row['median_tok_per_sec']) :5.1f}"
            wall = f"{float(row['mean_wall_sec']) :4.1f}s" if row.get("mean_wall_sec") is not None else "n/a"
            usd = f"{float(row['mean_kv_usd']) :6.3f}"
            lines.append(
                f"{slug :16s} | {gear :5s} | {fb :3s} | {mode :5s} | "
                f"{ep :2d} | {pct :>5s} | {rep :>4s} | {tps :>5s} | {wall :>5s} | {usd :>6s}"
            )
        if audit_report.get("worker_scorecard"):
            lines.extend(["", cls.renderWorkerCard(audit_report).rstrip()])
        lines.extend(["", "Tuning Recommendations (config/model_tiers.json):"])
        for rec in audit_report.get("recommendations") or ():
            lines.append(f"- {rec}")
        tick = "\x60"
        sanitized = [
            ln.replace(tick, "").replace("\x24", "USD ").replace("\u2014", "--")[ : 80]
            for ln in lines
        ]
        return "\n".join(sanitized) + "\n"


def _bindTierAuditAliases() -> None:
    """Bind legacy snake_case method descriptors onto TierAuditAnalyzer."""
    for alias, target in (
        ("file_count_bucket", "fileCountBucket"),
        ("classify_patch_vs_file", "classifyPatchVsFile"),
        ("infer_turn_model", "inferTurnModel"),
        ("enrich_episode", "enrichEpisode"),
        ("load_tier_config", "loadTierConfig"),
        ("recommend_tiers", "recommendTiers"),
        ("audit_episodes", "auditEpisodes"),
        ("render_worker_card", "renderWorkerCard"),
        ("render_audit_table", "renderAuditTable"),
    ):
        setattr(TierAuditAnalyzer, alias, TierAuditAnalyzer.__dict__[target])


_bindTierAuditAliases()
