"""One-command sprint forensic bundler, velocity scorecard, and dispatcher."""

import contextlib
import datetime
import json
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
import urllib.error
import urllib.request

from .FailureDigestor import FailureDigestor
from .TierAuditAnalyzer import TierAuditAnalyzer
from .TranscriptExporter import TranscriptExporter
from mxy.core import workspace  # AtomicFileWriter, PromptLoader
from mxy.qs import takeout  # ProgressReporter
from mxy.qs.takeout.gemini import catalog, model  # ChatCatalog, ChatSelector, HeaderCache, Chat

_GEMX_VER_RE = re.compile(r"\bGemX(?:\s+HUD)?\s+v(\d+\.\d+(?:\.\d+)?)\b", re.IGNORECASE)


def _resolveEngineVersionFn(chat: Any, ledger: Optional[Mapping[str, Any]] = None) -> str:
    """Resolve compact engine_version from ledger metadata or chat turn banners."""
    l_map = ledger if isinstance(ledger, Mapping) else {}
    for key in ("engine_version", "gemx_version", "version"):
        val = str(l_map.get(key) or "").strip()
        if val:
            return re.sub(r"[^A-Za-z0-9_.-]+", "-", val)[:12]
    for turn in getattr(chat, "turns", ()) or ():
        p_md = str(getattr(getattr(turn, "prompt", None), "markdown", "") or "")
        r_md = str(getattr(getattr(turn, "response", None), "markdown", "") or "")
        m_ver = _GEMX_VER_RE.search(p_md) or _GEMX_VER_RE.search(r_md)
        if m_ver:
            return f"v{m_ver.group(1)}"[:12]
    return ""


def _loadForensicSectionFn(
    heading: str, projects_root: Optional[Path] = None
) -> str:
    """Load one H2 section strictly from config/prompts/sprint_forensic_reducer.md."""
    rel = Path("config") / "prompts" / "sprint_forensic_reducer.md"
    if projects_root is not None:
        root = Path(projects_root).expanduser().resolve()
        loader = workspace.PromptLoader(projects_root=root) if (root / rel).is_file() else workspace.PromptLoader()
    else:
        loader = workspace.PromptLoader()
    raw_text = loader.readPromptTemplate("sprint_forensic_reducer", strict=True)
    target, captured, in_sec = heading.strip(), [], False
    for line in raw_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("## ") and not stripped.startswith("### "):
            if in_sec:
                break
            in_sec = stripped == target
            continue
        if in_sec:
            captured.append(line)
    return "\n".join(captured).strip() if in_sec else raw_text.strip()


def _loadForensicSectionFn(
    heading: str, projects_root: Optional[Path] = None
) -> str:
    """Load one H2 section strictly from config/prompts/sprint_forensic_reducer.md."""
    rel = Path("config") / "prompts" / "sprint_forensic_reducer.md"
    if projects_root is not None:
        root = Path(projects_root).expanduser().resolve()
        loader = workspace.PromptLoader(projects_root=root) if (root / rel).is_file() else workspace.PromptLoader()
    else:
        loader = workspace.PromptLoader()
    raw_text = loader.readPromptTemplate("sprint_forensic_reducer", strict=True)
    target, captured, in_sec = heading.strip(), [], False
    for line in raw_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("## ") and not stripped.startswith("### "):
            if in_sec:
                break
            in_sec = stripped == target
            continue
        if in_sec:
            captured.append(line)
    return "\n".join(captured).strip() if in_sec else raw_text.strip()


