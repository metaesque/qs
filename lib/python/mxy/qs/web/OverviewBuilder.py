"""Aggregates multi-account chat database, provenance, and thinking metrics."""

import datetime
import json
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from mxy import qs  # Paths, ProviderSpec
from mxy.qs.takeout.gemini import catalog, model, store  # ChatCatalog, HeaderCache, Turn, IntermediaryStore, ProvenanceStore


class OverviewBuilder:
    """Builds aggregate database totals, source coverage, and daily volume."""

    SOURCES = store.ProvenanceStore.SOURCES
    ARCHETYPES = ("sprint", "rd", "worker", "dud", "other")

    def __init__(
        self,
        paths: Optional[Any] = None,
        clock_fn: Callable[[], float] = time.time,
        *,
        clockFn: Optional[Callable[[], float]] = None,
    ) -> None:
        """Bind Paths and deterministic epoch clock."""
        self.paths = paths if paths is not None else qs.Paths()
        self._clock_fn: Callable[[], float] = clockFn or clock_fn

    def _isoNow(self) -> str:
        """Format bound epoch clock as ISO-8601 UTC string."""
        return datetime.datetime.fromtimestamp(
            float(self._clock_fn()), tz=datetime.timezone.utc
        ).strftime("%Y-%m-%dT%H:%M:%SZ")

    @classmethod
    def resolveSources(
        cls,
        header: Mapping[str, Any],
        prov_doc: Optional[Mapping[str, Any]] = None,
    ) -> List[str]:
        """Resolve verified upstream capture sources for one chat header."""
        found: Set[str] = set()
        if isinstance(prov_doc, Mapping):
            for src in prov_doc.get("sources_present") or ():
                if src in cls.SOURCES:
                    found.add(str(src))
        for raw_src in header.get("capture_sources") or ():
            norm = model.Turn.normSource(str(raw_src))
            if norm in cls.SOURCES:
                found.add(norm)
        primary = header.get("capture_source")
        if primary:
            found.add(model.Turn.normSource(str(primary)))
        if header.get("snapshot_ids"):
            found.add(model.Turn.CAPTURE_TAKEOUT)
        return sorted(found)

    def loadProvMap(self, account: str) -> Dict[str, Dict[str, Any]]:
        """Load mirrors/*/provenance/turns.json ledgers keyed by chat_id."""
        m_root = self.paths.chatMirrorsDir(account)
        out: Dict[str, Dict[str, Any]] = {}
        if not m_root.is_dir():
            return out
        for p_file in sorted(m_root.glob("*/provenance/turns.json")):
            try:
                doc = json.loads(p_file.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            if isinstance(doc, dict):
                cid = (
                    str(doc.get("chat_id") or p_file.parent.parent.name)
                    .strip()
                    .lower()
                )
                if cid:
                    out[cid] = doc
        return out

    def loadThinkingMap(self, account: str) -> Dict[str, int]:
        """Load chat_id -> thinking_turn_count from Tier-2 index.json."""
        idx = store.IntermediaryStore(self.paths, account).loadIndex()
        out: Dict[str, int] = {}
        if not isinstance(idx, Mapping):
            return out
        for entry in idx.get("chats") or ():
            if isinstance(entry, Mapping) and entry.get("chat_id"):
                cid = str(entry["chat_id"]).strip().lower()
                out[cid] = int(entry.get("thinking_turn_count") or 0)
        return out

    @classmethod
    def _countProvThinking(
        cls, prov_doc: Optional[Mapping[str, Any]]
    ) -> int:
        """Count turn slots in prov_doc carrying thinking traces."""
        if not isinstance(prov_doc, Mapping):
            return 0
        total = 0
        for slot in prov_doc.get("turns") or ():
            if not isinstance(slot, Mapping):
                continue
            srcs = (slot.get("sources") or {}).values()
            if any(
                isinstance(s, Mapping)
                and (
                    bool(s.get("has_thinking"))
                    or int(s.get("thinking_tokens") or 0) > 0
                )
                for s in srcs
            ):
                total += 1
        return total

    @staticmethod
    def _accumDayLine(
        by_day: Dict[str, Dict[str, Any]],
        acct: str,
        ymd: str,
        raw_line: str,
        eff_filter: str,
    ) -> None:
        """Parse one daily JSONL turn record and accumulate into by_day."""
        text = raw_line.strip()
        if not text:
            return
        try:
            rec = json.loads(text)
        except ValueError:
            return
        if rec.get("record_kind") != "gemini_turn":
            return
        prov = qs.ProviderSpec.normalize(rec.get("provider"))
        if eff_filter != qs.ProviderSpec.FILTER_ALL and prov != eff_filter:
            return
        bucket = by_day.setdefault(
            ymd,
            {
                "chat_ids": set(),
                "turn_count": 0,
                "thinking_turns": 0,
                "total_tokens": 0,
            },
        )
        cid = str(rec.get("chat_id") or "").strip().lower()
        if cid:
            bucket["chat_ids"].add(f"{acct}:{cid}")
        bucket["turn_count"] += 1
        has_th = bool(str(rec.get("thinking_markdown") or "").strip()) or (
            int(rec.get("thinking_tokens") or 0) > 0
        )
        if has_th:
            bucket["thinking_turns"] += 1
        bucket["total_tokens"] += int(rec.get("total_tokens") or 0)

    def collectDailyVol(
        self,
        accounts: Sequence[str],
        provider_filter: str = qs.ProviderSpec.FILTER_ALL,
        max_days: int = 30,
    ) -> List[Dict[str, Any]]:
        """Aggregate chronological daily chat, turn, thinking, and tokens."""
        by_day: Dict[str, Dict[str, Any]] = {}
        eff_filter = qs.ProviderSpec.normFilter(provider_filter)

        for acct in accounts:
            istore = store.IntermediaryStore(self.paths, acct)
            d_root = istore.daysDir()
            if not d_root.is_dir():
                continue
            for d_file in sorted(d_root.glob("*/*.jsonl")):
                ymd = d_file.stem
                if not istore.isValidYmd(ymd):
                    continue
                for line in d_file.read_text(encoding="utf-8").splitlines():
                    self._accumDayLine(by_day, acct, ymd, line, eff_filter)

        ordered_days = sorted(by_day.keys())
        if max_days > 0 and len(ordered_days) > max_days:
            ordered_days = ordered_days[-max_days : ]
        return [
            {
                "date_ymd": ymd,
                "chat_count": len(by_day[ymd]["chat_ids"]),
                "turn_count": by_day[ymd]["turn_count"],
                "thinking_turns": by_day[ymd]["thinking_turns"],
                "total_tokens": by_day[ymd]["total_tokens"],
            }
            for ymd in ordered_days
        ]

    @classmethod
    def _accumProvTurns(
        cls,
        prov_doc: Optional[Mapping[str, Any]],
        turns_by_src: Dict[str, int],
    ) -> int:
        """Accumulate per-turn source counts and return multi-source count."""
        if not isinstance(prov_doc, Mapping):
            return 0
        multi_turns = 0
        for slot in prov_doc.get("turns") or ():
            if not isinstance(slot, Mapping):
                continue
            srcs = [
                s
                for s in (slot.get("sources") or {}).keys()
                if s in cls.SOURCES
            ]
            for s in srcs:
                turns_by_src[s] += 1
            if len(srcs) >= 2:
                multi_turns += 1
        return multi_turns

    @staticmethod
    def _projectRecentChat(
        header: Mapping[str, Any],
        sources: Sequence[str],
        has_prov: bool,
        th_turns: int,
        last_ymd: str,
    ) -> Dict[str, Any]:
        """Project a warm catalog header into a compact recent-chat row."""
        return {
            "chat_id": str(header.get("chat_id") or ""),
            "account": str(header.get("account") or ""),
            "provider": qs.ProviderSpec.normalize(header.get("provider")),
            "archetype": str(header.get("archetype") or "other"),
            "title": str(header.get("title") or ""),
            "sprint_id": header.get("sprint_id"),
            "turn_count": int(header.get("turn_count") or 0),
            "thinking_turn_count": th_turns,
            "total_tokens": int(header.get("total_tokens") or 0),
            "first_date_ymd": header.get("first_date_ymd"),
            "last_date_ymd": last_ymd or None,
            "last_turn_at": header.get("last_turn_at"),
            "sources": list(sources),
            "has_provenance": has_prov,
        }

    @classmethod
    def _newAccumulators(cls) -> Dict[str, Any]:
        """Create zeroed mutable overview accumulator state."""
        return {
            "by_account": {},
            "by_provider": {},
            "by_archetype": {
                a: {"chat_count": 0, "turn_count": 0, "total_tokens": 0}
                for a in cls.ARCHETYPES
            },
            "chats_by_src": {s: 0 for s in cls.SOURCES},
            "prov_turns_by_src": {s: 0 for s in cls.SOURCES},
            "counts": {
                "chats": 0,
                "turns": 0,
                "p_tok": 0,
                "t_tok": 0,
                "r_tok": 0,
                "all_tok": 0,
                "atts": 0,
                "th_chats": 0,
                "th_turns": 0,
                "prov_chats": 0,
                "multi_chats": 0,
                "three_chats": 0,
                "prov_multi_turns": 0,
            },
            "dates": [],
            "recent": [],
        }

    @staticmethod
    def _recordRollups(
        acc: Dict[str, Any],
        acct: str,
        h_prov: str,
        arch: str,
        turns_n: int,
        c_tot: int,
        has_th: bool,
        has_prov: bool,
        th_n: int,
    ) -> None:
        """Update per-account, per-provider, and per-archetype counters."""
        a_row = acc["by_account"].setdefault(
            acct,
            {
                "chat_count": 0,
                "turn_count": 0,
                "total_tokens": 0,
                "thinking_chats": 0,
                "provenance_chats": 0,
            },
        )
        a_row["chat_count"] += 1
        a_row["turn_count"] += turns_n
        a_row["total_tokens"] += c_tot
        a_row["thinking_chats"] += int(has_th)
        a_row["provenance_chats"] += int(has_prov)

        p_row = acc["by_provider"].setdefault(
            h_prov,
            {
                "chat_count": 0,
                "turn_count": 0,
                "total_tokens": 0,
                "thinking_turns": 0,
            },
        )
        p_row["chat_count"] += 1
        p_row["turn_count"] += turns_n
        p_row["total_tokens"] += c_tot
        p_row["thinking_turns"] += th_n

        acc["by_archetype"][arch]["chat_count"] += 1
        acc["by_archetype"][arch]["turn_count"] += turns_n
        acc["by_archetype"][arch]["total_tokens"] += c_tot

    @classmethod
    def _ingestHeader(
        cls,
        acc: Dict[str, Any],
        hdr: Mapping[str, Any],
        h_prov: str,
        prov_doc: Optional[Mapping[str, Any]],
        idx_th_turns: int = 0,
    ) -> None:
        """Accumulate one matched chat header and provenance doc into acc."""
        acct = str(hdr.get("account") or "default")
        cid = str(hdr.get("chat_id") or "").lower()
        arch = str(hdr.get("archetype") or "other")
        if arch not in acc["by_archetype"]:
            arch = "other"

        turns_n = int(hdr.get("turn_count") or 0)
        c_ptok = int(hdr.get("prompt_tokens") or 0)
        c_ttok = int(hdr.get("thinking_tokens") or 0)
        c_rtok = int(hdr.get("response_tokens") or 0)
        c_tot = int(hdr.get("total_tokens") or (c_ptok + c_ttok + c_rtok))
        prov_th = cls._countProvThinking(prov_doc)
        th_n = max(
            int(hdr.get("thinking_turn_count") or 0),
            idx_th_turns,
            prov_th,
            1 if c_ttok > 0 else 0,
        )
        if turns_n > 0:
            th_n = min(th_n, turns_n)
        has_th = (
            th_n > 0 or c_ttok > 0 or int(hdr.get("thinking_chars") or 0) > 0
        )
        has_prov = prov_doc is not None
        sources = cls.resolveSources(hdr, prov_doc)

        cnt = acc["counts"]
        cnt["chats"] += 1
        cnt["turns"] += turns_n
        cnt["p_tok"] += c_ptok
        cnt["t_tok"] += c_ttok
        cnt["r_tok"] += c_rtok
        cnt["all_tok"] += c_tot
        cnt["atts"] += int(hdr.get("attachment_count") or 0)
        cnt["th_chats"] += int(has_th)
        cnt["th_turns"] += th_n
        cnt["prov_chats"] += int(has_prov)
        cnt["multi_chats"] += int(len(sources) >= 2)
        cnt["three_chats"] += int(len(sources) >= 3)
        cnt["prov_multi_turns"] += cls._accumProvTurns(
            prov_doc, acc["prov_turns_by_src"]
        )
        for s in sources:
            if s in acc["chats_by_src"]:
                acc["chats_by_src"][s] += 1
        first_ymd = str(hdr.get("first_date_ymd") or "").strip()
        last_ymd = str(
            hdr.get("last_date_ymd") or hdr.get("date_ymd") or ""
        ).strip()
        for d_val in (first_ymd, last_ymd):
            if store.IntermediaryStore.isValidYmd(d_val):
                acc["dates"].append(d_val)

        cls._recordRollups(
            acc, acct, h_prov, arch, turns_n, c_tot, has_th, has_prov, th_n
        )
        sort_key = (
            float(hdr.get("sort_epoch") or hdr.get("last_epoch") or 0.0),
            str(hdr.get("last_turn_at") or last_ymd or ""),
            cid,
        )
        acc["recent"].append(
            (
                sort_key,
                cls._projectRecentChat(
                    hdr, sources, has_prov, th_n, last_ymd
                ),
            )
        )

    @staticmethod
    def _fallbackDaily(
        recent_pairs: Sequence[Tuple[Tuple[float, str, str], Dict[str, Any]]],
        max_days: int,
    ) -> List[Dict[str, Any]]:
        """Synthesize daily volume from headers when days/*.jsonl is absent."""
        by_ymd: Dict[str, Dict[str, int]] = {}
        for _sk, item in recent_pairs:
            ymd = str(item.get("last_date_ymd") or "")
            if store.IntermediaryStore.isValidYmd(ymd):
                fb = by_ymd.setdefault(
                    ymd,
                    {
                        "chat_count": 0,
                        "turn_count": 0,
                        "thinking_turns": 0,
                        "total_tokens": 0,
                    },
                )
                fb["chat_count"] += 1
                fb["turn_count"] += int(item["turn_count"])
                fb["thinking_turns"] += int(item["thinking_turn_count"])
                fb["total_tokens"] += int(item["total_tokens"])
        rows = [{"date_ymd": k, **by_ymd[k]} for k in sorted(by_ymd)]
        return rows[-max(1, max_days) : ]

    def _formatOverviewPayload(
        self,
        acc: Mapping[str, Any],
        accounts: Sequence[str],
        daily: Sequence[Mapping[str, Any]],
        account: Optional[str],
        eff_prov: str,
        max_days: int,
        recent_limit: int,
    ) -> Dict[str, Any]:
        """Assemble the structured overview response dictionary from acc."""
        cnt = acc["counts"]
        dates = acc["dates"]
        tot_c, tot_t = cnt["chats"], cnt["turns"]
        chat_pct = round((100.0 * cnt["th_chats"] / tot_c), 1) if tot_c else 0.0
        turn_pct = round((100.0 * cnt["th_turns"] / tot_t), 1) if tot_t else 0.0
        return {
            "ok": True,
            "generated_at": self._isoNow(),
            "filters": {
                "account": account or "all",
                "provider": eff_prov,
                "max_days": int(max_days),
            },
            "accounts": list(accounts),
            "totals": {
                "chat_count": tot_c,
                "turn_count": tot_t,
                "prompt_tokens": cnt["p_tok"],
                "thinking_tokens": cnt["t_tok"],
                "response_tokens": cnt["r_tok"],
                "total_tokens": cnt["all_tok"],
                "attachment_count": cnt["atts"],
                "first_date_ymd": min(dates) if dates else None,
                "last_date_ymd": max(dates) if dates else None,
            },
            "by_account": acc["by_account"],
            "by_provider": acc["by_provider"],
            "by_archetype": acc["by_archetype"],
            "source_coverage": {
                "chats_by_source": acc["chats_by_src"],
                "multi_source_chats": cnt["multi_chats"],
                "three_source_chats": cnt["three_chats"],
                "provenance_tracked_chats": cnt["prov_chats"],
                "provenance_turns_by_source": acc["prov_turns_by_src"],
                "provenance_multi_source_turns": cnt["prov_multi_turns"],
            },
            "thinking_coverage": {
                "chats_with_thinking": cnt["th_chats"],
                "chat_coverage_pct": chat_pct,
                "turns_with_thinking": cnt["th_turns"],
                "turn_coverage_pct": turn_pct,
                "thinking_tokens": cnt["t_tok"],
            },
            "daily_volume": list(daily),
            "recent_chats": [
                pair[1] for pair in acc["recent"][ : max(1, int(recent_limit))]
            ],
        }

    def buildOverview(
        self,
        account: Optional[str] = None,
        provider: Optional[str] = None,
        max_days: int = 30,
        recent_limit: int = 20,
    ) -> Dict[str, Any]:
        """Compile database overview across accounts, providers, and sources."""
        eff_prov = qs.ProviderSpec.normFilter(provider)
        accounts = catalog.ChatCatalog.discoverAccounts(
            self.paths, account=account
        )
        headers = (
            catalog.HeaderCache.loadHeaders(self.paths, accounts)
            if accounts
            else []
        )
        prov_maps = {acct: self.loadProvMap(acct) for acct in accounts}
        th_maps = {acct: self.loadThinkingMap(acct) for acct in accounts}
        acc = self._newAccumulators()

        for hdr in headers:
            h_prov = qs.ProviderSpec.normalize(hdr.get("provider"))
            if eff_prov != qs.ProviderSpec.FILTER_ALL and h_prov != eff_prov:
                continue
            acct = str(hdr.get("account") or "default")
            cid = str(hdr.get("chat_id") or "").lower()
            prov_doc = (prov_maps.get(acct) or {}).get(cid)
            idx_th = int((th_maps.get(acct) or {}).get(cid, 0))
            self._ingestHeader(acc, hdr, h_prov, prov_doc, idx_th_turns=idx_th)

        acc["recent"].sort(key=lambda pair: pair[0], reverse=True)
        daily = self.collectDailyVol(
            accounts, provider_filter=eff_prov, max_days=max_days
        )
        if not daily and acc["recent"]:
            daily = self._fallbackDaily(acc["recent"], max_days)
        return self._formatOverviewPayload(
            acc, accounts, daily, account, eff_prov, max_days, recent_limit
        )

    # Legacy snake_case compatibility aliases.
    resolve_chat_sources = resolveSources
    load_provenance_map = loadProvMap
    load_index_thinking_map = loadThinkingMap
    collect_daily_volume = collectDailyVol
    build_overview = buildOverview
    _iso_now = _isoNow
