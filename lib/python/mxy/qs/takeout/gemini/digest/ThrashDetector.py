"""Incremental sprint ghost-draft, duplicate-chip, and wasted-token detector."""

import json
from pathlib import Path
import re
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .DigestBundler import DigestBundler
from .FailureDigestor import FailureDigestor
from .ForensicPacker import ForensicPacker
from .SprintEpisodeLedger import SprintEpisodeLedger
from .ThrashEraScorer import ThrashEraScorer
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import takeout  # ProgressReporter

_FENCE_LINE_RE = re.compile(r"^(?:\x60{3,}|~{3,})")
_SIZE_BADGE_RE = re.compile(r"\s*\(\d+(?:\.\d+)?\s*(?:B|KB|MB|GB)\)\s*$", re.IGNORECASE)
_CHIP_DUP_NAME_RE = re.compile(r"^(.+?)\s*\(([1-9]\d*)\)(\.[A-Za-z0-9_.-]{1,16})?$")
_CHIP_DUP_LINE_RE = re.compile(
    r"^(?:-\s*Attached\s+pack:\s*)?"
    r"([A-Za-z0-9][A-Za-z0-9_.-]*\s*\([1-9]\d*\)\.[A-Za-z0-9]{1,12})"
    r"(?:\s*\(\d+(?:\.\d+)?\s*(?:B|KB|MB|GB)\))?\s*$", re.IGNORECASE
)
_PAD_DUP_FILE_RE = re.compile(
    r"\[WMC-FILE-PAD\b[^\]]*\bfile="
    r"([A-Za-z0-9][A-Za-z0-9_.-]*\s*\([1-9]\d*\)\.[A-Za-z0-9]{1,12})"
)
_REPAIR_BANNER_RE = re.compile(
    r"(?:SPRINT\s+AUTOMATED\s+(?:\d+-ROUND\s+)?TRACEBACK\s+REPAIR"
    r"|SPRINT\s+SYNTAX\s*/\s*SCHEMA\s+QUARANTINE" r"|MODE\s+B\s+422\s+QUARANTINE"
    r"|QUARANTINE\s+(?:SELF-HEAL|AUTO-REPAIR|REPAIR)" r"|SEND\s+ERROR\s+TO\s+FIX"
    r"|RETRYING\s+ABORTED" r"|^-\s*Quarantine\s+Error:\s*422\b)", re.IGNORECASE | re.MULTILINE
)
_REPAIR_BATCH_RE = re.compile(
    r"(?:TRACEBACK\s+REPAIR|QUARANTINE(?:\s+SELF-HEAL|\s+AUTO-REPAIR|\s+REPAIR)?"
    r"|RETRYING\s+ABORTED|SEND\s+ERROR\s+TO\s+FIX)" r"[^\n]*?\bBATCH\s+([A-Za-z0-9_.-]+)",
    re.IGNORECASE
)
_ABORT_RETRY_RE = re.compile(r"\bRETRYING\s+ABORTED\b", re.IGNORECASE)
_DISCOVERY_422_RE = re.compile(
    r"(?:\[(?:[A-Z0-9_]*_)?(?:DISCOVERY|PROBE|READ)(?:_[A-Z0-9_]+)?\]"
    r"|mid-batch\s+\[(?:READ|PROBE)\]|pipe-free\s+\[?PROBE\]?)", re.IGNORECASE
)
_SPRINT_422_RE = re.compile(
    r"(?:Invalid\s+\[SPRINT\]|\[SPRINT_[A-Z0-9_]+\]|JSONDecodeError)", re.IGNORECASE
)
_BRACKET_TAG_RE = re.compile(r"\[([A-Z][A-Z0-9]*_[A-Z0-9_]{2,58})\]")
_BENIGN_TAGS = frozenset({
    "SPRINT_UPDATE", "RECORDS_JSONL", "SPRINT_ISSUES_JSONL",
    "WMC_KV", "WMC_FILE_PAD", "WMC_BLOCK_RECEIPTS", "OO_HEADROOM",
})
_REAL_FAILURE_RE = re.compile(
    r"(?:^E\||Traceback \(most recent call last\):|^\s*File \"[^\"]+\", line \d+"
    r"|^(?:FAIL|ERROR):\s+\S+|^(?:[A-Za-z_.]*(?:Error|Exception)):"
    r"|Quarantine\s+Error\b|\b422\b|\bHTTP[/\s-]*409\b|\b409\s+Conflict\b"
    r"|\bERR_ASSERTION\b|^not ok \d+|\[FAIL\])", re.IGNORECASE | re.MULTILINE
)
_POST_GATE_RE = re.compile(
    r"(?:STAGE[-\s]*4\s+(?:FINAL|HOST)\b"
    r"|FINAL\s+(?:WORKSPACE|ALL)\s+GATE\s+(?:PASSED|VERIFIED|COMPLETE)"
    r"|SPRINT\s+COMPLETED\b|HOST\s+ACTIONS?\s+VERIFIED)", re.IGNORECASE
)
_PLATFORM_ERR_RE = re.compile(
    r"(?:something\s+went\s+wrong|an\s+error\s+occurred"
    r"|please\s+try\s+again\s+later|temporarily\s+unavailable"
    r"|rate\s+limit\s+exceeded|quota\s+exceeded|too\s+many\s+requests"
    r"|(?:hit|reached|exceeded)\s+(?:your|the)\s+" r"(?:usage|message|rate|quota|thinking)?\s*limit"
    r"|stream(?:ing)?\s+(?:was\s+)?interrupted|failed\s+to\s+generate)", re.IGNORECASE
)
_CANNED_REFUSAL_RE = re.compile(
    r"(?:\bI\s+(?:cannot|can't|am\s+unable\s+to)\s+"
    r"(?:fulfill|assist|help|complete|comply|provide|process|generate)\b"
    r"|\bI'm\s+(?:sorry,?\s+(?:but\s+)?)?(?:unable\s+to|not\s+able\s+to)\s+"
    r"(?:fulfill|assist|help|complete|comply|provide|generate)\b"
    r"|\bI'm\s+sorry,?\s+(?:but\s+)?I\s+(?:cannot|can't)\b"
    r"|\bagainst\s+my\s+safety\s+guidelines\b"
    r"|\bas\s+an\s+AI\s+language\s+model,?\s+I\s+(?:cannot|can't)\b)", re.IGNORECASE
)


