"""Cross-format turn deduplication, ms epoch upgrade, and redaction guards."""

import html
import re
from typing import TYPE_CHECKING, Any, Dict, Iterable, List, Optional, Tuple

from .Response import Response

if TYPE_CHECKING:
    from .Turn import Turn

_LT = "\x3c"
_GT = "\x3e"


class TurnMergePolicy:
    """Evaluates HTML/JSON twin turns, ms epoch upgrades, and redactions."""

    CAPTURE_TAKEOUT = "google_takeout"
    CROSS_FORMAT_MAX_DT_SEC = 1.5
    SAME_SOURCE_MAX_DT_SEC = 5.0
    CROSS_ORIGIN_MAX_DT_SEC = 900.0
    FLOAT_EPSILON = 1e-6

    FENCE_OPEN_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})")
    HTML_REDACTED_DOT_RE = re.compile(
        _LT
        + r"(?:li|p)\b[^\x3e]*"
        + _GT
        + r"\s*(?:"
        + _LT
        + r"p\b[^\x3e]*"
        + _GT
        + r"\s*)?\.\s*(?:"
        + _LT
        + r"/p"
        + _GT
        + r"\s*)?"
        + _LT
        + r"/(?:li|p)"
        + _GT,
        re.IGNORECASE,
    )
    MD_REDACTED_LIST_DOT_RE = re.compile(
        r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+\.[ \t]*$",
        re.MULTILINE,
    )
    MD_REDACTED_PARA_DOT_RE = re.compile(
        r"^[ \t]*\.[ \t]*$",
        re.MULTILINE,
    )
    PROMPT_MATCH_RES = {
        "leading_gear": re.compile(
            r"^(?:\s*"
            + "\x5c\x5b"
            + r"(?:XHIGH|HIGH|MED|MEDIUM|LOW|NONE)"
            + "\x5c\x5d"
            + r"\s*)+",
            re.IGNORECASE,
        ),
        "broken_gear": re.compile(
            r"^\s*(?:H?I?G?H|M?E?D(?:IUM)?|L?O?W|N?O?N?E)"
            + "\x5c\x5d"
            + r"\s*",
            re.IGNORECASE,
        ),
        "protocol_line": re.compile(
            "^\x5b \\t\x5d*(?:\x5c\x5b"
            + r"(?:WMC-KV-PAD|WMC-KV|WMC-FILE-PAD|KV-ACK|Turn1Pad|PackEof|Canary)\b"
            + "\x5b^\\n\x5c\x5d\x5d*\x5c\x5d\x5b \\t\x5d*|"
            + _LT
            + r"!--\s*AUDIOX_"
            + "\x5b^\\n\x5d*--"
            + _GT
            + "\x5b \\t\x5d*)+$",
            re.IGNORECASE | re.MULTILINE,
        ),
        "trailing_protocol": re.compile(
            "(?:\x5b \\t\x5d*\x5c\x5b"
            + r"(?:WMC-KV-PAD|WMC-KV|WMC-FILE-PAD|KV-ACK|Turn1Pad|PackEof|Canary)(?:\s*"
            + "\x5b:=\x5d\x5b^\\n\x5c\x5d\x5d*"
            + r"|\s+"
            + "\x5b^\\n\x5c\x5d\x5d+)\x5c\x5d"
            + r")+\s*\Z",
            re.IGNORECASE,
        ),
        "list_or_quote": re.compile(
            r"^\s*(?:"
            + "\x5b-*+\x5d"
            + r"|\d+"
            + "\x5b.)\x5d|\x5b"
            + _GT
            + "#\x5d+"
            + r")\s+",
            re.MULTILINE,
        ),
        "alnum_words": re.compile(r"[a-z0-9]+"),
        "digits": re.compile(r"\d+"),
    }

    @staticmethod
    def _charLen(obj: Any) -> int:
        """Return char_count attribute or fallback len(obj.markdown)."""
        val = getattr(obj, "char_count", None)
        return int(val) if val is not None else len(str(obj.markdown or ""))

    @classmethod
    def hasSubsecPrecision(
        cls,
        turn_or_utc: Any,
        timestamp_epoch: Optional[float] = None,
    ) -> bool:
        """Return True when a Turn or (utc_str, epoch) has sub-second time."""
        if hasattr(turn_or_utc, "timestamp_utc") and hasattr(
            turn_or_utc, "timestamp_epoch"
        ):
            utc_str = str(getattr(turn_or_utc, "timestamp_utc") or "")
            epoch_val = float(getattr(turn_or_utc, "timestamp_epoch") or 0.0)
        else:
            utc_str = str(turn_or_utc or "")
            epoch_val = float(timestamp_epoch or 0.0)
        if "." in utc_str:
            return True
        return (
            epoch_val > 0.0
            and abs(epoch_val - round(epoch_val)) > cls.FLOAT_EPSILON
        )

    @classmethod
    def tsMatchCrossFmt(
        cls,
        epoch_a: float,
        epoch_b: float,
        max_dt_sec: float = CROSS_FORMAT_MAX_DT_SEC,
    ) -> bool:
        """Return True when two positive UTC epochs fall within max_dt_sec."""
        if epoch_a <= 0.0 or epoch_b <= 0.0:
            return False
        return (
            abs(float(epoch_a) - float(epoch_b))
            <= float(max_dt_sec) + cls.FLOAT_EPSILON
        )

    @classmethod
    def upgradeTsPrecision(
        cls,
        target: "Turn",
        incoming: "Turn",
        max_dt_sec: float = CROSS_FORMAT_MAX_DT_SEC,
    ) -> bool:
        """Backfill missing epochs or upgrade 1s timestamps to float ms."""
        changed = False
        if target.timestamp_epoch <= 0.0 and incoming.timestamp_epoch > 0.0:
            target.timestamp_epoch = incoming.timestamp_epoch
            if incoming.timestamp_iso:
                target.timestamp_iso = incoming.timestamp_iso
            if incoming.timestamp_utc:
                target.timestamp_utc = incoming.timestamp_utc
            if incoming.timestamp_raw:
                target.timestamp_raw = incoming.timestamp_raw
            if incoming.date_ymd and incoming.date_ymd != "0000-00-00":
                target.date_ymd = incoming.date_ymd
            return True

        if not cls.tsMatchCrossFmt(
            target.timestamp_epoch,
            incoming.timestamp_epoch,
            max_dt_sec=max_dt_sec,
        ):
            return False

        if cls.hasSubsecPrecision(incoming) and not cls.hasSubsecPrecision(
            target
        ):
            if target.timestamp_epoch != incoming.timestamp_epoch:
                target.timestamp_epoch = incoming.timestamp_epoch
                changed = True
            if (
                incoming.timestamp_utc
                and target.timestamp_utc != incoming.timestamp_utc
            ):
                target.timestamp_utc = incoming.timestamp_utc
                changed = True
            iso_is_utc = not target.timestamp_iso or target.timestamp_iso.endswith(
                ("Z", "z", "+00:00", "-00:00")
            )
            if (
                iso_is_utc
                and incoming.timestamp_iso
                and target.timestamp_iso != incoming.timestamp_iso
            ):
                target.timestamp_iso = incoming.timestamp_iso
                changed = True
            if not target.timestamp_raw and incoming.timestamp_raw:
                target.timestamp_raw = incoming.timestamp_raw
                changed = True
            if (
                not target.date_ymd or target.date_ymd == "0000-00-00"
            ) and incoming.date_ymd:
                target.date_ymd = incoming.date_ymd
                changed = True
        return changed

    @classmethod
    def stripFencedCode(cls, markdown: str) -> str:
        """Remove fenced code blocks so prose redaction checks skip code."""
        lines = str(markdown or "").replace("\r\n", "\n").split("\n")
        kept: List[str] = []
        fence_char = ""
        fence_len = 0
        for line in lines:
            if fence_len == 0:
                m_open = cls.FENCE_OPEN_RE.match(line)
                if m_open:
                    marker = m_open.group(1)
                    fence_char = marker[0]
                    fence_len = len(marker)
                    continue
                kept.append(line)
            else:
                stripped = line.strip()
                if (
                    stripped
                    and len(stripped) >= fence_len
                    and all(ch == fence_char for ch in stripped)
                ):
                    fence_char = ""
                    fence_len = 0
        return "\n".join(kept)

    @classmethod
    def hasCitationRedact(cls, text: str) -> bool:
        """Return True when text contains Takeout standalone-dot redactions."""
        if not text:
            return False
        outside_code = cls.stripFencedCode(text)
        if not outside_code.strip():
            return False
        if cls.HTML_REDACTED_DOT_RE.search(outside_code):
            return True
        if cls.MD_REDACTED_LIST_DOT_RE.search(outside_code):
            return True
        return bool(cls.MD_REDACTED_PARA_DOT_RE.search(outside_code))

    @classmethod
    def _matchClippedOverlap(
        cls,
        norm_a: str,
        norm_b: str,
        max_skip: int,
        min_anc: int,
        eff_prefix: int,
    ) -> Dict[str, Any]:
        """Match leading-clipped suffixes or high-overlap short prompts."""
        if len(norm_a) <= len(norm_b):
            shorter, longer = norm_a, norm_b
            clipped_side: Optional[str] = (
                "a" if len(norm_a) < len(norm_b) else None
            )
        else:
            shorter, longer, clipped_side = norm_b, norm_a, "b"

        if clipped_side is not None:
            for skip in range(1, min(max_skip, len(longer) - 1) + 1):
                tail = longer[skip : ]
                if not tail or tail[0] == " ":
                    continue
                cmp_n = min(len(tail), len(shorter), eff_prefix)
                if (
                    len(shorter) >= min_anc
                    and cmp_n >= min_anc
                    and tail[ : cmp_n] == shorter[ : cmp_n]
                ):
                    return {
                        "matched": True,
                        "kind": "leading_clipped",
                        "clipped_side": clipped_side,
                        "clipped_chars": skip,
                    }
                if len(shorter) < min_anc and tail == shorter:
                    ratio = len(shorter) / float(len(longer))
                    if len(shorter) >= 6 and (
                        len(shorter) >= 12 or ratio >= 0.60
                    ):
                        return {
                            "matched": True,
                            "kind": "short_overlap",
                            "clipped_side": clipped_side,
                            "clipped_chars": skip,
                        }
            idx = longer.find(shorter)
            if (
                1 <= idx <= max_skip
                and len(shorter) >= 8
                and len(shorter) / float(len(longer)) >= 0.65
            ):
                return {
                    "matched": True,
                    "kind": "short_overlap",
                    "clipped_side": clipped_side,
                    "clipped_chars": idx,
                }

        if (
            max(len(norm_a), len(norm_b)) < min_anc + max_skip
            and abs(len(norm_a) - len(norm_b)) <= max_skip
        ):
            words_s, words_l = shorter.split(), longer.split()
            digits_re = cls.PROMPT_MATCH_RES["digits"]
            if len(words_s) >= 3 and digits_re.findall(
                norm_a
            ) == digits_re.findall(norm_b):
                set_s, set_l = set(words_s), set(words_l)
                if (
                    len(set_s & set_l) / float(max(len(set_s), len(set_l)))
                    >= 0.80
                ):
                    return {
                        "matched": True,
                        "kind": "short_overlap",
                        "clipped_side": clipped_side,
                        "clipped_chars": abs(len(longer) - len(shorter)),
                    }
        return {
            "matched": False,
            "kind": "mismatch",
            "clipped_side": None,
            "clipped_chars": 0,
        }

    @classmethod
    def isRedactedPair(cls, turn_a: "Turn", turn_b: "Turn") -> bool:
        """Return True when exactly one turn carries citation redactions."""
        red_a = cls.hasCitationRedact(turn_a.response.markdown)
        red_b = cls.hasCitationRedact(turn_b.response.markdown)
        return red_a != red_b

    @classmethod
    def _detectBrokenGear(
        cls, raw_a: str, raw_b: str
    ) -> Tuple[Optional[str], int]:
        """Detect a clipped leading gear fragment vs an intact gear tag."""
        lead_re = cls.PROMPT_MATCH_RES["leading_gear"]
        brk_re = cls.PROMPT_MATCH_RES["broken_gear"]
        txt_a = str(raw_a or "").lstrip()
        txt_b = str(raw_b or "").lstrip()
        a_broken = bool(brk_re.match(txt_a)) and not txt_a.startswith("[")
        b_broken = bool(brk_re.match(txt_b)) and not txt_b.startswith("[")
        a_intact = bool(lead_re.match(txt_a))
        b_intact = bool(lead_re.match(txt_b))
        if a_broken and b_intact:
            m_b = lead_re.match(txt_b)
            m_a = brk_re.match(txt_a)
            len_b = len(m_b.group(0).strip()) if m_b else 6
            len_a = len(m_a.group(0).strip()) if m_a else 0
            return "a", max(1, len_b - len_a)
        if b_broken and a_intact:
            m_a = lead_re.match(txt_a)
            m_b = brk_re.match(txt_b)
            len_a = len(m_a.group(0).strip()) if m_a else 6
            len_b = len(m_b.group(0).strip()) if m_b else 0
            return "b", max(1, len_a - len_b)
        return None, 0

    @classmethod
    def shouldUpgradeResp(cls, existing: "Turn", incoming: "Turn") -> bool:
        """Return True iff incoming.response should replace existing safely."""
        inc_chars = cls._charLen(incoming.response)
        ex_chars = cls._charLen(existing.response)
        if inc_chars == 0:
            return False
        if ex_chars == 0:
            return True

        ex_redacted = cls.hasCitationRedact(existing.response.markdown)
        inc_redacted = cls.hasCitationRedact(incoming.response.markdown)

        if inc_redacted and (
            existing.capture_source != cls.CAPTURE_TAKEOUT or not ex_redacted
        ):
            return False

        if existing.capture_source != cls.CAPTURE_TAKEOUT:
            if incoming.capture_source == cls.CAPTURE_TAKEOUT:
                return False
            if ex_redacted and not inc_redacted:
                return existing.response.markdown != incoming.response.markdown
            return False

        if incoming.capture_source != cls.CAPTURE_TAKEOUT:
            return existing.response.markdown != incoming.response.markdown
        if ex_redacted and not inc_redacted:
            return existing.response.markdown != incoming.response.markdown
        return inc_chars > ex_chars

    @classmethod
    def normPromptMatch(
        cls, raw_markdown: str, max_chars: Optional[int] = None
    ) -> str:
        """Normalize prompt Markdown across Takeout HTML and GemX DOM."""
        stripped = cls.stripStamps(raw_markdown)
        unescaped = html.unescape(stripped).replace("\u00a0", " ")
        no_lists = cls.PROMPT_MATCH_RES["list_or_quote"].sub("", unescaped)
        no_ticks = no_lists.replace("\x60", " ")
        words = cls.PROMPT_MATCH_RES["alnum_words"].findall(no_ticks.lower())
        normalized = " ".join(words)
        if max_chars is not None and max_chars > 0:
            return normalized[ : int(max_chars)]
        return normalized

    @classmethod
    def stripStamps(cls, raw_markdown: str) -> str:
        """Strip leading gear tags, protocol KV stamps, and telemetry."""
        text = str(raw_markdown or "").replace("\r\n", "\n")
        text = cls.PROMPT_MATCH_RES["leading_gear"].sub("", text)
        text = cls.PROMPT_MATCH_RES["broken_gear"].sub("", text)
        text = Response.TELEMETRY_LINE_RE.sub("", text)
        text = cls.PROMPT_MATCH_RES["protocol_line"].sub("", text)
        text = cls.PROMPT_MATCH_RES["trailing_protocol"].sub("", text)
        return text.strip()

    @classmethod
    def canPairAsTwins(
        cls,
        cand: "Turn",
        inc: "Turn",
        allow_index_shift: bool = False,
        prefix_chars: int = 160,
    ) -> Optional[Dict[str, Any]]:
        """Return prompt match metadata when cand and inc are logical twins."""
        if cand.turn_id == inc.turn_id:
            return {
                "matched": True,
                "kind": "turn_id",
                "clipped_side": None,
                "clipped_chars": 0,
            }
        if (
            cand.cell_sha256
            and inc.cell_sha256
            and cand.cell_sha256 == inc.cell_sha256
        ):
            return {
                "matched": True,
                "kind": "cell_sha256",
                "clipped_side": None,
                "clipped_chars": 0,
            }

        same_idx = (
            cand.turn_index is not None
            and inc.turn_index is not None
            and cand.turn_index == inc.turn_index
        )
        unindexed = cand.turn_index is None or inc.turn_index is None
        if not allow_index_shift and not (same_idx or unindexed):
            return None

        both_takeout = (
            cand.capture_source == cls.CAPTURE_TAKEOUT
            and inc.capture_source == cls.CAPTURE_TAKEOUT
        )
        cross_origin = (
            (
                (cand.capture_source == cls.CAPTURE_TAKEOUT)
                != (inc.capture_source == cls.CAPTURE_TAKEOUT)
            )
            or (bool(cand.snapshot_ids) != bool(inc.snapshot_ids))
            or ((cand.timestamp_epoch <= 0.0) != (inc.timestamp_epoch <= 0.0))
        )

        if cand.timestamp_epoch > 0.0 and inc.timestamp_epoch > 0.0:
            if both_takeout:
                if not cls.tsMatchCrossFmt(
                    cand.timestamp_epoch, inc.timestamp_epoch
                ):
                    return None
            else:
                delta = abs(cand.timestamp_epoch - inc.timestamp_epoch)
                if (
                    not cross_origin and delta >= cls.SAME_SOURCE_MAX_DT_SEC
                ) or (cross_origin and delta > cls.CROSS_ORIGIN_MAX_DT_SEC):
                    return None

        pm = cls.matchClippedPrompt(
            cand.prompt.markdown, inc.prompt.markdown, prefix_chars=prefix_chars
        )
        if not pm["matched"]:
            return None

        same_real_epoch = cls.tsMatchCrossFmt(
            cand.timestamp_epoch, inc.timestamp_epoch
        )
        div = cls.detectDivergence(cand, inc, prefix_chars=prefix_chars)
        resp_ok = (
            (div is None)
            or (cls._charLen(cand.response) == 0)
            or (cls._charLen(inc.response) == 0)
        )
        min_len = min(
            len(cls.normPromptMatch(cand.prompt.markdown)),
            len(cls.normPromptMatch(inc.prompt.markdown)),
        )

        if same_idx or same_real_epoch:
            ok_kind = pm["kind"] in ("exact", "prefix", "leading_clipped")
            return pm if (ok_kind or resp_ok) else None
        if cross_origin:
            return pm if (min_len >= 28 or (resp_ok and min_len > 0)) else None
        adj_idx = (
            cand.turn_index is not None
            and inc.turn_index is not None
            and abs(cand.turn_index - inc.turn_index) <= 1
        )
        return pm if (resp_ok and (adj_idx or unindexed) and min_len > 0) else None

    @classmethod
    def matchClippedPrompt(
        cls,
        raw_a: str,
        raw_b: str,
        max_clipped_chars: int = 20,
        min_anchor_chars: int = 28,
        prefix_chars: int = 160,
    ) -> Dict[str, Any]:
        """Match normalized prompts allowing dropped leading characters."""
        norm_a = cls.normPromptMatch(raw_a)
        norm_b = cls.normPromptMatch(raw_b)
        if not norm_a and not norm_b:
            if cls.stripStamps(raw_a) == cls.stripStamps(raw_b):
                return {
                    "matched": True,
                    "kind": "empty",
                    "clipped_side": None,
                    "clipped_chars": 0,
                }
            return {
                "matched": False,
                "kind": "mismatch",
                "clipped_side": None,
                "clipped_chars": 0,
            }
        if not norm_a or not norm_b:
            return {
                "matched": False,
                "kind": "mismatch",
                "clipped_side": None,
                "clipped_chars": 0,
            }

        broken_side, broken_chars = cls._detectBrokenGear(raw_a, raw_b)
        eff_prefix = max(int(min_anchor_chars), int(prefix_chars))
        if norm_a == norm_b:
            if broken_side is not None:
                return {
                    "matched": True,
                    "kind": "leading_clipped",
                    "clipped_side": broken_side,
                    "clipped_chars": broken_chars,
                }
            return {
                "matched": True,
                "kind": "exact",
                "clipped_side": None,
                "clipped_chars": 0,
            }

        if (
            min(len(norm_a), len(norm_b)) >= eff_prefix
            and norm_a[ : eff_prefix] == norm_b[ : eff_prefix]
        ):
            if broken_side is not None:
                return {
                    "matched": True,
                    "kind": "leading_clipped",
                    "clipped_side": broken_side,
                    "clipped_chars": broken_chars,
                }
            return {
                "matched": True,
                "kind": "prefix",
                "clipped_side": None,
                "clipped_chars": 0,
            }

        return cls._matchClippedOverlap(
            norm_a,
            norm_b,
            max(1, int(max_clipped_chars)),
            max(8, int(min_anchor_chars)),
            eff_prefix,
        )

    @classmethod
    def selectBestTwin(
        cls,
        candidates: Iterable["Turn"],
        turn: "Turn",
        allow_index_shift: bool = True,
        prefix_chars: int = 160,
    ) -> Tuple[Optional["Turn"], Optional[Dict[str, Any]]]:
        """Return (best_candidate, match_meta) across candidates or None."""
        best_cand: Optional["Turn"] = None
        best_pm: Optional[Dict[str, Any]] = None
        best_rank: Optional[Tuple[int, int, float]] = None

        for cand in candidates:
            pm = cls.canPairAsTwins(
                cand,
                turn,
                allow_index_shift=allow_index_shift,
                prefix_chars=prefix_chars,
            )
            if pm is None:
                continue
            same_idx = (
                cand.turn_index is not None
                and turn.turn_index is not None
                and cand.turn_index == turn.turn_index
            )
            div = cls.detectDivergence(cand, turn, prefix_chars=prefix_chars)
            if cand.cell_sha256 and cand.cell_sha256 == turn.cell_sha256:
                tier = 0
            elif pm["kind"] == "exact" and div is None:
                tier = 1
            elif div is None:
                tier = 2
            elif same_idx:
                tier = 3
            else:
                tier = 4
            idx_dist = (
                abs((cand.turn_index or 0) - (turn.turn_index or 0))
                if (cand.turn_index is not None and turn.turn_index is not None)
                else 0
            )
            ep_dist = (
                abs(cand.timestamp_epoch - turn.timestamp_epoch)
                if (cand.timestamp_epoch > 0.0 and turn.timestamp_epoch > 0.0)
                else 0.0
            )
            rank = (tier, idx_dist, ep_dist)
            if best_rank is None or rank < best_rank:
                best_rank, best_cand, best_pm = rank, cand, pm
        return best_cand, best_pm

    @classmethod
    def detectDivergence(
        cls, turn_a: "Turn", turn_b: "Turn", prefix_chars: int = 160
    ) -> Optional[Dict[str, Any]]:
        """Return conflict dict when same-slot turns diverge materially."""
        p_a = cls.normPromptMatch(turn_a.prompt.markdown)
        p_b = cls.normPromptMatch(turn_b.prompt.markdown)
        p_match = cls.matchClippedPrompt(
            turn_a.prompt.markdown,
            turn_b.prompt.markdown,
            prefix_chars=prefix_chars,
        )
        t_idx = (
            turn_a.turn_index
            if turn_a.turn_index is not None
            else turn_b.turn_index
        )
        sources = sorted({turn_a.capture_source, turn_b.capture_source})

        if not p_match["matched"]:
            return {
                "kind": "prompt_divergence",
                "chat_id": turn_a.chat_id,
                "turn_index": t_idx,
                "sources": sources,
                "existing_chars": cls._charLen(turn_a.prompt),
                "incoming_chars": cls._charLen(turn_b.prompt),
                "detail": (
                    f"Prompt prefix mismatch at turn {t_idx}: "
                    f"{p_a[ : 48]!r} vs {p_b[ : 48]!r}"
                ),
            }

        words_re = cls.PROMPT_MATCH_RES["alnum_words"]
        r_a = words_re.findall(
            html.unescape(cls.stripStamps(turn_a.response.markdown)).lower()
        )
        r_b = words_re.findall(
            html.unescape(cls.stripStamps(turn_b.response.markdown)).lower()
        )
        if len(r_a) < 8 or len(r_b) < 8:
            return None
        set_a, set_b = set(r_a), set(r_b)
        overlap = len(set_a & set_b) / float(
            max(1, min(len(set_a), len(set_b)))
        )
        len_ratio = min(len(r_a), len(r_b)) / float(
            max(1, max(len(r_a), len(r_b)))
        )
        redacted_pair = cls.isRedactedPair(turn_a, turn_b)
        if overlap < 0.45 or (
            not redacted_pair and len_ratio < 0.25 and overlap < 0.70
        ):
            ex_c = cls._charLen(turn_a.response)
            inc_c = cls._charLen(turn_b.response)
            return {
                "kind": "response_divergence",
                "chat_id": turn_a.chat_id,
                "turn_index": t_idx,
                "sources": sources,
                "existing_chars": ex_c,
                "incoming_chars": inc_c,
                "overlap_ratio": round(overlap, 3),
                "detail": (
                    f"Response content diverged at turn {t_idx} "
                    f"(overlap={overlap :.2f}, chars={ex_c} vs {inc_c})"
                ),
            }
        return None

    # Legacy snake_case compatibility aliases.
    has_subsecond_precision = hasSubsecPrecision
    timestamps_match_cross_format = tsMatchCrossFmt
    upgrade_timestamp_precision = upgradeTsPrecision
    strip_fenced_code = stripFencedCode
    has_takeout_citation_redaction = hasCitationRedact
    is_redacted_takeout_pair = isRedactedPair
    should_upgrade_response = shouldUpgradeResp
    normalize_prompt_for_matching = normPromptMatch
    strip_protocol_stamps = stripStamps
    turns_can_pair_as_twins = canPairAsTwins
    prompts_match_with_clipping = matchClippedPrompt
    select_best_twin = selectBestTwin
    detect_content_divergence = detectDivergence
