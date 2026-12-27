"""Content-aligned harvest date-shadow healer and dry-run state builder."""

import hashlib
import json
from pathlib import Path
import shutil
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from mxy.core import workspace  # AtomicFileWriter
from mxy.qs.takeout.gemini import model  # Chat, ChatMerger, Prompt, Response, Turn


class DateShadowHealer:
    """Heals harvest fallback dates from Takeout timestamps and builds sims."""

    @classmethod
    def loadSlotRecords(cls, mirror_dir: Path) -> List[Dict[str, Any]]:
        """Load raw turns/{NNN} folder records with on-disk Markdown text."""
        turns_root = mirror_dir / "turns"
        if not turns_root.is_dir():
            return []
        chat_id, c_json = mirror_dir.name, mirror_dir / "chat.json"
        if c_json.is_file():
            c_raw = json.loads(c_json.read_text(encoding="utf-8"))
            if isinstance(c_raw, Mapping) and c_raw.get("chat_id"):
                chat_id = str(c_raw["chat_id"])
        records: List[Dict[str, Any]] = []
        ordered_dirs = sorted(
            turns_root.iterdir(),
            key=lambda p: (int(p.name) if p.name.isdigit() else 0, p.name),
        )
        for child in ordered_dirs:
            if not child.is_dir() or not child.name.isdigit():
                continue
            d_slot = int(child.name)
            t_json = child / "turn.json"
            p_f, r_f, th_f = child / "prompt.md", child / "response.md", child / "thinking.md"
            raw_t = json.loads(t_json.read_text(encoding="utf-8")) if t_json.is_file() else {}
            p_d = p_f.read_text(encoding="utf-8").rstrip("\n") if p_f.is_file() else None
            r_d = r_f.read_text(encoding="utf-8").rstrip("\n") if r_f.is_file() else None
            th_d = th_f.read_text(encoding="utf-8").rstrip("\n") if th_f.is_file() else None
            if raw_t and isinstance(raw_t.get("prompt"), Mapping) and isinstance(raw_t.get("response"), Mapping):
                hyd = dict(raw_t)
                p_map, r_map = dict(raw_t["prompt"]), dict(raw_t["response"])
                if p_d is not None and p_d != p_map.get("markdown"):
                    hyd["prompt"] = {**p_map, "markdown": p_d, "sha256": "", "token_count": None}
                if r_d is not None and r_d != r_map.get("markdown"):
                    hyd["response"] = {**r_map, "markdown": r_d, "sha256": "", "token_count": None}
                if th_d is not None and (th_d or None) != raw_t.get("thinking_markdown"):
                    hyd["thinking_markdown"] = th_d or None
                    hyd["thinking_tokens"], hyd["total_tokens"] = None, None
                turn_obj = model.Turn.fromDict({**hyd, "chat_id": chat_id})
            else:
                turn_obj = model.Turn(
                    chat_id=chat_id, timestamp_iso="", timestamp_utc="", timestamp_epoch=0.0,
                    date_ymd="0000-00-00", prompt=model.Prompt(p_d or ""),
                    response=model.Response(r_d or ""), turn_index=d_slot,
                    thinking_markdown=th_d or None, capture_source=model.Turn.CAPTURE_GEMX_LIVE,
                )
            j_idx = raw_t.get("turn_index")
            records.append({
                "dir_path": child, "dir_name": child.name, "dir_slot": d_slot,
                "json_turn_index": int(j_idx) if j_idx is not None else d_slot,
                "prompt_disk": p_d, "response_disk": r_d, "thinking_disk": th_d, "turn": turn_obj,
            })
        return records

    @classmethod
    def assembleChat(
        cls,
        mirror_dir: Path,
        report: Mapping[str, Any],
        inter_chat: Optional[Any],
        prov_doc: Optional[Mapping[str, Any]],
        clean_turn_fn: Callable[[Any], Tuple[Any, List[str], List[str]]],
        hint_slot_fn: Callable[[Any], Optional[int]],
    ) -> Tuple[Any, Set[int]]:
        """Build healed, cleaned, slot-ordered Chat in memory without disk I/O."""
        c_json = mirror_dir / "chat.json"
        base_raw = (
            json.loads(c_json.read_text(encoding="utf-8"))
            if c_json.is_file() else {"chat_id": report["chat_id"], "turns": []}
        )
        slots = cls.loadSlotRecords(mirror_dir)
        healed_turns, _ = cls.healTurns(
            [rec["turn"] for rec in slots], inter_chat=inter_chat, prov_doc=prov_doc
        )
        by_slot: Dict[int, Any] = {
            int(rec["dir_slot"]): healed_t for rec, healed_t in zip(slots, healed_turns)
        }
        dup_slots: Set[int] = set()
        dirty_slots: Set[int] = {int(s["turn_index"]) for s in report["date_shadows"]}
        for ghost in report.get("ghost_duplicates") or ():
            d_s, k_s = int(ghost["dup_slot"]), int(ghost["kept_slot"])
            if d_s in by_slot and k_s in by_slot and d_s != k_s:
                cls._mergeTurnFields(by_slot[k_s], by_slot[d_s])
                dup_slots.add(d_s)
                dirty_slots.add(k_s)
        cleaned_slots: List[Tuple[Tuple[int, float, int], Any]] = []
        for rec in slots:
            if int(rec["dir_slot"]) in dup_slots:
                continue
            clean_t, chips, dunders = clean_turn_fn(by_slot[int(rec["dir_slot"])])
            if chips or dunders:
                dirty_slots.add(rec["dir_slot"])
            hint = hint_slot_fn(clean_t) or rec["json_turn_index"] or rec["dir_slot"]
            ep = float(clean_t.timestamp_epoch or 0.0)
            key = (0, ep, int(hint)) if ep > 0.0 else (1, float(hint), rec["dir_slot"])
            cleaned_slots.append((key, clean_t))
        has_shifts = bool(report["slot_shifts"])
        ordered = [
            t for _k, t in (sorted(cleaned_slots, key=lambda x: x[0]) if has_shifts else cleaned_slots)
        ]
        chat_obj = model.Chat.fromDict({**base_raw, "turns": [t.toDict() for t in ordered]})
        if has_shifts and inter_chat is not None:
            chat_obj = cls.syncInterChat(
                inter_chat.account, chat_obj, inter_chat, clean_turn_fn=clean_turn_fn
            )
        else:
            chat_obj.dedupTurns()
            for pos, turn in enumerate(chat_obj.turns, start=1):
                turn.turn_index = pos
        return chat_obj, dirty_slots

    @staticmethod
    def _iterProvSlots(
        prov_doc: Optional[Mapping[str, Any]],
    ) -> List[Mapping[str, Any]]:
        """Extract normalized slot dictionaries from a provenance document."""
        if not isinstance(prov_doc, Mapping):
            return []
        raw_turns = prov_doc.get("turns")
        if isinstance(raw_turns, Mapping):
            return [v for v in raw_turns.values() if isinstance(v, Mapping)]
        if isinstance(raw_turns, Sequence) and not isinstance(
            raw_turns, (str, bytes)
        ):
            return [v for v in raw_turns if isinstance(v, Mapping)]
        return []

    @classmethod
    def _matchProvTakeout(
        cls, turn: Any, prov_slots: Sequence[Mapping[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        """Find a matching positive-epoch Takeout snapshot in provenance."""
        p_sha, p_md = turn.prompt.sha256, turn.prompt.markdown or ""
        for slot in prov_slots:
            sources = slot.get("sources")
            to_snap = sources.get("google_takeout") if isinstance(sources, Mapping) else None
            if not isinstance(to_snap, Mapping):
                continue
            ep = float(to_snap.get("timestamp_epoch") or 0.0)
            ymd = str(to_snap.get("date_ymd") or "").strip()
            if ep <= 0.0 or not ymd or ymd == "0000-00-00":
                continue
            snap_sha, head = str(to_snap.get("prompt_sha256") or ""), str(to_snap.get("prompt_head") or "")
            matched = bool(p_sha and snap_sha and p_sha == snap_sha)
            if not matched and p_md and head:
                matched = bool(model.Turn.matchPrompts(p_md, head)["matched"])
            if matched:
                utc_s = str(to_snap.get("timestamp_utc") or "")
                return {
                    "timestamp_iso": str(to_snap.get("timestamp_iso") or utc_s),
                    "timestamp_utc": utc_s, "timestamp_epoch": ep,
                    "date_ymd": ymd, "timestamp_raw": "", "source": "provenance_takeout",
                }
        return None

    @classmethod
    def _alignSources(
        cls,
        turns: Sequence[Any],
        inter_chat: Optional[Any] = None,
        prov_doc: Optional[Mapping[str, Any]] = None,
    ) -> Dict[int, Dict[str, Any]]:
        """Map 0-based turn offsets to authoritative Takeout time metadata."""
        resolved: Dict[int, Dict[str, Any]] = {}
        inter_turns = list(inter_chat.turns) if inter_chat is not None else []
        mk_auth = lambda s: {
            "timestamp_iso": s.timestamp_iso or s.timestamp_utc,
            "timestamp_utc": s.timestamp_utc,
            "timestamp_epoch": float(s.timestamp_epoch),
            "date_ymd": s.date_ymd,
            "timestamp_raw": s.timestamp_raw,
            "source": s.capture_source,
        }
        if turns and inter_turns:
            anchors = model.ChatMerger.dpAlignAnchors(turns, inter_turns)
            paired_idx = {idx_a for idx_a, _b, _m in anchors}
            for idx_a, idx_b, _meta in anchors:
                src = inter_turns[idx_b]
                if float(src.timestamp_epoch or 0.0) > 0.0 and src.date_ymd:
                    resolved[idx_a] = mk_auth(src)
            for idx_a, turn in enumerate(turns):
                if idx_a in paired_idx:
                    continue
                twin, _ = model.TurnMergePolicy.selectBestTwin(
                    inter_turns, turn, allow_index_shift=True
                )
                if twin is not None and float(twin.timestamp_epoch or 0.0) > 0.0 and twin.date_ymd:
                    resolved[idx_a] = mk_auth(twin)
        prov_slots = cls._iterProvSlots(prov_doc)
        if prov_slots:
            for idx_a, turn in enumerate(turns):
                if idx_a not in resolved:
                    hit = cls._matchProvTakeout(turn, prov_slots)
                    if hit is not None:
                        resolved[idx_a] = hit
        return resolved

    @staticmethod
    def _needsShadowHeal(turn: Any, auth: Mapping[str, Any]) -> bool:
        """Return True when turn holds a zero-epoch fallback date shadow."""
        if float(turn.timestamp_epoch or 0.0) > 0.0:
            return False
        auth_ep = float(auth.get("timestamp_epoch") or 0.0)
        auth_ymd = str(auth.get("date_ymd") or "").strip()
        if auth_ep <= 0.0 or not auth_ymd or auth_ymd == "0000-00-00":
            return False
        cur_ymd = str(turn.date_ymd or "").strip()
        return cur_ymd != auth_ymd or not str(turn.timestamp_utc or "").strip()

    @staticmethod
    def _applyTimestamp(turn: Any, auth: Mapping[str, Any]) -> Any:
        """Clone turn with healed Takeout timestamp fields and fresh turn_id."""
        raw = turn.toDict()
        utc_str = str(auth.get("timestamp_utc") or auth.get("timestamp_iso") or "")
        iso_str = str(auth.get("timestamp_iso") or utc_str)
        raw["timestamp_iso"] = iso_str
        raw["timestamp_utc"] = utc_str
        raw["timestamp_epoch"] = float(auth["timestamp_epoch"])
        raw["date_ymd"] = str(auth["date_ymd"])
        if not raw.get("timestamp_raw") and auth.get("timestamp_raw"):
            raw["timestamp_raw"] = str(auth["timestamp_raw"])
        raw["turn_id"] = model.Turn.computeId(
            turn.chat_id, utc_str, turn.prompt.sha256
        )
        return model.Turn.fromDict(raw)

    @classmethod
    def findShadows(
        cls,
        turns: Sequence[Any],
        inter_chat: Optional[Any] = None,
        prov_doc: Optional[Mapping[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Detect content-aligned harvest_date_shadow turns read-only."""
        auth_map = cls._alignSources(turns, inter_chat=inter_chat, prov_doc=prov_doc)
        shadows: List[Dict[str, Any]] = []
        for pos, turn in enumerate(turns, start=1):
            auth = auth_map.get(pos - 1)
            if auth is None or not cls._needsShadowHeal(turn, auth):
                continue
            slot = int(turn.turn_index) if turn.turn_index is not None else pos
            shadows.append({
                "turn_index": slot, "shadow_ymd": turn.date_ymd,
                "healed_ymd": str(auth["date_ymd"]),
                "timestamp_utc": str(auth.get("timestamp_utc") or ""),
                "source": str(auth.get("source") or "google_takeout"),
            })
        return shadows

    @classmethod
    def healTurns(
        cls,
        turns: Sequence[Any],
        inter_chat: Optional[Any] = None,
        prov_doc: Optional[Mapping[str, Any]] = None,
    ) -> Tuple[List[Any], List[Dict[str, Any]]]:
        """Return turns copy with harvest_date_shadow timestamps healed."""
        auth_map = cls._alignSources(turns, inter_chat=inter_chat, prov_doc=prov_doc)
        out_turns, healed = [], []
        for pos, turn in enumerate(turns, start=1):
            auth = auth_map.get(pos - 1)
            if auth is not None and cls._needsShadowHeal(turn, auth):
                slot = int(turn.turn_index) if turn.turn_index is not None else pos
                healed.append({
                    "turn_index": slot, "shadow_ymd": turn.date_ymd,
                    "healed_ymd": str(auth["date_ymd"]),
                    "timestamp_utc": str(auth.get("timestamp_utc") or ""),
                    "source": str(auth.get("source") or "google_takeout"),
                })
                out_turns.append(cls._applyTimestamp(turn, auth))
            else:
                out_turns.append(turn)
        return out_turns, healed

    @classmethod
    def healChatPair(
        cls,
        mirror_chat: Any,
        inter_chat: Optional[Any],
        prov_doc: Optional[Mapping[str, Any]] = None,
    ) -> int:
        """Heal harvest_date_shadow turns across mirror and inter Chats."""
        m_turns, m_healed = cls.healTurns(
            mirror_chat.turns, inter_chat=inter_chat, prov_doc=prov_doc
        )
        if m_healed:
            mirror_chat.turns = m_turns
        i_healed: List[Dict[str, Any]] = []
        if inter_chat is not None:
            i_turns, i_healed = cls.healTurns(
                inter_chat.turns, inter_chat=mirror_chat, prov_doc=prov_doc
            )
            if i_healed:
                inter_chat.turns = i_turns
        return len(m_healed) + len(i_healed)

    @classmethod
    def syncInterChat(
        cls,
        account: str,
        repaired_mirror: Any,
        inter_chat: Optional[Any],
        clean_turn_fn: Optional[Callable[[Any], Tuple[Any, Any, Any]]] = None,
    ) -> Any:
        """Merge a repaired mirror Chat into an IntermediaryStore Chat copy."""
        m_copy = model.Chat.fromDict(repaired_mirror.toDict())
        m_copy.account = account
        if inter_chat is None:
            return m_copy
        i_copy = model.Chat.fromDict(inter_chat.toDict())
        i_copy.account = account
        if clean_turn_fn is not None:
            for idx, turn in enumerate(i_copy.turns):
                i_copy.turns[idx], _, _ = clean_turn_fn(turn)
        cls.healChatPair(m_copy, i_copy)
        anchors = model.ChatMerger.dpAlignAnchors(i_copy.turns, m_copy.turns)
        for idx_i, idx_m, _meta in anchors:
            i_t, m_t = i_copy.turns[idx_i], m_copy.turns[idx_m]
            if (
                m_t.capture_source != model.Turn.CAPTURE_TAKEOUT
                and m_t.response.char_count > 0
            ):
                i_t.response = m_t.response
                if m_t.thinking_markdown:
                    i_t.thinking_markdown = m_t.thinking_markdown
                    i_t.thinking_tokens = m_t.thinking_tokens
                i_t.response_tokens = m_t.response_tokens
                i_t.total_tokens = m_t.total_tokens
        i_copy.mergeChat(m_copy)
        i_copy.backfillMeta(m_copy)
        i_copy.dedupTurns()
        i_copy.turns, _ = cls.collapseTurns(i_copy.turns)
        return i_copy

    @classmethod
    def buildSimState(
        cls,
        inter_by_id: Mapping[str, Any],
        mirror_by_id: Mapping[str, Tuple[Path, Any]],
        sim_chats: Optional[Mapping[str, Mapping[str, Any]]] = None,
    ) -> Tuple[Dict[str, Any], Dict[str, Tuple[Path, Any]]]:
        """Overlay simulated post-hygiene Chats onto store lookup maps."""
        sim_inter: Dict[str, Any] = dict(inter_by_id)
        sim_mirror: Dict[str, Tuple[Path, Any]] = dict(mirror_by_id)
        for cid, entry in (sim_chats or {}).items():
            m_chat = entry.get("mirror_chat")
            i_chat = entry.get("inter_chat")
            m_dir = entry.get("mirror_dir")
            if m_chat is not None:
                prev_dir = sim_mirror[cid][0] if cid in sim_mirror else Path(str(m_dir or cid))
                # Pass None mirror_dir sentinel on simulated entries so dry-run
                # post-hygiene conflict checks ignore unpruned disk orphan dirs.
                eff_dir = prev_dir if not entry.get("simulated") else None
                sim_mirror[cid] = (eff_dir, m_chat)  # type: ignore[assignment]
            if i_chat is not None:
                sim_inter[cid] = i_chat
        return sim_inter, sim_mirror

    @staticmethod
    def _timingScore(turn: Any) -> Tuple[int, float, int]:
        """Score stopwatch and thought-duration richness for duplicate tie-breaks."""
        sw_cnt = sum(
            1
            for attr in ("staged_at_ms", "sent_at_ms", "first_chunk_at_ms", "completed_at_ms")
            if getattr(turn, attr, None) is not None and int(getattr(turn, attr)) > 0
        )
        raw_dur = getattr(turn, "thought_duration_sec", None)
        dur = float(raw_dur) if raw_dur is not None and float(raw_dur) > 0.0 else 0.0
        has_think = 1 if str(getattr(turn, "thinking_markdown", "") or "").strip() else 0
        return (sw_cnt + (1 if dur > 0.0 else 0), dur, has_think)

    @classmethod
    def normTurnHashes(cls, turn: Any) -> Tuple[str, str]:
        """Compute normalized (prompt_sha256, response_sha256) digests for a Turn."""
        p_norm = model.Turn.normPrompt(str(getattr(turn.prompt, "markdown", "") or ""))
        r_norm = str(getattr(turn.response, "markdown", "") or "").replace("\r\n", "\n").strip()
        p_sha = hashlib.sha256(p_norm.encode("utf-8")).hexdigest() if p_norm else ""
        r_sha = hashlib.sha256(r_norm.encode("utf-8")).hexdigest() if r_norm else ""
        return p_sha, r_sha

    @classmethod
    def findContentMatch(
        cls, existing_turns: Sequence[Any], incoming_turn: Any
    ) -> Optional[Any]:
        """Return an existing Turn matching normalized (prompt_sha256, response_sha256)."""
        inc_hashes = cls.normTurnHashes(incoming_turn)
        if inc_hashes == ("", ""):
            return None
        for cand in existing_turns:
            if cls.normTurnHashes(cand) == inc_hashes:
                return cand
        return None

    @classmethod
    def _turnsMatch(cls, turn_a: Any, turn_b: Any) -> bool:
        """Return True when two turns are exact or expanded-prompt duplicates."""
        pa, ra = cls.normTurnHashes(turn_a)
        pb, rb = cls.normTurnHashes(turn_b)
        if (pa, ra) == ("", "") or (pb, rb) == ("", ""):
            return False
        if (pa, ra) == (pb, rb):
            return True
        if not ra or ra != rb:
            return False
        na = model.Turn.normPrompt(str(getattr(turn_a.prompt, "markdown", "") or ""))
        nb = model.Turn.normPrompt(str(getattr(turn_b.prompt, "markdown", "") or ""))
        if not na or not nb:
            return True
        sh, lg = (na, nb) if len(na) <= len(nb) else (nb, na)
        return len(sh) >= 12 and (
            lg.startswith(sh) or sh in lg or bool(model.Turn.matchPrompts(na, nb)["matched"])
        )

    @classmethod
    def _mergeTurnFields(cls, target: Any, donor: Any) -> None:
        """Merge fuller prompt, response, thinking, attachments, and timings."""
        t_md = str(getattr(target.prompt, "markdown", "") or "")
        d_md = str(getattr(donor.prompt, "markdown", "") or "")
        seen_att = {a.logical_name or a.href for a in target.prompt.attachments if (a.logical_name or a.href)}
        extra_atts = [a for a in donor.prompt.attachments if (a.logical_name or a.href) not in seen_att]
        if len(d_md) > len(t_md):
            nt, nd = model.Turn.normPrompt(t_md), model.Turn.normPrompt(d_md)
            if not nt or nd.startswith(nt) or nt in nd or model.Turn.matchPrompts(nt, nd)["matched"]:
                target.prompt = model.Prompt(
                    markdown=d_md, attachments=[*target.prompt.attachments, *extra_atts],
                    prompt_gear=target.prompt.prompt_gear or donor.prompt.prompt_gear,
                )
                target.prompt_tokens = target.total_tokens = None
                extra_atts = []
        target.upgradePrompt(donor)
        if extra_atts:
            target.prompt.attachments.extend(extra_atts)
        target.upgradeResponse(donor)
        d_th = str(getattr(donor, "thinking_markdown", "") or "")
        t_th = str(getattr(target, "thinking_markdown", "") or "")
        if len(d_th.strip()) > len(t_th.strip()):
            target.thinking_markdown, target.thinking_tokens, target.total_tokens = d_th, donor.thinking_tokens, None
        d_dur = float(getattr(donor, "thought_duration_sec", None) or 0.0)
        t_dur = float(getattr(target, "thought_duration_sec", None) or 0.0)
        if d_dur > t_dur:
            target.thought_duration_sec = donor.thought_duration_sec
        for attr in ("staged_at_ms", "sent_at_ms", "first_chunk_at_ms", "completed_at_ms"):
            if (getattr(target, attr, None) or 0) <= 0 and (getattr(donor, attr, None) or 0) > 0:
                setattr(target, attr, getattr(donor, attr))
        target.backfillFrom(donor)

    @classmethod
    def _findPrefixSuffixRun(cls, turns: Sequence[Any]) -> Tuple[int, int]:
        """Detect a leading partial-harvest window matching a later suffix run."""
        n = len(turns)
        for start in range(2, n - 1):
            if not cls._turnsMatch(turns[0], turns[start]):
                continue
            k = 0
            while k < start and (start + k) < n and cls._turnsMatch(turns[k], turns[start + k]):
                k += 1
            if k >= 2:
                return k, start
        return 0, 0

    @classmethod
    def collapseTurns(
        cls, turns: Sequence[Any]
    ) -> Tuple[List[Any], List[Dict[str, Any]]]:
        """Collapse shifted suffix-duplicate and ghost turns preserving fields."""
        slots = [
            {"dir_slot": idx, "dir_name": f"{idx:03d}", "turn": turn}
            for idx, turn in enumerate(turns, start=1)
        ]
        dups = cls.findGhostDuplicates(slots)
        if not dups:
            return list(turns), []
        by_slot = {int(rec["dir_slot"]): rec["turn"] for rec in slots}
        dup_set: Set[int] = set()
        for item in dups:
            d_s, k_s = int(item["dup_slot"]), int(item["kept_slot"])
            if d_s in by_slot and k_s in by_slot and d_s != k_s:
                cls._mergeTurnFields(by_slot[k_s], by_slot[d_s])
                dup_set.add(d_s)
        kept = [rec["turn"] for rec in slots if int(rec["dir_slot"]) not in dup_set]
        for pos, turn in enumerate(kept, start=1):
            turn.turn_index = pos
        return kept, dups

    @classmethod
    def findGhostDuplicates(
        cls,
        slots: Sequence[Mapping[str, Any]],
        prov_doc: Optional[Mapping[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Detect shifted suffix-duplicate runs, verbatim ghosts, and stale prov."""
        dups: List[Dict[str, Any]] = []
        consumed: Set[int] = set()
        run_len, run_start = cls._findPrefixSuffixRun([r["turn"] for r in slots])
        for idx in range(run_len):
            dup_rec, kept_rec = slots[idx], slots[run_start + idx]
            d_s, k_s = int(dup_rec["dir_slot"]), int(kept_rec["dir_slot"])
            p_sha, r_sha = cls.normTurnHashes(kept_rec["turn"])
            dups.append({
                "dup_slot": d_s, "kept_slot": k_s,
                "dup_dir_name": str(dup_rec.get("dir_name") or f"{d_s:03d}"),
                "prompt_sha256": p_sha, "response_sha256": r_sha,
                "reason": "shifted_suffix_duplicate",
            })
            consumed.add(idx)
        kept_recs, by_resp, tail_dups = [], {}, []
        for idx, rec in enumerate(slots):
            if idx in consumed:
                continue
            p_sha, r_sha = cls.normTurnHashes(rec["turn"])
            if (p_sha, r_sha) == ("", ""):
                continue
            match_i = next(
                (ci for ci in by_resp.get(r_sha, ()) if cls._turnsMatch(kept_recs[ci]["turn"], rec["turn"])),
                None,
            )
            if match_i is None:
                by_resp.setdefault(r_sha, []).append(len(kept_recs))
                kept_recs.append(rec)
                continue
            d_s, k_s = int(rec["dir_slot"]), int(kept_recs[match_i]["dir_slot"])
            tail_dups.append({
                "dup_slot": d_s, "kept_slot": k_s,
                "dup_dir_name": str(rec.get("dir_name") or f"{d_s:03d}"),
                "prompt_sha256": p_sha, "response_sha256": r_sha,
                "reason": "adjacent_ghost_duplicate" if abs(d_s - k_s) == 1 else "trailing_ghost_duplicate",
            })
        if len(tail_dups) >= 2 and all(
            tail_dups[i]["kept_slot"] < tail_dups[i + 1]["kept_slot"]
            for i in range(len(tail_dups) - 1)
        ):
            for item in tail_dups:
                item["reason"] = "shifted_suffix_duplicate"
        dups.extend(tail_dups)
        valid_cap = len(slots) - len(dups)
        if valid_cap > 0 and isinstance(prov_doc, Mapping):
            known_d = {int(d["dup_slot"]) for d in dups}
            raw_t = prov_doc.get("turns")
            p_nums = (
                [int(k) for k in raw_t.keys() if str(k).isdigit()] if isinstance(raw_t, Mapping)
                else [int(v.get("turn_index") or i) for i, v in enumerate(raw_t or (), 1) if isinstance(v, Mapping)]
            )
            for s_num in sorted(set(p_nums)):
                if s_num > valid_cap and s_num not in known_d:
                    dups.append({
                        "dup_slot": s_num, "kept_slot": valid_cap, "dup_dir_name": "",
                        "prompt_sha256": "", "response_sha256": "", "reason": "stale_provenance_slot",
                    })
        return sorted(dups, key=lambda item: item["dup_slot"])

    @classmethod
    def _pruneProvSlots(
        cls, mirror_dir: Path, ghost_records: Sequence[Mapping[str, Any]], valid_turn_count: int,
    ) -> int:
        """Merge duplicate provenance sources and compact turns.json to 1..N."""
        prov_p = mirror_dir / "provenance" / "turns.json"
        if not prov_p.is_file() or valid_turn_count < 0:
            return 0
        raw = json.loads(prov_p.read_text(encoding="utf-8"))
        raw_turns = raw.get("turns") if isinstance(raw, Mapping) else None
        is_list = isinstance(raw_turns, list)
        if not is_list and not isinstance(raw_turns, dict):
            return 0
        turns_map: Dict[int, Dict[str, Any]] = (
            {int(v.get("turn_index") or i): dict(v) for i, v in enumerate(raw_turns, 1) if isinstance(v, Mapping)}
            if is_list else
            {int(k): dict(v) for k, v in raw_turns.items() if str(k).isdigit() and isinstance(v, Mapping)}
        )
        dup_to_kept = {
            int(r["dup_slot"]): int(r["kept_slot"])
            for r in ghost_records if r.get("reason") != "stale_provenance_slot"
        }
        pruned = 0
        for d_s, k_s in dup_to_kept.items():
            d_ent, k_ent = turns_map.get(d_s), turns_map.get(k_s)
            if d_ent is not None and k_ent is not None:
                k_srcs = k_ent.setdefault("sources", {})
                for s_name, s_val in (d_ent.get("sources") or {}).items():
                    if s_name not in k_srcs:
                        k_srcs[s_name] = s_val
            if d_s in turns_map:
                del turns_map[d_s]
                pruned += 1
        compacted_list: List[Dict[str, Any]] = []
        for pos, old_k in enumerate(sorted(turns_map.keys()), start=1):
            if pos > valid_turn_count:
                pruned += 1
                continue
            entry = dict(turns_map[old_k])
            entry["turn_index"] = pos
            compacted_list.append(entry)
        new_turns: Any = compacted_list if is_list else {str(e["turn_index"]): e for e in compacted_list}
        if pruned > 0 or new_turns != raw_turns:
            raw["turns"] = new_turns
            workspace.AtomicFileWriter.write_json_atomic(prov_p, raw)
        return pruned

    @classmethod
    def archiveGhostSlots(
        cls, mirror_dir: Path, ghost_records: Sequence[Mapping[str, Any]],
        dry_run: bool = False, valid_turn_count: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """Non-destructively move duplicate turns/{NNN} folders to _ghost_archive/."""
        turns_root, archive_root, receipts = mirror_dir / "turns", mirror_dir / "_ghost_archive", []
        for rec in ghost_records:
            dup_slot, kept_slot = int(rec["dup_slot"]), int(rec["kept_slot"])
            dir_name = str(rec.get("dup_dir_name") if rec.get("dup_dir_name") is not None else f"{dup_slot:03d}")
            src = (turns_root / dir_name) if dir_name else None
            if src is None or not src.is_dir():
                continue
            base_name = f"turn_{dup_slot:03d}_dup_of_{kept_slot:03d}"
            dst, suffix = archive_root / base_name, 2
            while dst.exists():
                dst, suffix = archive_root / f"{base_name}_{suffix}", suffix + 1
            if not dry_run:
                archive_root.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
            receipts.append({
                "dup_slot": dup_slot, "kept_slot": kept_slot, "source_dir": str(src),
                "archive_dir": str(dst), "archived": not bool(dry_run), "dry_run": bool(dry_run),
            })
        if not dry_run and valid_turn_count is not None:
            cls._pruneProvSlots(mirror_dir, ghost_records, int(valid_turn_count))
        return receipts


def _bindHealerAliases() -> None:
    """Bind snake_case compatibility aliases onto DateShadowHealer."""
    for alias, target in (
        ("load_slot_records", "loadSlotRecords"),
        ("assemble_chat", "assembleChat"),
        ("find_shadows", "findShadows"),
        ("heal_turns", "healTurns"),
        ("heal_chat_pair", "healChatPair"),
        ("sync_inter_chat", "syncInterChat"),
        ("build_sim_state", "buildSimState"),
        ("norm_turn_hashes", "normTurnHashes"),
        ("find_content_match", "findContentMatch"),
        ("collapse_turns", "collapseTurns"),
        ("find_ghost_duplicates", "findGhostDuplicates"),
        ("archive_ghost_slots", "archiveGhostSlots"),
    ):
        setattr(DateShadowHealer, alias, DateShadowHealer.__dict__[target])


_bindHealerAliases()
