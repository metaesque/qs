"""Compaction-safe Markdown digest bundler for archived multi-LLM chats."""

from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Pattern, Sequence, Tuple

from .ProseStubber import ProseStubber
from mxy.core import workspace  # AtomicFileWriter, GeminiTokenCounter


class DigestBundler:
    """Renders prompts_only, compressed, prose, and full Markdown chat digests."""

    MODE_PROMPTS_ONLY = "prompts_only"
    MODE_COMPRESSED = "compressed"
    MODE_PROSE = "prose"
    MODE_FULL = "full"
    VALID_MODES = (MODE_PROMPTS_ONLY, MODE_COMPRESSED, MODE_PROSE, MODE_FULL)
    DEFAULT_MAX_TOKENS = 320000
    DEFAULT_MAX_PROSE_CODE_LINES = ProseStubber.DEFAULT_MAX_PROSE_CODE_LINES
    BYTES_PER_TOKEN_EST = 3.5

    FENCE_OPEN_RE = ProseStubber.FENCE_OPEN_RE
    PROBE_HEADER_RE = ProseStubber.PROBE_HEADER_RE
    HUMAN_ADDENDUM_RE = ProseStubber.HUMAN_ADDENDUM_RE
    DATE_DIGITS_RE = re.compile(r"^(\d{4})-?(\d{2})-?(\d{2})$")
    TURN_SPAN_RE = re.compile(r"^(\d+)?(?:\s*(?:-|\.\.|:)\s*(\d+)?)?$")
    SAFE_SLUG_RE = re.compile(r"[^a-z0-9_-]+")

    @classmethod
    def validateMode(cls, mode: str) -> str:
        """Normalize and validate bundling mode."""
        cleaned = str(mode or cls.MODE_COMPRESSED).strip().lower()
        if cleaned not in cls.VALID_MODES:
            raise ValueError(f"Unknown bundle mode {mode!r}; expected {cls.VALID_MODES}.")
        return cleaned

    @classmethod
    def normYmdBound(cls, raw_ymd: Optional[str]) -> Optional[str]:
        """Normalize YYYY-MM-DD or YYYYMMDD into YYYY-MM-DD, or None."""
        if raw_ymd is None or not str(raw_ymd).strip():
            return None
        m = cls.DATE_DIGITS_RE.match(str(raw_ymd).strip())
        if not m:
            raise ValueError(f"Invalid date bound {raw_ymd!r}; expected YYYY-MM-DD.")
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"

    @classmethod
    def parseTurnsFilter(
        cls, turns_spec: Optional[str]
    ) -> Optional[List[Tuple[int, Optional[int]]]]:
        """Parse 1-indexed turn range string (e.g. '1-5,12,18-') into spans."""
        if turns_spec is None or not str(turns_spec).strip():
            return None
        spans: List[Tuple[int, Optional[int]]] = []
        for raw_part in str(turns_spec).split(","):
            part = raw_part.strip()
            if not part:
                continue
            if part.isdigit():
                val = int(part)
                if val < 1:
                    raise ValueError(f"Turn index must be >= 1: {turns_spec!r}")
                spans.append((val, val))
                continue
            m = cls.TURN_SPAN_RE.match(part)
            if not m or (m.group(1) is None and m.group(2) is None):
                raise ValueError(f"Invalid --turns range specification: {turns_spec!r}")
            lo = int(m.group(1)) if m.group(1) is not None else 1
            hi = int(m.group(2)) if m.group(2) is not None else None
            if lo < 1 or (hi is not None and hi < lo):
                raise ValueError(f"Invalid --turns bounds in {turns_spec!r}")
            spans.append((lo, hi))
        if not spans:
            raise ValueError(f"Empty --turns range specification: {turns_spec!r}")
        return spans

    @classmethod
    def estimateTokens(cls, text: str) -> int:
        """Count or estimate Gemini tokens via workspace.GeminiTokenCounter."""
        if not text:
            return 0
        return workspace.GeminiTokenCounter.get_default().count_tokens(str(text))

    @staticmethod
    def formatBytes(byte_count: int) -> str:
        """Format byte size concisely as B, KB, or MB."""
        return ProseStubber.formatBytes(byte_count)

    @classmethod
    def formatTurnFiles(cls, turn: Any) -> str:
        """Format Turn-k attachments as a zero-backtick 1-line metadata bullet."""
        chips: List[str] = []
        for att in turn.allAttachments():
            raw_name = att.logical_name or att.display_name or att.resolved_filename
            name = str(raw_name or "").replace("\x60", "").strip()
            if not name:
                continue
            if att.size_bytes is not None and att.size_bytes > 0:
                chips.append(f"{name} ({cls.formatBytes(att.size_bytes)})")
            else:
                chips.append(name)
        return f"- **Turn Files:** {', '.join(chips)}" if chips else ""

    @classmethod
    def collapseProbeMd(cls, prompt_markdown: str) -> str:
        """Collapse pasted [PROBE] stdout dumps while keeping human notes."""
        return ProseStubber.collapseProbeMd(prompt_markdown)

    @classmethod
    def collapseReadMd(cls, prompt_markdown: str) -> str:
        """Collapse pasted [READ] file dumps while keeping human notes."""
        return ProseStubber.collapseReadMd(prompt_markdown)

    @classmethod
    def compressRespMd(
        cls, response: Any, max_prose_lines: int = 28, max_line_chars: int = 260
    ) -> str:
        """Distill a Response into headings, key bullets, and block receipts."""
        return ProseStubber.compressRespMd(
            response, max_prose_lines=max_prose_lines, max_line_chars=max_line_chars
        )

    @classmethod
    def proseRespMd(
        cls, response: Any, max_code_lines: int = DEFAULT_MAX_PROSE_CODE_LINES
    ) -> str:
        """Preserve prose and tables while stubbing Mode B and long code."""
        return ProseStubber.stubResponse(response, max_code_lines=max_code_lines)

    @classmethod
    def _chatMatchesQuery(cls, chat: Any, turns: Sequence[Any], rx: Pattern[str]) -> bool:
        """Return True if rx matches title, ID, files, prompts, or thoughts."""
        if rx.search(chat.chat_id) or rx.search(chat.title()):
            return True
        for turn in turns:
            if rx.search(turn.prompt.markdown) or (
                turn.thinking_markdown and rx.search(turn.thinking_markdown)
            ):
                return True
            if any(
                rx.search(a.logical_name or "") or rx.search(a.display_name or "")
                for a in turn.allAttachments()
            ):
                return True
            if any(rx.search(f_rel) for f_rel in turn.response.emitted_files):
                return True
        return False

    @classmethod
    def selectChats(
        cls, chats: Sequence[Any], chat_ids: Optional[Sequence[str]] = None,
        start_ymd: Optional[str] = None, end_ymd: Optional[str] = None,
        query_regex: Optional[str] = None, min_turns: int = 1,
        exclude_auto_sprint: bool = False, limit_chats: Optional[int] = None,
        reverse: bool = False, turns_spec: Optional[str] = None,
    ) -> List[Tuple[Any, List[Any]]]:
        """Filter and order (Chat, matching_turns) pairs for digest bundling."""
        norm_start, norm_end = cls.normYmdBound(start_ymd), cls.normYmdBound(end_ymd)
        turn_spans = cls.parseTurnsFilter(turns_spec)
        rx = re.compile(query_regex, re.IGNORECASE) if query_regex else None
        wanted = [str(cid).strip().lower() for cid in (chat_ids or ()) if str(cid).strip()]
        matched: List[Tuple[Any, List[Any]]] = []

        for chat in chats:
            cid_low = chat.chat_id.lower()
            if wanted and not any(cid_low == p or cid_low.startswith(p) for p in wanted):
                continue
            scoped: List[Any] = []
            for pos, turn in enumerate(chat.turns, start=1):
                t_num = turn.turn_index if turn.turn_index is not None else pos
                if turn_spans and not any(
                    lo <= t_num and (hi is None or t_num <= hi) for lo, hi in turn_spans
                ):
                    continue
                if exclude_auto_sprint and turn.prompt.is_auto_sprint:
                    continue
                t_ymd = turn.date_ymd
                valid_ymd = bool(t_ymd and t_ymd != "0000-00-00")
                if (norm_start and valid_ymd and t_ymd < norm_start) or (
                    norm_end and valid_ymd and t_ymd > norm_end
                ):
                    continue
                scoped.append(turn)
            if len(scoped) < max(1, int(min_turns)):
                continue
            if rx is not None and not cls._chatMatchesQuery(chat, scoped, rx):
                continue
            matched.append((chat, scoped))

        matched.sort(
            key=lambda p: (p[1][0].timestamp_epoch if p[1] else 0.0, p[0].chat_id),
            reverse=bool(reverse),
        )
        return matched[ : int(limit_chats)] if (limit_chats and int(limit_chats) > 0) else matched

    @classmethod
    def _renderChatHeader(
        cls, chat: Any, turns: Sequence[Any], ordinal: int, total_chats: int, cont_label: str = ""
    ) -> str:
        """Render Markdown summary header block for a Chat section."""
        tick = "\x60"
        stats = chat.summaryStats()
        c_start, c_end = chat.dateSpanYmd()
        start_ymd = turns[0].date_ymd if turns else (c_start or "")
        end_ymd = turns[-1].date_ymd if turns else (c_end or "")
        span_str = start_ymd if start_ymd == end_ymd else f"{start_ymd} .. {end_ymd}"
        suffix = f" ({cont_label})" if cont_label else ""
        peak = stats["max_context_tokens_est"]
        peak_sfx = f" | **Peak Context:** {tick}~{peak:,} tok{tick}" if peak else ""
        p_vol, r_vol = cls.formatBytes(stats["prompt_chars"]), cls.formatBytes(stats["response_chars"])
        lines = [
            f"## Chat {ordinal}/{total_chats}: {chat.title()}{suffix}",
            "",
            f"- **Chat ID:** {tick}{chat.chat_id}{tick} | **Span:** {tick}{span_str}{tick} | "
            f"**Turns Shown:** {tick}{len(turns)}/{len(chat.turns)}{tick} | **URL:** {chat.url}",
            f"- **Volume:** Prompt {tick}{p_vol}{tick} | Response {tick}{r_vol}{tick}{peak_sfx}",
        ]
        atts = stats["unique_attachment_names"]
        if atts:
            shown = ", ".join(str(n).replace(tick, "") for n in atts[ : 10])
            more = f" (+{len(atts) - 10} more)" if len(atts) > 10 else ""
            lines.append(f"- **Attachments:** {shown}{more}")
        emitted = stats["emitted_files"]
        if emitted:
            shown_f = ", ".join(str(f).replace(tick, "") for f in emitted[ : 8])
            more_f = f" (+{len(emitted) - 8} more)" if len(emitted) > 8 else ""
            lines.append(f"- **Emitted Files:** {shown_f}{more_f}")
        return "\n".join(lines)

    @classmethod
    def _renderSingleTurn(
        cls, turn: Any, eff_mode: str, collapse_probe_results: bool, include_thoughts: bool
    ) -> str:
        """Render one Turn with attachment metadata and optional thoughts."""
        tick = "\x60"
        t_idx = turn.turn_index if turn.turn_index is not None else 0
        badges: List[str] = []
        if turn.prompt.prompt_gear:
            badges.append(f"Gear: {turn.prompt.prompt_gear}")
        tel = turn.response.telemetry
        if tel and tel.get("context_tokens_est"):
            band = f" {tel['context_band']}" if tel.get("context_band") else ""
            badges.append(f"Ctx: ~{tel['context_tokens_est']:,} tok{band}")
        if turn.response.capture_channels:
            badges.append(f"Out: {'+'.join(turn.response.capture_channels)}")
        badge_str = f" {tick}[{' | '.join(badges)}]{tick}" if badges else ""
        ts_lbl = f" \u2014 {tick}{turn.timestamp_iso}{tick}" if turn.timestamp_iso else ""

        t_lines = [f"### Turn #{t_idx}{ts_lbl}{badge_str}", ""]
        att_line = cls.formatTurnFiles(turn)
        if att_line:
            t_lines.extend([att_line, ""])

        raw_prompt = turn.prompt.markdown
        if collapse_probe_results:
            raw_prompt = cls.collapseReadMd(cls.collapseProbeMd(raw_prompt))
        t_lines.extend(["**Prompt (Wade Holst):**", "", raw_prompt.strip() or "*(empty prompt)*"])

        if include_thoughts and eff_mode != cls.MODE_PROMPTS_ONLY and turn.thinking_markdown:
            dur = turn.thought_duration_sec
            dur_lbl = f" \u2014 {dur :.1f}s" if dur is not None else ""
            t_lines.extend(["", f"**Thinking (Gemini{dur_lbl}):**", "", turn.thinking_markdown.strip()])

        if eff_mode == cls.MODE_COMPRESSED:
            t_lines.extend(["", "**Response Digest (Gemini):**", "", cls.compressRespMd(turn.response) or "*(empty response)*"])
        elif eff_mode == cls.MODE_PROSE:
            t_lines.extend(["", "**Response (Gemini \u2014 Prose):**", "", cls.proseRespMd(turn.response) or "*(empty response)*"])
        elif eff_mode == cls.MODE_FULL:
            t_lines.extend(["", "**Response (Gemini \u2014 Full):**", "", turn.response.markdown.strip() or "*(empty response)*"])
        return "\n".join(t_lines)

    @classmethod
    def renderChatSection(
        cls, chat: Any, turns: Sequence[Any], ordinal: int, total_chats: int,
        mode: str = MODE_COMPRESSED, collapse_probe_results: bool = True, include_thoughts: bool = True,
    ) -> str:
        """Render a single Chat and its scoped Turns into Markdown."""
        eff_mode = cls.validateMode(mode)
        hdr = cls._renderChatHeader(chat, turns, ordinal=ordinal, total_chats=total_chats)
        if not turns:
            return hdr
        rendered = [cls._renderSingleTurn(t, eff_mode, collapse_probe_results, include_thoughts) for t in turns]
        return hdr + "\n\n---\n\n" + "\n\n".join(rendered)

    @classmethod
    def defaultFilename(
        cls, mode: str, scope_slug: str, start_ymd: str, end_ymd: str,
        part_idx: Optional[int] = None, total_parts: Optional[int] = None,
    ) -> str:
        """Build canonical gemini_{mode}_{scope}_{start}_to_{end} filename."""
        clean_scope = cls.SAFE_SLUG_RE.sub("_", str(scope_slug or "all").lower()).strip("_") or "all"
        stem = f"gemini_{mode}_{clean_scope}_{start_ymd.replace('-', '')}_to_{end_ymd.replace('-', '')}"
        if part_idx is not None and total_parts is not None and total_parts > 1:
            return f"{stem}_part{part_idx :02d}_of_{total_parts :02d}.md"
        return f"{stem}.md"

    @classmethod
    def _splitLargeChat(
        cls, chat: Any, turns: Sequence[Any], idx: int, total_chats: int,
        eff_mode: str, collapse_probes: bool, include_thoughts: bool, budget: int,
    ) -> Tuple[List[List[Tuple[str, int, str]]], List[Tuple[str, int, str]], int]:
        """Split an oversized chat strictly on whole-turn boundaries."""
        full_parts: List[List[Tuple[str, int, str]]] = []
        slice_turns: List[Any] = []
        slice_mds: List[str] = []
        slice_b = len(cls._renderChatHeader(chat, turns, idx, total_chats, "Continued").encode("utf-8")) + 16

        for turn in turns:
            t_md = cls._renderSingleTurn(turn, eff_mode, collapse_probes, include_thoughts)
            t_b = len(t_md.encode("utf-8")) + 4
            if slice_turns and (slice_b + t_b > budget):
                lbl = f"Turns #{slice_turns[0].turn_index}..#{slice_turns[-1].turn_index}"
                hdr = cls._renderChatHeader(chat, slice_turns, idx, total_chats, lbl)
                full_parts.append([(chat.chat_id, len(slice_turns), hdr + "\n\n---\n\n" + "\n\n".join(slice_mds))])
                slice_turns, slice_mds, slice_b = [], [], len(hdr.encode("utf-8")) + 16
            slice_turns.append(turn)
            slice_mds.append(t_md)
            slice_b += t_b

        if not slice_turns:
            return full_parts, [], 0
        lbl = f"Turns #{slice_turns[0].turn_index}..#{slice_turns[-1].turn_index}"
        hdr = cls._renderChatHeader(chat, slice_turns, idx, total_chats, lbl)
        cur_sec = hdr + "\n\n---\n\n" + "\n\n".join(slice_mds)
        return full_parts, [(chat.chat_id, len(slice_turns), cur_sec)], len(cur_sec.encode("utf-8")) + 8

    @classmethod
    def _groupOnTurns(
        cls, selected: Sequence[Tuple[Any, List[Any]]], eff_mode: str,
        collapse_probes: bool, include_thoughts: bool, max_bytes: Optional[int],
    ) -> List[List[Tuple[str, int, str]]]:
        """Pack rendered chats across parts on whole-turn boundaries."""
        total_chats = len(selected)
        if not selected:
            return [[]]
        budget = max(256, max_bytes - min(1536, max(480, max_bytes // 4))) if max_bytes is not None else None
        parts: List[List[Tuple[str, int, str]]] = []
        cur_part: List[Tuple[str, int, str]] = []
        cur_bytes = 0

        for idx, (chat, turns) in enumerate(selected, start=1):
            full_sec = cls.renderChatSection(
                chat, turns, ordinal=idx, total_chats=total_chats, mode=eff_mode,
                collapse_probe_results=collapse_probes, include_thoughts=include_thoughts,
            )
            full_b = len(full_sec.encode("utf-8")) + 8
            if budget is None or full_b <= budget:
                if budget is not None and cur_part and cur_bytes + full_b > budget:
                    parts.append(cur_part)
                    cur_part, cur_bytes = [], 0
                cur_part.append((chat.chat_id, len(turns), full_sec))
                cur_bytes += full_b
                continue
            if cur_part:
                parts.append(cur_part)
                cur_part, cur_bytes = [], 0
            flushed, cur_part, cur_bytes = cls._splitLargeChat(
                chat, turns, idx, total_chats, eff_mode, collapse_probes, include_thoughts, budget
            )
            parts.extend(flushed)

        if cur_part or not parts:
            parts.append(cur_part)
        return parts

    @staticmethod
    def _computeVolume(selected: Sequence[Tuple[Any, List[Any]]]) -> Dict[str, Any]:
        """Aggregate raw source bytes, date bounds, and unique emitted files."""
        raw_p = raw_th = raw_r = 0
        all_dates: List[str] = []
        unique_files: set = set()
        for _, turns in selected:
            for turn in turns:
                raw_p += len(turn.prompt.markdown.encode("utf-8"))
                raw_r += len(turn.response.markdown.encode("utf-8"))
                if turn.thinking_markdown:
                    raw_th += len(turn.thinking_markdown.encode("utf-8"))
                if turn.date_ymd and turn.date_ymd != "0000-00-00":
                    all_dates.append(turn.date_ymd)
                unique_files.update(turn.response.emitted_files)
        return {
            "raw_prompt_bytes": raw_p, "raw_thought_bytes": raw_th, "raw_resp_bytes": raw_r,
            "raw_total_bytes": raw_p + raw_th + raw_r,
            "start_ymd": min(all_dates) if all_dates else "0000-00-00",
            "end_ymd": max(all_dates) if all_dates else "0000-00-00",
            "unique_emitted_file_count": len(unique_files),
        }

    @classmethod
    def _renderPartDoc(
        cls, grp: Sequence[Tuple[str, int, str]], p_idx: int, total_parts: int,
        account: str, eff_mode: str, scope_label: str, include_thoughts: bool,
        total_chats: int, total_turns: int, vol: Mapping[str, Any],
    ) -> str:
        """Assemble header, body sections, and EOF trailer for one digest part."""
        tick = "\x60"
        part_chats = len({cid for cid, _, _ in grp})
        part_turns = sum(tc for _, tc, _ in grp)
        part_tag = f" (Part {p_idx}/{total_parts})" if total_parts > 1 else ""
        th_lbl = "included" if include_thoughts else "omitted"
        p_b, t_b = cls.formatBytes(vol["raw_prompt_bytes"]), cls.formatBytes(vol["raw_thought_bytes"])
        r_b, tot_b = cls.formatBytes(vol["raw_resp_bytes"]), cls.formatBytes(vol["raw_total_bytes"])
        hdr = [
            f"# GEMINI COLLABORATION DIGEST \u2014 {tick}{eff_mode.upper()}{tick}{part_tag}",
            "",
            f"- **Account:** {tick}{account}{tick} | **Scope:** {tick}{scope_label}{tick} | "
            f"**Window:** {tick}{vol['start_ymd']}{tick} to {tick}{vol['end_ymd']}{tick} | **Thoughts:** {tick}{th_lbl}{tick}",
            f"- **Totals:** {tick}{total_chats}{tick} chats | {tick}{total_turns}{tick} turns | "
            f"{tick}{vol['unique_emitted_file_count']}{tick} unique workspace files emitted",
            f"- **Raw Source Volume:** Prompts {tick}{p_b}{tick} + Thoughts {tick}{t_b}{tick} + "
            f"Responses {tick}{r_b}{tick} = {tick}{tot_b}{tick}",
            "", "===", "",
        ]
        body = "\n\n===\n\n".join(sec for _, _, sec in grp)
        eof = (
            f"\n\n[EOF_QS_GEMINI_BUNDLE: mode={eff_mode} thoughts={th_lbl} part={p_idx}/{total_parts} "
            f"chats={part_chats}/{total_chats} turns={part_turns}/{total_turns}]\n"
        )
        return "\n".join(hdr) + (body if body else "*No matching chats.*") + eof

    @classmethod
    def renderDigestParts(
        cls, selected: Sequence[Tuple[Any, List[Any]]], account: str,
        mode: str = MODE_COMPRESSED, collapse_probe_results: bool = True,
        scope_label: str = "all", max_pack_kb: Optional[int] = None,
        include_thoughts: bool = True, max_tokens: Optional[int] = DEFAULT_MAX_TOKENS,
    ) -> Tuple[List[str], Dict[str, Any]]:
        """Render selected chats into 1..N token-bounded Markdown digest parts."""
        eff_mode = cls.validateMode(mode)
        total_chats, total_turns = len(selected), sum(len(turns) for _, turns in selected)
        vol = cls._computeVolume(selected)
        raw_total = vol["raw_total_bytes"]
        budgets = [
            b for b in (
                int(max_pack_kb) * 1024 if (max_pack_kb and int(max_pack_kb) > 0) else None,
                int(int(max_tokens) * cls.BYTES_PER_TOKEN_EST) if (max_tokens and int(max_tokens) > 0) else None,
            ) if b is not None
        ]
        grouped = cls._groupOnTurns(
            selected, eff_mode, collapse_probe_results, include_thoughts, min(budgets) if budgets else None
        )
        total_parts = len(grouped)
        rendered_parts: List[str] = []
        part_tokens: List[int] = []
        total_out_bytes = 0
        for p_idx, grp in enumerate(grouped, start=1):
            doc = cls._renderPartDoc(
                grp, p_idx, total_parts, account, eff_mode, scope_label,
                include_thoughts, total_chats, total_turns, vol,
            )
            total_out_bytes += len(doc.encode("utf-8"))
            part_tokens.append(cls.estimateTokens(doc))
            rendered_parts.append(doc)

        meta = {
            "account": account, "mode": eff_mode, "include_thoughts": bool(include_thoughts),
            "max_tokens": max_tokens, "scope_label": scope_label,
            "start_ymd": vol["start_ymd"], "end_ymd": vol["end_ymd"],
            "chat_count": total_chats, "turn_count": total_turns,
            "unique_emitted_file_count": vol["unique_emitted_file_count"],
            "raw_total_bytes": raw_total, "output_total_bytes": total_out_bytes,
            "part_token_estimates": part_tokens,
            "compression_ratio_x": round(raw_total / max(1, total_out_bytes), 2) if raw_total > 0 else 1.0,
            "part_count": total_parts,
        }
        return rendered_parts, meta

    @classmethod
    def bundleFromStore(
        cls, store: Any, output_dir_or_file: Optional[str | Path] = None,
        mode: str = MODE_COMPRESSED, chat_ids: Optional[Sequence[str]] = None,
        start_ymd: Optional[str] = None, end_ymd: Optional[str] = None,
        query_regex: Optional[str] = None, min_turns: int = 1,
        exclude_auto_sprint: bool = False, limit_chats: Optional[int] = None,
        reverse: bool = False, collapse_probe_results: bool = True,
        max_pack_kb: Optional[int] = None, include_thoughts: bool = True,
        turns_spec: Optional[str] = None, max_tokens: Optional[int] = DEFAULT_MAX_TOKENS,
    ) -> Dict[str, Any]:
        """Select chats from IntermediaryStore and atomically write digests."""
        selected = cls.selectChats(
            list(store.iterChats()), chat_ids=chat_ids, start_ymd=start_ymd, end_ymd=end_ymd,
            query_regex=query_regex, min_turns=min_turns, exclude_auto_sprint=exclude_auto_sprint,
            limit_chats=limit_chats, reverse=reverse, turns_spec=turns_spec,
        )
        scope_slug = query_regex if query_regex else ("_".join(chat_ids[ : 2]) if chat_ids else "all")
        parts, meta = cls.renderDigestParts(
            selected, account=store.account, mode=mode, collapse_probe_results=collapse_probe_results,
            scope_label=scope_slug, max_pack_kb=max_pack_kb, include_thoughts=include_thoughts, max_tokens=max_tokens,
        )
        raw_out = (
            Path(output_dir_or_file).expanduser().resolve()
            if output_dir_or_file is not None
            else store.paths.bundles_dir().resolve()
        )
        is_explicit = output_dir_or_file is not None and raw_out.suffix.lower() in (".md", ".txt")
        written_paths: List[Path] = []
        total_parts = len(parts)
        for p_idx, content in enumerate(parts, start=1):
            if is_explicit:
                target = (
                    raw_out
                    if total_parts == 1
                    else raw_out.parent / f"{raw_out.stem}_part{p_idx :02d}_of_{total_parts :02d}{raw_out.suffix}"
                )
            else:
                target = raw_out / cls.defaultFilename(
                    meta["mode"], scope_slug, meta["start_ymd"], meta["end_ymd"], p_idx, total_parts
                )
            workspace.AtomicFileWriter.write_text_atomic(target, content)
            written_paths.append(target)
        meta["output_paths"] = written_paths
        return meta

    # Legacy snake_case 1-line compatibility aliases.
    validate_mode = validateMode
    normalize_ymd_bound = normYmdBound
    parse_turns_filter = parseTurnsFilter
    estimate_tokens = estimateTokens
    format_compact_bytes = formatBytes
    format_turn_attachments_line = formatTurnFiles
    collapse_probe_markdown = collapseProbeMd
    collapse_read_markdown = collapseReadMd
    compress_response_markdown = compressRespMd
    prose_response_markdown = proseRespMd
    select_chats = selectChats
    render_chat_section = renderChatSection
    default_bundle_filename = defaultFilename
    render_digest_parts = renderDigestParts
    bundle_from_store = bundleFromStore
    _chat_matches_query = _chatMatchesQuery
    _render_chat_header = _renderChatHeader
    _render_single_turn = _renderSingleTurn
    _group_sections_on_turn_boundaries = _groupOnTurns
    _compute_selected_volume = _computeVolume
