"""Model response representation and structural metadata extractor."""

import hashlib
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from mxy.core import workspace  # GeminiTokenCounter
from mxy import qs  # ProviderSpec
from mxy.qs import takeout  # Attachment


class Response:
    """Represents response Markdown, generated media, and telemetry."""

    FENCE_OPEN_RE = re.compile(r"^ {0,3}(\x60{3,})[^\n\x60]*$")
    FILE_TAG_RE = re.compile(
        r"^\[FILE:([^\s\]\r\n]+)(?:\s+PART=\d+/\d+)?\]\s*$",
        re.MULTILINE,
    )
    CHANNEL_TAG_RE = re.compile(
        r"^\[(FILE(?=:)|JSON|TODO|REM|ADD|PROBE|ATTACH|SPRINT_UPDATE|SPRINT)"
        r"(?:[:\s][^\]]*)?\]\s*$",
        re.MULTILINE,
    )
    TELEMETRY_LINE_RE = re.compile(
        r"^\s*(?:\*+\s*)?(?:\U0001f4ca\ufe0f?\s*)?Context Telemetry:(?:\*+)?\s*(.+)$",
        re.IGNORECASE | re.MULTILINE,
    )
    CTX_TOKENS_RE = re.compile(
        r"~?\s*([\d,]+)\s*/\s*([\d,]+)\s*tok", re.IGNORECASE
    )
    TURN_NUM_RE = re.compile(r"\bTurn:\s*#?(\d+)\b", re.IGNORECASE)
    MODEL_RE = re.compile(r"\bModel:\s*([^|\n\r]+)", re.IGNORECASE)
    PROMPT_GEAR_RE = re.compile(
        r"\bPrompt Gear:\s*\[?([A-Za-z]+)\]?", re.IGNORECASE
    )
    RUNTIME_EFFORT_RE = re.compile(
        r"\bRuntime Effort:\s*([^|\n]+)", re.IGNORECASE
    )
    BAND_RE = re.compile(r"\b(GREEN|YELLOW|RED)\b", re.IGNORECASE)
    TELEMETRY_TAIL_CHARS = 2048

    def __init__(
        self,
        markdown: str,
        media_attachments: Optional[Sequence[Any]] = None,
        code_block_count: Optional[int] = None,
        capture_channels: Optional[Sequence[str]] = None,
        emitted_files: Optional[Sequence[str]] = None,
        telemetry: Optional[Mapping[str, Any]] = None,
        sha256: str = "",
        token_count: Optional[int] = None,
        token_count_source: Optional[str] = None,
        token_counter: Optional[Any] = None,
    ) -> None:
        """Normalize response Markdown and extract tokens and telemetry."""
        norm_md = str(markdown or "").replace("\r\n", "\n")
        self.markdown: str = norm_md
        self.media_attachments: List[Any] = (
            list(media_attachments) if media_attachments is not None else []
        )
        self.char_count: int = len(norm_md)
        self.sha256: str = (
            str(sha256).strip().lower()
            if sha256
            else hashlib.sha256(norm_md.encode("utf-8")).hexdigest()
        )
        extracted = (
            None
            if (
                code_block_count is not None
                and capture_channels is not None
                and emitted_files is not None
            )
            else self.extractMeta(norm_md)
        )
        self.code_block_count: int = (
            int(code_block_count)
            if code_block_count is not None
            else int(extracted["code_block_count"])
        )
        self.capture_channels: List[str] = (
            [str(c) for c in capture_channels]
            if capture_channels is not None
            else list(extracted["capture_channels"])
        )
        self.emitted_files: List[str] = (
            [str(f) for f in emitted_files]
            if emitted_files is not None
            else list(extracted["emitted_files"])
        )
        if telemetry is not None:
            self.telemetry: Optional[Dict[str, Any]] = dict(telemetry)
        elif extracted is not None:
            self.telemetry = extracted["telemetry"]
        else:
            self.telemetry = self.parseTelemetry(norm_md)

        if (
            token_counter is None
            and token_count is not None
            and token_count_source
        ):
            self.token_count: int = max(0, int(token_count))
            self.token_count_source: str = str(token_count_source).strip()
        else:
            counter = (
                token_counter or workspace.GeminiTokenCounter.get_default()
            )
            cnt, src = counter.count_text(
                norm_md, is_code=(self.code_block_count > 0)
            )
            self.token_count = cnt
            self.token_count_source = src

    @classmethod
    def countCodeBlocks(cls, markdown: str) -> int:
        """Count top-level CommonMark backtick-fenced code blocks accurately."""
        count = 0
        active_ticks = 0
        tick_set = {"\x60"}
        for raw_line in str(markdown or "").split("\n"):
            stripped = raw_line.rstrip()
            if active_ticks == 0:
                m_open = cls.FENCE_OPEN_RE.match(stripped)
                if m_open:
                    active_ticks = len(m_open.group(1))
                    count += 1
            else:
                lead = stripped.lstrip(" ")
                if (
                    len(stripped) - len(lead) <= 3
                    and len(lead) >= active_ticks
                    and set(lead) == tick_set
                ):
                    active_ticks = 0
        return count

    @classmethod
    def parseTelemetry(cls, markdown: str) -> Optional[Dict[str, Any]]:
        """Extract Context Telemetry metrics from trailing 2048 chars first."""
        text = str(markdown or "")
        if not text:
            return None
        tail = (
            text[-cls.TELEMETRY_TAIL_CHARS :]
            if len(text) > cls.TELEMETRY_TAIL_CHARS
            else text
        )
        matches = list(cls.TELEMETRY_LINE_RE.finditer(tail))
        if (
            not matches
            and len(text) > cls.TELEMETRY_TAIL_CHARS
            and "context telemetry" in text.lower()
        ):
            matches = list(cls.TELEMETRY_LINE_RE.finditer(text))
        if not matches:
            return None
        body = matches[-1].group(1).strip()
        m_model = cls.MODEL_RE.search(body)
        model_slug = (
            qs.ProviderSpec.normModelSlug(m_model.group(1))
            if m_model
            else qs.ProviderSpec.MODEL_UNVERIFIED
        )
        info: Dict[str, Any] = {
            "raw": body,
            "turn_number": None,
            "model_slug": model_slug,
            "prompt_gear": None,
            "runtime_effort": None,
            "context_tokens_est": None,
            "context_ceiling_tokens": None,
            "context_band": None,
            "tombstoned": "TOMBSTONE" in body.upper(),
            "compacted": "COMPACTED" in body.upper(),
        }
        m_turn = cls.TURN_NUM_RE.search(body)
        if m_turn:
            info["turn_number"] = int(m_turn.group(1))
        m_gear = cls.PROMPT_GEAR_RE.search(body)
        if m_gear:
            info["prompt_gear"] = m_gear.group(1).upper()
        m_eff = cls.RUNTIME_EFFORT_RE.search(body)
        if m_eff:
            info["runtime_effort"] = m_eff.group(1).strip()
        m_tok = cls.CTX_TOKENS_RE.search(body)
        if m_tok:
            info["context_tokens_est"] = int(m_tok.group(1).replace(",", ""))
            info["context_ceiling_tokens"] = int(
                m_tok.group(2).replace(",", "")
            )
        m_band = cls.BAND_RE.search(body)
        if m_band:
            info["context_band"] = m_band.group(1).upper()
        return info

    @classmethod
    def extractMeta(cls, markdown: str) -> Dict[str, Any]:
        """Extract code block count, Mode B channels, files, and telemetry."""
        text = str(markdown or "")
        channels: List[str] = []
        seen_ch = set()
        for m_ch in cls.CHANNEL_TAG_RE.finditer(text):
            ch = m_ch.group(1).upper()
            if ch not in seen_ch:
                seen_ch.add(ch)
                channels.append(ch)
        files: List[str] = []
        seen_files = set()
        for m_f in cls.FILE_TAG_RE.finditer(text):
            rel = m_f.group(1).strip()
            while rel.startswith("./"):
                rel = rel[2:]
            if rel and rel not in seen_files:
                seen_files.add(rel)
                files.append(rel)
        return {
            "code_block_count": cls.countCodeBlocks(text),
            "capture_channels": channels,
            "emitted_files": files,
            "telemetry": cls.parseTelemetry(text),
        }

    def toDict(self) -> Dict[str, Any]:
        """Serialize Response to a JSON-compatible dictionary."""
        return {
            "markdown": self.markdown,
            "char_count": self.char_count,
            "token_count": self.token_count,
            "token_count_source": self.token_count_source,
            "sha256": self.sha256,
            "code_block_count": self.code_block_count,
            "capture_channels": list(self.capture_channels),
            "emitted_files": list(self.emitted_files),
            "telemetry": (
                dict(self.telemetry) if self.telemetry is not None else None
            ),
            "media_attachments": [
                att.toDict() for att in self.media_attachments
            ],
        }

    @classmethod
    def fromDict(
        cls, raw: Mapping[str, Any], token_counter: Optional[Any] = None
    ) -> "Response":
        """Hydrate Response from a parsed JSON dictionary."""
        raw_media = raw.get("media_attachments") or []
        media = [
            takeout.Attachment.fromDict(item)
            for item in raw_media
            if isinstance(item, Mapping)
        ]
        tel_raw = raw.get("telemetry")
        tel = tel_raw if isinstance(tel_raw, Mapping) else None
        return cls(
            markdown=str(raw.get("markdown") or ""),
            media_attachments=media,
            code_block_count=(
                int(raw["code_block_count"])
                if raw.get("code_block_count") is not None
                else None
            ),
            capture_channels=raw.get("capture_channels"),
            emitted_files=raw.get("emitted_files"),
            telemetry=tel,
            sha256=str(raw.get("sha256") or ""),
            token_count=(
                int(raw["token_count"])
                if raw.get("token_count") is not None
                else None
            ),
            token_count_source=(
                str(raw["token_count_source"])
                if raw.get("token_count_source")
                else None
            ),
            token_counter=token_counter,
        )

    # Legacy snake_case compatibility aliases.
    count_fenced_code_blocks = countCodeBlocks
    parse_telemetry_footer = parseTelemetry
    extract_response_metadata = extractMeta
    to_dict = toDict
    from_dict = fromDict
