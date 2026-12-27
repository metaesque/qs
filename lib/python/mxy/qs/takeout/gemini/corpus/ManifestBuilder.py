"""Builder for 2-turn meta-chat queues, AudioX manifests, and family digests."""

from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .EpochArchiver import EpochArchiver
from .LegacyMigrator import LegacyMigrator
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs.takeout.gemini import catalog, digest, model  # ArchetypeClassifier, ChatCatalog, HeaderCache, DigestBundler, TranscriptExporter, Chat


class ManifestBuilder:
    """Exports meta-chat manifests, AudioX queues, and OPSEC-safe digests."""

    PROMPT_RECORDING_REL = "config/prompts/corpus_recording_synthesis_v28.md"
    PROMPT_CHAT_T1_REL = "config/prompts/corpus_chat_summary_turn1_v11.md"
    PROMPT_CHAT_T2_REL = "config/prompts/corpus_chat_details_turn2_v11.md"

    SUBSTANTIVE_MIN_TURNS: int = 10
    SUBSTANTIVE_MIN_BYTES: int = 25 * 1024
    TINY_GROUPABLE_MAX_BYTES: int = 15 * 1024
    MAX_TINY_CHATS_PER_SESSION: int = 3

    DEFAULT_HCIP_TURN2_PACK = (
        "AGENTS.md",
        "config/prompts/profiles/gemini_web.md",
        "hcip/docs/AGENTS.md",
        "hcip/data/hcip_analysis.md",
        "hcip/data/audio/hcip_primer.md",
        "hcip/data/hcip_llm_v{VER}.md",
        "hcip/data/hcip_master_v{VER}_addendum.md",
        "hcip/data/mail/VENDOR_QUOTES_VS_BOM.md",
        "hcip/data/tasks/hcip_todo_v{VER}.md",
        "WORKSPACE_INVENTORY.md",
    )
    OPSEC_FORBIDDEN_LINE_RE = re.compile(
        r"(?:\[TIER-1-(?:PROJECT-OPSEC|INTERNAL-ONLY)\]"
        r"|\[DO-NOT-INGEST[^\]]*\]|DO-NOT-INGEST|\bUSD/GPU-hr\b"
        r"|\b7\.25\s*USD\b|\bVera\s+Rubin\b|\bNVL72\b|\bwalk-away\b|\bsyncope\b)",
        re.IGNORECASE,
    )

    WAVE_MODE_BOTH = "both"
    WAVE_MODE_SUMMARIES = "summaries_only"
    WAVE_MODE_DETAILS = "details_only"
    VALID_WAVE_MODES = (WAVE_MODE_BOTH, WAVE_MODE_SUMMARIES, WAVE_MODE_DETAILS)
    DEFAULT_LAYER_A_EPOCH: int = EpochArchiver.DEFAULT_LAYER_A_EPOCH

    @staticmethod
    def _readJson(path: Path) -> Dict[str, Any]:
        """Read a JSON dict from path safely, returning {} on error."""
        return EpochArchiver._readJsonDict(path)

    @classmethod
    def _detectVer(cls, projects_root: Path, project_id: str = "hcip", fallback: int = 12) -> int:
        """Detect active major version from project.json, audiox_project, or _vN."""
        return EpochArchiver._detectProjectVer(projects_root, project_id=project_id, fallback=fallback)

    @classmethod
    def normWaveMode(
        cls,
        wave_mode: Optional[str] = None,
        summaries_only: bool = False,
        details_only: bool = False,
    ) -> str:
        """Resolve and validate wave_mode across both, summaries_only, details_only."""
        if summaries_only and details_only:
            raise ValueError("Cannot enable both summaries_only and details_only.")
        if summaries_only:
            return cls.WAVE_MODE_SUMMARIES
        if details_only:
            return cls.WAVE_MODE_DETAILS
        mode = str(wave_mode or cls.WAVE_MODE_BOTH).strip().lower()
        if mode not in cls.VALID_WAVE_MODES:
            raise ValueError(f"Unknown wave_mode {wave_mode!r}; expected {cls.VALID_WAVE_MODES}.")
        return mode

    @classmethod
    def loadTemplate(cls, projects_root: Path, rel_path: str) -> str:
        """Load a canonical zero-backtick prompt template from config/prompts/."""
        full_p = Path(projects_root).expanduser().resolve() / rel_path
        if not full_p.is_file():
            raise FileNotFoundError(f"Missing canonical prompt template: {rel_path}")
        txt = full_p.read_text(encoding="utf-8")
        if "\x60" in txt:
            raise ValueError(f"Prompt template contains forbidden backticks: {rel_path}")
        return txt

    @classmethod
    def renderTemplate(cls, template_text: str, variables: Mapping[str, Any]) -> str:
        """Hydrate {{KEY}} placeholders while enforcing zero backticks."""
        out = str(template_text)
        for key, val in variables.items():
            out = out.replace("{{" + str(key) + "}}", str(val).replace("\x60", ""))
        return out.strip() + "\n"

    @classmethod
    def resolveHcipFiles(
        cls, projects_root: Path, version: Optional[int] = None
    ) -> List[str]:
        """Resolve categorized HCIP baseline files via EpochArchiver."""
        return EpochArchiver.resolveBaseFiles(projects_root, project_id="hcip", version=version)

    @classmethod
    def classifySizing(cls, turn_count: int, transcript_bytes: int) -> str:
        """Classify a chat as solo_substantive, solo_medium, or groupable_tiny."""
        if int(turn_count) >= cls.SUBSTANTIVE_MIN_TURNS or int(transcript_bytes) >= cls.SUBSTANTIVE_MIN_BYTES:
            return "solo_substantive"
        if int(transcript_bytes) < cls.TINY_GROUPABLE_MAX_BYTES:
            return "groupable_tiny"
        return "solo_medium"

    @staticmethod
    def _loadDedupRecords(paths: Any, accounts: Sequence[str]) -> List[Dict[str, Any]]:
        """Hydrate and deduplicate cross-account Chat records via HeaderCache."""
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for hdr in catalog.HeaderCache.loadHeaders(paths, accounts, dedup_cross_account=False):
            grouped.setdefault(str(hdr["chat_id"]), []).append(hdr)
        records: List[Dict[str, Any]] = []
        for cid, grp in grouped.items():
            grp.sort(
                key=lambda r: (
                    not (r["account"] in ("default", "") or str(r["account"]).startswith(("u_", "gaia_"))),
                    r["sort_epoch"], r["turn_count"],
                ),
                reverse=True,
            )
            lead = catalog.HeaderCache.hydrateChat(paths, str(grp[0]["account"]), cid)
            if lead is None:
                continue
            comb = model.Chat.fromDict(lead.toDict())
            comb.account = str(grp[0]["account"])
            for other_hdr in grp[1 : ]:
                other = catalog.HeaderCache.hydrateChat(paths, str(other_hdr["account"]), cid)
                if other is not None:
                    comb.mergeChat(other)
            records.append({
                "chat": comb,
                "title": grp[0].get("title"),
                "date_ymd": grp[0].get("date_ymd"),
                "sort_epoch": max(float(r.get("sort_epoch") or 0.0) for r in grp),
            })
        return records

    @classmethod
    def _ensureTranscriptBytes(
        cls, paths: Any, chat: Any, trans_p: Path, mode: str, force: bool, dry_run: bool,
    ) -> int:
        """Export transcript.md when required and return UTF-8 byte length."""
        t_bytes = trans_p.stat().st_size if trans_p.is_file() else 0
        if mode != cls.WAVE_MODE_DETAILS and (force or not trans_p.is_file()):
            if dry_run:
                t_md, _ = digest.TranscriptExporter.renderTranscript(chat, paths.projects_root)
                return len(t_md.encode("utf-8"))
            digest.TranscriptExporter.exportChat(chat, paths, output_path=trans_p)
            return trans_p.stat().st_size if trans_p.is_file() else 0
        return t_bytes

    @classmethod
    def _buildCandidate(
        cls, paths: Any, rec: Mapping[str, Any], ver_int: int,
        norm_start: Optional[str], norm_end: Optional[str], include_other: bool,
        force_reanalyze: bool, mode: str, dry_run: bool,
        reanalyze_below_epoch: Optional[int] = None,
        archived_details_out: Optional[List[Dict[str, Any]]] = None,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """Inspect one catalog record and return (candidate_dict, archived_rec)."""
        chat = rec["chat"]
        c_start, c_end = chat.dateSpanYmd()
        eff_end = c_end if (c_end and c_end != "0000-00-00") else str(rec.get("date_ymd") or "0000-00-00")
        eff_start = c_start if (c_start and c_start != "0000-00-00") else eff_end
        if (norm_start and eff_end != "0000-00-00" and eff_end < norm_start) or (
            norm_end and eff_start != "0000-00-00" and eff_start > norm_end
        ):
            return None, None

        arch_cls = catalog.ArchetypeClassifier
        arch_info = arch_cls.classifyChat(chat)
        arch = arch_info["archetype"]
        if arch in (arch_cls.ARCHETYPE_WORKER, arch_cls.ARCHETYPE_DUD) or (
            arch == arch_cls.ARCHETYPE_OTHER and not include_other
        ):
            return None, None

        a_dir = paths.chat_analysis_dir(chat.chat_id)
        eligible_hcip = bool(arch_info["eligible_for_hcip_details"])
        needs, archived_rec = EpochArchiver.evalCandidateNeeds(
            a_dir, ver_int=ver_int, eligible_hcip=eligible_hcip,
            force_reanalyze=force_reanalyze, mode=mode, reanalyze_below_epoch=reanalyze_below_epoch,
            dry_run=dry_run, projects_root=paths.projects_root, archived_details_out=archived_details_out,
        )
        if needs is None:
            return None, archived_rec

        trans_p, ana_p = a_dir / "transcript.md", a_dir / "analysis.md"
        sum_p, ctx_p = a_dir / "summary.md", a_dir / "context.md"
        t_bytes = cls._ensureTranscriptBytes(paths, chat, trans_p, mode, force_reanalyze, dry_run)
        has_ana = ana_p.is_file() and ana_p.stat().st_size > 0
        leg_parts = bool(
            a_dir.is_dir() and not has_ana
            and any(a_dir.glob("summary_part_*_of_*.md"))
            and not any(a_dir.glob("analysis_part_*_of_*.md"))
        )
        ana_rel = f"qs/data/analysis/{chat.chat_id}/analysis.md"
        sum_rel = f"qs/data/analysis/{chat.chat_id}/summary.md"
        la_bytes = ana_p.stat().st_size if has_ana else (sum_p.stat().st_size if sum_p.is_file() else 0)
        cand = {
            "chat_id": chat.chat_id,
            "title": str(rec.get("title") or chat.title()).replace("\x60", ""),
            "archetype": arch, "eligible_hcip": eligible_hcip, "legacy_summary_parts": leg_parts,
            "turn_count": len(chat.turns), "date_ymd": eff_end,
            "sort_epoch": float(rec.get("sort_epoch") or 0.0),
            "transcript_bytes": t_bytes, "analysis_bytes": la_bytes, "summary_bytes": la_bytes,
            "sizing": cls.classifySizing(len(chat.turns), t_bytes),
            "transcript_rel": paths.format_lexical_rel(trans_p),
            "context_rel": paths.format_lexical_rel(ctx_p) if ctx_p.is_file() else None,
            "analysis_rel": ana_rel, "layer_a_rel": ana_rel if has_ana else sum_rel,
            "summary_rel": sum_rel, "details_rel": f"qs/data/analysis/{chat.chat_id}/details.md",
            "needs_turn1": needs[0], "needs_turn2": needs[1],
        }
        return cand, archived_rec

    @classmethod
    def _collectChatCandidates(
        cls, paths: Any, version: int, account: Optional[str],
        start_ymd: Optional[str], end_ymd: Optional[str], include_other: bool,
        force_reanalyze: bool, show_progress: bool = False,
        wave_mode: str = WAVE_MODE_BOTH, dry_run: bool = False,
        reanalyze_below_epoch: Optional[int] = None,
        archived_out: Optional[List[Dict[str, Any]]] = None,
        archived_details_out: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """Export transcripts when needed and return eligible chat descriptors."""
        mode = cls.normWaveMode(wave_mode)
        accounts = catalog.ChatCatalog.discoverAccounts(paths, account=account)
        raw_records = cls._loadDedupRecords(paths, accounts)
        norm_start = digest.DigestBundler.normYmdBound(start_ymd)
        norm_end = digest.DigestBundler.normYmdBound(end_ymd)
        ver_int = max(1, int(version))

        candidates: List[Dict[str, Any]] = []
        for r_idx, rec in enumerate(raw_records, start=1):
            cand, arch_rec = cls._buildCandidate(
                paths, rec, ver_int, norm_start, norm_end, include_other,
                force_reanalyze, mode, dry_run,
                reanalyze_below_epoch=reanalyze_below_epoch,
                archived_details_out=archived_details_out,
            )
            if arch_rec is not None and archived_out is not None:
                archived_out.append(arch_rec)
            if cand is None:
                continue
            if show_progress:
                kb = (cand["summary_bytes"] if mode == cls.WAVE_MODE_DETAILS else cand["transcript_bytes"]) / 1024.0
                sys.stderr.write(
                    f"\r  [export-queue {len(candidates) + 1} | scan {r_idx}/{len(raw_records)}] "
                    f"{cand['chat_id']} ({kb :.1f} KB)   "
                )
                sys.stderr.flush()
            candidates.append(cand)

        if show_progress and candidates:
            sys.stderr.write("\n")
            sys.stderr.flush()
        candidates.sort(key=lambda c: (c["date_ymd"], c["chat_id"]))
        return candidates

    @classmethod
    def _buildDetailsSession(
        cls, s_idx: int, cand: Mapping[str, Any], t2_tpl: str,
        baseline_files: Sequence[str], version: int,
    ) -> Dict[str, Any]:
        """Build a 1-turn Layer-B session reading analysis.md into summary+details."""
        cid = str(cand["chat_id"])
        base_str = ", ".join(baseline_files) or f"hcip/data/spec/compiled/llm.md (v{version})"
        src_la = str(cand.get("layer_a_rel") or cand.get("analysis_rel") or cand["summary_rel"])
        files = ["AGENTS.md", "config/prompts/profiles/gemini_web.md", *baseline_files, src_la]
        if cand.get("context_rel"):
            files.append(str(cand["context_rel"]))
        t2_sha12 = EpochArchiver.promptSha12(t2_tpl)
        t2_prompt = cls.renderTemplate(
            t2_tpl,
            {"CHAT_ID": cid, "VERSION": version, "CONTEXT_ATTACHMENT_LIST": base_str, "PROMPT_SHA12": t2_sha12},
        ).strip()
        exp_outs = [str(cand["summary_rel"]), str(cand["details_rel"])]
        return {
            "session_id": f"meta-chat-details-{s_idx :03d}-{cid[ : 8]}",
            "chat_ids": [cid], "session_mode": "solo_details_1_turn", "gear": "HIGH",
            "turn_1": {"turn": 1, "gear": "HIGH", "files": files, "expected_outputs": exp_outs, "prompt": t2_prompt},
            "turn_2": None,
            "attach_seed": {"target": "new", "gear": "HIGH", "pack_name": f"chat_details_{cid[ : 12]}.txt", "files": files, "prompt": t2_prompt},
        }

    @staticmethod
    def _turn1ExpectedOutputs(grp: Sequence[Mapping[str, Any]]) -> List[str]:
        """Return Turn-1 analysis.md paths plus standalone summary.md when non-project."""
        outs: List[str] = []
        for c in grp:
            cid = str(c["chat_id"])
            if c.get("legacy_summary_parts"):
                outs.append(str(c.get("summary_rel") or f"qs/data/analysis/{cid}/summary.md"))
                continue
            outs.append(str(c.get("analysis_rel") or f"qs/data/analysis/{cid}/analysis.md"))
            if not c.get("eligible_hcip", True):
                outs.append(str(c.get("summary_rel") or f"qs/data/analysis/{cid}/summary.md"))
        return outs

    @classmethod
    def _buildSessionDict(
        cls, s_idx: int, session_mode: str, grp: Sequence[Mapping[str, Any]],
        t1_tpl: str, t2_tpl: str, baseline_files: Sequence[str], version: int,
        layer_a_epoch: int = DEFAULT_LAYER_A_EPOCH, prompt_sha12: str = "",
    ) -> Dict[str, Any]:
        """Build one 2-turn meta-chat session manifest entry."""
        eff_epoch = EpochArchiver.normEpoch(layer_a_epoch)
        eff_sha12 = str(prompt_sha12 or "").strip().lower()[ : 12] or EpochArchiver.promptSha12(t1_tpl)
        cids = [str(c["chat_id"]) for c in grp]
        primary_cid = cids[0] if len(cids) == 1 else "|".join(cids)
        base_str = ", ".join(baseline_files) or f"hcip/data/spec/compiled/llm.md (v{version})"
        t1_files = ["AGENTS.md", "config/prompts/profiles/gemini_web.md"]
        for c in grp:
            t1_files.extend([str(c["transcript_rel"]), *([str(c["context_rel"])] if c.get("context_rel") else [])])

        t1_prompt = cls.renderTemplate(
            t1_tpl, {"CHAT_ID": primary_cid, "VERSION": version, "LAYER_A_EPOCH": eff_epoch, "PROMPT_SHA12": eff_sha12}
        ) + "\n" + EpochArchiver.formatEpochPrompt(eff_epoch, eff_sha12) + "\n"
        non_proj = [str(c["chat_id"]) for c in grp if not c.get("eligible_hcip", True)]
        if non_proj:
            t1_prompt += (
                "\nStandalone Non-Project Brief (" + ", ".join(f"@chat:{cid}" for cid in non_proj)
                + "): Also emit [FILE:qs/data/analysis/<chat_id>/summary.md] (<=3,500 chars, zero JSONL) and skip Layer B.\n"
            )
        if len(grp) > 1:
            t1_prompt += (
                "\nGrouped Tiny-Chat Pack (" + ", ".join(f"@chat:{cid}" for cid in cids)
                + "): Emit a separate [FILE:qs/data/analysis/<chat_id>/analysis.md] block for EACH attached chat_id.\n"
            )

        t2_spec: Optional[Dict[str, Any]] = None
        if any(c["needs_turn2"] for c in grp):
            t2_sha12 = EpochArchiver.promptSha12(t2_tpl)
            t2_prompt = cls.renderTemplate(
                t2_tpl, {"CHAT_ID": primary_cid, "VERSION": version, "CONTEXT_ATTACHMENT_LIST": base_str, "PROMPT_SHA12": t2_sha12}
            )
            if len(grp) > 1:
                t2_prompt += (
                    "\nGrouped Tiny-Chat Pack: Emit separate [FILE:qs/data/analysis/<chat_id>/summary.md] "
                    "and [FILE:qs/data/analysis/<chat_id>/details.md] blocks for EACH eligible chat_id.\n"
                )
            t2_outs = [
                p for c in grp if c["needs_turn2"]
                for p in ([str(c["details_rel"])] if c.get("legacy_summary_parts") else [str(c["summary_rel"]), str(c["details_rel"])])
            ]
            t2_spec = {"turn": 2, "gear": "HIGH", "files": list(baseline_files), "expected_outputs": t2_outs, "prompt": t2_prompt.strip()}

        clean_t1, t1_outs = t1_prompt.strip(), cls._turn1ExpectedOutputs(grp)
        return {
            "session_id": f"meta-chat-{s_idx :03d}-{cids[0][ : 8]}",
            "chat_ids": cids, "session_mode": session_mode, "gear": "HIGH",
            "layer_a_epoch": eff_epoch, "prompt_sha12": eff_sha12,
            "turn_1": {"turn": 1, "gear": "HIGH", "files": t1_files, "expected_outputs": t1_outs, "prompt": clean_t1},
            "turn_2": t2_spec,
            "attach_seed": {"target": "new", "gear": "HIGH", "pack_name": f"chat_forensic_{cids[0][ : 12]}.txt", "files": t1_files, "prompt": clean_t1},
        }

    @classmethod
    def _packSessions(
        cls, candidates: Sequence[Mapping[str, Any]], t1_tpl: str, t2_tpl: str,
        baseline_files: Sequence[str], version: int, wave_mode: str = WAVE_MODE_BOTH,
        layer_a_epoch: int = DEFAULT_LAYER_A_EPOCH, prompt_sha12: str = "",
    ) -> List[Dict[str, Any]]:
        """Pack solo chats 1-per-session, tiny <=3-per-session, or details items."""
        mode = cls.normWaveMode(wave_mode)
        if mode == cls.WAVE_MODE_DETAILS:
            return [cls._buildDetailsSession(i, c, t2_tpl, baseline_files, version) for i, c in enumerate(candidates, start=1)]
        solo_mode = "solo_summary_1_turn" if mode == cls.WAVE_MODE_SUMMARIES else "solo_2_turn"
        tiny_mode = "grouped_tiny_summary_1_turn" if mode == cls.WAVE_MODE_SUMMARIES else "grouped_tiny_2_turn"
        solo_items = [c for c in candidates if c["sizing"] != "groupable_tiny"]
        tiny_items = [c for c in candidates if c["sizing"] == "groupable_tiny"]
        tagged: List[Tuple[str, List[Mapping[str, Any]]]] = [(solo_mode, [c]) for c in solo_items]
        for idx in range(0, len(tiny_items), cls.MAX_TINY_CHATS_PER_SESSION):
            tagged.append((tiny_mode, list(tiny_items[idx : idx + cls.MAX_TINY_CHATS_PER_SESSION])))
        return [
            cls._buildSessionDict(i, s_m, grp, t1_tpl, t2_tpl, baseline_files, version, layer_a_epoch=layer_a_epoch, prompt_sha12=prompt_sha12)
            for i, (s_m, grp) in enumerate(tagged, start=1)
        ]

    @classmethod
    def buildChatManifest(
        cls, paths: Any, version: Optional[int] = None, account: Optional[str] = None,
        start_ymd: Optional[str] = None, end_ymd: Optional[str] = None,
        include_other: bool = False, force_reanalyze: bool = False,
        out_path: Optional[Path] = None, show_progress: bool = False,
        wave_mode: str = WAVE_MODE_BOTH, summaries_only: bool = False,
        details_only: bool = False, dry_run: bool = False,
        layer_a_epoch: int = DEFAULT_LAYER_A_EPOCH,
        reanalyze_below_epoch: Optional[int] = None, pilot: bool = False,
    ) -> Dict[str, Any]:
        """Compile 2-turn, layer-separated, or 1-item pilot queue manifest."""
        ver_int = max(1, int(version)) if version is not None else cls._detectVer(paths.projects_root, "hcip", fallback=12)
        eff_epoch, eff_reanalyze = EpochArchiver.normEpoch(layer_a_epoch), EpochArchiver.normReanalyzeMin(reanalyze_below_epoch)
        mode = cls.normWaveMode(wave_mode, summaries_only=summaries_only, details_only=details_only)
        t1_tpl = cls.loadTemplate(paths.projects_root, cls.PROMPT_CHAT_T1_REL) if mode != cls.WAVE_MODE_DETAILS else ""
        prompt_sha12 = EpochArchiver.promptSha12(t1_tpl) if t1_tpl else EpochArchiver.promptSha12File(paths.projects_root, cls.PROMPT_CHAT_T1_REL)
        t2_tpl = cls.loadTemplate(paths.projects_root, cls.PROMPT_CHAT_T2_REL) if mode != cls.WAVE_MODE_SUMMARIES else ""
        baseline_files = cls.resolveHcipFiles(paths.projects_root, version=ver_int) if mode != cls.WAVE_MODE_SUMMARIES else []

        archived_recs: List[Dict[str, Any]] = []
        archived_dets: List[Dict[str, Any]] = []
        candidates = cls._collectChatCandidates(
            paths=paths, version=ver_int, account=account, start_ymd=start_ymd, end_ymd=end_ymd,
            include_other=include_other, force_reanalyze=force_reanalyze, show_progress=show_progress,
            wave_mode=mode, dry_run=dry_run, reanalyze_below_epoch=eff_reanalyze,
            archived_out=archived_recs, archived_details_out=archived_dets,
        )
        if pilot:
            candidates = [dict(c, sizing="solo_substantive") for c in EpochArchiver.selectPilotItems(candidates, limit=1)]

        sessions = cls._packSessions(
            candidates, t1_tpl, t2_tpl, baseline_files, ver_int,
            wave_mode=mode, layer_a_epoch=eff_epoch, prompt_sha12=prompt_sha12,
        )
        det_la = [str(c.get("layer_a_rel") or c["analysis_rel"]) for c in candidates] if mode == cls.WAVE_MODE_DETAILS else []
        manifest: Dict[str, Any] = {
            "schema_version": 1, "kind": "qs_gemini_meta_chat_queue", "wave_mode": mode,
            "target_version": ver_int, "layer_a_epoch": eff_epoch, "prompt_sha12": prompt_sha12,
            "reanalyze_below_epoch": eff_reanalyze, "pilot": bool(pilot),
            "archived_legacy_summaries": [r["archived_rel"] for r in archived_recs],
            "archived_legacy_details": [r["archived_rel"] for r in archived_dets],
            "prompt_templates": {
                "turn_1": cls.PROMPT_CHAT_T1_REL if mode != cls.WAVE_MODE_DETAILS else None,
                "turn_2": cls.PROMPT_CHAT_T2_REL if mode != cls.WAVE_MODE_SUMMARIES else None,
            },
            "candidate_chat_count": len(candidates), "session_count": len(sessions),
            "solo_session_count": sum(1 for s in sessions if str(s["session_mode"]).startswith("solo_")),
            "grouped_tiny_session_count": sum(1 for s in sessions if str(s["session_mode"]).startswith("grouped_tiny_")),
            "transcript_rel_paths": [] if mode == cls.WAVE_MODE_DETAILS else [str(c["transcript_rel"]) for c in candidates],
            "analysis_rel_paths": det_la, "summary_rel_paths": det_la, "sessions": sessions,
        }
        if out_path is not None and not dry_run:
            resolved_out = Path(out_path).expanduser().resolve()
            workspace.AtomicFileWriter.write_json_atomic(resolved_out, manifest)
            manifest["output_path"] = str(resolved_out)
        return manifest

    @classmethod
    def _resolveAudioxPlan(
        cls, root: Path, col: str, item_dir: Path, mode: str,
        has_trans: bool, eff_det: bool, arch_det: Optional[Mapping[str, Any]],
        force_reanalyze: bool, skip_lb: bool,
    ) -> Tuple[Optional[Tuple[bool, bool, str, List[str]]], Optional[str]]:
        """Resolve (needs_la, needs_det, src_rel, expected_outs) for one AudioX item."""
        trans_p, ana_p = item_dir / "transcript.md", item_dir / "analysis.md"
        sum_p, audio_p = item_dir / "summary.md", item_dir / "original.m4a"
        rel_d = f"{col}/{item_dir.name}"
        if mode == cls.WAVE_MODE_DETAILS:
            if skip_lb:
                return None, None
            la_p = ana_p if (ana_p.is_file() and ana_p.stat().st_size > 0) else (
                sum_p if (sum_p.is_file() and sum_p.stat().st_size > 0) else None
            )
            if la_p is None:
                return None, (rel_d if not has_trans and audio_p.exists() else None)
            if eff_det and not force_reanalyze and arch_det is None:
                return None, None
            return (False, True, la_p.relative_to(root).as_posix(), [f"{rel_d}/summary.md", f"{rel_d}/details.md"]), None
        if not has_trans:
            return None, (rel_d if audio_p.exists() else None)
        t_rel = trans_p.relative_to(root).as_posix()
        if mode == cls.WAVE_MODE_SUMMARIES:
            if not force_reanalyze and LegacyMigrator.hasRecordsLayerA(item_dir):
                return None, None
            outs = [f"{rel_d}/analysis.md", *([f"{rel_d}/summary.md"] if skip_lb else [])]
            return (True, False, t_rel, outs), None
        has_la = LegacyMigrator.hasValidLayerA(item_dir)
        if skip_lb:
            has_b = sum_p.is_file() and sum_p.stat().st_size >= 80
            if has_la and has_b and not force_reanalyze:
                return None, None
            return (True, False, t_rel, [f"{rel_d}/analysis.md", f"{rel_d}/summary.md"]), None
        if has_la and eff_det and not force_reanalyze and arch_det is None:
            return None, None
        outs = [f"{rel_d}/analysis.md", f"{rel_d}/summary.md", f"{rel_d}/details.md"]
        return (force_reanalyze or not has_la, force_reanalyze or arch_det is not None or not eff_det, t_rel, outs), None

    @classmethod
    def _inspectAudioxItem(
        cls, root: Path, col: str, item_dir: Path, rec_tpl: str,
        baseline_files: Sequence[str], project_label: str, ver_int: int,
        force_reanalyze: bool, mode: str = WAVE_MODE_BOTH, dry_run: bool = False,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """Inspect one AudioX item folder and build queue entry when needed."""
        trans_p, ana_p = item_dir / "transcript.md", item_dir / "analysis.md"
        sum_p, ctx_p = item_dir / "summary.md", item_dir / "context.md"
        meta = cls._readJson(item_dir / "item_meta.json")
        skip_lb = bool(meta.get("skipLayerB") or meta.get("skip_layer_b"))
        has_trans = trans_p.is_file() and trans_p.stat().st_size >= 200
        arch_det = (
            EpochArchiver.archiveOldDetails(item_dir, target_version=ver_int, dry_run=dry_run, projects_root=root)
            if (not skip_lb and mode != cls.WAVE_MODE_SUMMARIES) else None
        )
        det_dry = arch_det is not None and dry_run
        has_b1 = (not ana_p.is_file()) or (not det_dry and sum_p.is_file() and sum_p.stat().st_size >= 80)
        eff_det = False if det_dry else (EpochArchiver.hasTargetDetails(item_dir, ver_int) and has_b1)
        plan, raw_rel = cls._resolveAudioxPlan(
            root, col, item_dir, mode, has_trans, eff_det, arch_det, force_reanalyze, skip_lb
        )
        if plan is None:
            return None, raw_rel

        needs_la, needs_det, src_rel, expected_outs = plan
        files = [*baseline_files, src_rel]
        if ctx_p.is_file():
            files.append(ctx_p.relative_to(root).as_posix())
        base_str = ", ".join(baseline_files) or f"hcip/data/spec/compiled/llm.md (v{ver_int})"
        prompt_txt = cls.renderTemplate(
            rec_tpl,
            {"ITEM_NAME": item_dir.name, "PROJECT_LABEL": project_label, "VERSION": ver_int, "CONTEXT_ATTACHMENT_LIST": base_str},
        )
        la_sz = ana_p.stat().st_size if ana_p.is_file() else (sum_p.stat().st_size if sum_p.is_file() else 0)
        return (
            {
                "collection": col, "item_name": item_dir.name, "wave_mode": mode,
                "skip_layer_b": skip_lb, "needs_summary": needs_la, "needs_details": needs_det,
                "transcript_bytes": trans_p.stat().st_size if trans_p.is_file() else 0,
                "analysis_bytes": la_sz, "summary_bytes": la_sz,
                "gear": "HIGH", "files": files, "expected_outputs": expected_outs,
                "prompt": prompt_txt.strip(),
            },
            None,
        )

    @classmethod
    def buildAudioxQueue(
        cls, projects_root: Path, audiox_root: Path,
        project_label: str = "Campus Innovation Park (HCIP)",
        version: Optional[int] = None, collections: Optional[Sequence[str]] = None,
        force_reanalyze: bool = False, out_path: Optional[Path] = None,
        wave_mode: str = WAVE_MODE_BOTH, summaries_only: bool = False,
        details_only: bool = False, dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Build synthesis queue across AudioX items targeting details.md."""
        root = Path(projects_root).expanduser().resolve()
        ax_root = Path(audiox_root).expanduser().resolve()
        ver_int = max(1, int(version)) if version is not None else cls._detectVer(root, "hcip", fallback=12)
        mode = cls.normWaveMode(wave_mode, summaries_only=summaries_only, details_only=details_only)
        rec_tpl = cls.loadTemplate(root, cls.PROMPT_RECORDING_REL)
        if mode == cls.WAVE_MODE_SUMMARIES:
            ax_cfg = cls._readJson(ax_root / "audiox_project.json")
            primer_name = Path(str(ax_cfg.get("primerAttachment") or "hcip_primer.md")).name
            primer_p = ax_root / primer_name
            baseline_files = [rel for rel in ("AGENTS.md", "config/prompts/profiles/gemini_web.md") if (root / rel).is_file()]
            if primer_p.is_file():
                baseline_files.append(primer_p.resolve().relative_to(root).as_posix())
        else:
            baseline_files = cls.resolveHcipFiles(root, version=ver_int)

        cols = [str(c).strip() for c in collections if str(c).strip()] if collections else ["meetings", "moonshots", "misc"]
        queued_items: List[Dict[str, Any]] = []
        raw_pending: List[str] = []
        for col in cols:
            c_dir = ax_root / col
            if not c_dir.is_dir():
                continue
            for item_dir in sorted(c_dir.iterdir(), key=lambda p: p.name):
                if not item_dir.is_dir() or item_dir.name.startswith((".", "_")):
                    continue
                q_entry, raw_rel = cls._inspectAudioxItem(
                    root, col, item_dir, rec_tpl, baseline_files, project_label, ver_int,
                    force_reanalyze, mode=mode, dry_run=dry_run,
                )
                if raw_rel:
                    raw_pending.append(raw_rel)
                elif q_entry is not None:
                    queued_items.append(q_entry)

        manifest: Dict[str, Any] = {
            "schema_version": 1, "kind": "audiox_transcript_synthesis_queue", "wave_mode": mode,
            "target_version": ver_int, "prompt_template": cls.PROMPT_RECORDING_REL,
            "queued_item_count": len(queued_items), "raw_audio_untranscribed": raw_pending,
            "items": queued_items,
        }
        if out_path is not None and not dry_run:
            resolved_out = Path(out_path).expanduser().resolve()
            workspace.AtomicFileWriter.write_json_atomic(resolved_out, manifest)
            manifest["output_path"] = str(resolved_out)
        return manifest

    @classmethod
    def renderFamilyDigest(
        cls, raw_lines_or_markdown: str,
        title: str = "Campus Innovation Park \u2014 Co-Founder and Family Progress Digest",
    ) -> str:
        """Render an OPSEC-filtered, zero-backtick family progress digest."""
        middle_name = "Wade " + "Martin " + "Holst"
        safe_lines: List[str] = [f"# {str(title).replace(chr(96), '').strip()}", ""]
        for raw_ln in str(raw_lines_or_markdown or "").replace("\r\n", "\n").split("\n"):
            if cls.OPSEC_FORBIDDEN_LINE_RE.search(raw_ln):
                continue
            cleaned = raw_ln.replace("\x60", "").replace(middle_name, "Wade Holst")
            cleaned = re.sub(r"\b(?:CA|C)\x24\s*(\d[\d,]*(?:\.\d+)?)", r"\1 CAD", cleaned)
            cleaned = re.sub(r"\x24\s*(\d[\d,]*(?:\.\d+)?)", r"\1 USD", cleaned)
            safe_lines.append(cleaned.replace("\x24", "USD ").rstrip())
        return re.sub(r"\n{3,}", "\n\n", "\n".join(safe_lines)).strip() + "\n"

    # Legacy snake_case 1-line compatibility aliases.
    normalize_wave_mode = normWaveMode
    load_prompt_template = loadTemplate
    load_template = loadTemplate
    render_template = renderTemplate
    resolve_hcip_baseline_files = resolveHcipFiles
    resolve_hcip_files = resolveHcipFiles
    classify_session_sizing = classifySizing
    classify_sizing = classifySizing
    build_chat_meta_manifest = buildChatManifest
    build_chat_manifest = buildChatManifest
    build_audiox_transcript_manifest = buildAudioxQueue
    build_audiox_queue = buildAudioxQueue
    render_family_progress_digest = renderFamilyDigest
    render_family_digest = renderFamilyDigest
    _has_valid_records_summary = EpochArchiver.hasRecordsSummary
    _build_details_only_session = _buildDetailsSession
    _collect_eligible_chat_candidates = _collectChatCandidates
    _pack_chat_sessions = _packSessions
