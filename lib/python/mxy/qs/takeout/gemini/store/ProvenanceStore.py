"""Non-destructive 3-source per-turn provenance ledger for Gemini chats."""

import datetime
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from mxy import qs  # Paths, ProviderSpec
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs.takeout.gemini import model  # Turn, TurnMergePolicy


class ProvenanceStore:
    """Persists zero-blob takeout, gemx_live, and gemx_harvest snapshots."""

    SCHEMA_VERSION = 1
    SOURCE_TAKEOUT = "google_takeout"
    SOURCE_LIVE = "gemx_live"
    SOURCE_HARVEST = "gemx_harvest"
    SOURCES = (SOURCE_TAKEOUT, SOURCE_LIVE, SOURCE_HARVEST)
    MAX_HEAD_CHARS = 320
    MAX_PRIOR_REVISIONS = 8
    SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
    FORBIDDEN_TRACKED = frozenset(
        {"lib", "bin", "docs", "tests", "config", "ext"}
    )

    def __init__(
        self,
        paths: Optional[Any] = None,
        account: str = "",
        clock_fn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind Paths, target account slug, and optional ISO-8601 UTC clock."""
        self.paths: Any = paths if paths is not None else qs.Paths()
        self.account: str = str(account or "").strip() or "default"
        self._clock_fn: Callable[[], str] = clock_fn or self._defaultUtcNow

    @staticmethod
    def _defaultUtcNow() -> str:
        """Return current ISO-8601 UTC timestamp string."""
        return datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    @classmethod
    def cleanChatId(cls, raw_chat_id: str) -> str:
        """Validate and normalize chat_id into a lowercase safe path stem."""
        cleaned = str(raw_chat_id or "").strip().lower()
        if not cleaned or not cls.SAFE_ID_RE.match(cleaned) or ".." in cleaned:
            raise ValueError(f"Invalid chat_id: {raw_chat_id!r}")
        return cleaned

    def _ensureDataGitignore(self) -> None:
        """Ensure qs/data/.gitignore exists outside tracked source trees."""
        data_root = self.paths.dataDir().resolve()
        try:
            rel = data_root.relative_to(self.paths.projects_root.resolve())
            if any(part in self.FORBIDDEN_TRACKED for part in rel.parts):
                raise ValueError(
                    f"Refusing to write provenance inside tracked path: {data_root}"
                )
        except ValueError as exc:
            if "Refusing to write" in str(exc):
                raise
        data_root.mkdir(parents=True, exist_ok=True)
        gi_path = data_root / ".gitignore"
        if not gi_path.exists():
            workspace.AtomicFileWriter.write_text_atomic(
                gi_path, "*\n!.gitignore\n"
            )

    def provPath(self, chat_id: str) -> Path:
        """Return mirrors/{chat_id}/provenance/turns.json path for account."""
        clean_cid = self.cleanChatId(chat_id)
        return (
            self.paths.chatMirrorsDir(self.account)
            / clean_cid
            / "provenance"
            / "turns.json"
        )

    @classmethod
    def intrinsicFlags(cls, turn: Any, source: str) -> List[str]:
        """Compute single-source cleanliness anomaly flags for a raw Turn."""
        flags: Set[str] = set()
        prompt_md = turn.prompt.markdown or ""
        resp_md = turn.response.markdown or ""
        think_md = turn.thinking_markdown or ""
        lstripped = prompt_md.lstrip()
        if not prompt_md.strip():
            flags.add("empty_prompt")
        if not resp_md.strip():
            flags.add("empty_response")
        if bool(model.Turn.BROKEN_LEADING_GEAR_RE.match(lstripped)) and not lstripped.startswith("["):
            flags.add("broken_leading_gear")
        if model.TurnMergePolicy.hasCitationRedact(resp_md):
            flags.add("takeout_citation_redacted")
        if not think_md.strip():
            flags.add("missing_thinking")
        if float(turn.timestamp_epoch or 0.0) <= 0.0:
            flags.add("missing_epoch")
        if (
            source == cls.SOURCE_LIVE
            and turn.completed_at_ms is None
            and turn.first_chunk_at_ms is None
        ):
            flags.add("missing_stopwatch")
        return sorted(flags)

    @staticmethod
    def _serializeAttachments(turn: Any) -> List[Dict[str, Any]]:
        """Project prompt and response attachments into zero-blob metadata."""
        items: List[Dict[str, Any]] = []
        for att in turn.allAttachments():
            name = (
                att.logical_name
                or att.display_name
                or att.resolved_filename
                or att.href
            )
            items.append(
                {
                    "name": str(name or ""),
                    "role": str(att.role or "prompt_attachment"),
                    "size_bytes": att.size_bytes,
                    "sha256": str(att.sha256 or ""),
                }
            )
        return items

    @classmethod
    def buildSnapshot(
        cls,
        turn: Any,
        source: Optional[str] = None,
        recorded_at: str = "",
        snapshot_id: str = "",
    ) -> Dict[str, Any]:
        """Build a compact zero-blob per-source turn provenance dictionary."""
        eff_src = model.Turn.normSource(source or turn.capture_source)
        prompt_md = turn.prompt.markdown or ""
        think_md = (
            turn.thinking_markdown if turn.thinking_markdown is not None else ""
        )
        resp_md = turn.response.markdown or ""
        has_think = bool(think_md.strip())
        think_sha = (
            hashlib.sha256(think_md.encode("utf-8")).hexdigest()
            if has_think
            else ""
        )
        snaps = set(turn.snapshot_ids)
        if snapshot_id and str(snapshot_id).strip():
            snaps.add(str(snapshot_id).strip())
        atts = cls._serializeAttachments(turn)
        return {
            "capture_source": eff_src,
            "recorded_at_utc": recorded_at or cls._defaultUtcNow(),
            "provider": turn.provider,
            "turn_id": turn.turn_id,
            "turn_index": int(turn.turn_index or 1),
            "timestamp_iso": turn.timestamp_iso,
            "timestamp_utc": turn.timestamp_utc,
            "timestamp_epoch": float(turn.timestamp_epoch or 0.0),
            "date_ymd": turn.date_ymd,
            "has_subsecond": model.TurnMergePolicy.hasSubsecPrecision(turn),
            "prompt_gear": turn.prompt.prompt_gear,
            "prompt_bytes": len(prompt_md.encode("utf-8")),
            "thinking_bytes": len(think_md.encode("utf-8")) if has_think else 0,
            "response_bytes": len(resp_md.encode("utf-8")),
            "prompt_tokens": int(turn.prompt_tokens or 0),
            "thinking_tokens": int(turn.thinking_tokens or 0),
            "response_tokens": int(turn.response_tokens or 0),
            "total_tokens": int(turn.total_tokens or 0),
            "token_count_source": turn.token_count_source,
            "prompt_sha256": turn.prompt.sha256,
            "thinking_sha256": think_sha,
            "response_sha256": turn.response.sha256,
            "has_thinking": has_think,
            "thought_duration_sec": turn.thought_duration_sec,
            "step_count": len(turn.step_headings),
            "staged_at_ms": turn.staged_at_ms,
            "sent_at_ms": turn.sent_at_ms,
            "first_chunk_at_ms": turn.first_chunk_at_ms,
            "completed_at_ms": turn.completed_at_ms,
            "ttft_ms": turn.ttftMs,
            "stream_ms": turn.streamMs,
            "turn_wall_ms": turn.turnWallMs,
            "cell_sha256": turn.cell_sha256,
            "snapshot_ids": sorted(snaps),
            "attachment_count": len(atts),
            "attachments": atts,
            "prompt_head": prompt_md[: cls.MAX_HEAD_CHARS],
            "anomaly_flags": cls.intrinsicFlags(turn, eff_src),
            "prior_revisions": [],
        }

    @staticmethod
    def _contentFingerprint(snap: Mapping[str, Any]) -> Tuple[Any, ...]:
        """Build digest and stopwatch tuple for revision deduplication."""
        return (
            snap.get("prompt_sha256"),
            snap.get("thinking_sha256"),
            snap.get("response_sha256"),
            snap.get("cell_sha256"),
            round(float(snap.get("timestamp_epoch") or 0.0), 3),
            snap.get("staged_at_ms"),
            snap.get("sent_at_ms"),
            snap.get("first_chunk_at_ms"),
            snap.get("completed_at_ms"),
        )

    @classmethod
    def _mergeSourceSnapshot(
        cls,
        existing: Mapping[str, Any],
        incoming: Dict[str, Any],
        only_missing_sources: bool,
    ) -> Tuple[Dict[str, Any], bool]:
        """Merge incoming snapshot into same-source slot keeping revisions."""
        ex_copy = dict(existing)
        union_snaps = sorted(
            set(ex_copy.get("snapshot_ids") or ())
            | set(incoming.get("snapshot_ids") or ())
        )
        if only_missing_sources:
            if union_snaps != list(ex_copy.get("snapshot_ids") or ()):
                ex_copy["snapshot_ids"] = union_snaps
                return ex_copy, True
            return ex_copy, False
        if cls._contentFingerprint(ex_copy) == cls._contentFingerprint(
            incoming
        ):
            changed = union_snaps != list(ex_copy.get("snapshot_ids") or ())
            ex_copy["snapshot_ids"] = union_snaps
            return ex_copy, changed
        prev_item = {k: v for k, v in ex_copy.items() if k != "prior_revisions"}
        prior = [*list(ex_copy.get("prior_revisions") or ()), prev_item]
        incoming["prior_revisions"] = prior[-cls.MAX_PRIOR_REVISIONS :]
        incoming["snapshot_ids"] = union_snaps
        incoming["anomaly_flags"] = sorted(
            {*(incoming.get("anomaly_flags") or ()), "intra_source_revision"}
        )
        return incoming, True

    @classmethod
    def _compareSourcePair(
        cls,
        src_a: str,
        snap_a: Mapping[str, Any],
        src_b: str,
        snap_b: Mapping[str, Any],
        clipped_sources: Set[str],
        slot_flags: Set[str],
    ) -> None:
        """Compare two source snapshots and record divergence or clip flags."""
        head_a = str(snap_a.get("prompt_head") or "")
        head_b = str(snap_b.get("prompt_head") or "")
        pm = model.Turn.matchPrompts(head_a, head_b)
        if pm["matched"] and pm["clipped_side"] in ("a", "b"):
            clipped_sources.add(src_a if pm["clipped_side"] == "a" else src_b)
            slot_flags.add("clipped_prompt_restored")
        elif snap_a.get("prompt_sha256") != snap_b.get("prompt_sha256"):
            same_norm = model.Turn.normPrompt(head_a) == model.Turn.normPrompt(
                head_b
            )
            slot_flags.add(
                "prompt_stamp_or_ws_diff" if same_norm else "prompt_diverged"
            )
        if snap_a.get("response_sha256") != snap_b.get("response_sha256"):
            slot_flags.add("response_diverged")
            red_a = "takeout_citation_redacted" in (
                snap_a.get("anomaly_flags") or ()
            )
            red_b = "takeout_citation_redacted" in (
                snap_b.get("anomaly_flags") or ()
            )
            if red_a != red_b:
                slot_flags.add("takeout_redaction_protected")
        if snap_a.get("has_thinking") and snap_b.get("has_thinking"):
            if snap_a.get("thinking_sha256") != snap_b.get("thinking_sha256"):
                slot_flags.add("thinking_diverged")

    @classmethod
    def recomputeSlot(cls, slot_entry: Dict[str, Any]) -> List[str]:
        """Recompute cross-source divergence and clipping flags on one slot."""
        sources_dict: Dict[str, Dict[str, Any]] = (
            slot_entry.get("sources") or {}
        )
        present = [
            s for s in cls.SOURCES if isinstance(sources_dict.get(s), dict)
        ]
        clipped_sources: Set[str] = set()
        slot_flags: Set[str] = set()
        for src in present:
            cur_flags = set(sources_dict[src].get("anomaly_flags") or ())
            cur_flags.discard("clipped_prompt")
            sources_dict[src]["anomaly_flags"] = sorted(cur_flags)
            for inherited in (
                "takeout_citation_redacted",
                "broken_leading_gear",
            ):
                if inherited in cur_flags:
                    slot_flags.add(inherited)
        for idx_a, src_a in enumerate(present):
            for src_b in present[idx_a + 1 :]:
                cls._compareSourcePair(
                    src_a,
                    sources_dict[src_a],
                    src_b,
                    sources_dict[src_b],
                    clipped_sources,
                    slot_flags,
                )
        for c_src in clipped_sources:
            sources_dict[c_src]["anomaly_flags"] = sorted(
                {
                    *(sources_dict[c_src].get("anomaly_flags") or ()),
                    "clipped_prompt",
                }
            )
        if present:
            think_states = [
                bool(sources_dict[s].get("has_thinking")) for s in present
            ]
            if not any(think_states):
                slot_flags.add("missing_thinking")
            elif not all(think_states):
                slot_flags.add("thinking_partial_sources")
            if all(
                float(sources_dict[s].get("timestamp_epoch") or 0.0) <= 0.0
                for s in present
            ):
                slot_flags.add("missing_epoch")
        ordered = sorted(slot_flags)
        slot_entry["anomaly_flags"] = ordered
        return ordered

    @classmethod
    def _bestSlotEpoch(cls, slot: Mapping[str, Any]) -> float:
        """Return preferred positive UTC epoch across recorded sources."""
        srcs = slot.get("sources") or {}
        for key in cls.SOURCES:
            snap = srcs.get(key)
            if (
                isinstance(snap, Mapping)
                and float(snap.get("timestamp_epoch") or 0.0) > 0.0
            ):
                return float(snap["timestamp_epoch"])
        return 0.0

    @classmethod
    def _matchPromptOrSlot(
        cls,
        slots: Sequence[Dict[str, Any]],
        claimed: Set[int],
        turn: Any,
        t_head: str,
        eff_idx: int,
        src: str,
    ) -> Optional[int]:
        """Fallback slot match by ordinal prompt, shifted prompt, or index."""
        for i, slot in enumerate(slots):
            if i not in claimed and int(slot.get("turn_index") or 0) == eff_idx:
                if any(
                    model.Turn.matchPrompts(
                        str(s.get("prompt_head") or ""), t_head
                    )["matched"]
                    for s in (slot.get("sources") or {}).values()
                ):
                    return i
        if len(model.Turn.normPrompt(t_head)) >= 16:
            best_i, best_dist = None, 10**9
            for i, slot in enumerate(slots):
                if i not in claimed and any(
                    model.Turn.matchPrompts(
                        str(s.get("prompt_head") or ""), t_head
                    )["matched"]
                    for s in (slot.get("sources") or {}).values()
                ):
                    dist = abs(int(slot.get("turn_index") or 0) - eff_idx)
                    if dist < best_dist:
                        best_i, best_dist = i, dist
            if best_i is not None:
                return best_i
        for i, slot in enumerate(slots):
            if i in claimed or int(slot.get("turn_index") or 0) != eff_idx:
                continue
            srcs = slot.get("sources") or {}
            s_ep = cls._bestSlotEpoch(slot)
            if (
                src == cls.SOURCE_TAKEOUT
                and cls.SOURCE_TAKEOUT in srcs
                and s_ep > 0.0
                and turn.timestamp_epoch > 0.0
                and abs(s_ep - turn.timestamp_epoch) > 3600.0
            ):
                continue
            return i
        return None

    @classmethod
    def _findMatchingSlot(
        cls,
        slots: Sequence[Dict[str, Any]],
        claimed: Set[int],
        turn: Any,
        eff_idx: int,
        src: str,
    ) -> Optional[int]:
        """Locate logical turn slot by turn_id, 1.5s epoch, prompt, or index."""
        t_head = (turn.prompt.markdown or "")[: cls.MAX_HEAD_CHARS]
        for i, slot in enumerate(slots):
            if i in claimed:
                continue
            srcs = slot.get("sources") or {}
            if slot.get("turn_id") == turn.turn_id or any(
                isinstance(s, Mapping) and s.get("turn_id") == turn.turn_id
                for s in srcs.values()
            ):
                return i
        if turn.timestamp_epoch > 0.0:
            for i, slot in enumerate(slots):
                if i in claimed:
                    continue
                for s in (slot.get("sources") or {}).values():
                    s_ep = float(s.get("timestamp_epoch") or 0.0)
                    if s_ep > 0.0 and model.TurnMergePolicy.tsMatchCrossFmt(
                        s_ep, turn.timestamp_epoch
                    ):
                        if model.Turn.matchPrompts(
                            str(s.get("prompt_head") or ""), t_head
                        )["matched"]:
                            return i
        return cls._matchPromptOrSlot(
            slots, claimed, turn, t_head, eff_idx, src
        )

    @classmethod
    def _sortAndIndexSlots(
        cls, slots: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Order turn slots deterministically preserving sparse live indices."""
        if not slots:
            return []
        all_pos = all(cls._bestSlotEpoch(s) > 0.0 for s in slots)
        indices = [int(s.get("turn_index") or 0) for s in slots]
        has_collision = len(set(indices)) != len(indices) or any(
            idx <= 0 for idx in indices
        )
        if all_pos and has_collision:
            ordered = sorted(
                enumerate(slots),
                key=lambda p: (
                    cls._bestSlotEpoch(p[1]),
                    int(p[1].get("turn_index") or 0),
                    p[0],
                ),
            )
        else:
            ordered = sorted(
                enumerate(slots),
                key=lambda p: (int(p[1].get("turn_index") or 0), p[0]),
            )
        result = [pair[1] for pair in ordered]
        if has_collision:
            for pos, slot in enumerate(result, start=1):
                slot["turn_index"] = pos
        return result

    def loadProv(self, chat_id: str) -> Optional[Dict[str, Any]]:
        """Load persisted mirrors/{chat_id}/provenance/turns.json or None."""
        p_path = self.provPath(chat_id)
        if not p_path.is_file():
            return None
        raw = json.loads(p_path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else None

    def _upsertTurnSlot(
        self,
        slots: List[Dict[str, Any]],
        claimed: Set[int],
        turn: Any,
        seq_pos: int,
        src: str,
        now_utc: str,
        snapshot_id: str,
        only_missing: bool,
    ) -> bool:
        """Upsert one Turn snapshot into slots and return True if mutated."""
        eff_idx = (
            int(turn.turn_index)
            if turn.turn_index and turn.turn_index > 0
            else seq_pos
        )
        snap = self.buildSnapshot(
            turn, source=src, recorded_at=now_utc, snapshot_id=snapshot_id
        )
        snap["turn_index"] = eff_idx
        slot_i = self._findMatchingSlot(slots, claimed, turn, eff_idx, src)
        if slot_i is None:
            new_slot: Dict[str, Any] = {
                "turn_index": eff_idx,
                "turn_id": turn.turn_id,
                "sources": {src: snap},
                "anomaly_flags": [],
            }
            self.recomputeSlot(new_slot)
            slots.append(new_slot)
            claimed.add(len(slots) - 1)
            return True
        claimed.add(slot_i)
        slot = slots[slot_i]
        srcs = dict(slot.get("sources") or {})
        if src in srcs and isinstance(srcs[src], Mapping):
            srcs[src], changed = self._mergeSourceSnapshot(
                srcs[src], snap, only_missing_sources=only_missing
            )
        else:
            srcs[src], changed = snap, True
        slot["sources"] = srcs
        self.recomputeSlot(slot)
        return changed

    def recordTurns(
        self,
        chat_id: str,
        turns: Sequence[Any],
        default_source: Optional[str] = None,
        snapshot_id: str = "",
        provider: Optional[str] = None,
        only_missing_sources: bool = False,
    ) -> Dict[str, Any]:
        """Persist non-destructive per-turn snapshots into provenance ledger."""
        clean_cid = self.cleanChatId(chat_id)
        self._ensureDataGitignore()
        p_path = self.provPath(clean_cid)
        existing_doc = self.loadProv(clean_cid) or {}
        slots: List[Dict[str, Any]] = [
            dict(e)
            for e in (existing_doc.get("turns") or ())
            if isinstance(e, Mapping)
        ]
        now_utc = self._clock_fn()
        claimed: Set[int] = set()
        recorded_count = 0
        eff_prov = qs.ProviderSpec.normalize(
            provider or existing_doc.get("provider")
        )
        for seq_pos, turn in enumerate(turns, start=1):
            src = model.Turn.normSource(default_source or turn.capture_source)
            if turn.provider != qs.ProviderSpec.DEFAULT_PROVIDER:
                eff_prov = turn.provider
            if self._upsertTurnSlot(
                slots,
                claimed,
                turn,
                seq_pos,
                src,
                now_utc,
                snapshot_id,
                only_missing_sources,
            ):
                recorded_count += 1
        slots = self._sortAndIndexSlots(slots)
        all_sources = sorted(
            {
                s
                for sl in slots
                for s in (sl.get("sources") or {}).keys()
                if s in self.SOURCES
            }
        )
        updated_ts = (
            now_utc
            if (recorded_count > 0 or not existing_doc)
            else str(existing_doc.get("updated_at") or now_utc)
        )
        doc = {
            "schema_version": self.SCHEMA_VERSION,
            "chat_id": clean_cid,
            "account": self.account,
            "provider": eff_prov,
            "updated_at": updated_ts,
            "turn_count": len(slots),
            "sources_present": all_sources,
            "turns": slots,
        }
        if recorded_count > 0 or not p_path.is_file():
            workspace.AtomicFileWriter.write_json_atomic(p_path, doc)
        return {
            "chat_id": clean_cid,
            "account": self.account,
            "turn_count": len(slots),
            "recorded_count": recorded_count,
            "sources_present": all_sources,
            "provenance_path": p_path,
        }

    def recordChat(
        self,
        chat: Any,
        snapshot_id: str = "",
        only_missing_sources: bool = False,
    ) -> Dict[str, Any]:
        """Record all turns of a Chat under each turn's capture_source."""
        return self.recordTurns(
            chat_id=chat.chat_id,
            turns=chat.turns,
            default_source=None,
            snapshot_id=snapshot_id,
            provider=chat.provider,
            only_missing_sources=only_missing_sources,
        )

    def recordBatch(
        self,
        chats: Sequence[Any],
        snapshot_id: str = "",
        only_missing_sources: bool = False,
    ) -> int:
        """Record turn provenance across a batch of Chats and return count."""
        count = 0
        for chat in chats:
            if chat.turns:
                self.recordChat(
                    chat,
                    snapshot_id=snapshot_id,
                    only_missing_sources=only_missing_sources,
                )
                count += 1
        return count

    def accountCoverage(self) -> Dict[str, Any]:
        """Aggregate 3-source provenance coverage across mirrors for account."""
        m_root = self.paths.chatMirrorsDir(self.account)
        by_src_chats = {s: 0 for s in self.SOURCES}
        by_src_turns = {s: 0 for s in self.SOURCES}
        tracked_chats, multi_chats, multi_turns = 0, 0, 0
        if m_root.is_dir():
            for p_file in sorted(m_root.glob("*/provenance/turns.json")):
                try:
                    doc = json.loads(p_file.read_text(encoding="utf-8"))
                except ValueError:
                    continue
                if not isinstance(doc, Mapping):
                    continue
                tracked_chats += 1
                present = [
                    s
                    for s in (doc.get("sources_present") or ())
                    if s in self.SOURCES
                ]
                for s in present:
                    by_src_chats[s] += 1
                if len(present) >= 2:
                    multi_chats += 1
                for slot in doc.get("turns") or ():
                    srcs = [
                        s
                        for s in ((slot.get("sources") or {}).keys())
                        if s in self.SOURCES
                    ]
                    for s in srcs:
                        by_src_turns[s] += 1
                    if len(srcs) >= 2:
                        multi_turns += 1
        return {
            "account": self.account,
            "tracked_chats": tracked_chats,
            "multi_source_chats": multi_chats,
            "multi_source_turns": multi_turns,
            "chats_by_source": by_src_chats,
            "turns_by_source": by_src_turns,
        }

    # Legacy snake_case compatibility aliases.
    sanitize_chat_id = cleanChatId
    provenance_path = provPath
    compute_intrinsic_flags = intrinsicFlags
    build_source_snapshot = buildSnapshot
    recompute_slot_anomalies = recomputeSlot
    load_chat_provenance = loadProv
    record_turns = recordTurns
    record_chat = recordChat
    record_chat_batch = recordBatch
    summarize_account_coverage = accountCoverage
    _default_utc_now = _defaultUtcNow
    _ensure_data_gitignore = _ensureDataGitignore
    _serialize_attachments = _serializeAttachments
    _content_fingerprint = _contentFingerprint
    _merge_source_snapshot = _mergeSourceSnapshot
    _best_slot_epoch = _bestSlotEpoch
    _find_matching_slot = _findMatchingSlot

setattr(
    ProvenanceStore,
    "_sort_and_index_slots",
    ProvenanceStore.__dict__["_sortAndIndexSlots"],
)
