"""Compact failure-mode forensic digestor and velocity scorecard renderer."""

import datetime
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .TierAuditAnalyzer import TierAuditAnalyzer
from mxy.core import workspace  # AtomicFileWriter
def _isGhostReplayTurn(kept: Sequence[Any], cur_turn: Any) -> bool:
    """Return True when cur_turn is a 0.0s duplicate mirror-replay of a kept turn."""
    if not kept:
        return False
    p_sha = str(getattr(cur_turn.prompt, "sha256", "") or "")
    p_md = " ".join(str(getattr(cur_turn.prompt, "markdown", "") or "").split())
    r_md = " ".join(str(getattr(cur_turn.response, "markdown", "") or "").split())
    cur_ep = float(getattr(cur_turn, "timestamp_epoch", 0.0) or 0.0)
    w_raw = getattr(cur_turn, "turn_wall_ms", getattr(cur_turn, "turnWallMs", None))
    w_ms = w_raw() if callable(w_raw) else w_raw
    zero_wall = w_ms is not None and int(w_ms) == 0
    for prev in reversed(kept):
        prev_sha = str(getattr(prev.prompt, "sha256", "") or "")
        if not ((p_sha and prev_sha and p_sha == prev_sha) or (p_md and p_md == " ".join(str(getattr(prev.prompt, "markdown", "") or "").split()))):
            continue
        prev_ep = float(getattr(prev, "timestamp_epoch", 0.0) or 0.0)
        if not ((cur_ep > 0.0 and prev_ep > 0.0 and abs(cur_ep - prev_ep) <= 0.05) or zero_wall):
            continue
        if not r_md or r_md == " ".join(str(getattr(prev.response, "markdown", "") or "").split()):
            return True
    return False
def _countChatBaseBatchesFn(active_turns: Sequence[Any], setup_turns: int, batch_re: Any, cont_re: Any) -> int:
    """Count distinct executed base batches in active_turns excluding split children."""
    start, split_children = max(0, min(int(setup_turns or 0), len(active_turns))), set()
    for turn in active_turns:
        for m_u in re.finditer(r"\[SPRINT_UPDATE\]\s*(\{.*?\})\s*\[/SPRINT_UPDATE\]", str(getattr(turn.response, "markdown", "") or ""), re.DOTALL):
            try:
                u_obj = json.loads(m_u.group(1))
            except (ValueError, TypeError):
                continue
            if isinstance(u_obj, Mapping):
                split_children.update(str(b["id"]).strip().lower() for b in (u_obj.get("insert_batches") or u_obj.get("batches") or ()) if isinstance(b, Mapping) and b.get("id"))
    base_ids, fallback_cnt = [], 0
    for turn in active_turns[start:]:
        p_md = str(getattr(turn.prompt, "markdown", "") or "")
        m_b = batch_re.search(p_md)
        if m_b:
            bid = m_b.group(1).strip().lower()
            if bid not in split_children and bid not in base_ids:
                base_ids.append(bid)
        elif not cont_re.search(p_md):
            fallback_cnt += 1
    return len(base_ids) if base_ids else fallback_cnt
def _formatTimingSummaryFn(metrics_rows: Sequence[Mapping[str, Any]]) -> str:
    """Render aggregate active-exec, wall-clock, and stopwatch summary bullet."""
    act_rows = [r for r in metrics_rows if r.get("active_exec_min") is not None]
    tot_act = sum(float(r["active_exec_min"]) for r in act_rows)
    act_txt = f"{tot_act :.2f}m total ({tot_act / float(len(act_rows)) :.2f}m avg across {len(act_rows)}/{len(metrics_rows)})" if act_rows else "n/a"
    timed = [r for r in metrics_rows if r.get("wall_clock_min") is not None]
    tot_min = sum(float(r["wall_clock_min"]) for r in timed)
    timed_b = sum(int(r.get("chat_base_batches") or r.get("planned_batches") or 0) for r in timed)
    wall_txt = f"{tot_min :.2f}m total ({tot_min / float(len(timed)) :.2f}m avg across {len(timed)}/{len(metrics_rows)})" if timed else "n/a"
    batch_txt = f"{(tot_min * 60.0) / float(max(1, timed_b)) :.1f}s" if timed else "n/a"
    sw_rows = [r for r in metrics_rows if int(r.get("stopwatch_turns") or 0) > 0]
    if not sw_rows:
        sw_txt = "0 turns"
    else:
        sw_parts = [f"{sum(int(r['stopwatch_turns']) for r in sw_rows)} turns"]
        for key, label in (("avg_ttft_ms", "ttft"), ("avg_stream_ms", "stream"), ("avg_turn_wall_ms", "wall")):
            valid = [(int(r[key]), max(1, int(r["stopwatch_turns"]))) for r in sw_rows if r.get(key) is not None]
            if valid:
                sw_parts.append(f"avg {label} {int(round(sum(v * w for v, w in valid) / float(sum(w for _, w in valid))))}ms")
        wall_sums = [float(r["total_turn_wall_sec"]) for r in sw_rows if r.get("total_turn_wall_sec") is not None]
        sw_txt = " / ".join([*sw_parts, *([f"sum {sum(wall_sums) :.1f}s"] if wall_sums else [])])
    return f"- Active Exec Velocity: {act_txt} | Wall-Clock Velocity: {wall_txt} | Avg Sec/Batch: {batch_txt} | Stopwatch Timing: {sw_txt}"

_BATCH_ORD_RE = re.compile(
    r"AUTO-SPRINT\s+BATCH\s+[A-Za-z0-9_.-]+\s*\((\d+)/(\d+)\)", re.IGNORECASE
)
_POST_SPRINT_RE = re.compile(
    r"(?:STAGE[-\s]*4\s+(?:FINAL|HOST)\b|FINAL\s+(?:WORKSPACE|ALL)\s+GATE\s+(?:PASSED|VERIFIED|COMPLETE)"
    r"|SPRINT\s+COMPLETED\b|HOST\s+ACTIONS?\s+VERIFIED)",
    re.IGNORECASE,
)


