"""Turn deduplication, content alignment, and stats collaborator for Chat."""

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .Turn import Turn
from .TurnMergePolicy import TurnMergePolicy
from mxy.core import workspace  # GeminiTokenCounter


class ChatMerger:
    """Executes cross-source turn dedup, DP alignment, audits, and stats."""

    CROSS_SOURCE_PREFIX_CHARS = 160
    LEADING_TAG_STRIP_RE = re.compile(
        r"^(?:\s*\[(?:HIGH|MED|MEDIUM|LOW|NONE)\]\s*)+", re.IGNORECASE
    )

    @classmethod
    def dedupTurns(
        cls,
        turns: Sequence[Any],
        prefix_chars: int = CROSS_SOURCE_PREFIX_CHARS,
    ) -> Dict[str, Any]:
        """Collapse duplicate twin turns and restore unclipped prompts."""
        survivors: List[Any] = []
        removed, mutated, unclipped = 0, 0, 0
        merged_pairs: List[Dict[str, Any]] = []

        for src_pos, raw_turn in enumerate(turns, start=1):
            inc = Turn.fromDict(raw_turn.toDict())
            inc_idx = inc.turn_index if inc.turn_index is not None else src_pos
            target, best_pm = TurnMergePolicy.selectBestTwin(
                survivors,
                inc,
                allow_index_shift=True,
                prefix_chars=prefix_chars,
            )
            if target is None or best_pm is None:
                survivors.append(inc)
                continue

            prev_idx = target.turn_index or 1
            p_up = target.upgradePrompt(inc)
            r_up = target.upgradeResponse(inc)
            b_up = target.backfillFrom(inc)
            target.turn_index = min(prev_idx, inc_idx)
            removed += 1
            if p_up or r_up or b_up or prev_idx != target.turn_index:
                mutated += 1
            if p_up or best_pm.get("clipped_side") == "b":
                unclipped += 1
            merged_pairs.append(
                {
                    "kept_index": target.turn_index,
                    "dropped_index": inc_idx,
                    "match_kind": best_pm.get("kind"),
                    "clipped_chars": best_pm.get("clipped_chars", 0),
                }
            )
        return {
            "survivors": survivors,
            "removed": removed,
            "mutated": mutated,
            "unclipped": unclipped,
            "merged_pairs": merged_pairs,
        }

    @classmethod
    def _buildMatchGrid(
        cls,
        seq_a: Sequence[Any],
        seq_b: Sequence[Any],
        prefix_chars: int,
    ) -> List[List[Optional[Dict[str, Any]]]]:
        """Build pairwise prompt match grid across seq_a and seq_b turns."""
        m_len, n_len = len(seq_a), len(seq_b)
        grid: List[List[Optional[Dict[str, Any]]]] = [
            [None] * n_len for _ in range(m_len)
        ]
        for i, t_a in enumerate(seq_a):
            norm_a = len(Turn.normPrompt(t_a.prompt.markdown))
            for j, t_b in enumerate(seq_b):
                pm = Turn.matchPrompts(
                    t_a.prompt.markdown,
                    t_b.prompt.markdown,
                    prefix_chars=prefix_chars,
                )
                if not pm["matched"]:
                    continue
                min_len = min(norm_a, len(Turn.normPrompt(t_b.prompt.markdown)))
                if (
                    i != j
                    and min_len < 28
                    and t_a.response.char_count > 0
                    and t_b.response.char_count > 0
                    and Turn.detectDivergence(
                        t_a, t_b, prefix_chars=prefix_chars
                    )
                ):
                    continue
                grid[i][j] = pm
        return grid

    @classmethod
    def dpAlignAnchors(
        cls,
        seq_a: Sequence[Any],
        seq_b: Sequence[Any],
        prefix_chars: int = CROSS_SOURCE_PREFIX_CHARS,
    ) -> List[Tuple[int, int, Dict[str, Any]]]:
        """Compute order-preserving content-matched anchor turn pairs."""
        m_len, n_len = len(seq_a), len(seq_b)
        grid = cls._buildMatchGrid(seq_a, seq_b, prefix_chars)
        dp = [[(0, 0)] * (n_len + 1) for _ in range(m_len + 1)]
        for i in range(m_len - 1, -1, -1):
            for j in range(n_len - 1, -1, -1):
                best = (
                    dp[i + 1][j]
                    if dp[i + 1][j] >= dp[i][j + 1]
                    else dp[i][j + 1]
                )
                pm = grid[i][j]
                if pm is not None:
                    w = 3 if pm["kind"] in ("exact", "prefix") else 2
                    cand = (
                        dp[i + 1][j + 1][0] + w,
                        dp[i + 1][j + 1][1] - abs(i - j),
                    )
                    if cand > best:
                        best = cand
                dp[i][j] = best

        anchors: List[Tuple[int, int, Dict[str, Any]]] = []
        i, j = 0, 0
        while i < m_len and j < n_len:
            pm = grid[i][j]
            if pm is not None:
                w = 3 if pm["kind"] in ("exact", "prefix") else 2
                if dp[i][j] == (
                    dp[i + 1][j + 1][0] + w,
                    dp[i + 1][j + 1][1] - abs(i - j),
                ):
                    anchors.append((i, j, pm))
                    i, j = i + 1, j + 1
                    continue
            if dp[i + 1][j] >= dp[i][j + 1]:
                i += 1
            else:
                j += 1
        return anchors

    @classmethod
    def alignTurns(cls, self_chat: Any, other_chat: Any) -> Dict[str, Any]:
        """Align deduplicated copies of two Chats without mutating either."""
        self_clean = type(self_chat).fromDict(self_chat.toDict())
        other_clean = type(other_chat).fromDict(other_chat.toDict())
        self_dedup = self_clean.dedupTurns()
        other_dedup = other_clean.dedupTurns()
        seq_a, seq_b = self_clean.turns, other_clean.turns
        anchors = cls.dpAlignAnchors(
            seq_a, seq_b, prefix_chars=self_chat.CROSS_SOURCE_PREFIX_CHARS
        )
        paired: List[Tuple[Any, Any, Dict[str, Any]]] = []
        self_extra: List[Any] = []
        other_extra: List[Any] = []
        prev_i, prev_j = -1, -1
        unmatched = {
            "matched": False,
            "kind": "unmatched_slot",
            "clipped_side": None,
            "clipped_chars": 0,
        }
        for anc_i, anc_j, anc_pm in [*anchors, (len(seq_a), len(seq_b), {})]:
            gap_a = list(range(prev_i + 1, anc_i))
            gap_b = list(range(prev_j + 1, anc_j))
            common = min(len(gap_a), len(gap_b))
            for k in range(common):
                paired.append(
                    (seq_a[gap_a[k]], seq_b[gap_b[k]], dict(unmatched))
                )
            self_extra.extend(seq_a[idx] for idx in gap_a[common:])
            other_extra.extend(seq_b[idx] for idx in gap_b[common:])
            if anc_i < len(seq_a) and anc_j < len(seq_b):
                paired.append((seq_a[anc_i], seq_b[anc_j], anc_pm))
            prev_i, prev_j = anc_i, anc_j

        return {
            "self_clean": self_clean,
            "other_clean": other_clean,
            "self_dedup": self_dedup,
            "other_dedup": other_dedup,
            "paired": paired,
            "self_extra": self_extra,
            "other_extra": other_extra,
        }

    @classmethod
    def auditConflicts(
        cls, self_chat: Any, other_chat: Any
    ) -> List[Dict[str, Any]]:
        """Compare turns across two Chats by content alignment read-only."""
        if other_chat.chat_id != self_chat.chat_id:
            return []
        aligned = cls.alignTurns(self_chat, other_chat)
        conflicts: List[Dict[str, Any]] = []
        s_dup = int(aligned["self_dedup"]["removed"])
        o_dup = int(aligned["other_dedup"]["removed"])
        if s_dup > 0 or o_dup > 0:
            conflicts.append(
                {
                    "kind": "duplicate_twin_turns",
                    "chat_id": self_chat.chat_id,
                    "turn_index": None,
                    "self_duplicates": s_dup,
                    "other_duplicates": o_dup,
                    "detail": (
                        "Duplicate twin turns persisted "
                        f"(self={s_dup}, other={o_dup})"
                    ),
                }
            )
        p_chars = self_chat.CROSS_SOURCE_PREFIX_CHARS
        for ex_t, inc_t, match_meta in aligned["paired"]:
            eff_idx = (
                ex_t.turn_index
                if ex_t.turn_index is not None
                else inc_t.turn_index
            )
            div = Turn.detectDivergence(ex_t, inc_t, prefix_chars=p_chars)
            if div is not None:
                div["turn_index"] = eff_idx
                conflicts.append(div)
                continue
            if match_meta.get("clipped_side") is not None:
                c_chars = int(match_meta.get("clipped_chars") or 0)
                conflicts.append(
                    {
                        "kind": "clipped_prompt_recoverable",
                        "chat_id": self_chat.chat_id,
                        "turn_index": eff_idx,
                        "clipped_side": match_meta["clipped_side"],
                        "clipped_chars": c_chars,
                        "sources": sorted(
                            {ex_t.capture_source, inc_t.capture_source}
                        ),
                        "detail": (
                            f"Clipped prompt ({c_chars} leading chars) "
                            f"recoverable at turn {eff_idx}"
                        ),
                    }
                )
            if (
                (ex_t.timestamp_epoch <= 0.0) != (inc_t.timestamp_epoch <= 0.0)
                and ex_t.date_ymd
                and inc_t.date_ymd
                and ex_t.date_ymd != inc_t.date_ymd
            ):
                conflicts.append(
                    {
                        "kind": "harvest_date_shadow",
                        "chat_id": self_chat.chat_id,
                        "turn_index": eff_idx,
                        "sources": sorted(
                            {ex_t.capture_source, inc_t.capture_source}
                        ),
                        "existing_ymd": ex_t.date_ymd,
                        "incoming_ymd": inc_t.date_ymd,
                        "detail": (
                            f"Harvest fallback date {ex_t.date_ymd} vs real "
                            f"date {inc_t.date_ymd} at turn {eff_idx}"
                        ),
                    }
                )
        return conflicts

    @classmethod
    def inferTitle(cls, turns: Sequence[Any], max_chars: int = 96) -> str:
        """Derive concise human-readable title from Turn-1 prompt or files."""
        if not turns:
            return "Untitled Chat"
        first_prompt = turns[0].prompt
        cleaned = cls.LEADING_TAG_STRIP_RE.sub(
            "", first_prompt.markdown
        ).strip()
        for raw_line in cleaned.split("\n"):
            line = raw_line.strip().lstrip("#").strip()
            if not line:
                continue
            if len(line) > max_chars:
                return line[: max_chars - 3].rstrip() + "..."
            return line
        att_names = first_prompt.attachmentNames()
        if att_names:
            return f"Attachments: {', '.join(att_names[:3])}"[:max_chars]
        return "Untitled Chat"

    @staticmethod
    def _resolveTokenSource(tok_sources: set[str]) -> str:
        """Resolve aggregate token_count_source across turn token sources."""
        tok_cls = workspace.GeminiTokenCounter
        if not tok_sources:
            _, eff_src = tok_cls.get_default().count_text("")
            return eff_src
        if tok_cls.SOURCE_BYTES_ESTIMATE in tok_sources:
            return tok_cls.SOURCE_BYTES_ESTIMATE
        if tok_cls.SOURCE_REST_API in tok_sources:
            return tok_cls.SOURCE_REST_API
        return tok_cls.SOURCE_RUST_TOKENIZER

    @classmethod
    def summaryStats(cls, chat: Any) -> Dict[str, Any]:
        """Compute aggregate prompt, thinking, response, file, and tok stats."""
        p_chars, th_chars, th_turns, r_chars = 0, 0, 0, 0
        p_toks, th_toks, r_toks, tot_toks = 0, 0, 0, 0
        tok_sources: set[str] = set()
        att_count = 0
        unique_atts: List[str] = []
        emitted_files: List[str] = []
        channels: List[str] = []
        sources: List[str] = []
        max_ctx: Optional[int] = None
        tombstoned, compacted = False, False

        for turn in chat.turns:
            p_chars += turn.prompt.char_count
            r_chars += turn.response.char_count
            p_toks += turn.prompt_tokens
            th_toks += turn.thinking_tokens
            r_toks += turn.response_tokens
            tot_toks += turn.total_tokens
            tok_sources.add(turn.token_count_source)
            if turn.thinking_markdown:
                th_chars += len(turn.thinking_markdown)
                th_turns += 1
            if turn.capture_source not in sources:
                sources.append(turn.capture_source)
            for att in turn.allAttachments():
                att_count += 1
                if att.logical_name and att.logical_name not in unique_atts:
                    unique_atts.append(att.logical_name)
            for rel_f in turn.response.emitted_files:
                if rel_f not in emitted_files:
                    emitted_files.append(rel_f)
            for ch in turn.response.capture_channels:
                if ch not in channels:
                    channels.append(ch)
            tel = turn.response.telemetry
            if tel:
                est = tel.get("context_tokens_est")
                if isinstance(est, int) and (max_ctx is None or est > max_ctx):
                    max_ctx = est
                tombstoned = tombstoned or bool(tel.get("tombstoned"))
                compacted = compacted or bool(tel.get("compacted"))

        return {
            "provider": chat.provider,
            "turn_count": len(chat.turns),
            "prompt_chars": p_chars,
            "thinking_chars": th_chars,
            "thinking_turn_count": th_turns,
            "response_chars": r_chars,
            "prompt_tokens": p_toks,
            "thinking_tokens": th_toks,
            "response_tokens": r_toks,
            "total_tokens": tot_toks,
            "token_count_source": cls._resolveTokenSource(tok_sources),
            "attachment_count": att_count,
            "unique_attachment_names": unique_atts,
            "emitted_files": emitted_files,
            "capture_channels": channels,
            "capture_sources": sources or [chat.capture_source],
            "max_context_tokens_est": max_ctx,
            "tombstoned": tombstoned,
            "compacted": compacted,
        }

    # Legacy snake_case compatibility aliases.
    deduplicate_turns = dedupTurns
    dp_align_anchors = dpAlignAnchors
    align_turns = alignTurns
    audit_conflicts = auditConflicts
    infer_title = inferTitle
    summary_stats = summaryStats