class ThrashDetector:
    """Detects sprint ghost repairs, duplicate chips, errors, and token waste."""

    SCHEMA_VERSION = 2
    LEDGER_FILENAME = "sprint_thrash_ledger.jsonl"
    PARETO_FILENAME = "sprint_thrash_pareto.md"
    MAX_CANNED_CHARS = 900

    @classmethod
    def ledgerPath(cls, paths: Any) -> Path:
        """Return canonical qs/data/bundles/sprint_thrash_ledger.jsonl path."""
        return paths.bundlesDir() / cls.LEDGER_FILENAME

    @classmethod
    def paretoPath(cls, paths: Any) -> Path:
        """Return canonical qs/data/bundles/sprint_thrash_pareto.md path."""
        return paths.bundlesDir() / cls.PARETO_FILENAME

    @staticmethod
    def _extractChannels(resp: Any) -> set[str]:
        """Extract Mode B channel tags from metadata and response text."""
        chans = {
            str(c).upper()
            for c in (getattr(resp, "capture_channels", None) or ())
            if str(c).strip()
        }
        r_md = str(getattr(resp, "markdown", "") or "")
        for raw_ln in r_md.splitlines():
            m_tag = re.match(
                r"^\[(FILE|PATCH|APPEND|READ|PROBE|SPRINT_UPDATE|SPRINT|MEM|EXEC|ATTACH)"
                r"(?::[^\]]+)?\](?:\s+\S.*)?$", raw_ln.strip(), re.IGNORECASE
            )
            if m_tag:
                chans.add(m_tag.group(1).upper())
        return chans

    @staticmethod
    def _turnTokens(turn: Any) -> int:
        """Resolve total tokens for one Turn from stored fields or estimator."""
        tot = getattr(turn, "total_tokens", None)
        if tot is not None and int(tot) > 0:
            return int(tot)
        parts = [
            getattr(turn, "prompt_tokens", None),
            getattr(turn, "thinking_tokens", None),
            getattr(turn, "response_tokens", None),
        ]
        if any(p is not None and int(p) > 0 for p in parts):
            return sum(max(0, int(p or 0)) for p in parts)
        p_md = str(getattr(getattr(turn, "prompt", None), "markdown", "") or "")
        t_md = str(getattr(turn, "thinking_markdown", "") or "")
        r_md = str(getattr(getattr(turn, "response", None), "markdown", "") or "")
        p_tok = getattr(getattr(turn, "prompt", None), "token_count", None)
        r_tok = getattr(getattr(turn, "response", None), "token_count", None)
        if p_tok is not None or r_tok is not None:
            t_est = DigestBundler.estimateTokens(t_md) if t_md else 0
            return (
                (int(p_tok) if p_tok is not None else DigestBundler.estimateTokens(p_md))
                + t_est
                + (int(r_tok) if r_tok is not None else DigestBundler.estimateTokens(r_md))
            )
        blob = "\n".join(x for x in (p_md, t_md, r_md) if x)
        return DigestBundler.estimateTokens(blob) if blob else 0

    @staticmethod
    def _fmtTok(count: int) -> str:
        """Format an integer token count into a compact <=8-char ASCII label."""
        return ThrashEraScorer.fmtTok(count)

    @classmethod
    def detectDupChips(cls, turn: Any) -> List[str]:
        """Return deduplicated '(1)'/'(2)' duplicate attachment chip labels."""
        found: List[str] = []
        prompt_obj = getattr(turn, "prompt", None)
        for att in getattr(prompt_obj, "attachments", None) or ():
            dup_idx = getattr(att, "dup_index", None)
            candidates = (
                getattr(att, "display_name", ""),
                getattr(att, "logical_name", ""),
                getattr(att, "resolved_filename", ""),
                getattr(att, "href", ""),
            )
            matched_lbl: Optional[str] = None
            for raw_name in candidates:
                clean = _SIZE_BADGE_RE.sub("", str(raw_name or "").strip())
                leaf = clean.rsplit("/", 1)[-1]
                m_dup = _CHIP_DUP_NAME_RE.match(leaf)
                if m_dup:
                    ext = m_dup.group(3) or ""
                    matched_lbl = f"{m_dup.group(1).strip()} ({m_dup.group(2)}){ext}"
                    break
            if matched_lbl is None and dup_idx is not None and int(dup_idx) >= 1:
                base = _SIZE_BADGE_RE.sub(
                    "", str(candidates[0] or candidates[1] or "attachment").strip()
                )
                matched_lbl = f"{base} ({int(dup_idx)})"
            if matched_lbl and matched_lbl not in found:
                found.append(matched_lbl)
        p_md = str(getattr(prompt_obj, "markdown", "") or "")
        in_fence = False
        for raw_ln in p_md.splitlines():
            s = raw_ln.strip()
            if _FENCE_LINE_RE.match(s):
                in_fence = not in_fence
                continue
            if in_fence or not s:
                continue
            m_ln = _CHIP_DUP_LINE_RE.match(s)
            if m_ln and m_ln.group(1) not in found:
                found.append(m_ln.group(1))
            for pad_hit in _PAD_DUP_FILE_RE.findall(s):
                if pad_hit not in found:
                    found.append(pad_hit)
        return found

    @classmethod
    def detectCannedError(cls, turn: Any) -> Optional[str]:
        """Classify empty, halt, platform-error, or refusal turns."""
        resp = getattr(turn, "response", None)
        r_md = str(getattr(resp, "markdown", "") or "").strip()
        chans = cls._extractChannels(resp)
        if not r_md and not chans:
            return "EMPTY_RESPONSE"
        first_ln = r_md.splitlines()[0].strip() if r_md else ""
        writes_or_plan = {"FILE", "PATCH", "APPEND", "SPRINT"}
        if not (chans & writes_or_plan) and (
            first_ln.startswith("HARD STOP") or first_ln == "COMPACTED"
        ):
            return "EFFORT_OR_COMPACT_HALT"
        if chans or len(r_md) > cls.MAX_CANNED_CHARS:
            return None
        if _PLATFORM_ERR_RE.search(r_md):
            return "PLATFORM_ERROR"
        if _CANNED_REFUSAL_RE.search(r_md):
            return "CANNED_REFUSAL"
        return None

    @staticmethod
    def _extractRepairBatch(prompt_md: str) -> Optional[str]:
        """Extract target batch_id from an automated repair header banner."""
        m_rep = _REPAIR_BATCH_RE.search(prompt_md or "")
        if not m_rep:
            return None
        tok = m_rep.group(1).strip().rstrip(":.,;)")
        return tok if tok else None

    @staticmethod
    def _hasFailurePayload(prompt_md: str) -> bool:
        """Return True when a repair prompt carries an error or 422 tag."""
        body = "\n".join(
            ln for ln in (prompt_md or "").splitlines() if not _REPAIR_BANNER_RE.search(ln)
        )
        if (
            _REAL_FAILURE_RE.search(body)
            or _SPRINT_422_RE.search(body)
            or _DISCOVERY_422_RE.search(body)
            or re.search(r"(?:\b[A-Za-z_.]*(?:Error|Exception)\b|\bInvalid\s+\[[A-Z_]+\])", body)
        ):
            return True
        return any(tag not in _BENIGN_TAGS for tag in _BRACKET_TAG_RE.findall(body))

    @staticmethod
    def _normPromptSig(prompt_md: str) -> str:
        """Normalize prompt whitespace and strip KV trailers for twin checks."""
        kept = [
            ln.strip() for ln in (prompt_md or "").splitlines()
            if ln.strip() and not ln.lstrip().startswith(("[WMC-KV", "[WMC-FILE-PAD"))
        ]
        return re.sub(r"\s+", " ", " ".join(kept))

    @classmethod
    def detectGhostRepair(
        cls, prev_turn: Optional[Any], cur_turn: Any, active_batch_id: Optional[str] = None,
        completed_epoch: Optional[float] = None, saw_post_gate: bool = False
    ) -> Optional[str]:
        """Return ghost-repair subtype when a repair prompt is spurious."""
        p_md = str(getattr(getattr(cur_turn, "prompt", None), "markdown", "") or "")
        if not _REPAIR_BANNER_RE.search(p_md):
            return None
        rep_bid = cls._extractRepairBatch(p_md)
        if rep_bid and active_batch_id and rep_bid.lower() != active_batch_id.lower():
            return "STALE_BATCH_GHOST"
        t_ep = float(getattr(cur_turn, "timestamp_epoch", 0.0) or 0.0)
        if saw_post_gate or (
            completed_epoch is not None and t_ep > completed_epoch + 1.0
        ):
            return "POST_COMPLETION_GHOST"
        if prev_turn is None:
            return "ORPHAN_FIRST_TURN_GHOST"
        prev_resp = getattr(prev_turn, "response", None)
        p_chans = cls._extractChannels(prev_resp)
        writes = {"FILE", "PATCH", "APPEND"}
        if (p_chans & {"READ", "PROBE"}) and not (p_chans & writes):
            if not _DISCOVERY_422_RE.search(p_md):
                return "POST_DISCOVERY_GHOST"
        if "SPRINT" in p_chans and not (p_chans & writes):
            if not _SPRINT_422_RE.search(p_md):
                return "POST_BLUEPRINT_GHOST"
        prev_settled = (
            bool(p_chans & (writes | {"SPRINT", "SPRINT_UPDATE"}))
            and "[UNCLOSED/ABORTED]" not in FailureDigestor.summarizeModeB(prev_resp)
            and cls.detectCannedError(prev_turn) is None
        )
        if _ABORT_RETRY_RE.search(p_md) and prev_settled:
            return "SETTLED_ABORT_GHOST"
        prev_p_md = str(getattr(getattr(prev_turn, "prompt", None), "markdown", "") or "")
        if prev_settled and _REPAIR_BANNER_RE.search(prev_p_md):
            if cls._normPromptSig(p_md) == cls._normPromptSig(prev_p_md):
                return "DUP_REPAIR_GHOST"
        if not cls._hasFailurePayload(p_md):
            return "PASSING_GATE_GHOST"
        return None

    @classmethod
    def _recordTurnThrash(
        cls, t_idx: int, turn: Any, t_tok: int, ghost_sig: Optional[str], dup_chips: Sequence[str],
        canned_sig: Optional[str], is_std_repair: bool,
        causes: Dict[Tuple[str, str], Dict[str, int]], flagged: List[Dict[str, Any]]
    ) -> None:
        """Accumulate per-cause turn/token hits and append flagged turn detail."""
        cats: List[str] = []
        sigs: List[str] = []
        pairs: List[Tuple[str, str]] = []
        if ghost_sig:
            pairs.append(("GHOST_REPAIR", ghost_sig))
        if dup_chips:
            pairs.append(("DUP_CHIP", "DUP_CHIP_RETRY"))
        if canned_sig:
            pairs.append(("CANNED_ERROR", canned_sig))
        if is_std_repair:
            pairs.append(("STD_REPAIR", "TRACEBACK_OR_422_REPAIR"))
        for cat, sig in pairs:
            cats.append(cat)
            sigs.append(sig)
            bucket = causes.setdefault((cat, sig), {"turns": 0, "tokens": 0})
            bucket["turns"] += 1
            bucket["tokens"] += t_tok
        if pairs:
            flagged.append({
                "turn_index": t_idx,
                "categories": cats,
                "signals": sigs,
                "tokens": t_tok,
                "dup_chips": list(dup_chips),
            })

    @classmethod
    def _scanTurnWindow(
        cls, active_turns: Sequence[Any], comp_ep: Optional[float]
    ) -> Dict[str, Any]:
        """Scan active sprint turns and tally thrash and token totals."""
        keys = (
            "total_tokens", "wasted_repair_turns", "wasted_repair_tokens",
            "pure_thrash_turns", "pure_thrash_tokens", "ghost_repair_turns",
            "ghost_repair_tokens", "dup_chip_turns", "dup_chip_count",
            "dup_chip_tokens", "canned_error_turns", "canned_error_tokens",
            "std_repair_turns", "std_repair_tokens",
        )
        t = {k: 0 for k in keys}
        causes: Dict[Tuple[str, str], Dict[str, int]] = {}
        flagged: List[Dict[str, Any]] = []
        active_bid: Optional[str] = None
        saw_gate = False
        prev_turn: Optional[Any] = None
        for pos, turn in enumerate(active_turns, start=1):
            t_idx = int(turn.turn_index) if getattr(turn, "turn_index", None) is not None else pos
            p_md = str(getattr(getattr(turn, "prompt", None), "markdown", "") or "")
            t_tok = cls._turnTokens(turn)
            t["total_tokens"] += t_tok
            ghost = cls.detectGhostRepair(prev_turn, turn, active_bid, comp_ep, saw_gate)
            chips = cls.detectDupChips(turn)
            canned = cls.detectCannedError(turn)
            is_rep = bool(_REPAIR_BANNER_RE.search(p_md))
            std_rep = bool(is_rep and ghost is None)
            for cond, k_t, k_tok in (
                (bool(ghost), "ghost_repair_turns", "ghost_repair_tokens"),
                (bool(chips), "dup_chip_turns", "dup_chip_tokens"),
                (bool(canned), "canned_error_turns", "canned_error_tokens"),
                (std_rep, "std_repair_turns", "std_repair_tokens"),
                (bool(ghost or chips or canned), "pure_thrash_turns", "pure_thrash_tokens"),
                (bool(ghost or chips or canned or std_rep), "wasted_repair_turns", "wasted_repair_tokens"),
            ):
                if cond:
                    t[k_t] += 1
                    t[k_tok] += t_tok
            t["dup_chip_count"] += len(chips)
            cls._recordTurnThrash(t_idx, turn, t_tok, ghost, chips, canned, std_rep, causes, flagged)
            m_batch = FailureDigestor._BATCH_HDR_RE.search(p_md)
            active_bid = m_batch.group(1).strip() if m_batch else active_bid
            saw_gate = True if (not is_rep and _POST_GATE_RE.search(p_md)) else saw_gate
            prev_turn = turn
        cause_rows = [
            {"category": k[0], "signal": k[1], "turns": v["turns"], "tokens": v["tokens"]}
            for k, v in sorted(causes.items())
        ]
        return {**t, "causes": cause_rows, "flagged_turns": flagged}

    @classmethod
    def analyzeChat(
        cls, chat: Any, ledger: Optional[Mapping[str, Any]] = None, source_sig: str = ""
    ) -> Dict[str, Any]:
        """Analyze one sprint Chat for ghost repairs, chips, era, and waste."""
        ledger_map = ledger or {}
        setup_t = ForensicPacker._countSetupTurns(chat.turns)
        _, b_specs = FailureDigestor._renderSetupSection(chat.turns, setup_t)
        comp_raw = ledger_map.get("completed_at")
        comp_ep = FailureDigestor._parseTsEpoch(comp_raw)
        active_turns, _ = FailureDigestor.splitPostSprintTurns(
            chat.turns, setup_t, b_specs, completed_at=comp_raw
        )
        sid = str(ledger_map.get("sprint_id") or "").strip() or ForensicPacker._inferChatSprintId(chat)
        eng_ver = ThrashEraScorer.resolveVersion(chat, ledger_map)
        _, end_ymd = chat.dateSpanYmd()
        tally = cls._scanTurnWindow(active_turns, comp_ep)
        tot_tok, w_tok = tally["total_tokens"], tally["wasted_repair_tokens"]
        w_pct = round((w_tok * 100.0) / float(max(1, tot_tok)), 2) if tot_tok > 0 else 0.0
        return {
            "schema_version": cls.SCHEMA_VERSION, "source_sig": source_sig,
            "engine_version": eng_ver, "era_bucket": ThrashEraScorer.classifyEra(eng_ver),
            "sprint_id": sid.replace("\x60", ""), "chat_id": str(chat.chat_id),
            "date_ymd": end_ymd or "0000-00-00",
            "status": str(ledger_map.get("status") or "ARCHIVED").replace("\x60", ""),
            "active_turns": len(active_turns), "wasted_token_pct": w_pct, **tally,
        }

    @classmethod
    def loadLedger(
        cls, paths: Any, ledger_path: Optional[Path] = None
    ) -> List[Dict[str, Any]]:
        """Load persisted per-sprint thrash dictionaries from JSONL ledger."""
        target = Path(ledger_path) if ledger_path is not None else cls.ledgerPath(paths)
        if not target.is_file():
            return []
        rows: List[Dict[str, Any]] = []
        try:
            for raw_ln in target.read_text(encoding="utf-8").splitlines():
                s = raw_ln.strip()
                if not s:
                    continue
                obj = json.loads(s)
                if isinstance(obj, Mapping) and obj.get("chat_id"):
                    rows.append(dict(obj))
        except (OSError, ValueError, TypeError):
            return []
        return rows

    @classmethod
    def _hydrateMissing(
        cls,
        paths: Any,
        sprint_cids: Sequence[str],
        miss_ids: Sequence[str],
        existing: Mapping[str, Dict[str, Any]],
        ledger_by_cid: Mapping[str, Dict[str, Any]],
        sigs: Mapping[str, str],
        account: Optional[str],
        rep: Any,
        headers_by_cid: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
    ) -> Tuple[List[Dict[str, Any]], int, int]:
        """Hydrate uncached sprint chats at bounded cadence and merge rows."""
        miss_set = set(miss_ids)
        miss_total = len(miss_ids)
        hydrated_map: Dict[str, Any] = {}
        if miss_total > 0:
            chunk_sz = 1 if miss_total <= 8 else max(4, (miss_total + 5) // 6)
            done = 0
            for start in range(0, miss_total, chunk_sz):
                chunk = list(miss_ids[start : start + chunk_sz])
                hydrated_map.update(
                    ForensicPacker._hydrateTargets(
                        paths, chunk, account, headers_by_cid=headers_by_cid
                    )
                )
                done += len(chunk)
                if rep is not None:
                    rep.emitStep(
                        "thrash",
                        f"Scanning sprint thrash ({chunk[-1][ : 8]})",
                        current=done,
                        total=miss_total,
                        every=1,
                    )
        merged: List[Dict[str, Any]] = []
        reused_cnt = hydrated_cnt = 0
        for cid in sprint_cids:
            if cid not in miss_set:
                merged.append(existing[cid])
                reused_cnt += 1
                continue
            chat = hydrated_map.get(cid)
            if chat is None:
                continue
            hydrated_cnt += 1
            merged.append(
                cls.analyzeChat(chat, ledger=ledger_by_cid.get(cid), source_sig=sigs[cid])
            )
        return merged, reused_cnt, hydrated_cnt

    @classmethod
    def syncLedger(
        cls, paths: Any, account: Optional[str] = None, ledger_path: Optional[Path] = None,
        force: bool = False, clock_fn: Callable[[], float] = time.perf_counter, progress: Any = None,
    ) -> Dict[str, Any]:
        """Incrementally scan sprint chats and upsert sprint_thrash_ledger.jsonl."""
        t0 = clock_fn()
        rep = takeout.ProgressReporter.coerce(progress, use_scoped_default=False)
        target = Path(ledger_path) if ledger_path is not None else cls.ledgerPath(paths)
        existing = (
            {}
            if force
            else {str(r["chat_id"]).lower(): r for r in cls.loadLedger(paths, target) if r.get("chat_id")}
        )
        sprint_cids, ledger_by_cid, sigs, headers_by_cid = (
            SprintEpisodeLedger._discoverSprintTargets(paths, account=account, progress=rep)
        )
        ThrashEraScorer.enrichTargets(paths, ledger_by_cid, sigs)
        miss_ids = [
            cid for cid in sprint_cids
            if cid not in existing
            or existing[cid].get("source_sig") != sigs[cid]
            or existing[cid].get("schema_version") != cls.SCHEMA_VERSION
        ]
        merged, reused_cnt, hydrated_cnt = cls._hydrateMissing(
            paths, sprint_cids, miss_ids, existing, ledger_by_cid,
            sigs, account, rep, headers_by_cid=headers_by_cid,
        )
        merged.sort(
            key=lambda r: (
                str(r.get("date_ymd") or ""), str(r.get("sprint_id") or ""), str(r.get("chat_id") or "")
            )
        )
        ledger_rel = paths.lexicalRel(target)
        if miss_ids or not target.is_file() or len(existing) != len(sprint_cids):
            target.parent.mkdir(parents=True, exist_ok=True)
            payload = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in merged)
            workspace.AtomicFileWriter.write_text_atomic(target, payload)
        elapsed_ms = round(max(0.0, (clock_fn() - t0) * 1000.0), 2)
        return {
            "sprint_count": len(sprint_cids), "reused_sprints": reused_cnt,
            "hydrated_sprints": hydrated_cnt, "elapsed_ms": elapsed_ms,
            "ledger_path": str(target), "ledger_rel_path": ledger_rel, "rows": merged,
        }

    @staticmethod
    def _buildCauseRows(
        causes: Mapping[Tuple[str, str], Dict[str, int]], total_tokens: int
    ) -> List[Dict[str, Any]]:
        """Rank thrash and repair causes by descending wasted tokens."""
        return ThrashEraScorer.buildCauseRows(causes, total_tokens)

    @classmethod
    def summarizeThrash(cls, rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """Aggregate sprint thrash counts, era scorecard, and Pareto rows."""
        return ThrashEraScorer.summarizeThrash(rows)

    @classmethod
    def renderPareto(
        cls, summary: Mapping[str, Any], top_n: int = 8, elapsed_ms: Optional[float] = None
    ) -> str:
        """Render <=80-column zero-backtick Sprint Thrash Pareto tables."""
        return ThrashEraScorer.renderPareto(summary, top_n=top_n, elapsed_ms=elapsed_ms)

    @classmethod
    def _renderTopSprints(cls, top_rows: Sequence[Mapping[str, Any]]) -> List[str]:
        """Render <=80-column top offending sprints subtable lines."""
        return ThrashEraScorer.renderTopSprints(top_rows)

    @classmethod
    def runAudit(
        cls,
        paths: Any,
        account: Optional[str] = None,
        output_path: Optional[str | Path] = None,
        force: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Sync sprint thrash ledger, compile <=80-col Pareto report, and save."""
        rep = takeout.ProgressReporter.coerce(progress, use_scoped_default=False)
        sync_res = cls.syncLedger(
            paths=paths, account=account, force=force, progress=rep
        )
        summary = cls.summarizeThrash(sync_res["rows"])
        pareto_md = cls.renderPareto(summary, elapsed_ms=sync_res["elapsed_ms"])
        out_file = (
            Path(output_path).expanduser().resolve()
            if output_path is not None
            else cls.paretoPath(paths).resolve()
        )
        out_rel = paths.lexicalRel(out_file)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        workspace.AtomicFileWriter.write_text_atomic(out_file, pareto_md)
        return {
            "sprint_count": sync_res["sprint_count"],
            "reused_sprints": sync_res["reused_sprints"],
            "hydrated_sprints": sync_res["hydrated_sprints"],
            "elapsed_ms": sync_res["elapsed_ms"],
            "ledger_path": sync_res["ledger_path"],
            "ledger_rel_path": sync_res["ledger_rel_path"],
            "output_path": str(out_file),
            "output_rel_path": out_rel,
            "summary": summary,
            "pareto_markdown": pareto_md,
        }


def _bindThrashAliases() -> None:
    """Bind legacy snake_case method descriptors onto ThrashDetector."""
    for alias, target in (
        ("ledger_path", "ledgerPath"),
        ("pareto_path", "paretoPath"),
        ("detect_dup_chips", "detectDupChips"),
        ("detect_canned_error", "detectCannedError"),
        ("detect_ghost_repair", "detectGhostRepair"),
        ("analyze_chat", "analyzeChat"),
        ("load_ledger", "loadLedger"),
        ("sync_ledger", "syncLedger"),
        ("summarize_thrash", "summarizeThrash"),
        ("render_pareto", "renderPareto"),
        ("run_audit", "runAudit"),
    ):
        setattr(ThrashDetector, alias, ThrashDetector.__dict__[target])


_bindThrashAliases()
