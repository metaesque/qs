"""Deterministic terminal quoted-footer stripper and inline discourse splitter."""

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple


class QuoteStripper:
    """Strips strictly terminal quoted footers while preserving inline quotes."""

    _QUOTE_LINE_RE = re.compile(r"^\s*>")
    _ON_WROTE_RE = re.compile(
        r"^\s*On\s+.{4,240}\s+wrote\s*:\s*$", re.IGNORECASE
    )
    _ON_PREFIX_RE = re.compile(r"^\s*On\s+\S.+", re.IGNORECASE)
    _WROTE_END_RE = re.compile(r".*\bwrote\s*:\s*$", re.IGNORECASE)
    _DIVIDER_RE = re.compile(
        r"^\s*-{2,}\s*(?:Original Message|Forwarded message)\s*-{2,}\s*$",
        re.IGNORECASE,
    )
    _OUTLOOK_FROM_RE = re.compile(r"^\s*From\s*:\s*\S+", re.IGNORECASE)
    _OUTLOOK_HDR_RE = re.compile(
        r"^\s*(?:Sent|Date|To|Cc|Subject)\s*:\s*\S*", re.IGNORECASE
    )
    _MOBILE_SIG_RE = re.compile(
        r"^\s*(?:"
        r"Sent from my (?:iPhone|iPad|Android|Pixel|Samsung|Galaxy|mobile|"
        r"BlackBerry|Windows Phone|Verizon|AT&T)\b.*|"
        r"Sent from (?:Mail for Windows|Yahoo Mail|Proton Mail|Outlook).*|"
        r"Get Outlook for (?:iOS|Android|Mac|Windows).*|"
        r"Sent via .*"
        r")\s*$",
        re.IGNORECASE,
    )
    _SIG_SEP_RE = re.compile(r"^\s*--\s*$")

    @classmethod
    def isQuoteLine(cls, line: str) -> bool:
        """Return True when line starts with an email quote marker '>'."""
        return bool(cls._QUOTE_LINE_RE.match(str(line or "")))

    @classmethod
    def isMobileSig(cls, line: str) -> bool:
        """Return True when line matches a standard trailing mobile signature."""
        return bool(cls._MOBILE_SIG_RE.match(str(line or "")))

    @classmethod
    def isAttribution(cls, lines: Sequence[str], idx: int) -> int:
        """Return 1 or 2 when lines[idx:] is an 'On ... wrote:' header, else 0."""
        total = len(lines)
        if idx < 0 or idx >= total:
            return 0
        line0 = str(lines[idx] or "")
        if cls.isQuoteLine(line0):
            return 0
        if cls._ON_WROTE_RE.match(line0):
            return 1
        if idx + 1 < total and cls._ON_PREFIX_RE.match(line0):
            line1 = str(lines[idx + 1] or "")
            if not cls.isQuoteLine(line1) and cls._WROTE_END_RE.match(line1):
                joined = f"{line0.strip()} {line1.strip()}"
                if len(joined) <= 280 and cls._ON_WROTE_RE.match(joined):
                    return 2
        return 0

    @classmethod
    def isFooterMarker(cls, lines: Sequence[str], idx: int) -> bool:
        """Return True when lines[idx:] opens an Original/Outlook thread block."""
        total = len(lines)
        if idx < 0 or idx >= total:
            return False
        line0 = str(lines[idx] or "")
        if cls.isQuoteLine(line0):
            return False
        if cls._DIVIDER_RE.match(line0):
            return True
        if cls._OUTLOOK_FROM_RE.match(line0):
            hits = 0
            for probe in range(idx + 1, min(total, idx + 6)):
                nxt = str(lines[probe] or "")
                if not nxt.strip():
                    break
                if cls._OUTLOOK_HDR_RE.match(nxt):
                    hits += 1
            return hits >= 2
        return False

    @classmethod
    def _isIgnorableTail(cls, lines: Sequence[str], start: int) -> bool:
        """Return True when lines[start:] has only blanks or mobile signatures."""
        idx = start
        total = len(lines)
        while idx < total:
            ln = str(lines[idx] or "")
            if not ln.strip() or cls.isMobileSig(ln):
                idx += 1
                continue
            if cls._SIG_SEP_RE.match(ln):
                rem = [
                    str(lines[k] or "").strip()
                    for k in range(idx + 1, total)
                    if str(lines[k] or "").strip()
                ]
                if len(rem) <= 2 and all(cls.isMobileSig(r) for r in rem):
                    return True
            return False
        return True

    @classmethod
    def _findQuotedFooterStart(cls, lines: Sequence[str]) -> Optional[int]:
        """Locate earliest line of a strictly terminal quoted '>' footer."""
        total = len(lines)
        end = total - 1
        while end >= 0 and cls._isIgnorableTail(lines, end):
            end -= 1
        if end < 0 or not cls.isQuoteLine(lines[end]):
            return None

        cut = end
        saw_quote = True
        idx = end - 1
        while idx >= 0:
            ln = str(lines[idx] or "")
            if cls.isQuoteLine(ln):
                cut = idx
                saw_quote = True
                idx -= 1
                continue
            if not ln.strip():
                idx -= 1
                continue
            if idx >= 1 and cls.isAttribution(lines, idx - 1) == 2:
                cut = idx - 1
                idx -= 2
                continue
            if cls.isAttribution(lines, idx) == 1:
                cut = idx
                idx -= 1
                continue
            break

        if not saw_quote:
            return None
        return cut

    @classmethod
    def _findDividerFooterStart(cls, lines: Sequence[str]) -> Optional[int]:
        """Locate earliest Original Message or Outlook header block after text."""
        total = len(lines)
        saw_fresh = False
        idx = 0
        while idx < total:
            ln = str(lines[idx] or "")
            if saw_fresh and cls.isFooterMarker(lines, idx):
                return idx
            if ln.strip() and not cls.isQuoteLine(ln):
                attr_len = cls.isAttribution(lines, idx)
                if attr_len > 0:
                    idx += attr_len
                    continue
                saw_fresh = True
            idx += 1
        return None

    @classmethod
    def _hasFreshText(cls, lines: Sequence[str]) -> bool:
        """Return True when lines contain at least one non-quoted content line."""
        idx = 0
        total = len(lines)
        while idx < total:
            ln = str(lines[idx] or "")
            if not ln.strip() or cls.isQuoteLine(ln):
                idx += 1
                continue
            attr_len = cls.isAttribution(lines, idx)
            if attr_len > 0:
                idx += attr_len
                continue
            return True
        return False

    @classmethod
    def stripFooter(cls, text: str) -> Dict[str, Any]:
        """Strip strictly terminal quoted footers while preserving inline quotes."""
        norm = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
        if not norm.strip():
            return {
                "stripped_body": norm.strip(),
                "footer_text": "",
                "footer_stripped_bytes": 0,
                "had_footer": False,
                "had_inline_quotes": False,
            }

        lines = norm.split("\n")
        div_cut = cls._findDividerFooterStart(lines)
        q_cut = cls._findQuotedFooterStart(lines)

        cut: Optional[int] = None
        if div_cut is not None and q_cut is not None:
            cut = min(div_cut, q_cut)
        elif div_cut is not None:
            cut = div_cut
        elif q_cut is not None:
            cut = q_cut

        if cut is not None and cut > 0 and not cls._hasFreshText(lines[:cut]):
            cut = None

        if cut is None:
            stripped = norm.strip()
            footer = ""
        else:
            stripped = "\n".join(lines[:cut]).rstrip()
            footer = "\n".join(lines[cut:]).strip()

        had_inline = any(cls.isQuoteLine(ln) for ln in stripped.split("\n"))
        return {
            "stripped_body": stripped,
            "footer_text": footer,
            "footer_stripped_bytes": len(footer.encode("utf-8")),
            "had_footer": bool(footer),
            "had_inline_quotes": had_inline,
        }

    @staticmethod
    def _cleanQuoteLine(line: str) -> str:
        """Strip one level of leading '>' quote marker and single space."""
        stripped = line.lstrip()
        if stripped.startswith(">"):
            stripped = stripped[1:]
            if stripped.startswith(" "):
                stripped = stripped[1:]
        return stripped

    @classmethod
    def _parseSegments(
        cls, lines: Sequence[str]
    ) -> List[Tuple[str, str]]:
        """Partition stripped lines into ordered ('quote'|'reply', text) blocks."""
        segments: List[Tuple[str, str]] = []
        cur_kind: Optional[str] = None
        buf: List[str] = []

        def flush() -> None:
            nonlocal cur_kind, buf
            if cur_kind is not None:
                joined = "\n".join(buf).strip()
                if joined:
                    segments.append((cur_kind, joined))
            cur_kind = None
            buf = []

        idx = 0
        total = len(lines)
        while idx < total:
            ln = str(lines[idx] or "")
            attr_len = cls.isAttribution(lines, idx)
            if attr_len > 0:
                next_idx = idx + attr_len
                while next_idx < total and not str(lines[next_idx] or "").strip():
                    next_idx += 1
                if next_idx < total and cls.isQuoteLine(lines[next_idx]):
                    flush()
                    idx += attr_len
                    continue
            if cls.isQuoteLine(ln):
                if cur_kind != "quote":
                    flush()
                    cur_kind = "quote"
                buf.append(cls._cleanQuoteLine(ln))
            elif not ln.strip():
                if cur_kind is not None:
                    buf.append("")
            else:
                if cur_kind != "reply":
                    flush()
                    cur_kind = "reply"
                buf.append(ln.rstrip())
            idx += 1
        flush()
        return segments

    @classmethod
    def splitDiscourse(cls, text: str) -> Dict[str, Any]:
        """Strip terminal footer and extract inline (quote, reply) pairs + fresh."""
        res = cls.stripFooter(text)
        stripped = res["stripped_body"]
        if not stripped:
            return {
                **res,
                "inline_pairs": [],
                "fresh_body": "",
                "has_inline_quotes": False,
            }

        segments = cls._parseSegments(stripped.split("\n"))
        inline_pairs: List[Dict[str, str]] = []
        reply_chunks: List[str] = []
        pending_quote: Optional[str] = None

        for kind, content in segments:
            if kind == "quote":
                pending_quote = (
                    f"{pending_quote}\n\n{content}" if pending_quote else content
                )
            else:
                reply_chunks.append(content)
                if pending_quote is not None:
                    inline_pairs.append({
                        "quote_text": pending_quote,
                        "reply_text": content,
                    })
                    pending_quote = None

        fresh_body = "\n\n".join(c for c in reply_chunks if c).strip()
        return {
            **res,
            "inline_pairs": inline_pairs,
            "fresh_body": fresh_body,
            "has_inline_quotes": bool(inline_pairs),
        }
