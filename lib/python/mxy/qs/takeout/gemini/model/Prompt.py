"""User prompt model for a Google Takeout Gemini Apps conversational turn."""

import hashlib
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from mxy.core import workspace  # GeminiTokenCounter
from mxy.qs import takeout  # Attachment


class Prompt:
    """Represents user prompt Markdown, attachments, and workflow flags."""

    VALID_GEARS = ("XHIGH", "HIGH", "MED", "LOW", "NONE")
    LEADING_GEAR_RE = re.compile(
        r"^\s*\[(XHIGH|HIGH|MED|MEDIUM|LOW|NONE)\]", re.IGNORECASE
    )
    AUTO_SPRINT_RE = re.compile(
        r"(?:###\s*AUTO-SPRINT\s+BATCH\b|\bExecute\s+Sprint\s+Batch\b)",
        re.IGNORECASE,
    )
    PROBE_RESULTS_RE = re.compile(
        r"(?:\x60\[PROBE\]\x60\s*Execution\s+Results|^\s*\[PROBE\]\s*$)",
        re.IGNORECASE | re.MULTILINE,
    )

    def __init__(
        self,
        markdown: str,
        attachments: Optional[Sequence[Any]] = None,
        declared_attachment_count: Optional[int] = None,
        declared_generated_media_count: int = 0,
        prompt_gear: Optional[str] = None,
        sha256: str = "",
        token_count: Optional[int] = None,
        token_count_source: Optional[str] = None,
        token_counter: Optional[Any] = None,
    ) -> None:
        """Normalize prompt Markdown and compute digest, tokens, and flags."""
        norm_md = str(markdown or "").replace("\r\n", "\n")
        self.markdown: str = norm_md
        self.attachments: List[Any] = (
            list(attachments) if attachments is not None else []
        )
        self.declared_attachment_count: int = (
            int(declared_attachment_count)
            if declared_attachment_count is not None
            else len(self.attachments)
        )
        self.declared_generated_media_count: int = max(
            0, int(declared_generated_media_count)
        )
        self.prompt_gear: Optional[str] = (
            self.normGear(prompt_gear)
            if prompt_gear is not None
            else self.leadingGear(norm_md)
        )
        self.is_auto_sprint: bool = bool(self.AUTO_SPRINT_RE.search(norm_md))
        self.has_probe_results: bool = bool(
            self.PROBE_RESULTS_RE.search(norm_md)
        )
        self.char_count: int = len(norm_md)
        self.sha256: str = (
            str(sha256).strip().lower()
            if sha256
            else hashlib.sha256(norm_md.encode("utf-8")).hexdigest()
        )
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
            cnt, src = counter.count_text(norm_md)
            self.token_count = cnt
            self.token_count_source = src

    @classmethod
    def normGear(cls, raw_gear: Optional[str]) -> Optional[str]:
        """Normalize a gear token to XHIGH, HIGH, MED, LOW, or NONE."""
        if not raw_gear:
            return None
        cleaned = str(raw_gear).strip().strip("[]").strip().upper()
        if cleaned == "MEDIUM":
            return "MED"
        if cleaned in cls.VALID_GEARS:
            return cleaned
        return None

    @classmethod
    def leadingGear(cls, markdown: str) -> Optional[str]:
        """Extract leading XHIGH, HIGH, MED, LOW, or NONE gear tag if present."""
        match = cls.LEADING_GEAR_RE.match(str(markdown or ""))
        if not match:
            return None
        return cls.normGear(match.group(1))

    def attachmentNames(self) -> List[str]:
        """Return logical filenames of all prompt attachments in order."""
        return [
            att.logical_name for att in self.attachments if att.logical_name
        ]

    def toDict(self) -> Dict[str, Any]:
        """Serialize Prompt to a JSON-compatible dictionary."""
        return {
            "markdown": self.markdown,
            "char_count": self.char_count,
            "token_count": self.token_count,
            "token_count_source": self.token_count_source,
            "sha256": self.sha256,
            "prompt_gear": self.prompt_gear,
            "is_auto_sprint": self.is_auto_sprint,
            "has_probe_results": self.has_probe_results,
            "declared_attachment_count": self.declared_attachment_count,
            "declared_generated_media_count": (
                self.declared_generated_media_count
            ),
            "attachments": [att.toDict() for att in self.attachments],
        }

    @classmethod
    def fromDict(
        cls, raw: Mapping[str, Any], token_counter: Optional[Any] = None
    ) -> "Prompt":
        """Hydrate Prompt from a parsed JSON dictionary."""
        raw_atts = raw.get("attachments") or []
        atts = [
            takeout.Attachment.fromDict(item)
            for item in raw_atts
            if isinstance(item, Mapping)
        ]
        return cls(
            markdown=str(raw.get("markdown") or ""),
            attachments=atts,
            declared_attachment_count=(
                int(raw["declared_attachment_count"])
                if raw.get("declared_attachment_count") is not None
                else None
            ),
            declared_generated_media_count=int(
                raw.get("declared_generated_media_count") or 0
            ),
            prompt_gear=raw.get("prompt_gear"),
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
    normalize_gear = normGear
    extract_leading_gear = leadingGear
    attachment_names = attachmentNames
    to_dict = toDict
    from_dict = fromDict
