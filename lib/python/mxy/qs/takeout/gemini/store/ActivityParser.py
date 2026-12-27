"""Parser for Google Takeout My Activity/Gemini Apps HTML and JSON snapshots."""

import datetime
import hashlib
import html
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set, Tuple

from .GeminiStream import GeminiStream
from .JsonTurnBuilder import JsonTurnBuilder
from mxy.qs import takeout  # ActivityCell, Attachment, HtmlConverter, HtmlReader
from mxy.qs.takeout.gemini import model  # Chat, Prompt, Response, Turn

_LT = "\x3c"
_GT = "\x3e"


class ActivityParser:
    """Splits Gemini Apps MyActivity cells into Chats, Turns, and Events."""

    CORE_ACTIVITY_FILENAMES = GeminiStream.CORE_ACTIVITY_FILENAMES
    TRANSIENT_TMP_PREFIXES = GeminiStream.TRANSIENT_TMP_PREFIXES

    CHAT_URL_RE = re.compile(
        r"(?:https?://gemini\.google\.com)?/(?:u/\d+/)?app/([A-Za-z0-9_-]+)"
    )
    BR_SPLIT_RE = re.compile(_LT + r"br\s*/?" + _GT, re.IGNORECASE)
    TRAILING_BR_RE = re.compile(
        r"(?:\s*" + _LT + r"br\s*/?" + _GT + r"\s*)+$", re.IGNORECASE
    )
    TS_LINE_RE = re.compile(
        _LT
        + r"br\s*/?"
        + _GT
        + r"\s*(?P<ts>[A-Z][a-z]{2}\s+\d{1,2},\s+\d{4},\s+\d{1,2}:\d{2}:\d{2}"
        r"(?:[\s\u202f\xa0]+[APap][Mm])?[\s\u202f\xa0]+[A-Za-z0-9:+-]{2,12})\s*"
        + _LT
        + r"br\s*/?"
        + _GT
    )
    PROMPTED_PREFIX_RE = re.compile(r"^Prompted(?:\xa0|&nbsp;| )?")
    CANVAS_PREFIX_RE = re.compile(
        r"^Created Gemini Canvas titled(?:\xa0|&nbsp;| )?", re.IGNORECASE
    )
    ATTACHED_HEADER_RE = re.compile(
        r"^\s*Attached\s+(\d+)\s+files?\.\s*$", re.IGNORECASE
    )
    GENERATED_NOTICE_RE = re.compile(
        r"^\s*(\d+)\s+generated\s+(?:image|video|audio|file)s?\.\s*$",
        re.IGNORECASE,
    )
    ATT_ANCHOR_LINE_RE = re.compile(
        r"^\s*-\s*(?:\xa0|&nbsp;|\s)*"
        + _LT
        + r'a\b[^\x3e]*?\bhref="([^"]*)"[^\x3e]*'
        + _GT
        + r"(.*?)"
        + _LT
        + r"/a"
        + _GT
        + r"\s*$",
        re.IGNORECASE | re.DOTALL,
    )
    IMG_TAG_SRC_RE = re.compile(
        _LT + r'img\b[^\x3e]*?\bsrc="([^"]*)"[^\x3e]*' + _GT, re.IGNORECASE
    )
    HTML_BLOCK_HINT_RE = re.compile(
        _LT + r"(?:p|h[1-6]|ul|ol|pre|table|blockquote|div)\b", re.IGNORECASE
    )
    OFFSET_TZ_RE = re.compile(
        r"^(?:UTC|GMT)?([+-])(\d{1,2})(?::?(\d{2}))?$", re.IGNORECASE
    )
    TZ_FIXED_MINUTES: Dict[str, int] = {
        "UTC": 0, "GMT": 0, "Z": 0, "NST": -210, "NDT": -150,
        "AST": -240, "ADT": -180, "ART": -180, "UYT": -180, "BRT": -180,
        "EDT": -240, "EST": -300, "CDT": -300, "CST": -360, "MDT": -360,
        "MST": -420, "PDT": -420, "PST": -480, "AKDT": -480, "AKST": -540,
        "HST": -600, "BST": 60, "CET": 60, "CEST": 120, "EET": 120,
        "EEST": 180, "IST": 330, "ICT": 420, "WIB": 420, "SGT": 480,
        "HKT": 480, "JST": 540, "KST": 540, "AEST": 600, "AEDT": 660,
        "NZST": 720, "NZDT": 780,
    }

    @classmethod
    def resolveTzinfo(cls, tz_token: str) -> datetime.timezone:
        """Resolve a Takeout timezone abbreviation or UTC/GMT offset."""
        clean = str(tz_token or "").strip().upper()
        if clean in cls.TZ_FIXED_MINUTES:
            mins = cls.TZ_FIXED_MINUTES[clean]
            return datetime.timezone(datetime.timedelta(minutes=mins), name=clean)
        m_off = cls.OFFSET_TZ_RE.match(clean)
        if m_off:
            sign = -1 if m_off.group(1) == "-" else 1
            hrs = int(m_off.group(2))
            mins = int(m_off.group(3) or "0")
            return datetime.timezone(
                datetime.timedelta(minutes=sign * (hrs * 60 + mins)), name=clean
            )
        return datetime.timezone.utc

    @classmethod
    def parseTimestamp(cls, raw_ts: str) -> Dict[str, Any]:
        """Parse localized HTML or ISO-8601 UTC timestamps into epoch fields."""
        if JsonTurnBuilder.is_iso_timestamp(raw_ts):
            return JsonTurnBuilder.parse_iso_utc_timestamp(raw_ts)
        normalized_ws = " ".join(
            str(raw_ts or "").replace("\u202f", " ").replace("\xa0", " ").split()
        )
        parts = normalized_ws.rsplit(" ", 1)
        if len(parts) != 2:
            raise ValueError(f"Missing timezone token in Takeout timestamp: {raw_ts!r}")
        dt_part, tz_tok = parts[0].strip(), parts[1].strip()
        tz_info = cls.resolveTzinfo(tz_tok)
        naive_dt: Optional[datetime.datetime] = None
        for fmt in ("%b %d, %Y, %I:%M:%S %p", "%b %d, %Y, %H:%M:%S"):
            try:
                naive_dt = datetime.datetime.strptime(dt_part, fmt)
                break
            except ValueError:
                continue
        if naive_dt is None:
            raise ValueError(f"Unrecognized Takeout timestamp format: {raw_ts!r}")
        local_dt = naive_dt.replace(tzinfo=tz_info)
        utc_dt = local_dt.astimezone(datetime.timezone.utc)
        return {
            "timestamp_raw": str(raw_ts).strip(),
            "timestamp_iso": local_dt.isoformat(timespec="seconds"),
            "timestamp_utc": utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "timestamp_epoch": float(utc_dt.timestamp()),
            "date_ymd": local_dt.strftime("%Y-%m-%d"),
            "tz_token": tz_tok,
        }

    @classmethod
    def extractChatId(cls, details_url: Optional[str]) -> Optional[str]:
        """Extract lowercase chat_id from a Gemini web conversation URL."""
        if not details_url:
            return None
        m = cls.CHAT_URL_RE.search(str(details_url))
        return m.group(1).lower() if m else None

    @classmethod
    def splitPromptedHtml(cls, body_html: str) -> Dict[str, Any]:
        """Split a Prompted HTML cell into prompt, attachments, ts, and body."""
        m_ts = cls.TS_LINE_RE.search(body_html)
        if not m_ts:
            raise ValueError("Prompted cell is missing a Takeout timestamp delimiter.")
        pre_ts = body_html[ : m_ts.start()]
        raw_ts = m_ts.group("ts")
        post_ts = cls.TRAILING_BR_RE.sub("", body_html[m_ts.end() : ])
        segments = cls.BR_SPLIT_RE.split(cls.PROMPTED_PREFIX_RE.sub("", pre_ts, count=1))
        rev_att_pairs: List[Tuple[str, str]] = []
        declared_att_count: Optional[int] = None
        generated_media_count = 0
        strip_tags_re = re.compile(_LT + r"[^\x3e]+" + _GT)
        while segments:
            tail = segments[-1]
            m_att = cls.ATT_ANCHOR_LINE_RE.match(tail)
            if m_att:
                href_raw = html.unescape(m_att.group(1)).strip()
                disp_raw = html.unescape(strip_tags_re.sub("", m_att.group(2))).strip()
                rev_att_pairs.append((href_raw, disp_raw))
                segments.pop()
                continue
            m_hdr = cls.ATTACHED_HEADER_RE.match(tail)
            if m_hdr:
                declared_att_count = int(m_hdr.group(1))
                segments.pop()
                continue
            m_gen = cls.GENERATED_NOTICE_RE.match(tail)
            if m_gen:
                generated_media_count += int(m_gen.group(1))
                segments.pop()
                continue
            break
        raw_att_pairs = list(reversed(rev_att_pairs))
        prompt_md = html.unescape("\n".join(segments)).replace("\r\n", "\n")
        return {
            "prompt_markdown": prompt_md,
            "raw_attachments": raw_att_pairs,
            "declared_attachment_count": (
                declared_att_count if declared_att_count is not None else len(raw_att_pairs)
            ),
            "declared_generated_media_count": generated_media_count,
            "timestamp_raw": raw_ts,
            "response_html": post_ts,
        }

    @classmethod
    def _classifyEventHtml(cls, pre_ts: str, post_ts: str) -> Tuple[str, str, str, str]:
        """Classify non-Prompted HTML cell header into (type, verb, title, md)."""
        conv = takeout.HtmlConverter
        if cls.CANVAS_PREFIX_RE.match(pre_ts):
            rem = cls.CANVAS_PREFIX_RE.sub("", pre_ts, count=1)
            segs = cls.BR_SPLIT_RE.split(rem, maxsplit=1)
            title = html.unescape(segs[0]).strip()
            raw_canvas = segs[1] if len(segs) > 1 and segs[1].strip() else post_ts
            content_md = (
                conv.html_to_markdown(raw_canvas)
                if cls.HTML_BLOCK_HINT_RE.search(raw_canvas)
                else html.unescape(raw_canvas).replace("\r\n", "\n").strip()
            )
            return "canvas_created", "Created Gemini Canvas titled", title, content_md

        clean_pre = html.unescape(
            cls.BR_SPLIT_RE.sub(" ", pre_ts).replace("\xa0", " ")
        ).strip()
        verb = " ".join(clean_pre.split())
        low = verb.lower()
        ev_type = "other_activity"
        for prefix, mapped in (
            ("cleared previous feedback", "feedback_cleared"),
            ("selected preferred draft", "draft_selected"),
            ("gave feedback", "feedback_given"),
            ("used", "tool_used"),
        ):
            if low.startswith(prefix):
                ev_type = mapped
                break
        md = conv.html_to_markdown(post_ts) if post_ts.strip() else ""
        return ev_type, verb, "", md

    @classmethod
    def parseEventCell(cls, cell: Any, snapshot_id: str = "") -> Dict[str, Any]:
        """Parse Canvas creation, feedback, draft selection, and tool cells."""
        if cell.source_format == takeout.ActivityCell.FORMAT_JSON:
            return JsonTurnBuilder.parse_non_prompted_json_cell(
                cell, snapshot_id=snapshot_id
            )
        body = cell.body_html
        m_ts = cls.TS_LINE_RE.search(body)
        if m_ts:
            pre_ts = body[ : m_ts.start()]
            ts_meta = cls.parseTimestamp(m_ts.group("ts"))
            post_ts = cls.TRAILING_BR_RE.sub("", body[m_ts.end() : ])
        else:
            pre_ts, post_ts = body, ""
            ts_meta = {
                "timestamp_raw": "", "timestamp_iso": "", "timestamp_utc": "",
                "timestamp_epoch": 0.0, "date_ymd": "0000-00-00",
            }
        ev_type, verb, title, content_md = cls._classifyEventHtml(pre_ts, post_ts)
        seed = f"{ev_type}|{ts_meta['timestamp_utc']}|{cell.cell_sha256[ : 16]}"
        event_id = hashlib.sha256(seed.encode("utf-8")).hexdigest()[ : 24]
        return {
            "record_kind": "gemini_event",
            "event_id": event_id,
            "event_type": ev_type,
            "action_verb": verb,
            "title": title,
            "content_markdown": content_md,
            "timestamp_iso": ts_meta["timestamp_iso"],
            "timestamp_utc": ts_meta["timestamp_utc"],
            "timestamp_epoch": ts_meta["timestamp_epoch"],
            "date_ymd": ts_meta["date_ymd"],
            "timestamp_raw": ts_meta["timestamp_raw"],
            "details_url": cell.primary_details_url() or "",
            "cell_sha256": cell.cell_sha256,
            "snapshot_ids": [snapshot_id] if snapshot_id else [],
        }

    @staticmethod
    def _collectPromptAtts(
        raw_pairs: Iterable[Tuple[str, str]],
        eff_index: Mapping[str, Any],
        claimed: Set[str],
    ) -> Tuple[List[Any], Set[str], List[str]]:
        """Resolve prompt attachments against dir_index and track tokens."""
        att_cls = takeout.Attachment
        prompt_atts: List[Any] = []
        prompt_resolved: Set[str] = set()
        turn_tokens: List[str] = []
        for href_str, disp_name in raw_pairs:
            resolved = (
                att_cls.resolve_href_in_index(
                    href_str, eff_index, claimed_filenames=claimed
                )
                or ""
            )
            if resolved:
                claimed.add(resolved)
                prompt_resolved.add(resolved)
            att = att_cls(
                href=href_str,
                display_name=disp_name,
                resolved_filename=resolved,
                role="prompt_attachment",
            )
            if att.turn_token and att.turn_token not in turn_tokens:
                turn_tokens.append(att.turn_token)
            prompt_atts.append(att)
        return prompt_atts, prompt_resolved, turn_tokens

    @classmethod
    def _collectRespMedia(
        cls,
        cell: Any,
        response_html: str,
        eff_index: Mapping[str, Any],
        claimed: Set[str],
        prompt_resolved: Set[str],
        turn_tokens: List[str],
    ) -> List[Any]:
        """Resolve right-column, inline, and token-sibling response media."""
        att_cls = takeout.Attachment
        resp_media: List[Any] = []
        resp_resolved: Set[str] = set()
        cand_srcs = list(cell.valid_right_image_srcs())
        for inline_src in cls.IMG_TAG_SRC_RE.findall(response_html):
            if inline_src not in cand_srcs:
                cand_srcs.append(inline_src)
        for raw_src in cand_srcs:
            resolved = (
                att_cls.resolve_href_in_index(
                    raw_src, eff_index, claimed_filenames=claimed
                )
                or ""
            )
            if resolved and (resolved in prompt_resolved or resolved in resp_resolved):
                continue
            if resolved:
                resp_resolved.add(resolved)
                claimed.add(resolved)
            m_att = att_cls(
                href=raw_src,
                display_name="",
                resolved_filename=resolved,
                role="response_media",
            )
            if m_att.turn_token and m_att.turn_token not in turn_tokens:
                turn_tokens.append(m_att.turn_token)
            resp_media.append(m_att)
        by_tok: Mapping[str, List[str]] = eff_index.get("by_tok", {})
        for tok in list(turn_tokens):
            for sib in by_tok.get(tok, ()):
                if sib in prompt_resolved or sib in resp_resolved or sib in claimed:
                    continue
                resp_resolved.add(sib)
                claimed.add(sib)
                resp_media.append(
                    att_cls(
                        href=sib,
                        display_name="",
                        resolved_filename=sib,
                        role="response_generated_media",
                    )
                )
        return resp_media

    @staticmethod
    def _buildOrphanEvent(
        cell: Any,
        prompt_md: str,
        ts_meta: Mapping[str, Any],
        details_url: Optional[str],
        snapshot_id: str,
    ) -> Dict[str, Any]:
        """Build an orphan_prompted_turn event record when chat URL is absent."""
        return {
            "record_kind": "orphan_prompted_turn",
            "event_id": cell.cell_sha256[ : 24],
            "event_type": "orphan_prompted_no_url",
            "action_verb": "Prompted (missing Details URL)",
            "title": prompt_md[ : 80],
            "content_markdown": "",
            "timestamp_iso": ts_meta["timestamp_iso"],
            "timestamp_utc": ts_meta["timestamp_utc"],
            "timestamp_epoch": ts_meta["timestamp_epoch"],
            "date_ymd": ts_meta["date_ymd"],
            "timestamp_raw": ts_meta["timestamp_raw"],
            "details_url": details_url or "",
            "cell_sha256": cell.cell_sha256,
            "snapshot_ids": [snapshot_id] if snapshot_id else [],
        }

    @classmethod
    def parseCell(
        cls,
        cell: Any,
        dir_index: Optional[Mapping[str, Any]] = None,
        claimed_filenames: Optional[Set[str]] = None,
        snapshot_id: str = "",
    ) -> Tuple[Optional[Any], Optional[Dict[str, Any]]]:
        """Parse one ActivityCell into (Turn, None) or (None, event_dict)."""
        if cell.source_format == takeout.ActivityCell.FORMAT_JSON:
            return JsonTurnBuilder.parse_json_cell(
                cell,
                dir_index=dir_index,
                claimed_filenames=claimed_filenames,
                snapshot_id=snapshot_id,
            )
        if not cell.body_html.startswith("Prompted"):
            return None, cls.parseEventCell(cell, snapshot_id=snapshot_id)

        eff_index = (
            dir_index
            if dir_index is not None
            else takeout.Attachment.build_filename_index(())
        )
        claimed = claimed_filenames if claimed_filenames is not None else set()
        details_url = cell.primary_details_url()
        chat_id = cls.extractChatId(details_url)
        split_data = cls.splitPromptedHtml(cell.body_html)
        ts_meta = cls.parseTimestamp(split_data["timestamp_raw"])
        if not chat_id:
            return None, cls._buildOrphanEvent(
                cell, split_data["prompt_markdown"], ts_meta, details_url, snapshot_id
            )

        p_atts, p_res, tokens = cls._collectPromptAtts(
            split_data["raw_attachments"], eff_index, claimed
        )
        r_media = cls._collectRespMedia(
            cell, split_data["response_html"], eff_index, claimed, p_res, tokens
        )
        resp_md = takeout.HtmlConverter.html_to_markdown(split_data["response_html"])
        prompt_obj = model.Prompt(
            markdown=split_data["prompt_markdown"],
            attachments=p_atts,
            declared_attachment_count=split_data["declared_attachment_count"],
            declared_generated_media_count=split_data["declared_generated_media_count"],
        )
        turn = model.Turn(
            chat_id=chat_id,
            timestamp_iso=ts_meta["timestamp_iso"],
            timestamp_utc=ts_meta["timestamp_utc"],
            timestamp_epoch=ts_meta["timestamp_epoch"],
            date_ymd=ts_meta["date_ymd"],
            prompt=prompt_obj,
            response=model.Response(markdown=resp_md, media_attachments=r_media),
            timestamp_raw=ts_meta["timestamp_raw"],
            details_url=details_url or "",
            cell_sha256=cell.cell_sha256,
            snapshot_ids=[snapshot_id] if snapshot_id else [],
        )
        return turn, None

    @classmethod
    def parseCellsToChats(
        cls,
        cells: Iterable[Any],
        account: str = "",
        snapshot_id: str = "",
        dir_index: Optional[Mapping[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Stream ActivityCells into chronological Chat objects and Events."""
        raw_turns: List[Any] = []
        events: List[Dict[str, Any]] = []
        claimed_filenames: Set[str] = set()
        total_cells = orphan_count = 0
        for cell in cells:
            total_cells += 1
            turn, ev = cls.parseCell(
                cell,
                dir_index=dir_index,
                claimed_filenames=claimed_filenames,
                snapshot_id=snapshot_id,
            )
            if turn is not None:
                raw_turns.append(turn)
            elif ev is not None:
                if ev.get("event_type") == "orphan_prompted_no_url":
                    orphan_count += 1
                events.append(ev)

        chats_by_id: Dict[str, Any] = {}
        for turn in reversed(raw_turns):
            chat = chats_by_id.get(turn.chat_id)
            if chat is None:
                chat = model.Chat(
                    chat_id=turn.chat_id,
                    account=account,
                    url=turn.details_url,
                    snapshot_ids=[snapshot_id] if snapshot_id else [],
                )
                chats_by_id[turn.chat_id] = chat
            chat.upsertTurn(turn)

        ordered_chats = sorted(
            chats_by_id.values(),
            key=lambda c: (c.turns[0].timestamp_epoch if c.turns else 0.0, c.chat_id),
        )
        ordered_events = sorted(
            events,
            key=lambda e: (
                float(e.get("timestamp_epoch") or 0.0),
                str(e.get("event_id") or ""),
            ),
        )
        return {
            "chats": ordered_chats,
            "chats_by_id": chats_by_id,
            "events": ordered_events,
            "claimed_filenames": claimed_filenames,
            "total_cells": total_cells,
            "turn_count": sum(len(c.turns) for c in ordered_chats),
            "chat_count": len(ordered_chats),
            "event_count": len(ordered_events),
            "orphan_prompted_count": orphan_count,
        }

    @staticmethod
    def _filterCells(
        cell_iter: Iterable[Any], delta_shas: Optional[Set[str]]
    ) -> Tuple[Iterable[Any], int]:
        """Filter cells to delta_shas when provided and return (cells, skipped)."""
        if delta_shas is None:
            return cell_iter, 0
        kept: List[Any] = []
        skipped = 0
        for cell in cell_iter:
            if cell.cell_sha256 in delta_shas:
                kept.append(cell)
            else:
                skipped += 1
        return kept, skipped

    @classmethod
    def parseSnapshotDir(
        cls,
        activity_dir: str | Path,
        account: str,
        snapshot_id: str,
        cas_store: Optional[Any] = None,
        archive_files: bool = False,
        archive_unlinked_tokens: bool = True,
        compact_html: bool = False,
        remove_original_html: bool = False,
        stream_cas_dir: Optional[str | Path] = None,
        dry_run: bool = False,
        delta_shas: Optional[Set[str]] = None,
    ) -> Dict[str, Any]:
        """Parse a Takeout Gemini Apps folder and archive CAS links."""
        act_path = Path(activity_dir)
        disk_files = GeminiStream.listSnapshotFiles(act_path)
        dir_index = takeout.Attachment.build_filename_index(disk_files)
        raw_iter = takeout.HtmlReader.iter_activity_dir(
            act_path, stream_cas_dir=stream_cas_dir
        )
        cell_iter, skipped_delta = cls._filterCells(raw_iter, delta_shas)
        parsed = cls.parseCellsToChats(
            cell_iter, account=account, snapshot_id=snapshot_id, dir_index=dir_index
        )
        cas_stats = GeminiStream.archiveAttachments(
            act_path, parsed["chats"], disk_files, account, snapshot_id,
            cas_store, archive_files, archive_unlinked_tokens, dry_run,
        )
        compaction: Optional[Dict[str, Any]] = None
        reader = takeout.HtmlReader
        json_f = act_path / reader.JSON_FILENAME
        html_f = act_path / reader.HTML_FILENAME
        src_act = json_f if json_f.is_file() else (html_f if html_f.is_file() else None)
        if compact_html and not dry_run and src_act is not None:
            if stream_cas_dir is None:
                raise ValueError("stream_cas_dir is required when compact_html=True.")
            compaction = reader.compact_activity_to_cell_cas(
                src_act, stream_cas_dir, account=account,
                snapshot_id=snapshot_id, remove_original=remove_original_html,
            )
        return {
            "account": account, "snapshot_id": snapshot_id, "activity_dir": act_path,
            "chats": parsed["chats"], "events": parsed["events"],
            "stats": {
                "total_cells": parsed["total_cells"],
                "skipped_unchanged_cells": skipped_delta,
                "chat_count": parsed["chat_count"],
                "turn_count": parsed["turn_count"],
                "event_count": parsed["event_count"],
                "orphan_prompted_count": parsed["orphan_prompted_count"],
                "cas": cas_stats, "html_compaction": compaction,
            },
        }

    # Legacy snake_case 1-line compatibility aliases.
    resolve_tzinfo = resolveTzinfo
    parse_takeout_timestamp = parseTimestamp
    parse_timestamp = parseTimestamp
    extract_chat_id = extractChatId
    split_prompted_body_html = splitPromptedHtml
    split_prompted_html = splitPromptedHtml
    parse_non_prompted_cell = parseEventCell
    parse_event_cell = parseEventCell
    parse_cell = parseCell
    parse_cells_to_chats = parseCellsToChats
    parse_snapshot_dir = parseSnapshotDir
    _list_candidate_snapshot_files = GeminiStream.listSnapshotFiles
    _archive_snapshot_attachments = GeminiStream.archiveAttachments
    _record_cas_status = GeminiStream._recordCasStatus