class ForensicPacker:
    """Bundles sprint digests with velocity scorecards and dispatches to MC."""

    DEFAULT_PACK_FILENAME = "sprint_pack.txt"
    AUDIT_STATE_FILENAME = "sprint_audit_state.json"
    DIGEST_CACHE_FILENAME = "sprint_forensic_cache.json"
    DIGEST_CACHE_VERSION = 2
    DEFAULT_BRIDGE_URL = "http://127.0.0.1:8766"
    BRIDGE_CLIENT_HEADER = "hodo-emacs-cli"
    PACK_RULE = "=" * 88

    _APP_SCOPE_RE = re.compile(r"(?:^|/)(?:u/\d+/)?app/([A-Za-z0-9_-]{8,64})")
    _SPRINT_BLOCK_RE = re.compile(
        r"\[SPRINT\]\s*(\{.*?\})\s*\[/SPRINT\]", re.DOTALL
    )
    _REPAIR_TURN_RE = re.compile(
        r"(?:SPRINT\s+AUTOMATED\s+1-ROUND\s+TRACEBACK\s+REPAIR"
        r"|SPRINT\s+SYNTAX\s*/\s*SCHEMA\s+QUARANTINE\s+SELF-HEAL"
        r"|RETRYING\s+ABORTED)",
        re.IGNORECASE,
    )

    @classmethod
    def parseSelectors(cls, raw_tokens: Optional[Sequence[str]]) -> List[str]:
        """Parse space- and comma-separated chat selectors into unique tokens."""
        return catalog.ChatSelector.parseSelectors(raw_tokens)

    @classmethod
    def loadAuditState(cls, paths: Any, state_path: Optional[Path] = None) -> Dict[str, Any]:
        """Load reviewed chat and sprint IDs from sprint_audit_state.json."""
        target = Path(state_path) if state_path is not None else (paths.bundles_dir() / cls.AUDIT_STATE_FILENAME)
        empty: Dict[str, Any] = {"schema_version": 1, "reviewed_chat_ids": [], "reviewed_sprint_ids": []}
        try:
            raw = json.loads(target.read_text(encoding="utf-8")) if target.is_file() else None
        except (OSError, ValueError, TypeError):
            raw = None
        if not isinstance(raw, Mapping):
            return empty
        cids = list(dict.fromkeys(str(x).lower() for x in (raw.get("reviewed_chat_ids") or ()) if str(x).strip()))
        sids = list(dict.fromkeys(str(x).strip() for x in (raw.get("reviewed_sprint_ids") or ()) if str(x).strip()))
        return {"schema_version": 1, "reviewed_chat_ids": cids, "reviewed_sprint_ids": sids}

    @classmethod
    def saveAuditState(
        cls, paths: Any, chat_ids: Sequence[str], sprint_ids: Sequence[str], state_path: Optional[Path] = None
    ) -> Path:
        """Merge and persist reviewed chat and sprint IDs atomically."""
        target = Path(state_path) if state_path is not None else (paths.bundles_dir() / cls.AUDIT_STATE_FILENAME)
        cur = cls.loadAuditState(paths, state_path=target)
        merged_cids = list(dict.fromkeys([*cur["reviewed_chat_ids"], *(str(c).lower() for c in chat_ids if str(c).strip())]))
        merged_sids = list(dict.fromkeys([*cur["reviewed_sprint_ids"], *(str(s).strip() for s in sprint_ids if str(s).strip())]))
        now_iso = datetime.datetime.now(tz=datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema_version": 1, "updated_at": now_iso, "reviewed_chat_ids": merged_cids, "reviewed_sprint_ids": merged_sids}
        workspace.AtomicFileWriter.write_json_atomic(target, payload)
        return target

    @staticmethod
    def _parseTsEpoch(raw_val: Any) -> Optional[float]:
        """Parse an ISO-8601 timestamp or positive epoch into UTC seconds."""
        return FailureDigestor._parseTsEpoch(raw_val)

    @classmethod
    def _loadLedgersReadonly(cls, paths: Any, progress: Any = None) -> List[Dict[str, Any]]:
        """Read tasks/data/sprints/*.json read-only sorted newest-first."""
        sprints_dir = paths.projects_root / "tasks" / "data" / "sprints"
        if not sprints_dir.is_dir():
            return []
        rep = takeout.ProgressReporter.coerce(progress, use_scoped_default=False)
        files = [p for p in sorted(sprints_dir.glob("*.json"), key=lambda it: it.name) if p.is_file()]
        rows: List[Dict[str, Any]] = []
        ctx = rep.subphase("Matching sprint ledgers") if rep is not None else contextlib.nullcontext()
        with ctx:
            for idx, p in enumerate(files, start=1):
                parsed = catalog.ChatSelector._parseLedgerFile(p)
                if parsed is not None:
                    rows.append(parsed)
                    if rep is not None:
                        rep.emitSubstep(f"Matching sprint ledgers ({parsed['sprint_id']})", current=idx, total=len(files))
        rows.sort(key=lambda r: (r["latest_iso"], r["mtime"], r["sprint_id"]), reverse=True)
        return rows

    @staticmethod
    def _headerSortKey(hdr: Mapping[str, Any]) -> Tuple[bool, float, int, float]:
        """Rank headers preferring named primary accounts, epoch, and turns."""
        return catalog.ChatSelector.headerRankKey(hdr)[ : 4]

    @classmethod
    def _selectWithHeaders(
        cls, paths: Any, chat_selectors: Optional[Sequence[str]] = None,
        last_n: Optional[int] = None, unreviewed: bool = False,
        account: Optional[str] = None, state_path: Optional[Path] = None,
        progress: Any = None,
    ) -> Tuple[List[str], Dict[str, Dict[str, Any]], Dict[str, List[Dict[str, Any]]]]:
        """Resolve target chat IDs, matched ledgers, and grouped warm headers."""
        selectors = cls.parseSelectors(chat_selectors)
        if not selectors and last_n is None and not unreviewed:
            raise ValueError("Pass one or more CHAT_IDS, --last N, or --unreviewed to sprint-pack.")
        accounts = catalog.ChatCatalog.discoverAccounts(paths, account=account)
        raw_hdrs = catalog.HeaderCache.loadHeaders(paths, accounts, dedup_cross_account=False, progress=progress)
        headers, by_grp = catalog.ChatSelector.groupHeaders(raw_hdrs)
        by_cid = {str(h["chat_id"]).lower(): h for h in headers}
        by_sid: Dict[str, str] = {}
        for h in sorted(headers, key=lambda r: (r.get("archetype") == "sprint", r["sort_epoch"], r["json_mtime"]), reverse=True):
            sid_low = str(h.get("sprint_id") or "").strip().lower()
            if sid_low and sid_low not in by_sid:
                by_sid[sid_low] = str(h["chat_id"]).lower()
        ledgers = cls._loadLedgersReadonly(paths, progress=progress)
        sprint_map: Dict[str, Dict[str, Any]] = {"by_sprint_id": {}, "by_sprint_rows": {}}
        ledger_by_cid: Dict[str, Dict[str, Any]] = {}
        for l_row in ledgers:
            s_low, stem_low = l_row["sprint_id"].lower(), Path(l_row["ledger_rel"]).stem.lower()
            for key in {s_low, stem_low, stem_low[7 : ] if stem_low.startswith("sprint_") else stem_low}:
                sprint_map["by_sprint_id"].setdefault(key, l_row)
                sprint_map["by_sprint_rows"].setdefault(key, []).append(l_row)
            l_hits = catalog.ChatSelector.resolveIds(paths, l_row["chat_ids"], headers=headers, sprint_map={"by_sprint_rows": {}}, allow_latest=False, strict=False)
            l_row["resolved_chat_ids"] = l_hits
            for cid in [*l_hits, *l_row["chat_ids"]]:
                ledger_by_cid.setdefault(cid, l_row)
            if by_sid.get(s_low):
                ledger_by_cid.setdefault(by_sid[s_low], l_row)
        state = cls.loadAuditState(paths, state_path=state_path) if unreviewed else None
        rev_cids = set(state["reviewed_chat_ids"]) if state else set()
        rev_sids = {s.lower() for s in state["reviewed_sprint_ids"]} if state else set()
        chosen: List[str] = []
        for sel in selectors:
            hit = catalog.ChatSelector.resolveIds(paths, [sel], headers=headers, sprint_map=sprint_map, allow_latest=True, strict=True)[0]
            exp_row = sprint_map["by_sprint_id"].get(sel)
            eff_row = exp_row if exp_row is not None else ledger_by_cid.get(hit)
            if unreviewed and (hit in rev_cids or (eff_row and eff_row.get("sprint_id", "").lower() in rev_sids)):
                continue
            if exp_row is not None:
                ledger_by_cid[hit] = exp_row
            if hit not in chosen:
                chosen.append(hit)
        if last_n is not None or (unreviewed and not selectors):
            cap, added = (max(1, int(last_n)) if last_n is not None else None), 0
            for l_row in ledgers:
                cid = next((c for c in l_row.get("resolved_chat_ids", ()) if c in by_cid), None) or by_sid.get(l_row["sprint_id"].lower())
                if l_row["status"] != "COMPLETED" or not cid or cid in chosen or (unreviewed and (cid in rev_cids or l_row["sprint_id"].lower() in rev_sids)):
                    continue
                chosen.append(cid)
                ledger_by_cid[cid] = l_row
                added += 1
                if cap is not None and added >= cap:
                    break
        return chosen, ledger_by_cid, by_grp

    @classmethod
    def selectTargetIds(
        cls, paths: Any, chat_selectors: Optional[Sequence[str]] = None,
        last_n: Optional[int] = None, unreviewed: bool = False,
        account: Optional[str] = None, state_path: Optional[Path] = None,
        progress: Any = None,
    ) -> Tuple[List[str], Dict[str, Dict[str, Any]]]:
        """Resolve selectors, --last N completed, and --unreviewed into IDs."""
        chosen, ledger_by_cid, _ = cls._selectWithHeaders(
            paths, chat_selectors, last_n, unreviewed, account, state_path, progress
        )
        return chosen, ledger_by_cid

    @classmethod
    def _inferChatSprintId(cls, chat: Any, manifest_sid: Optional[str] = None) -> str:
        """Infer sprint_id from Chat, Turn, SPRINT manifest, or chat_id."""
        if getattr(chat, "sprint_id", None) and str(chat.sprint_id).strip():
            return str(chat.sprint_id).strip()
        for turn in chat.turns:
            if getattr(turn, "sprint_id", None) and str(turn.sprint_id).strip():
                return str(turn.sprint_id).strip()
        if manifest_sid and str(manifest_sid).strip():
            return str(manifest_sid).strip()
        first_prompt = chat.turns[0].prompt.markdown if chat.turns else ""
        m_hdr = re.search(r"#\s*Sprint\s+([A-Za-z0-9][A-Za-z0-9_.-]{0,63})\b", first_prompt)
        return m_hdr.group(1) if m_hdr else chat.chat_id[ : 8]

    @staticmethod
    def _countSetupTurns(turns: Sequence[Any]) -> int:
        """Count leading Turn 1-2 Recon and Blueprint setup turns."""
        if not turns:
            return 0
        window = list(turns[ : 2])
        for idx, turn in enumerate(window):
            if re.search(r"AUTO-SPRINT\s+BATCH\b", turn.prompt.markdown or "", re.IGNORECASE):
                break
            if "SPRINT" in {str(c).upper() for c in (turn.response.capture_channels or ())}:
                return idx + 1
        setup = 0
        for turn in window:
            if re.search(r"AUTO-SPRINT\s+BATCH\b", turn.prompt.markdown or "", re.IGNORECASE):
                break
            chans = {str(c).upper() for c in (turn.response.capture_channels or ())}
            if (chans & {"READ", "PROBE"}) and not (chans & {"FILE", "PATCH", "APPEND"}):
                setup += 1
            else:
                break
        if setup == 0 and len(turns) >= 2:
            t0_chans = {str(c).upper() for c in (turns[0].response.capture_channels or ())}
            is_b1 = re.search(
                r"AUTO-SPRINT\s+BATCH\s+\S+\s*\(1/\d+\)|AUTO-SPRINT\s+BATCH\s+B1\b",
                turns[1].prompt.markdown or "",
                re.IGNORECASE,
            )
            if not (t0_chans & {"FILE", "PATCH", "APPEND"}) and is_b1:
                return 1
        return setup

    @classmethod
    def _scanTurnSignals(cls, turns: Sequence[Any]) -> Tuple[Optional[int], Optional[str], int, int]:
        """Extract (manifest_batches, manifest_sid, splits, repairs) from turns."""
        m_batches: Optional[int] = None
        m_sid: Optional[str] = None
        splits = repairs = 0
        for turn in turns:
            if cls._REPAIR_TURN_RE.search(turn.prompt.markdown or ""):
                repairs += 1
            chans = {str(c).upper() for c in (turn.response.capture_channels or ())}
            if "SPRINT_UPDATE" in chans:
                splits += 1
            m_sp = (
                cls._SPRINT_BLOCK_RE.search(turn.response.markdown or "")
                if (m_batches is None and "SPRINT" in chans)
                else None
            )
            if m_sp:
                try:
                    parsed = json.loads(m_sp.group(1))
                except (ValueError, TypeError):
                    parsed = None
                if isinstance(parsed, Mapping):
                    m_sid = str(parsed["sprint_id"]).strip() if parsed.get("sprint_id") else m_sid
                    if isinstance(parsed.get("batches"), list) and parsed["batches"]:
                        m_batches = len(parsed["batches"])
        return m_batches, m_sid, splits, repairs

    @classmethod
    def computeMetrics(cls, chat: Any, ledger: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        """Compute active-exec vs wall-clock, B_chat continuation, ghost, and Q&A metrics."""
        ledger_map = ledger or {}
        raw_turns = len(chat.turns)
        clean_turns, ghost_turns = FailureDigestor.stripGhostTurns(chat.turns)
        setup_turns = cls._countSetupTurns(clean_turns)
        _, batch_specs = FailureDigestor._renderSetupSection(clean_turns, setup_turns)
        start_raw = ledger_map.get("started_at") or ledger_map.get("created_at")
        end_raw = ledger_map.get("completed_at")
        active_turns, post_turns = FailureDigestor.splitPostSprintTurns(clean_turns, setup_turns, batch_specs, completed_at=end_raw)
        m_batches, m_sid, splits, repairs = cls._scanTurnSignals(active_turns)
        actual = len(active_turns)
        exec_turns = max(0, actual - setup_turns)
        planned = m_batches if m_batches is not None else (int(ledger_map.get("planned_batches") or 0) or max(1, exec_turns or actual or raw_turns))
        chat_base = FailureDigestor._countChatBaseBatches(active_turns, setup_turns)
        first_ord = next((int(m.group(1)) for t in active_turns[setup_turns:] if (m := re.search(r"AUTO-SPRINT\s+BATCH\s+\S+\s*\((\d+)/\d+\)", str(getattr(t.prompt, "markdown", "") or ""), re.IGNORECASE))), 0)
        multi_chat = len(ledger_map.get("chat_ids") or ()) > 1
        is_cont = bool(getattr(chat, "parent_chat_id", None) or (setup_turns == 0 and m_batches is None and 0 < chat_base < planned and (first_ord > 1 or multi_chat)))
        b_chat = chat_base if (is_cont and chat_base > 0) else planned
        exp_min = setup_turns + b_chat
        overhead = actual - exp_min
        start_ep, end_ep = cls._parseTsEpoch(start_raw), cls._parseTsEpoch(end_raw)
        wall_sec = (end_ep - start_ep) if (start_ep is not None and end_ep is not None and end_ep >= start_ep) else None
        active_sec = FailureDigestor.computeActiveExec(active_turns, started_at=start_raw, completed_at=end_raw)
        sid = str(ledger_map.get("sprint_id") or "").strip() or cls._inferChatSprintId(chat, m_sid)
        _, end_ymd = chat.dateSpanYmd()
        return {
            "chat_id": chat.chat_id, "sprint_id": sid.replace("\x60", ""),
            "status": str(ledger_map.get("status") or "ARCHIVED").replace("\x60", ""), "date_ymd": end_ymd or "0000-00-00",
            "started_at": str(start_raw).strip() if start_raw else None, "completed_at": str(end_raw).strip() if end_raw else None,
            "active_exec_sec": active_sec, "active_exec_min": round(active_sec / 60.0, 2) if active_sec is not None else None,
            "active_avg_batch_sec": round(active_sec / float(max(1, b_chat)), 1) if active_sec is not None else None,
            "wall_clock_min": round(wall_sec / 60.0, 2) if wall_sec is not None else None,
            "avg_batch_sec": round(wall_sec / float(max(1, b_chat)), 1) if wall_sec is not None else None,
            "planned_batches": planned, "chat_base_batches": b_chat, "is_continuation": is_cont,
            "setup_turns": setup_turns, "expected_min_turns": exp_min, "overhead_turns": overhead,
            "overhead_multiplier": round(actual / float(max(1, exp_min)), 2),
            "exec_turns": exec_turns, "exec_turn_multiplier": round(exec_turns / float(max(1, b_chat)), 2),
            "post_sprint_turns": len(post_turns), "ghost_turns": len(ghost_turns), "raw_turns": raw_turns,
            "actual_turns": actual, "turn_multiplier": round(actual / float(max(1, b_chat)), 2),
            "sprint_update_splits": splits, "repair_turns": repairs,
            **FailureDigestor.summarizeStopwatches(active_turns), "title": str(chat.title() or "(untitled)").replace("\x60", ""),
        }

    @classmethod
    def renderScorecard(cls, metrics_rows: Sequence[Mapping[str, Any]]) -> str:
        """Render a zero-backtick Sprint Velocity Scorecard Markdown table."""
        return FailureDigestor.renderScorecard(metrics_rows)

    @classmethod
    def renderMultiPack(
        cls, scorecard_md: str, transcript_entries: Sequence[Tuple[str, str]], generated_at: Optional[str] = None,
    ) -> str:
        """Render a # METACLAW MULTI-FILE PACK bundle with scorecard and files."""
        stamp = generated_at or datetime.datetime.now(tz=datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        constituents: List[Tuple[str, str]] = [
            ("qs/data/bundles/sprint_velocity_scorecard.md", scorecard_md.strip() + "\n"),
            *[(rel, body.rstrip() + "\n") for rel, body in transcript_entries],
        ]
        total_lines = sum(txt.count("\n") for _, txt in constituents)
        total_bytes = sum(len(txt.encode("utf-8")) for _, txt in constituents)
        header_lines = [
            "# METACLAW MULTI-FILE PACK", f"# Generated : {stamp}",
            f"# Files     : {len(constituents)} ({total_lines :,} lines, {total_bytes :,} bytes)", "# Manifest  :",
        ]
        for rel, txt in constituents:
            header_lines.append(f"  - {rel :56s} | {txt.count(chr(10)) :6d} lines | {len(txt.encode('utf-8')) :9,d} B")
        sections = ["\n".join(header_lines)]
        for rel, txt in constituents:
            n_ln, n_b = txt.count("\n"), len(txt.encode("utf-8"))
            sections.append(f"{cls.PACK_RULE}\nFILE: {rel} ({n_ln} lines, {n_b :,} bytes)\n{cls.PACK_RULE}\n{txt.rstrip()}")
        return "\n\n".join(sections) + "\n"

    @classmethod
    def resolveMcScope(cls, paths: Any, account: Optional[str] = None) -> Optional[str]:
        """Resolve the newest archived Sprint Mission Control chat pathname."""
        exact = catalog.ChatCatalog.listChats(paths, account=account, title_regex=r"Sprint\s+Mission\s+Control", limit=5)
        rows = list(exact.get("chats") or ())
        if not rows:
            fallback = catalog.ChatCatalog.listChats(paths, account=account, title_regex=r"Mission\s+Control", limit=5)
            rows = list(fallback.get("chats") or ())
        if not rows:
            return None
        top = rows[0]
        chat = catalog.HeaderCache.hydrateChat(paths, str(top["account"]), str(top["chat_id"]))
        if chat is not None and chat.url:
            m_url = cls._APP_SCOPE_RE.search(chat.url)
            if m_url:
                s = m_url.start(0)
                return chat.url[s : ] if chat.url[s] == "/" else f"/{chat.url[s : ]}"
        return f"/app/{top['chat_id']}"

    @staticmethod
    def _loadForensicSection(
        heading: str, projects_root: Optional[Path] = None
    ) -> str:
        """Load one H2 section strictly from config/prompts/sprint_forensic_reducer.md."""
        return _loadForensicSectionFn(heading, projects_root=projects_root)

    @classmethod
    def buildAuditPrompt(
        cls,
        pack_rel: str,
        sprint_count: int,
        projects_root: Optional[Path] = None,
    ) -> str:
        """Build a zero-backtick forensic audit prompt for Mission Control."""
        sec_tpl = cls._loadForensicSection(
            "## Mission Control Sprint Audit", projects_root=projects_root
        )
        rendered = workspace.PromptLoader.hydrateTemplate(
            sec_tpl,
            variables={
                "PACK_REL": str(pack_rel),
                "SPRINT_COUNT": str(int(sprint_count)),
            },
            strict=True,
        )
        return rendered.replace("\x60", "").replace("\u2014", "--").strip()

    @classmethod
    def dispatchToMc(
        cls, pack_rel: str, mode: str, prompt: str, chat_scope: Optional[str] = None,
        bridge_url: str = DEFAULT_BRIDGE_URL, urlopen_fn: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """POST an enqueue stage or send request to /composer-queue."""
        eff_mode = str(mode or "stage").strip().lower()
        if eff_mode not in ("stage", "send"):
            raise ValueError(f"dispatch mode must be 'stage' or 'send', got {mode!r}")
        base = str(bridge_url or cls.DEFAULT_BRIDGE_URL).strip().rstrip("/")
        endpoint = base if base.endswith("/composer-queue") else f"{base}/composer-queue"
        body: Dict[str, Any] = {
            "action": "enqueue", "mode": eff_mode, "target": "current", "gear": "HIGH",
            "files": [pack_rel], "prompt": prompt, "source_label": "qs-sprint-pack",
        }
        if chat_scope and str(chat_scope).strip():
            body["chat_scope"] = str(chat_scope).strip()
        hdrs = {"Content-Type": "application/json", "X-WMC-Hodo-Client": cls.BRIDGE_CLIENT_HEADER}
        req = urllib.request.Request(endpoint, data=json.dumps(body).encode("utf-8"), headers=hdrs, method="POST")
        with (urlopen_fn or urllib.request.urlopen)(req, timeout=10) as resp:
            raw_bytes = resp.read()
        parsed = json.loads(raw_bytes.decode("utf-8")) if raw_bytes else {"ok": True}
        return {"ok": True, "endpoint": endpoint, "request": body, "response": parsed}

    @classmethod
    def _dispatchSafe(
        cls, pack_rel: str, mode: str, prompt: str, chat_scope: Optional[str] = None,
        bridge_url: str = DEFAULT_BRIDGE_URL, urlopen_fn: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Dispatch to /composer-queue and degrade gracefully on HTTP/URL error."""
        base = str(bridge_url or cls.DEFAULT_BRIDGE_URL).strip().rstrip("/")
        endpoint = base if base.endswith("/composer-queue") else f"{base}/composer-queue"
        eff_mode = str(mode or "stage").strip().lower()
        req_stub = {"mode": eff_mode, "chat_scope": chat_scope, "files": [pack_rel]}
        try:
            return cls.dispatchToMc(pack_rel, mode, prompt, chat_scope, bridge_url, urlopen_fn)
        except urllib.error.HTTPError as exc:
            raw_err = exc.read().decode("utf-8", errors="replace").strip() if exc.fp is not None else ""
            try:
                detail = str((json.loads(raw_err) or {}).get("error") or raw_err) if raw_err else str(exc.reason)
            except (ValueError, TypeError, AttributeError):
                detail = raw_err or str(exc.reason or exc)
            warn = f"Bridge {endpoint} rejected {eff_mode} with HTTP {exc.code} ({detail}); attach {pack_rel} manually."
            return {"ok": False, "status": int(exc.code), "endpoint": endpoint, "request": req_stub, "error": detail, "warning": warn}
        except (urllib.error.URLError, OSError) as exc:
            detail = str(getattr(exc, "reason", None) or exc)
            warn = f"Bridge {endpoint} unreachable for {eff_mode} ({detail}); start make gemx-bridge or attach {pack_rel} manually."
            return {"ok": False, "status": None, "endpoint": endpoint, "request": req_stub, "error": detail, "warning": warn}

    @classmethod
    def _hydrateTargets(
        cls, paths: Any, target_ids: Sequence[str], account: Optional[str],
        headers_by_cid: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
    ) -> Dict[str, Any]:
        """Hydrate target_ids across accounts reusing warm HeaderCache groups."""
        wanted = {str(cid).lower() for cid in (target_ids or ()) if str(cid).strip()}
        if not wanted:
            return {}
        if headers_by_cid is not None:
            grouped = {cid: [dict(h) for h in headers_by_cid[cid]] for cid in wanted if headers_by_cid.get(cid)}
        else:
            raw_hdrs = catalog.HeaderCache.loadHeaders(
                paths, catalog.ChatCatalog.discoverAccounts(paths, account=account), dedup_cross_account=False
            )
            _, all_grps = catalog.ChatSelector.groupHeaders(raw_hdrs)
            grouped = {cid: all_grps[cid] for cid in wanted if cid in all_grps}
        chat_by_id: Dict[str, Any] = {}
        for cid, grp in grouped.items():
            grp.sort(key=cls._headerSortKey, reverse=True)
            lead = catalog.HeaderCache.hydrateChat(paths, str(grp[0]["account"]), cid)
            if lead is None:
                continue
            lead.account = str(grp[0]["account"])
            for other_hdr in grp[1 : ]:
                other = catalog.HeaderCache.hydrateChat(paths, str(other_hdr["account"]), cid)
                if other is not None:
                    lead.mergeChat(other)
            chat_by_id[cid] = lead
        return chat_by_id

    @staticmethod
    def _targetSourceSig(hdr_group: Sequence[Mapping[str, Any]], ledger_row: Optional[Mapping[str, Any]]) -> str:
        """Build an mtime, turn-count, token, and ledger signature for a chat."""
        if not hdr_group:
            return ""
        max_mt = max(float(h.get("json_mtime") or 0.0) for h in hdr_group)
        max_tc = max(int(h.get("turn_count") or 0) for h in hdr_group)
        max_tok = max(int(h.get("total_tokens") or 0) for h in hdr_group)
        l_map = ledger_row or {}
        return (
            f"v2:{max_mt :.6f}:{max_tc}:{max_tok}:{len(hdr_group)}:"
            f"{float(l_map.get('mtime') or 0.0) :.3f}:{l_map.get('status') or ''}:"
            f"{int(l_map.get('planned_batches') or 0)}:{l_map.get('completed_at') or ''}"
        )

    @classmethod
    def _loadDigestCache(cls, paths: Any) -> Dict[str, Dict[str, Any]]:
        """Load persisted sprint_forensic_cache.json entries keyed by chat_id."""
        c_path = paths.bundles_dir() / cls.DIGEST_CACHE_FILENAME
        try:
            raw = json.loads(c_path.read_text(encoding="utf-8")) if c_path.is_file() else None
        except (OSError, ValueError, TypeError):
            raw = None
        if not isinstance(raw, Mapping) or raw.get("schema_version") != cls.DIGEST_CACHE_VERSION:
            return {}
        entries = raw.get("entries")
        return {str(k).lower(): dict(v) for k, v in entries.items() if isinstance(v, Mapping)} if isinstance(entries, Mapping) else {}

    @classmethod
    def _saveDigestCache(cls, paths: Any, entries: Mapping[str, Dict[str, Any]]) -> None:
        """Persist sprint_forensic_cache.json atomically when writable."""
        c_path = paths.bundles_dir() / cls.DIGEST_CACHE_FILENAME
        try:
            c_path.parent.mkdir(parents=True, exist_ok=True)
            workspace.AtomicFileWriter.write_json_atomic(
                c_path, {"schema_version": cls.DIGEST_CACHE_VERSION, "entries": dict(entries)},
            )
        except OSError:
            pass

    @classmethod
    def _resolveOneDigest(
        cls, paths: Any, cid: str, ledger_row: Optional[Mapping[str, Any]],
        account: Optional[str], tier_audit: bool,
        hdr_group: Sequence[Mapping[str, Any]], cache_map: Dict[str, Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        """Reuse warm cached transcript/digest or hydrate one stale target chat."""
        a_dir = paths.chat_analysis_dir(cid)
        t_path, d_path = a_dir / "transcript.md", a_dir / "failure_digest.md"
        sig, cached = cls._targetSourceSig(hdr_group, ledger_row), cache_map.get(cid)
        is_warm = (
            bool(sig) and isinstance(cached, Mapping) and cached.get("source_sig") == sig
            and isinstance(cached.get("metrics"), Mapping) and t_path.is_file() and d_path.is_file()
        )
        if is_warm and not tier_audit:
            return {
                "metrics": dict(cached["metrics"]), "episodes": [], "dirty": False,
                "full": (paths.format_lexical_rel(t_path), t_path.read_text(encoding="utf-8")),
                "compact": (paths.format_lexical_rel(d_path), d_path.read_text(encoding="utf-8")),
            }
        chat = cls._hydrateTargets(paths, [cid], account, headers_by_cid={cid: hdr_group} if hdr_group else None).get(cid)
        if chat is None:
            return None
        if not is_warm:
            TranscriptExporter.exportChat(chat, paths, output_path=t_path)
        full_md = t_path.read_text(encoding="utf-8")
        metrics = dict(cached["metrics"]) if is_warm else cls.computeMetrics(chat, ledger_row)
        d_res = (
            {"rel_path": paths.format_lexical_rel(d_path), "digest_markdown": d_path.read_text(encoding="utf-8")}
            if is_warm
            else FailureDigestor.exportChatDigest(chat=chat, paths=paths, metrics=metrics, raw_transcript_bytes=len(full_md.encode("utf-8")))
        )
        episodes: List[Dict[str, Any]] = []
        if tier_audit:
            setup_t = int(metrics.get("setup_turns") or 0)
            _, b_specs = FailureDigestor._renderSetupSection(chat.turns, setup_t)
            era = _resolveEngineVersionFn(chat, ledger_row)
            t_cfg = TierAuditAnalyzer.loadTierConfig(paths.projects_root)
            episodes = FailureDigestor.partitionEpisodes(
                chat.turns, setup_t, b_specs, completed_at=metrics.get("completed_at"),
                ledger=ledger_row, engine_version=era, tier_cfg=t_cfg,
            )
        if sig and not is_warm:
            cache_map[cid] = {"source_sig": sig, "metrics": metrics}
        return {
            "metrics": metrics, "episodes": episodes, "dirty": bool(sig and not is_warm),
            "full": (paths.format_lexical_rel(t_path), full_md),
            "compact": (d_res["rel_path"], d_res["digest_markdown"]),
        }

    @classmethod
    def _collectTranscripts(
        cls, paths: Any, target_ids: Sequence[str], ledger_map: Mapping[str, Dict[str, Any]],
        account: Optional[str], tier_audit: bool = False, rep: Any = None,
        headers_by_cid: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
    ) -> Dict[str, Any]:
        """Export missing or stale digests and collect warm forensic artifacts."""
        total = len(target_ids)
        if rep is not None and total == 0:
            rep.emitStep("pack", "Exporting sprint digests (0 sprints)", current=0, total=0)
        hdr_groups: Dict[str, List[Dict[str, Any]]] = {}
        if headers_by_cid is not None:
            hdr_groups = {k: list(v) for k, v in headers_by_cid.items()}
        elif target_ids:
            for h in catalog.HeaderCache.loadHeaders(paths, catalog.ChatCatalog.discoverAccounts(paths, account=account), dedup_cross_account=False):
                hdr_groups.setdefault(str(h["chat_id"]).lower(), []).append(h)
        cache_map = cls._loadDigestCache(paths) if target_ids else {}
        step_every, dirty = (1 if total <= 8 else max(2, (total + 5) // 6)), False
        metrics_rows: List[Dict[str, Any]] = []
        full_entries: List[Tuple[str, str]] = []
        compact_entries: List[Tuple[str, str]] = []
        all_episodes: List[Dict[str, Any]] = []
        for idx, cid in enumerate(target_ids, start=1):
            item = cls._resolveOneDigest(paths, cid, ledger_map.get(cid), account, tier_audit, hdr_groups.get(cid) or (), cache_map)
            if item is None:
                continue
            dirty = dirty or bool(item["dirty"])
            if rep is not None:
                rep.emitStep("pack", f"Exporting sprint digest ({item['metrics']['sprint_id']})", current=idx, total=total, every=step_every)
            metrics_rows.append(item["metrics"])
            full_entries.append(item["full"])
            compact_entries.append(item["compact"])
            all_episodes.extend(item["episodes"])
        if dirty:
            cls._saveDigestCache(paths, cache_map)
        audit_res = TierAuditAnalyzer.auditEpisodes(all_episodes, projects_root=paths.projects_root) if tier_audit else None
        audit_md = TierAuditAnalyzer.renderAuditTable(audit_res) if audit_res is not None else None
        if audit_md:
            full_entries.append(("qs/data/bundles/tier_audit_report.md", audit_md))
            compact_entries.append(("qs/data/bundles/tier_audit_report.md", audit_md))
        return {
            "metrics": metrics_rows, "full_entries": full_entries,
            "compact_entries": compact_entries, "tier_audit": audit_res, "tier_audit_md": audit_md,
        }

    @classmethod
    def packSprints(
        cls, paths: Any, chat_selectors: Optional[Sequence[str]] = None, last_n: Optional[int] = None,
        unreviewed: bool = False, account: Optional[str] = None, output_path: Optional[str | Path] = None,
        dispatch_mode: Optional[str] = None, chat_scope: Optional[str] = None,
        bridge_url: str = DEFAULT_BRIDGE_URL, state_path: Optional[Path] = None,
        urlopen_fn: Optional[Callable[..., Any]] = None, compact: bool = True,
        tier_audit: bool = False, progress: Any = None,
    ) -> Dict[str, Any]:
        """Export digests, compute scorecard, write sprint_pack.txt, dispatch."""
        rep = takeout.ProgressReporter.coerce(progress, use_scoped_default=False)
        if rep is not None:
            rep.emitStep("pack", "Scanning sprint ledgers and selecting targets")
        target_ids, ledger_map, headers_by_cid = cls._selectWithHeaders(
            paths=paths, chat_selectors=chat_selectors, last_n=last_n,
            unreviewed=unreviewed, account=account, state_path=state_path, progress=rep,
        )
        out_file = (Path(output_path).expanduser() if output_path is not None else (paths.bundles_dir() / cls.DEFAULT_PACK_FILENAME)).resolve()
        out_file.parent.mkdir(parents=True, exist_ok=True)
        collected = cls._collectTranscripts(
            paths, target_ids, ledger_map, account, tier_audit=tier_audit, rep=rep, headers_by_cid=headers_by_cid
        )
        metrics_rows = collected["metrics"]
        stamp = datetime.datetime.now(tz=datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        scorecard_md = cls.renderScorecard(metrics_rows)
        full_pack = cls.renderMultiPack(scorecard_md, collected["full_entries"], generated_at=stamp)
        compact_pack = cls.renderMultiPack(scorecard_md, collected["compact_entries"], generated_at=stamp)
        raw_bytes, comp_bytes = len(full_pack.encode("utf-8")), len(compact_pack.encode("utf-8"))
        pack_text = compact_pack if compact else full_pack
        active_entries = collected["compact_entries"] if compact else collected["full_entries"]
        out_bytes = len(pack_text.encode("utf-8"))
        saved_bytes = max(0, raw_bytes - out_bytes)
        savings_pct = round((saved_bytes * 100.0) / float(max(1, raw_bytes)), 1) if metrics_rows else 0.0
        out_rel = paths.format_lexical_rel(out_file)
        if rep is not None:
            rep.emitStep("pack", f"Writing {out_rel} ({len(metrics_rows)} sprints)")
        workspace.AtomicFileWriter.write_text_atomic(out_file, pack_text)
        audit_file = cls.saveAuditState(
            paths, [r["chat_id"] for r in metrics_rows], [r["sprint_id"] for r in metrics_rows], state_path=state_path
        )
        dispatch_res: Optional[Dict[str, Any]] = None
        if dispatch_mode:
            eff_scope = str(chat_scope).strip() if (chat_scope and str(chat_scope).strip()) else cls.resolveMcScope(paths, account=account)
            dispatch_res = cls._dispatchSafe(
                out_rel, dispatch_mode, cls.buildAuditPrompt(out_rel, len(metrics_rows), paths.projects_root), eff_scope, bridge_url, urlopen_fn
            )
        return {
            "mode": "compact" if compact else "full", "compact": bool(compact),
            "packed_count": len(metrics_rows), "chat_ids": [r["chat_id"] for r in metrics_rows],
            "sprint_ids": [r["sprint_id"] for r in metrics_rows], "metrics": metrics_rows,
            "tier_audit": collected["tier_audit"], "tier_audit_md": collected["tier_audit_md"],
            "transcript_rel_paths": [rel for rel, _ in active_entries],
            "full_transcript_rel_paths": [rel for rel, _ in collected["full_entries"]],
            "digest_rel_paths": [rel for rel, _ in collected["compact_entries"]],
            "output_path": str(out_file), "output_rel_path": out_rel,
            "output_bytes": out_bytes, "raw_pack_bytes": raw_bytes, "compact_pack_bytes": comp_bytes,
            "saved_bytes": saved_bytes, "savings_pct": savings_pct,
            "audit_state_rel_path": paths.format_lexical_rel(audit_file), "dispatch": dispatch_res,
        }


def _bindForensicAliases() -> None:
    """Bind legacy snake_case method descriptors onto ForensicPacker."""
    for alias, target in (
        ("parse_chat_selectors", "parseSelectors"),
        ("load_audit_state", "loadAuditState"),
        ("save_audit_state", "saveAuditState"),
        ("select_target_chat_ids", "selectTargetIds"),
        ("compute_sprint_metrics", "computeMetrics"),
        ("render_velocity_scorecard", "renderScorecard"),
        ("render_multi_file_pack", "renderMultiPack"),
        ("resolve_mission_control_scope", "resolveMcScope"),
        ("build_forensic_audit_prompt", "buildAuditPrompt"),
        ("dispatch_to_mission_control", "dispatchToMc"),
        ("pack_sprints", "packSprints"),
        ("_parse_timestamp_epoch", "_parseTsEpoch"),
        ("_load_sprint_ledgers_readonly", "_loadLedgersReadonly"),
        ("_infer_chat_sprint_id", "_inferChatSprintId"),
        ("_count_setup_turns", "_countSetupTurns"),
        ("_collect_packed_transcripts", "_collectTranscripts"),
    ):
        setattr(ForensicPacker, alias, ForensicPacker.__dict__[target])
    ForensicPacker._summarize_turn_stopwatches = FailureDigestor.summarizeStopwatches
    ForensicPacker._format_stopwatch_cell = FailureDigestor._formatStopwatchCell
    ForensicPacker._format_velocity_timing_summary = FailureDigestor._formatTimingSummary


_bindForensicAliases()
