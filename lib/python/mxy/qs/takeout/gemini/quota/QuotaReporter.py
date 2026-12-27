"""Offline 5-hour rolling quota, per-chat AI Studio cost, and ROI analyzer."""

import argparse
import datetime
import json
import math
from pathlib import Path
import sys
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .CostCalibrator import CostCalibrator
from .QuotaFormatter import QuotaFormatter
from .QuotaGraphRenderer import QuotaGraphRenderer
from mxy import qs  # Paths, ProviderSpec
from mxy.core import workspace  # AtomicFileWriter, GeminiTokenCounter
from mxy.qs.takeout.gemini import catalog, digest, model, store  # ChatCatalog, HeaderCache, DigestBundler, Prompt, ChatSyncAuditor, IntermediaryStore


class QuotaReporter:
    """Computes rolling windows, per-chat and per-turn API USD, and tier ROI."""

    GEARS: Tuple[str, ...] = ("XHIGH", "HIGH", "MED", "LOW", "NONE")
    PROVIDERS: Tuple[str, ...] = qs.ProviderSpec.VALID_PROVIDERS
    DEFAULT_DAYS: float = 14.0
    DEFAULT_WINDOW_HOURS: float = 5.0
    DEFAULT_TOP_WINDOWS: int = 10
    DEFAULT_TOP_CHATS: int = 20
    BILLING_MONTH_DAYS: float = 30.0
    DEFAULT_INPUT_USD_PER_MTOK: float = 2.00
    DEFAULT_OUTPUT_USD_PER_MTOK: float = 12.00
    DEFAULT_TIER_USD_LIST: Tuple[float, ...] = (20.0, 99.0, 199.0)
    IMAGE_FLAT_TOKENS: int = 258
    IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"})
    CODE_EXTS = frozenset({
        ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".json", ".jsonl",
        ".html", ".css", ".sh", ".sql", ".yaml", ".yml", ".toml", ".xml",
        ".rs", ".go", ".c", ".cpp", ".h", ".el", ".dot",
    })

    def __init__(
        self, paths: Optional[Any] = None, clock_fn: Optional[Callable[[], float]] = None,
        input_usd_per_mtok: float = DEFAULT_INPUT_USD_PER_MTOK,
        output_usd_per_mtok: float = DEFAULT_OUTPUT_USD_PER_MTOK,
        tier_usd_list: Sequence[float] = DEFAULT_TIER_USD_LIST,
    ) -> None:
        """Bind Paths, injectable epoch clock, and API/subscription pricing."""
        self.paths: Any = paths if paths is not None else qs.Paths()
        self.clock_fn: Callable[[], float] = clock_fn if clock_fn is not None else time.time
        self.input_usd_per_mtok: float = float(input_usd_per_mtok)
        self.output_usd_per_mtok: float = float(output_usd_per_mtok)
        self.tier_usd_list: Tuple[float, ...] = tuple(float(x) for x in tier_usd_list)

    @classmethod
    def timeBounds(
        cls, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None,
        days: float = DEFAULT_DAYS, now_epoch: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Resolve canonical UTC epoch and YYYY-MM-DD bounds for queries."""
        norm_since = digest.DigestBundler.normYmdBound(since_ymd)
        norm_until = digest.DigestBundler.normYmdBound(until_ymd)
        now_val = float(now_epoch) if now_epoch is not None else time.time()
        if norm_since is None and float(days) <= 0.0:
            raise ValueError(f"days must be > 0 when --since is omitted; got {days!r}.")
        utc = datetime.timezone.utc
        fmt = lambda ep: datetime.datetime.fromtimestamp(ep, tz=utc).strftime("%Y-%m-%d")
        parse_d = lambda s: datetime.datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=utc)
        if norm_since and norm_until:
            s_dt, u_dt = parse_d(norm_since), parse_d(norm_until)
            if s_dt > u_dt:
                raise ValueError(f"--since ({norm_since}) cannot be after --until ({norm_until}).")
            start_ep, end_ep = s_dt.timestamp(), u_dt.timestamp() + 86400.0
            span_days, use_ymd = float((u_dt.date() - s_dt.date()).days + 1), True
        elif norm_since:
            start_ep = parse_d(norm_since).timestamp()
            end_ep = max(now_val, start_ep + 86400.0)
            norm_until = fmt(end_ep)
            span_days, use_ymd = max(1.0 / 24.0, (end_ep - start_ep) / 86400.0), True
        elif norm_until:
            end_ep, span_days = parse_d(norm_until).timestamp() + 86400.0, float(days)
            start_ep = end_ep - span_days * 86400.0
            norm_since, use_ymd = fmt(start_ep), False
        else:
            end_ep, span_days = now_val, float(days)
            start_ep = end_ep - span_days * 86400.0
            norm_since, norm_until, use_ymd = fmt(start_ep), fmt(end_ep), False
        return {
            "start_epoch": start_ep, "end_epoch": end_ep, "start_ymd": norm_since,
            "end_ymd": norm_until, "span_days": round(span_days, 4), "explicit_ymd": use_ymd,
        }

    @classmethod
    def turnGear(cls, turn: Any) -> str:
        """Resolve normalized thinking gear (HIGH, MED, LOW, or NONE)."""
        for cand in (turn.prompt.prompt_gear, model.Prompt.leadingGear(turn.prompt.markdown)):
            norm = model.Prompt.normGear(cand)
            if norm in cls.GEARS:
                return norm
        tel = turn.response.telemetry if isinstance(turn.response.telemetry, Mapping) else None
        if tel is not None:
            from_tel = model.Prompt.normGear(str(tel.get("prompt_gear") or ""))
            if from_tel in cls.GEARS:
                return from_tel
        return "NONE"

    @classmethod
    def attTokens(cls, attachment: Any) -> int:
        """Estimate deterministic Gemini input tokens for an Attachment."""
        audio_tok = model.ThinkingTokenCalibrator.estimateAudioTokens(attachment)
        if audio_tok is not None:
            return audio_tok
        if attachment.size_bytes is None or int(attachment.size_bytes) <= 0:
            return 0
        ext = model.ThinkingTokenCalibrator.attachmentExt(attachment)
        if ext in cls.IMAGE_EXTS:
            return cls.IMAGE_FLAT_TOKENS
        tok_cls = workspace.GeminiTokenCounter
        div = tok_cls.CODE_BYTES_PER_TOKEN if ext in cls.CODE_EXTS else tok_cls.PROSE_BYTES_PER_TOKEN
        return max(1, int(math.ceil(int(attachment.size_bytes) / div)))

    @classmethod
    def turnTelemetry(cls, turn: Any, account: str = "", provider: Optional[str] = None) -> Dict[str, Any]:
        """Decompose provider, model_slug, tokens, and stream tok/sec."""
        base_p, turn_p = max(0, int(turn.prompt.token_count or 0)), max(0, int(turn.prompt_tokens or 0))
        t_tok, r_tok = max(0, int(turn.thinking_tokens or 0)), max(0, int(turn.response_tokens or 0))
        raw_tot = max(0, int(turn.total_tokens or 0))
        est_att = sum(cls.attTokens(att) for att in turn.prompt.attachments)
        cached_p, cached_tot = max(0, turn_p - base_p), max(0, raw_tot - (turn_p + t_tok + r_tok))
        p_tok = base_p if cached_p > 0 else turn_p
        att_tok = max(cached_p + cached_tot, est_att) if (cached_p > 0 or cached_tot > 0) else est_att
        ep = float(turn.timestamp_epoch or 0.0)
        utc_ymd = datetime.datetime.fromtimestamp(ep, tz=datetime.timezone.utc).strftime("%Y-%m-%d") if ep > 0.0 else "0000-00-00"
        eff_ymd = turn.date_ymd if store.IntermediaryStore.isValidYmd(turn.date_ymd) else utc_ymd
        def_p = qs.ProviderSpec.DEFAULT_PROVIDER
        eff_prov = qs.ProviderSpec.normalize(provider if (provider and turn.provider == def_p) else turn.provider)
        tel_map = turn.response.telemetry if isinstance(turn.response.telemetry, Mapping) else {}
        raw_slug = getattr(turn, "model_slug", None) or tel_map.get("model_slug")
        eff_slug = qs.ProviderSpec.normModelSlug(raw_slug)
        s_ms = getattr(turn, "streamMs", None)
        obs_tps = round(r_tok / (float(s_ms) / 1000.0), 2) if (s_ms and s_ms >= 250 and r_tok > 0) else None
        return {
            "account": account, "provider": eff_prov, "model_slug": eff_slug,
            "tok_per_sec": obs_tps, "chat_id": turn.chat_id, "turn_id": turn.turn_id,
            "turn_index": int(turn.turn_index or 0), "timestamp_epoch": ep, "date_ymd": eff_ymd,
            "gear": cls.turnGear(turn), "attachment_count": len(turn.prompt.attachments),
            "prompt_tokens": p_tok, "attachment_tokens": att_tok, "thinking_tokens": t_tok,
            "response_tokens": r_tok, "total_tokens": p_tok + att_tok + t_tok + r_tok,
        }

    @classmethod
    def _emptyBucket(cls) -> Dict[str, Any]:
        """Construct zeroed token, gear, and cumulative API cost accumulator."""
        return {
            "turn_count": 0, "prompt_tokens": 0, "attachment_tokens": 0,
            "thinking_tokens": 0, "response_tokens": 0, "total_tokens": 0,
            "gear_turns": {g: 0 for g in cls.GEARS}, "gear_tokens": {g: 0 for g in cls.GEARS},
            "_cost": CostCalibrator.emptySummary(),
        }

    @classmethod
    def _accumulateRow(cls, bucket: Dict[str, Any], row: Mapping[str, Any]) -> None:
        """Add one turn telemetry row into a mutable token/cost accumulator."""
        gear = str(row.get("gear") or "NONE")
        gear = gear if gear in cls.GEARS else "NONE"
        tot = int(row.get("total_tokens") or 0)
        bucket["turn_count"] += 1
        for key in ("prompt_tokens", "attachment_tokens", "thinking_tokens", "response_tokens"):
            bucket[key] += int(row.get(key) or 0)
        bucket["total_tokens"] += tot
        bucket["gear_turns"][gear] += 1
        bucket["gear_tokens"][gear] += tot
        if "uncached_visible_usd" in row:
            CostCalibrator.addCostRow(bucket["_cost"], row)

    @staticmethod
    def _priceBucket(bucket: Mapping[str, Any], in_rate: float, out_rate: float) -> Dict[str, Any]:
        """Compute tiered cumulative and fallback flat API USD for a bucket."""
        in_tok = int(bucket.get("prompt_tokens") or 0) + int(bucket.get("attachment_tokens") or 0)
        out_tok = int(bucket.get("thinking_tokens") or 0) + int(bucket.get("response_tokens") or 0)
        cost = bucket.get("_cost")
        if isinstance(cost, Mapping) and int(cost.get("turn_count") or 0) > 0:
            in_u, out_u = float(cost["uncached_input_usd"]), float(cost["calibrated_output_usd"])
            uv_u, uc_u = float(cost["uncached_visible_usd"]), float(cost["uncached_calibrated_usd"])
            kv_u, kc_u = float(cost["kv_cached_visible_usd"]), float(cost["kv_cached_calibrated_usd"])
            cum_in, pre_tok, kv_st = int(cost["cumulative_input_tokens"]), int(cost["cached_prefix_tokens"]), float(cost["kv_storage_usd"])
            cal_th, cal_out = int(cost["calibrated_thinking_tokens"]), int(cost["calibrated_output_tokens"])
        else:
            in_u, out_u = (in_tok / 1_000_000.0) * float(in_rate), (out_tok / 1_000_000.0) * float(out_rate)
            uv_u = uc_u = kv_u = kc_u = in_u + out_u
            cum_in, pre_tok, kv_st, cal_th, cal_out = in_tok, 0, 0.0, int(bucket.get("thinking_tokens") or 0), out_tok
        return {
            "input_tokens": in_tok, "output_tokens": out_tok, "cumulative_input_tokens": cum_in, "cached_prefix_tokens": pre_tok,
            "calibrated_thinking_tokens": cal_th, "calibrated_output_tokens": cal_out, "input_api_usd": round(in_u, 4),
            "output_api_usd": round(out_u, 4), "total_api_usd": round(uc_u, 4), "uncached_visible_usd": round(uv_u, 4),
            "uncached_calibrated_usd": round(uc_u, 4), "kv_cached_visible_usd": round(kv_u, 4),
            "kv_cached_calibrated_usd": round(kc_u, 4), "kv_storage_usd": round(kv_st, 4),
        }

    @classmethod
    def _buildWindowCand(
        cls, ordered: Sequence[Mapping[str, Any]], i: int, end_idx: int,
        w_start: float, w_end: float, in_rate: float, out_rate: float,
    ) -> Dict[str, Any]:
        """Build one candidate sliding quota window dictionary."""
        utc = datetime.timezone.utc
        fmt = lambda ep: datetime.datetime.fromtimestamp(ep, tz=utc).strftime("%Y-%m-%d %H:%M")
        bucket, chats_seen = cls._emptyBucket(), set()
        for k in range(i, end_idx):
            cls._accumulateRow(bucket, ordered[k])
            chats_seen.add(str(ordered[k].get("chat_id") or ""))
        priced = cls._priceBucket(bucket, in_rate, out_rate)
        pub_bkt = {k: v for k, v in bucket.items() if not k.startswith("_")}
        last_ep = float(ordered[end_idx - 1]["timestamp_epoch"])
        return {
            "window_start_epoch": w_start, "window_end_epoch": w_end,
            "window_start_utc": fmt(w_start), "window_end_utc": fmt(w_end),
            "active_span_sec": round(max(0.0, last_ep - w_start), 1),
            "chat_count": len(chats_seen), **pub_bkt, **priced,
        }

    @classmethod
    def peakWindows(
        cls, turn_rows: Sequence[Mapping[str, Any]], window_hours: float = DEFAULT_WINDOW_HOURS,
        top_windows: int = DEFAULT_TOP_WINDOWS, input_usd_per_mtok: float = DEFAULT_INPUT_USD_PER_MTOK,
        output_usd_per_mtok: float = DEFAULT_OUTPUT_USD_PER_MTOK,
    ) -> List[Dict[str, Any]]:
        """Select up to top_windows non-overlapping peak sliding windows."""
        if float(window_hours) <= 0.0 or int(top_windows) < 1:
            raise ValueError(f"Invalid window_hours={window_hours!r} or top_windows={top_windows!r}.")
        ordered = sorted(
            (r for r in turn_rows if float(r.get("timestamp_epoch") or 0.0) > 0.0),
            key=lambda r: (float(r["timestamp_epoch"]), str(r.get("chat_id") or ""), int(r.get("turn_index") or 0)),
        )
        if not ordered:
            return []
        win_sec, end_idx, n_rows = float(window_hours) * 3600.0, 0, len(ordered)
        candidates: List[Dict[str, Any]] = []
        for i, start_row in enumerate(ordered):
            w_start = float(start_row["timestamp_epoch"])
            w_end, end_idx = w_start + win_sec, max(end_idx, i)
            while end_idx < n_rows and float(ordered[end_idx]["timestamp_epoch"]) < w_end:
                end_idx += 1
            candidates.append(cls._buildWindowCand(ordered, i, end_idx, w_start, w_end, input_usd_per_mtok, output_usd_per_mtok))
        candidates.sort(key=lambda c: (int(c["total_tokens"]), int(c["turn_count"]), int(c["gear_turns"]["HIGH"]), -float(c["window_start_epoch"])), reverse=True)
        selected: List[Dict[str, Any]] = []
        for cand in candidates:
            c_start = float(cand["window_start_epoch"])
            if not any(abs(c_start - float(s["window_start_epoch"])) < win_sec - 1e-6 for s in selected):
                selected.append({"rank": len(selected) + 1, **cand})
                if len(selected) >= int(top_windows):
                    break
        return selected

    @classmethod
    def dailyRollups(
        cls, turn_rows: Sequence[Mapping[str, Any]],
        input_usd_per_mtok: float = DEFAULT_INPUT_USD_PER_MTOK, output_usd_per_mtok: float = DEFAULT_OUTPUT_USD_PER_MTOK,
    ) -> List[Dict[str, Any]]:
        """Group verified turn rows into ascending YYYY-MM-DD daily rollups."""
        by_day: Dict[str, Dict[str, Any]] = {}
        chats_by_day: Dict[str, set] = {}
        for row in turn_rows:
            ymd = str(row.get("date_ymd") or "")
            if float(row.get("timestamp_epoch") or 0.0) <= 0.0 or not ymd or ymd == "0000-00-00":
                continue
            if ymd not in by_day:
                by_day[ymd], chats_by_day[ymd] = cls._emptyBucket(), set()
            cls._accumulateRow(by_day[ymd], row)
            chats_by_day[ymd].add(str(row.get("chat_id") or ""))
        return [
            {"date_ymd": ymd, "chat_count": len(chats_by_day[ymd]), **{k: v for k, v in by_day[ymd].items() if not k.startswith("_")}, **cls._priceBucket(by_day[ymd], input_usd_per_mtok, output_usd_per_mtok)}
            for ymd in sorted(by_day.keys())
        ]

    @classmethod
    def subRoi(
        cls, total_tokens: int, total_api_usd: float, span_days: float,
        tier_usd_list: Sequence[float] = DEFAULT_TIER_USD_LIST,
        cost_summary: Optional[Mapping[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Compute pro-rated and 30-day ROI across AI Pro and AI Ultra tiers."""
        eff_sum: Mapping[str, Any] = cost_summary if cost_summary is not None else {
            "uncached_visible_usd": float(total_api_usd), "uncached_calibrated_usd": float(total_api_usd),
            "kv_cached_visible_usd": float(total_api_usd), "kv_cached_calibrated_usd": float(total_api_usd),
            "calibrated_cumulative_tokens": int(total_tokens),
        }
        return CostCalibrator.planRoiMatrix(
            cost_summary=eff_sum, span_days=span_days, plan_specs=tier_usd_list, fallback_total_tokens=int(total_tokens)
        )

    @staticmethod
    def _accountRank(acct: str) -> int:
        """Prefer verified email slugs over fallback default, u_*, or gaia_*."""
        return 0 if (acct in ("default", "") or acct.startswith(("u_", "gaia_"))) else 1

    def _hydrateChatPair(self, acct: str, cid: str) -> Optional[Any]:
        """Hydrate one chat across mirror and Tier-2 stores and dedup turns."""
        chat = catalog.HeaderCache.hydrateChat(self.paths, acct, cid)
        if chat is None:
            return None
        m_dir = self.paths.chatMirrorsDir(acct) / cid
        if m_dir.is_dir():
            store.ChatSyncAuditor.hydrateMirrorTurns(m_dir, chat)
        chat.dedupTurns()
        return chat

    def _mergeGroupedChats(self, grouped: Mapping[str, List[Tuple[str, Any]]]) -> List[Tuple[str, Any]]:
        """Union-merge cross-account duplicate chat instances in place."""
        merged: List[Tuple[str, Any]] = []
        for items in grouped.values():
            ordered = sorted(items, key=lambda p: (self._accountRank(p[0]), len(p[1].turns)), reverse=True)
            pri_acct, pri_chat = ordered[0]
            for _oa, other_chat in ordered[1 : ]:
                pri_chat.mergeChat(other_chat)
            pri_chat.dedupTurns()
            merged.append((pri_acct, pri_chat))
        return merged

    def _loadDedupChats(
        self, accounts: Sequence[str], start_ymd: str, end_ymd: str,
        dedup_cross: bool, provider_filter: str = qs.ProviderSpec.FILTER_ALL,
    ) -> List[Tuple[str, Any]]:
        """Hydrate candidate chats within buffered date bounds without dups."""
        s_buf = (datetime.date.fromisoformat(start_ymd) - datetime.timedelta(days=2)).isoformat()
        e_buf = (datetime.date.fromisoformat(end_ymd) + datetime.timedelta(days=2)).isoformat()
        grouped: Dict[str, List[Tuple[str, Any]]] = {}
        all_f = qs.ProviderSpec.FILTER_ALL
        for hdr in catalog.HeaderCache.loadHeaders(self.paths, accounts, dedup_cross_account=False):
            if provider_filter != all_f and qs.ProviderSpec.normalize(hdr.get("provider")) != provider_filter:
                continue
            f_ymd, l_ymd = str(hdr.get("first_date_ymd") or ""), str(hdr.get("date_ymd") or "")
            if f_ymd not in ("", "0000-00-00") and l_ymd not in ("", "0000-00-00") and (l_ymd < s_buf or f_ymd > e_buf):
                continue
            acct, cid = str(hdr["account"]), str(hdr["chat_id"])
            chat = self._hydrateChatPair(acct, cid)
            if chat is not None and (provider_filter == all_f or chat.provider == provider_filter):
                grouped.setdefault(cid if dedup_cross else f"{acct}:{cid}", []).append((acct, chat))
        return self._mergeGroupedChats(grouped)

    @staticmethod
    def _turnInBounds(row: Mapping[str, Any], bounds: Mapping[str, Any]) -> bool:
        """Return True when a verified turn row falls within query bounds."""
        ep = float(row.get("timestamp_epoch") or 0.0)
        if ep <= 0.0:
            return False
        if bool(bounds.get("explicit_ymd")):
            return bool(bounds["start_ymd"] <= str(row.get("date_ymd") or "") <= bounds["end_ymd"] and ep <= float(bounds["end_epoch"]))
        return bool(float(bounds["start_epoch"]) <= ep <= float(bounds["end_epoch"]))

    @staticmethod
    def _buildChatRollup(
        acct: str, chat: Any, chat_rows: Sequence[Mapping[str, Any]], include_turns: bool = False
    ) -> Dict[str, Any]:
        """Summarize active in-window cost rows for one deduplicated Chat."""
        c_sum = CostCalibrator.summarizeRows(chat_rows)
        f_ymd, l_ymd = chat.dateSpanYmd()
        valid_dates = [str(r["date_ymd"]) for r in chat_rows if r.get("date_ymd") and r.get("date_ymd") != "0000-00-00"]
        out = {
            "account": acct, "provider": chat.provider, "chat_id": chat.chat_id, "title": chat.title(),
            "first_date_ymd": f_ymd, "last_date_ymd": l_ymd,
            "date_ymd": max(valid_dates) if valid_dates else str(l_ymd or f_ymd or "undated"),
            "total_chat_turns": len(chat.turns), **c_sum,
            "subscription_shares": CostCalibrator.chatSubShares(c_sum),
        }
        if include_turns:
            out["turns"] = list(chat_rows)
        return out

    def _collectRows(
        self, chats: Sequence[Tuple[str, Any]], bounds: Mapping[str, Any],
        clean_prov: str = qs.ProviderSpec.FILTER_ALL, model_filter: Optional[str] = None,
        include_turns: bool = False,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any], int, int, int]:
        """Replay chat prefixes, calibrate thinking, and filter query bounds."""
        samples = [t for _a, c in chats for t in c.turns if float(t.timestamp_epoch or 0.0) > 0.0]
        cal_meta = CostCalibrator.calibrateRate(samples)
        rate = float(cal_meta["tok_per_sec"])
        cal = CostCalibrator(self.input_usd_per_mtok, self.output_usd_per_mtok, default_tok_per_sec=rate)
        verified, rollups, unv_turns, unv_toks = [], [], 0, 0
        all_f = qs.ProviderSpec.FILTER_ALL
        want_m = qs.ProviderSpec.normModelSlug(model_filter) if model_filter else None
        for acct, chat in chats:
            base_rows = [self.turnTelemetry(t, account=acct, provider=chat.provider) for t in chat.turns]
            win_rows: List[Dict[str, Any]] = []
            for row in cal.enrichTurns(chat, base_rows, tok_per_sec=None):
                if clean_prov != all_f and qs.ProviderSpec.normalize(row.get("provider")) != clean_prov:
                    continue
                if want_m and qs.ProviderSpec.normModelSlug(row.get("model_slug")) != want_m:
                    continue
                if float(row["timestamp_epoch"]) <= 0.0:
                    unv_turns, unv_toks = unv_turns + 1, unv_toks + int(row["total_tokens"])
                elif self._turnInBounds(row, bounds):
                    verified.append(row)
                    win_rows.append(row)
            if win_rows:
                rollups.append(self._buildChatRollup(acct, chat, win_rows, include_turns=include_turns))
        rollups.sort(key=lambda r: (-float(r["kv_cached_calibrated_usd"]), -float(r["uncached_calibrated_usd"]), -int(r["peak_input_tokens"]), str(r["chat_id"])))
        return verified, rollups, cal_meta, len(rollups), unv_turns, unv_toks

    def _collectEnriched(
        self, chats: Sequence[Tuple[str, Any]], bounds: Mapping[str, Any]
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any], int, int, int]:
        """Backward-compatible 5-tuple wrapper over _collectRows."""
        ver, _roll, cal_meta, matched, unv_t, unv_tok = self._collectRows(chats, bounds)
        return ver, cal_meta, matched, unv_t, unv_tok

    def _providerBreakdown(self, verified_rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        """Aggregate per-provider chat, turn, token, and API USD rollups."""
        by_prov = {p: self._emptyBucket() for p in self.PROVIDERS}
        chats_by_prov: Dict[str, set] = {p: set() for p in self.PROVIDERS}
        for row in verified_rows:
            prov = qs.ProviderSpec.normalize(str(row.get("provider") or ""))
            self._accumulateRow(by_prov[prov], row)
            chats_by_prov[prov].add(str(row.get("chat_id") or ""))
        return [
            {
                "provider": p, "chat_count": len(chats_by_prov[p]),
                **{k: v for k, v in by_prov[p].items() if not k.startswith("_")},
                **self._priceBucket(by_prov[p], self.input_usd_per_mtok, self.output_usd_per_mtok),
            }
            for p in self.PROVIDERS
        ]

    def _modelBreakdown(self, verified_rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        """Aggregate per-model chat, turn, token, median tok/s, and USD rollups."""
        by_mod: Dict[str, Dict[str, Any]] = {}
        chats_by_mod: Dict[str, set] = {}
        tps_by_mod: Dict[str, List[float]] = {}
        for row in verified_rows:
            slug = qs.ProviderSpec.normModelSlug(row.get("model_slug"))
            if slug not in by_mod:
                by_mod[slug], chats_by_mod[slug], tps_by_mod[slug] = self._emptyBucket(), set(), []
            self._accumulateRow(by_mod[slug], row)
            chats_by_mod[slug].add(str(row.get("chat_id") or ""))
            if row.get("tok_per_sec") is not None:
                tps_by_mod[slug].append(float(row["tok_per_sec"]))
        out: List[Dict[str, Any]] = []
        for slug, bkt in by_mod.items():
            card = CostCalibrator.rateCardFor(slug)
            samples = sorted(tps_by_mod[slug])
            med_tps = samples[len(samples) // 2] if samples else float(card["default_tok_per_sec"])
            priced = self._priceBucket(bkt, float(card["input_usd_per_mtok"]), float(card["output_usd_per_mtok"]))
            out.append({
                "model_slug": slug, "is_local_farm": bool(card["is_local"]),
                "chat_count": len(chats_by_mod[slug]), "tok_per_sec": round(med_tps, 1),
                **{k: v for k, v in bkt.items() if not k.startswith("_")}, **priced,
            })
        out.sort(key=lambda r: (-int(r["turn_count"]), -float(r["kv_cached_calibrated_usd"]), str(r["model_slug"])))
        return out

    @staticmethod
    def _parseSelectors(raw_selectors: Any) -> List[str]:
        """Parse string or sequence of comma-separated chat selectors."""
        if raw_selectors is None:
            return []
        items = [raw_selectors] if isinstance(raw_selectors, str) else list(raw_selectors)
        tokens: List[str] = []
        for item in items:
            for part in str(item or "").split(","):
                clean = catalog.ChatCatalog.normSelector(part)
                if clean and clean not in tokens:
                    tokens.append(clean)
        return tokens

    @staticmethod
    def _matchSelectorId(tok: str, headers: Sequence[Mapping[str, Any]]) -> str:
        """Resolve one normalized chat selector token against catalog headers."""
        low = tok.lower()
        if low in ("latest", "last"):
            return str(headers[0]["chat_id"])
        exact = [str(h["chat_id"]) for h in headers if str(h.get("chat_id") or "").lower() == low]
        if exact:
            return exact[0]
        prefs = sorted({str(h["chat_id"]) for h in headers if str(h.get("chat_id") or "").lower().startswith(low)})
        if not prefs:
            raise ValueError(f"Chat selector {tok!r} not found in catalog.")
        if len(prefs) > 1:
            raise ValueError(f"Ambiguous chat prefix {tok!r}: {', '.join(prefs[ : 5])}")
        return prefs[0]

    def _resolveSelectorChats(
        self, tokens: Sequence[str], accounts: Sequence[str], dedup_cross: bool, clean_prov: str
    ) -> List[Tuple[str, Any]]:
        """Resolve selector tokens across accounts bypassing date cutoffs."""
        acct_arg = accounts[0] if (not dedup_cross and len(accounts) == 1) else None
        prov_arg = None if clean_prov == qs.ProviderSpec.FILTER_ALL else clean_prov
        listed = catalog.ChatCatalog.listChats(paths=self.paths, account=acct_arg, limit=None, now_epoch=self.clock_fn(), provider=prov_arg)
        headers = [h for h in (listed.get("chats") or ()) if str(h.get("account") or "") in accounts]
        if not headers:
            raise ValueError("No archived chats found matching account/provider.")
        matched_ids = list(dict.fromkeys(self._matchSelectorId(tok, headers) for tok in tokens))
        all_hdrs = catalog.HeaderCache.loadHeaders(self.paths, accounts, dedup_cross_account=False)
        results: List[Tuple[str, Any]] = []
        for cid in matched_ids:
            grouped: Dict[str, List[Tuple[str, Any]]] = {}
            for hdr in all_hdrs:
                if str(hdr.get("chat_id") or "") == cid:
                    acct = str(hdr["account"])
                    chat = self._hydrateChatPair(acct, cid)
                    if chat is not None:
                        grouped.setdefault(cid if dedup_cross else f"{acct}:{cid}", []).append((acct, chat))
            results.extend(self._mergeGroupedChats(grouped))
        return results

    def chatCosts(
        self, chat_selector: Any, account: Optional[str] = None,
        provider: Optional[str] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Compute Turn 1..N AI Studio costs for explicit chat selector(s)."""
        tokens = self._parseSelectors(chat_selector)
        if not tokens:
            raise ValueError("--chat requires at least one chat selector.")
        clean_prov = qs.ProviderSpec.normFilter(provider)
        norm_since, norm_until = digest.DigestBundler.normYmdBound(since_ymd), digest.DigestBundler.normYmdBound(until_ymd)
        if norm_since and norm_until and norm_since > norm_until:
            raise ValueError(f"--since ({norm_since}) cannot be after --until ({norm_until}).")
        accounts = catalog.ChatCatalog.discoverAccounts(self.paths, account=account)
        pairs = self._resolveSelectorChats(tokens, accounts, dedup_cross=(account is None), clean_prov=clean_prov)
        cal_meta = CostCalibrator.calibrateRate([t for _a, c in pairs for t in c.turns if float(t.timestamp_epoch or 0.0) > 0.0])
        rate = float(cal_meta["tok_per_sec"])
        cal = CostCalibrator(self.input_usd_per_mtok, self.output_usd_per_mtok, default_tok_per_sec=rate)
        details, all_shown = [], []
        for acct, chat in pairs:
            enriched = cal.enrichTurns(chat, [self.turnTelemetry(t, account=acct, provider=chat.provider) for t in chat.turns], tok_per_sec=rate)
            shown = [r for r in enriched if (not norm_since or str(r["date_ymd"]) >= norm_since) and (not norm_until or str(r["date_ymd"]) <= norm_until)]
            c_sum = CostCalibrator.summarizeRows(shown)
            f_ymd, l_ymd = chat.dateSpanYmd()
            details.append({"account": acct, "provider": chat.provider, "chat_id": chat.chat_id, "title": chat.title(), "first_date_ymd": f_ymd, "last_date_ymd": l_ymd, "turn_count": len(shown), "total_chat_turns": len(chat.turns), "cost_summary": c_sum, "subscription_shares": CostCalibrator.chatSubShares(c_sum), "turns": shown})
            all_shown.extend(shown)
        comb = CostCalibrator.summarizeRows(all_shown)
        return {"mode": "single_chat", "accounts": accounts, "provider": clean_prov, "selectors": tokens, "calibration": cal_meta, "matched_chat_count": len(details), "cost_models": comb, "subscription_shares": CostCalibrator.chatSubShares(comb), "selected_chats": details}

    def _assembleReport(
        self, meta: Mapping[str, Any], verified_rows: Sequence[Mapping[str, Any]],
        all_rollups: Sequence[Mapping[str, Any]], counts: Tuple[int, int, int],
    ) -> Dict[str, Any]:
        """Assemble structured multi-account quota, rollup, and ROI dictionary."""
        totals = self._emptyBucket()
        by_gear = {g: self._emptyBucket() for g in self.GEARS}
        for row in verified_rows:
            self._accumulateRow(totals, row)
            self._accumulateRow(by_gear[str(row["gear"])], row)
        cost_models = CostCalibrator.summarizeRows(verified_rows)
        in_r, out_r = self.input_usd_per_mtok, self.output_usd_per_mtok
        priced_tot = self._priceBucket(totals, in_r, out_r)
        pub_tot = {k: v for k, v in totals.items() if not k.startswith("_")}
        gear_rows = [{"gear": g, **{k: v for k, v in by_gear[g].items() if not k.startswith(("gear_", "_"))}, **self._priceBucket(by_gear[g], in_r, out_r)} for g in self.GEARS]
        cal_tok = int(cost_models["calibrated_cumulative_tokens"] or pub_tot["total_tokens"])
        blended = round(priced_tot["total_api_usd"] / (cal_tok / 1_000_000.0), 4) if cal_tok > 0 else 0.0
        win_h, top_w, top_c, bounds = float(meta["window_hours"]), int(meta["top_windows"]), int(meta["top_chats"]), meta["bounds"]
        pricing = {"input_usd_per_mtok": in_r, "output_usd_per_mtok": out_r, "gt_200k_multiplier": CostCalibrator.LONG_CONTEXT_MULTIPLIER, "kv_cache_read_factor": CostCalibrator.KV_CACHE_READ_FACTOR, "kv_storage_usd_per_mtok_hr": CostCalibrator.DEFAULT_KV_STORAGE_USD_PER_MTOK_HR, "blended_api_usd_per_mtok": blended}
        return {
            "accounts": list(meta["accounts"]), "provider": meta["provider"],
            "model_filter": meta.get("model_filter"), "bounds": dict(bounds),
            "by_chat": bool(meta["by_chat"]), "by_model": bool(meta.get("by_model")),
            "top_chats_limit": top_c, "window_hours": win_h,
            "top_windows_limit": top_w, "calibration": dict(meta["cal_meta"]), "pricing": pricing,
            "matched_chat_count": counts[0], "unverified_turn_count": counts[1], "unverified_tokens": counts[2],
            "totals": {**pub_tot, **priced_tot}, "cost_models": cost_models, "chat_rollups": list(all_rollups[ : top_c]),
            "provider_breakdown": self._providerBreakdown(verified_rows),
            "model_breakdown": self._modelBreakdown(verified_rows), "gear_breakdown": gear_rows,
            "peak_windows": self.peakWindows(verified_rows, win_h, top_w, in_r, out_r),
            "daily_rollups": self.dailyRollups(verified_rows, in_r, out_r),
            "subscription_roi": self.subRoi(pub_tot["total_tokens"], priced_tot["total_api_usd"], bounds["span_days"], self.tier_usd_list, cost_models),
        }

    def analyze(
        self, account: Optional[str] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None,
        days: float = DEFAULT_DAYS, window_hours: float = DEFAULT_WINDOW_HOURS, top_windows: int = DEFAULT_TOP_WINDOWS,
        provider: Optional[str] = None, by_chat: bool = False, top_chats: Optional[int] = None, chat_selector: Any = None,
        model_filter: Optional[str] = None, by_model: bool = False, include_turns: bool = False,
        weekly_pct: Optional[float] = None, five_hour_pct: Optional[float] = None,
        weekly_cap_pct: float = 90.0, reset_anchor: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Analyze rolling quota windows, per-chat/model costs, and ROI."""
        if chat_selector:
            return self.chatCosts(chat_selector, account=account, provider=provider, since_ymd=since_ymd, until_ymd=until_ymd)
        eff_top = int(top_chats) if top_chats is not None else self.DEFAULT_TOP_CHATS
        if float(window_hours) <= 0.0 or int(top_windows) < 1 or eff_top < 1:
            raise ValueError(f"Invalid quota limits: window_hours={window_hours!r}, top_windows={top_windows!r}, top_chats={top_chats!r}.")
        clean_prov = qs.ProviderSpec.normFilter(provider)
        clean_mod = qs.ProviderSpec.normModelSlug(model_filter) if model_filter else None
        bounds = self.timeBounds(since_ymd=since_ymd, until_ymd=until_ymd, days=days, now_epoch=self.clock_fn())
        accounts = catalog.ChatCatalog.discoverAccounts(self.paths, account=account)
        chats = self._loadDedupChats(accounts, bounds["start_ymd"], bounds["end_ymd"], dedup_cross=(account is None), provider_filter=clean_prov)
        ver, rollups, cal_meta, matched, unv_t, unv_tok = self._collectRows(chats, bounds, clean_prov=clean_prov, model_filter=clean_mod, include_turns=bool(include_turns))
        meta = {"accounts": accounts, "provider": clean_prov, "model_filter": clean_mod, "bounds": bounds, "window_hours": window_hours, "top_windows": top_windows, "by_chat": by_chat, "by_model": by_model, "top_chats": eff_top, "cal_meta": cal_meta}
        rep = self._assembleReport(meta, ver, rollups, (matched, unv_t, unv_tok))
        from .WeeklyGlidepathCalculator import WeeklyGlidepathCalculator
        rep["weekly_glidepath"] = WeeklyGlidepathCalculator(self.paths, self.clock_fn).calculate(weekly_pct, five_hour_pct, weekly_cap_pct, reset_anchor, rep["daily_rollups"])
        return rep

    @classmethod
    def formatReport(cls, report: Mapping[str, Any], verbose: bool = False) -> str:
        """Render strictly <=80-column, zero-backtick quota and cost report."""
        return QuotaFormatter.formatReport(report, verbose=verbose)

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register zero-CWD quota subcommand on qs_takeout.py."""
        p_qt = sub.add_parser("quota", help="Analyze rolling quota windows, per-chat/model costs, and ROI.")
        p_qt.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_qt.add_argument("--provider", choices=qs.ProviderSpec.VALID_FILTERS, default=qs.ProviderSpec.FILTER_ALL)
        p_qt.add_argument("--model", default=None, dest="model_filter", metavar="MODEL")
        p_qt.add_argument("--since", default=None, metavar="YYYY-MM-DD")
        p_qt.add_argument("--until", default=None, metavar="YYYY-MM-DD")
        p_qt.add_argument("--days", type=float, default=cls.DEFAULT_DAYS, metavar="DAYS")
        p_qt.add_argument("--window-hours", type=float, default=cls.DEFAULT_WINDOW_HOURS, metavar="HOURS")
        p_qt.add_argument("--top-windows", type=int, default=cls.DEFAULT_TOP_WINDOWS, metavar="N")
        p_qt.add_argument("--weekly-pct", type=float, default=None, dest="weekly_pct", metavar="PCT")
        p_qt.add_argument("--five-hour-pct", type=float, default=None, dest="five_hour_pct", metavar="PCT")
        p_qt.add_argument("--weekly-cap-pct", type=float, default=90.0, dest="weekly_cap_pct", metavar="PCT")
        p_qt.add_argument("--reset-anchor", default="Tue 22:32", dest="reset_anchor", metavar="ANCHOR")
        p_qt.add_argument("--by-chat", action="store_true", dest="by_chat")
        p_qt.add_argument("--by-model", action="store_true", dest="by_model")
        p_qt.add_argument("--sources", action="store_true", help="Inspect 3-source T/H/L chat provenance in window.")
        p_qt.add_argument("--top-chats", type=int, default=None, dest="top_chats", metavar="N")
        p_qt.add_argument("-c", "--chat", action="append", dest="chat_selectors", default=None, metavar="SELECTOR")
        p_qt.add_argument("--graph-html", nargs="?", const="", default=None, dest="graph_html", metavar="OUT.html", help="Write zero-CDN interactive SVG token and AI Studio cost HTML bundle.")
        p_qt.add_argument("-v", "--verbose", action="store_true")
        p_qt.add_argument("--json", action="store_true", dest="as_json")
        p_qt.add_argument("-o", "--output", default=None, metavar="PATH")
        return p_qt

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace, clock_fn: Optional[Callable[[], float]] = None) -> int:
        """Execute qs_takeout.py quota and emit <=80-col output and receipts."""
        try:
            if bool(getattr(args, "sources", False)):
                return catalog.ProvenanceReporter.runQuotaCli(paths, args, clock_fn, cls.timeBounds)
            raw_chats, raw_top, graph_arg = getattr(args, "chat_selectors", None), getattr(args, "top_chats", None), getattr(args, "graph_html", None)
            by_chat = bool(getattr(args, "by_chat", False) or raw_top is not None)
            res = cls(paths=paths, clock_fn=clock_fn).analyze(
                account=getattr(args, "account", None), since_ymd=getattr(args, "since", None),
                until_ymd=getattr(args, "until", None), days=getattr(args, "days", cls.DEFAULT_DAYS),
                window_hours=getattr(args, "window_hours", cls.DEFAULT_WINDOW_HOURS),
                top_windows=getattr(args, "top_windows", cls.DEFAULT_TOP_WINDOWS),
                provider=getattr(args, "provider", None), by_chat=by_chat, top_chats=raw_top,
                chat_selector=raw_chats, model_filter=getattr(args, "model_filter", None),
                by_model=bool(getattr(args, "by_model", False)), include_turns=bool(graph_arg is not None and by_chat),
                weekly_pct=getattr(args, "weekly_pct", None), five_hour_pct=getattr(args, "five_hour_pct", None),
                weekly_cap_pct=getattr(args, "weekly_cap_pct", 90.0), reset_anchor=getattr(args, "reset_anchor", None),
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        is_verbose, as_json, out_rels = bool(getattr(args, "verbose", False)), bool(getattr(args, "as_json", False)), []
        if graph_arg is not None:
            g_rec = QuotaGraphRenderer.exportHtml(paths, res, output_path=(graph_arg or None))
            res["graph_html_rel_path"] = g_rec["output_rel_path"]
            out_rels.append(str(g_rec["output_rel_path"]))
        if getattr(args, "output", None):
            out_path = Path(args.output).expanduser().resolve()
            out_rel = paths.lexicalRel(out_path)
            res["output_rel_path"] = out_rel
            txt = json.dumps(res, indent=2, ensure_ascii=False) if as_json else cls.formatReport(res, verbose=is_verbose)
            workspace.AtomicFileWriter.write_text_atomic(out_path, txt + "\n")
            out_rels.append(out_rel)
        print(json.dumps(res, indent=2, ensure_ascii=False) if as_json else cls.formatReport(res, verbose=is_verbose))
        for rel_p in ([] if as_json else out_rels):
            print(f"  Output: {rel_p}")
        return 0


def _bindQuotaRepAliases() -> None:
    """Bind legacy snake_case method descriptors onto QuotaReporter."""
    pairs = (
        ("resolve_time_bounds", "timeBounds"), ("resolve_turn_gear", "turnGear"),
        ("estimate_attachment_tokens", "attTokens"), ("extract_turn_telemetry", "turnTelemetry"),
        ("compute_peak_windows", "peakWindows"), ("compute_daily_rollups", "dailyRollups"),
        ("compute_subscription_roi", "subRoi"), ("analyze_chat_costs", "chatCosts"),
        ("format_report", "formatReport"), ("configure_subparser", "configureParser"),
        ("run_cli", "runCli"), ("_empty_bucket", "_emptyBucket"),
        ("_accumulate_row", "_accumulateRow"), ("_price_bucket", "_priceBucket"),
        ("_account_rank", "_accountRank"), ("_load_deduplicated_chats", "_loadDedupChats"),
        ("_turn_in_bounds", "_turnInBounds"), ("_collect_enriched_rows", "_collectEnriched"),
        ("_build_provider_breakdown", "_providerBreakdown"),
    )
    for alias, target in pairs:
        setattr(QuotaReporter, alias, QuotaReporter.__dict__[target])


_bindQuotaRepAliases()
