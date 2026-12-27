"""Empirical per-tier 5-hour Gemini quota burn calibrator for sprint queues."""

import argparse
import datetime
import json
import math
from pathlib import Path
import re
import statistics
import sys
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .CostCalibrator import CostCalibrator
from .QuotaFormatter import QuotaFormatter
from .QuotaReporter import QuotaReporter
from mxy import qs  # Paths, ProviderSpec
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import takeout  # ProgressReporter
from mxy.qs.takeout.gemini import catalog, digest, store  # ChatCatalog, HeaderCache, FailureDigestor, ChatSyncAuditor

_BATCH_START_RE = re.compile(
    r"###\s+AUTO-SPRINT\s+BATCH\s+([A-Za-z0-9_.-]+)", re.IGNORECASE
)
_REPAIR_BATCH_RE = re.compile(
    r"(?:TRACEBACK\s+REPAIR|QUARANTINE(?:\s+SELF-HEAL|\s+AUTO-REPAIR|\s+REPAIR)?"
    r"|RETRYING\s+ABORTED|SEND\s+ERROR\s+TO\s+FIX)"
    r"[^\n]*?\bBATCH\s+([A-Za-z0-9_.-]+)",
    re.IGNORECASE,
)
_SETUP_CHAN_SET = frozenset({"READ", "PROBE", "SPRINT"})
_WRITE_CHAN_SET = frozenset({"FILE", "PATCH", "APPEND"})
_SCOPE_CID_RE = re.compile(r"(?:/app/|^)([0-9a-f]{12,32})\b", re.IGNORECASE)