class FailureDigestor:
    """Renders sprint forensic digests, 1-shot receipts, and velocity tables."""

    DIGEST_FILENAME = "failure_digest.md"

    MAX_IDLE_GAP_SEC = 900.0

    @staticmethod
    def _parseTsEpoch(raw_val: Any) -> Optional[float]:
        """Parse an ISO-8601 timestamp or positive epoch into UTC seconds."""
        text = "" if (raw_val is None or isinstance(raw_val, bool)) else str(raw_val).strip()
        if not text:
            return None
        try:
            num = float(raw_val if isinstance(raw_val, (int, float)) else text)
            return (num / 1000.0 if num > 1e11 else num) if num > 0.0 else None
        except ValueError:
            try:
                dt = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
                return (dt if dt.tzinfo else dt.replace(tzinfo=datetime.timezone.utc)).timestamp()
            except ValueError:
                return None

    @staticmethod
    def _cleanPlainLine(text: str) -> str:
        """Normalize text to a backtick-free and em-dash-free single line."""
        cleaned = str(text or "").replace("\x60", "").replace("\u2014", "-")
        return re.sub(r"\s+", " ", cleaned).strip()

    @staticmethod
    def _collapseBlankLines(lines: Sequence[str]) -> str:
        """Collapse runs of multiple blank lines into single blank lines."""
        collapsed, prev_blank = [], False
        for ln in lines:
            is_blank = not ln.strip()
            if not (is_blank and prev_blank):
                collapsed.append("" if is_blank else ln)
            prev_blank = is_blank
        return "\n".join(collapsed).strip()

    @classmethod
    def _trimLongErrorFence(cls, fence_buf: Sequence[str]) -> List[str]:
        """Trim >45-line test runner logs down to failing frames and context."""
        if len(fence_buf) <= 45:
            return list(fence_buf)
        keep = {k for i, ln in enumerate(fence_buf) if cls._ERROR_SIGNAL_RE.search(ln) for k in range(max(0, i - 2), min(len(fence_buf), i + 8))}
        if not keep or len(keep) >= len(fence_buf) - 5:
            return [*fence_buf[ : 20], f"  [... {len(fence_buf) - 40} log lines omitted ...]", *fence_buf[-20 : ]]
        trimmed = [fence_buf[i] for i in sorted(keep)[ : 42]]
        return [*trimmed, f"  [... {len(fence_buf) - len(trimmed)} non-error log lines omitted ...]"] if len(fence_buf) > len(trimmed) else trimmed

    @classmethod
    def _formatContractBullet(cls, raw_ln: str, seen_logs: Dict[str, int], turn_idx: int, count: int) -> Optional[str]:
        """Keep at most 8 top-level file headroom lines and deduplicate repeats."""
        if raw_ln.startswith("  ") or count >= 8:
            return None
        trimmed = raw_ln.split(" | imports:", 1)[0].split(" | patch symbols:", 1)[0].split(" | callers:", 1)[0].rstrip().replace("\x60", "")
        sig = "contract:" + hashlib.sha1(trimmed.encode("utf-8")).hexdigest()[ : 12]
        if seen_logs.get(sig) is not None and seen_logs[sig] != turn_idx:
            return None
        seen_logs[sig] = turn_idx
        return trimmed[ : 160]

    @classmethod
    def extractManifest(cls, response_md: str) -> Tuple[List[str], List[Dict[str, Any]]]:
        """Extract Blueprint bullets before fence and batch roster from SPRINT."""
        bullets, batches, in_fence = [], [], False
        for raw_ln in (response_md or "").splitlines():
            s = raw_ln.strip()
            if re.match(r"^(?:\x60{3,}|~{3,})", s):
                in_fence = not in_fence
            elif not in_fence and s and not cls._SKIP_LINE_RE.match(s) and not cls._CHIP_LINE_RE.match(s):
                bullets.append(raw_ln.rstrip().replace("\x60", "").replace("\u2014", "-"))
        m_sp = cls._SPRINT_BLOCK_RE.search(response_md or "")
        if m_sp:
            try:
                parsed = json.loads(m_sp.group(1))
                for it in (parsed.get("batches") or ()) if isinstance(parsed, Mapping) else ():
                    if isinstance(it, Mapping):
                        row = {"id": str(it.get("id") or "").strip(), "title": cls._cleanPlainLine(str(it.get("title") or it.get("name") or "")), "gear": str(it.get("gear") or "MED").strip().upper(), "expected_files": [str(f) for f in (it.get("expected_files") or ())], **{k: str(it[k]).strip() for k in ("model", "tier") if it.get(k)}}
                        batches.append(row)
            except (ValueError, TypeError):
                pass
        return bullets, batches

    @classmethod
    def _formatChannelBlock(cls, tag: str, arg: str, body_lines: Sequence[str], closed: bool = True) -> List[str]:
        """Format one Mode B block into bounded READ/PROBE or a 1-line receipt."""
        if tag in ("READ", "PROBE"):
            hdr, ftr = (f"[{tag}:{arg}]", f"[/{tag}:{arg}]") if arg else (f"[{tag}]", f"[/{tag}]")
            return [hdr, *body_lines[ : 24], f"# [... {len(body_lines) - 24} more {tag} lines omitted ...]", ftr] if len(body_lines) > 28 else [hdr, *body_lines, ftr]
        joined = "\n".join(body_lines)
        n_ln, n_b, clean_arg, sfx = len(body_lines), len(joined.encode("utf-8")), cls._cleanPlainLine(arg), ("" if closed else " [UNCLOSED/ABORTED]")
        if tag == "FILE":
            syms = list(dict.fromkeys(cls._TOP_SYM_RE.findall(joined)))[ : 5]
            sym_sfx = f" | symbols: {', '.join(syms)}" if syms else ""
            return [f"- [FILE RECEIPT{sfx}] {clean_arg} ({n_ln} lines, {n_b :,} B){sym_sfx}"]
        if tag == "PATCH":
            hunks = [cls._cleanPlainLine(ln) for ln in body_lines if ln.lstrip().startswith("@@ ")]
            return [f"- [PATCH RECEIPT{sfx}] {clean_arg} ({len(hunks) or 1} hunk(s): {', '.join(hunks[ : 6]) or 'json/raw ops'} | {n_ln} lines)"]
        if tag == "APPEND":
            return [f"- [APPEND RECEIPT{sfx}] {clean_arg} ({n_ln} lines, {n_b :,} B)"]
        if tag == "SPRINT_UPDATE":
            try:
                obj = json.loads(joined)
                ins = [str(b.get("id") or "") for b in (obj.get("insert_batches") or obj.get("batches") or ()) if isinstance(b, Mapping)]
                reason = cls._cleanPlainLine(str(obj.get("reason") or ""))[ : 120] or "n/a"
                return [f"- [SPRINT_UPDATE RECEIPT{sfx}] op={cls._cleanPlainLine(str(obj.get('op') or 'unknown'))} | batches={','.join(ins) or 'none'} | reason={reason}"]
            except (ValueError, TypeError):
                return [f"- [SPRINT_UPDATE MALFORMED{sfx}] {cls._cleanPlainLine(joined)[ : 140]}"]
        return [f"- [{tag} RECEIPT{sfx}] ({n_ln} lines, {n_b :,} B)"]

    @classmethod
    def _summarizeFenceLines(cls, fence_buf: Sequence[str]) -> List[str]:
        """Parse Mode B channel spans inside a fenced block into receipts."""
        rendered, saw_ch, cur_tag, cur_arg, cur_body = [], False, None, "", []
        for ln in fence_buf:
            s = ln.strip()
            if cur_tag is None:
                m_tag = cls._MODE_B_TAG_RE.match(s)
                if m_tag:
                    saw_ch, cur_tag, cur_arg, cur_body = True, m_tag.group(1).upper(), (m_tag.group(2) or "").strip(), []
            elif s.upper().startswith(f"[/{cur_tag}") and s.endswith("]"):
                rendered.extend(cls._formatChannelBlock(cur_tag, cur_arg, cur_body, closed=True))
                cur_tag = None
            else:
                cur_body.append(ln)
        if cur_tag is not None:
            rendered.extend(cls._formatChannelBlock(cur_tag, cur_arg, cur_body, closed=False))
        return rendered if saw_ch else ([ln.replace("\x60", "") for ln in fence_buf] if len(fence_buf) <= 14 else [f"- [Code block omitted: {len(fence_buf)} lines]"])

    @staticmethod
    def _capAssistantProse(lines: Sequence[str]) -> List[str]:
        """Keep all receipts and discovery blocks while capping long prose essays."""
        out, prose_cnt, omitted, in_disc = [], 0, 0, False
        for ln in lines:
            s = ln.strip()
            in_disc = True if s.startswith(("[READ", "[PROBE")) else in_disc
            if in_disc or not s or s.startswith(("- [", "# [", "[/READ", "[/PROBE")):
                out.append(ln)
                in_disc = False if s.startswith(("[/READ", "[/PROBE")) else in_disc
            elif prose_cnt < 12:
                prose_cnt += 1
                out.append((ln[ : 237] + "...") if len(ln) > 240 else ln)
            else:
                omitted += 1
        return [*out, f"- [... {omitted} triage prose lines omitted ...]"] if omitted else out

    @classmethod
    def summarizeModeB(cls, response: Any) -> str:
        """Keep root-cause bullets and READ/PROBE blocks with 1-line receipts."""
        out, fence_buf, marker, in_tag = [], [], None, None
        for raw_ln in str(getattr(response, "markdown", response) or "").splitlines():
            s = raw_ln.strip()
            if marker is None:
                if cls._SKIP_LINE_RE.match(s) or cls._CHIP_LINE_RE.match(s):
                    continue
                m_unf, m_open = cls._MODE_B_TAG_RE.match(s), re.match(r"^(\x60{3,}|~{3,})", s)
                if m_unf:
                    marker, fence_buf, in_tag = "\x00" + m_unf.group(1).upper(), [raw_ln.rstrip()], None
                elif m_open:
                    marker, fence_buf, in_tag = m_open.group(1)[0] * len(m_open.group(1)), [], None
                else:
                    out.append(raw_ln.rstrip().replace("\x60", "").replace("\u2014", "-"))
            elif marker.startswith("\x00"):
                fence_buf.append(raw_ln.rstrip())
                if s.upper().startswith(f"[/{marker[1 : ]}") and s.endswith("]"):
                    out.extend(cls._summarizeFenceLines(fence_buf))
                    marker = None
            else:
                m_t = cls._MODE_B_TAG_RE.match(s) if in_tag is None else None
                in_tag = m_t.group(1).upper() if m_t else (None if (in_tag and s.upper().startswith(f"[/{in_tag}") and s.endswith("]")) else in_tag)
                if in_tag is None and len(s) >= len(marker) and s.startswith(marker) and not s.strip(marker[0]):
                    out.extend(cls._summarizeFenceLines(fence_buf))
                    marker = None
                else:
                    fence_buf.append(raw_ln.rstrip())
        if marker is not None and fence_buf:
            out.extend(cls._summarizeFenceLines(fence_buf))
        return cls._collapseBlankLines(cls._capAssistantProse(out))

    @classmethod
    def _dedupErrorBlock(cls, block_lines: Sequence[str], seen_logs: Dict[str, int], turn_idx: int) -> List[str]:
        """Deduplicate repeated multi-line traceback blocks across repair turns."""
        if len(block_lines) < 3:
            return list(block_lines)
        norm = re.sub(r"(?:/private)?/(?:var/folders|tmp)/\S+", "/TMP", re.sub(r"\bline \d+\b|:\d+(?::\d+)?\b", ":#", "\n".join(ln.strip() for ln in block_lines if ln.strip())))
        digest = hashlib.sha1(norm.encode("utf-8")).hexdigest()[ : 16]
        if seen_logs.get(digest) is not None and seen_logs[digest] != turn_idx:
            return [f"[Duplicate error log omitted - identical to Turn {seen_logs[digest]} ({len(block_lines)} lines)]"]
        seen_logs[digest] = turn_idx
        return list(block_lines)

    @classmethod
    def _renderDiagFence(cls, fence_buf: Sequence[str], is_slice: bool, seen_logs: Dict[str, int], turn_idx: int, fence_lang: str = "") -> List[str]:
        """Render or collapse a fenced block inside a diagnostic prompt."""
        if any(cls._MODE_B_TAG_RE.match(fl.strip()) for fl in fence_buf):
            return cls._summarizeFenceLines(fence_buf)
        if fence_buf and fence_buf[0].lstrip().startswith("# METACLAW "):
            return [f"  [Attached pack body omitted: {len(fence_buf)} lines]"]
        has_tb = any(fl.lstrip().startswith(("Traceback (most recent call last):", "E|")) for fl in fence_buf)
        if is_slice or (cls._CODE_LANG_RE.match(fence_lang) and not has_tb):
            return [f"  [Hydrated slice body omitted: {len(fence_buf)} lines]"]
        if any(cls._ERROR_SIGNAL_RE.search(fl) for fl in fence_buf):
            return cls._dedupErrorBlock(cls._trimLongErrorFence(fence_buf), seen_logs, turn_idx)
        return list(fence_buf) if len(fence_buf) <= 14 else [f"  [Non-error log block omitted: {len(fence_buf)} lines]"]

    @classmethod
    def _flushErrRun(cls, out: List[str], err_run: List[str], seen_logs: Dict[str, int], turn_idx: int) -> None:
        """Flush buffered inline traceback lines with normalized deduplication."""
        if err_run:
            out.extend(cls._dedupErrorBlock(err_run, seen_logs, turn_idx))
            err_run.clear()

    @classmethod
    def _stepDiagFence(
        cls, raw_ln: str, stripped: str, marker: str, lang: str, is_slice: bool,
        skip_sec: bool, fence_buf: List[str], out: List[str], seen_logs: Dict[str, int], turn_idx: int,
    ) -> Optional[str]:
        """Consume one fenced or unfenced Mode B line inside a diagnostic prompt."""
        if marker.startswith("\x00"):
            fence_buf.append(raw_ln.rstrip())
            if stripped.upper().startswith(f"[/{marker[1 : ]}") and stripped.endswith("]"):
                out.extend(cls._summarizeFenceLines(fence_buf))
                return None
            return marker
        if len(stripped) >= len(marker) and stripped.startswith(marker) and not stripped.strip(marker[0]):
            rendered = cls._renderDiagFence(fence_buf, is_slice, seen_logs, turn_idx, lang)
            if not skip_sec or any(cls._ERROR_SIGNAL_RE.search(x) for x in fence_buf):
                out.extend(rendered)
            return None
        fence_buf.append(raw_ln.rstrip())
        return marker

    @staticmethod
    def _filterDiagLine(clean_ln: str, stripped: str, seen_logs: Dict[str, int], turn_idx: int) -> Optional[str]:
        """Deduplicate repeated slice headers and trim oversized prompt lines."""
        if stripped.lower().startswith("#### extracted failing slice"):
            sig = "slice:" + hashlib.sha1(stripped.encode("utf-8")).hexdigest()[ : 12]
            if seen_logs.get(sig) is not None and seen_logs[sig] != turn_idx:
                return None
            seen_logs[sig] = turn_idx
        return (clean_ln[ : 237] + "...") if len(clean_ln) > 240 else clean_ln

    @classmethod
    def cleanDiagPrompt(cls, raw_prompt: str, seen_logs: Dict[str, int], turn_idx: int) -> str:
        """Strip sprint boilerplate and slices while keeping failure signals."""
        out, err_run, fence_buf = [], [], []
        fence_marker, fence_lang = None, ""
        is_slice = skip_sec = in_contract = skip_exp = False
        c_cnt = 0
        for raw_ln in (raw_prompt or "").splitlines():
            stripped = raw_ln.strip()
            if fence_marker is not None:
                fence_marker = cls._stepDiagFence(raw_ln, stripped, fence_marker, fence_lang, is_slice, skip_sec, fence_buf, out, seen_logs, turn_idx)
                continue
            if stripped.startswith("- Required expected_files for Batch"):
                skip_exp = True
                continue
            if skip_exp and re.match(r"^-\s+[A-Za-z0-9_./-]+$", stripped):
                continue
            skip_exp = False
            if cls._SKIP_LINE_RE.match(stripped) or cls._CHIP_LINE_RE.match(stripped) or stripped.startswith("# METACLAW "):
                cls._flushErrRun(out, err_run, seen_logs, turn_idx)
                continue
            m_unf = cls._MODE_B_TAG_RE.match(stripped)
            if m_unf and m_unf.group(1).upper() not in ("READ", "PROBE"):
                cls._flushErrRun(out, err_run, seen_logs, turn_idx)
                fence_marker, fence_lang, fence_buf, is_slice = "\x00" + m_unf.group(1).upper(), "", [raw_ln.rstrip()], False
                continue
            if re.match(r"^#{1,4}\s+", stripped) and not cls._SLICE_HDR_RE.match(stripped):
                cls._flushErrRun(out, err_run, seen_logs, turn_idx)
                skip_sec, in_contract, c_cnt = bool(cls._BOILERPLATE_HDR_RE.match(stripped)), ("PRE-BATCH MECHANICAL CONTRACT" in stripped.upper()), 0
                if not skip_sec:
                    out.append(raw_ln.rstrip().replace("\x60", "").replace("\u2014", "-"))
                continue
            is_err = stripped.startswith(("E|", "Traceback (most recent call last):", 'File "', "FAIL:", "ERROR:")) or bool(re.match(r"^-\s*Quarantine\s+Error\b", stripped, re.IGNORECASE))
            m_open = re.match(r"^(\x60{3,}|~{3,})\s*(\S*)", stripped)
            if skip_sec and (is_err or cls._SLICE_HDR_RE.match(stripped)):
                skip_sec = False
            if m_open:
                cls._flushErrRun(out, err_run, seen_logs, turn_idx)
                tok, last_ne = m_open.group(1), next((x.strip() for x in reversed(out) if x.strip()), "")
                fence_marker, fence_lang, fence_buf, is_slice = tok[0] * len(tok), m_open.group(2) or "", [], bool(cls._SLICE_HDR_RE.match(last_ne))
            elif skip_sec:
                continue
            elif in_contract and stripped.startswith("- "):
                c_ln = cls._formatContractBullet(raw_ln, seen_logs, turn_idx, c_cnt)
                if c_ln is not None:
                    out.append(c_ln)
                    c_cnt += 1
            elif is_err or (bool(err_run) and (stripped.startswith(('File "', "at ", "^", "E|")) or bool(re.match(r"^[A-Za-z_.]*(?:Error|Exception):", stripped)) or (raw_ln.startswith("    ") and not stripped.startswith("- ")))):
                err_run.append(raw_ln.rstrip())
            else:
                cls._flushErrRun(out, err_run, seen_logs, turn_idx)
                kept = cls._filterDiagLine(raw_ln.rstrip().replace("\x60", "").replace("\u2014", "-"), stripped, seen_logs, turn_idx)
                if kept is not None:
                    out.append(kept)
        if fence_marker is not None and fence_buf:
            out.extend(cls._renderDiagFence(fence_buf, is_slice, seen_logs, turn_idx, fence_lang))
        cls._flushErrRun(out, err_run, seen_logs, turn_idx)
        return cls._collapseBlankLines(out)

    @classmethod
    def _isOneShotTurns(cls, t_list: Sequence[Tuple[int, Any]]) -> bool:
        """Return True when a 1-turn batch episode settled cleanly without splits."""
        if len(t_list) != 1:
            return False
        _, only_turn = t_list[0]
        p_txt = only_turn.prompt.markdown or ""
        r_txt = (only_turn.response.markdown or "").strip()
        chans = {str(c).upper() for c in (only_turn.response.capture_channels or ())}
        if not r_txt or r_txt.startswith(("COMPACTED", "HARD STOP")) or (chans & {"SPRINT_UPDATE", "READ", "PROBE"}):
            return False
        if cls._CONT_HDR_RE.search(p_txt) or "[UNCLOSED/ABORTED]" in cls.summarizeModeB(only_turn.response):
            return False
        return True if cls._BATCH_HDR_RE.search(p_txt) else not bool(cls._ERROR_SIGNAL_RE.search(p_txt))

    @classmethod
    def stripGhostTurns(cls, turns: Sequence[Any]) -> Tuple[List[Any], List[Tuple[int, Any]]]:
        """Exclude deduplicated 0.0s mirror ghost-replay turns from turns."""
        clean, ghosts = [], []
        for idx, turn in enumerate(turns, start=1):
            (ghosts.append((idx, turn)) if _isGhostReplayTurn(clean, turn) else clean.append(turn))
        return clean, ghosts

    @classmethod
    def _countChatBaseBatches(cls, active_turns: Sequence[Any], setup_turns: int) -> int:
        """Count distinct executed base batches in active_turns excluding split children."""
        return _countChatBaseBatchesFn(active_turns, setup_turns, cls._BATCH_HDR_RE, cls._CONT_HDR_RE)

    @classmethod
    def splitPostSprintTurns(
        cls, turns: Sequence[Any], setup_turns: int, batch_specs: Sequence[Mapping[str, Any]] = (), completed_at: Any = None
    ) -> Tuple[List[Any], List[Tuple[int, Any]]]:
        """Split turns into (active_sprint_turns, trailing_post_sprint_qa_turns)."""
        start = max(0, min(int(setup_turns or 0), len(turns)))
        comp_ep, expected = cls._parseTsEpoch(completed_at), len(batch_specs)
        has_auto = any(cls._BATCH_HDR_RE.search(turns[i].prompt.markdown or "") for i in range(start, len(turns)))
        seen_ids: List[str] = []
        reached_final = prev_settled = False
        last_chans: set = set()
        for idx in range(start, len(turns)):
            turn = turns[idx]
            p_md, r_md = (turn.prompt.markdown or ""), (turn.response.markdown or "").strip()
            chans = {str(c).upper() for c in (turn.response.capture_channels or ())}
            m_batch = cls._BATCH_HDR_RE.search(p_md)
            is_auto = bool(cls._CONT_HDR_RE.search(p_md) or (last_chans & {"READ", "PROBE"}))
            is_err = is_auto or bool(cls._ERROR_SIGNAL_RE.search(p_md))
            has_later = any(cls._BATCH_HDR_RE.search(turns[j].prompt.markdown or "") or cls._CONT_HDR_RE.search(turns[j].prompt.markdown or "") for j in range(idx, len(turns)))
            if idx > start and not m_batch and not has_later:
                t_ep = float(getattr(turn, "timestamp_epoch", 0.0) or 0.0)
                after_comp = comp_ep is not None and t_ep > comp_ep + 1.0 and not is_auto
                stage4 = bool(_POST_SPRINT_RE.search(p_md)) and not is_err and not (chans & {"FILE", "PATCH", "APPEND", "SPRINT_UPDATE"})
                all_seen = reached_final or (expected > 0 and len(seen_ids) >= expected) or (expected == 0 and has_auto and bool(seen_ids))
                qa_done = prev_settled and all_seen and not is_err and not (chans & {"FILE", "PATCH", "APPEND", "SPRINT", "SPRINT_UPDATE", "READ", "PROBE"})
                if after_comp or stage4 or qa_done:
                    return list(turns[ : idx]), [(j + 1, turns[j]) for j in range(idx, len(turns))]
            if m_batch:
                bid = m_batch.group(1).strip().lower()
                if bid not in seen_ids:
                    seen_ids.append(bid)
                m_ord = _BATCH_ORD_RE.search(p_md)
                if m_ord:
                    expected = max(expected, int(m_ord.group(2)))
                    reached_final = reached_final or (int(m_ord.group(1)) >= int(m_ord.group(2)))
            elif not is_err:
                seen_ids.append(f"#{len(seen_ids) + 1}")
            if "SPRINT_UPDATE" in chans:
                m_u = re.search(r"\[SPRINT_UPDATE\]\s*(\{.*?\})\s*\[/SPRINT_UPDATE\]", r_md, re.DOTALL)
                try:
                    u_obj = json.loads(m_u.group(1)) if m_u else {}
                except (ValueError, TypeError):
                    u_obj = {}
                ins = (u_obj.get("insert_batches") or u_obj.get("batches") or ()) if isinstance(u_obj, Mapping) else ()
                if isinstance(ins, list) and ins:
                    expected += len(ins)
                    reached_final = False
            last_chans = chans
            prev_settled = bool(r_md) and not r_md.startswith(("COMPACTED", "HARD STOP")) and not (chans & {"READ", "PROBE", "SPRINT_UPDATE"})
        return list(turns), []

    @classmethod
    def computeActiveExec(
        cls, turns: Sequence[Any], started_at: Any = None, completed_at: Any = None, max_idle_gap_sec: float = MAX_IDLE_GAP_SEC
    ) -> Optional[float]:
        """Sum turn stopwatches or cap uninstrumented inter-turn idle gaps <=15m."""
        if not turns:
            return None
        cap, start_ep, end_ep = max(1.0, float(max_idle_gap_sec)), cls._parseTsEpoch(started_at), cls._parseTsEpoch(completed_at)
        total_sec, has_timing = 0.0, False
        for idx, turn in enumerate(turns):
            w_raw = getattr(turn, "turn_wall_ms", getattr(turn, "turnWallMs", None))
            w_ms = w_raw() if callable(w_raw) else w_raw
            if w_ms is not None and int(w_ms) > 0:
                total_sec, has_timing = total_sec + (float(w_ms) / 1000.0), True
                continue
            cur_ep = float(getattr(turn, "timestamp_epoch", 0.0) or 0.0)
            prev_ep = float(getattr(turns[idx - 1], "timestamp_epoch", 0.0) or 0.0) if idx > 0 else (start_ep or 0.0)
            if cur_ep > 0.0 and prev_ep > 0.0 and cur_ep > prev_ep:
                total_sec, has_timing = total_sec + min(cap, cur_ep - prev_ep), True
        if not has_timing and start_ep is not None and end_ep is not None and end_ep >= start_ep:
            total_sec, has_timing = min(cap * max(1, len(turns)), end_ep - start_ep), True
        return round(total_sec, 2) if has_timing else None

    @classmethod
    def partitionEpisodes(
        cls, turns: Sequence[Any], setup_turns: int, batch_specs: Sequence[Mapping[str, Any]],
        completed_at: Any = None, ledger: Optional[Mapping[str, Any]] = None,
        engine_version: str = "", tier_cfg: Optional[Mapping[str, Any]] = None, sprint_kind: str = "",
    ) -> List[Dict[str, Any]]:
        """Group active post-setup sprint turns into enriched batch episodes."""
        clean_turns, _ = cls.stripGhostTurns(turns)
        active_turns, _ = cls.splitPostSprintTurns(clean_turns, setup_turns, batch_specs, completed_at=completed_at)
        spec_by_id = {str(s.get("id") or "").lower(): s for s in batch_specs if s.get("id")}
        has_auto = any(cls._BATCH_HDR_RE.search(active_turns[i].prompt.markdown or "") for i in range(setup_turns, len(active_turns)))
        episodes, spec_cursor = [], 0
        for idx in range(setup_turns, len(active_turns)):
            turn, p_md = active_turns[idx], (active_turns[idx].prompt.markdown or "")
            channels = {str(c).upper() for c in (turn.response.capture_channels or ())}
            m_batch = cls._BATCH_HDR_RE.search(p_md)
            same_b = bool(episodes and m_batch and m_batch.group(1).strip().lower() == episodes[-1]["batch_id"].lower())
            is_follow = bool(cls._CONT_HDR_RE.search(p_md) or cls._ERROR_SIGNAL_RE.search(p_md) or (episodes and (episodes[-1]["last_channels"] & {"READ", "PROBE"})) or has_auto)
            if not (episodes and (same_b or (not m_batch and is_follow))):
                matched: Mapping[str, Any] = {}
                if m_batch:
                    b_id = m_batch.group(1).strip()
                    matched = spec_by_id.get(b_id.lower(), {})
                    b_title = cls._cleanPlainLine(m_batch.group(2) or matched.get("title") or "")
                elif spec_cursor < len(batch_specs):
                    matched = batch_specs[spec_cursor]
                    spec_cursor += 1
                    b_id, b_title = str(matched.get("id") or f"B{len(episodes) + 1}"), cls._cleanPlainLine(str(matched.get("title") or ""))
                else:
                    b_id, b_title = f"B{len(episodes) + 1}", ""
                episodes.append({"batch_id": b_id, "title": b_title, "gear": turn.prompt.prompt_gear or str(matched.get("gear") or "MED"), "turns": [], "last_channels": set(), "_spec": matched})
                if m_batch and spec_cursor < len(batch_specs) and str(batch_specs[spec_cursor].get("id") or "").lower() == b_id.lower():
                    spec_cursor += 1
            episodes[-1]["turns"].append((idx + 1, turn))
            episodes[-1]["last_channels"] = channels
        return [TierAuditAnalyzer.enrichEpisode({**ep, "one_shot": cls._isOneShotTurns(ep["turns"])}, ep.pop("_spec", None), tier_cfg=tier_cfg, engine_version=engine_version, sprint_kind=sprint_kind, ledger=ledger) for ep in episodes]

    @classmethod
    def formatOneShot(cls, episode: Mapping[str, Any]) -> str:
        """Render a single-line [PASS 1-SHOT] receipt for a clean 1-turn batch."""
        turn_num, turn = episode["turns"][0]
        raw_files = list(turn.response.emitted_files or ()) or TierAuditAnalyzer._extractWriteTargets(getattr(turn.response, "markdown", "") or "")
        files = [cls._cleanPlainLine(f) for f in raw_files]
        files_txt = (", ".join(files[ : 4]) + (f" (+{len(files) - 4} more)" if len(files) > 4 else "")) if files else "verified"
        w_raw = getattr(turn, "turn_wall_ms", getattr(turn, "turnWallMs", None))
        wall_ms = w_raw() if callable(w_raw) else w_raw
        sw_txt = f" | Wall={wall_ms / 1000.0 :.1f}s" if wall_ms is not None else ""
        title_txt = f": {episode['title']}" if episode.get("title") else ""
        return f"- [PASS 1-SHOT] Turn {turn_num} | Batch {episode['batch_id']}{title_txt} | Gear={episode['gear']}{sw_txt} | Files: {files_txt}"

    @classmethod
    def _renderSetupSection(cls, turns: Sequence[Any], setup_turns: int) -> Tuple[List[str], List[Dict[str, Any]]]:
        """Render compact Turn 1..setup_turns Recon/Blueprint lines and roster."""
        if setup_turns <= 0:
            return [], []
        lines, batch_specs = ["", "## Setup & Blueprint"], []
        for idx in range(min(setup_turns, len(turns))):
            t_obj = turns[idx]
            if "SPRINT" in {str(c).upper() for c in (t_obj.response.capture_channels or ())}:
                bullets, batch_specs = cls.extractManifest(t_obj.response.markdown)
                lines.append(f"### Turn {idx + 1} Blueprint")
                skip_bp = False
                for b_ln in bullets:
                    s_ln = b_ln.strip()
                    skip_bp = bool(cls._BOILERPLATE_HDR_RE.match(s_ln)) if re.match(r"^#{1,4}\s+", s_ln) else skip_bp
                    if not skip_bp and not s_ln.startswith("|"):
                        lines.append((b_ln[ : 217] + "...") if len(b_ln) > 220 else b_ln)
                if batch_specs:
                    lines.append("Planned Batch Roster:")
                    for b_sp in batch_specs:
                        ef = b_sp["expected_files"]
                        more_sfx = f" (+{len(ef) - 3} more)" if len(ef) > 3 else ""
                        lines.append(f"- {b_sp['id']} ({b_sp['gear']}): {b_sp['title']} -> {', '.join(ef[ : 3])}{more_sfx}")
            else:
                lines.extend([f"### Turn {idx + 1} Recon", cls.summarizeModeB(t_obj.response)])
        return lines, batch_specs

    @classmethod
    def _extractTurnMeta(cls, turn: Any) -> Tuple[str, str]:
        """Extract compact (prompt_meta, assistant_meta) tags for diagnostic turns."""
        gear = getattr(getattr(turn, "prompt", None), "prompt_gear", None)
        wall_ms = getattr(turn, "turn_wall_ms", None)
        p_parts = ([f"Gear={cls._cleanPlainLine(str(gear))}"] if gear else []) + ([f"Wall={int(wall_ms) / 1000.0 :.1f}s"] if wall_ms is not None else [])
        m_tel = re.search(r"\U0001f4ca\s*Context\s+Telemetry\s*\|\s*(.+)$", getattr(getattr(turn, "response", None), "markdown", "") or "", re.MULTILINE)
        a_parts = [cls._cleanPlainLine(s) for s in m_tel.group(1).split("|") if cls._cleanPlainLine(s).startswith(("Model:", "Runtime Effort:", "Context:"))] if m_tel else []
        return (f" ({' | '.join(p_parts)})" if p_parts else ""), (f" ({' | '.join(a_parts)})" if a_parts else "")

    @classmethod
    def _formatEpisodeOutcome(cls, episode: Mapping[str, Any]) -> Optional[str]:
        """Summarize Turn-1 attempted writes vs. final turn resolution in 1 line."""
        t_list = episode.get("turns") or ()
        if len(t_list) < 2:
            return None
        (f1_num, f1_t), (f2_num, f2_t) = t_list[0], t_list[-1]
        r1 = list(f1_t.response.emitted_files or ()) or TierAuditAnalyzer._extractWriteTargets(getattr(f1_t.response, "markdown", "") or "")
        r2 = list(f2_t.response.emitted_files or ()) or TierAuditAnalyzer._extractWriteTargets(getattr(f2_t.response, "markdown", "") or "")
        ch2 = "/".join(sorted({str(c).upper() for c in (f2_t.response.capture_channels or ())}))
        f1_txt = ", ".join(cls._cleanPlainLine(f) for f in r1[ : 4]) or "no-writes"
        f2_txt = ", ".join(cls._cleanPlainLine(f) for f in r2[ : 4]) or ch2 or "no-writes"
        return f"- Repair Outcome Diff: Turn {f1_num} ({f1_txt}) -> Turn {f2_num} ({f2_txt}) across {len(t_list)} turns"

    @classmethod
    def renderChatDigest(cls, chat: Any, metrics: Mapping[str, Any], raw_transcript_bytes: int = 0) -> Tuple[str, Dict[str, Any]]:
        """Render a compact failure-mode forensic digest for one sprint chat."""
        setup_turns = int(metrics.get("setup_turns") or 0)
        start_ymd, end_ymd = chat.dateSpanYmd()
        setup_lines, batch_specs = cls._renderSetupSection(chat.turns, setup_turns)
        active_turns, post_turns = cls.splitPostSprintTurns(chat.turns, setup_turns, batch_specs, completed_at=metrics.get("completed_at"))
        act_pfx = f"Active Exec={float(metrics['active_exec_min']) :.2f}m | " if metrics.get("active_exec_min") is not None else ""
        post_sfx = f" | Post-Sprint Turns={len(post_turns)}" if post_turns else ""
        lines: List[str] = [
            f"# Sprint Forensic Digest: {metrics['sprint_id']} ({chat.chat_id})", "", f"- Title: {cls._cleanPlainLine(chat.title())}",
            f"- Account: {chat.account or 'unknown'} | Date Span: {start_ymd or '0000-00-00'} to {end_ymd or '0000-00-00'} | Status: {metrics['status']}",
            f"- Velocity: {act_pfx}Planned Batches={metrics['planned_batches']} | Setup Turns={setup_turns} | Exec Turns={metrics['exec_turns']} ({float(metrics['exec_turn_multiplier']) :.2f}x) | Actual Turns={metrics['actual_turns']} ({float(metrics['turn_multiplier']) :.2f}x) | Splits={metrics['sprint_update_splits']} | Repairs={metrics['repair_turns']}{post_sfx}",
        ]
        if raw_transcript_bytes > 0:
            lines.append(f"- Source Transcript Bytes: {raw_transcript_bytes :,} B")
        lines.extend(setup_lines)
        episodes = cls.partitionEpisodes(active_turns, setup_turns, batch_specs)
        one_shot_count = sum(1 for ep in episodes if ep["one_shot"])
        failing_count = len(episodes) - one_shot_count
        lines.extend(["", f"## Batch Execution ({one_shot_count} 1-shot, {failing_count} diagnostic)"])
        if not episodes:
            lines.append("- No post-setup batch execution turns recorded.")
        seen_logs: Dict[str, int] = {}
        for ep in episodes:
            if ep["one_shot"]:
                lines.append(cls.formatOneShot(ep))
                continue
            title_sfx = f": {ep['title']}" if ep.get("title") else ""
            lines.extend(["", f"### [DIAGNOSTIC] Batch {ep['batch_id']}{title_sfx} ({len(ep['turns'])} turn(s))"])
            outcome_ln = cls._formatEpisodeOutcome(ep)
            if outcome_ln:
                lines.append(outcome_ln)
            for t_num, t_obj in ep["turns"]:
                p_sfx, a_sfx = cls._extractTurnMeta(t_obj)
                lines.extend([f"#### Turn {t_num} Prompt{p_sfx}", cls.cleanDiagPrompt(t_obj.prompt.markdown, seen_logs, t_num), f"#### Turn {t_num} Assistant{a_sfx}", cls.summarizeModeB(t_obj.response)])
        if post_turns:
            lines.extend(["", f"## Post-Sprint Interactive Q&A ({len(post_turns)} turn(s) trimmed)", f"- Trimmed Turn {post_turns[0][0]}..Turn {post_turns[-1][0]} after sprint completion / Stage-4 verification."])
            for n, t in post_turns[ : 5]:
                p_lines = (t.prompt.markdown or "").splitlines()
                lines.append(f"- Turn {n} Q&A: {cls._cleanPlainLine(p_lines[0] if p_lines else '(empty)')[ : 120]}")
        digest_md = "\n".join(lines).rstrip() + "\n"
        return digest_md, {"chat_id": chat.chat_id, "sprint_id": metrics["sprint_id"], "one_shot_batches": one_shot_count, "diagnostic_batches": failing_count, "post_sprint_turns": len(post_turns), "raw_transcript_bytes": raw_transcript_bytes, "digest_bytes": len(digest_md.encode("utf-8"))}

    @classmethod
    def exportChatDigest(cls, chat: Any, paths: Any, metrics: Mapping[str, Any], raw_transcript_bytes: int = 0, output_path: Optional[Path] = None) -> Dict[str, Any]:
        """Render and atomically write qs/data/analysis/{chat_id}/failure_digest.md."""
        target = Path(output_path) if output_path is not None else (paths.chat_analysis_dir(chat.chat_id) / cls.DIGEST_FILENAME)
        target.parent.mkdir(parents=True, exist_ok=True)
        digest_md, meta = cls.renderChatDigest(chat=chat, metrics=metrics, raw_transcript_bytes=raw_transcript_bytes)
        workspace.AtomicFileWriter.write_text_atomic(target, digest_md)
        return {**meta, "output_path": str(target), "rel_path": paths.format_lexical_rel(target), "digest_markdown": digest_md}

    @staticmethod
    def summarizeStopwatches(turns: Sequence[Any]) -> Dict[str, Any]:
        """Aggregate 4-phase millisecond stopwatch metrics across turns."""
        sw_turns = sum(1 for t in turns if any(getattr(t, a, None) is not None for a in ("staged_at_ms", "sent_at_ms", "first_chunk_at_ms", "completed_at_ms")))
        ttft_vals = [int(t.ttft_ms) for t in turns if getattr(t, "ttft_ms", None) is not None]
        stream_vals = [int(t.stream_ms) for t in turns if getattr(t, "stream_ms", None) is not None]
        wall_vals = [int(t.turn_wall_ms) for t in turns if getattr(t, "turn_wall_ms", None) is not None]
        return {
            "stopwatch_turns": sw_turns, "avg_ttft_ms": int(round(sum(ttft_vals) / len(ttft_vals))) if ttft_vals else None,
            "avg_stream_ms": int(round(sum(stream_vals) / len(stream_vals))) if stream_vals else None,
            "avg_turn_wall_ms": int(round(sum(wall_vals) / len(wall_vals))) if wall_vals else None,
            "total_turn_wall_sec": round(sum(wall_vals) / 1000.0, 2) if wall_vals else None,
        }

    @staticmethod
    def _formatStopwatchCell(row: Mapping[str, Any]) -> str:
        """Format one row's turn stopwatch metrics concisely with zero backticks."""
        sw_count = int(row.get("stopwatch_turns") or 0)
        if sw_count <= 0:
            return "n/a"
        parts = [f"{sw_count}t", *(f"{lbl} {int(row[key])}ms" for key, lbl in (("avg_ttft_ms", "ttft"), ("avg_stream_ms", "stream"), ("avg_turn_wall_ms", "wall")) if row.get(key) is not None)]
        if row.get("total_turn_wall_sec") is not None:
            parts.append(f"sum {float(row['total_turn_wall_sec']) :.1f}s")
        return " / ".join(parts)

    @staticmethod
    def _formatTimingSummary(metrics_rows: Sequence[Mapping[str, Any]]) -> str:
        """Render aggregate active-exec, wall-clock, and stopwatch summary bullet."""
        return _formatTimingSummaryFn(metrics_rows)

    @classmethod
    def renderScorecard(cls, metrics_rows: Sequence[Mapping[str, Any]]) -> str:
        """Render a zero-backtick Sprint Velocity Scorecard Markdown table."""
        tot_p, tot_b = sum(int(r["planned_batches"]) for r in metrics_rows), sum(int(r.get("chat_base_batches") or r["planned_batches"]) for r in metrics_rows)
        tot_e, tot_t = sum(int(r.get("exec_turns", r["actual_turns"])) for r in metrics_rows), sum(int(r["actual_turns"]) for r in metrics_rows)
        tot_q, tot_g = sum(int(r.get("post_sprint_turns") or 0) for r in metrics_rows), sum(int(r.get("ghost_turns") or 0) for r in metrics_rows)
        tot_s, tot_r = sum(int(r["sprint_update_splits"]) for r in metrics_rows), sum(int(r["repair_turns"]) for r in metrics_rows)
        denom = float(max(1, tot_b))
        agg_em, agg_tm = (round(tot_e / denom, 2), round(tot_t / denom, 2)) if metrics_rows else (0.0, 0.0)
        lines = [
            "# Sprint Velocity Scorecard", "",
            f"- Sprints Packed: {len(metrics_rows)} | Planned Batches: {tot_p} | Chat Base: {tot_b} | Exec Turns: {tot_e} | Aggregate Exec Multiplier: {agg_em :.2f}x | Actual Turns: {tot_t} | Aggregate Turn Multiplier: {agg_tm :.2f}x | Post-Sprint Q&A: {tot_q} | Ghost Turns: {tot_g} | SPRINT_UPDATE Splits: {tot_s} | Repair Turns: {tot_r}",
            cls._formatTimingSummary(metrics_rows), "",
            "| Sprint ID | Chat ID | Status | Active Exec Min | Wall-Clock Min | Avg Sec/Batch | Planned Batches | Chat Base | Exec Turns | Exec Mult | Actual Turns | Overhead | Post-Sprint Q&A | Ghost Turns | Turn Multiplier | SPRINT_UPDATE Splits | Repair Turns | Stopwatch Timing |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
        ]
        for r in metrics_rows:
            a_cell = f"{float(r['active_exec_min']) :.2f}m" if r.get("active_exec_min") is not None else "n/a"
            w_cell = f"{float(r['wall_clock_min']) :.2f}m" if r.get("wall_clock_min") is not None else "n/a"
            b_cell = f"{float(r['avg_batch_sec']) :.1f}s" if r.get("avg_batch_sec") is not None else "n/a"
            b_chat = int(r.get("chat_base_batches") or r["planned_batches"])
            exp_min = int(r.get("expected_min_turns") or (int(r.get("setup_turns") or 0) + b_chat))
            ov_cell = f"{r['actual_turns']}/{exp_min} ({int(r.get('overhead_turns', int(r['actual_turns']) - exp_min)):+d})"
            exec_t, exec_m = int(r.get("exec_turns", r["actual_turns"])), float(r.get("exec_turn_multiplier", r["turn_multiplier"]))
            lines.append(f"| {r['sprint_id']} | {r['chat_id']} | {r['status']} | {a_cell} | {w_cell} | {b_cell} | {r['planned_batches']} | {b_chat} | {exec_t} | {exec_m :.2f}x | {r['actual_turns']} | {ov_cell} | {int(r.get('post_sprint_turns') or 0)} | {int(r.get('ghost_turns') or 0)} | {r['turn_multiplier'] :.2f}x | {r['sprint_update_splits']} | {r['repair_turns']} | {cls._formatStopwatchCell(r)} |")
        return "\n".join(lines) + "\n"

    # Legacy snake_case 1-line compatibility aliases.

