"""Single-chat 4-way per-turn provenance and AI Studio cost inspector."""

import argparse
import json
from pathlib import Path
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .CostCalibrator import CostCalibrator
from .QuotaReporter import QuotaReporter
from mxy import qs  # Paths, ProviderSpec
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs.takeout.gemini import catalog, model, store  # ArchetypeClassifier, ChatCatalog, HeaderCache, Chat, Turn, TurnMergePolicy, ChatSyncAuditor, IntermediaryStore, ProvenanceStore


class ChatInspector:
    """Compares Takeout, GemX Live, Harvest, Merged turns, and API costs."""

    SOURCE_TAKEOUT = "google_takeout"
    SOURCE_LIVE = "gemx_live"
    SOURCE_HARVEST = "gemx_harvest"
    SOURCE_CANONICAL = "canonical"
    UPSTREAM_SOURCES = (SOURCE_TAKEOUT, SOURCE_LIVE, SOURCE_HARVEST)
    ALL_COLUMNS = (SOURCE_TAKEOUT, SOURCE_LIVE, SOURCE_HARVEST, SOURCE_CANONICAL)
    ROW_LABELS = {
        SOURCE_TAKEOUT: "Takeout", SOURCE_LIVE: "GemXLive",
        SOURCE_HARVEST: "Harvest", SOURCE_CANONICAL: "Merged",
    }
    SOURCE_CODES = {SOURCE_TAKEOUT: "T", SOURCE_LIVE: "L", SOURCE_HARVEST: "H"}
    FLAG_SHORT = {
        "takeout_citation_redacted": "redact", "takeout_redaction_protected": "red_guard",
        "clipped_prompt": "clip", "clipped_prompt_restored": "clip_fix",
        "broken_leading_gear": "brk_gear", "missing_thinking": "!think",
        "thinking_partial_sources": "part_th", "missing_epoch": "!epoch",
        "missing_stopwatch": "!sw", "empty_prompt": "!prompt", "empty_response": "!resp",
        "prompt_diverged": "p_div", "prompt_stamp_or_ws_diff": "p_ws",
        "response_diverged": "r_div", "thinking_diverged": "t_div",
        "intra_source_revision": "rev", "partial_source_coverage": "part_src",
        "canonical_missing": "!merged",
    }
    DIV_TRIGGERS = frozenset({
        "takeout_citation_redacted", "takeout_redaction_protected",
        "clipped_prompt_restored", "broken_leading_gear", "prompt_diverged",
        "response_diverged", "thinking_diverged", "intra_source_revision",
        "partial_source_coverage", "canonical_missing",
    })

    def __init__(
        self, paths: Optional[Any] = None, clock_fn: Optional[Callable[[], float]] = None
    ) -> None:
        """Bind Paths and optional deterministic epoch clock callback."""
        self.paths: Any = paths if paths is not None else qs.Paths()
        self._clock_fn: Callable[[], float] = clock_fn or time.time

    def resolveChat(
        self, selector: str = "latest", account: Optional[str] = None
    ) -> Tuple[str, str]:
        """Resolve latest, exact, prefix, >=6-hex suffix, or sprint_id."""
        return catalog.ChatSelector.resolveChat(
            self.paths, selector=selector, account=account, allow_latest=True
        )

    def loadCanonical(self, account: str, chat_id: str) -> Optional[Any]:
        """Hydrate union-merged canonical Chat from mirror and Tier-2 stores."""
        clean_cid = store.ProvenanceStore.cleanChatId(chat_id)
        inter_chat = store.IntermediaryStore(self.paths, account).loadChat(clean_cid)
        mirror_dir = self.paths.chatMirrorsDir(account) / clean_cid
        mirror_json = mirror_dir / "chat.json"
        mirror_chat: Optional[Any] = None
        if mirror_json.is_file():
            mirror_chat = model.Chat.fromDict(json.loads(mirror_json.read_text(encoding="utf-8")))
            store.ChatSyncAuditor.hydrateMirrorTurns(mirror_dir, mirror_chat)
            mirror_chat.dedupTurns()
        if mirror_chat is not None and inter_chat is not None:
            merged = model.Chat.fromDict(mirror_chat.toDict())
            merged.mergeChat(inter_chat)
            merged.dedupTurns()
            return merged
        if mirror_chat is not None:
            return mirror_chat
        if inter_chat is not None:
            inter_chat.dedupTurns()
            return inter_chat
        return catalog.HeaderCache.hydrateChat(self.paths, account, clean_cid)

    def _loadLegacyTurns(self, account: str, chat_id: str) -> List[Any]:
        """Collect raw unmerged Turn objects from disk for legacy chats."""
        collected: List[Any] = []
        inter_chat = store.IntermediaryStore(self.paths, account).loadChat(chat_id)
        if inter_chat is not None:
            collected.extend(t for t in inter_chat.turns if t.capture_source == self.SOURCE_TAKEOUT)
        m_dir = self.paths.chatMirrorsDir(account) / chat_id
        t_root = m_dir / "turns"
        if t_root.is_dir():
            for t_file in sorted(t_root.glob("*/turn.json")):
                try:
                    t_obj = model.Turn.fromDict(json.loads(t_file.read_text(encoding="utf-8")))
                except (ValueError, OSError):
                    continue
                think_p = t_file.parent / "thinking.md"
                if not t_obj.thinking_markdown and think_p.is_file():
                    t_obj.thinking_markdown = think_p.read_text(encoding="utf-8")
                collected.append(t_obj)
        elif (m_dir / "chat.json").is_file():
            m_chat = model.Chat.fromDict(json.loads((m_dir / "chat.json").read_text(encoding="utf-8")))
            store.ChatSyncAuditor.hydrateMirrorTurns(m_dir, m_chat)
            collected.extend(m_chat.turns)
        return collected

    @classmethod
    def _matchCanonicalSlot(
        cls, turn: Any, ord_idx: int, slots: Sequence[Dict[str, Any]], used_slots: Set[int]
    ) -> Optional[int]:
        """Find best provenance slot index matching a canonical Turn."""
        t_head = (turn.prompt.markdown or "")[: store.ProvenanceStore.MAX_HEAD_CHARS]
        for idx, slot in enumerate(slots):
            if idx in used_slots:
                continue
            srcs = (slot.get("sources") or {}).values()
            if slot.get("turn_id") == turn.turn_id or any(
                isinstance(s, Mapping) and s.get("turn_id") == turn.turn_id for s in srcs
            ):
                return idx
        if turn.timestamp_epoch > 0.0:
            for idx, slot in enumerate(slots):
                if idx in used_slots:
                    continue
                for s in (slot.get("sources") or {}).values():
                    s_ep = float(s.get("timestamp_epoch") or 0.0)
                    if (
                        s_ep > 0.0
                        and model.TurnMergePolicy.tsMatchCrossFmt(s_ep, turn.timestamp_epoch)
                        and model.Turn.matchPrompts(str(s.get("prompt_head") or ""), t_head)["matched"]
                    ):
                        return idx
        for idx, slot in enumerate(slots):
            if idx not in used_slots and int(slot.get("turn_index") or 0) == ord_idx:
                if any(
                    model.Turn.matchPrompts(str(s.get("prompt_head") or ""), t_head)["matched"]
                    for s in (slot.get("sources") or {}).values()
                ):
                    return idx
        for idx, slot in enumerate(slots):
            if idx not in used_slots and int(slot.get("turn_index") or 0) == ord_idx:
                return idx
        return None

    @classmethod
    def _bestSlotEpoch(cls, slot: Mapping[str, Any]) -> float:
        """Return preferred positive UTC epoch across recorded slot sources."""
        srcs = slot.get("sources") or {}
        for key in cls.UPSTREAM_SOURCES:
            snap = srcs.get(key)
            if isinstance(snap, Mapping) and float(snap.get("timestamp_epoch") or 0.0) > 0.0:
                return float(snap["timestamp_epoch"])
        return 0.0

    @classmethod
    def _matchLegacySlot(
        cls, slots: Sequence[Dict[str, Any]], claimed: Set[int], turn: Any, eff_idx: int, src: str
    ) -> Optional[int]:
        """Locate matching provenance slot for a legacy unmerged Turn."""
        hit = cls._matchCanonicalSlot(turn, eff_idx, slots, claimed)
        if hit is not None:
            s_ep = cls._bestSlotEpoch(slots[hit])
            srcs = slots[hit].get("sources") or {}
            if not (
                src == cls.SOURCE_TAKEOUT and cls.SOURCE_TAKEOUT in srcs
                and s_ep > 0.0 and turn.timestamp_epoch > 0.0 and abs(s_ep - turn.timestamp_epoch) > 3600.0
            ):
                return hit
        t_head = (turn.prompt.markdown or "")[: store.ProvenanceStore.MAX_HEAD_CHARS]
        if len(model.Turn.normPrompt(t_head)) < 16:
            return None
        candidates = [
            (abs(int(slot.get("turn_index") or 0) - eff_idx), idx)
            for idx, slot in enumerate(slots)
            if idx not in claimed and any(
                model.Turn.matchPrompts(str(s.get("prompt_head") or ""), t_head)["matched"]
                for s in (slot.get("sources") or {}).values()
            )
        ]
        return min(candidates)[1] if candidates else None

    @classmethod
    def _sortSlots(cls, slots: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Order turn slots deterministically preserving sparse live indices."""
        if not slots:
            return []
        all_pos = all(cls._bestSlotEpoch(s) > 0.0 for s in slots)
        indices = [int(s.get("turn_index") or 0) for s in slots]
        has_collision = len(set(indices)) != len(indices) or any(idx <= 0 for idx in indices)
        key_fn = (
            (lambda p: (cls._bestSlotEpoch(p[1]), int(p[1].get("turn_index") or 0), p[0]))
            if (all_pos and has_collision)
            else (lambda p: (int(p[1].get("turn_index") or 0), p[0]))
        )
        result = [pair[1] for pair in sorted(enumerate(slots), key=key_fn)]
        if has_collision:
            for pos, slot in enumerate(result, start=1):
                slot["turn_index"] = pos
        return result

    @classmethod
    def _mergeLegacySlots(
        cls, slots: List[Dict[str, Any]], legacy_turns: Sequence[Any]
    ) -> bool:
        """Backfill missing upstream source snapshots in memory from legacy disk."""
        used_legacy = False
        claimed: Set[int] = set()
        for pos, l_turn in enumerate(legacy_turns, start=1):
            src = l_turn.capture_source
            if src not in cls.UPSTREAM_SOURCES:
                continue
            eff_idx = int(l_turn.turn_index or pos)
            snap = store.ProvenanceStore.buildSnapshot(l_turn, source=src, recorded_at="legacy_fallback")
            snap["turn_index"], snap["legacy_fallback"] = eff_idx, True
            slot_i = cls._matchLegacySlot(slots, claimed, l_turn, eff_idx, src)
            if slot_i is None:
                new_slot: Dict[str, Any] = {
                    "turn_index": eff_idx, "turn_id": l_turn.turn_id,
                    "sources": {src: snap}, "anomaly_flags": [],
                }
                store.ProvenanceStore.recomputeSlot(new_slot)
                slots.append(new_slot)
                used_legacy = True
            elif src not in (slots[slot_i].get("sources") or {}):
                slots[slot_i]["sources"] = {**dict(slots[slot_i].get("sources") or {}), src: snap}
                store.ProvenanceStore.recomputeSlot(slots[slot_i])
                used_legacy = True
        return used_legacy

    @classmethod
    def _buildTurnRow(
        cls, turn_idx: int, canonical_turn: Optional[Any],
        slot: Optional[Dict[str, Any]], active_sources: Sequence[str],
    ) -> Dict[str, Any]:
        """Compose a single 4-way aligned turn row with divergence metadata."""
        tid_default = canonical_turn.turn_id if canonical_turn else ""
        work_slot: Dict[str, Any] = {
            "turn_index": turn_idx,
            "turn_id": slot.get("turn_id", "") if slot is not None else tid_default,
            "sources": dict(slot.get("sources") or {}) if slot is not None else {},
            "anomaly_flags": [],
        }
        store.ProvenanceStore.recomputeSlot(work_slot)
        src_map = work_slot["sources"]
        present_up = [s for s in cls.UPSTREAM_SOURCES if isinstance(src_map.get(s), Mapping)]
        can_snap: Optional[Dict[str, Any]] = None
        if canonical_turn is not None:
            can_snap = store.ProvenanceStore.buildSnapshot(
                canonical_turn, source=canonical_turn.capture_source, recorded_at="canonical"
            )
            can_snap["column"] = cls.SOURCE_CANONICAL
            can_snap["contributing_sources"] = list(present_up) or [canonical_turn.capture_source]

        flags = set(work_slot.get("anomaly_flags") or ())
        if len(active_sources) >= 2 and len(present_up) < len(active_sources):
            flags.add("partial_source_coverage")
        if canonical_turn is None:
            flags.add("canonical_missing")
        columns: Dict[str, Optional[Dict[str, Any]]] = {
            s: (dict(src_map[s]) if isinstance(src_map.get(s), Mapping) else None)
            for s in cls.UPSTREAM_SOURCES
        }
        columns[cls.SOURCE_CANONICAL] = can_snap
        return {
            "turn_index": turn_idx,
            "turn_id": tid_default or str(work_slot.get("turn_id") or ""),
            "date_ymd": canonical_turn.date_ymd if canonical_turn else str((can_snap or {}).get("date_ymd") or ""),
            "present_sources": present_up, "has_canonical": canonical_turn is not None,
            "has_divergence": bool(flags & cls.DIV_TRIGGERS),
            "anomaly_flags": sorted(flags), "columns": columns,
        }

    def sourceMatrix(
        self, account: str, chat_id: str, canonical: Any
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """Align canonical Turn 1..N with 3-source provenance and fallbacks."""
        prov_store = store.ProvenanceStore(self.paths, account)
        prov_path = prov_store.provPath(chat_id)
        prov_doc = prov_store.loadProv(chat_id)
        has_prov = prov_doc is not None
        slots: List[Dict[str, Any]] = [
            {
                **dict(entry),
                "sources": {k: dict(v) for k, v in (entry.get("sources") or {}).items() if isinstance(v, Mapping)},
            }
            for entry in ((prov_doc or {}).get("turns") or ()) if isinstance(entry, Mapping)
        ]
        used_legacy = self._mergeLegacySlots(slots, self._loadLegacyTurns(account, chat_id))
        slots = self._sortSlots(slots)
        active_sources = sorted({
            s for sl in slots for s in (sl.get("sources") or {}).keys() if s in self.UPSTREAM_SOURCES
        })
        used_slots: Set[int] = set()
        rows_raw: List[Tuple[int, Optional[Any], Optional[Dict[str, Any]]]] = []
        for ord_idx, c_turn in enumerate(canonical.turns, start=1):
            matched_i = self._matchCanonicalSlot(c_turn, ord_idx, slots, used_slots)
            if matched_i is not None:
                used_slots.add(matched_i)
            rows_raw.append((ord_idx, c_turn, slots[matched_i] if matched_i is not None else None))
        next_idx = len(canonical.turns) + 1
        for s_i, orphan_slot in enumerate(slots):
            if s_i not in used_slots:
                rows_raw.append((int(orphan_slot.get("turn_index") or next_idx), None, orphan_slot))
                next_idx += 1
        rows = [self._buildTurnRow(t_idx, c_turn, sl, active_sources) for t_idx, c_turn, sl in rows_raw]
        meta = {
            "has_provenance_file": has_prov, "used_legacy_fallback": used_legacy,
            "provenance_rel_path": self.paths.lexicalRel(prov_path) if has_prov else None,
            "active_upstream_sources": active_sources,
        }
        return rows, meta

    @classmethod
    def _enrichTurnCosts(
        cls, account: str, canonical: Any, all_rows: List[Dict[str, Any]]
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Attach CostCalibrator per-turn USD onto rows and summarize chat."""
        samples = [t for t in canonical.turns if float(t.timestamp_epoch or 0.0) > 0.0]
        cal_meta = CostCalibrator.calibrateRate(samples)
        rate = float(cal_meta["tok_per_sec"])
        cal = CostCalibrator(default_tok_per_sec=rate)
        base_rows = [
            QuotaReporter.turnTelemetry(t, account=account, provider=canonical.provider)
            for t in canonical.turns
        ]
        enriched = cal.enrichTurns(canonical, base_rows, tok_per_sec=rate)
        by_ord = {idx: row for idx, row in enumerate(enriched, start=1)}
        copy_keys = (
            "gear", "delta_input_tokens", "cached_prefix_tokens", "cumulative_input_tokens",
            "tier_slug", "kv_cache_hit", "kv_storage_usd", "visible_thinking_tokens",
            "calibrated_thinking_tokens", "response_tokens", "visible_output_tokens",
            "calibrated_output_tokens", "kv_cached_visible_usd", "kv_cached_calibrated_usd",
            "uncached_visible_usd", "uncached_calibrated_usd", "calibration_basis",
        )
        for row in all_rows:
            c_row = by_ord.get(int(row["turn_index"])) if row.get("has_canonical") else None
            row["cost"] = {k: c_row[k] for k in copy_keys} if c_row is not None else None
            can_col = row["columns"].get(cls.SOURCE_CANONICAL)
            if c_row is not None and isinstance(can_col, dict):
                for ck in ("kv_cached_calibrated_usd", "uncached_calibrated_usd", "cumulative_input_tokens", "tier_slug"):
                    can_col[ck] = c_row[ck]
        return CostCalibrator.summarizeRows(enriched), cal_meta

    def inspectChat(
        self, selector: str = "latest", account: Optional[str] = None,
        turn_index: Optional[int] = None, diff_only: bool = False,
    ) -> Dict[str, Any]:
        """Build 4-way turn comparison and per-turn AI Studio cost report."""
        if turn_index is not None and int(turn_index) < 1:
            raise ValueError("--turn must be a positive 1-based turn index.")
        eff_acct, chat_id = self.resolveChat(selector=selector, account=account)
        canonical = self.loadCanonical(eff_acct, chat_id)
        if canonical is None:
            raise ValueError(f"Unable to hydrate chat {chat_id!r} for account {eff_acct!r}.")
        all_rows, prov_meta = self.sourceMatrix(eff_acct, chat_id, canonical)
        cost_sum, cal_meta = self._enrichTurnCosts(eff_acct, canonical, all_rows)
        source_counts = {
            s: sum(1 for r in all_rows if r["columns"].get(s) is not None)
            for s in self.ALL_COLUMNS
        }
        div_count = sum(1 for r in all_rows if r["has_divergence"])
        filtered = [
            r for r in all_rows
            if (turn_index is None or int(r["turn_index"]) == int(turn_index))
            and (not diff_only or r["has_divergence"])
        ]
        first_ymd, last_ymd = canonical.dateSpanYmd()
        return {
            "ok": True, "chat_id": canonical.chat_id, "account": eff_acct,
            "provider": canonical.provider,
            "provider_short": qs.ProviderSpec.shortCode(canonical.provider),
            "archetype": catalog.ArchetypeClassifier.classifyArchetype(canonical),
            "title": canonical.title(), "url": canonical.url, "sprint_id": canonical.sprint_id,
            "first_date_ymd": first_ymd, "last_date_ymd": last_ymd,
            "total_turns": len(all_rows), "shown_turns": len(filtered),
            "divergent_turns": div_count, "filter_turn": turn_index, "diff_only": bool(diff_only),
            "source_turn_counts": source_counts, "summary_stats": canonical.summaryStats(),
            "calibration": cal_meta, "cost_summary": cost_sum,
            "subscription_shares": CostCalibrator.chatSubShares(cost_sum),
            "provenance": prov_meta, "turns": filtered,
        }

    @staticmethod
    def _fmtTok(val: int) -> str:
        """Format token integer into compact ASCII string."""
        if val >= 1_000_000:
            return f"{val / 1_000_000.0:.1f}M"
        if val >= 10_000:
            return f"{int(round(val / 1000.0))}k"
        return f"{val / 1000.0:.1f}k" if val >= 1_000 else str(val)

    @classmethod
    def _formatColCells(
        cls, col_key: str, snap: Optional[Mapping[str, Any]]
    ) -> Tuple[str, str, str, str, str]:
        """Format (timestamp, tokens, stopwatch, attachments, flags) cells."""
        if snap is None:
            return ("ABSENT", "-", "-", "-", "-")
        utc = str(snap.get("timestamp_utc") or snap.get("timestamp_iso") or "").strip()
        if "T" in utc:
            ts_txt = utc.split("T", 1)[1][:15]
        elif float(snap.get("timestamp_epoch") or 0.0) <= 0.0:
            ts_txt = "(no-epoch)"
        else:
            ts_txt = str(snap.get("date_ymd") or "-")
        tok_txt = (
            f"{cls._fmtTok(int(snap.get('prompt_tokens') or 0))}/"
            f"{cls._fmtTok(int(snap.get('thinking_tokens') or 0))}/"
            f"{cls._fmtTok(int(snap.get('response_tokens') or 0))}"
        )
        ttft, strm, th_sec = snap.get("ttft_ms"), snap.get("stream_ms"), snap.get("thought_duration_sec")
        if ttft is not None and strm is not None:
            sw_txt = f"{ttft / 1000.0:.1f}s/{strm / 1000.0:.1f}s"
        elif snap.get("turn_wall_ms") is not None:
            sw_txt = f"w={snap['turn_wall_ms'] / 1000.0:.1f}s"
        elif th_sec is not None:
            sw_txt = f"th={float(th_sec):.1f}s"
        else:
            sw_txt = "-"
        att_txt = str(int(snap.get("attachment_count") or 0))
        if col_key == cls.SOURCE_CANONICAL:
            contrib = [cls.SOURCE_CODES.get(s, "?") for s in (snap.get("contributing_sources") or ())]
            fl_txt = "+".join(contrib) if contrib else "ok"
        else:
            raw_flags = [cls.FLAG_SHORT.get(f, f[:7]) for f in (snap.get("anomaly_flags") or ())]
            if snap.get("legacy_fallback"):
                raw_flags.append("leg")
            fl_txt = ",".join(raw_flags) if raw_flags else "ok"
        return (ts_txt[:15], tok_txt[:17], sw_txt[:13], att_txt[:3], fl_txt[:17])

    @classmethod
    def _renderTurnBlock(cls, row: Mapping[str, Any]) -> List[str]:
        """Render <=80-column 4-way source lines for a single turn row."""
        t_idx = int(row.get("turn_index") or 0)
        ymd = str(row.get("date_ymd") or "undated")[:10]
        tid8 = str(row.get("turn_id") or "")[:8]
        r_flags = [cls.FLAG_SHORT.get(f, f[:8]) for f in (row.get("anomaly_flags") or ())]
        st_tag = ("FLAGS:" + ",".join(r_flags)) if r_flags else "CLEAN"
        c_info = row.get("cost")
        c_tag = (
            f" | KV {float(c_info['kv_cached_calibrated_usd']):.3f}/Unc {float(c_info['uncached_calibrated_usd']):.3f}"
            if isinstance(c_info, Mapping) else ""
        )
        block = [
            f"Turn {t_idx:03d} [{ymd}] id={tid8} | {st_tag}{c_tag}"[:80],
            "  Source   Timestamp       P/T/R Tok         Stopwatch     Att Flags"[:80],
        ]
        cols = row.get("columns") or {}
        for col_key in cls.ALL_COLUMNS:
            lbl = cls.ROW_LABELS[col_key]
            ts_c, tk_c, sw_c, at_c, fl_c = cls._formatColCells(col_key, cols.get(col_key))
            block.append(f"  {lbl:<8} {ts_c:<15} {tk_c:<17} {sw_c:<13} {at_c:>3} {fl_c}".rstrip()[:80])
        block.append("-" * 80)
        return block

    @classmethod
    def formatReport(cls, report: Mapping[str, Any]) -> str:
        """Render <=80-column zero-backtick 4-way chat inspection report."""
        cid, acct = str(report.get("chat_id") or ""), str(report.get("account") or "")
        prov, arch = str(report.get("provider_short") or "GEM"), str(report.get("archetype") or "other")
        tot = int(report.get("total_turns") or 0)
        sc = report.get("source_turn_counts") or {}
        p_mode = "ledger" if (report.get("provenance") or {}).get("has_provenance_file") else "legacy"
        cm = report.get("cost_summary") or {}
        kv_u = float(cm.get("kv_cached_calibrated_usd") or 0.0)
        unc_u = float(cm.get("uncached_calibrated_usd") or 0.0)
        title_clean = (
            str(report.get("title") or "")
            .replace("\x60", "'").replace("\x24", "USD ")
            .replace("\u2014", "-").replace("\u2013", "-")
        )
        lines = [
            f"=== QS 4-Way Chat: {cid[:24]} ({acct[:16]} | {prov} | {arch}) ==="[:80],
            f"Title  : {title_clean}"[:80],
            (
                f"Sources: T={sc.get(cls.SOURCE_TAKEOUT, 0)}/{tot} "
                f"L={sc.get(cls.SOURCE_LIVE, 0)}/{tot} "
                f"H={sc.get(cls.SOURCE_HARVEST, 0)}/{tot} "
                f"M={sc.get(cls.SOURCE_CANONICAL, 0)} | Diffs={report.get('divergent_turns', 0)} ({p_mode})"
            )[:80],
            f"AI Cost: KV-Cached {kv_u:.2f} USD | Stateless {unc_u:.2f} USD"[:80],
            "-" * 80,
        ]
        turns = report.get("turns") or []
        if not turns:
            lines.append("No matching turns to display.")
            return "\n".join(lines)
        for row in turns:
            lines.extend(cls._renderTurnBlock(row))
        return "\n".join(lines)

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register zero-CWD inspect-chat subcommand on qs_takeout.py."""
        p_ins = sub.add_parser(
            "inspect-chat",
            help="Compare one chat turn-by-turn across Takeout, Live, Harvest, and Merged.",
        )
        p_ins.add_argument(
            "chat_selector", nargs="?", default="latest", metavar="CHAT_ID_OR_LATEST",
            help="Chat ID, prefix, >=6-hex suffix, sprint_id, @chat:id, or latest.",
        )
        p_ins.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_ins.add_argument("--turn", type=int, default=None, dest="turn_index", metavar="K")
        p_ins.add_argument("--diff-only", action="store_true", dest="diff_only")
        p_ins.add_argument("--json", action="store_true", dest="as_json")
        p_ins.add_argument("-o", "--output", default=None, metavar="PATH")
        return p_ins

    @classmethod
    def runCli(
        cls, paths: Any, args: argparse.Namespace,
        clock_fn: Optional[Callable[[], float]] = None,
    ) -> int:
        """Execute inspect-chat subcommand and emit <=80-col output or JSON."""
        sel = getattr(args, "chat_selector", None) or getattr(args, "selector", None) or "latest"
        report = cls(paths=paths, clock_fn=clock_fn).inspectChat(
            selector=sel, account=getattr(args, "account", None),
            turn_index=getattr(args, "turn_index", None),
            diff_only=bool(getattr(args, "diff_only", False)),
        )
        out_raw = getattr(args, "output", None)
        out_rel: Optional[str] = None
        if out_raw:
            out_path = Path(out_raw).expanduser().resolve()
            out_rel = paths.lexicalRel(out_path)
            report["output_rel_path"] = out_rel
        if bool(getattr(args, "as_json", False)):
            payload_txt = json.dumps(report, indent=2, ensure_ascii=False)
            if out_raw:
                workspace.AtomicFileWriter.write_text_atomic(
                    Path(out_raw).expanduser().resolve(), payload_txt + "\n"
                )
            print(payload_txt)
            return 0
        rendered = cls.formatReport(report)
        if out_raw and out_rel is not None:
            workspace.AtomicFileWriter.write_text_atomic(
                Path(out_raw).expanduser().resolve(), rendered + "\n"
            )
        print(rendered)
        if out_rel is not None:
            print(f"  Output: {out_rel}")
        return 0

def _bindChatInspectorAliases() -> None:
    """Bind legacy snake_case method descriptors onto ChatInspector."""
    for alias, target in (
        ("resolve_target_chat", "resolveChat"),
        ("resolve_chat", "resolveChat"),
        ("load_canonical_chat", "loadCanonical"),
        ("load_canonical", "loadCanonical"),
        ("collect_source_matrix", "sourceMatrix"),
        ("source_matrix", "sourceMatrix"),
        ("build_source_matrix", "sourceMatrix"),
        ("inspect_chat", "inspectChat"),
        ("format_report", "formatReport"),
        ("configure_subparser", "configureParser"),
        ("configure_parser", "configureParser"),
        ("run_cli", "runCli"),
        ("_load_legacy_fallback_turns", "_loadLegacyTurns"),
        ("_match_canonical_to_slot", "_matchCanonicalSlot"),
        ("_merge_legacy_into_slots", "_mergeLegacySlots"),
        ("_build_turn_row", "_buildTurnRow"),
        ("_fmt_tok", "_fmtTok"),
        ("_format_column_cells", "_formatColCells"),
    ):
        setattr(ChatInspector, alias, ChatInspector.__dict__[target])


_bindChatInspectorAliases()
