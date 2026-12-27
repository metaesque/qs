"""Incremental sub-300ms Layer-0 sprint episode JSONL ledger and Era Pareto."""

import json
from pathlib import Path
import re
import statistics
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .FailureDigestor import FailureDigestor
from .ForensicPacker import ForensicPacker
from .TierAuditAnalyzer import TierAuditAnalyzer
from mxy import qs  # ProviderSpec
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import takeout  # ProgressReporter
from mxy.qs.takeout.gemini import catalog  # ChatCatalog, HeaderCache
def _resolveLedgerMeta(
    ledger_map: Mapping[str, Any], projects_root: Optional[Path] = None
) -> Tuple[List[Dict[str, Any]], str, str]:
    """Read optional batches, kind, and engine_version from a sprint ledger."""
    raw_doc: Mapping[str, Any] = {}
    l_rel = str(ledger_map.get("ledger_rel") or "").strip()
    if l_rel and projects_root is not None:
        l_path = Path(projects_root) / l_rel
        if l_path.is_file():
            try:
                loaded = json.loads(l_path.read_text(encoding="utf-8"))
                if isinstance(loaded, Mapping):
                    raw_doc = loaded
            except (OSError, ValueError, TypeError):
                raw_doc = {}
    raw_batches = ledger_map.get("batches") or raw_doc.get("batches") or ()
    batches = [dict(b) for b in raw_batches if isinstance(b, Mapping)]
    kind = str(ledger_map.get("kind") or raw_doc.get("kind") or "impl").strip() or "impl"
    ver = str(
        ledger_map.get("engine_version")
        or raw_doc.get("engine_version")
        or raw_doc.get("gemx_version")
        or ""
    ).strip()
    return batches, kind, ver
def _mergeBatchSpecs(
    blueprint_specs: Sequence[Mapping[str, Any]],
    ledger_batches: Sequence[Mapping[str, Any]],
) -> List[Dict[str, Any]]:
    """Merge active sprint ledger batch model/tier fields onto Blueprint specs."""
    merged = [dict(s) for s in blueprint_specs if isinstance(s, Mapping)]
    by_id = {str(s.get("id") or "").strip().lower(): s for s in merged if s.get("id")}
    for lb in ledger_batches:
        bid = str(lb.get("id") or "").strip()
        if not bid:
            continue
        target = by_id.get(bid.lower())
        if target is None:
            row = dict(lb)
            merged.append(row)
            by_id[bid.lower()] = row
            continue
        for key in ("model", "tier", "gear", "title", "expected_files"):
            if lb.get(key) and not target.get(key):
                target[key] = lb[key]
    return merged

_GEMX_VER_RE = re.compile(r"\bGemX(?:\s+HUD)?\s+v(\d+\.\d+(?:\.\d+)?)\b", re.IGNORECASE)
_BRACKET_ERR_TAG_RE = re.compile(r"\[([A-Z][A-Z0-9]*_[A-Z0-9_]{2,58})\]")
_HTTP_409_RE = re.compile(
    r"(?:\bHTTP[/\s-]*409\b|\b409\s+Conflict\b|Disk conflict on \S+|\bPAUSED_CONFLICT\b)",
    re.IGNORECASE,
)
_Quar_PROMPT_RE = re.compile(
    r"(?:MODE\s+B\s+422\s+QUARANTINE|SYNTAX\s*/\s*SCHEMA\s+QUARANTINE|Quarantine\s+Error:\s*422|\b422\s+preflight\b)",
    re.IGNORECASE,
)
_VERIFIER_BANNER_RE = re.compile(
    r"^===\s*Static verifier\s+([A-Za-z0-9_.-]+)(?:\s*\(([^)]+)\))?\s*===",
)
_FAIL_TEST_RE = re.compile(
    r"^(?:E\|\s*)?(?:FAIL|ERROR):\s+([A-Za-z_][A-Za-z0-9_./:-]{2,96})"
)
_TAP_FAIL_RE = re.compile(r"^not ok\s+\d+\s+-\s+([A-Za-z0-9_./:-]{2,96})")
_NON_422_TAGS = frozenset({
    "SPRINT_UPDATE", "RECORDS_JSONL", "SPRINT_ISSUES_JSONL",
    "WMC_KV", "WMC_FILE_PAD", "WMC_BLOCK_RECEIPTS", "OO_HEADROOM",
})


