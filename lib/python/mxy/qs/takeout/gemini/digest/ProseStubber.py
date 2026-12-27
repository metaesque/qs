"""Mode B block, READ/PROBE dump, and response compressor for chat digests."""

import re
from typing import Any, List, Optional, Sequence, Tuple

from mxy.qs.takeout.gemini import model  # Response


class ProseStubber:
    """Collapses READ/PROBE prompt dumps and stubs Mode B or long code blocks."""

    DEFAULT_MAX_PROSE_CODE_LINES: int = 25
    FENCE_OPEN_RE = re.compile(r"^ {0,3}(\x60{3,})([^\x60]*?)\s*$")
    MODE_B_OPEN_RE = re.compile(
        r"^ {0,3}\[(FILE|FILE_PART|PATCH|APPEND|PROBE|READ|SPRINT|SPRINT_UPDATE|ATTACH|RFQ|JSON)"
        r"(?::([^\]]*))?\]\s*$"
    )
    DECISION_OPEN_RE = re.compile(r"^ {0,3}\[(TODO|REM|ADD)(?::[^\]]*)?\]\s*$")
    PROBE_HEADER_RE = re.compile(
        r"^\s*#{1,4}\s*\x60?\[PROBE\]\x60?\s*Execution\s+Results\b",
        re.IGNORECASE,
    )
    READ_HEADER_RE = re.compile(
        r"^\s*#{1,4}\s*\x60?\[READ\]\x60?[^\n]*\bResults\b",
        re.IGNORECASE,
    )
    FILE_SUB_RE = re.compile(r"^\s*#{4,6}\s+\S+")
    HUMAN_ADDENDUM_RE = re.compile(
        r"^\s*#{1,3}\s*(?:MORE\b|NOTES?\b|QUESTIONS?\b|ANSWERS?\b|CONTEXT\b)",
        re.IGNORECASE,
    )
    TABLE_DIVIDER_RE = re.compile(r"^\s*\|[\s:|-]+\|\s*$")

    @staticmethod
    def formatBytes(byte_count: int) -> str:
        """Format byte size concisely as B, KB, or MB."""
        if byte_count < 1024:
            return f"{byte_count} B"
        if byte_count < 1024 * 1024:
            return f"{byte_count / 1024.0 :.1f} KB"
        return f"{byte_count / (1024.0 * 1024.0) :.2f} MB"

    @staticmethod
    def _isFenceClose(stripped: str, open_ticks: int) -> bool:
        """Return True when stripped closes an open_ticks backtick fence."""
        lead = stripped.lstrip(" ")
        return bool(
            len(stripped) - len(lead) <= 3
            and len(lead) >= open_ticks
            and set(lead) == {"\x60"}
        )

    @staticmethod
    def _matchesCloseTag(line: str, tag: str) -> bool:
        """Return True if line closes a [TAG] or [TAG:...] Mode B block."""
        s = line.strip()
        return bool(
            len(line) - len(line.lstrip(" ")) <= 3
            and s.startswith(f"[/{tag}")
            and s.endswith("]")
            and (len(s) == len(tag) + 3 or s[len(tag) + 2] in (":", " "))
        )

    @classmethod
    def collapseProbeMd(cls, prompt_markdown: str) -> str:
        """Collapse pasted [PROBE] stdout dumps while keeping human notes."""
        lines = str(prompt_markdown or "").split("\n")
        start_idx = next(
            (i for i, ln in enumerate(lines) if cls.PROBE_HEADER_RE.match(ln)),
            None,
        )
        if start_idx is None:
            return prompt_markdown

        end_idx = len(lines)
        active_fence = 0
        for idx in range(start_idx + 1, len(lines)):
            stripped = lines[idx].rstrip()
            if active_fence == 0:
                m_open = cls.FENCE_OPEN_RE.match(stripped)
                if m_open:
                    active_fence = len(m_open.group(1))
                    continue
                if cls.HUMAN_ADDENDUM_RE.match(stripped):
                    end_idx = idx
                    break
            elif cls._isFenceClose(stripped, active_fence):
                active_fence = 0

        probe_slice = lines[start_idx : end_idx]
        collapsed_bytes = len("\n".join(probe_slice).encode("utf-8"))
        summary_line = (
            f"> *[Automated [PROBE] Execution Output Collapsed: "
            f"{len(probe_slice)} lines, {cls.formatBytes(collapsed_bytes)} "
            f"\u2014 human steering preserved]*"
        )
        prefix = "\n".join(lines[ : start_idx]).rstrip()
        suffix = "\n".join(lines[end_idx : ]).lstrip("\n")
        return "\n\n".join(p for p in (prefix, summary_line, suffix) if p)

    @classmethod
    def _scanReadSpan(
        cls, lines: Sequence[str], start_idx: int
    ) -> Tuple[int, int]:
        """Return (end_idx, file_count) for one [READ] workspace result dump."""
        end_idx, active_fence, file_count, saw_payload = (
            len(lines),
            0,
            0,
            False,
        )
        for idx in range(start_idx + 1, len(lines)):
            stripped = lines[idx].rstrip()
            if active_fence > 0:
                if cls._isFenceClose(stripped, active_fence):
                    active_fence = 0
                continue
            m_open = cls.FENCE_OPEN_RE.match(stripped)
            if m_open:
                active_fence = len(m_open.group(1))
                saw_payload = True
                continue
            if cls.HUMAN_ADDENDUM_RE.match(stripped):
                return idx, file_count
            if cls.FILE_SUB_RE.match(stripped):
                file_count += 1
                saw_payload = True
                continue
            s_trim = stripped.strip()
            if not s_trim or (not saw_payload and s_trim.startswith((">", "-"))):
                continue
            return idx, file_count
        return end_idx, file_count

    @classmethod
    def collapseReadMd(cls, prompt_markdown: str) -> str:
        """Collapse pasted [READ] file dumps while keeping human notes."""
        text = str(prompt_markdown or "")
        for _ in range(8):
            lines = text.split("\n")
            start_idx = next(
                (
                    i
                    for i, ln in enumerate(lines)
                    if cls.READ_HEADER_RE.match(ln)
                ),
                None,
            )
            if start_idx is None:
                return text
            end_idx, file_count = cls._scanReadSpan(lines, start_idx)
            read_slice = lines[start_idx : end_idx]
            byte_len = len("\n".join(read_slice).encode("utf-8"))
            f_lbl = f"{file_count} file(s), " if file_count > 0 else ""
            receipt = (
                f"> *[Automated [READ] Workspace File Dump Collapsed: "
                f"{f_lbl}{len(read_slice)} lines, {cls.formatBytes(byte_len)} "
                f"\u2014 human steering preserved]*"
            )
            prefix = "\n".join(lines[ : start_idx]).rstrip()
            suffix = "\n".join(lines[end_idx : ]).lstrip("\n")
            text = "\n\n".join(p for p in (prefix, receipt, suffix) if p)
        return text

    @classmethod
    def _summarizeFencedBlock(
        cls, lang: str, body_lines: Sequence[str]
    ) -> str:
        """Build a 1-line receipt for an elided code or Mode B capture block."""
        joined = "\n".join(body_lines)
        byte_len = len(joined.encode("utf-8"))
        ticks = "\x60\x60\x60"
        meta = model.Response.extractMeta(f"{ticks}\n{joined}\n{ticks}")
        channels = meta["capture_channels"]
        files = meta["emitted_files"]
        if channels:
            ch_str = ", ".join(channels)
            if files:
                shown = ", ".join(files[ : 4])
                more = f" (+{len(files) - 4} more)" if len(files) > 4 else ""
                return (
                    f"> *[Capture Block Elided: {len(body_lines)} lines, "
                    f"{cls.formatBytes(byte_len)} \u2014 Channels: {ch_str} | "
                    f"Files: {shown}{more}]*"
                )
            return (
                f"> *[Capture Block Elided: {len(body_lines)} lines, "
                f"{cls.formatBytes(byte_len)} \u2014 Channels: {ch_str}]*"
            )
        lang_tok = lang.split()[0] if lang.split() else ""
        lang_lbl = f" ({lang_tok})" if lang_tok else ""
        return (
            f"> *[Code Block{lang_lbl} Elided: {len(body_lines)} lines, "
            f"{cls.formatBytes(byte_len)}]*"
        )

    @staticmethod
    def _summarizeTableBlock(table_lines: Sequence[str]) -> str:
        """Build a 1-line structural receipt for a Markdown pipe table."""
        if not table_lines:
            return ""
        header_cells = [
            c.strip()
            for c in table_lines[0].strip().strip("|").split("|")
            if c.strip()
        ]
        col_count = max(1, len(header_cells))
        data_rows = max(0, len(table_lines) - 2)
        preview = " | ".join(header_cells[ : 4]) + (
            " | ..." if len(header_cells) > 4 else ""
        )
        return (
            f"> *[Table Elided: {data_rows} data rows x {col_count} cols "
            f"({preview})]*"
        )

    @classmethod
    def _consumeFence(
        cls, lines: Sequence[str], start_idx: int, open_ticks: int
    ) -> Tuple[List[str], Optional[str], int]:
        """Collect lines inside a fenced block and return (body, close, next_i)."""
        body_buf: List[str] = []
        idx = start_idx + 1
        total = len(lines)
        while idx < total:
            cand = lines[idx].rstrip()
            if cls._isFenceClose(cand, open_ticks):
                return body_buf, lines[idx], idx + 1
            body_buf.append(lines[idx])
            idx += 1
        return body_buf, None, idx

    @classmethod
    def _consumeTable(
        cls, lines: Sequence[str], start_idx: int
    ) -> Optional[Tuple[str, int]]:
        """Consume a Markdown pipe table at start_idx into (receipt, next_i)."""
        s_trim = lines[start_idx].strip()
        total = len(lines)
        if not (
            s_trim.startswith("|")
            and s_trim.endswith("|")
            and start_idx + 1 < total
            and cls.TABLE_DIVIDER_RE.match(lines[start_idx + 1])
        ):
            return None
        tbl_buf: List[str] = []
        idx = start_idx
        while (
            idx < total
            and lines[idx].strip().startswith("|")
            and lines[idx].strip().endswith("|")
        ):
            tbl_buf.append(lines[idx].strip())
            idx += 1
        return cls._summarizeTableBlock(tbl_buf), idx

    @classmethod
    def compressRespMd(
        cls,
        response: Any,
        max_prose_lines: int = 28,
        max_line_chars: int = 260,
    ) -> str:
        """Distill a Response into headings, key bullets, and block receipts."""
        raw_md = getattr(response, "markdown", response)
        lines = str(raw_md or "").split("\n")
        kept: List[str] = []
        prose_count, omitted_prose, idx, total = 0, 0, 0, len(lines)

        while idx < total:
            stripped = lines[idx].rstrip()
            m_fence = cls.FENCE_OPEN_RE.match(stripped)
            if m_fence:
                body_buf, _, idx = cls._consumeFence(
                    lines, idx, len(m_fence.group(1))
                )
                lang = m_fence.group(2).strip()
                kept.append(cls._summarizeFencedBlock(lang, body_buf))
                continue
            tbl_hit = cls._consumeTable(lines, idx)
            if tbl_hit is not None:
                kept.append(tbl_hit[0])
                idx = tbl_hit[1]
                continue
            s_trim = stripped.strip()
            if not model.Response.TELEMETRY_LINE_RE.match(stripped):
                if not s_trim or s_trim == "---":
                    if kept and kept[-1] != "":
                        kept.append("")
                elif s_trim.startswith("#"):
                    kept.append(s_trim)
                elif prose_count < max_prose_lines:
                    over = len(stripped) > max_line_chars
                    line_out = (
                        stripped[ : max_line_chars - 3].rstrip() + "..."
                        if over
                        else stripped
                    )
                    kept.append(line_out)
                    prose_count += 1
                else:
                    omitted_prose += 1
            idx += 1

        if omitted_prose > 0:
            kept.append(
                f"> *[... {omitted_prose} additional prose lines elided ...]*"
            )
        return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()

    @classmethod
    def _formatModeBStub(
        cls, descriptors: Sequence[str], omitted_lines: Sequence[str]
    ) -> str:
        """Build a backtick-free 1-line stub for an omitted Mode B block."""
        deduped = list(
            dict.fromkeys(
                d.replace("\x60", "").strip() for d in descriptors if d.strip()
            )
        )
        shown = ", ".join(deduped[ : 8])
        if len(deduped) > 8:
            shown += f", +{len(deduped) - 8} more"
        byte_len = len("\n".join(omitted_lines).encode("utf-8"))
        return (
            f"[OMITTED MODE B BLOCK: {shown} "
            f"({len(omitted_lines)} lines, {cls.formatBytes(byte_len)})]"
        )

    @classmethod
    def _scanModeBFence(
        cls, body_lines: Sequence[str]
    ) -> Tuple[List[str], List[str], List[str], bool]:
        """Partition fenced body_lines into Mode B stubs and decision blocks."""
        descriptors: List[str] = []
        omitted_lines: List[str] = []
        decisions: List[str] = []
        decision_only = True
        b_idx, b_total = 0, len(body_lines)

        while b_idx < b_total:
            r_line = body_lines[b_idx].rstrip()
            m_mb = cls.MODE_B_OPEN_RE.match(r_line)
            if m_mb:
                decision_only = False
                tag = m_mb.group(1)
                arg = (m_mb.group(2) or "").replace("\x60", "").strip()
                descriptors.append(f"{tag} {arg}" if arg else tag)
                omitted_lines.append(body_lines[b_idx])
                b_idx += 1
                while b_idx < b_total:
                    omitted_lines.append(body_lines[b_idx])
                    if cls._matchesCloseTag(body_lines[b_idx].rstrip(), tag):
                        b_idx += 1
                        break
                    b_idx += 1
                continue
            m_dec = cls.DECISION_OPEN_RE.match(r_line)
            if m_dec:
                d_tag = m_dec.group(1)
                dec_buf = [body_lines[b_idx]]
                b_idx += 1
                while b_idx < b_total:
                    dec_buf.append(body_lines[b_idx])
                    if cls._matchesCloseTag(body_lines[b_idx].rstrip(), d_tag):
                        b_idx += 1
                        break
                    b_idx += 1
                decisions.append("\n".join(dec_buf))
                continue
            if r_line.strip():
                decision_only = False
            omitted_lines.append(body_lines[b_idx])
            b_idx += 1
        return descriptors, omitted_lines, decisions, decision_only

    @classmethod
    def _renderFencedBlock(
        cls,
        open_line: str,
        lang: str,
        body_lines: Sequence[str],
        close_line: Optional[str],
        max_code_lines: int,
    ) -> List[str]:
        """Stub Mode B or >max_code_lines code fences while keeping decisions."""
        descriptors, omitted, decisions, dec_only = cls._scanModeBFence(
            body_lines
        )
        if descriptors:
            stub = cls._formatModeBStub(descriptors, omitted)
            return [stub, "", *decisions] if decisions else [stub]
        if decisions and dec_only:
            return ["\n".join(decisions)]
        if len(body_lines) <= max_code_lines:
            raw_blk = [open_line, *body_lines] + (
                [close_line] if close_line is not None else []
            )
            return ["\n".join(raw_blk)]
        lang_tok = (
            (lang.split()[0] if lang.split() else "text")
            .replace("\x60", "")
            .replace("[", "")
            .replace("]", "")
        )
        byte_len = len("\n".join(body_lines).encode("utf-8"))
        return [
            f"[OMITTED CODE BLOCK: {lang_tok or 'text'} "
            f"({len(body_lines)} lines, {cls.formatBytes(byte_len)})]"
        ]

    @classmethod
    def stubMd(
        cls,
        raw_markdown: str,
        max_code_lines: int = DEFAULT_MAX_PROSE_CODE_LINES,
    ) -> str:
        """Render response Markdown into MODE_PROSE with 1-line block stubs."""
        raw_md = str(raw_markdown or "")
        if not raw_md.strip():
            return ""
        lines = raw_md.split("\n")
        kept: List[str] = []
        idx, total = 0, len(lines)

        while idx < total:
            stripped = lines[idx].rstrip()
            m_fence = cls.FENCE_OPEN_RE.match(stripped)
            if m_fence:
                open_line = lines[idx]
                lang = m_fence.group(2).strip()
                body_buf, close_line, idx = cls._consumeFence(
                    lines, idx, len(m_fence.group(1))
                )
                kept.extend(
                    cls._renderFencedBlock(
                        open_line, lang, body_buf, close_line, max_code_lines
                    )
                )
                continue

            m_mb = cls.MODE_B_OPEN_RE.match(stripped)
            if m_mb:
                tag = m_mb.group(1)
                arg = (m_mb.group(2) or "").replace("\x60", "").strip()
                desc = f"{tag} {arg}" if arg else tag
                mb_buf = [lines[idx]]
                idx += 1
                while idx < total:
                    mb_buf.append(lines[idx])
                    if cls._matchesCloseTag(lines[idx].rstrip(), tag):
                        idx += 1
                        break
                    idx += 1
                kept.append(cls._formatModeBStub([desc], mb_buf))
                continue

            kept.append(lines[idx])
            idx += 1
        return "\n".join(kept).strip()

    @classmethod
    def stubResponse(
        cls,
        response: Any,
        max_code_lines: int = DEFAULT_MAX_PROSE_CODE_LINES,
    ) -> str:
        """Render a Response model into MODE_PROSE Markdown."""
        return cls.stubMd(response.markdown, max_code_lines=max_code_lines)

    # Legacy snake_case 1-line compatibility aliases.
    format_compact_bytes = formatBytes
    collapse_probe_markdown = collapseProbeMd
    collapse_read_markdown = collapseReadMd
    compress_response_markdown = compressRespMd
    stub_markdown = stubMd
    stub_response = stubResponse
    _matches_closing_tag = _matchesCloseTag
    _format_mode_b_stub = _formatModeBStub
    _render_fenced_block = _renderFencedBlock
    _summarize_fenced_block = _summarizeFencedBlock
    _summarize_table_block = _summarizeTableBlock