def _bindDigestorAliases() -> None:
    """Bind compiled regexes and snake_case aliases onto FailureDigestor."""
    rc, ig, ml = re.compile, re.IGNORECASE, re.MULTILINE
    for name, rx in (
        ("_SPRINT_BLOCK_RE", rc(r"\[SPRINT\]\s*(\{.*?\})\s*\[/SPRINT\]", re.DOTALL)),
        ("_MODE_B_TAG_RE", rc(r"^\[(FILE|PATCH|APPEND|READ|PROBE|SPRINT_UPDATE|SPRINT|MEM)(?::([^\]]+))?\]\s*$")),
        ("_BATCH_HDR_RE", rc(r"^#{1,4}\s*AUTO-SPRINT\s+BATCH\s+([A-Za-z0-9_.-]+)(?:\s*\(\d+/\d+\))?(?:\s*:\s*(.*))?$", ig | ml)),
        ("_CONT_HDR_RE", rc(r"(?:SPRINT\s+AUTOMATED\s+(?:\d+-ROUND\s+)?TRACEBACK\s+REPAIR|SEND\s+ERROR\s+TO\s+FIX|SPRINT\s+SYNTAX\s*/\s*SCHEMA\s+QUARANTINE|QUARANTINE\s+(?:SELF-HEAL|AUTO-REPAIR|REPAIR)|RETRYING\s+ABORTED|^#{1,4}\s*\[(?:READ|PROBE)\]\s+(?:Workspace|Execution))", ig | ml)),
        ("_ERROR_SIGNAL_RE", rc(r"(?:^E\||Traceback \(most recent call last\):|^\s*File \"[^\"]+\", line \d+|^(?:FAIL|ERROR):\s+\S+|^(?:[A-Za-z_.]*(?:Error|Exception)):|^-\s*Quarantine\s+Error\b|TRACEBACK\s+REPAIR|RETRYING\s+ABORTED|QUARANTINE\s+(?:SELF-HEAL|AUTO-REPAIR|ERROR|HALT)|\[[A-Z0-9_]{6,}_EXCEEDED\]|\bERR_ASSERTION\b|^not ok \d+)", ml)),
        ("_BOILERPLATE_HDR_RE", rc(r"^#{1,4}\s*(?:(?:\d+\.\s*)?(?:TRACKED\s+VS\.\s+GITIGNORED|(?:COHESIVE\s+\S+\s+)?PER-BATCH\s+(?:VISIBLE\s+OUTPUT\s+)?BYTE)|COMPACT\s+\d+-LINE\s+VERBATIM\s+PATCH\s+HEADER|PRE-EMIT\s+MECHANICAL\s+GATE\s+CHECKLIST|LLM\s+UNPACKING|MANDATORY\s+(?:EMISSION|EXECUTION|MODE\s+B|BATCH|SPRINT|REPAIR|SELF-HEAL)\b|SPRINT\s+\d+-ROUND\s+REPAIR\s+RULES\b|SELF-HEAL\s+OVERLAY\s+INSTRUCTIONS\b|REPAIR\s+DIRECTIVE\b|COLLABORATOR\s+&\s+1:1\s+TEST\s+TRAILER\b|(?:MODE\s+B|SURGICAL\s+PATCH|OUTPUT|CONVERGENCE|HYGIENE)\s+(?:RULES|DIRECTIVES|INVARIANTS|CONTRACT|REQUIREMENTS|GATES)\b|(?:COMPLETED|DONE)\s+BATCH(?:ES)?\b|REMAINING\s+SPRINT\s+QUEUE\b|FULL\s+SPRINT\s+MANIFEST\b|PRE-WIPE\s+(?:ABORTED\s+)?DRAFT\b|PARTIAL\s+DRAFT\s+TO\s+RESUME\b|(?:REVERSE-IMPORTER|IMPACTED|SCOPED)\s+TEST|CALLER\s+(?:SNIPPETS|GREP|REFERENCES))", ig)),
        ("_SKIP_LINE_RE", rc(r"^(?:\[WMC-KV\b|\[KV-ACK:|\[WMC-FILE-PAD\b|\[WMC-BLOCK-RECEIPTS\b|\U0001f4ca\s*Context\s+Telemetry|- Per-Batch Visible PATCH/FILE|- Sprint:\s+|- Entropy Batch Target\b|- Impacted Unit Tests:|- Caller Snippet:|- Safe Visible PATCH/FILE Ceiling|Emit surgical \[PATCH:|Emit ONLY valid Mode B|Pack all machine-actionable|Execute the Scientific-Method Bug-Triage|[1-4]\.\s+(?:Observe & Isolate|Competing Hypotheses|Zero-Probe Fast Path|Minimal Proven Fix)|=== (?:Python|Node|JS|Static verifier)\b|\[OK\] \S+ passed|\[SLOW\] Top \d+|### AUTO-EXTRACTED FAILING SYMBOL SLICES|Probe Round Cap Reached\b|- Emit zero additional READ or PROBE|- If root cause is still unproven:)")),
        ("_SLICE_HDR_RE", rc(r"^(?:####\s+\S+|###\s+File\b|##\s+Hydrated\b|---\s*Failing\s+Slice|FILE:\s+\S+|\[OO-HEADROOM\b|- Attached pack:|- Missing symbols:|(?:Pre-wipe|Partial|Aborted)\s+draft\b)", ig)),
        ("_CHIP_LINE_RE", rc(r"^[A-Za-z0-9][A-Za-z0-9_.-]{3,63}\.txt$")),
        ("_CODE_LANG_RE", rc(r"^(?:python|py|javascript|js|mjs|cjs|ts|json|html|css|sh|bash|yaml|elisp)\b", ig)),
        ("_TOP_SYM_RE", rc(r"^(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:class|def|function)\s+([A-Za-z_][A-Za-z0-9_]*)", ml)),
    ):
        setattr(FailureDigestor, name, rx)
    aliases = (
        ("extract_manifest_summary", "extractManifest"), ("summarize_mode_b_response", "summarizeModeB"),
        ("clean_diagnostic_prompt", "cleanDiagPrompt"), ("strip_ghost_turns", "stripGhostTurns"),
        ("split_post_sprint_turns", "splitPostSprintTurns"), ("compute_active_exec", "computeActiveExec"),
        ("partition_episodes", "partitionEpisodes"), ("format_one_shot_receipt", "formatOneShot"),
        ("render_chat_digest", "renderChatDigest"), ("export_chat_digest", "exportChatDigest"),
        ("summarize_turn_stopwatches", "summarizeStopwatches"), ("_summarize_turn_stopwatches", "summarizeStopwatches"),
        ("render_velocity_scorecard", "renderScorecard"), ("_clean_plain_line", "_cleanPlainLine"),
        ("_collapse_blank_lines", "_collapseBlankLines"), ("_format_channel_block", "_formatChannelBlock"),
        ("_summarize_fence_lines", "_summarizeFenceLines"), ("_dedup_error_block", "_dedupErrorBlock"),
        ("_format_stopwatch_cell", "_formatStopwatchCell"), ("_format_velocity_timing_summary", "_formatTimingSummary"),
    )
    for alias, target in aliases:
        setattr(FailureDigestor, alias, FailureDigestor.__dict__[target])


_bindDigestorAliases()