class SprintEpisodeLedger:
    """Scans archived sprints into sprint_episodes.jsonl and Era Pareto tables."""

    SCHEMA_VERSION = 2
    LEDGER_FILENAME = "sprint_episodes.jsonl"
    PARETO_FILENAME = "sprint_era_pareto.md"

    @classmethod
    def ledgerPath(cls, paths: Any) -> Path:
        """Return canonical qs/data/bundles/sprint_episodes.jsonl path."""
        return paths.bundlesDir() / cls.LEDGER_FILENAME

    @classmethod
    def paretoPath(cls, paths: Any) -> Path:
        """Return canonical qs/data/bundles/sprint_era_pareto.md path."""
        return paths.bundlesDir() / cls.PARETO_FILENAME

    @classmethod
    def inferEngineVersion(
        cls, chat: Any, ledger: Optional[Mapping[str, Any]] = None
    ) -> str:
        """Infer compact engine era or version slug from ledger and turns."""
        l_ver = str((ledger or {}).get("engine_version") or "").strip()
        if l_ver:
            return re.sub(r"[^A-Za-z0-9_.-]+", "-", l_ver)[ : 12]
        saw_sw = saw_ladder = saw_contract = saw_auto = False
        for turn in getattr(chat, "turns", ()) or ():
            if getattr(turn, "turn_wall_ms", None) is not None:
                saw_sw = True
            p_md = str(getattr(turn.prompt, "markdown", "") or "")
            r_md = str(getattr(turn.response, "markdown", "") or "")
            m_ver = _GEMX_VER_RE.search(p_md) or _GEMX_VER_RE.search(r_md)
            if m_ver:
                return f"v{m_ver.group(1)}"[ : 12]
            if "Capability Ladder & Gear Routing" in p_md:
                saw_ladder = True
            if "PRE-BATCH MECHANICAL CONTRACT" in p_md or "[PATCH:" in r_md:
                saw_contract = True
            if "AUTO-SPRINT BATCH" in p_md:
                saw_auto = True
        if saw_sw or saw_ladder:
            return "era4-telem"
        if saw_contract:
            return "era3-patch"
        return "era2-sprint" if saw_auto else "era1-early"

    @staticmethod
    def _scanVerifierAndTestFailures(
        prompt_md: str, verifiers: List[str], tests: List[str]
    ) -> None:
        """Extract failing static verifiers and unit tests from a turn prompt."""
        active_v: Optional[str] = None
        active_ok = False
        for raw_ln in (prompt_md or "").splitlines():
            s = raw_ln.strip()
            m_vb = _VERIFIER_BANNER_RE.match(s)
            if m_vb:
                if active_v and not active_ok and active_v not in verifiers:
                    verifiers.append(active_v)
                detail = m_vb.group(2) or ""
                m_cls = re.search(r"([A-Za-z0-9_]+Verifier)\.py", detail)
                active_v = m_cls.group(1) if m_cls else m_vb.group(1)
                active_ok = False
                continue
            if s.startswith("==="):
                if active_v and not active_ok and active_v not in verifiers:
                    verifiers.append(active_v)
                active_v = None
                continue
            if active_v and (s.startswith("[OK]") or " OK]" in s):
                active_ok = True
                continue
            m_ft = _FAIL_TEST_RE.match(s) or _TAP_FAIL_RE.match(s)
            if m_ft:
                tok = m_ft.group(1).strip()
                if not re.match(r"^\d+/\d+$", tok):
                    dst = verifiers if tok.endswith("Verifier") else tests
                    if tok not in dst:
                        dst.append(tok)

    @classmethod
    def extractFailureSignals(
        cls, episode_turns: Sequence[Tuple[int, Any]]
    ) -> Dict[str, Any]:
        """Extract exact 422 tags, HTTP 409 count, failing verifiers, and tests."""
        tags_422: List[str] = []
        verifiers: List[str] = []
        tests: List[str] = []
        http_409 = repairs = splits = 0
        for _, turn in episode_turns:
            p_md = str(getattr(turn.prompt, "markdown", "") or "")
            r_md = str(getattr(turn.response, "markdown", "") or "")
            chans = {str(c).upper() for c in (turn.response.capture_channels or ())}
            if ForensicPacker._REPAIR_TURN_RE.search(p_md) or _Quar_PROMPT_RE.search(p_md):
                repairs += 1
            if "SPRINT_UPDATE" in chans or "[SPRINT_UPDATE]" in r_md:
                splits += 1
            if _HTTP_409_RE.search(p_md):
                http_409 += 1
            is_q = bool(_Quar_PROMPT_RE.search(p_md))
            before_n = len(tags_422)
            for tag in _BRACKET_ERR_TAG_RE.findall(p_md):
                if tag not in _NON_422_TAGS and tag not in tags_422:
                    tags_422.append(tag)
            if is_q and len(tags_422) == before_n:
                fb = (
                    "PYTHON_SYNTAX_ERROR"
                    if "SyntaxError" in p_md
                    else ("SCHEMA_INVALID_422" if "Invalid [SPRINT]" in p_md or "JSONDecodeError" in p_md else "QUARANTINE_422")
                )
                if fb not in tags_422:
                    tags_422.append(fb)
            cls._scanVerifierAndTestFailures(p_md, verifiers, tests)
        eff_repairs = max(repairs, max(0, len(episode_turns) - 1) - splits)
        return {
            "repair_turns": eff_repairs,
            "split_count": splits,
            "tags_422": tags_422,
            "http_409_count": http_409,
            "failing_verifiers": verifiers,
            "failing_tests": tests,
        }

    @classmethod
    def buildChatEpisodes(
        cls,
        chat: Any,
        ledger: Optional[Mapping[str, Any]] = None,
        source_sig: str = "",
        tier_cfg: Optional[Mapping[str, Any]] = None,
        projects_root: Optional[Path] = None,
    ) -> List[Dict[str, Any]]:
        """Extract enriched JSONL-ready episode rows for one sprint Chat."""
        ledger_map = dict(ledger or {})
        l_batches, sp_kind, l_ver = _resolveLedgerMeta(ledger_map, projects_root)
        if l_ver and not ledger_map.get("engine_version"):
            ledger_map["engine_version"] = l_ver
        eff_cfg = tier_cfg if tier_cfg is not None else TierAuditAnalyzer.loadTierConfig(projects_root)
        metrics = ForensicPacker.computeMetrics(chat, ledger_map)
        setup_t = int(metrics.get("setup_turns") or 0)
        _, raw_specs = FailureDigestor._renderSetupSection(chat.turns, setup_t)
        b_specs = _mergeBatchSpecs(raw_specs, l_batches)
        era = cls.inferEngineVersion(chat, ledger_map)
        episodes = FailureDigestor.partitionEpisodes(
            chat.turns, setup_t, b_specs, completed_at=metrics.get("completed_at"),
            ledger=ledger_map, engine_version=era, tier_cfg=eff_cfg, sprint_kind=sp_kind,
        )
        rows: List[Dict[str, Any]] = []
        for ep_idx, ep in enumerate(episodes, start=1):
            t_pairs = list(ep.get("turns") or ())
            ep_turns = [t for _, t in t_pairs]
            first_num = int(t_pairs[0][0]) if t_pairs else 1
            prev_anchor = (
                getattr(chat.turns[first_num - 2], "timestamp_epoch", None)
                if first_num >= 2 and (first_num - 2) < len(chat.turns)
                else metrics.get("started_at")
            )
            act_sec = FailureDigestor.computeActiveExec(ep_turns, started_at=prev_anchor)
            sig_meta = cls.extractFailureSignals(t_pairs)
            ep_ymd = (str(getattr(ep_turns[-1], "date_ymd", "") or "") if ep_turns else "") or str(metrics.get("date_ymd") or "0000-00-00")
            rows.append({
                "schema_version": cls.SCHEMA_VERSION, "source_sig": source_sig,
                "engine_version": era, "sprint_id": str(metrics["sprint_id"]),
                "chat_id": str(chat.chat_id), "batch_id": str(ep.get("batch_id") or f"B{ep_idx}"),
                "episode_index": ep_idx, "date_ymd": ep_ymd,
                "status": str(metrics.get("status") or "ARCHIVED"),
                "model_slug": qs.ProviderSpec.normModelSlug(ep.get("model_slug")),
                "provenance_source": str(ep.get("provenance_source") or "unverified"),
                "gear": str(ep.get("gear") or "MED").upper(),
                "file_count": int(ep.get("file_count") or 0),
                "file_count_bucket": str(ep.get("file_count_bucket") or TierAuditAnalyzer.fileCountBucket(int(ep.get("file_count") or 0))),
                "patch_vs_file": str(ep.get("patch_vs_file") or "NONE").upper(),
                "one_shot": bool(ep.get("one_shot")), "turn_count": len(t_pairs),
                "repair_turns": sig_meta["repair_turns"], "split_count": sig_meta["split_count"],
                "active_exec_sec": act_sec, "tags_422": sig_meta["tags_422"],
                "http_409_count": sig_meta["http_409_count"],
                "failing_verifiers": sig_meta["failing_verifiers"],
                "failing_tests": sig_meta["failing_tests"],
            })
        return rows

    @classmethod
    def loadEpisodes(
        cls, paths: Any, ledger_path: Optional[Path] = None
    ) -> List[Dict[str, Any]]:
        """Load persisted episode dictionaries from sprint_episodes.jsonl."""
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
    def _discoverSprintTargets(
        cls,
        paths: Any,
        account: Optional[str] = None,
        progress: Any = None,
    ) -> Tuple[
        List[str],
        Dict[str, Dict[str, Any]],
        Dict[str, str],
        Dict[str, List[Dict[str, Any]]],
    ]:
        """Discover sprint chat_ids, ledgers, signatures, and warm headers."""
        accounts = catalog.ChatCatalog.discoverAccounts(paths, account=account)
        raw_hdrs = catalog.HeaderCache.loadHeaders(
            paths, accounts, dedup_cross_account=False, progress=progress
        )
        by_cid: Dict[str, List[Dict[str, Any]]] = {}
        for h in raw_hdrs:
            cid = str(h.get("chat_id") or "").lower()
            if cid:
                by_cid.setdefault(cid, []).append(dict(h))
        for grp in by_cid.values():
            grp.sort(key=ForensicPacker._headerSortKey, reverse=True)
        leads = sorted(
            (grp[0] for grp in by_cid.values()),
            key=lambda r: (
                r.get("archetype") == "sprint",
                float(r.get("sort_epoch") or 0.0),
                float(r.get("json_mtime") or 0.0),
            ),
            reverse=True,
        )
        by_sid: Dict[str, str] = {}
        for lead in leads:
            sid_val = str(lead.get("sprint_id") or "").strip().lower()
            if sid_val and sid_val not in by_sid:
                by_sid[sid_val] = str(lead["chat_id"]).lower()
        ledgers = ForensicPacker._loadLedgersReadonly(paths, progress=progress)
        ledger_by_cid: Dict[str, Dict[str, Any]] = {}
        for l_row in ledgers:
            for cid in l_row["chat_ids"]:
                if cid in by_cid:
                    ledger_by_cid.setdefault(cid, l_row)
            mapped = by_sid.get(l_row["sprint_id"].lower())
            if mapped and mapped in by_cid:
                ledger_by_cid.setdefault(mapped, l_row)
        sigs: Dict[str, str] = {}
        sprint_cids: List[str] = []
        for cid, grp in by_cid.items():
            l_row = ledger_by_cid.get(cid)
            has_sp = any(
                h.get("archetype") == "sprint" or bool(h.get("sprint_id"))
                for h in grp
            )
            if l_row is None and not has_sp:
                continue
            max_mt = max(float(h.get("json_mtime") or 0.0) for h in grp)
            max_tc = max(int(h.get("turn_count") or 0) for h in grp)
            l_mt = float(l_row.get("mtime") or 0.0) if l_row else 0.0
            l_st = str(l_row.get("status") or "") if l_row else ""
            sigs[cid] = f"{max_mt :.6f}:{max_tc}:{l_mt :.3f}:{l_st}"
            sprint_cids.append(cid)
        sprint_cids.sort()
        return sprint_cids, ledger_by_cid, sigs, by_cid

    @classmethod
    def _hydrateMissingEpisodes(
        cls,
        paths: Any,
        sprint_cids: Sequence[str],
        miss_ids: Sequence[str],
        existing: Mapping[str, List[Dict[str, Any]]],
        ledger_by_cid: Mapping[str, Dict[str, Any]],
        sigs: Mapping[str, str],
        account: Optional[str],
        rep: Any,
        headers_by_cid: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
    ) -> Tuple[List[Dict[str, Any]], int, int]:
        """Hydrate missing sprint chats at bounded [k/N] cadence and merge rows."""
        miss_set = set(miss_ids)
        miss_total = len(miss_ids)
        if rep is not None and miss_total == 0:
            rep.emitStep(
                "pareto",
                f"Hydrating chat mirrors (warm cache: {len(sprint_cids)} sprints)",
                current=0, total=0,
            )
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
                        "pareto", f"Hydrating chat mirrors ({chunk[-1][ : 8]})",
                        current=done, total=miss_total, every=1,
                    )
        p_root = getattr(paths, "projects_root", None)
        tier_cfg = TierAuditAnalyzer.loadTierConfig(p_root) if miss_total > 0 else {}
        merged_rows: List[Dict[str, Any]] = []
        reused_cnt = hydrated_cnt = 0
        for cid in sprint_cids:
            if cid not in miss_set:
                merged_rows.extend(existing[cid])
                reused_cnt += 1
                continue
            chat = hydrated_map.get(cid)
            if chat is None:
                continue
            hydrated_cnt += 1
            merged_rows.extend(
                cls.buildChatEpisodes(
                    chat, ledger=ledger_by_cid.get(cid), source_sig=sigs[cid],
                    tier_cfg=tier_cfg, projects_root=p_root,
                )
            )
        return merged_rows, reused_cnt, hydrated_cnt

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
        """Scan archived sprints 1..N incrementally and upsert JSONL ledger."""
        t0 = clock_fn()
        rep = takeout.ProgressReporter.coerce(progress, use_scoped_default=False)
        if rep is not None:
            rep.emitStep("pareto", "Scanning sprint ledgers and catalog headers")
        target = Path(ledger_path) if ledger_path is not None else cls.ledgerPath(paths)
        existing = {} if force else cls._groupByChat(cls.loadEpisodes(paths, target))
        sprint_cids, ledger_by_cid, sigs, headers_by_cid = (
            cls._discoverSprintTargets(paths, account=account, progress=rep)
        )
        miss_ids = [
            cid for cid in sprint_cids
            if cid not in existing
            or not existing[cid]
            or existing[cid][0].get("source_sig") != sigs[cid]
            or existing[cid][0].get("schema_version") != cls.SCHEMA_VERSION
        ]
        merged_rows, reused_cnt, hydrated_cnt = cls._hydrateMissingEpisodes(
            paths, sprint_cids, miss_ids, existing, ledger_by_cid, sigs,
            account, rep, headers_by_cid=headers_by_cid,
        )
        merged_rows.sort(
            key=lambda r: (
                str(r.get("date_ymd") or ""), str(r.get("sprint_id") or ""),
                str(r.get("chat_id") or ""), int(r.get("episode_index") or 0),
            )
        )
        ledger_rel = paths.lexicalRel(target)
        if miss_ids or not target.is_file() or len(existing) != len(sprint_cids):
            if rep is not None:
                rep.emitStep("pareto", f"Writing {ledger_rel} ({len(merged_rows)} episodes)")
            target.parent.mkdir(parents=True, exist_ok=True)
            payload = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in merged_rows)
            workspace.AtomicFileWriter.write_text_atomic(target, payload)
        elif rep is not None:
            rep.emitStep("pareto", f"Verified {ledger_rel} ({len(merged_rows)} episodes)")
        elapsed_ms = round(max(0.0, (clock_fn() - t0) * 1000.0), 2)
        return {
            "sprint_count": len(sprint_cids), "episode_count": len(merged_rows),
            "reused_sprints": reused_cnt, "hydrated_sprints": hydrated_cnt,
            "elapsed_ms": elapsed_ms, "ledger_path": str(target),
            "ledger_rel_path": ledger_rel, "episodes": merged_rows,
        }

    @staticmethod
    def _groupByChat(rows: Sequence[Mapping[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
        """Group loaded JSONL episode dicts by lowercase chat_id."""
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for row in rows:
            cid = str(row.get("chat_id") or "").lower()
            if cid:
                grouped.setdefault(cid, []).append(dict(row))
        return grouped

    @classmethod
    def summarizeEras(cls, episodes: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """Aggregate Era velocity, model/gear buckets, and failure Pareto rows."""
        by_era: Dict[str, List[Mapping[str, Any]]] = {}
        by_bucket: Dict[Tuple[str, str, str, str], List[Mapping[str, Any]]] = {}
        causes: Dict[Tuple[str, str], int] = {}
        all_sprints = {str(e.get("chat_id") or e.get("sprint_id") or "") for e in episodes}
        for ep in episodes:
            era = str(ep.get("engine_version") or "era1-early")
            by_era.setdefault(era, []).append(ep)
            b_key = (
                qs.ProviderSpec.normModelSlug(ep.get("model_slug")),
                str(ep.get("gear") or "MED").upper(),
                str(ep.get("file_count_bucket") or "1-2"),
                str(ep.get("patch_vs_file") or "NONE").upper(),
            )
            by_bucket.setdefault(b_key, []).append(ep)
            for tag in ep.get("tags_422") or ():
                causes[("422", str(tag))] = causes.get(("422", str(tag)), 0) + 1
            c409 = int(ep.get("http_409_count") or 0)
            if c409 > 0:
                causes[("409", "HTTP_409_DISK_CONFLICT")] = (
                    causes.get(("409", "HTTP_409_DISK_CONFLICT"), 0) + c409
                )
            for vf in ep.get("failing_verifiers") or ():
                causes[("VERIFIER", str(vf))] = causes.get(("VERIFIER", str(vf)), 0) + 1
            for tf in ep.get("failing_tests") or ():
                causes[("TEST", str(tf))] = causes.get(("TEST", str(tf)), 0) + 1
        era_rows = [cls._buildEraRow(era, items) for era, items in sorted(by_era.items())]
        bucket_rows = [cls._buildBucketRow(k, items) for k, items in by_bucket.items()]
        bucket_rows.sort(key=lambda r: (-int(r["episodes"]), str(r["model_slug"]), str(r["gear"])))
        pareto_rows = cls._buildParetoRows(causes)
        os_cnt = sum(1 for e in episodes if bool(e.get("one_shot")))
        return {
            "sprint_count": len(all_sprints),
            "episode_count": len(episodes),
            "one_shot_rate": round(os_cnt / float(max(1, len(episodes))), 4) if episodes else 0.0,
            "eras": era_rows,
            "model_buckets": bucket_rows,
            "failure_pareto": pareto_rows,
        }

    @staticmethod
    def _buildEraRow(era: str, items: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """Compute aggregate velocity and failure counters for one engine era."""
        ep_n = len(items)
        sprints = {str(i.get("chat_id") or i.get("sprint_id") or "") for i in items}
        os_n = sum(1 for i in items if bool(i.get("one_shot")))
        reps = sum(int(i.get("repair_turns") or 0) for i in items)
        splits = sum(int(i.get("split_count") or 0) for i in items)
        act_s = sum(float(i["active_exec_sec"]) for i in items if i.get("active_exec_sec") is not None)
        n422 = sum(len(i.get("tags_422") or ()) for i in items)
        n409 = sum(int(i.get("http_409_count") or 0) for i in items)
        nfail = sum(len(i.get("failing_verifiers") or ()) + len(i.get("failing_tests") or ()) for i in items)
        return {
            "engine_version": era, "sprints": len(sprints), "episodes": ep_n,
            "one_shot_rate": round(os_n / float(max(1, ep_n)), 4),
            "repairs_per_ep": round(reps / float(max(1, ep_n)), 2),
            "splits": splits, "active_exec_min": round(act_s / 60.0, 1),
            "count_422": n422, "count_409": n409, "count_fail": nfail,
        }

    @staticmethod
    def _buildBucketRow(
        key: Tuple[str, str, str, str], items: Sequence[Mapping[str, Any]]
    ) -> Dict[str, Any]:
        """Compute 1-shot rate, repair average, and median active sec for a bucket."""
        slug, gear, fb, mode = key
        ep_n = len(items)
        os_n = sum(1 for i in items if bool(i.get("one_shot")))
        reps = sum(int(i.get("repair_turns") or 0) for i in items)
        secs = [float(i["active_exec_sec"]) for i in items if i.get("active_exec_sec") is not None]
        return {
            "model_slug": slug, "gear": gear, "file_count_bucket": fb, "patch_vs_file": mode,
            "episodes": ep_n, "one_shot_rate": round(os_n / float(max(1, ep_n)), 4),
            "repairs_per_ep": round(reps / float(max(1, ep_n)), 2),
            "median_exec_sec": round(statistics.median(secs), 1) if secs else None,
        }

    @staticmethod
    def _buildParetoRows(causes: Mapping[Tuple[str, str], int]) -> List[Dict[str, Any]]:
        """Rank failure causes by descending frequency with cumulative share."""
        ranked = sorted(causes.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1]))
        tot = sum(cnt for _, cnt in ranked)
        running = 0
        out: List[Dict[str, Any]] = []
        for (kind, label), hits in ranked[ : 15]:
            running += hits
            out.append({
                "kind": kind, "label": label, "hits": hits,
                "share_pct": round((hits * 100.0) / float(max(1, tot)), 1),
                "cum_pct": round((running * 100.0) / float(max(1, tot)), 1),
            })
        return out

    @classmethod
    def renderEraPareto(cls, summary: Mapping[str, Any], elapsed_ms: Optional[float] = None) -> str:
        """Render strictly <=80-column, zero-backtick Era Pareto ASCII tables."""
        os_pct = round(float(summary.get("one_shot_rate") or 0.0) * 100.0, 1)
        scan_sfx = f" | Scan: {elapsed_ms :.1f}ms" if elapsed_ms is not None else ""
        lines: List[str] = [
            "# Layer-0 Sprint Episode Ledger & Era Pareto",
            "",
            f"- Sprints: {int(summary.get('sprint_count') or 0)} | "
            f"Episodes: {int(summary.get('episode_count') or 0)} | "
            f"1-Shot: {os_pct :.1f}%{scan_sfx}",
            "",
            "Era          | Spr | Ep  | 1Shot | Rep/Ep | Splits | ActMin | 422 | 409 | Fail",
            "-------------+-----+-----+-------+--------+--------+--------+-----+-----+-----",
        ]
        eras = list(summary.get("eras") or ())
        if not eras:
            lines.append("   (no archived sprint episodes recorded)")
        for r in eras:
            pct = f"{float(r['one_shot_rate']) * 100.0 :3.0f}%"
            lines.append(
                f"{str(r['engine_version'])[ : 12] :12s} | {int(r['sprints']) :3d} | "
                f"{int(r['episodes']) :3d} | {pct :>5s} | {float(r['repairs_per_ep']) :6.2f} | "
                f"{int(r['splits']) :6d} | {float(r['active_exec_min']) :6.1f} | "
                f"{int(r['count_422']) :3d} | {int(r['count_409']) :3d} | {int(r['count_fail']) :4d}"
            )
        lines.extend([
            "",
            "Model            | Gear  | F   | Mode  | Ep  | 1Shot | Rep  | MedSec",
            "-----------------+-------+-----+-------+-----+-------+------+-------",
        ])
        for b in list(summary.get("model_buckets") or ())[ : 12]:
            pct = f"{float(b['one_shot_rate']) * 100.0 :3.0f}%"
            med = f"{float(b['median_exec_sec']) :5.1f}s" if b.get("median_exec_sec") is not None else "n/a"
            lines.append(
                f"{str(b['model_slug'])[ : 16] :16s} | {str(b['gear'])[ : 5] :5s} | "
                f"{str(b['file_count_bucket'])[ : 3] :3s} | {str(b['patch_vs_file'])[ : 5] :5s} | "
                f"{int(b['episodes']) :3d} | {pct :>5s} | {float(b['repairs_per_ep']) :4.2f} | {med :>6s}"
            )
        lines.extend([
            "",
            "Kind     | Failure Tag / Verifier / Test            | Hits | Share | Cum%",
            "---------+------------------------------------------+------+-------+-----",
        ])
        pareto = list(summary.get("failure_pareto") or ())
        if not pareto:
            lines.append("CLEAN    | Zero 422, 409, or verifier/test failures |    0 |  0.0% |   0%")
        for p in pareto:
            sh = f"{float(p['share_pct']) :4.1f}%"
            cm = f"{float(p['cum_pct']) :3.0f}%"
            lines.append(
                f"{str(p['kind'])[ : 8] :8s} | {str(p['label'])[ : 40] :40s} | "
                f"{int(p['hits']) :4d} | {sh :>5s} | {cm :>4s}"
            )
        sanitized = [
            ln.replace("\x60", "").replace("\x24", "USD ").replace("\u2014", "--")[ : 80]
            for ln in lines
        ]
        return "\n".join(sanitized) + "\n"

    @classmethod
    def runEraPareto(
        cls,
        paths: Any,
        account: Optional[str] = None,
        output_path: Optional[str | Path] = None,
        force: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Upsert sprint_episodes.jsonl, compile Era Pareto report, and persist."""
        rep = takeout.ProgressReporter.coerce(progress, use_scoped_default=False)
        sync_res = cls.syncLedger(
            paths=paths, account=account, force=force, progress=rep
        )
        summary = cls.summarizeEras(sync_res["episodes"])
        pareto_md = cls.renderEraPareto(summary, elapsed_ms=sync_res["elapsed_ms"])
        out_file = (
            Path(output_path).expanduser().resolve()
            if output_path is not None
            else cls.paretoPath(paths).resolve()
        )
        out_rel = paths.lexicalRel(out_file)
        if rep is not None:
            rep.emitStep("pareto", f"Writing Era Pareto report {out_rel}")
        out_file.parent.mkdir(parents=True, exist_ok=True)
        workspace.AtomicFileWriter.write_text_atomic(out_file, pareto_md)
        return {
            "sprint_count": sync_res["sprint_count"],
            "episode_count": sync_res["episode_count"],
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


def _bindLedgerAliases() -> None:
    """Bind legacy snake_case method descriptors onto SprintEpisodeLedger."""
    for alias, target in (
        ("ledger_path", "ledgerPath"),
        ("pareto_path", "paretoPath"),
        ("infer_engine_version", "inferEngineVersion"),
        ("extract_failure_signals", "extractFailureSignals"),
        ("build_chat_episodes", "buildChatEpisodes"),
        ("load_episodes", "loadEpisodes"),
        ("sync_ledger", "syncLedger"),
        ("summarize_eras", "summarizeEras"),
        ("render_era_pareto", "renderEraPareto"),
        ("run_era_pareto", "runEraPareto"),
    ):
        setattr(SprintEpisodeLedger, alias, SprintEpisodeLedger.__dict__[target])


_bindLedgerAliases()
