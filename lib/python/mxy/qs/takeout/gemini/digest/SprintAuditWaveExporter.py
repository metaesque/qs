"""Layer-1 kind='audit' wave exporter and <=120 KB Layer-2 sprint reducer."""

import argparse
import datetime
import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .FailureDigestor import FailureDigestor
from .ForensicPacker import ForensicPacker
from .SprintEpisodeLedger import SprintEpisodeLedger
from .ThrashDetector import ThrashDetector
from .TierAuditAnalyzer import TierAuditAnalyzer
from mxy.core import workspace  # AtomicFileWriter, PromptLoader
from mxy.qs import takeout  # ProgressReporter
from mxy.qs.takeout.gemini import quota  # WorkImpactScorer


class SprintAuditWaveExporter:
    """Exports Layer-1 kind='audit' waves and <=120 KB Layer-2 delta packs."""

    FORENSIC_CARD_FILENAME = "sprint_forensic.md"
    DELTA_PACK_FILENAME = "sprint_audit_delta_pack.txt"
    AUDIT_DOC_REL = "qs/data/sprints/SPRINT_ENGINE_AUDIT.md"
    PROMPT_REL = "config/prompts/sprint_forensic_reducer.md"
    ROOT_PROMPT_REL = "config/prompts/sprint_forensic_reducer.md"
    MAX_DELTA_PACK_BYTES = 122_880
    MAX_WAVE_PACK_BYTES = 184_320
    MAX_ITEMS_PER_WAVE = 8

    @classmethod
    def deltaPackPath(cls, paths: Any) -> Path:
        """Return canonical qs/data/bundles/sprint_audit_delta_pack.txt path."""
        return paths.bundlesDir() / cls.DELTA_PACK_FILENAME

    @classmethod
    def engineAuditPath(cls, paths: Any) -> Path:
        """Return canonical qs/data/sprints/SPRINT_ENGINE_AUDIT.md path."""
        return paths.dataDir() / "sprints" / "SPRINT_ENGINE_AUDIT.md"

    @classmethod
    def ensureEngineAuditDoc(cls, paths: Any) -> Path:
        """Bootstrap qs/data/sprints/SPRINT_ENGINE_AUDIT.md when absent."""
        target = cls.engineAuditPath(paths)
        if target.is_file() and target.stat().st_size > 0:
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        skeleton = "\n".join([
            "# MetaClaw Sprint Engine Forensic Audit Ledger",
            "",
            "## 1. Cumulative Era Velocity & 1-Shot Baseline",
            "",
            "- **Status:** Initialized by SprintAuditWaveExporter; awaiting Layer-2 reduction.",
            "",
            "## 2. Top Recurring Root-Cause Taxonomy",
            "",
            "- **Quarantine 422 Gates:** Pending first incremental delta reduction.",
            "- **Test & Verifier Regressions:** Pending first incremental delta reduction.",
            "",
            "## 3. Prevention Ratchets & Prompt / Verifier Countermeasures",
            "",
            "- **Open Action Items:** Populate via PATCH or FILE updates during Audit Sprints.",
            "",
        ])
        workspace.AtomicFileWriter.write_text_atomic(target, skeleton)
        return target

    @classmethod
    def loadReducerTemplate(cls, projects_root: Optional[Path] = None) -> str:
        """Load zero-backtick sprint_forensic_reducer.md strictly from root config."""
        sec_tpl = ForensicPacker._loadForensicSection(
            "## Layer-2 Incremental Forensic Reducer", projects_root=projects_root
        )
        return sec_tpl.replace("\x60", "").replace("\u2014", "--")

    @classmethod
    def renderReducerPrompt(
        cls, paths: Any, delta_rel: str, candidate_count: int
    ) -> str:
        """Hydrate zero-backtick Layer-2 reducer prompt for Seed or CLI dispatch."""
        tpl = cls.loadReducerTemplate(paths.projects_root)
        audit_rel = paths.lexicalRel(cls.engineAuditPath(paths))
        state_rel = paths.lexicalRel(
            paths.bundlesDir() / ForensicPacker.AUDIT_STATE_FILENAME
        )
        rendered = workspace.PromptLoader.hydrateTemplate(
            tpl,
            variables={
                "DELTA_PACK_REL": str(delta_rel),
                "CANDIDATE_COUNT": str(int(candidate_count)),
                "AUDIT_DOC_REL": audit_rel,
                "AUDIT_STATE_REL": state_rel,
            },
            strict=True,
        )
        return rendered.replace("\x60", "").replace("\u2014", "--").strip() + "\n"

    @classmethod
    def _groupNonOneShotSprints(
        cls, paths: Any, episodes: Sequence[Mapping[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Aggregate Layer-0 episodes by chat_id and keep non-1-shot sprints."""
        by_cid: Dict[str, List[Mapping[str, Any]]] = {}
        for ep in episodes:
            cid = str(ep.get("chat_id") or "").strip().lower()
            if cid:
                by_cid.setdefault(cid, []).append(ep)
        candidates: List[Dict[str, Any]] = []
        for cid, ep_list in by_cid.items():
            diag_eps = [e for e in ep_list if not bool(e.get("one_shot"))]
            if not diag_eps:
                continue
            lead = ep_list[-1]
            c_dir = paths.chatAnalysisDir(cid)
            card_p = c_dir / cls.FORENSIC_CARD_FILENAME
            dig_p = c_dir / FailureDigestor.DIGEST_FILENAME
            tags = sorted({str(t) for e in ep_list for t in (e.get("tags_422") or ())})
            verifs = sorted({str(v) for e in ep_list for v in (e.get("failing_verifiers") or ())})
            candidates.append({
                "chat_id": cid,
                "sprint_id": str(lead.get("sprint_id") or cid[ : 8]),
                "date_ymd": str(lead.get("date_ymd") or "0000-00-00"),
                "engine_version": str(lead.get("engine_version") or "era1-early"),
                "episode_count": len(ep_list),
                "diagnostic_episodes": len(diag_eps),
                "repair_turns": sum(int(e.get("repair_turns") or 0) for e in ep_list),
                "split_count": sum(int(e.get("split_count") or 0) for e in ep_list),
                "tags_422": tags,
                "failing_verifiers": verifs,
                "card_path": card_p,
                "card_rel": paths.lexicalRel(card_p),
                "has_card": card_p.is_file() and card_p.stat().st_size > 0,
                "digest_path": dig_p,
                "digest_rel": paths.lexicalRel(dig_p),
            })
        candidates.sort(
            key=lambda r: (r["date_ymd"], r["sprint_id"], r["chat_id"]),
            reverse=True,
        )
        return candidates

    @classmethod
    def _ensureDigests(
        cls,
        paths: Any,
        items: Sequence[Mapping[str, Any]],
        account: Optional[str] = None,
        rep: Any = None,
        stage_detail: str = "Scanning uncarded sprints",
    ) -> Dict[str, Tuple[str, str]]:
        """Ensure failure_digest.md exists for items and return cid -> (rel, text)."""
        total = len(items)
        if rep is not None and total == 0:
            rep.emitStep("audit", f"{stage_detail} (0 items)", current=0, total=0)
        missing = [
            str(it["chat_id"]) for it in items if not Path(it["digest_path"]).is_file()
        ]
        ledgers: Dict[str, Dict[str, Any]] = {}
        hydrated: Dict[str, Any] = {}
        if missing:
            ledgers = {
                cid: row
                for row in ForensicPacker._loadLedgersReadonly(paths)
                for cid in row["chat_ids"]
            }
            hydrated = ForensicPacker._hydrateTargets(paths, missing, account)
        step_every = 1 if total <= 8 else max(2, (total + 5) // 6)
        out: Dict[str, Tuple[str, str]] = {}
        for idx, it in enumerate(items, start=1):
            cid = str(it["chat_id"])
            sid = str(it.get("sprint_id") or cid[ : 8])
            dig_p = Path(it["digest_path"])
            if not dig_p.is_file() and cid in hydrated:
                chat = hydrated[cid]
                metrics = ForensicPacker.computeMetrics(chat, ledgers.get(cid))
                FailureDigestor.exportChatDigest(chat=chat, paths=paths, metrics=metrics)
            if dig_p.is_file():
                out[cid] = (str(it["digest_rel"]), dig_p.read_text(encoding="utf-8"))
            if rep is not None:
                rep.emitStep(
                    "audit",
                    f"{stage_detail} ({sid})",
                    current=idx,
                    total=total,
                    every=step_every,
                )
        return out

    @staticmethod
    def _buildAuditBatchSpec(item: Mapping[str, Any], b_idx: int) -> Dict[str, Any]:
        """Build a <=800-char Section-6 BatchSpec for one Layer-1 forensic card."""
        cid = str(item["chat_id"])
        sid = str(item["sprint_id"]).replace('"', "").replace("'", "")[ : 24]
        card_rel = str(item["card_rel"])
        dig_rel = str(item["digest_rel"])
        prompt = (
            f"Audit {dig_rel} for sprint {sid} ({cid}) in the attached wave pack and emit "
            f"FILE:{card_rel} with zero inline backticks. Include H2 Root-Cause Summary, "
            "H2 Episode Breakdown, H2 Prevention Countermeasures, and one fenced "
            "[SPRINT_ISSUES_JSONL] ... [/SPRINT_ISSUES_JSONL] block containing valid JSONL "
            "rows with keys sprint_id, chat_id, batch_id, category, severity, tag, "
            "root_cause, and fix."
        )
        return {
            "id": f"b{b_idx}-{cid[ : 8]}",
            "title": f"Forensic Card for Sprint {sid} ({cid[ : 8]})",
            "gear": "MED",
            "tier": "mechanical",
            "run_tests": False,
            "expected_files": [card_rel],
            "prompt": prompt[ : 800],
        }

    @staticmethod
    def _formatPackText(entries: Sequence[Tuple[str, str]], stamp: str) -> str:
        """Render a deterministic # METACLAW MULTI-FILE PACK text payload."""
        norm = [(rel, raw_t.rstrip() + "\n") for rel, raw_t in entries]
        tot_l = sum(txt.count("\n") for _, txt in norm)
        tot_b = sum(len(txt.encode("utf-8")) for _, txt in norm)
        hdr = [
            "# METACLAW MULTI-FILE PACK",
            f"# Generated : {stamp}",
            f"# Files     : {len(norm)} ({tot_l :,} lines, {tot_b :,} bytes)",
            "# Manifest  :",
        ]
        secs: List[str] = []
        for rel, txt in norm:
            n_l, n_b = txt.count("\n"), len(txt.encode("utf-8"))
            hdr.append(f"  - {rel :56s} | {n_l :6d} lines | {n_b :9,d} B")
            secs.append(
                f"{ForensicPacker.PACK_RULE}\nFILE: {rel} ({n_l} lines, {n_b :,} bytes)\n"
                f"{ForensicPacker.PACK_RULE}\n{txt.rstrip()}"
            )
        return "\n\n".join(["\n".join(hdr), *secs]) + "\n"

    @classmethod
    def _renderWaveArtifacts(
        cls, paths: Any, w_idx: int, wave_items: Sequence[Mapping[str, Any]],
        digests: Mapping[str, Tuple[str, str]], stamp: str,
    ) -> Dict[str, Any]:
        """Render and write one Layer-1 wave pack and kind='audit' SPRINT file."""
        b_dir = paths.bundlesDir()
        b_dir.mkdir(parents=True, exist_ok=True)
        pack_p = b_dir / f"sprint_audit_wave_{w_idx :02d}_pack.txt"
        sp_p = b_dir / f"sprint_audit_wave_{w_idx :02d}_sprint.txt"
        pack_rel, sp_rel = paths.lexicalRel(pack_p), paths.lexicalRel(sp_p)
        entries = [digests[str(it["chat_id"])] for it in wave_items if str(it["chat_id"]) in digests]
        pack_txt = cls._formatPackText(entries, stamp)
        ctx_files = [
            rel for rel in ("AGENTS.md", "config/prompts/profiles/gemini_web.md", cls.PROMPT_REL)
            if (paths.projects_root / rel).is_file()
        ] + [pack_rel]
        batches = [cls._buildAuditBatchSpec(it, idx) for idx, it in enumerate(wave_items, start=1)]
        manifest = {
            "sprint_id": f"sp-audit-w{w_idx :02d}",
            "title": f"Layer-1 Sprint Forensic Card Wave {w_idx} ({len(wave_items)} Sprints)",
            "kind": "audit", "tier": "mechanical", "autonomy_mode": "yolo",
            "data_only": True, "max_discovery_turns": 0, "target_projects": ["qs"],
            "context_files": ctx_files, "batches": batches,
        }
        f5 = "\x60" * 5
        sp_txt = f"{f5}text\n[SPRINT]\n{json.dumps(manifest, indent=2)}\n[/SPRINT]\n{f5}\n"
        workspace.AtomicFileWriter.write_text_atomic(pack_p, pack_txt)
        workspace.AtomicFileWriter.write_text_atomic(sp_p, sp_txt)
        return {
            "wave_index": w_idx, "sprint_id": manifest["sprint_id"],
            "item_count": len(wave_items), "chat_ids": [str(it["chat_id"]) for it in wave_items],
            "pack_rel_path": pack_rel, "pack_bytes": len(pack_txt.encode("utf-8")),
            "sprint_rel_path": sp_rel, "manifest": manifest,
        }

    @classmethod
    def exportAuditWaves(
        cls,
        paths: Any,
        account: Optional[str] = None,
        max_wave_bytes: int = MAX_WAVE_PACK_BYTES,
        force: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Export pre-seeded kind='audit' waves for uncarded non-1-shot sprints."""
        rep = takeout.ProgressReporter.coerce(progress, use_scoped_default=False)
        sync_res = SprintEpisodeLedger.syncLedger(
            paths=paths, account=account, progress=rep
        )
        non_oneshot = cls._groupNonOneShotSprints(paths, sync_res["episodes"])
        uncarded = [it for it in non_oneshot if force or not it["has_card"]]
        digests = cls._ensureDigests(
            paths,
            uncarded,
            account=account,
            rep=rep,
            stage_detail="Scanning uncarded sprints",
        )
        eligible = [it for it in uncarded if str(it["chat_id"]) in digests]

        cap = max(16_384, int(max_wave_bytes))
        groups: List[List[Mapping[str, Any]]] = []
        cur_grp: List[Mapping[str, Any]] = []
        cur_bytes = 2048
        for it in eligible:
            _, d_txt = digests[str(it["chat_id"])]
            entry_b = len(d_txt.encode("utf-8")) + 320
            if cur_grp and (
                cur_bytes + entry_b > cap or len(cur_grp) >= cls.MAX_ITEMS_PER_WAVE
            ):
                groups.append(cur_grp)
                cur_grp, cur_bytes = [], 2048
            cur_grp.append(it)
            cur_bytes += entry_b
        if cur_grp:
            groups.append(cur_grp)

        stamp = datetime.datetime.now(tz=datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        waves = [
            cls._renderWaveArtifacts(paths, idx, grp, digests, stamp)
            for idx, grp in enumerate(groups, start=1)
        ]
        if rep is not None and waves:
            rep.emitStep("audit", f"Exported {len(waves)} Layer-1 audit wave(s)")
        return {
            "total_sprints": sync_res["sprint_count"],
            "non_one_shot_sprints": len(non_oneshot),
            "uncarded_count": len(eligible),
            "wave_count": len(waves),
            "waves": waves,
        }

    @staticmethod
    def _truncateTextUtf8(raw_text: str, max_bytes: int, marker: str) -> str:
        """Trim raw_text on line boundaries to fit within max_bytes UTF-8."""
        encoded = raw_text.encode("utf-8")
        if len(encoded) <= max_bytes:
            return raw_text
        sfx = ("\n" + marker.strip() + "\n").encode("utf-8")
        budget = max(64, max_bytes - len(sfx))
        clipped = encoded[ : budget].decode("utf-8", errors="ignore")
        last_nl = clipped.rfind("\n")
        head = clipped[ : last_nl] if last_nl > 0 else clipped
        return head.rstrip() + "\n" + marker.strip() + "\n"

    @classmethod
    def _collectUnreviewedEntries(
        cls,
        paths: Any,
        account: Optional[str] = None,
        rep: Any = None,
        emit_scan: bool = False,
    ) -> Tuple[List[Dict[str, Any]], List[Tuple[Mapping[str, Any], str, str]]]:
        """Collect unreviewed non-1-shot sprint items and card/digest payloads."""
        non_oneshot = cls._groupNonOneShotSprints(paths, SprintEpisodeLedger.loadEpisodes(paths))
        state = ForensicPacker.loadAuditState(paths)
        rev_cids = set(state["reviewed_chat_ids"])
        rev_sids = {s.lower() for s in state["reviewed_sprint_ids"]}
        unreviewed = [
            it for it in non_oneshot
            if str(it["chat_id"]) not in rev_cids and str(it["sprint_id"]).lower() not in rev_sids
        ]
        need_digests = [it for it in unreviewed if not it["has_card"]]
        dig_map = cls._ensureDigests(
            paths,
            need_digests,
            account=account,
            rep=rep if emit_scan else None,
            stage_detail="Scanning uncarded sprints",
        )
        cand_entries: List[Tuple[Mapping[str, Any], str, str]] = []
        for it in unreviewed:
            cid = str(it["chat_id"])
            if it["has_card"]:
                cand_entries.append((it, str(it["card_rel"]), Path(it["card_path"]).read_text(encoding="utf-8")))
            elif cid in dig_map:
                rel, d_txt = dig_map[cid]
                cand_entries.append((it, rel, d_txt))
        return unreviewed, cand_entries

    @classmethod
    def _renderBoundedPack(
        cls, base_entries: Sequence[Tuple[str, str]],
        cand_entries: Sequence[Tuple[Mapping[str, Any], str, str]],
        max_bytes: int, stamp: str,
    ) -> Tuple[str, List[Dict[str, Any]], List[str]]:
        """Pack base files plus newest-first cards/digests strictly <= max_bytes."""
        active: List[Tuple[str, str]] = []
        for rel, body in base_entries:
            trial = [*active, (rel, body)]
            if len(cls._formatPackText(trial, stamp).encode("utf-8")) <= max_bytes:
                active = trial
                continue
            rem = max(512, max_bytes - len(cls._formatPackText(active, stamp).encode("utf-8")) - 640)
            active.append((rel, cls._truncateTextUtf8(body, rem, "[... truncated to honor 120 KB cap ...]")))
        included: List[Dict[str, Any]] = []
        deferred: List[str] = []
        for meta, rel, body in cand_entries:
            cid, sid = str(meta["chat_id"]), str(meta["sprint_id"])
            trial = [*active, (rel, body)]
            if len(cls._formatPackText(trial, stamp).encode("utf-8")) <= max_bytes:
                active = trial
                included.append({"chat_id": cid, "sprint_id": sid, "rel_path": rel})
                continue
            if not included:
                rem = max(512, max_bytes - len(cls._formatPackText(active, stamp).encode("utf-8")) - 640)
                trimmed = cls._truncateTextUtf8(body, rem, "[... digest truncated to honor 120 KB cap ...]")
                if len(cls._formatPackText([*active, (rel, trimmed)], stamp).encode("utf-8")) <= max_bytes:
                    active.append((rel, trimmed))
                    included.append({"chat_id": cid, "sprint_id": sid, "rel_path": rel})
                    continue
            deferred.append(cid)
        return cls._formatPackText(active, stamp), included, deferred

    @classmethod
    def _runLayer0Audits(
        cls, paths: Any, account: Optional[str], rep: Any
    ) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any], Path]:
        """Run Layer-0 Era Pareto, Thrash Pareto, Work Impact, and audit doc sync."""
        if rep is not None:
            rep.emitStep("audit", "Computing Layer-0 era stats")
        pareto_res = SprintEpisodeLedger.runEraPareto(paths=paths, account=account, progress=rep)
        thrash_res = ThrashDetector.runAudit(paths=paths, account=account, progress=rep)
        impact_res = quota.WorkImpactScorer.runAudit(paths=paths, account=account, progress=rep)
        audit_doc = cls.ensureEngineAuditDoc(paths)
        return pareto_res, thrash_res, impact_res, audit_doc

    @classmethod
    def _runTierAudit(cls, paths: Any) -> Dict[str, Any]:
        """Compute 5-cohort worker scorecard from Layer-0 episodes and persist."""
        raw_eps = SprintEpisodeLedger.loadEpisodes(paths)
        norm_eps: List[Dict[str, Any]] = []
        for ep in raw_eps:
            row = dict(ep)
            if row.get("tags_422") and not row.get("http_422_tags"):
                row["http_422_tags"] = list(row["tags_422"])
            norm_eps.append(row)
        audit_res = TierAuditAnalyzer.auditEpisodes(
            norm_eps, projects_root=paths.projects_root
        )
        worker_md = TierAuditAnalyzer.renderWorkerCard(audit_res)
        full_md = TierAuditAnalyzer.renderAuditTable(audit_res)
        out_p = (paths.bundlesDir() / TierAuditAnalyzer.REPORT_FILENAME).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        workspace.AtomicFileWriter.write_text_atomic(out_p, full_md)
        return {
            "tier_audit": audit_res,
            "worker_scorecard_markdown": worker_md,
            "tier_audit_markdown": full_md,
            "tier_audit_rel_path": paths.lexicalRel(out_p),
        }

    @classmethod
    def buildDeltaPack(
        cls, paths: Any, account: Optional[str] = None,
        output_path: Optional[str | Path] = None, max_bytes: int = MAX_DELTA_PACK_BYTES,
        export_waves: bool = True, mark_reviewed: bool = False, force_waves: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Compile <=120 KB Layer-2 incremental delta pack and optional waves."""
        rep = takeout.ProgressReporter.coerce(progress, use_scoped_default=False)
        eff_max = min(cls.MAX_DELTA_PACK_BYTES, max(8_192, int(max_bytes)))
        pareto_res, thrash_res, impact_res, audit_doc = cls._runLayer0Audits(paths, account, rep)
        tier_res = cls._runTierAudit(paths)
        waves_res = (
            cls.exportAuditWaves(paths=paths, account=account, force=force_waves, progress=rep)
            if export_waves
            else {"uncarded_count": 0, "wave_count": 0, "waves": []}
        )
        unreviewed, cand_entries = cls._collectUnreviewedEntries(paths, account=account, rep=rep, emit_scan=not export_waves)
        if rep is not None:
            rep.emitStep("audit", f"Assembling <={eff_max // 1024} KB Layer-2 reducer bundle")
        audit_rel = paths.lexicalRel(audit_doc)
        base_entries = [
            (pareto_res["output_rel_path"], pareto_res["pareto_markdown"]),
            (thrash_res["output_rel_path"], thrash_res["pareto_markdown"]),
            (impact_res["output_rel_path"], impact_res["impact_markdown"]),
            (tier_res["tier_audit_rel_path"], tier_res["worker_scorecard_markdown"]),
            (audit_rel, audit_doc.read_text(encoding="utf-8")),
        ]
        stamp = datetime.datetime.now(tz=datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        pack_txt, included, deferred = cls._renderBoundedPack(base_entries, cand_entries, eff_max, stamp)
        out_file = Path(output_path).expanduser().resolve() if output_path is not None else cls.deltaPackPath(paths).resolve()
        out_file.parent.mkdir(parents=True, exist_ok=True)
        workspace.AtomicFileWriter.write_text_atomic(out_file, pack_txt)
        if mark_reviewed and included:
            ForensicPacker.saveAuditState(paths, [r["chat_id"] for r in included], [r["sprint_id"] for r in included])
        out_rel, out_bytes = paths.lexicalRel(out_file), len(pack_txt.encode("utf-8"))
        return {
            "output_path": str(out_file), "output_rel_path": out_rel,
            "output_bytes": out_bytes, "max_bytes": eff_max,
            "audit_doc_rel_path": audit_rel, "pareto_rel_path": pareto_res["output_rel_path"],
            "episode_ledger_rel_path": pareto_res["ledger_rel_path"],
            "thrash_pareto_rel_path": thrash_res["output_rel_path"],
            "thrash_ledger_rel_path": thrash_res["ledger_rel_path"],
            "thrash_pareto_markdown": thrash_res["pareto_markdown"],
            "thrash_audit": thrash_res["summary"],
            "work_impact_rel_path": impact_res["output_rel_path"],
            "work_impact_ledger_rel_path": impact_res["ledger_rel_path"],
            "work_impact_markdown": impact_res["impact_markdown"],
            "work_impact": impact_res["summary"],
            **tier_res,
            "unreviewed_total": len(unreviewed), "included_count": len(included),
            "deferred_count": len(deferred), "included_sprints": included,
            "deferred_chat_ids": deferred, "wave_count": waves_res["wave_count"],
            "uncarded_count": waves_res["uncarded_count"], "waves": waves_res["waves"],
            "reducer_prompt": cls.renderReducerPrompt(paths, out_rel, len(included)),
        }

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register zero-CWD sprint-audit subcommand on qs_takeout.py."""
        p_sa = sub.add_parser(
            "sprint-audit",
            help="Export Layer-1 audit waves and <=120 KB Layer-2 sprint delta pack.",
        )
        p_sa.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_sa.add_argument("-o", "--output", default=None, metavar="PATH")
        p_sa.add_argument(
            "--max-kb", type=int, default=120, metavar="KB",
            help="Cap Layer-2 incremental delta bundle size in KB (max 120).",
        )
        p_sa.add_argument(
            "--waves-only", action="store_true",
            help="Export only Layer-1 kind=audit SPRINT waves for uncarded sprints.",
        )
        p_sa.add_argument(
            "--no-waves", action="store_true",
            help="Skip Layer-1 wave export and build only the Layer-2 delta pack.",
        )
        p_sa.add_argument(
            "--tier-audit", action="store_true", dest="tier_audit",
            help="Print full bucketed tier-audit report alongside worker scorecard.",
        )
        p_sa.add_argument(
            "--mark-reviewed", action="store_true",
            help="Record included delta sprints in sprint_audit_state.json.",
        )
        p_sa.add_argument(
            "--force-waves", action="store_true",
            help="Regenerate Layer-1 waves even when sprint_forensic.md exists.",
        )
        p_sa.add_argument(
            "-q", "--quiet", action="store_true",
            help="Suppress intermediate stdout progress milestones.",
        )
        p_sa.add_argument("--json", action="store_true", dest="as_json")
        return p_sa

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute qs_takeout.py sprint-audit and emit Output path receipts."""
        show_prog = not bool(getattr(args, "as_json", False)) and not bool(getattr(args, "quiet", False))
        rep = takeout.ProgressReporter.forStdout(stage="audit", enabled=show_prog)
        if getattr(args, "waves_only", False):
            w_res = cls.exportAuditWaves(
                paths=paths, account=args.account,
                force=bool(getattr(args, "force_waves", False)), progress=rep,
            )
            if args.as_json:
                print(json.dumps(w_res, indent=2, ensure_ascii=False))
                return 0
            print(
                f"[SPRINT-AUDIT] Layer-1 Waves={w_res['wave_count']} | "
                f"Uncarded Non-1-Shot={w_res['uncarded_count']}/{w_res['non_one_shot_sprints']}"
            )
            for w in w_res["waves"]:
                print(f"  Output: {w['pack_rel_path']}")
                print(f"  Output: {w['sprint_rel_path']}")
            return 0
        max_b = min(cls.MAX_DELTA_PACK_BYTES, max(8, int(getattr(args, "max_kb", 120))) * 1024)
        res = cls.buildDeltaPack(
            paths=paths, account=args.account, output_path=args.output, max_bytes=max_b,
            export_waves=not bool(getattr(args, "no_waves", False)),
            mark_reviewed=bool(getattr(args, "mark_reviewed", False)),
            force_waves=bool(getattr(args, "force_waves", False)), progress=rep,
        )
        if args.as_json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        print(
            f"[SPRINT-AUDIT] Included={res['included_count']}/{res['unreviewed_total']} "
            f"(Deferred={res['deferred_count']}) | Waves={res['wave_count']} | "
            f"Bytes={res['output_bytes'] :,}/{res['max_bytes'] :,} -> {res['output_rel_path']}"
        )
        tier_key = "tier_audit_markdown" if bool(getattr(args, "tier_audit", False)) else "worker_scorecard_markdown"
        for md_key in ("thrash_pareto_markdown", "work_impact_markdown", tier_key):
            if res.get(md_key):
                print(str(res[md_key]).rstrip())
        for rel in (
            res["episode_ledger_rel_path"], res["pareto_rel_path"],
            res["thrash_ledger_rel_path"], res["thrash_pareto_rel_path"],
            res["work_impact_ledger_rel_path"], res["work_impact_rel_path"],
            res["tier_audit_rel_path"], res["audit_doc_rel_path"],
            *[w["pack_rel_path"] for w in res["waves"]],
            *[w["sprint_rel_path"] for w in res["waves"]],
            res["output_rel_path"],
        ):
            print(f"  Output: {rel}")
        return 0


def _bindAuditExporterAliases() -> None:
    """Bind legacy snake_case method descriptors onto SprintAuditWaveExporter."""
    for alias, target in (
        ("delta_pack_path", "deltaPackPath"),
        ("engine_audit_path", "engineAuditPath"),
        ("ensure_engine_audit_doc", "ensureEngineAuditDoc"),
        ("load_reducer_template", "loadReducerTemplate"),
        ("render_reducer_prompt", "renderReducerPrompt"),
        ("export_audit_waves", "exportAuditWaves"),
        ("build_delta_pack", "buildDeltaPack"),
        ("configure_parser", "configureParser"),
        ("run_cli", "runCli"),
    ):
        setattr(SprintAuditWaveExporter, alias, SprintAuditWaveExporter.__dict__[target])


_bindAuditExporterAliases()
