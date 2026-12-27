"""Single prompt-response-thinking Turn model within a Gemini Chat."""

import hashlib
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .Prompt import Prompt
from .Response import Response
from .TurnMergePolicy import TurnMergePolicy
from mxy import qs  # ProviderSpec
from mxy.core import workspace  # GeminiTokenCounter
from mxy.qs import takeout  # Attachment


class Turn:
    """Represents one timestamped prompt, thinking trace, and response turn."""

    CAPTURE_TAKEOUT = "google_takeout"
    CAPTURE_GEMX_LIVE = "gemx_live"
    CAPTURE_GEMX_HARVEST = "gemx_harvest"
    VALID_CAPTURE_SOURCES = (
        CAPTURE_TAKEOUT,
        CAPTURE_GEMX_LIVE,
        CAPTURE_GEMX_HARVEST,
    )
    DEFAULT_PROVIDER = qs.ProviderSpec.DEFAULT_PROVIDER
    VALID_PROVIDERS = qs.ProviderSpec.VALID_PROVIDERS
    DEFAULT_MODEL_SLUG = qs.ProviderSpec.MODEL_UNVERIFIED
    LEADING_GEAR_RE = re.compile(
        r"^(?:\s*\[(?:XHIGH|HIGH|MED|MEDIUM|LOW|NONE)\]\s*)+",
        re.IGNORECASE,
    )
    BROKEN_LEADING_GEAR_RE = re.compile(
        r"^\s*(?:H?I?G?H|M?E?D(?:IUM)?|L?O?W|N?O?N?E)\]\s*",
        re.IGNORECASE,
    )
    PROTOCOL_LINE_RE = re.compile(
        r"^[ \t]*(?:\[(?:WMC-KV-PAD|WMC-KV|WMC-FILE-PAD|KV-ACK|Turn1Pad|PackEof|Canary)\b[^\n\]]*\][ \t]*"
        + "|"
        + "<"
        + r"!--\s*AUDIOX_[^\n]*--"
        + ">"
        + r"[ \t]*)+$",
        re.IGNORECASE | re.MULTILINE,
    )
    TRAILING_PROTOCOL_RE = re.compile(
        r"(?:[ \t]*\[(?:WMC-KV-PAD|WMC-KV|WMC-FILE-PAD|KV-ACK|Turn1Pad|PackEof|Canary)"
        r"(?:\s*[:=][^\n\]]*|\s+[^\n\]]+)\])+\s*\Z",
        re.IGNORECASE,
    )
    LINE_LIST_OR_QUOTE_RE = re.compile(
        r"^\s*(?:[-*+]|\d+[.)]|[>#]+)\s+",
        re.MULTILINE,
    )
    ALNUM_WORDS_RE = re.compile(r"[a-z0-9]+")
    DIGITS_RE = re.compile(r"\d+")

    @staticmethod
    def _coerceOptMs(raw_val: Any) -> Optional[int]:
        """Normalize optional epoch-millisecond value to positive int."""
        if (
            raw_val is None
            or isinstance(raw_val, bool)
            or str(raw_val).strip() == ""
        ):
            return None
        parsed = int(float(raw_val))
        return parsed if parsed > 0 else None

    @staticmethod
    def _cleanOptStr(raw_val: Optional[Any]) -> Optional[str]:
        """Strip optional metadata string and return None when empty."""
        if raw_val is None:
            return None
        cleaned = str(raw_val).strip()
        return cleaned if cleaned else None

    @staticmethod
    def _optIntField(raw: Mapping[str, Any], key: str) -> Optional[int]:
        """Extract an optional integer field from a raw mapping."""
        val = raw.get(key)
        return int(val) if val is not None else None

    def __init__(
        self,
        chat_id: str,
        timestamp_iso: str,
        timestamp_utc: str,
        timestamp_epoch: float,
        date_ymd: str,
        prompt: Any,
        response: Any,
        timestamp_raw: str = "",
        turn_id: str = "",
        turn_index: Optional[int] = None,
        details_url: str = "",
        cell_sha256: str = "",
        snapshot_ids: Optional[Sequence[str]] = None,
        thinking_markdown: Optional[str] = None,
        thought_duration_sec: Optional[float] = None,
        step_headings: Optional[Sequence[str]] = None,
        capture_source: str = CAPTURE_TAKEOUT,
        sprint_id: Optional[str] = None,
        account_email: Optional[str] = None,
        gaia_user_id: Optional[str] = None,
        url_user_slot: Optional[str] = None,
        prompt_tokens: Optional[int] = None,
        thinking_tokens: Optional[int] = None,
        response_tokens: Optional[int] = None,
        total_tokens: Optional[int] = None,
        token_count_source: Optional[str] = None,
        token_counter: Optional[Any] = None,
        staged_at_ms: Optional[int] = None,
        sent_at_ms: Optional[int] = None,
        first_chunk_at_ms: Optional[int] = None,
        completed_at_ms: Optional[int] = None,
        provider: Optional[str] = None,
        model_slug: Optional[str] = None,
    ) -> None:
        """Initialize Turn with provider, model_slug, thinking, and tokens."""
        clean_cid = str(chat_id or "").strip()
        if not clean_cid:
            raise ValueError("Turn requires a non-empty chat_id.")
        self.chat_id: str = clean_cid
        self.provider: str = self.normProvider(provider)
        spec_cls = qs.ProviderSpec
        exp_slug = spec_cls.normModelSlug(model_slug) if model_slug else spec_cls.MODEL_UNVERIFIED
        tel_map = getattr(response, "telemetry", None)
        tel_slug = spec_cls.normModelSlug(tel_map.get("model_slug")) if isinstance(tel_map, Mapping) else spec_cls.MODEL_UNVERIFIED
        self.model_slug: str = exp_slug if exp_slug != spec_cls.MODEL_UNVERIFIED else tel_slug
        self.timestamp_iso: str = str(timestamp_iso or "").strip()
        self.timestamp_utc: str = str(timestamp_utc or "").strip()
        self.timestamp_epoch: float = float(timestamp_epoch)
        self.date_ymd: str = str(date_ymd or "").strip()
        self.timestamp_raw: str = str(timestamp_raw or "").strip()
        self.prompt: Any = prompt
        self.response: Any = response
        self.turn_index: Optional[int] = int(turn_index) if turn_index is not None else None
        self.details_url: str = str(details_url).strip() if details_url else spec_cls.defaultChatUrl(clean_cid, self.provider)
        self.cell_sha256: str = str(cell_sha256 or "").strip().lower()
        self.snapshot_ids: List[str] = sorted({str(s).strip() for s in (snapshot_ids or ()) if str(s).strip()})
        self.staged_at_ms: Optional[int] = self._coerceOptMs(staged_at_ms)
        self.sent_at_ms: Optional[int] = self._coerceOptMs(sent_at_ms)
        self.first_chunk_at_ms: Optional[int] = self._coerceOptMs(first_chunk_at_ms)
        self.completed_at_ms: Optional[int] = self._coerceOptMs(completed_at_ms)
        self._initThinkingAndIdentity(
            thinking_markdown, thought_duration_sec, step_headings,
            capture_source, sprint_id, account_email, gaia_user_id, url_user_slot,
        )
        idx_seed = f"idx:{self.turn_index}" if self.turn_index is not None else ""
        ts_seed = self.timestamp_utc or self.timestamp_iso or idx_seed
        self.turn_id: str = str(turn_id).strip().lower() if turn_id else self.computeId(clean_cid, ts_seed, self.prompt.sha256)
        self._refreshTokenCounts(
            prompt_tokens, thinking_tokens, response_tokens,
            total_tokens, token_count_source, token_counter,
        )

    def _initThinkingAndIdentity(
        self,
        thinking_markdown: Optional[str],
        thought_duration_sec: Optional[float],
        step_headings: Optional[Sequence[str]],
        capture_source: str,
        sprint_id: Optional[str],
        account_email: Optional[str],
        gaia_user_id: Optional[str],
        url_user_slot: Optional[str],
    ) -> None:
        """Populate optional thinking trace and verified identity fields."""
        self.thinking_markdown: Optional[str] = (
            str(thinking_markdown).replace("\r\n", "\n")
            if thinking_markdown is not None
            else None
        )
        self.thought_duration_sec: Optional[float] = (
            float(thought_duration_sec)
            if thought_duration_sec is not None
            else None
        )
        self.step_headings: List[str] = [
            str(h).strip() for h in (step_headings or ()) if str(h).strip()
        ]
        self.capture_source: str = self.normSource(capture_source)
        self.sprint_id: Optional[str] = self._cleanOptStr(sprint_id)
        self.account_email: Optional[str] = self._cleanOptStr(account_email)
        self.gaia_user_id: Optional[str] = self._cleanOptStr(gaia_user_id)
        self.url_user_slot: Optional[str] = self._cleanOptStr(url_user_slot)

    def _refreshTokenCounts(
        self,
        prompt_tokens: Optional[int] = None,
        thinking_tokens: Optional[int] = None,
        response_tokens: Optional[int] = None,
        total_tokens: Optional[int] = None,
        token_count_source: Optional[str] = None,
        token_counter: Optional[Any] = None,
    ) -> None:
        """Compute or preserve prompt, thinking, response, and total tokens."""
        tok_cls = workspace.GeminiTokenCounter
        counter = token_counter or tok_cls.get_default()
        if token_counter is not None:
            p_tok, p_src = counter.count_text(self.prompt.markdown)
            r_tok, r_src = counter.count_text(
                self.response.markdown, is_code=(self.response.code_block_count > 0)
            )
            self.prompt.token_count, self.prompt.token_count_source = p_tok, p_src
            self.response.token_count, self.response.token_count_source = r_tok, r_src
        else:
            p_tok = max(0, int(prompt_tokens)) if prompt_tokens is not None else self.prompt.token_count
            p_src = str(token_count_source or self.prompt.token_count_source)
            r_tok = max(0, int(response_tokens)) if response_tokens is not None else self.response.token_count
            r_src = str(token_count_source or self.response.token_count_source)

        if token_counter is None and thinking_tokens is not None and token_count_source:
            t_tok, t_src = max(0, int(thinking_tokens)), str(token_count_source)
        elif self.thinking_markdown:
            t_tok, t_src = counter.count_text(self.thinking_markdown)
        else:
            t_tok, t_src = 0, p_src

        if token_counter is None and token_count_source and thinking_tokens is not None:
            eff_src = str(token_count_source).strip()
        elif tok_cls.SOURCE_BYTES_ESTIMATE in {p_src, r_src, t_src}:
            eff_src = tok_cls.SOURCE_BYTES_ESTIMATE
        elif tok_cls.SOURCE_REST_API in {p_src, r_src, t_src}:
            eff_src = tok_cls.SOURCE_REST_API
        else:
            eff_src = tok_cls.SOURCE_RUST_TOKENIZER

        self.prompt_tokens: int = p_tok
        self.thinking_tokens: int = t_tok
        self.response_tokens: int = r_tok
        keep_tot = token_counter is None and total_tokens is not None and thinking_tokens is not None
        self.total_tokens: int = max(0, int(total_tokens)) if keep_tot else (p_tok + t_tok + r_tok)
        self.token_count_source: str = eff_src

    @classmethod
    def normProvider(cls, raw_provider: Optional[str]) -> str:
        """Normalize provider to gemini, claude, chatgpt, or grok."""
        return qs.ProviderSpec.normalize(raw_provider)

    @classmethod
    def normSource(cls, raw_source: Optional[str]) -> str:
        """Normalize capture_source to live, harvest, or google_takeout."""
        cleaned = str(raw_source or cls.CAPTURE_TAKEOUT).strip().lower()
        if cleaned in cls.VALID_CAPTURE_SOURCES:
            return cleaned
        raise ValueError(
            f"Invalid capture_source {raw_source!r}; "
            f"expected {cls.VALID_CAPTURE_SOURCES}."
        )

    @staticmethod
    def computeId(chat_id: str, timestamp_utc: str, prompt_sha256: str) -> str:
        """Compute deterministic 24-hex turn_id from chat, UTC ts, and hash."""
        seed = (
            f"{chat_id.strip()}|{timestamp_utc.strip()}|"
            f"{prompt_sha256.strip().lower()[:16]}"
        )
        return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]

    @classmethod
    def normPrompt(
        cls, raw_markdown: str, max_chars: Optional[int] = None
    ) -> str:
        """Normalize prompt Markdown across Takeout HTML and GemX DOM."""
        return TurnMergePolicy.normPromptMatch(
            raw_markdown, max_chars=max_chars
        )

    @classmethod
    def matchPrompts(
        cls,
        raw_a: str,
        raw_b: str,
        max_clipped_chars: int = 20,
        min_anchor_chars: int = 28,
        prefix_chars: int = 160,
    ) -> Dict[str, Any]:
        """Match normalized prompts allowing clipped leading characters."""
        return TurnMergePolicy.matchClippedPrompt(
            raw_a,
            raw_b,
            max_clipped_chars=max_clipped_chars,
            min_anchor_chars=min_anchor_chars,
            prefix_chars=prefix_chars,
        )

    @classmethod
    def detectDivergence(
        cls, turn_a: "Turn", turn_b: "Turn", prefix_chars: int = 160
    ) -> Optional[Dict[str, Any]]:
        """Return conflict dict when same-slot turns diverge materially."""
        return TurnMergePolicy.detectDivergence(
            turn_a, turn_b, prefix_chars=prefix_chars
        )

    def allAttachments(self) -> List[Any]:
        """Return combined prompt attachments and response media items."""
        return [*self.prompt.attachments, *self.response.media_attachments]

    @staticmethod
    def _mergeAttachmentLists(
        primary: Sequence[Any], incoming: Sequence[Any]
    ) -> List[Any]:
        """Merge attachment metadata across snapshots keeping CAS digests."""
        merged: List[Any] = [
            takeout.Attachment.fromDict(a.toDict()) for a in primary
        ]
        by_key: Dict[str, Any] = {}
        for att in merged:
            key = att.resolved_filename or att.href or att.logical_name
            if key:
                by_key[key] = att

        for inc in incoming:
            key = inc.resolved_filename or inc.href or inc.logical_name
            existing = by_key.get(key) if key else None
            if existing is None:
                cloned = takeout.Attachment.fromDict(inc.toDict())
                merged.append(cloned)
                if key:
                    by_key[key] = cloned
                continue
            for attr in (
                "sha256",
                "md5",
                "canonical_ext",
                "cas_rel_path",
                "resolved_filename",
            ):
                if not getattr(existing, attr) and getattr(inc, attr):
                    setattr(existing, attr, getattr(inc, attr))
            if existing.size_bytes is None and inc.size_bytes is not None:
                existing.size_bytes = inc.size_bytes
        return merged

    def upgradePrompt(self, other: "Turn") -> bool:
        """Restore unclipped prompt Markdown while keeping DOM response."""
        match = self.matchPrompts(self.prompt.markdown, other.prompt.markdown)
        if not match["matched"] or match["clipped_side"] != "a":
            return False
        if self.prompt.markdown == other.prompt.markdown:
            return False

        merged_atts = self._mergeAttachmentLists(
            other.prompt.attachments, self.prompt.attachments
        )
        eff_gear = other.prompt.prompt_gear or self.prompt.prompt_gear
        decl_att = (
            other.prompt.declared_attachment_count
            if other.prompt.declared_attachment_count is not None
            else self.prompt.declared_attachment_count
        )
        decl_media = max(
            int(other.prompt.declared_generated_media_count or 0),
            int(self.prompt.declared_generated_media_count or 0),
        )
        self.prompt = Prompt(
            markdown=other.prompt.markdown,
            attachments=merged_atts,
            declared_attachment_count=decl_att,
            declared_generated_media_count=decl_media,
            prompt_gear=eff_gear,
            token_count=other.prompt.token_count,
            token_count_source=other.prompt.token_count_source,
        )
        self._refreshTokenCounts()
        return True

    def upgradeResponse(self, other: "Turn") -> bool:
        """Upgrade response when cleaner GemX DOM or fuller prose arrives."""
        if not TurnMergePolicy.shouldUpgradeResp(self, other):
            return False
        merged_media = self._mergeAttachmentLists(
            other.response.media_attachments, self.response.media_attachments
        )
        self.response = Response(
            markdown=other.response.markdown,
            media_attachments=merged_media,
            token_count=other.response.token_count,
            token_count_source=other.response.token_count_source,
        )
        self._refreshTokenCounts()
        return True

    def backfillFrom(self, other: "Turn") -> bool:
        """Backfill missing optional fields, provider, model_slug, and epoch."""
        before = self.toDict()
        self.snapshot_ids = sorted(set(self.snapshot_ids) | set(other.snapshot_ids))
        if not self.cell_sha256 and other.cell_sha256:
            self.cell_sha256 = other.cell_sha256
        thought_added = False
        if not self.thinking_markdown and other.thinking_markdown:
            self.thinking_markdown = other.thinking_markdown
            thought_added = True
        other_dur = other.thought_duration_sec
        if other_dur is not None:
            cur_dur = self.thought_duration_sec
            if cur_dur is None or (cur_dur <= 0.0 and other_dur > 0.0):
                self.thought_duration_sec = other_dur
        if not self.step_headings and other.step_headings:
            self.step_headings = list(other.step_headings)
        if self.provider == self.DEFAULT_PROVIDER and other.provider != self.DEFAULT_PROVIDER:
            self.provider = other.provider
        unv_slug = qs.ProviderSpec.MODEL_UNVERIFIED
        other_slug = qs.ProviderSpec.normModelSlug(getattr(other, "model_slug", None))
        if self.model_slug == unv_slug and other_slug != unv_slug:
            self.model_slug = other_slug
        if self.capture_source == self.CAPTURE_TAKEOUT and other.capture_source != self.CAPTURE_TAKEOUT:
            self.capture_source = other.capture_source
        for opt_attr in ("sprint_id", "account_email", "gaia_user_id", "url_user_slot"):
            if getattr(self, opt_attr) is None and getattr(other, opt_attr) is not None:
                setattr(self, opt_attr, getattr(other, opt_attr))
        for ms_attr in ("staged_at_ms", "sent_at_ms", "first_chunk_at_ms", "completed_at_ms"):
            cur_ms, inc_ms = getattr(self, ms_attr), getattr(other, ms_attr)
            if (cur_ms is None or int(cur_ms) <= 0) and inc_ms is not None and int(inc_ms) > 0:
                setattr(self, ms_attr, int(inc_ms))
        TurnMergePolicy.upgradeTsPrecision(self, other)
        self.prompt.attachments = self._mergeAttachmentLists(self.prompt.attachments, other.prompt.attachments)
        self.response.media_attachments = self._mergeAttachmentLists(self.response.media_attachments, other.response.media_attachments)
        if thought_added:
            self._refreshTokenCounts()
        elif (
            self.token_count_source == "bytes_estimate"
            and other.token_count_source != "bytes_estimate"
            and self.prompt.sha256 == other.prompt.sha256
            and self.response.sha256 == other.response.sha256
            and self.thinking_markdown == other.thinking_markdown
        ):
            self.prompt.token_count, self.prompt.token_count_source = other.prompt.token_count, other.prompt.token_count_source
            self.response.token_count, self.response.token_count_source = other.response.token_count, other.response.token_count_source
            self._refreshTokenCounts(
                other.prompt_tokens, other.thinking_tokens,
                other.response_tokens, other.total_tokens, other.token_count_source,
            )
        return self.toDict() != before

    def mergeFrom(self, other: "Turn") -> bool:
        """Idempotently union-merge provenance, prompts, and responses."""
        if other.turn_id != self.turn_id:
            raise ValueError(
                f"Cannot merge mismatched turn_ids: {self.turn_id} vs {other.turn_id}"
            )
        prompt_up = self.upgradePrompt(other)
        resp_up = self.upgradeResponse(other)
        backfilled = self.backfillFrom(other)
        return prompt_up or resp_up or backfilled

    @property
    def ttftMs(self) -> Optional[int]:
        """Return millisecond latency from sent_at_ms to first_chunk_at_ms."""
        if self.sent_at_ms is None or self.first_chunk_at_ms is None:
            return None
        delta = self.first_chunk_at_ms - self.sent_at_ms
        return delta if delta >= 0 else None

    @property
    def streamMs(self) -> Optional[int]:
        """Return millisecond duration from first_chunk_at_ms to completed."""
        if self.first_chunk_at_ms is None or self.completed_at_ms is None:
            return None
        delta = self.completed_at_ms - self.first_chunk_at_ms
        return delta if delta >= 0 else None

    @property
    def turnWallMs(self) -> Optional[int]:
        """Return end-to-end millisecond wall duration for this turn."""
        start_ms = (
            self.staged_at_ms
            if self.staged_at_ms is not None
            else self.sent_at_ms
        )
        if start_ms is None or self.completed_at_ms is None:
            return None
        delta = self.completed_at_ms - start_ms
        return delta if delta >= 0 else None

    def toDict(self) -> Dict[str, Any]:
        """Serialize Turn to a JSON-compatible dictionary."""
        return {
            "turn_id": self.turn_id,
            "chat_id": self.chat_id,
            "provider": self.provider,
            "model_slug": self.model_slug,
            "turn_index": self.turn_index,
            "timestamp_iso": self.timestamp_iso,
            "timestamp_utc": self.timestamp_utc,
            "timestamp_epoch": self.timestamp_epoch,
            "date_ymd": self.date_ymd,
            "timestamp_raw": self.timestamp_raw,
            "details_url": self.details_url,
            "cell_sha256": self.cell_sha256,
            "snapshot_ids": list(self.snapshot_ids),
            "capture_source": self.capture_source,
            "thinking_markdown": self.thinking_markdown,
            "thought_duration_sec": self.thought_duration_sec,
            "step_headings": list(self.step_headings),
            "sprint_id": self.sprint_id,
            "account_email": self.account_email,
            "gaia_user_id": self.gaia_user_id,
            "url_user_slot": self.url_user_slot,
            "staged_at_ms": self.staged_at_ms,
            "sent_at_ms": self.sent_at_ms,
            "first_chunk_at_ms": self.first_chunk_at_ms,
            "completed_at_ms": self.completed_at_ms,
            "prompt_tokens": self.prompt_tokens,
            "thinking_tokens": self.thinking_tokens,
            "response_tokens": self.response_tokens,
            "total_tokens": self.total_tokens,
            "token_count_source": self.token_count_source,
            "prompt": self.prompt.toDict(),
            "response": self.response.toDict(),
        }

    @classmethod
    def fromDict(cls, raw: Mapping[str, Any]) -> "Turn":
        """Hydrate Turn from a parsed JSON dictionary with provider default."""
        prompt_raw = raw.get("prompt")
        resp_raw = raw.get("response")
        if not isinstance(prompt_raw, Mapping) or not isinstance(resp_raw, Mapping):
            raise ValueError("Turn dictionary must include 'prompt' and 'response'.")
        th_raw = raw.get("thinking_markdown")
        dur_raw = raw.get("thought_duration_sec")
        src_raw = raw.get("token_count_source")
        return cls(
            chat_id=str(raw.get("chat_id") or ""),
            timestamp_iso=str(raw.get("timestamp_iso") or ""),
            timestamp_utc=str(raw.get("timestamp_utc") or ""),
            timestamp_epoch=float(raw.get("timestamp_epoch") or 0.0),
            date_ymd=str(raw.get("date_ymd") or ""),
            prompt=Prompt.fromDict(prompt_raw),
            response=Response.fromDict(resp_raw),
            timestamp_raw=str(raw.get("timestamp_raw") or ""),
            turn_id=str(raw.get("turn_id") or ""),
            turn_index=cls._optIntField(raw, "turn_index"),
            details_url=str(raw.get("details_url") or ""),
            cell_sha256=str(raw.get("cell_sha256") or ""),
            snapshot_ids=raw.get("snapshot_ids"),
            thinking_markdown=str(th_raw) if th_raw is not None else None,
            thought_duration_sec=float(dur_raw) if dur_raw is not None else None,
            step_headings=raw.get("step_headings"),
            capture_source=str(raw.get("capture_source") or cls.CAPTURE_TAKEOUT),
            sprint_id=raw.get("sprint_id"),
            account_email=raw.get("account_email"),
            gaia_user_id=raw.get("gaia_user_id"),
            url_user_slot=raw.get("url_user_slot"),
            prompt_tokens=cls._optIntField(raw, "prompt_tokens"),
            thinking_tokens=cls._optIntField(raw, "thinking_tokens"),
            response_tokens=cls._optIntField(raw, "response_tokens"),
            total_tokens=cls._optIntField(raw, "total_tokens"),
            token_count_source=str(src_raw) if src_raw else None,
            staged_at_ms=cls._coerceOptMs(raw.get("staged_at_ms")),
            sent_at_ms=cls._coerceOptMs(raw.get("sent_at_ms")),
            first_chunk_at_ms=cls._coerceOptMs(raw.get("first_chunk_at_ms")),
            completed_at_ms=cls._coerceOptMs(raw.get("completed_at_ms")),
            provider=raw.get("provider"),
            model_slug=raw.get("model_slug"),
        )

    # Delegated helper and legacy snake_case compatibility aliases.
    stripStamps = TurnMergePolicy.stripStamps
    normalize_provider = normProvider
    normalize_capture_source = normSource
    compute_turn_id = computeId
    strip_protocol_stamps = TurnMergePolicy.stripStamps
    normalize_prompt_for_matching = normPrompt
    prompts_match_with_clipping = matchPrompts
    detect_content_divergence = detectDivergence
    all_attachments = allAttachments
    upgrade_clipped_prompt_from = upgradePrompt
    upgrade_takeout_response_from = upgradeResponse
    backfill_optional_from = backfillFrom
    merge_from = mergeFrom
    ttft_ms = ttftMs
    stream_ms = streamMs
    turn_wall_ms = turnWallMs
    to_dict = toDict
    from_dict = fromDict

def _bindTurnAliases() -> None:
    """Bind legacy snake_case helper descriptors onto Turn."""
    for alias, target in (
        ("_coerce_opt_ms", "_coerceOptMs"),
        ("_clean_opt_str", "_cleanOptStr"),
        ("_opt_int_field", "_optIntField"),
        ("_init_thinking_and_identity", "_initThinkingAndIdentity"),
        ("_refresh_token_counts", "_refreshTokenCounts"),
        ("_merge_attachment_lists", "_mergeAttachmentLists"),
    ):
        setattr(Turn, alias, Turn.__dict__[target])


_bindTurnAliases()
