"""Lossless per-chat transcript.md exporter with 6-tick turn isolation and disk receipts."""

import hashlib
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .DigestBundler import DigestBundler
from .ProseStubber import ProseStubber
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs.takeout.gemini import catalog, model  # ArchetypeClassifier, ChatCatalog, HeaderCache, Chat, Turn


class TranscriptExporter:
    """Exports qs/data/analysis/{chat_id}/transcript.md with prose, tables, and disk receipts."""

    STATUS_MATCHES_LIVE_DISK = "MATCHES_LIVE_DISK"
    STATUS_MODIFIED_SINCE_CHAT = "MODIFIED_SINCE_CHAT"
    STATUS_NOT_ON_DISK = "NOT_ON_DISK"

    MAX_INLINE_CODE_FENCE_LINES: int = 55
    MAX_INLINE_TEXT_FENCE_LINES: int = 85
    MIN_NAMED_FILE_FENCE_LINES: int = 25
    MAX_PROMPT_INLINE_FENCE_LINES: int = 85

    FILE_ARG_SPLIT_RE = re.compile(r"^([^\s\]]+)(?:\s+PART=(\d+)/(\d+))?\s*$", re.IGNORECASE)
    PATCH_HUNK_HDR_RE = re.compile(
        r"^\s*@@\s+(replace|insert_after|insert_before|delete)\s+(.+?)\s*$"
    )
    PROMPT_FENCED_MB_RE = re.compile(
        r"^ {0,3}\[(READ|PROBE)\]\s*$", re.IGNORECASE
    )
    ZERO_WIDTH_CHARS_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")
    BACKTICK_RUN_RE = re.compile(r"\x60+")
    ATT_SIZE_STRIP_RE = re.compile(
        r"^(.*?)\s*\(\d+(?:\.\d+)?\s*[KMGT]?B\)\s*$", re.IGNORECASE
    )
    CODE_FENCE_LANGS = frozenset(
        {
            "py", "python", "js", "javascript", "mjs", "cjs", "ts", "tsx",
            "jsx", "html", "css", "json", "jsonl", "dot", "graphviz",
            "bash", "sh", "zsh", "sql", "yaml", "yml", "toml", "xml",
        }
    )
    PRE_FENCE_FILE_HINT_RE = re.compile(
        r"(?:^|\b)(?:File(?:\s*#?\d+)?\s*[:\u2014-]\s*|Path\s*:\s*)?"
        r"([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\."
        r"(?:py|js|mjs|html|css|json|md|txt|dot|sh|yaml|yml|toml|sql|xml))\b",
        re.IGNORECASE,
    )
    FULL_DOC_PREFIXES = (
        "\x3c!DOCTYPE",
        "\x3chtml",
        "#!/usr/bin",
        "# METACLAW",
        "digraph ",
    )

    @staticmethod
    def normSha256(text: str) -> str:
        """Compute 64-hex SHA-256 over LF-normalized text with trailing LF."""
        norm = str(text or "").replace("\r\n", "\n").rstrip("\n") + "\n"
        return hashlib.sha256(norm.encode("utf-8")).hexdigest()

    @classmethod
    def _cleanWs(cls, raw_text: str) -> str:
        """Strip zero-width cursor chars and normalize NBSP to ASCII spaces."""
        cleaned = str(raw_text or "").replace("\r\n", "\n").replace("\r", "\n")
        cleaned = cls.ZERO_WIDTH_CHARS_RE.sub("", cleaned).replace("\u00a0", " ")
        return "\n".join(ln.rstrip() for ln in cleaned.split("\n"))

    @staticmethod
    def _isCloseTag(line: str, tag: str) -> bool:
        """Return True when line closes a [TAG] or [TAG:...] Mode B block."""
        s = line.strip()
        return bool(
            len(line) - len(line.lstrip(" ")) <= 3
            and s.startswith(f"[/{tag}")
            and s.endswith("]")
            and (len(s) == len(tag) + 3 or s[len(tag) + 2] in (":", " "))
        )

    @classmethod
    def _wrapRoleMd(cls, body_md: str) -> str:
        """Wrap non-empty turn Markdown inside a >=6-backtick fence."""
        runs = [len(m.group(0)) for m in cls.BACKTICK_RUN_RE.finditer(body_md)]
        ticks = "\x60" * max(6, max(runs, default=0) + 1)
        return f"{ticks}markdown\n{body_md}\n{ticks}"

    @classmethod
    def _dedupTurnFilesLine(cls, turn: Any) -> str:
        """Deduplicate merged attachment labels, preferring sized entries."""
        raw_line = DigestBundler.formatTurnFiles(turn)
        if not raw_line or ":" not in raw_line:
            return raw_line
        sep = ":**" if ":**" in raw_line else ":"
        prefix, rest = raw_line.split(sep, 1)
        chosen: Dict[str, str] = {}
        order: List[str] = []
        for raw_item in rest.split(","):
            item = raw_item.strip()
            if not item:
                continue
            m_sz = cls.ATT_SIZE_STRIP_RE.match(item)
            base_key = (m_sz.group(1) if m_sz else item).strip().lower()
            if base_key not in chosen:
                chosen[base_key] = item
                order.append(base_key)
            elif m_sz and not cls.ATT_SIZE_STRIP_RE.match(chosen[base_key]):
                chosen[base_key] = item
        return (
            f"{prefix}{sep} {', '.join(chosen[k] for k in order)}"
            if order
            else ""
        )

    @staticmethod
    def resolveSafePath(projects_root: Path, raw_rel_path: str) -> Optional[Path]:
        """Resolve a relative Mode B path inside projects_root safely."""
        cleaned = str(raw_rel_path or "").replace("\x60", "").strip()
        while cleaned.startswith("./"):
            cleaned = cleaned[2 : ]
        if (
            not cleaned
            or cleaned.startswith(("/", "~"))
            or "\\" in cleaned
            or "\x00" in cleaned
        ):
            return None
        parts = Path(cleaned).parts
        if not parts or any(p in ("", ".", "..") for p in parts):
            return None
        root_resolved = Path(projects_root).expanduser().resolve()
        cand = Path(root_resolved, *parts)
        try:
            cand.parent.resolve().relative_to(root_resolved)
        except (OSError, ValueError):
            return None
        return cand

    @staticmethod
    def _makeReceipt(
        op: str, rel: str, part: str, status: str, lines: Sequence[str], sha: str, live: Optional[str]
    ) -> Dict[str, Any]:
        """Build a receipt dictionary for an elided FILE or PATCH payload."""
        return {
            "op": op, "rel_path": rel, "part_label": part, "status": status,
            "line_count": len(lines), "byte_count": len("\n".join(lines).encode("utf-8")),
            "emitted_sha12": sha[ : 12], "live_sha12": live[ : 12] if live else None,
        }

    @classmethod
    def verifyFileBlock(
        cls, projects_root: Path, raw_arg: str, body_lines: Sequence[str]
    ) -> Dict[str, Any]:
        """Compare an emitted [FILE:...] payload against live disk."""
        clean_arg = str(raw_arg or "").replace("\x60", "").strip()
        m_arg = cls.FILE_ARG_SPLIT_RE.match(clean_arg)
        rel_path = m_arg.group(1) if m_arg else clean_arg
        part = f" PART={m_arg.group(2)}/{m_arg.group(3)}" if (m_arg and m_arg.group(2)) else ""
        joined = "\n".join(body_lines)
        emitted_sha = cls.normSha256(joined)
        disk_path = cls.resolveSafePath(projects_root, rel_path)
        if disk_path is None or not disk_path.is_file():
            return cls._makeReceipt("FILE", rel_path, part, cls.STATUS_NOT_ON_DISK, body_lines, emitted_sha, None)
        live_text = disk_path.read_text(encoding="utf-8", errors="replace")
        live_sha = cls.normSha256(live_text)
        matches = (
            (bool(joined.strip()) and joined.replace("\r\n", "\n").strip() in live_text.replace("\r\n", "\n"))
            if part else (emitted_sha == live_sha)
        )
        st = cls.STATUS_MATCHES_LIVE_DISK if matches else cls.STATUS_MODIFIED_SINCE_CHAT
        return cls._makeReceipt("FILE", rel_path, part, st, body_lines, emitted_sha, live_sha)

    @classmethod
    def verifyPatchBlock(
        cls, projects_root: Path, raw_arg: str, body_lines: Sequence[str]
    ) -> Dict[str, Any]:
        """Verify whether surgical [PATCH:...] hunks match live disk."""
        rel_path = str(raw_arg or "").replace("\x60", "").strip().lstrip("./")
        emitted_sha = cls.normSha256("\n".join(body_lines))
        disk_path = cls.resolveSafePath(projects_root, rel_path)
        if disk_path is None or not disk_path.is_file():
            return cls._makeReceipt("PATCH", rel_path, "", cls.STATUS_NOT_ON_DISK, body_lines, emitted_sha, None)
        live_norm = disk_path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        live_sha = cls.normSha256(live_norm)
        hunks: List[Tuple[str, str, List[str]]] = []
        cur_op, cur_target, cur_buf = "", "", []
        for ln in body_lines:
            m_hdr = cls.PATCH_HUNK_HDR_RE.match(ln)
            if m_hdr:
                if cur_op:
                    hunks.append((cur_op, cur_target, cur_buf))
                cur_op, cur_target, cur_buf = m_hdr.group(1).lower(), m_hdr.group(2).strip(), []
            elif cur_op and not ln.strip().startswith("@@ end"):
                cur_buf.append(ln)
        if cur_op:
            hunks.append((cur_op, cur_target, cur_buf))
        matches = bool(hunks) and all(
            (
                not re.search(rf"\b{re.escape(tgt.split('>>')[-1].split('.')[-1].strip())}\b", live_norm)
                if op == "delete" else (bool("\n".join(buf).strip()) and "\n".join(buf).strip() in live_norm)
            )
            for op, tgt, buf in hunks
        )
        st = cls.STATUS_MATCHES_LIVE_DISK if matches else cls.STATUS_MODIFIED_SINCE_CHAT
        return cls._makeReceipt("PATCH", rel_path, "", st, body_lines, emitted_sha, live_sha)

    @classmethod
    def formatReceiptLine(cls, receipt: Mapping[str, Any]) -> str:
        """Render a zero-backtick 1-line receipt for an elided FILE or PATCH."""
        rel = str(receipt["rel_path"]).replace("\x60", "")
        part = receipt.get("part_label") or ""
        size_lbl = ProseStubber.formatBytes(int(receipt["byte_count"]))
        live_lbl = (
            f"sha256={receipt['live_sha12']}"
            if receipt.get("live_sha12")
            else "none"
        )
        return (
            f"> *[MODE B {receipt['op']} RECEIPT: {rel}{part} | "
            f"Status: {receipt['status']} | Emitted: {receipt['line_count']} lines "
            f"({size_lbl}, sha256={receipt['emitted_sha12']}) | Live: {live_lbl}]*"
        )

    @classmethod
    def _maybeStubLegacyFence(
        cls, projects_root: Path, lang_raw: str, body_lines: Sequence[str],
        kept_lines: Sequence[str], receipts_out: List[Dict[str, Any]],
    ) -> Optional[str]:
        """Stub large pre-GemX fenced file blocks while keeping short code."""
        n_lines = len(body_lines)
        if n_lines < cls.MIN_NAMED_FILE_FENCE_LINES:
            return None
        lang_tok = (lang_raw.split()[0].lower() if lang_raw.split() else "").strip("\x60[]")
        m_info = cls.PRE_FENCE_FILE_HINT_RE.search(lang_raw.replace("\x60", " "))
        hint = m_info.group(1) if m_info else ""
        if not hint:
            for prev in [ln.strip().replace("\x60", "") for ln in reversed(kept_lines) if ln.strip()][ : 2]:
                if prev.startswith(("#", "**File", "- **File", "* **File", "File ")) or "/" in prev or prev.endswith(":"):
                    m_prev = cls.PRE_FENCE_FILE_HINT_RE.search(prev)
                    if m_prev:
                        hint = m_prev.group(1)
                        break
        first_ln = next((ln.strip() for ln in body_lines if ln.strip()), "")
        full_hdr = first_ln.startswith(cls.FULL_DOC_PREFIXES)
        if not (
            hint or full_hdr
            or (lang_tok in cls.CODE_FENCE_LANGS and n_lines > cls.MAX_INLINE_CODE_FENCE_LINES)
            or n_lines > cls.MAX_INLINE_TEXT_FENCE_LINES
        ):
            return None
        if hint and "/" in hint:
            disk_cand = cls.resolveSafePath(projects_root, hint)
            if disk_cand is not None and disk_cand.is_file():
                rec = cls.verifyFileBlock(projects_root, hint, body_lines)
                receipts_out.append(rec)
                return cls.formatReceiptLine(rec)
        joined = "\n".join(body_lines)
        sz = ProseStubber.formatBytes(len(joined.encode("utf-8")))
        sha12 = cls.normSha256(joined)[ : 12]
        lbl = f"file={hint}" if hint else f"lang={lang_tok or 'text'}"
        return f"> *[LEGACY FENCED BLOCK ELIDED: {lbl} | {n_lines} lines ({sz}, sha256={sha12}) | Head: {first_ln.replace('\x60', '')[ : 64]!r}]*"

    @classmethod
    def debloatPromptMd(cls, raw_prompt: str) -> str:
        """Strip stamps, normalize NBSP/ZWSP, and collapse READ/PROBE dumps."""
        cleaned = cls._cleanWs(model.Turn.stripStamps(raw_prompt))
        cleaned = ProseStubber.collapseReadMd(
            ProseStubber.collapseProbeMd(cleaned)
        )
        lines = cleaned.split("\n")
        out: List[str] = []
        idx, total = 0, len(lines)
        while idx < total:
            m_fence = ProseStubber.FENCE_OPEN_RE.match(lines[idx].rstrip())
            if not m_fence:
                out.append(lines[idx])
                idx += 1
                continue
            ticks = len(m_fence.group(1))
            f_buf = [lines[idx]]
            idx += 1
            while idx < total:
                f_buf.append(lines[idx])
                cand = lines[idx].rstrip()
                lead = cand.lstrip(" ")
                idx += 1
                if (
                    len(cand) - len(lead) <= 3
                    and len(lead) >= ticks
                    and set(lead) == {"\x60"}
                ):
                    break
            inner_first = f_buf[1].strip() if len(f_buf) > 2 else ""
            is_auto = inner_first.startswith("# METACLAW MULTI-FILE PACK") or bool(
                cls.PROMPT_FENCED_MB_RE.match(inner_first)
            )
            if is_auto or len(f_buf) > cls.MAX_PROMPT_INLINE_FENCE_LINES:
                sz = ProseStubber.formatBytes(
                    len("\n".join(f_buf).encode("utf-8"))
                )
                lbl = (
                    "Automated Inline Prompt Pack"
                    if is_auto
                    else "Large User Fenced Block"
                )
                out.append(f"> *[{lbl} Elided: {len(f_buf)} lines, {sz}]*")
            else:
                out.extend(f_buf)
        return "\n".join(out).strip()

    @classmethod
    def _debloatModeBBody(
        cls, projects_root: Path, body_lines: Sequence[str], receipts_out: List[Dict[str, Any]]
    ) -> Tuple[bool, List[str]]:
        """Replace fenced Mode B FILE/PATCH directives with disk receipts."""
        rendered: List[str] = []
        saw_mode_b, b_idx, b_total = False, 0, len(body_lines)
        while b_idx < b_total:
            r_line = body_lines[b_idx].rstrip()
            m_mb = ProseStubber.MODE_B_OPEN_RE.match(r_line)
            if m_mb:
                saw_mode_b = True
                tag, arg = m_mb.group(1).upper(), (m_mb.group(2) or "").replace("\x60", "").strip()
                payload: List[str] = []
                b_idx += 1
                while b_idx < b_total:
                    if cls._isCloseTag(body_lines[b_idx].rstrip(), tag):
                        b_idx += 1
                        break
                    payload.append(body_lines[b_idx])
                    b_idx += 1
                if tag in ("FILE", "FILE_PART", "PATCH"):
                    fn = cls.verifyPatchBlock if tag == "PATCH" else cls.verifyFileBlock
                    rec = fn(projects_root, arg, payload)
                    receipts_out.append(rec)
                    rendered.append(cls.formatReceiptLine(rec))
                else:
                    sz = ProseStubber.formatBytes(len("\n".join(payload).encode("utf-8")))
                    rendered.append(f"> *[MODE B {f'{tag} {arg}'.strip()} BLOCK ELIDED: {len(payload)} lines, {sz}]*")
                continue
            m_dec = ProseStubber.DECISION_OPEN_RE.match(r_line)
            if m_dec:
                saw_mode_b, d_tag, dec_buf = True, m_dec.group(1), [body_lines[b_idx]]
                b_idx += 1
                while b_idx < b_total:
                    dec_buf.append(body_lines[b_idx])
                    b_idx += 1
                    if cls._isCloseTag(dec_buf[-1].rstrip(), d_tag):
                        break
                rendered.append("\n".join(dec_buf))
                continue
            b_idx += 1
        return saw_mode_b, rendered

    @classmethod
    def debloatResponseMd(
        cls, raw_response: str, projects_root: Path
    ) -> Tuple[str, List[Dict[str, Any]]]:
        """Keep assistant prose/tables while stubbing Mode B and bulk fences."""
        cleaned = cls._cleanWs(model.Turn.stripStamps(raw_response))
        if not cleaned.strip():
            return "", []
        lines = cleaned.split("\n")
        kept: List[str] = []
        receipts: List[Dict[str, Any]] = []
        idx, total = 0, len(lines)
        while idx < total:
            stripped = lines[idx].rstrip()
            m_fence = ProseStubber.FENCE_OPEN_RE.match(stripped)
            if m_fence:
                open_line, open_ticks, lang_raw = lines[idx], len(m_fence.group(1)), (m_fence.group(2) or "").strip()
                body_buf, close_line = [], None
                idx += 1
                while idx < total:
                    cand = lines[idx].rstrip()
                    lead = cand.lstrip(" ")
                    if len(cand) - len(lead) <= 3 and len(lead) >= open_ticks and set(lead) == {"\x60"}:
                        close_line, idx = lines[idx], idx + 1
                        break
                    body_buf.append(lines[idx])
                    idx += 1
                saw_mb, mb_out = cls._debloatModeBBody(projects_root, body_buf, receipts)
                if saw_mb:
                    kept.extend(mb_out)
                else:
                    stub = cls._maybeStubLegacyFence(projects_root, lang_raw, body_buf, kept, receipts)
                    raw_blk = [open_line, *body_buf] + ([close_line] if close_line else [])
                    kept.append(stub if stub is not None else "\n".join(raw_blk))
                continue
            m_top = ProseStubber.MODE_B_OPEN_RE.match(stripped)
            if m_top:
                tag, top_buf, idx = m_top.group(1).upper(), [lines[idx]], idx + 1
                while idx < total:
                    top_buf.append(lines[idx])
                    idx += 1
                    if cls._isCloseTag(top_buf[-1].rstrip(), tag):
                        break
                kept.extend(cls._debloatModeBBody(projects_root, top_buf, receipts)[1])
                continue
            kept.append(lines[idx])
            idx += 1
        return "\n".join(kept).strip(), receipts

    @classmethod
    def renderTranscript(
        cls, chat: Any, projects_root: Path
    ) -> Tuple[str, Dict[str, Any]]:
        """Render lossless 6-tick-isolated transcript.md and metadata dict."""
        arch_info = catalog.ArchetypeClassifier.classifyChat(chat)
        start_ymd, end_ymd = chat.dateSpanYmd()
        span_lbl = start_ymd if (start_ymd and start_ymd == end_ymd) else f"{start_ymd or 'unknown'} to {end_ymd or 'unknown'}"
        all_receipts: List[Dict[str, Any]] = []
        turn_blocks: List[str] = []
        raw_bytes = 0
        for pos, turn in enumerate(chat.turns, start=1):
            t_idx = turn.turn_index if turn.turn_index is not None else pos
            raw_bytes += len(turn.prompt.markdown.encode("utf-8")) + len(turn.response.markdown.encode("utf-8"))
            raw_bytes += len((turn.thinking_markdown or "").encode("utf-8"))
            gear_lbl = f" | Gear: {turn.prompt.prompt_gear}" if turn.prompt.prompt_gear else ""
            t_lines = [f"## Turn #{t_idx} \u2014 {turn.timestamp_iso or turn.date_ymd or 'undated'}{gear_lbl}", ""]
            att_line = cls._dedupTurnFilesLine(turn)
            if att_line:
                t_lines.extend([att_line, ""])
            p_body = cls.debloatPromptMd(turn.prompt.markdown)
            r_body, turn_recs = cls.debloatResponseMd(turn.response.markdown, projects_root)
            all_receipts.extend(turn_recs)
            t_lines.extend([
                "### User Prompt (Wade Holst)", "", cls._wrapRoleMd(p_body) if p_body else "*(empty prompt)*", "",
                "### Assistant Response", "", cls._wrapRoleMd(r_body) if r_body else "*(empty response)*",
            ])
            turn_blocks.append("\n".join(t_lines))
        statuses = (cls.STATUS_MATCHES_LIVE_DISK, cls.STATUS_MODIFIED_SINCE_CHAT, cls.STATUS_NOT_ON_DISK)
        counts = {st: sum(1 for r in all_receipts if r["status"] == st) for st in statuses}
        srcs = ", ".join(chat.summaryStats().get("capture_sources") or [chat.capture_source])
        header = [
            f"# Lossless De-Bloated Gemini Chat Transcript \u2014 @chat:{chat.chat_id}", "",
            f"- **Chat Title:** {cls._cleanWs(chat.title()).replace('\x60', '')}",
            f"- **Chat ID:** {chat.chat_id} | **Archetype:** {arch_info['archetype']} | **Account:** {chat.account or 'default'}",
            f"- **Date Span:** {span_lbl} | **Turns:** {len(chat.turns)} | **Capture Sources:** {srcs}",
            f"- **Live Disk File Receipts:** {counts[cls.STATUS_MATCHES_LIVE_DISK]} MATCHES_LIVE_DISK | "
            f"{counts[cls.STATUS_MODIFIED_SINCE_CHAT]} MODIFIED_SINCE_CHAT | {counts[cls.STATUS_NOT_ON_DISK]} NOT_ON_DISK",
        ]
        doc = "\n".join(header) + "\n\n---\n\n" + ("\n\n---\n\n".join(turn_blocks) if turn_blocks else "*(no turns)*") + "\n"
        return doc, {
            "chat_id": chat.chat_id, "archetype": arch_info["archetype"], "turn_count": len(chat.turns),
            "raw_bytes": raw_bytes, "output_bytes": len(doc.encode("utf-8")), "receipt_counts": counts, "receipts": all_receipts,
        }

    @classmethod
    def exportChat(
        cls, chat: Any, paths: Any, output_path: Optional[Path] = None
    ) -> Dict[str, Any]:
        """Render and atomically write qs/data/analysis/{chat_id}/transcript.md."""
        target = (
            Path(output_path).expanduser().resolve()
            if output_path
            else (paths.chat_analysis_dir(chat.chat_id) / "transcript.md")
        )
        doc, meta = cls.renderTranscript(chat, paths.projects_root)
        workspace.AtomicFileWriter.write_text_atomic(target, doc)
        return {
            **meta,
            "output_path": target,
            "output_rel_path": paths.format_lexical_rel(target),
        }

    @staticmethod
    def _loadCatalogChats(
        paths: Any,
        accounts: Sequence[str],
        dedup: bool,
        wanted_ids: Optional[Sequence[str]] = None,
        raw_headers: Optional[Sequence[Mapping[str, Any]]] = None,
    ) -> List[Any]:
        """Hydrate chats across accounts, pre-filtering raw_headers first."""
        hdrs = (
            list(raw_headers)
            if raw_headers is not None
            else catalog.HeaderCache.loadHeaders(paths, accounts, dedup_cross_account=False)
        )
        if wanted_ids is not None:
            w_set = {str(cid).lower() for cid in wanted_ids if cid}
            hdrs = [h for h in hdrs if str(h.get("chat_id") or "").lower() in w_set]
        if not dedup:
            loaded = [
                catalog.HeaderCache.hydrateChat(paths, str(h["account"]), str(h["chat_id"]))
                for h in hdrs
            ]
            return [c for c in loaded if c is not None]
        _, grouped = catalog.ChatSelector.groupHeaders(hdrs)
        order = (
            [str(cid).lower() for cid in wanted_ids if str(cid).lower() in grouped]
            if wanted_ids is not None
            else list(grouped.keys())
        )
        merged_chats: List[Any] = []
        for cid in order:
            grp = grouped[cid]
            lead = catalog.HeaderCache.hydrateChat(paths, str(grp[0]["account"]), cid)
            if lead is None:
                continue
            comb = model.Chat.fromDict(lead.toDict())
            comb.account = str(grp[0]["account"])
            for other_hdr in grp[1 : ]:
                other = catalog.HeaderCache.hydrateChat(paths, str(other_hdr["account"]), cid)
                if other is not None:
                    comb.mergeChat(other)
            merged_chats.append(comb)
        return merged_chats

    @classmethod
    def exportCatalog(
        cls, paths: Any, account: Optional[str] = None, chat_ids: Optional[Sequence[str]] = None,
        start_ymd: Optional[str] = None, end_ymd: Optional[str] = None,
        include_workers: bool = False, include_duds: bool = False, show_progress: bool = False,
    ) -> Dict[str, Any]:
        """Export transcript.md across archived chats matching filters."""
        accounts = catalog.ChatCatalog.discoverAccounts(paths, account=account)
        raw_headers = catalog.HeaderCache.loadHeaders(paths, accounts, dedup_cross_account=False)
        raw_tokens = catalog.ChatSelector.parseSelectors(chat_ids)
        wanted_list = (
            catalog.ChatSelector.resolveIds(
                paths, raw_tokens, account=account, headers=raw_headers, strict=True
            )
            if raw_tokens else None
        )
        chats = cls._loadCatalogChats(
            paths, accounts, dedup=(account is None), wanted_ids=wanted_list, raw_headers=raw_headers
        )
        norm_start, norm_end = DigestBundler.normYmdBound(start_ymd), DigestBundler.normYmdBound(end_ymd)
        exported: List[Dict[str, Any]] = []
        skipped: Dict[str, int] = {}
        arch_cls = catalog.ArchetypeClassifier
        for r_idx, chat in enumerate(chats, start=1):
            c_start, c_end = chat.dateSpanYmd()
            if (norm_start and c_end and c_end != "0000-00-00" and c_end < norm_start) or (
                norm_end and c_start and c_start != "0000-00-00" and c_start > norm_end
            ):
                continue
            arch = arch_cls.classifyArchetype(chat)
            if not wanted_list and (
                (arch == arch_cls.ARCHETYPE_WORKER and not include_workers)
                or (arch == arch_cls.ARCHETYPE_DUD and not include_duds)
            ):
                skipped[arch] = skipped.get(arch, 0) + 1
                continue
            item_res = cls.exportChat(chat, paths)
            exported.append(item_res)
            if show_progress:
                sys.stderr.write(
                    f"\r  [transcript {len(exported)} | scan {r_idx}/{len(chats)}] "
                    f"{chat.chat_id} ({item_res['output_bytes'] / 1024.0 :.1f} KB)   "
                )
                sys.stderr.flush()
        if show_progress and exported:
            sys.stderr.write("\n")
            sys.stderr.flush()
        return {
            "exported_count": len(exported), "skipped_by_archetype": skipped,
            "output_rel_paths": [it["output_rel_path"] for it in exported], "items": exported,
        }

    # Legacy snake_case 1-line compatibility aliases.
    compute_normalized_sha256 = normSha256
    resolve_safe_workspace_path = resolveSafePath
    verify_file_block_against_disk = verifyFileBlock
    verify_patch_block_against_disk = verifyPatchBlock
    format_disk_receipt_line = formatReceiptLine
    debloat_prompt_markdown = debloatPromptMd
    debloat_response_markdown = debloatResponseMd
    render_chat_transcript = renderTranscript
    export_chat = exportChat
    export_catalog = exportCatalog
    debloat_chat_to_file = exportChat
    debloat_catalog = exportCatalog
    _clean_ws = _cleanWs
    _wrap_turn_role_markdown = _wrapRoleMd
    _format_deduped_turn_files_line = _dedupTurnFilesLine
    _make_receipt = _makeReceipt
    _maybe_stub_legacy_fence = _maybeStubLegacyFence
    _debloat_mode_b_body = _debloatModeBBody
