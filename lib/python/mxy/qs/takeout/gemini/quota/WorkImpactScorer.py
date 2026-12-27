"""AST and Mode-B sprint work-output, self-churn, and KV-USD impact scorer."""

import json
from pathlib import Path
import re
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .CostCalibrator import CostCalibrator
from .ImpactParser import ImpactParser
from .QuotaReporter import QuotaReporter
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import takeout  # ProgressReporter
from mxy.qs.takeout.gemini import digest  # FailureDigestor, ForensicPacker, SprintEpisodeLedger, ThrashDetector

_FENCE_OPEN_RE = re.compile(r"^(\x60{3,}|~{3,})[^\n]*$")
_FILE_OPEN_RE = re.compile(
    r"^\[FILE:([^\s\]]+)(?:\s+PART=(\d+)/(\d+))?\]\s*$", re.IGNORECASE
)
_FILE_CLOSE_RE = re.compile(r"^\[/FILE:([^\s\]]+)\]\s*$", re.IGNORECASE)
_PATCH_OPEN_RE = re.compile(r"^\[PATCH:([^\s\]]+)\]\s*$", re.IGNORECASE)
_PATCH_CLOSE_RE = re.compile(r"^\[/PATCH:([^\s\]]+)\]\s*$", re.IGNORECASE)
_HUNK_HDR_RE = re.compile(
    r"^@@\s+(replace|insert_after|insert_before|delete)\s+(.+?)\s*$"
)
_PY_SYM_RE = re.compile(r"^([ \t]*)(?:async\s+def|def|class)\s+([A-Za-z_]\w*)\b")
_JS_CLASS_RE = re.compile(
    r"^\s*(?:export\s+(?:default\s+)?)?class\s+([A-Za-z_$][\w$]*)\b"
)
_JS_FN_RE = re.compile(
    r"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\("
)
_JS_ARROW_RE = re.compile(
    r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
    r"(?:async\s+)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>"
)
_JS_METH_RE = re.compile(
    r"^\s*(?:static\s+)?(?:async\s+)?(?:(?:get|set)\s+)?([A-Za-z_$][\w$]*)\s*\([^;]*$"
)
_JS_KEYWORDS = frozenset({
    "if", "for", "while", "switch", "catch", "return", "function",
    "typeof", "delete", "await", "yield", "super", "import", "export",
})
_PY_EXTS = frozenset({".py"})
_JS_EXTS = frozenset({".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx"})


