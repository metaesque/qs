"""Canonical scope mapper, date-series rewriter, and <=48-char title fitter."""

import re
from typing import Any, List, Mapping, Optional, Sequence, Tuple


class TitleNormalizer:
    """Normalizes '<scope>: <outcome>' slugs, '(MMM D)' labels, and bounds."""

    DEFAULT_MAX_CHARS: int = 48
    MONTH_ABBR: Tuple[str, ...] = (
        "", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
    )
    REPO_SCOPES: Tuple[str, ...] = (
        "chelax", "hcip", "metamedia", "qs", "rfq", "audiox", "metafin",
        "hays75", "hcip_sim", "todo", "common", "compactorx", "config",
        "meta", "wmc",
    )
    LIFE_SCOPES: Tuple[str, ...] = (
        "Tax", "Legal", "Travel", "Health", "Ceramics", "Crypto",
        "DnD", "Phil", "Family", "Hardware", "AI", "Chat",
    )
    LEGACY_SCOPE_ALIASES: Mapping[str, str] = {
        "gemx": "chelax", "gemclaw": "chelax", "hip": "hcip",
        "hcip-sim": "hcip_sim", "mm": "metamedia", "metacomm": "rfq",
        "metaudio": "audiox", "metaaudio": "audiox", "finance2": "metafin",
        "metativity": "todo", "metaclaw": "wmc", "philosophy": "Phil",
        "d&d": "DnD",
    }
    SPRINT_PREFIX_MAP: Tuple[Tuple[str, str], ...] = (
        ("hcip_sim", "hcip_sim"), ("hcip-", "hcip"), ("hip-", "hcip"),
        ("hays75", "hays75"), ("qs-", "qs"), ("mm-", "metamedia"),
        ("rfq-", "rfq"), ("metacomm", "rfq"), ("metafin", "metafin"),
        ("metaudio", "audiox"), ("audiox", "audiox"), ("chelax", "chelax"),
        ("gemclaw", "chelax"), ("gemx", "chelax"), ("p2.", "chelax"),
        ("p2-", "chelax"), ("web-core", "common"), ("todo-", "todo"),
    )

    CODE_PREFIX_RE = re.compile(r"^(?:code|proj|repo)/([A-Za-z0-9_.-]+)$", re.I)
    SPRINT_CAND_RE = re.compile(
        r"(?:#\s*)?\bSprint\s+([A-Za-z0-9][A-Za-z0-9_.-]{0,23})"
        r"(?:(\s*[:\u2014-]\s*)(.+))?",
        re.IGNORECASE,
    )
    SERIES_SUFFIX_RE = re.compile(
        r"(?:[\s,\-:/\u2013\u2014]+|\s*\()(?:part|pt\.?)\s*"
        r"(?:#?\d{1,3}|[ivx]{1,5})\s*\)?\s*$",
        re.IGNORECASE,
    )
    DATE_LABEL_END_RE = re.compile(
        r"\s*\((Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+"
        r"([1-9]|[12]\d|3[01])\)\s*$"
    )
    YMD_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
    FILLER_WORDS = frozenset({
        "the", "and", "for", "with", "into", "across", "from", "via",
        "of", "to", "in", "on", "a", "an", "&",
    })

    @classmethod
    def isCanonicalScope(cls, raw_scope: str) -> bool:
        """Return True iff raw_scope matches a canonical repo or life scope."""
        tok = str(raw_scope or "").strip()
        return tok in cls.REPO_SCOPES or tok in cls.LIFE_SCOPES

    @classmethod
    def normScope(cls, raw_scope: Optional[str]) -> Optional[str]:
        """Map a raw, uppercase, or legacy prefix token to canonical scope."""
        tok = str(raw_scope or "").strip().rstrip(":")
        if not tok:
            return None
        m_code = cls.CODE_PREFIX_RE.match(tok)
        if m_code:
            tok = m_code.group(1)
        if tok in cls.REPO_SCOPES or tok in cls.LIFE_SCOPES:
            return tok
        low = tok.lower()
        if low in cls.LEGACY_SCOPE_ALIASES:
            return cls.LEGACY_SCOPE_ALIASES[low]
        if low in cls.REPO_SCOPES:
            return low
        for life in cls.LIFE_SCOPES:
            if low == life.lower():
                return life
        return None

    @classmethod
    def mapSprintPrefix(cls, sprint_id: str) -> Optional[str]:
        """Map a sprint_id prefix to its canonical lowercase repo slug."""
        low = str(sprint_id or "").strip().lower()
        for pfx, target in cls.SPRINT_PREFIX_MAP:
            if low.startswith(pfx):
                return target
        return None

    @classmethod
    def extractSprint(
        cls, text: Optional[str]
    ) -> Tuple[Optional[str], Optional[str]]:
        """Extract verified (sprint_id, headline) while skipping prose nouns."""
        for raw_ln in str(text or "").splitlines():
            m_sp = cls.SPRINT_CAND_RE.search(raw_ln)
            if not m_sp:
                continue
            cand = m_sp.group(1).strip().rstrip(":.,-")
            sep = m_sp.group(2) or ""
            tail = (m_sp.group(3) or "").strip() or None
            if not cand or len(cand) > 16:
                continue
            has_id_char = any(ch.isdigit() or ch in "-_." for ch in cand)
            is_upper_tag = cand.isupper() and 2 <= len(cand) <= 12 and ":" in sep
            if has_id_char or is_upper_tag:
                return cand, tail
        return None, None

    @classmethod
    def splitSeries(cls, raw_text: Optional[str]) -> Tuple[str, bool, Optional[str]]:
        """Strip trailing 'part N' or '(MMM D)' and return (base, had_part, lbl)."""
        txt = re.sub(r"\s+", " ", str(raw_text or "")).strip()
        existing_lbl: Optional[str] = None
        m_dt = cls.DATE_LABEL_END_RE.search(txt)
        if m_dt:
            existing_lbl = f"({m_dt.group(1)} {m_dt.group(2)})"
            txt = txt[: m_dt.start()].strip()
        had_part = False
        while True:
            m_pt = cls.SERIES_SUFFIX_RE.search(txt)
            if not m_pt or m_pt.start() == 0:
                break
            txt = txt[: m_pt.start()].rstrip(" -:,;/(").strip()
            had_part = True
        return txt, had_part, existing_lbl

    @classmethod
    def formatDateLabel(cls, chat_or_ymd: Any) -> Optional[str]:
        """Format earliest chat creation date into a '(MMM D)' series label."""
        ymd = ""
        if isinstance(chat_or_ymd, str):
            ymd = chat_or_ymd.strip()
        elif chat_or_ymd is not None:
            turns = getattr(chat_or_ymd, "turns", None) or ()
            pos_ymds = [
                str(t.timestamp_utc or t.date_ymd or "")[:10]
                for t in turns
                if float(getattr(t, "timestamp_epoch", 0.0) or 0.0) > 0.0
                and cls.YMD_RE.match(str(t.timestamp_utc or t.date_ymd or ""))
            ]
            if pos_ymds:
                ymd = min(pos_ymds)
            elif hasattr(chat_or_ymd, "dateSpanYmd"):
                first_ymd, _last = chat_or_ymd.dateSpanYmd()
                ymd = str(first_ymd or "")
        m_ymd = cls.YMD_RE.match(ymd)
        if not m_ymd:
            return None
        month_num, day_num = int(m_ymd.group(2)), int(m_ymd.group(3))
        if not (1 <= month_num <= 12 and 1 <= day_num <= 31):
            return None
        return f"({cls.MONTH_ABBR[month_num]} {day_num})"

    @classmethod
    def _packWords(cls, tokens: Sequence[str], avail: int) -> str:
        """Join whole tokens within avail chars without mid-word cuts."""
        acc: List[str] = []
        for raw_tok in tokens:
            tok = raw_tok.strip(",;:")
            if not tok:
                continue
            if len(" ".join([*acc, tok])) <= avail:
                acc.append(tok)
                continue
            if not acc and ("-" in tok or "_" in tok):
                sub = ""
                for seg in re.split(r"([-_])", tok):
                    if len(sub) + len(seg) <= avail:
                        sub += seg
                    else:
                        break
                if len(sub.rstrip("-_ ")) >= 3:
                    acc.append(sub.rstrip("-_ "))
            break
        while len(acc) > 1 and acc[-1].lower() in cls.FILLER_WORDS:
            acc.pop()
        return " ".join(acc).rstrip(" -:,.;/")

    @classmethod
    def fitTitle(
        cls,
        scope: str,
        words: Sequence[str],
        sprint_id: Optional[str] = None,
        date_label: Optional[str] = None,
        max_chars: int = DEFAULT_MAX_CHARS,
    ) -> str:
        """Assemble a <=max_chars '<scope>: <outcome> [(MMM D)]' title."""
        eff_scope = cls.normScope(scope) or str(scope).strip() or "Chat"
        prefix = f"{eff_scope}: "
        clean_lbl = str(date_label or "").strip()
        suffix = f" {clean_lbl}" if clean_lbl else ""
        if len(prefix) + len(suffix) + 4 > int(max_chars):
            suffix = ""
        budget = max(4, int(max_chars) - len(prefix) - len(suffix))
        lead = ""
        if (
            sprint_id
            and len(sprint_id) <= 16
            and f"sprint {sprint_id.lower()}" not in " ".join(words).lower()
            and len(f"Sprint {sprint_id}") <= budget
        ):
            lead = f"Sprint {sprint_id}"
        avail = (budget - len(lead) - 1) if (lead and len(lead) + 4 <= budget) else (0 if lead else budget)
        chosen = ""
        if avail > 0:
            chosen = cls._packWords(words, avail)
            if len(" ".join(words)) > avail:
                slim = [w for i, w in enumerate(words) if i == 0 or w.lower() not in cls.FILLER_WORDS]
                slim_packed = cls._packWords(slim or words, avail)
                if len(slim_packed) >= len(chosen):
                    chosen = slim_packed
        body = f"{lead} {chosen}".strip() if (lead and chosen) else (lead or chosen)
        if not body:
            body = "Session" if len("Session") <= budget else "Chat"[:budget]
        return f"{prefix}{body}{suffix}"
