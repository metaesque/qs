"""End-to-end HCIP chat 5-file synthesis wave builder and stage-next chainer."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .EpochArchiver import EpochArchiver
from .HcipRubricPacker import HcipRubricPacker
from .HcipWaveCache import HcipWaveCache
from .HcipWaveEmitter import HcipWaveEmitter
from .LegacyMigrator import LegacyMigrator
from .ManifestBuilder import ManifestBuilder
from .StrategyChatExporter import StrategyChatExporter
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import privacy, takeout  # ProgressReporter, SensitivityClassifier
from mxy.qs.takeout.gemini import catalog, digest  # ArchetypeClassifier, BucketClassifier, DigestBundler, ForensicPacker, TitleAuditor

_RAW_TAINT_RE = re.compile(
    r"(?:^|\n)\s*(?:\[x\]|/x)(?=\s|$|:)", re.IGNORECASE
)


class HcipWaveChainer:
    """Filters clean HCIP chats and chains non-truncated 5-file waves."""

    SCHEMA_VERSION = 1
    MANIFEST_FILENAME = "hcip_chat_waves_manifest.json"
    STATE_FILENAME = "hcip_chat_waves_state.json"
    LAYER_A_WAVE_BYTES = 200 * 1024
    LAYER_A_ENTRY_BYTES = 185 * 1024
    LAYER_A_PART_BYTES = 155 * 1024
    LAYER_B_WAVE_BYTES = 180 * 1024
    STATIC_CTX_CAP_BYTES = 96 * 1024
    MAX_BATCHES = 8

    @classmethod
    def manifestPath(cls, paths: Any) -> Path:
        """Return canonical hcip_chat_waves_manifest.json path."""
        return paths.bundlesDir() / cls.MANIFEST_FILENAME

    @classmethod
    def statePath(cls, paths: Any) -> Path:
        """Return canonical hcip_chat_waves_state.json cursor path."""
        return paths.bundlesDir() / cls.STATE_FILENAME

    @classmethod
    def isTainted(cls, chat: Any, paths: Optional[Any] = None) -> Tuple[bool, List[str]]:
        """Return (is_sensitive, reasons) enforcing [X] and /x quarantine."""
        reasons: List[str] = []
        bv = catalog.BucketClassifier.classifyChat(chat, paths=paths)
        clf_cls = privacy.SensitivityClassifier
        if (
            bv.get("is_sensitive")
            or bv.get("bucket") == catalog.BucketClassifier.BUCKET_SENSITIVE
            or bv.get("primary_bucket") == catalog.BucketClassifier.BUCKET_SENSITIVE
            or not clf_cls.isAllowed(
                str(bv.get("privacy_tier") or clf_cls.TIER_PERSONAL), clf_cls.TIER_CONFIDENTIAL
            )
        ):
            reasons.extend(str(r) for r in (bv.get("reasons") or ("sensitive_tier",)))
        blobs = [str(chat.title() or "")]
        for turn in getattr(chat, "turns", None) or ():
            blobs.append(str(getattr(turn.prompt, "markdown", "") or ""))
            blobs.append(str(getattr(turn.response, "markdown", "") or ""))
            blobs.append(str(getattr(turn, "thinking_markdown", "") or ""))
        if any(_RAW_TAINT_RE.search(b) for b in blobs if b):
            reasons.append("raw_x_taint")
        deduped = list(dict.fromkeys(reasons))
        return (len(deduped) > 0, deduped)

    @classmethod
    def _classifyHcip(
        cls,
        chat: Any,
        paths: Any,
        ledgers: Mapping[str, Any],
        include_sprints: bool,
        include_duds: bool = False,
    ) -> Dict[str, Any]:
        """Classify one hydrated Chat for clean HCIP 5-file synthesis."""
        if not getattr(chat, "turns", None):
            return {"selected": False, "reason": "empty_chat"}
        tainted, t_reasons = cls.isTainted(chat, paths=paths)
        if tainted:
            return {
                "selected": False,
                "reason": "excluded_sensitive",
                "taint_reasons": t_reasons,
            }
        arch = str(catalog.ArchetypeClassifier.classifyChat(chat)["archetype"])
        if arch == catalog.ArchetypeClassifier.ARCHETYPE_WORKER:
            return {"selected": False, "reason": "excluded_worker"}
        bv = catalog.BucketClassifier.classifyChat(chat, paths=paths)
        if bool(bv.get("is_sprint_stub")) and not include_sprints:
            return {"selected": False, "reason": "excluded_sprint_stub"}
        is_sprint = StrategyChatExporter._isSprintChat(chat, arch, ledgers)
        if is_sprint and not include_sprints:
            return {"selected": False, "reason": "excluded_sprint"}
        if arch == catalog.ArchetypeClassifier.ARCHETYPE_DUD and not include_duds:
            ana_dir = paths.chatAnalysisDir(chat.chat_id)
            if not LegacyMigrator.hasRecordsLayerA(ana_dir):
                return {"selected": False, "reason": "excluded_dud"}
        if (
            bv["primary_bucket"] != catalog.BucketClassifier.BUCKET_HCIP
            or bv["bucket"] != catalog.BucketClassifier.BUCKET_HCIP
            or bv["is_other_code_project"]
        ):
            return {"selected": False, "reason": "non_hcip"}
        reasons = list(bv.get("hcip_reasons") or ("hcip_bucket",))
        return {
            "selected": True,
            "reason": reasons[0],
            "archetype": "sprint" if is_sprint else arch,
            "match_reasons": reasons,
            "bucket": "hcip",
            "primary_bucket": "hcip",
        }

    @classmethod
    def filterHcipChats(
        cls,
        paths: Any,
        *,
        account: Optional[str] = None,
        chat_ids: Optional[Sequence[str]] = None,
        since_ymd: Optional[str] = None,
        until_ymd: Optional[str] = None,
        include_sprints: bool = False,
        include_duds: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Scan catalog via HcipWaveCache and hydrate only selected HCIP chats."""
        scan = HcipWaveCache.scanCatalog(
            paths,
            account=account,
            chat_ids=chat_ids,
            since_ymd=since_ymd,
            until_ymd=until_ymd,
            include_sprints=include_sprints,
            include_duds=include_duds,
            progress=progress,
        )
        sel_ids = [str(r["chat_id"]) for r in scan["selected"]]
        hydrated: Dict[str, Any] = {}
        if sel_ids:
            loaded, _ = StrategyChatExporter._loadTargetChats(
                paths, account, sel_ids, None
            )
            hydrated = {str(c.chat_id).strip().lower(): c for c in loaded}
        selected: List[Tuple[Any, Dict[str, Any]]] = []
        for row in scan["selected"]:
            cid = str(row["chat_id"])
            chat = hydrated.get(cid)
            if chat is None:
                continue
            v = row.get("verdict") or {}
            reasons = list(v.get("hcip_reasons") or (row.get("match_reason") or "hcip_bucket",))
            verdict = {
                "selected": True,
                "reason": str(row.get("match_reason") or reasons[0]),
                "archetype": "sprint" if v.get("is_sprint") else str(v.get("archetype") or "other"),
                "match_reasons": reasons,
                "bucket": "hcip",
                "primary_bucket": "hcip",
            }
            selected.append((chat, verdict))
        return {
            "scanned_count": scan["scanned_count"],
            "cache_hits": scan["cache_hits"],
            "cache_misses": scan["cache_misses"],
            "selected": selected,
            "skipped_counts": scan["skipped_counts"],
            "excluded_sensitive_ids": scan["excluded_sensitive_ids"],
        }

    @staticmethod
    def _hasLayerBSummary(roots: Sequence[Path]) -> bool:
        """Return True when a non-legacy Layer-B1 summary.md exists."""
        for root in roots:
            sp = root / "summary.md"
            if not sp.is_file() or sp.stat().st_size < 40:
                continue
            txt = sp.read_text(encoding="utf-8", errors="ignore")
            if not LegacyMigrator.isLegacyText(txt):
                return True
        return False

    @classmethod
    def _inspectChatState(
        cls, chat: Any, match_info: Mapping[str, Any], paths: Any, out_root: Path, ver_int: int, *,
        materialize: bool, dry_run: bool, force: bool
    ) -> Dict[str, Any]:
        """Optionally export missing transcript/conversation and audit 5 files."""
        cid = str(chat.chat_id)
        ana_dir = paths.chatAnalysisDir(cid).resolve()
        dest_dir = (out_root / StrategyChatExporter.buildFolderSlug(chat)).resolve()
        tr_exported = cv_exported = False
        if materialize:
            had_tr = (ana_dir / "transcript.md").is_file() and (
                dest_dir / "transcript.md"
            ).is_file()
            had_cv = (ana_dir / "conversation.md").is_file() and (
                dest_dir / "conversation.md"
            ).is_file()
            if not dry_run:
                StrategyChatExporter.exportChatFolder(
                    chat, paths, match_info, output_dir=out_root, dry_run=False, force=force
                )
                HcipRubricPacker.ensureConversation(
                    chat, paths, dest_dir=dest_dir, dry_run=False, force=force
                )
                HcipRubricPacker.syncFiveFiles(paths, cid, dest_dir=dest_dir, dry_run=False)
            tr_exported = force or not had_tr
            cv_exported = force or not had_cv

        roots = (dest_dir, ana_dir)
        has_tr = any((r / "transcript.md").is_file() and (r / "transcript.md").stat().st_size > 0 for r in roots)
        has_cv = any((r / "conversation.md").is_file() and (r / "conversation.md").stat().st_size > 0 for r in roots)
        has_la = any(LegacyMigrator.hasRecordsLayerA(r) for r in roots)
        has_b1 = cls._hasLayerBSummary(roots)
        has_det = any(EpochArchiver.hasTargetDetails(r, ver_int) for r in roots)
        present = {
            "transcript.md": has_tr or (materialize and dry_run), "analysis.md": has_la,
            "summary.md": has_b1, "details.md": has_det,
            "conversation.md": has_cv or (materialize and dry_run)
        }
        missing = [fn for fn in StrategyChatExporter.FIVE_FILES if not present[fn]]
        needs_la = bool(force or not has_la)
        needs_lb = bool(force or not (has_b1 and has_det))
        c_start, c_end = chat.dateSpanYmd()
        return {
            "chat": chat, "chat_id": cid, "title": str(chat.title() or "").replace("\x60", "'"),
            "date_ymd": c_end if (c_end and c_end != "0000-00-00") else (c_start or "0000-00-00"),
            "turn_count": len(chat.turns), "ana_dir": ana_dir, "dest_dir": dest_dir,
            "folder_rel": paths.lexicalRel(dest_dir), "present": present, "missing_files": missing,
            "five_file_complete": len(missing) == 0, "transcript_exported": tr_exported,
            "conversation_exported": cv_exported, "needs_layer_a": needs_la,
            "needs_layer_b": needs_lb, "ready_layer_b": bool(needs_lb and has_la and not needs_la)
        }

    @staticmethod
    def _stateFromCached(row: Mapping[str, Any], force: bool) -> Dict[str, Any]:
        """Build read-only 5-file state dict from a cached HcipWaveCache row."""
        rd = row.get("readiness") or {}
        present = dict(rd.get("present") or {})
        missing = list(rd.get("missing_files") or ())
        has_la = bool(rd.get("has_layer_a"))
        has_b1 = bool(rd.get("has_layer_b_summary"))
        has_det = bool(rd.get("has_target_details"))
        needs_la = bool(force or not has_la)
        needs_lb = bool(force or not (has_b1 and has_det))
        return {
            "chat": None,
            "chat_id": str(row["chat_id"]),
            "title": str(row["title"]),
            "date_ymd": str(row["date_ymd"]),
            "turn_count": int(row["turn_count"]),
            "ana_dir": Path(row["ana_dir"]),
            "dest_dir": Path(row["dest_dir"]),
            "folder_rel": str(row["folder_rel"]),
            "present": present,
            "missing_files": missing,
            "five_file_complete": bool(rd.get("five_file_complete")),
            "transcript_exported": False,
            "conversation_exported": False,
            "needs_layer_a": needs_la,
            "needs_layer_b": needs_lb,
            "ready_layer_b": bool(needs_lb and has_la and not needs_la),
        }

    @classmethod
    def _assembleReport(
        cls,
        ver_int: int,
        is_dry: bool,
        filtered: Mapping[str, Any],
        states: Sequence[Mapping[str, Any]],
        rubrics: Mapping[str, Any],
        la_waves: Sequence[Mapping[str, Any]],
        lb_waves: Sequence[Mapping[str, Any]],
        man_rel: str,
    ) -> Dict[str, Any]:
        """Assemble canonical manifest report dictionary across HCIP states."""
        all_waves = [*la_waves, *lb_waves]
        file_counts = {
            fn: sum(1 for st in states if st["present"].get(fn))
            for fn in StrategyChatExporter.FIVE_FILES
        }
        return {
            "schema_version": cls.SCHEMA_VERSION,
            "target_version": ver_int,
            "dry_run": is_dry,
            "scanned_count": filtered["scanned_count"],
            "cache_hits": int(filtered.get("cache_hits", 0)),
            "cache_misses": int(filtered.get("cache_misses", 0)),
            "hcip_chat_count": len(states),
            "complete_five_file_count": sum(1 for st in states if st["five_file_complete"]),
            "transcripts_exported": sum(1 for st in states if st["transcript_exported"]),
            "conversations_exported": sum(1 for st in states if st["conversation_exported"]),
            "pending_layer_a_count": sum(1 for st in states if st["needs_layer_a"]),
            "ready_layer_b_count": sum(1 for st in states if st["ready_layer_b"]),
            "blocked_layer_b_count": sum(
                1 for st in states if st["needs_layer_b"] and not st["ready_layer_b"]
            ),
            "skipped_counts": filtered["skipped_counts"],
            "excluded_sensitive_ids": filtered["excluded_sensitive_ids"],
            "file_counts": file_counts,
            "rubrics": dict(rubrics),
            "layer_a_waves": list(la_waves),
            "layer_b_waves": list(lb_waves),
            "waves": all_waves,
            "all_caps_ok": all(w["cap_ok"] for w in all_waves),
            "manifest_rel_path": man_rel,
            "chats": [
                {
                    "chat_id": st["chat_id"],
                    "title": st["title"],
                    "date_ymd": st["date_ymd"],
                    "turn_count": st["turn_count"],
                    "folder_rel": st["folder_rel"],
                    "missing_files": st["missing_files"],
                    "five_file_complete": st["five_file_complete"],
                    "needs_layer_a": st["needs_layer_a"],
                    "ready_layer_b": st["ready_layer_b"],
                }
                for st in states
            ],
        }

    @classmethod
    def buildWaves(
        cls,
        paths: Any,
        *,
        account: Optional[str] = None,
        chat_ids: Optional[Sequence[str]] = None,
        since_ymd: Optional[str] = None,
        until_ymd: Optional[str] = None,
        version: Optional[int] = None,
        include_sprints: bool = False,
        include_duds: bool = False,
        force: bool = False,
        materialize: bool = True,
        dry_run: bool = False,
        progress: Any = None,
        load_chats_fn: Optional[Callable[..., Sequence[Any]]] = None,
    ) -> Dict[str, Any]:
        """Filter clean HCIP chats via cache, export transcripts, and build waves."""
        ver_int = (
            max(1, int(version))
            if version is not None
            else ManifestBuilder._detectVer(paths.projects_root, "hcip", fallback=12)
        )
        scan = HcipWaveCache.scanCatalog(
            paths,
            account=account,
            chat_ids=chat_ids,
            since_ymd=since_ymd,
            until_ymd=until_ymd,
            version=ver_int,
            include_sprints=include_sprints,
            include_duds=include_duds,
            progress=progress,
            load_chats_fn=load_chats_fn,
        )
        out_root = StrategyChatExporter.defaultOutDir(paths).resolve()
        states: List[Dict[str, Any]] = []
        if not materialize:
            states = [cls._stateFromCached(r, force) for r in scan["selected"]]
        else:
            sel_ids = [str(r["chat_id"]) for r in scan["selected"]]
            hydrated: Dict[str, Any] = {}
            if sel_ids:
                loaded = (
                    load_chats_fn(paths, account, sel_ids)
                    if load_chats_fn is not None
                    else StrategyChatExporter._loadTargetChats(paths, account, sel_ids, None)[0]
                )
                hydrated = {str(c.chat_id).strip().lower(): c for c in loaded}
            for row in scan["selected"]:
                chat = hydrated.get(str(row["chat_id"]))
                if chat is None:
                    continue
                v = row.get("verdict") or {}
                m_info = {
                    "selected": True,
                    "reason": str(row.get("match_reason") or "hcip_bucket"),
                    "match_reasons": list(v.get("hcip_reasons") or ("hcip_bucket",)),
                }
                states.append(
                    cls._inspectChatState(
                        chat, m_info, paths, out_root, ver_int,
                        materialize=True, dry_run=dry_run, force=force,
                    )
                )
        is_dry = bool(dry_run or not materialize)
        rubrics = HcipRubricPacker.compileRubrics(paths, dry_run=is_dry)
        la_waves: List[Dict[str, Any]] = []
        lb_waves: List[Dict[str, Any]] = []
        if materialize:
            la_sha = hashlib.sha256(str(rubrics["layer_a_bytes"]).encode("utf-8")).hexdigest()[:12]
            lb_sha = hashlib.sha256(str(rubrics["layer_b_bytes"]).encode("utf-8")).hexdigest()[:12]
            la_waves = HcipWaveEmitter.emitLayerWaves(
                paths, "layer_a", HcipWaveEmitter.expandLayerA(states, paths, force=force),
                rubric_rel=rubrics["layer_a_rel"], ver_int=ver_int, epoch=1, sha12=la_sha, dry_run=dry_run,
            )
            lb_waves = HcipWaveEmitter.emitLayerWaves(
                paths, "layer_b", HcipWaveEmitter.expandLayerB(states),
                rubric_rel=rubrics["layer_b_rel"], ver_int=ver_int, epoch=1, sha12=lb_sha, dry_run=dry_run,
            )
        man_p = cls.manifestPath(paths)
        report = cls._assembleReport(
            ver_int, is_dry, scan, states, rubrics,
            la_waves, lb_waves, paths.lexicalRel(man_p),
        )
        if materialize and not dry_run:
            man_p.parent.mkdir(parents=True, exist_ok=True)
            workspace.AtomicFileWriter.write_json_atomic(man_p, report)
        return report

    @classmethod
    def _selectNextWave(
        cls, paths: Any, waves: Sequence[Mapping[str, Any]], reset_state: bool
    ) -> Tuple[Dict[str, Any], List[str], bool]:
        """Select the next unstaged wave signature from persisted cursor state."""
        st_path = cls.statePath(paths)
        staged: List[str] = []
        if not reset_state and st_path.is_file():
            try:
                raw = json.loads(st_path.read_text(encoding="utf-8"))
                if isinstance(raw, Mapping):
                    staged = [str(s) for s in (raw.get("staged_signatures") or ()) if s]
            except (OSError, ValueError, TypeError):
                staged = []
        seen = set(staged)
        for wave in waves:
            sig = f"{wave['sprint_id']}:{wave['wave_sha12']}"
            if sig not in seen:
                return dict(wave), staged, False
        return dict(waves[0]), staged, True

    @classmethod
    def _dispatchWave(
        cls,
        chosen: Mapping[str, Any],
        *,
        mode: str,
        prompt: str,
        chat_scope: Optional[str],
        bridge_url: str,
        dry_run: bool,
        urlopen_fn: Optional[Callable[..., Any]],
    ) -> Dict[str, Any]:
        """Dispatch wave manifest to Mission Control with offline fault isolation."""
        endpoint = f"{bridge_url.rstrip('/')}/composer-queue"
        req_meta = {
            "mode": mode,
            "chat_scope": chat_scope,
            "pack_rel": chosen["sprint_file_rel"],
        }
        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "endpoint": endpoint,
                "request": req_meta,
            }
        try:
            return digest.ForensicPacker.dispatchToMc(
                pack_rel=chosen["sprint_file_rel"],
                mode=mode,
                prompt=prompt,
                chat_scope=chat_scope,
                bridge_url=bridge_url,
                urlopen_fn=urlopen_fn,
            )
        except (OSError, json.JSONDecodeError) as exc:
            return {
                "ok": False,
                "endpoint": endpoint,
                "warning": str(exc),
                "error": str(exc),
                "request": req_meta,
            }

    @classmethod
    def stageNext(
        cls,
        paths: Any,
        *,
        account: Optional[str] = None,
        chat_ids: Optional[Sequence[str]] = None,
        since_ymd: Optional[str] = None,
        until_ymd: Optional[str] = None,
        version: Optional[int] = None,
        include_sprints: bool = False,
        include_duds: bool = False,
        force: bool = False,
        reset_state: bool = False,
        send: bool = False,
        chat_scope: Optional[str] = None,
        bridge_url: str = digest.ForensicPacker.DEFAULT_BRIDGE_URL,
        dry_run: bool = False,
        progress: Any = None,
        urlopen_fn: Optional[Callable[..., Any]] = None,
    ) -> Dict[str, Any]:
        """Build missing transcripts/waves and stage the next pending HCIP wave."""
        report = cls.buildWaves(
            paths,
            account=account,
            chat_ids=chat_ids,
            since_ymd=since_ymd,
            until_ymd=until_ymd,
            version=version,
            include_sprints=include_sprints,
            include_duds=include_duds,
            force=force,
            materialize=True,
            dry_run=dry_run,
            progress=progress,
        )
        waves = list(report["waves"])
        if not waves:
            return {**report, "staged": False, "reason": "all_complete", "selected_wave": None}
        chosen, staged_sigs, re_staged = cls._selectNextWave(paths, waves, reset_state)
        sig = f"{chosen['sprint_id']}:{chosen['wave_sha12']}"
        mode = "send" if send else "stage"
        prompt = (
            f"Launch HCIP 5-file synthesis sprint {chosen['sprint_id']} "
            f"({chosen['layer']}, {chosen['batch_count']} batch(es)) from "
            f"attached SPRINT manifest {chosen['sprint_file_rel']} using "
            f"rubric {chosen['rubric_rel']} and wave pack {chosen['wave_pack_rel']}."
        )
        disp = cls._dispatchWave(
            chosen,
            mode=mode,
            prompt=prompt,
            chat_scope=chat_scope,
            bridge_url=bridge_url,
            dry_run=dry_run,
            urlopen_fn=urlopen_fn,
        )
        if not dry_run:
            new_sigs = list(staged_sigs)
            if disp.get("ok", False) and sig not in new_sigs:
                new_sigs.append(sig)
            state_doc = {
                "schema_version": cls.SCHEMA_VERSION,
                "last_sprint_id": chosen["sprint_id"],
                "last_wave_sig": sig,
                "last_dispatch_ok": bool(disp.get("ok", False)),
                "staged_signatures": new_sigs,
            }
            st_p = cls.statePath(paths)
            st_p.parent.mkdir(parents=True, exist_ok=True)
            workspace.AtomicFileWriter.write_json_atomic(st_p, state_doc)
        return {
            **report,
            "staged": bool(disp.get("ok", False)),
            "re_staged": re_staged,
            "selected_wave": chosen,
            "dispatch": disp,
            "state_rel_path": paths.lexicalRel(cls.statePath(paths)),
        }

    @classmethod
    def formatStatus(cls, report: Mapping[str, Any], max_width: int = 80) -> str:
        """Render <=80-col zero-backtick HCIP 5-file synthesis status report."""
        return HcipWaveEmitter.formatStatus(report, max_width=max_width)

    @classmethod
    def formatPreflight(cls, report: Mapping[str, Any], max_width: int = 80) -> str:
        """Render <=80-col zero-backtick wave preflight table and receipts."""
        return HcipWaveEmitter.formatPreflight(report, max_width=max_width)

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register the mqs chat hcip-waves subcommand parser."""
        p = sub.add_parser(
            "hcip-waves",
            help="Filter clean HCIP chats and chain non-truncated 5-file synthesis waves.",
        )
        mode_grp = p.add_mutually_exclusive_group()
        mode_grp.add_argument("--status", action="store_true", help="Read-only 5-file HCIP chat status.")
        mode_grp.add_argument("--preflight", action="store_true", help="Export transcripts and validate waves.")
        mode_grp.add_argument("--stage-next", action="store_true", help="Build and stage next synthesis wave.")
        p.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p.add_argument("-c", "--chat", action="append", dest="chat_ids", default=None, metavar="CHAT_ID")
        p.add_argument("--since", "--start", dest="since_ymd", default=None, metavar="YYYY-MM-DD")
        p.add_argument("--until", "--end", dest="until_ymd", default=None, metavar="YYYY-MM-DD")
        p.add_argument("--target-version", type=int, default=None, metavar="VER")
        p.add_argument("--include-sprints", action="store_true")
        p.add_argument("--include-duds", action="store_true")
        p.add_argument("--force", action="store_true")
        p.add_argument("--reset-state", action="store_true")
        p.add_argument("--send", action="store_true")
        p.add_argument("--chat-scope", default=None, metavar="SCOPE")
        p.add_argument("--bridge-url", default=digest.ForensicPacker.DEFAULT_BRIDGE_URL, metavar="URL")
        p.add_argument("--dry-run", action="store_true")
        p.add_argument("--json", action="store_true", dest="as_json")
        return p

    @classmethod
    def runCli(
        cls,
        paths: Any,
        args: argparse.Namespace,
        *,
        urlopen_fn: Optional[Callable[..., Any]] = None,
    ) -> int:
        """Execute mqs chat hcip-waves across status, preflight, and stage-next."""
        do_stage = bool(getattr(args, "stage_next", False))
        do_preflight = bool(getattr(args, "preflight", False))
        as_json = bool(getattr(args, "as_json", False))
        dry_run = bool(getattr(args, "dry_run", False))
        prog = (
            None
            if as_json
            else takeout.ProgressReporter.forStderr(
                stage="hcip-waves", enabled=True
            )
        )
        common_kw = {
            "account": getattr(args, "account", None),
            "chat_ids": getattr(args, "chat_ids", None),
            "since_ymd": getattr(args, "since_ymd", None),
            "until_ymd": getattr(args, "until_ymd", None),
            "version": getattr(args, "target_version", None),
            "include_sprints": bool(getattr(args, "include_sprints", False)),
            "include_duds": bool(getattr(args, "include_duds", False)),
            "force": bool(getattr(args, "force", False)),
            "progress": prog,
        }
        if do_stage:
            res = cls.stageNext(
                paths,
                **common_kw,
                reset_state=bool(getattr(args, "reset_state", False)),
                send=bool(getattr(args, "send", False)),
                chat_scope=getattr(args, "chat_scope", None),
                bridge_url=str(getattr(args, "bridge_url", digest.ForensicPacker.DEFAULT_BRIDGE_URL)),
                dry_run=dry_run,
                urlopen_fn=urlopen_fn,
            )
            if as_json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
                return 0
            print(cls.formatPreflight(res))
            sel = res.get("selected_wave")
            if sel is None:
                print("  [STAGE-NEXT] All classified HCIP chats are 5-file complete.")
            else:
                disp = res.get("dispatch") or {}
                if disp.get("ok", False):
                    print(f"  [STAGE-NEXT] Queued {sel['sprint_id']} -> {sel['sprint_file_rel']}")
                else:
                    msg = disp.get("warning") or disp.get("error") or "bridge unreachable"
                    print(f"  [WARN] {msg} (manifest ready: {sel['sprint_file_rel']})")
            return 0
        if do_preflight:
            res = cls.buildWaves(paths, **common_kw, materialize=True, dry_run=dry_run)
            print(json.dumps(res, indent=2, ensure_ascii=False) if as_json else cls.formatPreflight(res))
            return 0
        res = cls.buildWaves(paths, **common_kw, materialize=False, dry_run=True)
        print(json.dumps(res, indent=2, ensure_ascii=False) if as_json else cls.formatStatus(res))
        return 0