class WorkImpactScorer:
    """Correlates Mode-B AST symbols, self-repair churn, and KV-cached USD."""

    SCHEMA_VERSION = 2
    LEDGER_FILENAME = "sprint_work_impact.jsonl"
    REPORT_FILENAME = "sprint_work_impact.md"

    @classmethod
    def ledgerPath(cls, paths: Any) -> Path:
        """Return canonical qs/data/bundles/sprint_work_impact.jsonl path."""
        return paths.bundlesDir() / cls.LEDGER_FILENAME

    @classmethod
    def reportPath(cls, paths: Any) -> Path:
        """Return canonical qs/data/bundles/sprint_work_impact.md path."""
        return paths.bundlesDir() / cls.REPORT_FILENAME

    @staticmethod
    def _normRelPath(raw_path: Any) -> str:
        """Normalize a workspace-relative POSIX path token."""
        return ImpactParser.normRelPath(raw_path)

    @staticmethod
    def _fmtTok(count: Optional[float | int]) -> str:
        """Format token count into a compact <=6-char ASCII label."""
        if count is None:
            return "n/a"
        val = max(0, int(round(float(count))))
        if val >= 1_000_000:
            return f"{val / 1_000_000.0 :.2f}M"[ : 6]
        if val >= 100_000:
            return f"{int(round(val / 1000.0))}k"
        if val >= 1_000:
            return f"{val / 1000.0 :.1f}k"
        return str(val)

    @classmethod
    def extractBlocks(cls, markdown: str) -> List[Dict[str, Any]]:
        """Extract settled closed Mode B FILE (with PARTs) and PATCH blocks."""
        return ImpactParser.extractBlocks(markdown)

    @classmethod
    def parseSymbols(
        cls, rel_path: str, body: str, parent_cls: str = ""
    ) -> Dict[str, int]:
        """Parse Python or JS classes and methods into symbol -> line_span."""
        return ImpactParser.parseSymbols(rel_path, body, parent_cls=parent_cls)

    @staticmethod
    def _isClassSymbol(sym: str) -> bool:
        """Return True when symbol names a class rather than a method or fn."""
        return ImpactParser.isClassSymbol(sym)

    @classmethod
    def parsePatchUnits(cls, rel_path: str, body: str) -> List[Dict[str, Any]]:
        """Split a Mode B PATCH payload into symbol-attributed hunk units."""
        return ImpactParser.parsePatchUnits(rel_path, body)

    @classmethod
    def _extractLedgerSets(
        cls, raw_ledger: Optional[Mapping[str, Any]]
    ) -> Tuple[Set[str], Set[str], bool]:
        """Extract (created_files, external_writes, has_created_meta) read-only."""
        return ImpactParser.extractLedgerSets(raw_ledger)

    @classmethod
    def _loadRichLedgers(cls, paths: Any) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
        """Read tasks/data/sprints/*.json read-only into chat_id and sprint_id maps."""
        p_root = getattr(paths, "projects_root", None)
        sp_dir = Path(p_root) / "tasks" / "data" / "sprints" if p_root else None
        by_cid: Dict[str, Dict[str, Any]] = {}
        by_sid: Dict[str, Dict[str, Any]] = {}
        if sp_dir is None or not sp_dir.is_dir():
            return by_cid, by_sid
        for p in sorted(sp_dir.glob("*.json")):
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                continue
            if not isinstance(raw, Mapping):
                continue
            entry = dict(raw)
            entry["_mtime"] = p.stat().st_mtime
            sid = str(raw.get("sprint_id") or p.stem).strip().lower()
            if sid:
                by_sid[sid] = entry
            by_sid[p.stem.lower()] = entry
            scopes = [
                raw.get("chat_id"), raw.get("sprint_chat_id"),
                raw.get("chat_scope"), *(raw.get("chat_ids") or ()),
            ]
            for b in raw.get("batches") or ():
                if isinstance(b, Mapping):
                    scopes.extend((b.get("chat_id"), b.get("chat_scope")))
            for sc in scopes:
                cid = digest.ThrashEraScorer._normScopeCid(sc)
                if cid:
                    by_cid[cid] = entry
        return by_cid, by_sid

    @classmethod
    def _applyFileBlock(
        cls, rel: str, blk: Mapping[str, Any], is_rep: bool, state: Dict[str, Any]
    ) -> int:
        """Record one settled FILE block into state and return churn LOC."""
        return ImpactParser.applyFileBlock(rel, blk, is_rep, state)

    @classmethod
    def _applyPatchBlock(
        cls, rel: str, blk: Mapping[str, Any], is_rep: bool, state: Dict[str, Any]
    ) -> Tuple[int, int]:
        """Record one settled PATCH block and return (gross_lines, churn_lines)."""
        return ImpactParser.applyPatchBlock(rel, blk, is_rep, state)

    @classmethod
    def _identifyRepairTurns(
        cls, chat: Any, setup_t: int, b_specs: Sequence[Mapping[str, Any]], comp_raw: Any
    ) -> Tuple[List[Any], Set[int], List[Dict[str, Any]]]:
        """Return (active_turns, repair_turn_ordinals, episode_rows)."""
        active_turns, _ = digest.FailureDigestor.splitPostSprintTurns(
            chat.turns, setup_t, b_specs, completed_at=comp_raw
        )
        episodes = digest.FailureDigestor.partitionEpisodes(
            chat.turns, setup_t, b_specs, completed_at=comp_raw
        )
        repair_ords: Set[int] = set()
        for ep in episodes:
            ep_pairs = list(ep.get("turns") or ())
            saw_write = False
            for t_ord, turn in ep_pairs:
                p_md = str(getattr(getattr(turn, "prompt", None), "markdown", "") or "")
                chans = digest.ThrashDetector._extractChannels(getattr(turn, "response", None))
                if digest.ForensicPacker._REPAIR_TURN_RE.search(p_md) or saw_write:
                    if not ("SPRINT_UPDATE" in chans and not (chans & {"FILE", "PATCH"})):
                        repair_ords.add(int(t_ord))
                if chans & {"FILE", "PATCH"}:
                    saw_write = True
        for pos, turn in enumerate(active_turns, start=1):
            t_ord = int(turn.turn_index) if getattr(turn, "turn_index", None) is not None else pos
            p_md = str(getattr(getattr(turn, "prompt", None), "markdown", "") or "")
            if digest.ForensicPacker._REPAIR_TURN_RE.search(p_md):
                repair_ords.add(t_ord)
        ep_rows = digest.SprintEpisodeLedger.buildChatEpisodes(chat)
        return active_turns, repair_ords, ep_rows

    @classmethod
    def _replayChatCosts(cls, chat: Any) -> Dict[str, Any]:
        """Replay Turn 1..N prefixes for visible and calibrated KV-cached USD."""
        acct = str(getattr(chat, "account", "") or "")
        prov = str(getattr(chat, "provider", "gemini") or "gemini")
        samples = [t for t in chat.turns if float(getattr(t, "timestamp_epoch", 0.0) or 0.0) > 0.0]
        cal_meta = CostCalibrator.calibrateRate(samples)
        rate = float(cal_meta["tok_per_sec"])
        cal = CostCalibrator(default_tok_per_sec=rate)
        base_rows = [QuotaReporter.turnTelemetry(t, account=acct, provider=prov) for t in chat.turns]
        opt_tps = rate if int(cal_meta["sample_count"]) > 0 else None
        enriched = cal.enrichTurns(chat, base_rows, tok_per_sec=opt_tps)
        c_sum = CostCalibrator.summarizeRows(enriched)
        vis_tok = sum(
            int(r.get("delta_input_tokens") or 0) + int(r.get("visible_output_tokens") or 0)
            for r in enriched
        )
        delta_tok = sum(
            int(r.get("delta_input_tokens") or 0) + int(r.get("calibrated_output_tokens") or 0)
            for r in enriched
        )
        cum_tok = int(c_sum.get("calibrated_cumulative_tokens") or delta_tok)
        kv_vis = round(float(c_sum.get("kv_cached_visible_usd") or 0.0), 4)
        kv_cal = round(float(c_sum.get("kv_cached_calibrated_usd") or 0.0), 4)
        unc_vis = round(float(c_sum.get("uncached_visible_usd") or 0.0), 4)
        unc_cal = round(float(c_sum.get("uncached_calibrated_usd") or 0.0), 4)
        return {
            "verified_visible_usd": kv_vis,
            "calibrated_thinking_usd": kv_cal,
            "kv_cached_visible_usd": kv_vis,
            "kv_cached_usd": kv_cal,
            "uncached_visible_usd": unc_vis,
            "uncached_usd": unc_cal,
            "implicit_kv_discount_usd": round(float(c_sum.get("implicit_kv_discount_usd") or 0.0), 4),
            "thinking_tax_usd": round(float(c_sum.get("thinking_tax_usd") or 0.0), 4),
            "le_200k_kv_calibrated_usd": round(float(c_sum.get("le_200k_kv_calibrated_usd") or 0.0), 4),
            "gt_200k_kv_calibrated_usd": round(float(c_sum.get("gt_200k_kv_calibrated_usd") or 0.0), 4),
            "visible_tokens": vis_tok,
            "calibrated_tokens": delta_tok,
            "cumulative_tokens": cum_tok,
        }

    @classmethod
    def _tallySymbolsAndFiles(
        cls, state: Mapping[str, Any], l_created: Set[str], l_writes: Set[str], has_c_meta: bool
    ) -> Dict[str, Any]:
        """Reconcile created vs. patched files, net LOC, and symbol tallies."""
        return ImpactParser.tallyImpact(state, l_created, l_writes, has_c_meta)

    @classmethod
    def scoreChat(
        cls,
        chat: Any,
        ledger: Optional[Mapping[str, Any]] = None,
        source_sig: str = "",
    ) -> Dict[str, Any]:
        """Compute AST/Mode-B work output, self-churn, and dual USD/symbol."""
        l_map = ledger if isinstance(ledger, Mapping) else {}
        setup_t = digest.ForensicPacker._countSetupTurns(chat.turns)
        _, b_specs = digest.FailureDigestor._renderSetupSection(chat.turns, setup_t)
        active_turns, repair_ords, ep_rows = cls._identifyRepairTurns(
            chat, setup_t, b_specs, l_map.get("completed_at")
        )
        state: Dict[str, Any] = {
            "first_chan": {}, "file_gross": {}, "file_base": {},
            "patch_units": {}, "seen_units": set(), "churn_units": set(), "sym_ops": {},
        }
        gross_lines = churn_lines = file_blocks = patch_blocks = 0
        for pos, turn in enumerate(active_turns, start=1):
            if digest.ThrashDetector.detectCannedError(turn) is not None:
                continue
            t_ord = int(turn.turn_index) if getattr(turn, "turn_index", None) is not None else pos
            is_rep = t_ord in repair_ords
            r_md = str(getattr(getattr(turn, "response", None), "markdown", "") or "")
            for blk in cls.extractBlocks(r_md):
                rel = blk["rel_path"]
                if blk["channel"] == "FILE":
                    file_blocks += 1
                    gross_lines += int(blk["line_count"])
                    churn_lines += cls._applyFileBlock(rel, blk, is_rep, state)
                else:
                    patch_blocks += 1
                    g_add, c_add = cls._applyPatchBlock(rel, blk, is_rep, state)
                    gross_lines += g_add
                    churn_lines += c_add
        l_created, l_writes, has_c_meta = cls._extractLedgerSets(l_map)
        tallies = cls._tallySymbolsAndFiles(state, l_created, l_writes, has_c_meta)
        costs = cls._replayChatCosts(chat)
        churn_lines = min(gross_lines, churn_lines)
        churn_ratio = round(churn_lines / float(max(1, gross_lines)), 4) if gross_lines > 0 else 0.0
        net_sym = tallies["net_symbols"]
        sid = (
            str(l_map.get("sprint_id") or "").strip()
            or digest.ForensicPacker._inferChatSprintId(chat)
        ).replace("\x60", "")
        _, end_ymd = chat.dateSpanYmd()
        rep_turns = sum(int(e.get("repair_turns") or 0) for e in ep_rows)
        return {
            "schema_version": cls.SCHEMA_VERSION, "source_sig": source_sig,
            "sprint_id": sid, "chat_id": str(chat.chat_id),
            "date_ymd": end_ymd or "0000-00-00",
            "status": str(l_map.get("status") or "ARCHIVED").replace("\x60", ""),
            "engine_version": digest.ThrashEraScorer.resolveVersion(chat, l_map),
            "episode_count": len(ep_rows), "repair_turns": rep_turns,
            "file_blocks": file_blocks, "patch_blocks": patch_blocks,
            **tallies, "gross_lines": gross_lines,
            "self_churn_lines": churn_lines, "self_churn_units": len(state["churn_units"]),
            "self_churn_ratio": churn_ratio, "self_churn_pct": round(churn_ratio * 100.0, 1),
            **costs,
            "visible_usd_per_symbol": round(costs["verified_visible_usd"] / net_sym, 4) if net_sym > 0 else None,
            "usd_per_symbol": round(costs["kv_cached_usd"] / net_sym, 4) if net_sym > 0 else None,
            "tokens_per_symbol": round(costs["calibrated_tokens"] / net_sym, 1) if net_sym > 0 else None,
            "cum_tokens_per_symbol": round(costs["cumulative_tokens"] / net_sym, 1) if net_sym > 0 else None,
        }

    @classmethod
    def scoreEpisode(cls, episode: Mapping[str, Any]) -> Dict[str, Any]:
        """Compute per-episode net AST methods, classes, LOC, and active hours."""
        raw_turns = list(episode.get("turns") or ())
        turn_objs = [t[1] if isinstance(t, tuple) and len(t) == 2 else t for t in raw_turns]
        state: Dict[str, Any] = {
            "first_chan": {}, "file_gross": {}, "file_base": {},
            "patch_units": {}, "seen_units": set(), "churn_units": set(), "sym_ops": {},
        }
        gross_lines = 0
        saw_write = False
        wall_ms_total = 0
        has_wall = False
        for turn in turn_objs:
            if digest.ThrashDetector.detectCannedError(turn) is not None:
                continue
            w_raw = getattr(turn, "turnWallMs", getattr(turn, "turn_wall_ms", None))
            w_ms = w_raw() if callable(w_raw) else w_raw
            if w_ms is not None and int(w_ms) > 0:
                wall_ms_total += int(w_ms)
                has_wall = True
            p_md = str(getattr(getattr(turn, "prompt", None), "markdown", "") or "")
            is_rep = bool(saw_write or digest.ForensicPacker._REPAIR_TURN_RE.search(p_md))
            r_md = str(getattr(getattr(turn, "response", None), "markdown", "") or "")
            blocks = cls.extractBlocks(r_md)
            for blk in blocks:
                rel = blk["rel_path"]
                if blk["channel"] == "FILE":
                    gross_lines += int(blk["line_count"])
                    cls._applyFileBlock(rel, blk, is_rep, state)
                else:
                    g_add, _ = cls._applyPatchBlock(rel, blk, is_rep, state)
                    gross_lines += g_add
            if blocks:
                saw_write = True
        tallies = cls._tallySymbolsAndFiles(state, set(), set(), False)
        active_sec: Optional[float] = round(wall_ms_total / 1000.0, 2) if has_wall else None
        if active_sec is None and turn_objs:
            est = digest.FailureDigestor.computeActiveExec(turn_objs)
            active_sec = round(float(est), 2) if est is not None and float(est) > 0.0 else None
        if active_sec is None and episode.get("wall_sec") is not None:
            active_sec = round(float(episode["wall_sec"]), 2)
        net_mth = int(tallies["methods_added"]) + int(tallies["methods_modified"])
        net_cls = int(tallies["classes_added"]) + int(tallies["classes_modified"])
        return {
            "net_methods": net_mth,
            "net_classes": net_cls,
            "net_symbols": int(tallies["net_symbols"]),
            "net_lines": int(tallies["net_lines"]),
            "gross_lines": gross_lines,
            "active_sec": active_sec,
            "active_hours": round(active_sec / 3600.0, 6) if active_sec and active_sec > 0.0 else None,
        }

    @classmethod
    def loadLedger(
        cls, paths: Any, ledger_path: Optional[Path] = None
    ) -> List[Dict[str, Any]]:
        """Load persisted sprint work-impact rows from sprint_work_impact.jsonl."""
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
        rich_ledgers: Mapping[str, Dict[str, Any]],
        sigs: Mapping[str, str],
        account: Optional[str],
        rep: Any,
        headers_by_cid: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
    ) -> Tuple[List[Dict[str, Any]], int, int]:
        """Hydrate uncached sprint chats at bounded cadence and score impact."""
        miss_set = set(miss_ids)
        miss_total = len(miss_ids)
        hydrated_map: Dict[str, Any] = {}
        if miss_total > 0:
            chunk_sz = 1 if miss_total <= 8 else max(4, (miss_total + 5) // 6)
            done = 0
            for start in range(0, miss_total, chunk_sz):
                chunk = list(miss_ids[start : start + chunk_sz])
                hydrated_map.update(
                    digest.ForensicPacker._hydrateTargets(
                        paths, chunk, account, headers_by_cid=headers_by_cid
                    )
                )
                done += len(chunk)
                if rep is not None:
                    rep.emitStep(
                        "impact",
                        f"Scoring sprint work impact ({chunk[-1][ : 8]})",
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
                cls.scoreChat(chat, ledger=rich_ledgers.get(cid), source_sig=sigs[cid])
            )
        return merged, reused_cnt, hydrated_cnt

    @classmethod
    def syncLedger(
        cls,
        paths: Any,
        account: Optional[str] = None,
        ledger_path: Optional[Path] = None,
        force: bool = False,
        clock_fn: Callable[[], float] = time.perf_counter,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Incrementally score sprints into sprint_work_impact.jsonl."""
        t0 = clock_fn()
        rep = takeout.ProgressReporter.coerce(progress, use_scoped_default=False)
        target = Path(ledger_path) if ledger_path is not None else cls.ledgerPath(paths)
        existing = (
            {}
            if force
            else {str(r["chat_id"]).lower(): r for r in cls.loadLedger(paths, target) if r.get("chat_id")}
        )
        sprint_cids, ledger_by_cid, sigs, headers_by_cid = (
            digest.SprintEpisodeLedger._discoverSprintTargets(paths, account=account, progress=rep)
        )
        rich_by_cid, rich_by_sid = cls._loadRichLedgers(paths)
        merged_ledgers: Dict[str, Dict[str, Any]] = {}
        for cid in sprint_cids:
            base_l = dict(ledger_by_cid.get(cid) or {})
            sid_low = str(base_l.get("sprint_id") or "").strip().lower()
            rich_l = rich_by_cid.get(cid.lower()) or (rich_by_sid.get(sid_low) if sid_low else None)
            if rich_l is not None:
                base_l = {**rich_l, **base_l, "batches": rich_l.get("batches") or base_l.get("batches")}
                sigs[cid] = f"{sigs[cid]}:{float(rich_l.get('_mtime') or 0.0) :.3f}"
            merged_ledgers[cid] = base_l
        miss_ids = [
            cid for cid in sprint_cids
            if cid not in existing
            or existing[cid].get("source_sig") != sigs[cid]
            or existing[cid].get("schema_version") != cls.SCHEMA_VERSION
        ]
        merged, reused_cnt, hydrated_cnt = cls._hydrateMissing(
            paths, sprint_cids, miss_ids, existing, merged_ledgers,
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

    @classmethod
    def summarizeImpact(cls, rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """Aggregate work-output, self-churn, and dual visible/calibrated USD."""
        sum_int = lambda k: sum(int(r.get(k) or 0) for r in rows)
        f_new, f_pat = sum_int("files_created"), sum_int("files_patched")
        c_add, c_mod = sum_int("classes_added"), sum_int("classes_modified")
        m_add, m_mod = sum_int("methods_added"), sum_int("methods_modified")
        net_sym = sum_int("net_symbols")
        gross_ln, net_ln = sum_int("gross_lines"), sum_int("net_lines")
        churn_ln = sum_int("self_churn_lines")
        kv_usd = round(sum(float(r.get("calibrated_thinking_usd", r.get("kv_cached_usd", 0.0)) or 0.0) for r in rows), 4)
        vis_usd = round(sum(float(r.get("verified_visible_usd", r.get("kv_cached_visible_usd", r.get("kv_cached_usd", 0.0))) or 0.0) for r in rows), 4)
        unc_usd = round(sum(float(r.get("uncached_usd") or 0.0) for r in rows), 4)
        unc_vis = round(sum(float(r.get("uncached_visible_usd", r.get("uncached_usd", 0.0)) or 0.0) for r in rows), 4)
        disc_usd = round(sum(float(r.get("implicit_kv_discount_usd") or 0.0) for r in rows), 4)
        tax_usd = round(sum(float(r.get("thinking_tax_usd", max(0.0, float(r.get("kv_cached_usd") or 0.0) - float(r.get("verified_visible_usd", r.get("kv_cached_usd", 0.0)) or 0.0))) or 0.0) for r in rows), 4)
        le_kv = round(sum(float(r.get("le_200k_kv_calibrated_usd") or 0.0) for r in rows), 4)
        gt_kv = round(sum(float(r.get("gt_200k_kv_calibrated_usd") or 0.0) for r in rows), 4)
        cal_tok, cum_tok = sum_int("calibrated_tokens"), sum_int("cumulative_tokens")
        churn_ratio = round(churn_ln / float(max(1, gross_ln)), 4) if gross_ln > 0 else 0.0
        ordered = sorted(
            (dict(r) for r in rows),
            key=lambda r: (str(r.get("date_ymd") or ""), int(r.get("net_symbols") or 0), str(r.get("sprint_id") or "")),
            reverse=True,
        )
        return {
            "sprint_count": len(rows),
            "code_sprint_count": sum(1 for r in rows if int(r.get("gross_lines") or 0) > 0),
            "churn_sprint_count": sum(1 for r in rows if int(r.get("self_churn_lines") or 0) > 0),
            "files_created": f_new, "files_patched": f_pat,
            "classes_added": c_add, "classes_modified": c_mod,
            "methods_added": m_add, "methods_modified": m_mod,
            "net_symbols": net_sym, "gross_lines": gross_ln, "net_lines": net_ln,
            "self_churn_lines": churn_ln, "self_churn_ratio": churn_ratio,
            "self_churn_pct": round(churn_ratio * 100.0, 1),
            "verified_visible_usd": vis_usd, "calibrated_thinking_usd": kv_usd,
            "kv_cached_visible_usd": vis_usd, "kv_cached_usd": kv_usd,
            "uncached_visible_usd": unc_vis, "uncached_usd": unc_usd,
            "implicit_kv_discount_usd": disc_usd, "thinking_tax_usd": tax_usd,
            "le_200k_kv_calibrated_usd": le_kv, "gt_200k_kv_calibrated_usd": gt_kv,
            "calibrated_tokens": cal_tok, "cumulative_tokens": cum_tok,
            "visible_usd_per_symbol": round(vis_usd / net_sym, 4) if net_sym > 0 else None,
            "usd_per_symbol": round(kv_usd / net_sym, 4) if net_sym > 0 else None,
            "tokens_per_symbol": round(cal_tok / net_sym, 1) if net_sym > 0 else None,
            "sprints": ordered,
        }

    @classmethod
    def _formatRowLine(cls, row: Mapping[str, Any]) -> str:
        """Format one sprint row within <=79 zero-backtick ASCII columns."""
        sid = (str(row.get("sprint_id") or "") or str(row.get("chat_id") or "")[ : 8])[ : 12]
        f_cell = f"{int(row.get('files_created') or 0)}+{int(row.get('files_patched') or 0)}"[ : 4]
        c_tot = int(row.get("classes_added") or 0) + int(row.get("classes_modified") or 0)
        m_tot = int(row.get("methods_added") or 0) + int(row.get("methods_modified") or 0)
        cm_cell = f"{c_tot}/{m_tot}"[ : 5]
        loc_cell = f"{cls._fmtTok(row.get('net_lines'))}/{cls._fmtTok(row.get('gross_lines'))}"[ : 7]
        pct = float(row.get("self_churn_pct") or 0.0)
        ch_cell = (f"{pct :4.0f}%" if pct >= 10.0 else f"{pct :3.1f}%")[ : 5]
        vis_u = float(row.get("verified_visible_usd", row.get("kv_cached_visible_usd", row.get("kv_cached_usd", 0.0))) or 0.0)
        cal_u = float(row.get("calibrated_thinking_usd", row.get("kv_cached_usd", 0.0)) or 0.0)
        vis_cell, cal_cell = f"{vis_u :6.2f}"[ : 6], f"{cal_u :6.2f}"[ : 6]
        ups = row.get("usd_per_symbol")
        ups_cell = ("n/a" if ups is None else (f"{float(ups) :5.2f}" if float(ups) < 100.0 else f"{float(ups) :5.0f}"))[ : 5]
        tps_cell = cls._fmtTok(row.get("tokens_per_symbol"))[ : 5]
        return (
            f"{sid :12s} | {f_cell :>4s} | {cm_cell :>5s} | {loc_cell :>7s} | "
            f"{ch_cell :>5s} | {vis_cell :>6s} | {cal_cell :>6s} | {ups_cell :>5s} | {tps_cell :>5s}"
        )

    @classmethod
    def renderTable(
        cls,
        summary: Mapping[str, Any],
        top_n: int = 20,
        elapsed_ms: Optional[float] = None,
    ) -> str:
        """Render <=80-column zero-backtick Sprint Impact vs. Busy-Work table."""
        sp_n = int(summary.get("sprint_count") or 0)
        f_new, f_pat = int(summary.get("files_created") or 0), int(summary.get("files_patched") or 0)
        c_tot = int(summary.get("classes_added") or 0) + int(summary.get("classes_modified") or 0)
        m_tot = int(summary.get("methods_added") or 0) + int(summary.get("methods_modified") or 0)
        net_sym = int(summary.get("net_symbols") or 0)
        net_ln, grs_ln = int(summary.get("net_lines") or 0), int(summary.get("gross_lines") or 0)
        ch_ln, ch_pct = int(summary.get("self_churn_lines") or 0), float(summary.get("self_churn_pct") or 0.0)
        vis_u = float(summary.get("verified_visible_usd", summary.get("kv_cached_usd", 0.0)) or 0.0)
        kv_u = float(summary.get("calibrated_thinking_usd", summary.get("kv_cached_usd", 0.0)) or 0.0)
        unc_vis = float(summary.get("uncached_visible_usd", summary.get("uncached_usd", 0.0)) or 0.0)
        unc_u = float(summary.get("uncached_usd") or 0.0)
        disc_u = float(summary.get("implicit_kv_discount_usd") or 0.0)
        ups = summary.get("usd_per_symbol")
        ups_txt = f"{float(ups) :.2f} USD" if ups is not None else "n/a"
        tps_txt = cls._fmtTok(summary.get("tokens_per_symbol"))
        ms_sfx = f" | {elapsed_ms :.1f}ms" if elapsed_ms is not None else ""
        lines: List[str] = [
            "# Sprint Work-Output Impact vs. Self-Repair Churn",
            "",
            f"- Sprints: {sp_n} | Files: +{f_new} new / ~{f_pat} patched | "
            f"Symbols: {net_sym} ({c_tot} cls, {m_tot} mth){ms_sfx}",
            f"- LOC: {net_ln} net / {grs_ln} gross | Self-Churn: {ch_ln}L ({ch_pct :.1f}%) | "
            f"Rate: {ups_txt}/sym ({tps_txt} tok/sym)",
            f"- Verified Visible-Token Cost: KV {vis_u :.2f} | Stateless {unc_vis :.2f} USD",
            f"- Calibrated Thinking-Adjusted API Cost: KV {kv_u :.2f} | Unc {unc_u :.2f} | Disc -{disc_u :.2f}",
            "",
            "Sprint ID    |  F+~ | Cls/M | Net/Grs | Chrn% |  VisKV |  CalKV | USD/S | Tok/S",
            "-------------+------+-------+---------+-------+--------+--------+-------+------",
        ]
        shown = list(summary.get("sprints") or ())[ : max(0, int(top_n))]
        if not shown:
            lines.append("(no sprints) |  0+0 |   0/0 |     0/0 |  0.0% |   0.00 |   0.00 |   n/a |   n/a")
        for r in shown:
            lines.append(cls._formatRowLine(r))
        clean = [
            ln.replace("\x60", "").replace("\x24", "USD ").replace("\u2014", "--")[ : 80]
            for ln in lines
        ]
        return "\n".join(clean) + "\n"

    @classmethod
    def runAudit(
        cls,
        paths: Any,
        account: Optional[str] = None,
        output_path: Optional[str | Path] = None,
        force: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Sync sprint work-impact ledger, render <=80-col report, and persist."""
        rep = takeout.ProgressReporter.coerce(progress, use_scoped_default=False)
        sync_res = cls.syncLedger(paths=paths, account=account, force=force, progress=rep)
        summary = cls.summarizeImpact(sync_res["rows"])
        impact_md = cls.renderTable(summary, elapsed_ms=sync_res["elapsed_ms"])
        out_file = (
            Path(output_path).expanduser().resolve()
            if output_path is not None
            else cls.reportPath(paths).resolve()
        )
        out_rel = paths.lexicalRel(out_file)
        out_file.parent.mkdir(parents=True, exist_ok=True)
        workspace.AtomicFileWriter.write_text_atomic(out_file, impact_md)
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
            "impact_markdown": impact_md,
        }


def _bindImpactAliases() -> None:
    """Bind legacy snake_case method descriptors onto WorkImpactScorer."""
    for alias, target in (
        ("ledger_path", "ledgerPath"),
        ("report_path", "reportPath"),
        ("extract_blocks", "extractBlocks"),
        ("parse_symbols", "parseSymbols"),
        ("parse_patch_units", "parsePatchUnits"),
        ("score_chat", "scoreChat"),
        ("score_episode", "scoreEpisode"),
        ("load_ledger", "loadLedger"),
        ("sync_ledger", "syncLedger"),
        ("summarize_impact", "summarizeImpact"),
        ("render_table", "renderTable"),
        ("run_audit", "runAudit"),
    ):
        setattr(WorkImpactScorer, alias, WorkImpactScorer.__dict__[target])


_bindImpactAliases()
