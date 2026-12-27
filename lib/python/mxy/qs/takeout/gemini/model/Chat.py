"""Chronologically stitched Gemini Chat model and conversation telemetry."""

import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .ChatMerger import ChatMerger
from .Turn import Turn
from .TurnMergePolicy import TurnMergePolicy
from mxy import qs  # ProviderSpec


class Chat:
    """Represents a multi-turn Gemini conversation stitched by chat_id."""

    SCHEMA_VERSION = 2
    CROSS_SOURCE_PREFIX_CHARS = 160
    CAPTURE_TAKEOUT = "google_takeout"
    LEADING_TAG_STRIP_RE = re.compile(
        r"^(?:\s*\[(?:HIGH|MED|MEDIUM|LOW|NONE)\]\s*)+", re.IGNORECASE
    )

    @staticmethod
    def _resolveInitialProvider(
        raw_provider: Optional[str],
        raw_url: str,
        turns: Optional[Sequence[Any]],
    ) -> str:
        """Resolve validated lowercase provider from arg, URL, or turns."""
        if raw_provider is not None and str(raw_provider).strip():
            return qs.ProviderSpec.normalize(raw_provider)
        url_prov = qs.ProviderSpec.inferFromUrl(raw_url)
        if url_prov is not None and url_prov != qs.ProviderSpec.DEFAULT_PROVIDER:
            return url_prov
        for turn in turns or ():
            if turn.provider != qs.ProviderSpec.DEFAULT_PROVIDER:
                return turn.provider
        return url_prov or qs.ProviderSpec.DEFAULT_PROVIDER

    def __init__(
        self,
        chat_id: str,
        account: str = "",
        url: str = "",
        turns: Optional[Sequence[Any]] = None,
        title: str = "",
        snapshot_ids: Optional[Sequence[str]] = None,
        capture_source: str = CAPTURE_TAKEOUT,
        sprint_id: Optional[str] = None,
        parent_chat_id: Optional[str] = None,
        account_email: Optional[str] = None,
        gaia_user_id: Optional[str] = None,
        url_user_slot: Optional[str] = None,
        title_history: Optional[Sequence[Mapping[str, Any]]] = None,
        provider: Optional[str] = None,
    ) -> None:
        """Initialize Chat with provider, provenance metadata, and turns."""
        clean_id = str(chat_id or "").strip()
        if not clean_id:
            raise ValueError("Chat requires a non-empty chat_id.")

        self.chat_id: str = clean_id
        self.account: str = str(account or "").strip()
        self.provider: str = self._resolveInitialProvider(provider, url, turns)
        self.url: str = (
            str(url).strip()
            if url
            else qs.ProviderSpec.defaultChatUrl(clean_id, self.provider)
        )
        self._explicit_title: str = str(title or "").strip()
        self.capture_source: str = Turn.normSource(capture_source)
        self.sprint_id: Optional[str] = Turn._cleanOptStr(sprint_id)
        self.parent_chat_id: Optional[str] = Turn._cleanOptStr(parent_chat_id)
        self.account_email: Optional[str] = Turn._cleanOptStr(account_email)
        self.gaia_user_id: Optional[str] = Turn._cleanOptStr(gaia_user_id)
        self.url_user_slot: Optional[str] = Turn._cleanOptStr(url_user_slot)
        self.title_history: List[Dict[str, Any]] = [
            dict(entry)
            for entry in (title_history or ())
            if isinstance(entry, Mapping)
        ]

        self._turns_by_id: Dict[str, Any] = {}
        self._insertion_seq: Dict[str, int] = {}
        self._seq_counter: int = 0
        self.turns: List[Any] = []
        self.merge_conflicts: List[Dict[str, Any]] = []
        self.snapshot_ids: List[str] = sorted(
            {str(s).strip() for s in (snapshot_ids or ()) if str(s).strip()}
        )

        if turns:
            for turn in turns:
                self._addOrMergeTurnNoResort(turn)
            self._resortAndReindex()

    @classmethod
    def _turnsCanPairAsTwins(
        cls, cand: Any, inc: Any, allow_index_shift: bool = False
    ) -> Optional[Dict[str, Any]]:
        """Delegate cross-source and 1.5s twin pairing to TurnMergePolicy."""
        return TurnMergePolicy.canPairAsTwins(
            cand,
            inc,
            allow_index_shift=allow_index_shift,
            prefix_chars=cls.CROSS_SOURCE_PREFIX_CHARS,
        )

    @classmethod
    def _selectBestTwin(
        cls,
        candidates: Iterable[Any],
        turn: Any,
        allow_index_shift: bool = True,
    ) -> Tuple[Optional[Any], Optional[Dict[str, Any]]]:
        """Delegate twin ranking across candidates to TurnMergePolicy."""
        return TurnMergePolicy.selectBestTwin(
            candidates,
            turn,
            allow_index_shift=allow_index_shift,
            prefix_chars=cls.CROSS_SOURCE_PREFIX_CHARS,
        )

    @classmethod
    def _dpAlignAnchors(
        cls, seq_a: Sequence[Any], seq_b: Sequence[Any]
    ) -> List[Tuple[int, int, Dict[str, Any]]]:
        """Delegate content-matched anchor pairing to ChatMerger."""
        return ChatMerger.dpAlignAnchors(
            seq_a, seq_b, prefix_chars=cls.CROSS_SOURCE_PREFIX_CHARS
        )

    def _findCrossSourceTurn(
        self, turn: Any, allow_index_shift: bool = True
    ) -> Optional[Any]:
        """Locate best existing turn matching ordinal, epoch, or prompt."""
        cand, _ = self._selectBestTwin(
            self._turns_by_id.values(), turn, allow_index_shift=allow_index_shift
        )
        return cand

    def _recordConflictIfDivergent(
        self, existing_turn: Any, incoming_turn: Any
    ) -> Optional[Dict[str, Any]]:
        """Detect and deduplicate cross-source turn divergence."""
        conflict = Turn.detectDivergence(
            existing_turn,
            incoming_turn,
            prefix_chars=self.CROSS_SOURCE_PREFIX_CHARS,
        )
        if conflict is None:
            return None
        sig = (
            conflict["kind"],
            conflict.get("turn_index"),
            conflict.get("existing_chars"),
            conflict.get("incoming_chars"),
        )
        for prev in self.merge_conflicts:
            prev_sig = (
                prev.get("kind"),
                prev.get("turn_index"),
                prev.get("existing_chars"),
                prev.get("incoming_chars"),
            )
            if prev_sig == sig:
                return None
        self.merge_conflicts.append(conflict)
        return conflict

    def _addOrMergeTurnNoResort(
        self, turn: Any, allow_index_shift: bool = False
    ) -> Tuple[bool, bool, Optional[Dict[str, Any]]]:
        """Insert or merge turn without resorting; return status tuple."""
        if turn.chat_id != self.chat_id:
            raise ValueError(
                f"Turn chat_id {turn.chat_id!r} != Chat {self.chat_id!r}."
            )
        def_prov = qs.ProviderSpec.DEFAULT_PROVIDER
        if self.provider == def_prov and turn.provider != def_prov:
            def_url = qs.ProviderSpec.defaultChatUrl(self.chat_id, def_prov)
            self.provider = turn.provider
            if self.url == def_url:
                self.url = qs.ProviderSpec.defaultChatUrl(
                    self.chat_id, self.provider
                )
        existing = self._turns_by_id.get(turn.turn_id)
        if existing is not None:
            conflict = self._recordConflictIfDivergent(existing, turn)
            return False, existing.mergeFrom(turn), conflict

        cross = self._findCrossSourceTurn(
            turn, allow_index_shift=allow_index_shift
        )
        if cross is not None:
            conflict = self._recordConflictIfDivergent(cross, turn)
            p_up = cross.upgradePrompt(turn)
            r_up = cross.upgradeResponse(turn)
            b_up = cross.backfillFrom(turn)
            return False, (p_up or r_up or b_up), conflict

        div_conflict: Optional[Dict[str, Any]] = None
        if not allow_index_shift and turn.turn_index is not None:
            for cand in self._turns_by_id.values():
                if (
                    cand.turn_index == turn.turn_index
                    and (cand.capture_source == self.CAPTURE_TAKEOUT)
                    != (turn.capture_source == self.CAPTURE_TAKEOUT)
                ):
                    div_conflict = self._recordConflictIfDivergent(cand, turn)
                    break

        cloned = Turn.fromDict(turn.toDict())
        self._turns_by_id[cloned.turn_id] = cloned
        self._seq_counter += 1
        self._insertion_seq[cloned.turn_id] = self._seq_counter
        return True, True, div_conflict

    def _resortAndReindex(self) -> None:
        """Order turns chronologically or by turn_index and reindex 1..N."""
        vals = list(self._turns_by_id.values())
        has_no_ep = any(t.timestamp_epoch <= 0.0 for t in vals)
        if has_no_ep and all(
            t.turn_index is not None and t.turn_index > 0 for t in vals
        ):
            ordered = sorted(
                vals,
                key=lambda t: (
                    t.turn_index or 0,
                    self._insertion_seq.get(t.turn_id, 0),
                    t.turn_id,
                ),
            )
        else:
            ordered = sorted(
                vals,
                key=lambda t: (
                    0 if t.timestamp_epoch > 0.0 else 1,
                    t.timestamp_epoch,
                    t.timestamp_utc,
                    t.turn_index or 0,
                    self._insertion_seq.get(t.turn_id, 0),
                    t.turn_id,
                ),
            )
        snaps = set(self.snapshot_ids)
        for idx, t in enumerate(ordered, start=1):
            t.turn_index = idx
            snaps.update(t.snapshot_ids)
        self.turns = ordered
        self.snapshot_ids = sorted(snaps)

    def upsertTurn(self, turn: Any) -> bool:
        """Insert a new turn or merge an existing turn; return mutated flag."""
        _, mutated, _ = self._addOrMergeTurnNoResort(
            turn, allow_index_shift=True
        )
        if mutated:
            self._resortAndReindex()
        return mutated

    def backfillMeta(self, other: "Chat") -> bool:
        """Backfill missing optional chat-level fields non-destructively."""
        changed = False
        if not self.account and other.account:
            self.account = other.account
            changed = True
        def_prov = qs.ProviderSpec.DEFAULT_PROVIDER
        if self.provider == def_prov and other.provider != def_prov:
            def_url = qs.ProviderSpec.defaultChatUrl(self.chat_id, def_prov)
            self.provider = other.provider
            if self.url == def_url:
                self.url = qs.ProviderSpec.defaultChatUrl(
                    self.chat_id, self.provider
                )
            changed = True
        if not self._explicit_title and other._explicit_title:
            self._explicit_title = other._explicit_title
            changed = True
        if (
            self.capture_source == self.CAPTURE_TAKEOUT
            and other.capture_source != self.CAPTURE_TAKEOUT
        ):
            self.capture_source = other.capture_source
            changed = True
        for attr in (
            "sprint_id",
            "parent_chat_id",
            "account_email",
            "gaia_user_id",
            "url_user_slot",
        ):
            if getattr(self, attr) is None and getattr(other, attr) is not None:
                setattr(self, attr, getattr(other, attr))
                changed = True
        seen = {
            (
                str(h.get("previous_title") or ""),
                str(h.get("new_title") or ""),
                str(h.get("updated_at") or ""),
            )
            for h in self.title_history
        }
        for entry in other.title_history:
            sig = (
                str(entry.get("previous_title") or ""),
                str(entry.get("new_title") or ""),
                str(entry.get("updated_at") or ""),
            )
            if sig not in seen:
                self.title_history.append(dict(entry))
                seen.add(sig)
                changed = True
        return changed

    def dedupTurns(self) -> Dict[str, Any]:
        """Collapse duplicate twin turns in place and restore prompts."""
        res = ChatMerger.dedupTurns(
            self.turns, prefix_chars=self.CROSS_SOURCE_PREFIX_CHARS
        )
        if res["removed"] > 0 or res["mutated"] > 0:
            self._turns_by_id = {}
            self._insertion_seq = {}
            self._seq_counter = 0
            for turn in res["survivors"]:
                self._turns_by_id[turn.turn_id] = turn
                self._seq_counter += 1
                self._insertion_seq[turn.turn_id] = self._seq_counter
            self._resortAndReindex()
        return {
            "removed": res["removed"],
            "mutated": res["mutated"],
            "unclipped": res["unclipped"],
            "merged_pairs": res["merged_pairs"],
        }

    def mergeChat(self, other: "Chat") -> Dict[str, Any]:
        """Union-merge turns and missing optional fields from other Chat."""
        if other.chat_id != self.chat_id:
            raise ValueError(
                f"Cannot merge different chat_ids: {self.chat_id} vs {other.chat_id}"
            )
        dedup_self = self.dedupTurns()
        meta_changed = self.backfillMeta(other)
        added = 0
        mutated_count = (1 if meta_changed else 0) + int(
            dedup_self["removed"] > 0
        )
        new_conflicts: List[Dict[str, Any]] = []
        for turn in other.turns:
            was_added, was_mutated, conflict = self._addOrMergeTurnNoResort(
                turn, allow_index_shift=True
            )
            if was_added:
                added += 1
            if was_mutated:
                mutated_count += 1
            if conflict is not None:
                new_conflicts.append(conflict)
        prev_snaps = list(self.snapshot_ids)
        self.snapshot_ids = sorted(
            set(self.snapshot_ids) | set(other.snapshot_ids)
        )
        if self.snapshot_ids != prev_snaps and mutated_count == 0:
            mutated_count = 1
        if mutated_count > 0 or not self.turns:
            self._resortAndReindex()
        return {
            "added": added,
            "mutated": mutated_count,
            "conflicts": new_conflicts,
        }

    def alignTurns(self, other: "Chat") -> Dict[str, Any]:
        """Align deduplicated copies of self and other turns read-only."""
        return ChatMerger.alignTurns(self, other)

    def auditConflicts(self, other: "Chat") -> List[Dict[str, Any]]:
        """Compare turns against other by content alignment read-only."""
        return ChatMerger.auditConflicts(self, other)

    @classmethod
    def inferTitle(cls, turns: Sequence[Any], max_chars: int = 96) -> str:
        """Derive concise human-readable title from Turn-1 prompt or files."""
        return ChatMerger.inferTitle(turns, max_chars=max_chars)

    def title(self) -> str:
        """Return explicit chat title if set, else inferred Turn-1 title."""
        return self._explicit_title or self.inferTitle(self.turns)

    def applyTitle(
        self,
        new_title: str,
        reason: str = "audit",
        updated_at: str = "",
        source: str = "ChatTitleAuditor",
    ) -> bool:
        """Update explicit chat title and append lineage to title_history."""
        clean_new = str(new_title or "").strip()
        if not clean_new:
            return False
        prev_title = self.title()
        if clean_new == prev_title and self._explicit_title == clean_new:
            return False
        self._explicit_title = clean_new
        if clean_new != prev_title:
            self.title_history.append(
                {
                    "previous_title": prev_title,
                    "new_title": clean_new,
                    "reason": str(reason or "audit"),
                    "updated_at": str(updated_at or ""),
                    "source": str(source or "ChatTitleAuditor"),
                }
            )
        return True

    def firstTurnAt(self) -> Optional[str]:
        """Return earliest turn local ISO timestamp, or None."""
        return self.turns[0].timestamp_iso if self.turns else None

    def lastTurnAt(self) -> Optional[str]:
        """Return latest turn local ISO timestamp, or None."""
        for turn in reversed(self.turns):
            if turn.timestamp_iso:
                return turn.timestamp_iso
        return self.turns[-1].timestamp_iso if self.turns else None

    def dateSpanYmd(self) -> Tuple[Optional[str], Optional[str]]:
        """Return (earliest_ymd, latest_ymd), preferring epoch>0 dates."""
        ep_valid = [
            t.date_ymd
            for t in self.turns
            if t.timestamp_epoch > 0.0
            and t.date_ymd
            and t.date_ymd != "0000-00-00"
        ]
        if ep_valid:
            return min(ep_valid), max(ep_valid)
        valid = [
            t.date_ymd
            for t in self.turns
            if t.date_ymd and t.date_ymd != "0000-00-00"
        ]
        if not valid:
            return (
                (self.turns[0].date_ymd, self.turns[-1].date_ymd)
                if self.turns
                else (None, None)
            )
        return min(valid), max(valid)

    def summaryStats(self) -> Dict[str, Any]:
        """Compute aggregate prompt, thinking, response, and token stats."""
        return ChatMerger.summaryStats(self)

    def toDict(self) -> Dict[str, Any]:
        """Serialize Chat to its canonical Tier-2 JSON dictionary."""
        start_ymd, end_ymd = self.dateSpanYmd()
        return {
            "schema_version": self.SCHEMA_VERSION,
            "chat_id": self.chat_id,
            "provider": self.provider,
            "account": self.account,
            "account_email": self.account_email,
            "gaia_user_id": self.gaia_user_id,
            "url_user_slot": self.url_user_slot,
            "capture_source": self.capture_source,
            "sprint_id": self.sprint_id,
            "parent_chat_id": self.parent_chat_id,
            "url": self.url,
            "title": self.title(),
            "title_history": [dict(h) for h in self.title_history],
            "first_turn_at": self.firstTurnAt(),
            "last_turn_at": self.lastTurnAt(),
            "first_date_ymd": start_ymd,
            "last_date_ymd": end_ymd,
            "turn_count": len(self.turns),
            "snapshot_ids": list(self.snapshot_ids),
            "summary_stats": self.summaryStats(),
            "turns": [t.toDict() for t in self.turns],
        }

    @classmethod
    def fromDict(cls, raw: Mapping[str, Any]) -> "Chat":
        """Hydrate Chat from its serialized Tier-2 JSON dictionary."""
        raw_turns = raw.get("turns") or []
        turns = [
            Turn.fromDict(item)
            for item in raw_turns
            if isinstance(item, Mapping)
        ]
        return cls(
            chat_id=str(raw.get("chat_id") or ""),
            account=str(raw.get("account") or ""),
            url=str(raw.get("url") or ""),
            turns=turns,
            title=str(raw.get("title") or ""),
            snapshot_ids=raw.get("snapshot_ids"),
            capture_source=str(
                raw.get("capture_source") or cls.CAPTURE_TAKEOUT
            ),
            sprint_id=raw.get("sprint_id"),
            parent_chat_id=raw.get("parent_chat_id"),
            account_email=raw.get("account_email"),
            gaia_user_id=raw.get("gaia_user_id"),
            url_user_slot=raw.get("url_user_slot"),
            title_history=raw.get("title_history"),
            provider=raw.get("provider"),
        )

    # Legacy snake_case compatibility aliases.
    upsert_turn = upsertTurn
    backfill_metadata_from = backfillMeta
    deduplicate_turns = dedupTurns
    merge_chat = mergeChat
    align_turns_against = alignTurns
    audit_conflicts_against = auditConflicts
    infer_title_from_turns = inferTitle
    apply_title = applyTitle
    first_turn_at = firstTurnAt
    last_turn_at = lastTurnAt
    date_span_ymd = dateSpanYmd
    summary_stats = summaryStats
    to_dict = toDict
    from_dict = fromDict

def _bindChatAliases() -> None:
    """Bind legacy snake_case helper descriptors onto Chat."""
    for alias, target in (
        ("_resolve_initial_provider", "_resolveInitialProvider"),
        ("_turns_can_pair_as_twins", "_turnsCanPairAsTwins"),
        ("_select_best_twin", "_selectBestTwin"),
        ("_dp_align_anchors", "_dpAlignAnchors"),
        ("_find_cross_source_turn", "_findCrossSourceTurn"),
        ("_record_conflict_if_divergent", "_recordConflictIfDivergent"),
        ("_add_or_merge_turn_no_resort", "_addOrMergeTurnNoResort"),
        ("_resort_and_reindex", "_resortAndReindex"),
    ):
        setattr(Chat, alias, Chat.__dict__[target])


_bindChatAliases()
