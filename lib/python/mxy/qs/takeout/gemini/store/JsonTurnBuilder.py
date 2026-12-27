"""Structured MyActivity.json Turn and Event builder for Takeout Gemini Apps."""

import datetime
import hashlib
import html
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from mxy.qs import takeout  # ActivityCell, Attachment, HtmlConverter
from mxy.qs.takeout.gemini import model  # Prompt, Response, Turn

_LT = "\x3c"
_GT = "\x3e"


class JsonTurnBuilder:
    """Converts structured ActivityCell JSON records into Turn and event rows."""

    CHAT_URL_RE = re.compile(
        r"(?:https?://gemini\.google\.com)?/(?:u/\d+/)?app/([A-Za-z0-9_-]+)"
    )
    ISO_UTC_HINT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
    PROMPTED_TITLE_RE = re.compile(r"^Prompted(?:[\xa0 ]|$)")
    PROMPTED_STRIP_RE = re.compile(r"^Prompted(?:\xa0| )?")
    CANVAS_TITLE_RE = re.compile(
        r"^Created Gemini Canvas titled(?:\xa0| )?", re.IGNORECASE
    )
    SUBTITLE_DASH_RE = re.compile(r"^-\s*(?:\xa0|\s)*")
    ATTACHED_HEADER_RE = re.compile(
        r"^\s*Attached\s+(\d+)\s+files?\.\s*$", re.IGNORECASE
    )
    GENERATED_NOTICE_RE = re.compile(
        r"^\s*(\d+)\s+generated\s+(?:image|video|audio|file)s?\.\s*$",
        re.IGNORECASE,
    )
    IMG_TAG_SRC_RE = re.compile(
        _LT + r'img\b[^\x3e]*?\bsrc="([^"]*)"[^\x3e]*' + _GT, re.IGNORECASE
    )
    LEAKED_THOUGHT_P_RE = re.compile(
        _LT
        + r"p\b[^\x3e]*"
        + _GT
        + r"\s*###thought(?:\r?\n|\s|:)*(.*?)"
        + _LT
        + r"/p"
        + _GT,
        re.IGNORECASE | re.DOTALL,
    )
    TAG_STRIP_RE = re.compile(_LT + r"[^\x3e]+" + _GT)

    @classmethod
    def isIsoTs(cls, raw_ts: str) -> bool:
        """Return True when raw_ts begins with an ISO-8601 timestamp prefix."""
        return bool(cls.ISO_UTC_HINT_RE.match(str(raw_ts or "").strip()))

    @classmethod
    def parseIsoUtcTs(cls, raw_ts: str) -> Dict[str, Any]:
        """Parse millisecond ISO-8601 UTC timestamps into float epoch dicts."""
        cleaned = str(raw_ts or "").strip()
        if not cleaned:
            return {
                "timestamp_raw": "",
                "timestamp_iso": "",
                "timestamp_utc": "",
                "timestamp_epoch": 0.0,
                "date_ymd": "0000-00-00",
                "tz_token": "UTC",
            }
        iso_norm = (
            cleaned[ : -1] + "+00:00"
            if cleaned.endswith(("Z", "z"))
            else cleaned
        )
        parsed_dt = datetime.datetime.fromisoformat(iso_norm)
        if parsed_dt.tzinfo is None:
            parsed_dt = parsed_dt.replace(tzinfo=datetime.timezone.utc)
        utc_dt = parsed_dt.astimezone(datetime.timezone.utc)
        if utc_dt.microsecond:
            ms = utc_dt.microsecond // 1000
            utc_str = utc_dt.strftime("%Y-%m-%dT%H:%M:%S") + f".{ms :03d}Z"
            iso_str = parsed_dt.isoformat(timespec="milliseconds")
        else:
            utc_str = utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            iso_str = parsed_dt.isoformat(timespec="seconds")
        return {
            "timestamp_raw": cleaned,
            "timestamp_iso": iso_str,
            "timestamp_utc": utc_str,
            "timestamp_epoch": float(utc_dt.timestamp()),
            "date_ymd": parsed_dt.strftime("%Y-%m-%d"),
            "tz_token": "UTC",
        }

    @classmethod
    def extractChatUrl(
        cls, details_urls: Sequence[str]
    ) -> Tuple[Optional[str], str]:
        """Extract normalized (chat_id, canonical_url) from details URLs."""
        fallback_url = ""
        for raw_url in details_urls:
            cand = str(raw_url or "").strip()
            if not cand:
                continue
            if cand.startswith("/"):
                cand = f"https://gemini.google.com{cand}"
            if not fallback_url:
                fallback_url = cand
            m = cls.CHAT_URL_RE.search(cand)
            if m:
                return m.group(1).lower(), cand
        return None, fallback_url

    @classmethod
    def extractPromptSubs(cls, cell: Any) -> Dict[str, Any]:
        """Extract unescaped prompt text, subtitle attachments, and counts."""
        prompt_md = cls.PROMPTED_STRIP_RE.sub("", cell.json_title, count=1)
        prompt_md = prompt_md.replace("\r\n", "\n")

        subtitle_atts: List[Tuple[str, str]] = []
        seen_urls: Set[str] = set()
        declared_att_count: Optional[int] = None
        generated_count = 0

        for sub in cell.json_subtitles:
            raw_name = str(sub.get("name") or "")
            raw_url = str(sub.get("url") or "").strip()
            m_gen = cls.GENERATED_NOTICE_RE.match(raw_name)
            if m_gen and not raw_url:
                generated_count += int(m_gen.group(1))
                continue
            m_hdr = cls.ATTACHED_HEADER_RE.match(raw_name)
            if m_hdr and not raw_url:
                declared_att_count = int(m_hdr.group(1))
                continue
            has_dash = bool(cls.SUBTITLE_DASH_RE.match(raw_name))
            disp_name = cls.SUBTITLE_DASH_RE.sub("", raw_name, count=1).strip()
            if raw_url or has_dash:
                href = raw_url or disp_name
                if href:
                    subtitle_atts.append((href, disp_name))
                    seen_urls.add(href)

        extra_attached: List[str] = [
            f for f in cell.json_attached_files if f and f not in seen_urls
        ]
        return {
            "prompt_markdown": prompt_md,
            "subtitle_attachments": subtitle_atts,
            "extra_attached_files": extra_attached,
            "declared_attachment_count": declared_att_count,
            "declared_generated_media_count": generated_count,
        }

    @classmethod
    def convertSafeHtml(
        cls, safe_html_items: Sequence[str]
    ) -> Tuple[str, Optional[str], List[str]]:
        """Convert safeHtmlItem fragments into response, thoughts, and srcs."""
        if not safe_html_items:
            return "", None, []
        joined_html = "\n".join(str(frag) for frag in safe_html_items if frag)
        inline_srcs: List[str] = []
        for src in cls.IMG_TAG_SRC_RE.findall(joined_html):
            if src and src not in inline_srcs:
                inline_srcs.append(src)

        thought_chunks: List[str] = []

        def _captureThought(match: re.Match[str]) -> str:
            inner = match.group(1)
            with_newlines = re.sub(
                _LT + r"br\s*/?" + _GT, "\n", inner, flags=re.IGNORECASE
            )
            cleaned = html.unescape(cls.TAG_STRIP_RE.sub("", with_newlines))
            cleaned = cleaned.replace("\r\n", "\n").strip()
            if cleaned:
                thought_chunks.append(cleaned)
            return ""

        visible_html = cls.LEAKED_THOUGHT_P_RE.sub(
            _captureThought, joined_html
        )
        response_md = (
            takeout.HtmlConverter.htmlToMd(visible_html)
            if visible_html.strip()
            else ""
        )
        thinking_md = "\n\n".join(thought_chunks) if thought_chunks else None
        return response_md, thinking_md, inline_srcs

    @classmethod
    def parseEventJsonCell(
        cls, cell: Any, snapshot_id: str = ""
    ) -> Dict[str, Any]:
        """Parse non-Prompted MyActivity.json items into gemini_event dicts."""
        ts_meta = cls.parseIsoUtcTs(cell.json_time)
        _, canonical_url = cls.extractChatUrl(cell.details_urls)
        resp_md, _, _ = cls.convertSafeHtml(cell.json_safe_html_items)

        raw_title = cell.json_title.replace("\r\n", "\n").strip()
        event_type = "other_activity"
        title = ""
        content_md = resp_md
        action_verb = ""

        if cls.CANVAS_TITLE_RE.match(raw_title):
            event_type = "canvas_created"
            action_verb = "Created Gemini Canvas titled"
            rem = cls.CANVAS_TITLE_RE.sub("", raw_title, count=1)
            lines = rem.split("\n", 1)
            title = lines[0].strip()
            if len(lines) > 1 and lines[1].strip():
                content_md = lines[1].strip()
        else:
            action_verb = " ".join(raw_title.replace("\xa0", " ").split())
            low = action_verb.lower()
            if low.startswith("cleared previous feedback"):
                event_type = "feedback_cleared"
            elif low.startswith("selected preferred draft"):
                event_type = "draft_selected"
            elif low.startswith("gave feedback"):
                event_type = "feedback_given"
            elif low.startswith("used"):
                event_type = "tool_used"

        seed = (
            f"{event_type}|{ts_meta['timestamp_utc']}|{cell.cell_sha256[ : 16]}"
        )
        event_id = hashlib.sha256(seed.encode("utf-8")).hexdigest()[ : 24]
        return {
            "record_kind": "gemini_event",
            "event_id": event_id,
            "event_type": event_type,
            "action_verb": action_verb,
            "title": title,
            "content_markdown": content_md,
            "timestamp_iso": ts_meta["timestamp_iso"],
            "timestamp_utc": ts_meta["timestamp_utc"],
            "timestamp_epoch": ts_meta["timestamp_epoch"],
            "date_ymd": ts_meta["date_ymd"],
            "timestamp_raw": ts_meta["timestamp_raw"],
            "details_url": canonical_url,
            "cell_sha256": cell.cell_sha256,
            "snapshot_ids": [snapshot_id] if snapshot_id else [],
        }

    @classmethod
    def _resolvePromptAtts(
        cls,
        ext_data: Mapping[str, Any],
        inline_srcs: Sequence[str],
        eff_index: Mapping[str, Any],
        claimed: Set[str],
    ) -> Tuple[List[Any], Set[str], List[str], List[str]]:
        """Resolve JSON subtitle and fallback attachedFiles prompt items."""
        sub_atts: List[Tuple[str, str]] = list(ext_data["subtitle_attachments"])
        extra_files: List[str] = list(ext_data["extra_attached_files"])
        gen_count = int(ext_data["declared_generated_media_count"] or 0)
        gen_fallbacks: List[str] = []

        for fname in extra_files:
            if fname in inline_srcs:
                continue
            if not sub_atts and gen_count > len(gen_fallbacks):
                gen_fallbacks.append(fname)
            else:
                parsed_f = takeout.Attachment.parseFilename(fname)
                sub_atts.append((fname, parsed_f["logical_name"]))

        prompt_atts: List[Any] = []
        prompt_resolved: Set[str] = set()
        turn_tokens: List[str] = []
        for href_str, disp_name in sub_atts:
            resolved = (
                takeout.Attachment.resolveHref(
                    href_str, eff_index, claimed_filenames=claimed
                )
                or ""
            )
            if resolved:
                claimed.add(resolved)
                prompt_resolved.add(resolved)
            att = takeout.Attachment(
                href=href_str,
                display_name=disp_name,
                resolved_filename=resolved,
                role="prompt_attachment",
            )
            if att.turn_token and att.turn_token not in turn_tokens:
                turn_tokens.append(att.turn_token)
            prompt_atts.append(att)
        return prompt_atts, prompt_resolved, turn_tokens, gen_fallbacks

    @classmethod
    def _resolveJsonAtts(
        cls,
        ext_data: Mapping[str, Any],
        inline_srcs: Sequence[str],
        eff_index: Mapping[str, Any],
        claimed: Set[str],
    ) -> Tuple[List[Any], List[Any]]:
        """Resolve prompt attachments and generated response media items."""
        prompt_atts, prompt_resolved, turn_tokens, gen_fb = (
            cls._resolvePromptAtts(ext_data, inline_srcs, eff_index, claimed)
        )
        resp_media: List[Any] = []
        resp_resolved: Set[str] = set()

        for raw_src, role_lbl in [
            *((s, "response_media") for s in inline_srcs),
            *((g, "response_generated_media") for g in gen_fb),
        ]:
            resolved_src = (
                takeout.Attachment.resolveHref(
                    raw_src, eff_index, claimed_filenames=claimed
                )
                or ""
            )
            if resolved_src and (
                resolved_src in prompt_resolved or resolved_src in resp_resolved
            ):
                continue
            if resolved_src:
                resp_resolved.add(resolved_src)
                claimed.add(resolved_src)
            m_att = takeout.Attachment(
                href=raw_src,
                display_name="",
                resolved_filename=resolved_src,
                role=role_lbl,
            )
            if m_att.turn_token and m_att.turn_token not in turn_tokens:
                turn_tokens.append(m_att.turn_token)
            resp_media.append(m_att)

        by_tok: Mapping[str, List[str]] = eff_index.get("by_tok", {})
        for tok in list(turn_tokens):
            for sib_name in by_tok.get(tok, ()):
                if (
                    sib_name in prompt_resolved
                    or sib_name in resp_resolved
                    or sib_name in claimed
                ):
                    continue
                resp_resolved.add(sib_name)
                claimed.add(sib_name)
                resp_media.append(
                    takeout.Attachment(
                        href=sib_name,
                        display_name="",
                        resolved_filename=sib_name,
                        role="response_generated_media",
                    )
                )
        return prompt_atts, resp_media

    @classmethod
    def parseJsonCell(
        cls,
        cell: Any,
        dir_index: Optional[Mapping[str, Any]] = None,
        claimed_filenames: Optional[Set[str]] = None,
        snapshot_id: str = "",
    ) -> Tuple[Optional[Any], Optional[Dict[str, Any]]]:
        """Parse one MyActivity.json cell into (Turn, None) or (None, event)."""
        if not cls.PROMPTED_TITLE_RE.match(cell.json_title):
            return None, cls.parseEventJsonCell(cell, snapshot_id=snapshot_id)

        eff_index = (
            dir_index
            if dir_index is not None
            else takeout.Attachment.buildNameIndex(())
        )
        claimed = claimed_filenames if claimed_filenames is not None else set()

        ts_meta = cls.parseIsoUtcTs(cell.json_time)
        chat_id, details_url = cls.extractChatUrl(cell.details_urls)
        ext_data = cls.extractPromptSubs(cell)

        if not chat_id:
            orphan_event = {
                "record_kind": "orphan_prompted_turn",
                "event_id": cell.cell_sha256[ : 24],
                "event_type": "orphan_prompted_no_url",
                "action_verb": "Prompted (missing Details URL)",
                "title": ext_data["prompt_markdown"][ : 80],
                "content_markdown": "",
                "timestamp_iso": ts_meta["timestamp_iso"],
                "timestamp_utc": ts_meta["timestamp_utc"],
                "timestamp_epoch": ts_meta["timestamp_epoch"],
                "date_ymd": ts_meta["date_ymd"],
                "timestamp_raw": ts_meta["timestamp_raw"],
                "details_url": details_url,
                "cell_sha256": cell.cell_sha256,
                "snapshot_ids": [snapshot_id] if snapshot_id else [],
            }
            return None, orphan_event

        resp_md, thinking_md, inline_srcs = cls.convertSafeHtml(
            cell.json_safe_html_items
        )
        prompt_atts, resp_media = cls._resolveJsonAtts(
            ext_data, inline_srcs, eff_index, claimed
        )
        decl_atts = ext_data["declared_attachment_count"]
        prompt_obj = model.Prompt(
            markdown=ext_data["prompt_markdown"],
            attachments=prompt_atts,
            declared_attachment_count=(
                decl_atts if decl_atts is not None else len(prompt_atts)
            ),
            declared_generated_media_count=ext_data[
                "declared_generated_media_count"
            ],
        )
        response_obj = model.Response(
            markdown=resp_md,
            media_attachments=resp_media,
        )
        turn = model.Turn(
            chat_id=chat_id,
            timestamp_iso=ts_meta["timestamp_iso"],
            timestamp_utc=ts_meta["timestamp_utc"],
            timestamp_epoch=ts_meta["timestamp_epoch"],
            date_ymd=ts_meta["date_ymd"],
            prompt=prompt_obj,
            response=response_obj,
            timestamp_raw=ts_meta["timestamp_raw"],
            details_url=details_url,
            cell_sha256=cell.cell_sha256,
            snapshot_ids=[snapshot_id] if snapshot_id else [],
            thinking_markdown=thinking_md,
        )
        return turn, None

    # Legacy snake_case compatibility aliases.
    is_iso_timestamp = isIsoTs
    parse_iso_utc_timestamp = parseIsoUtcTs
    extract_chat_and_url = extractChatUrl
    extract_prompt_and_subtitles = extractPromptSubs
    convert_safe_html_items = convertSafeHtml
    parse_non_prompted_json_cell = parseEventJsonCell
    parse_json_cell = parseJsonCell
    _resolve_json_attachments = _resolveJsonAtts