class SprintQuotaCalibrator:
    """Correlates sprint batch turns, token burn, and 5-hour usage deltas."""

    SCHEMA_VERSION: int = 1
    CALIBRATION_FILENAME: str = "quota_calibration.json"
    DEFAULT_DAYS: float = 30.0
    DEFAULT_WINDOW_HOURS: float = 5.0
    DEFAULT_DRAIN_CAP_PCT: float = 80.0
    TARGET_GEARS: Tuple[str, ...] = ("XHIGH", "HIGH", "MED", "LOW")
    TARGET_MODELS: Tuple[Tuple[str, str, str], ...] = (
        ("4 Carbon", "4-carbon", "gemini-4-carbon"),
        ("4 Neon", "4-neon", "gemini-4-neon"),
        ("4 Hydrogen", "4-hydrogen", "gemini-4-hydrogen"),
    )
    TIER_SHORT: Dict[str, str] = {
        "frontier": "front", "standard": "std", "mechanical": "mech", "fast": "fast",
    }
    BASIS_SHORT: Dict[str, str] = {
        "empirical_delta": "delta", "peak_window_proxy": "proxy", "tier_prior": "prior",
    }
    MODEL_5H_FLOOR_TOKENS: Dict[str, int] = {
        "4-carbon": 4_000_000, "4-neon": 10_000_000, "4-hydrogen": 25_000_000,
    }
    GEAR_BURN_WEIGHT: Dict[str, float] = {
        "XHIGH": 1.35, "HIGH": 1.00, "MED": 0.70, "LOW": 0.45,
    }
    PRIOR_PCT_PER_TURN: Dict[Tuple[str, str], float] = {
        ("4-carbon", "XHIGH"): 4.50, ("4-carbon", "HIGH"): 3.20,
        ("4-carbon", "MED"): 2.10, ("4-carbon", "LOW"): 1.25,
        ("4-neon", "XHIGH"): 2.20, ("4-neon", "HIGH"): 1.50,
        ("4-neon", "MED"): 0.95, ("4-neon", "LOW"): 0.55,
        ("4-hydrogen", "XHIGH"): 0.80, ("4-hydrogen", "HIGH"): 0.55,
        ("4-hydrogen", "MED"): 0.35, ("4-hydrogen", "LOW"): 0.20,
    }
    DEFAULT_TURNS_PER_BATCH: Dict[str, float] = {
        "XHIGH": 1.35, "HIGH": 1.25, "MED": 1.15, "LOW": 1.05,
    }

    def __init__(
        self, paths: Optional[Any] = None, clock_fn: Optional[Callable[[], float]] = None
    ) -> None:
        """Bind Paths and injectable UTC epoch clock."""
        self.paths: Any = paths if paths is not None else qs.Paths()
        self.clock_fn: Callable[[], float] = clock_fn if clock_fn is not None else time.time

    @classmethod
    def calibrationPath(cls, paths: Any) -> Path:
        """Return canonical gitignored qs/data/quota_calibration.json path."""
        return paths.dataDir() / cls.CALIBRATION_FILENAME

    @classmethod
    def loadTierConfig(cls, projects_root: Optional[Path] = None) -> Dict[str, Any]:
        """Read tracked config/model_tiers.json with built-in tier defaults."""
        fallback: Dict[str, Any] = {
            "ladder": ["frontier", "standard", "mechanical", "fast"],
            "tier_defaults": {
                "frontier": {"model": "4 Carbon", "slug": "4-carbon", "gear": "HIGH"},
                "standard": {"model": "4 Neon", "slug": "4-neon", "gear": "HIGH"},
                "mechanical": {"model": "4 Neon", "slug": "4-neon", "gear": "MED"},
                "fast": {"model": "4 Hydrogen", "slug": "4-hydrogen", "gear": "LOW"},
            },
            "gear_to_tier": {
                "XHIGH": "frontier", "HIGH": "standard", "MED": "mechanical",
                "LOW": "fast", "NONE": "fast",
            },
        }
        if projects_root is None:
            return fallback
        cfg_p = Path(projects_root) / "config" / "model_tiers.json"
        if not cfg_p.is_file():
            return fallback
        try:
            raw = json.loads(cfg_p.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return fallback
        return dict(raw) if isinstance(raw, Mapping) else fallback

    @classmethod
    def normModelGear(
        cls, raw_model: Optional[str] = None, raw_gear: Optional[str] = None,
        raw_tier: Optional[str] = None, tier_cfg: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, str]:
        """Normalize raw model, gear, and tier to canonical 3-model x 4-gear."""
        cfg = tier_cfg if isinstance(tier_cfg, Mapping) else cls.loadTierConfig()
        t_defs, g_map = cfg.get("tier_defaults") or {}, cfg.get("gear_to_tier") or {}
        gear_up = str(raw_gear or "").strip().upper()
        tier_low = str(raw_tier or "").strip().lower()
        if tier_low not in t_defs:
            tier_low = str(g_map.get(gear_up) or "mechanical").lower()
        t_entry = t_defs.get(tier_low) or t_defs.get("mechanical") or {}
        eff_gear = gear_up if gear_up in cls.TARGET_GEARS else str(t_entry.get("gear") or "MED").upper()
        eff_gear = eff_gear if eff_gear in cls.TARGET_GEARS else "LOW"
        tok = str(raw_model or "").strip().lower()
        matched: Optional[Tuple[str, str, str]] = None
        for key, idx in (("carbon", 0), ("neon", 1), ("hydrogen", 2)):
            if key in tok:
                matched = cls.TARGET_MODELS[idx]
                break
        if matched is None:
            fb_slug = str(t_entry.get("slug") or "4-neon").lower()
            matched = next((s for s in cls.TARGET_MODELS if s[1] == fb_slug), cls.TARGET_MODELS[1])
        return {
            "model": matched[0], "picker_slug": matched[1], "model_slug": matched[2],
            "gear": eff_gear, "tier": cls._resolveCanonicalTier(matched[1], eff_gear, tier_low),
        }

    @staticmethod
    def _resolveCanonicalTier(picker_slug: str, gear: str, hint_tier: str) -> str:
        """Map (picker_slug, gear) onto the four-tier capability ladder."""
        if picker_slug == "4-carbon":
            return "frontier" if gear in ("XHIGH", "HIGH") else "standard"
        if picker_slug == "4-neon":
            return "standard" if gear in ("XHIGH", "HIGH") else "mechanical"
        return "fast" if picker_slug == "4-hydrogen" else (hint_tier or "mechanical")

    @staticmethod
    def _coercePct(val: Any, allow_zero: bool = True) -> Optional[float]:
        """Parse a finite percentage in [0, 100] or (0, 100] safely."""
        if val is None or isinstance(val, bool):
            return None
        try:
            num = float(str(val).strip().rstrip("%"))
        except (ValueError, TypeError):
            return None
        if not math.isfinite(num) or num > 100.0 or num < 0.0 or (not allow_zero and num <= 0.0):
            return None
        return round(num, 4)

    @classmethod
    def extractUsageObs(
        cls, turn: Any, extra_meta: Optional[Mapping[str, Any]] = None
    ) -> Dict[str, Optional[float]]:
        """Extract 5-hour usage percentage snapshots or deltas from metadata."""
        tel = getattr(getattr(turn, "response", None), "telemetry", None)
        sources = [s for s in (tel, extra_meta) if isinstance(s, Mapping)]
        u_pct = b_pct = a_pct = d_pct = None
        for src in sources:
            for k in ("usage_pct", "five_hour_usage_pct", "quota_usage_pct", "window_usage_pct"):
                u_pct = u_pct if u_pct is not None else cls._coercePct(src.get(k), True)
            for k in ("usage_before_pct", "quota_before_pct"):
                b_pct = b_pct if b_pct is not None else cls._coercePct(src.get(k), True)
            for k in ("usage_after_pct", "quota_after_pct"):
                a_pct = a_pct if a_pct is not None else cls._coercePct(src.get(k), True)
            for k in ("usage_delta_pct", "quota_delta_pct"):
                d_pct = d_pct if d_pct is not None else cls._coercePct(src.get(k), False)
        u_pct = a_pct if (u_pct is None and a_pct is not None) else u_pct
        if d_pct is None and b_pct is not None and a_pct is not None and a_pct > b_pct:
            d_pct = round(a_pct - b_pct, 4)
        return {
            "usage_pct": u_pct, "usage_before_pct": b_pct,
            "usage_after_pct": a_pct, "usage_delta_pct": d_pct,
        }

    @classmethod
    def correlateDeltas(
        cls, turn_records: Sequence[Mapping[str, Any]], window_hours: float = DEFAULT_WINDOW_HOURS
    ) -> List[Dict[str, Any]]:
        """Correlate consecutive within-window 5h usage readings into turn burn."""
        win_sec = max(60.0, float(window_hours) * 3600.0)
        ordered = sorted(
            (dict(r) for r in turn_records if float(r.get("timestamp_epoch") or 0.0) > 0.0),
            key=lambda r: (
                str(r.get("account") or ""), str(r.get("picker_slug") or ""),
                float(r["timestamp_epoch"]), str(r.get("chat_id") or ""), int(r.get("turn_index") or 0),
            ),
        )
        streams: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
        for rec in ordered:
            streams.setdefault((str(rec.get("account") or ""), str(rec.get("picker_slug") or "")), []).append(rec)
        return [s for grp in streams.values() for s in cls._correlateStream(grp, win_sec)]

    @classmethod
    def _correlateStream(cls, group: Sequence[Dict[str, Any]], win_sec: float) -> List[Dict[str, Any]]:
        """Attribute direct and interval usage deltas across one model stream."""
        burns: List[Optional[float]] = [cls._coercePct(r.get("usage_delta_pct"), False) for r in group]
        prev_idx: Optional[int] = None
        prev_pct: Optional[float] = None
        prev_ep = 0.0
        for idx, rec in enumerate(group):
            cur_pct = cls._coercePct(rec.get("usage_pct"), True)
            if cur_pct is None:
                continue
            cur_ep = float(rec["timestamp_epoch"])
            if prev_idx is not None and prev_pct is not None and 0.0 < (cur_ep - prev_ep) <= win_sec and cur_pct > prev_pct:
                span = range(prev_idx + 1, idx + 1)
                rem = cur_pct - prev_pct - sum(burns[k] or 0.0 for k in span)
                unattr = [k for k in span if burns[k] is None]
                if rem > 1e-6 and unattr:
                    tok_sum = float(sum(max(1, int(group[k].get("calibrated_tokens") or 1)) for k in unattr))
                    for k in unattr:
                        burns[k] = round(rem * (max(1, int(group[k].get("calibrated_tokens") or 1)) / tok_sum), 4)
            prev_idx, prev_pct, prev_ep = idx, cur_pct, cur_ep
        out: List[Dict[str, Any]] = []
        for rec, burn in zip(group, burns):
            if burn is not None and burn > 0.0:
                tok = max(1, int(rec.get("calibrated_tokens") or 1))
                out.append({**rec, "burn_pct": round(burn, 4), "pct_per_100k_tokens": round(burn / (tok / 100_000.0), 4)})
        return out

    @staticmethod
    def _loadLedgerMap(projects_root: Path) -> Dict[str, Dict[str, Any]]:
        """Read tasks/data/sprints/*.json read-only keyed by lowercase chat_id."""
        sp_dir = Path(projects_root) / "tasks" / "data" / "sprints"
        if not sp_dir.is_dir():
            return {}
        by_cid: Dict[str, Dict[str, Any]] = {}
        for p in sorted(sp_dir.glob("*.json")):
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                continue
            if not isinstance(raw, Mapping):
                continue
            cands = [str(raw[k]) for k in ("chat_id", "chat_scope") if raw.get(k)]
            cands.extend(str(x) for x in (raw.get("chat_ids") or ()))
            cands.extend(str(b["chat_scope"]) for b in (raw.get("batches") or ()) if isinstance(b, Mapping) and b.get("chat_scope"))
            for token in cands:
                m = _SCOPE_CID_RE.search(token.strip())
                cid = (m.group(1) if m else token.strip()).lower()
                if cid:
                    by_cid[cid] = dict(raw)
        return by_cid

    def _loadSprintChats(
        self, accounts: Sequence[str], start_ymd: str, end_ymd: str,
        ledger_map: Mapping[str, Dict[str, Any]], dedup_cross: bool, rep: Any = None,
    ) -> List[Tuple[str, Any]]:
        """Pre-filter warm sprint headers and hydrate with bounded progress."""
        s_buf = (datetime.date.fromisoformat(start_ymd) - datetime.timedelta(days=2)).isoformat()
        e_buf = (datetime.date.fromisoformat(end_ymd) + datetime.timedelta(days=2)).isoformat()
        raw_hdrs = catalog.HeaderCache.loadHeaders(
            self.paths, accounts, dedup_cross_account=False, progress=rep
        )
        matched_hdrs: List[Mapping[str, Any]] = []
        for hdr in raw_hdrs:
            if qs.ProviderSpec.normalize(hdr.get("provider")) != "gemini":
                continue
            cid = str(hdr.get("chat_id") or "").lower()
            is_sp = hdr.get("archetype") == "sprint" or bool(hdr.get("sprint_id")) or cid in ledger_map
            if not is_sp:
                continue
            f_ymd, l_ymd = str(hdr.get("first_date_ymd") or ""), str(hdr.get("date_ymd") or "")
            if f_ymd not in ("", "0000-00-00") and l_ymd not in ("", "0000-00-00") and (l_ymd < s_buf or f_ymd > e_buf):
                continue
            matched_hdrs.append(hdr)
        total = len(matched_hdrs)
        step_ev = 1 if total <= 8 else max(2, (total + 5) // 6)
        if rep is not None and total == 0:
            rep.emitStep("calib", "Hydrating sprint chats (0 matched)", current=0, total=0)
        q_rep = QuotaReporter(paths=self.paths, clock_fn=self.clock_fn)
        grouped: Dict[str, List[Tuple[str, Any]]] = {}
        for idx, hdr in enumerate(matched_hdrs, start=1):
            acct, raw_cid = str(hdr["account"]), str(hdr["chat_id"])
            chat = q_rep._hydrateChatPair(acct, raw_cid)
            if chat is not None:
                key = raw_cid.lower() if dedup_cross else f"{acct}:{raw_cid.lower()}"
                grouped.setdefault(key, []).append((acct, chat))
            if rep is not None:
                rep.emitStep("calib", f"Hydrating sprint chats ({raw_cid[ : 8]})", current=idx, total=total, every=step_ev)
        return q_rep._mergeGroupedChats(grouped)

    @staticmethod
    def _extractSpecMap(chat: Any, ledger: Optional[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
        """Collect BatchSpec dictionaries from SPRINT blocks and sprint ledger."""
        specs = {
            str(b["id"]).strip().lower(): dict(b)
            for b in ((ledger or {}).get("batches") or ())
            if isinstance(b, Mapping) and b.get("id")
        }
        for turn in getattr(chat, "turns", ()) or ():
            r_md = str(getattr(getattr(turn, "response", None), "markdown", "") or "")
            if "[SPRINT]" in r_md:
                for b in digest.FailureDigestor.extractManifest(r_md)[1]:
                    if isinstance(b, Mapping) and b.get("id"):
                        bid = str(b["id"]).strip().lower()
                        specs[bid] = {**specs.get(bid, {}), **dict(b)}
        return specs

    @classmethod
    def _extractChatRecords(
        cls, acct: str, chat: Any, enriched: Sequence[Mapping[str, Any]],
        bounds: Mapping[str, Any], ledger: Optional[Mapping[str, Any]], tier_cfg: Mapping[str, Any],
    ) -> List[Dict[str, Any]]:
        """Project one sprint chat's enriched turns into model-gear records."""
        spec_map = cls._extractSpecMap(chat, ledger)
        sid = str((ledger or {}).get("sprint_id") or getattr(chat, "sprint_id", "") or chat.chat_id[:8])
        active_bid: Optional[str] = None
        seen_bids: set[str] = set()
        records: List[Dict[str, Any]] = []
        for turn, er in zip(chat.turns, enriched):
            p_md = str(getattr(getattr(turn, "prompt", None), "markdown", "") or "")
            r_md = str(getattr(getattr(turn, "response", None), "markdown", "") or "")
            m_start, m_rep = _BATCH_START_RE.search(p_md), _REPAIR_BATCH_RE.search(p_md)
            active_bid = m_start.group(1).strip() if m_start else active_bid
            cur_bid = (m_rep.group(1).strip() if m_rep else None) or active_bid
            if not QuotaReporter._turnInBounds(er, bounds):
                continue
            chans = {str(c).upper() for c in (getattr(turn.response, "capture_channels", None) or ())}
            is_setup = bool(not m_start and not m_rep and (chans & _SETUP_CHAN_SET) and not (chans & _WRITE_CHAN_SET))
            eff_bid = None if is_setup else (cur_bid or (f"T{er['turn_index']}" if chans & _WRITE_CHAN_SET else None))
            b_spec = spec_map.get(eff_bid.lower(), {}) if eff_bid else {}
            raw_mod = cls._resolveTurnRawModel(turn, er, b_spec, ledger, r_md)
            if qs.ProviderSpec.isLocalFarmModel(raw_mod):
                continue
            raw_gear = er.get("gear") if er.get("gear") != "NONE" else (b_spec.get("gear") or "NONE")
            mg = cls.normModelGear(raw_mod, raw_gear, b_spec.get("tier") or (ledger or {}).get("tier"), tier_cfg)
            first_b = bool(eff_bid and eff_bid.lower() not in seen_bids)
            if eff_bid:
                seen_bids.add(eff_bid.lower())
            cal_tok = int(er.get("cumulative_input_tokens") or er.get("total_tokens") or 0) + int(
                er.get("calibrated_output_tokens") or er.get("response_tokens") or 0
            )
            records.append({
                "account": acct, "chat_id": str(chat.chat_id), "sprint_id": sid,
                "batch_id": eff_bid, "is_batch_turn": bool(eff_bid),
                "turn_index": int(er.get("turn_index") or 0),
                "timestamp_epoch": float(er.get("timestamp_epoch") or 0.0),
                "date_ymd": str(er.get("date_ymd") or ""),
                "calibrated_tokens": max(1, cal_tok), "visible_tokens": int(er.get("total_tokens") or 0),
                **mg, **cls.extractUsageObs(turn, b_spec if first_b else None),
            })
        return records

    @staticmethod
    def _resolveTurnRawModel(
        turn: Any, er: Mapping[str, Any], b_spec: Mapping[str, Any],
        ledger: Optional[Mapping[str, Any]], r_md: str,
    ) -> str:
        """Resolve best raw model identifier from turn, telemetry, or batch."""
        tel = getattr(turn.response, "telemetry", None)
        tel_mod = (tel.get("model") or tel.get("model_slug")) if isinstance(tel, Mapping) else None
        for cand in (getattr(turn, "model_slug", None), tel_mod, er.get("model_slug"), qs.ProviderSpec.inferModelFromText(r_md)):
            s = str(cand or "").strip()
            if s and "unverified" not in s.lower():
                return s
        return str(b_spec.get("model") or (ledger or {}).get("model") or "")

    @staticmethod
    def _percentile(samples: Sequence[float], pct: float) -> float:
        """Compute deterministic linear-interpolated percentile over samples."""
        if not samples:
            return 0.0
        ordered = sorted(float(x) for x in samples)
        pos = (max(0.0, min(100.0, float(pct))) / 100.0) * (len(ordered) - 1)
        lo = int(math.floor(pos))
        hi = min(len(ordered) - 1, lo + 1)
        return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)

    @classmethod
    def _buildCell(
        cls, model_spec: Tuple[str, str, str], gear: str, turn_recs: Sequence[Mapping[str, Any]],
        delta_recs: Sequence[Mapping[str, Any]], peak_5h_tokens: int, cap_pct: float,
    ) -> Dict[str, Any]:
        """Compile calibrated per-turn and per-batch burn metrics for one cell."""
        m_label, p_slug, m_slug = model_spec
        tier = cls._resolveCanonicalTier(p_slug, gear, "mechanical")
        b_turns = [r for r in turn_recs if r.get("is_batch_turn")]
        eff_turns = b_turns if b_turns else list(turn_recs)
        batches: Dict[Tuple[str, str], int] = {}
        for r in b_turns:
            b_key = (str(r["chat_id"]), str(r["batch_id"]).lower())
            batches[b_key] = batches.get(b_key, 0) + 1
        b_cnt, t_cnt = len(batches), len(eff_turns)
        cum_tok = sum(int(r["calibrated_tokens"]) for r in eff_turns)
        mean_tpb = round(sum(batches.values()) / float(b_cnt), 3) if b_cnt > 0 else (1.0 if t_cnt > 0 else cls.DEFAULT_TURNS_PER_BATCH[gear])
        b_deltas = [d for d in delta_recs if d.get("is_batch_turn")] or list(delta_recs)
        if b_deltas:
            basis, burns = "empirical_delta", [float(d["burn_pct"]) for d in b_deltas]
            pct_100k = statistics.median(float(d["pct_per_100k_tokens"]) for d in b_deltas)
            pct_turn, p75_turn = statistics.median(burns), cls._percentile(burns, 75.0)
        elif t_cnt > 0:
            basis = "peak_window_proxy"
            eff_cap = max(int(peak_5h_tokens), cls.MODEL_5H_FLOOR_TOKENS[p_slug])
            pct_100k = (100_000.0 / float(eff_cap)) * 100.0 * cls.GEAR_BURN_WEIGHT[gear]
            burns = [(int(r["calibrated_tokens"]) / 100_000.0) * pct_100k for r in eff_turns]
            pct_turn, p75_turn = statistics.median(burns), cls._percentile(burns, 75.0)
        else:
            basis = "tier_prior"
            pct_100k = (100_000.0 / float(cls.MODEL_5H_FLOOR_TOKENS[p_slug])) * 100.0 * cls.GEAR_BURN_WEIGHT[gear]
            pct_turn = cls.PRIOR_PCT_PER_TURN[(p_slug, gear)]
            p75_turn = round(pct_turn * 1.25, 4)
        pt_r = round(max(0.01, pct_turn), 4)
        p75t_r = round(max(pt_r, p75_turn), 4)
        pb_r = round(max(0.01, pt_r * mean_tpb), 4)
        p75b_r = round(max(pb_r, p75t_r * mean_tpb), 4)
        m_tok_t = int(round(cum_tok / float(t_cnt))) if t_cnt > 0 else 0
        return {
            "model": m_label, "picker_slug": p_slug, "model_slug": m_slug, "gear": gear, "tier": tier,
            "sprint_count": len({str(r["chat_id"]) for r in eff_turns}), "batch_count": b_cnt,
            "turn_count": t_cnt, "delta_samples": len(b_deltas), "cumulative_tokens": cum_tok,
            "mean_tokens_per_turn": m_tok_t, "mean_tokens_per_batch": int(round(m_tok_t * mean_tpb)) if t_cnt > 0 else 0,
            "mean_turns_per_batch": round(mean_tpb, 3), "usage_pct_per_turn": round(pt_r, 3),
            "p75_usage_pct_per_turn": round(p75t_r, 3), "usage_pct_per_100k_tokens": round(max(0.001, pct_100k), 4),
            "usage_pct_per_batch": round(pb_r, 3), "p75_usage_pct_per_batch": round(p75b_r, 3),
            "batches_to_80pct_cap": round(float(cap_pct) / pb_r, 2),
            "max_batches_to_80pct_cap": max(1, int(math.floor(float(cap_pct) / pb_r))),
            "turns_to_80pct_cap": max(1, int(math.floor(float(cap_pct) / pt_r))),
            "calibration_basis": basis,
        }

    @classmethod
    def _peakModelTokens(cls, turn_records: Sequence[Mapping[str, Any]], window_hours: float) -> Dict[str, int]:
        """Compute peak 5-hour rolling calibrated token volume per model slug."""
        peaks: Dict[str, int] = {spec[1]: 0 for spec in cls.TARGET_MODELS}
        for _lbl, p_slug, _mslug in cls.TARGET_MODELS:
            rows = [
                {
                    "timestamp_epoch": r["timestamp_epoch"], "chat_id": r["chat_id"],
                    "turn_index": r["turn_index"], "gear": r["gear"] if r["gear"] in QuotaReporter.GEARS else "NONE",
                    "prompt_tokens": int(r["calibrated_tokens"]), "attachment_tokens": 0,
                    "thinking_tokens": 0, "response_tokens": 0, "total_tokens": int(r["calibrated_tokens"]),
                }
                for r in turn_records if r.get("picker_slug") == p_slug and float(r.get("timestamp_epoch") or 0.0) > 0.0
            ]
            wins = QuotaReporter.peakWindows(rows, window_hours=window_hours, top_windows=1)
            peaks[p_slug] = int(wins[0].get("total_tokens") or 0) if wins else 0
        return peaks

    def calibrate(
        self, account: Optional[str] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None,
        days: float = DEFAULT_DAYS, window_hours: float = DEFAULT_WINDOW_HOURS,
        cap_pct: float = DEFAULT_DRAIN_CAP_PCT, output_path: Optional[str | Path] = None,
        write_output: bool = True, progress: Any = None,
    ) -> Dict[str, Any]:
        """Calibrate per-tier 5-hour quota burn and persist calibration JSON."""
        if float(window_hours) <= 0.0 or not (0.0 < float(cap_pct) <= 100.0):
            raise ValueError(f"Invalid window_hours={window_hours!r} or cap_pct={cap_pct!r}.")
        rep = takeout.ProgressReporter.coerce(progress, use_scoped_default=False)
        if rep is not None:
            rep.emitStep("calib", "Scanning sprint ledgers and catalog headers")
        bounds = QuotaReporter.timeBounds(since_ymd=since_ymd, until_ymd=until_ymd, days=days, now_epoch=self.clock_fn())
        tier_cfg = self.loadTierConfig(self.paths.projects_root)
        accounts = catalog.ChatCatalog.discoverAccounts(self.paths, account=account)
        ledger_map = self._loadLedgerMap(self.paths.projects_root)
        chats = self._loadSprintChats(accounts, bounds["start_ymd"], bounds["end_ymd"], ledger_map, account is None, rep=rep)
        samples = [t for _a, c in chats for t in c.turns if float(t.timestamp_epoch or 0.0) > 0.0]
        cal = CostCalibrator(default_tok_per_sec=float(CostCalibrator.calibrateRate(samples)["tok_per_sec"]))
        turn_recs: List[Dict[str, Any]] = []
        total_c = len(chats)
        step_ev = 1 if total_c <= 8 else max(2, (total_c + 5) // 6)
        for idx, (acct, chat) in enumerate(chats, start=1):
            base = [QuotaReporter.turnTelemetry(t, account=acct, provider=chat.provider) for t in chat.turns]
            turn_recs.extend(
                self._extractChatRecords(acct, chat, cal.enrichTurns(chat, base), bounds, ledger_map.get(chat.chat_id.lower()), tier_cfg)
            )
            if rep is not None:
                rep.emitStep("calib", f"Replaying sprint token burn ({chat.chat_id[ : 8]})", current=idx, total=total_c, every=step_ev)
        report = self._assemblePayload(accounts, bounds, chats, turn_recs, tier_cfg, float(window_hours), float(cap_pct))
        out_file = Path(output_path).expanduser().resolve() if output_path is not None else self.calibrationPath(self.paths).resolve()
        out_rel = self.paths.lexicalRel(out_file)
        report["output_rel_path"] = out_rel
        if write_output:
            if rep is not None:
                rep.emitStep("calib", f"Writing {out_rel} ({len(chats)} sprints)")
            out_file.parent.mkdir(parents=True, exist_ok=True)
            workspace.AtomicFileWriter.write_text_atomic(out_file, json.dumps(report, indent=2, ensure_ascii=False) + "\n")
        return report

    def _assemblePayload(
        self, accounts: Sequence[str], bounds: Mapping[str, Any], chats: Sequence[Tuple[str, Any]],
        turn_recs: Sequence[Mapping[str, Any]], tier_cfg: Mapping[str, Any], win_h: float, cap_pct: float,
    ) -> Dict[str, Any]:
        """Assemble cells, models, by_slug_gear, and 4-tier ladder dictionary."""
        deltas = self.correlateDeltas(turn_recs, window_hours=win_h)
        peaks = self._peakModelTokens(turn_recs, window_hours=win_h)
        cells: List[Dict[str, Any]] = []
        models_map: Dict[str, Dict[str, Dict[str, Any]]] = {}
        slug_gear_map: Dict[str, Dict[str, Any]] = {}
        for spec in self.TARGET_MODELS:
            models_map[spec[0]] = {}
            for gear in self.TARGET_GEARS:
                c_turns = [r for r in turn_recs if r["picker_slug"] == spec[1] and r["gear"] == gear]
                c_deltas = [d for d in deltas if d["picker_slug"] == spec[1] and d["gear"] == gear]
                cell = self._buildCell(spec, gear, c_turns, c_deltas, peaks[spec[1]], cap_pct)
                cells.append(cell)
                models_map[spec[0]][gear] = cell
                slug_gear_map[f"{spec[1]}:{gear}"] = cell
        t_defs = tier_cfg.get("tier_defaults") or {}
        tiers_map: Dict[str, Dict[str, Any]] = {}
        for t_name in ("frontier", "standard", "mechanical", "fast"):
            td = t_defs.get(t_name) or {}
            mg = self.normModelGear(td.get("model"), td.get("gear"), t_name, tier_cfg)
            tiers_map[t_name] = {**slug_gear_map[f"{mg['picker_slug']}:{mg['gear']}"], "tier": t_name}
        setup_pct = round(tiers_map["fast"]["usage_pct_per_turn"] + tiers_map["frontier"]["usage_pct_per_turn"], 3)
        b_keys = {(r["chat_id"], str(r["batch_id"]).lower()) for r in turn_recs if r.get("is_batch_turn")}
        gen_iso = datetime.datetime.fromtimestamp(self.clock_fn(), tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {
            "schema_version": self.SCHEMA_VERSION, "generated_at": gen_iso, "accounts": list(accounts),
            "window_hours": win_h, "drain_cap_pct": cap_pct, "bounds": dict(bounds),
            "sprint_count": len(chats), "batch_count": len(b_keys),
            "batch_turn_count": sum(1 for r in turn_recs if r.get("is_batch_turn")),
            "total_turn_count": len(turn_recs), "delta_sample_count": len(deltas),
            "peak_5h_tokens_by_model": peaks, "setup_overhead_pct": setup_pct,
            "tiers": tiers_map, "models": models_map, "by_slug_gear": slug_gear_map, "cells": cells,
        }

    @classmethod
    def estimateDrain(
        cls, report: Mapping[str, Any], batches: Any, tier: str = "mechanical",
        model: Optional[str] = None, gear: Optional[str] = None, current_usage_pct: float = 0.0,
        cap_pct: Optional[float] = None, include_setup: bool = False,
    ) -> Dict[str, Any]:
        """Estimate 5-hour quota burn and 80%-cap drain readiness for batches."""
        eff_cap = float(cap_pct if cap_pct is not None else report.get("drain_cap_pct") or 80.0)
        cur_pct = max(0.0, float(current_usage_pct))
        spec_list = (
            [{"tier": tier, "model": model, "gear": gear} for _ in range(max(0, batches))]
            if isinstance(batches, int)
            else [dict(b) if isinstance(b, Mapping) else {} for b in (batches or ())]
        )
        slug_map, tiers_map = report.get("by_slug_gear") or {}, report.get("tiers") or {}
        burn_sum = float(report.get("setup_overhead_pct") or 0.0) if include_setup else 0.0
        p75_sum, unit_burns = burn_sum, []
        for item in spec_list:
            b_tier = str(item.get("tier") or tier or "mechanical").lower()
            if not item.get("model") and not item.get("gear") and b_tier in tiers_map:
                cell = tiers_map[b_tier]
            else:
                mg = cls.normModelGear(item.get("model") or model, item.get("gear") or gear, b_tier)
                cell = slug_map.get(f"{mg['picker_slug']}:{mg['gear']}") or tiers_map.get(b_tier) or {}
            b_pct = float(cell.get("usage_pct_per_batch") or 1.0)
            burn_sum += b_pct
            p75_sum += float(cell.get("p75_usage_pct_per_batch") or b_pct)
            unit_burns.append(b_pct)
        proj_pct, headroom = round(cur_pct + burn_sum, 3), round(max(0.0, eff_cap - cur_pct), 3)
        avg_u = (sum(unit_burns) / len(unit_burns)) if unit_burns else float((tiers_map.get(tier) or {}).get("usage_pct_per_batch") or 1.0)
        return {
            "batch_count": len(spec_list), "current_usage_pct": round(cur_pct, 3),
            "drain_cap_pct": round(eff_cap, 3), "headroom_pct": headroom,
            "estimated_burn_pct": round(burn_sum, 3), "p75_estimated_burn_pct": round(p75_sum, 3),
            "projected_usage_pct": proj_pct, "p75_projected_usage_pct": round(cur_pct + p75_sum, 3),
            "max_additional_batches": int(math.floor(headroom / max(0.01, avg_u))),
            "can_drain_to_completion": bool(proj_pct <= eff_cap + 1e-6),
        }

    @staticmethod
    def _fmtCnt(val: int) -> str:
        """Format an integer count into <=4 ASCII characters."""
        n = max(0, int(val))
        return str(n) if n <= 9999 else f"{n / 1000.0 :.1f}k"[:4]

    @staticmethod
    def _fmtCap(val: float) -> str:
        """Format batches_to_80pct_cap into <=4 ASCII characters."""
        v = max(0.0, float(val))
        return "999+" if v >= 999.5 else (f"{v :4.0f}" if v >= 100.0 else f"{v :4.1f}")

    @classmethod
    def formatTable(cls, report: Mapping[str, Any]) -> str:
        """Render aligned <=80-col zero-backtick per-tier 5-hour burn tables."""
        bnd = report.get("bounds") or {}
        cap, win_h = float(report.get("drain_cap_pct") or 80.0), float(report.get("window_hours") or 5.0)
        lines: List[str] = [
            f"# Empirical {win_h :.0f}h Quota Burn Calibration ({cap :.0f}% Drain Cap)", "",
            f"- Window: {bnd.get('start_ymd', '?')} .. {bnd.get('end_ymd', '?')} | "
            f"Sprints: {int(report.get('sprint_count') or 0)} | Batches: {int(report.get('batch_count') or 0)} | "
            f"Deltas: {int(report.get('delta_sample_count') or 0)}", "",
            "Tier       | Default Route    | Bat | Turn | %/Trn | %/Bat | 80%Cap | Basis",
            "-----------+------------------+-----+------+-------+-------+--------+------",
        ]
        tiers_map = report.get("tiers") or {}
        for t_name in ("frontier", "standard", "mechanical", "fast"):
            c = tiers_map.get(t_name)
            if isinstance(c, Mapping):
                route = f"{c['model']} {c['gear']}"[:16]
                b_s, t_s = cls._fmtCnt(int(c.get("batch_count") or 0))[:3], cls._fmtCnt(int(c.get("turn_count") or 0))
                cap_s = f"{min(999.9, float(c.get('batches_to_80pct_cap') or 0.0)) :6.1f}"
                bs = cls.BASIS_SHORT.get(str(c.get("calibration_basis") or ""), "prior")
                lines.append(
                    f"{t_name[:10] :10s} | {route :16s} | {b_s :>3s} | {t_s :>4s} | "
                    f"{float(c['usage_pct_per_turn']) :5.2f} | {float(c['usage_pct_per_batch']) :5.2f} | {cap_s :>6s} | {bs :5s}"
                )
        lines.extend([
            "", "Model      | Gear  | Tier  | Bat | Turn | CumTok | %/Trn | %/Bat | 80%B | Basis",
            "-----------+-------+-------+-----+------+--------+-------+-------+------+------",
        ])
        for c in report.get("cells") or ():
            ts = cls.TIER_SHORT.get(str(c.get("tier") or ""), "mech")
            bs = cls.BASIS_SHORT.get(str(c.get("calibration_basis") or ""), "prior")
            b_s, t_s = cls._fmtCnt(int(c.get("batch_count") or 0))[:3], cls._fmtCnt(int(c.get("turn_count") or 0))
            tok_s = QuotaFormatter.fmtTok(int(c.get("cumulative_tokens") or 0))
            cp_s = cls._fmtCap(float(c.get("batches_to_80pct_cap") or 0.0))
            lines.append(
                f"{str(c['model'])[:10] :10s} | {str(c['gear'])[:5] :5s} | {ts :5s} | {b_s :>3s} | {t_s :>4s} | "
                f"{tok_s :>6s} | {float(c['usage_pct_per_turn']) :5.2f} | {float(c['usage_pct_per_batch']) :5.2f} | {cp_s :>4s} | {bs :5s}"
            )
        return "\n".join(ln.replace("\x60", "").replace("\x24", "USD ").replace("\u2014", "--")[:80] for ln in lines) + "\n"

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register zero-CWD calibrate-quota subcommand on qs_takeout.py."""
        p_cal = sub.add_parser("calibrate-quota", help="Calibrate per-tier 5-hour quota burn and write quota_calibration.json.")
        p_cal.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_cal.add_argument("--since", default=None, metavar="YYYY-MM-DD")
        p_cal.add_argument("--until", default=None, metavar="YYYY-MM-DD")
        p_cal.add_argument("--days", type=float, default=cls.DEFAULT_DAYS, metavar="DAYS")
        p_cal.add_argument("--window-hours", type=float, default=cls.DEFAULT_WINDOW_HOURS, metavar="HOURS")
        p_cal.add_argument("--cap-pct", type=float, default=cls.DEFAULT_DRAIN_CAP_PCT, metavar="PCT")
        p_cal.add_argument("-o", "--output", default=None, metavar="PATH")
        p_cal.add_argument("--dry-run", action="store_true")
        p_cal.add_argument("-q", "--quiet", action="store_true")
        p_cal.add_argument("--json", action="store_true", dest="as_json")
        return p_cal

    @classmethod
    def runCli(
        cls, paths: Any, args: argparse.Namespace, clock_fn: Optional[Callable[[], float]] = None
    ) -> int:
        """Execute qs_takeout.py calibrate-quota and emit <=80-col receipts."""
        as_json, quiet = bool(getattr(args, "as_json", False)), bool(getattr(args, "quiet", False))
        dry_run = bool(getattr(args, "dry_run", False))
        rep = takeout.ProgressReporter.forStdout(stage="calib", enabled=(not as_json and not quiet))
        try:
            res = cls(paths=paths, clock_fn=clock_fn).calibrate(
                account=getattr(args, "account", None), since_ymd=getattr(args, "since", None),
                until_ymd=getattr(args, "until", None), days=float(getattr(args, "days", cls.DEFAULT_DAYS)),
                window_hours=float(getattr(args, "window_hours", cls.DEFAULT_WINDOW_HOURS)),
                cap_pct=float(getattr(args, "cap_pct", cls.DEFAULT_DRAIN_CAP_PCT)),
                output_path=getattr(args, "output", None), write_output=(not dry_run), progress=rep,
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        if as_json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        print(cls.formatTable(res).rstrip())
        if not dry_run and res.get("output_rel_path"):
            print(f"  Output: {res['output_rel_path']}")
        return 0


def _bindQuotaCalibAliases() -> None:
    """Bind legacy snake_case method descriptors onto SprintQuotaCalibrator."""
    for alias, target in (
        ("calibration_path", "calibrationPath"),
        ("load_tier_config", "loadTierConfig"),
        ("norm_model_gear", "normModelGear"),
        ("extract_usage_obs", "extractUsageObs"),
        ("correlate_deltas", "correlateDeltas"),
        ("estimate_drain", "estimateDrain"),
        ("format_table", "formatTable"),
        ("configure_parser", "configureParser"),
        ("run_cli", "runCli"),
    ):
        setattr(SprintQuotaCalibrator, alias, SprintQuotaCalibrator.__dict__[target])


_bindQuotaCalibAliases()
