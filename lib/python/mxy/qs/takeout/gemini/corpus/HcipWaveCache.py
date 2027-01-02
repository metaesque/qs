"""Gitignored classification and 5-file readiness cache for hcip-waves."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, TextIO, Tuple

from .EpochArchiver import EpochArchiver
from .LegacyMigrator import LegacyMigrator
from .StrategyChatExporter import StrategyChatExporter
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import privacy, takeout  # ProgressReporter, SensitivityClassifier
from mxy.qs.takeout.gemini import catalog, digest, store  # ArchetypeClassifier, BucketClassifier, ChatCatalog, DigestBundler, HeaderCache, IntermediaryStore, TitleAuditor

_RAW_TAINT_RE = re.compile(
    r"(?:^|\n)\s*(?:\[x\]|/x)(?=\s|$|:)", re.IGNORECASE
)


class HcipWaveCache:
    """Caches HCIP chat verdicts and 5-file readiness for sub-second status."""

    SCHEMA_VERSION = 1
    CACHE_FILENAME = "hcip_chat_waves_cache.json"

    @classmethod
    def cachePath(cls, paths: Any) -> Path:
        """Return gitignored qs/data/bundles/hcip_chat_waves_cache.json path."""
        return paths.bundlesDir() / cls.CACHE_FILENAME

    @staticmethod
    def _statPair(path: Path) -> Optional[List[int]]:
        """Return [size, mtime_ns] for an existing file or None."""
        try:
            st = path.stat()
        except OSError:
            return None
        return [int(st.st_size), int(st.st_mtime_ns)]

    @classmethod
    def envFingerprint(cls, paths: Any) -> Dict[str, Any]:
        """Compute schema, classifier, privacy config, and ledger signatures."""
        priv_sig = cls._statPair(paths.privacyConfigPath())
        ledger_cands = (
            paths.bundlesDir() / "sprint_episodes.jsonl",
            paths.projects_root / "tasks" / "data" / "sprints_ledger.json",
            paths.projects_root / "tasks" / "data" / "sprint_history.jsonl",
        )
        ledger_sig = {
            paths.lexicalRel(p): sig
            for p in ledger_cands
            if (sig := cls._statPair(p)) is not None
        }
        return {
            "schema_version": cls.SCHEMA_VERSION,
            "classifier_version": int(
                getattr(catalog.BucketClassifier, "CLASSIFIER_VERSION", 1)
            ),
            "privacy_sig": priv_sig,
            "ledger_sig": ledger_sig,
        }

    @classmethod
    def loadCache(cls, paths: Any) -> Dict[str, Any]:
        """Load persisted cache if envFingerprint matches, else empty structure."""
        env = cls.envFingerprint(paths)
        empty: Dict[str, Any] = {**env, "entries": {}}
        cp = cls.cachePath(paths)
        if not cp.is_file():
            return empty
        try:
            raw = json.loads(cp.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return empty
        if not isinstance(raw, Mapping):
            return empty
        for key in ("schema_version", "classifier_version", "privacy_sig", "ledger_sig"):
            if raw.get(key) != env.get(key):
                return empty
        entries = raw.get("entries")
        if not isinstance(entries, Mapping):
            return empty
        return {**env, "entries": dict(entries)}

    @classmethod
    def saveCache(cls, paths: Any, doc: Mapping[str, Any]) -> Path:
        """Persist cache dictionary atomically to gitignored bundles directory."""
        cp = cls.cachePath(paths)
        cp.parent.mkdir(parents=True, exist_ok=True)
        workspace.AtomicFileWriter.write_json_atomic(cp, dict(doc))
        return cp

    @classmethod
    def chatSourceKey(cls, paths: Any, hdr: Mapping[str, Any]) -> Dict[str, Any]:
        """Build lightweight (chat_id, turn_count, src_mtime_ns, updated_at) key."""
        cid = str(hdr.get("chat_id") or "").strip().lower()
        acct = str(hdr.get("account") or "").strip()
        mtimes: List[int] = []
        if acct and cid:
            istore = store.IntermediaryStore(paths, acct)
            for cand in (
                istore.chatPath(cid),
                paths.chatMirrorsDir(acct) / cid / "chat.json",
            ):
                pair = cls._statPair(cand)
                if pair is not None:
                    mtimes.append(pair[1])
        hdr_mt = hdr.get("source_mtime_ns") or hdr.get("mtime_ns") or 0
        try:
            mtimes.append(int(hdr_mt))
        except (TypeError, ValueError):
            pass
        updated = str(
            hdr.get("updated_at")
            or hdr.get("last_timestamp_utc")
            or hdr.get("last_date_ymd")
            or hdr.get("first_date_ymd")
            or ""
        )
        return {
            "chat_id": cid,
            "account": acct,
            "turn_count": int(hdr.get("turn_count") or 0),
            "src_mtime_ns": max(mtimes) if mtimes else 0,
            "updated_at": updated,
        }

    @classmethod
    def filesSignature(cls, ana_dir: Path, dest_dir: Path) -> Dict[str, Optional[List[int]]]:
        """Collect lightweight stat() signatures for the 5 files in both roots."""
        sig: Dict[str, Optional[List[int]]] = {}
        for fn in StrategyChatExporter.FIVE_FILES:
            sig[f"ana:{fn}"] = cls._statPair(ana_dir / fn)
            sig[f"dst:{fn}"] = cls._statPair(dest_dir / fn)
        return sig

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
    def inspectFiles(
        cls, ana_dir: Path, dest_dir: Path, ver_int: int
    ) -> Dict[str, Any]:
        """Inspect 5-file readiness on disk and bundle its stat() signature."""
        roots = (dest_dir, ana_dir)
        has_tr = any(
            (r / "transcript.md").is_file() and (r / "transcript.md").stat().st_size > 0
            for r in roots
        )
        has_cv = any(
            (r / "conversation.md").is_file() and (r / "conversation.md").stat().st_size > 0
            for r in roots
        )
        has_la = any(LegacyMigrator.hasRecordsLayerA(r) for r in roots)
        has_b1 = cls._hasLayerBSummary(roots)
        has_det = any(EpochArchiver.hasTargetDetails(r, ver_int) for r in roots)
        present = {
            "transcript.md": has_tr,
            "analysis.md": has_la,
            "summary.md": has_b1,
            "details.md": has_det,
            "conversation.md": has_cv,
        }
        missing = [fn for fn in StrategyChatExporter.FIVE_FILES if not present[fn]]
        return {
            "target_version": int(ver_int),
            "files_sig": cls.filesSignature(ana_dir, dest_dir),
            "present": present,
            "missing_files": missing,
            "five_file_complete": len(missing) == 0,
            "has_layer_a": has_la,
            "has_layer_b_summary": has_b1,
            "has_target_details": has_det,
        }

    @classmethod
    def _taintReasons(cls, chat: Any, bv: Mapping[str, Any]) -> List[str]:
        """Detect sensitivity floor or raw [X] and /x taint markers."""
        reasons: List[str] = []
        clf_cls = privacy.SensitivityClassifier
        if (
            bv.get("is_sensitive")
            or bv.get("bucket") == catalog.BucketClassifier.BUCKET_SENSITIVE
            or bv.get("primary_bucket") == catalog.BucketClassifier.BUCKET_SENSITIVE
            or not clf_cls.isAllowed(
                str(bv.get("privacy_tier") or clf_cls.TIER_PERSONAL),
                clf_cls.TIER_CONFIDENTIAL,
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
        return list(dict.fromkeys(reasons))

    @classmethod
    def classifyChat(
        cls, chat: Any, paths: Any, ledgers: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Run single-pass taint, archetype, stub, and bucket classification."""
        turns = list(getattr(chat, "turns", None) or ())
        if not turns:
            return {
                "has_turns": False, "tainted": False, "taint_reasons": [],
                "archetype": "dud", "is_sprint": False, "is_sprint_stub": False,
                "bucket": "personal", "primary_bucket": "personal",
                "is_other_code_project": False, "hcip_reasons": [],
            }
        bv = catalog.BucketClassifier.classifyChat(chat, paths=paths)
        t_reasons = cls._taintReasons(chat, bv)
        arch = str(catalog.ArchetypeClassifier.classifyChat(chat)["archetype"])
        is_sprint = bool(StrategyChatExporter._isSprintChat(chat, arch, ledgers))
        is_stub = bool(bv.get("is_sprint_stub", False))
        return {
            "has_turns": True,
            "tainted": len(t_reasons) > 0,
            "taint_reasons": t_reasons,
            "archetype": arch,
            "is_sprint": is_sprint,
            "is_sprint_stub": is_stub,
            "bucket": str(bv.get("bucket") or "personal"),
            "primary_bucket": str(bv.get("primary_bucket") or "personal"),
            "is_other_code_project": bool(bv.get("is_other_code_project", False)),
            "hcip_reasons": list(bv.get("hcip_reasons") or ()),
        }

    @staticmethod
    def _emitProgress(
        rep: Any,
        done: int,
        total: int,
        detail: str,
        *,
        final: bool = False,
        err_stream: Optional[TextIO] = None,
    ) -> None:
        """Emit live progress to ProgressReporter, callable, or stderr stream."""
        if rep is None:
            return
        if callable(rep):
            rep({"stage": "hcip-waves", "completed": done, "total": total, "message": detail, "done": final})
            return
        if hasattr(rep, "write"):
            rep.write(f"[hcip-waves] {done}/{total} {detail}\n")
            rep.flush()
            return
        enabled = getattr(rep, "enabled", True)
        if not enabled:
            return
        for name in ("finish", "done") if final else ("update", "emit", "advance"):
            fn = getattr(rep, name, None)
            if callable(fn):
                try:
                    fn(completed=done, total=total, detail=detail)
                    return
                except TypeError:
                    try:
                        fn(done, total, detail)
                        return
                    except TypeError:
                        pass
        stream = err_stream or getattr(rep, "stream", None) or getattr(rep, "_stream", None) or sys.stderr
        stream.write(f"[hcip-waves] {done}/{total} {detail}\n")
        stream.flush()

    @staticmethod
    def _dedupHeaders(
        headers: Sequence[Mapping[str, Any]],
        chat_ids: Optional[Sequence[str]],
        dedup: bool,
    ) -> List[Dict[str, Any]]:
        """Filter optional chat_ids and deduplicate cross-account headers."""
        wanted = {str(c).strip().lower() for c in (chat_ids or ()) if str(c).strip()}
        picked: Dict[str, Dict[str, Any]] = {}
        ordered: List[Dict[str, Any]] = []
        for hdr in headers:
            cid = str(hdr.get("chat_id") or "").strip().lower()
            if not cid or (wanted and cid not in wanted):
                continue
            item = dict(hdr)
            if not dedup:
                ordered.append(item)
                continue
            prev = picked.get(cid)
            rank = (int(item.get("turn_count") or 0), str(item.get("last_date_ymd") or ""))
            prev_rank = (
                (int(prev.get("turn_count") or 0), str(prev.get("last_date_ymd") or ""))
                if prev is not None
                else (-1, "")
            )
            if prev is None or rank >= prev_rank:
                picked[cid] = item
        return list(picked.values()) if dedup else ordered

    @classmethod
    def _entryMatchesSource(cls, entry: Mapping[str, Any], src: Mapping[str, Any]) -> bool:
        """Return True when cached entry matches chat_id, turns, mtime, updated_at."""
        return (
            str(entry.get("chat_id") or "") == src["chat_id"]
            and int(entry.get("turn_count", -1)) == int(src["turn_count"])
            and int(entry.get("src_mtime_ns", -1)) == int(src["src_mtime_ns"])
            and str(entry.get("updated_at") or "") == str(src["updated_at"])
        )

    @classmethod
    def _refreshReadiness(
        cls, entry: Dict[str, Any], paths: Any, out_root: Path, ver_int: int
    ) -> Tuple[Dict[str, Any], bool]:
        """Return cached or freshly inspected 5-file readiness for an entry."""
        cid = str(entry["chat_id"])
        ana_dir = paths.chatAnalysisDir(cid).resolve()
        dest_dir = (out_root / str(entry["folder_slug"])).resolve()
        cur_sig = cls.filesSignature(ana_dir, dest_dir)
        cached = entry.get("readiness")
        if (
            isinstance(cached, Mapping)
            and int(cached.get("target_version") or -1) == int(ver_int)
            and cached.get("files_sig") == cur_sig
        ):
            return dict(cached), False
        fresh = cls.inspectFiles(ana_dir, dest_dir, ver_int)
        entry["readiness"] = fresh
        return fresh, True

    @classmethod
    def _hydrateMissed(
        cls,
        paths: Any,
        account: Optional[str],
        missed_ids: Sequence[str],
        load_chats_fn: Optional[Callable[..., Sequence[Any]]],
    ) -> Dict[str, Any]:
        """Hydrate only cache-miss chats via injected loader or StrategyChatExporter."""
        if not missed_ids:
            return {}
        if load_chats_fn is not None:
            loaded = load_chats_fn(paths, account, list(missed_ids))
        else:
            loaded, _ = StrategyChatExporter._loadTargetChats(
                paths, account, list(missed_ids), None
            )
        return {str(c.chat_id).strip().lower(): c for c in loaded}

    @classmethod
    def _buildEntry(
        cls,
        chat: Any,
        src: Mapping[str, Any],
        paths: Any,
        out_root: Path,
        ledgers: Mapping[str, Any],
        ver_int: int,
    ) -> Dict[str, Any]:
        """Construct a fresh cache entry from a hydrated Chat."""
        cid = str(chat.chat_id).strip().lower()
        c_start, c_end = chat.dateSpanYmd()
        slug = StrategyChatExporter.buildFolderSlug(chat)
        ana_dir = paths.chatAnalysisDir(cid).resolve()
        dest_dir = (out_root / slug).resolve()
        verdict = cls.classifyChat(chat, paths, ledgers)
        readiness = cls.inspectFiles(ana_dir, dest_dir, ver_int)
        date_ymd = (
            c_end if (c_end and c_end != "0000-00-00") else (c_start or "0000-00-00")
        )
        return {
            **src,
            "title": str(chat.title() or "").replace("\x60", "'"),
            "date_start": str(c_start or ""),
            "date_end": str(c_end or ""),
            "date_ymd": str(date_ymd),
            "folder_slug": slug,
            "verdict": verdict,
            "readiness": readiness,
        }

    @classmethod
    def _applyFilters(
        cls,
        entry: Mapping[str, Any],
        *,
        norm_since: Optional[str],
        norm_until: Optional[str],
        include_sprints: bool,
        include_duds: bool,
    ) -> Tuple[bool, str]:
        """Evaluate date bounds, taint, archetype, stub, and HCIP bucket rules."""
        c_start = str(entry.get("date_start") or "")
        c_end = str(entry.get("date_end") or "")
        if (
            norm_since and c_end and c_end != "0000-00-00" and c_end < norm_since
        ) or (
            norm_until and c_start and c_start != "0000-00-00" and c_start > norm_until
        ):
            return False, "date_filtered"
        v = entry.get("verdict") or {}
        if not v.get("has_turns"):
            return False, "empty_chat"
        if v.get("tainted"):
            return False, "excluded_sensitive"
        arch = str(v.get("archetype") or "")
        if arch == catalog.ArchetypeClassifier.ARCHETYPE_WORKER:
            return False, "excluded_worker"
        if bool(v.get("is_sprint_stub")) and not include_sprints:
            return False, "excluded_sprint_stub"
        if bool(v.get("is_sprint")) and not include_sprints:
            return False, "excluded_sprint"
        readiness = entry.get("readiness") or {}
        if arch == catalog.ArchetypeClassifier.ARCHETYPE_DUD and not include_duds:
            if not bool(readiness.get("has_layer_a")):
                return False, "excluded_dud"
        if (
            v.get("primary_bucket") != catalog.BucketClassifier.BUCKET_HCIP
            or v.get("bucket") != catalog.BucketClassifier.BUCKET_HCIP
            or bool(v.get("is_other_code_project"))
        ):
            return False, "non_hcip"
        reasons = list(v.get("hcip_reasons") or ("hcip_bucket",))
        return True, str(reasons[0])

    @classmethod
    def _populateMissed(
        cls,
        paths: Any,
        account: Optional[str],
        src_keys: Sequence[Mapping[str, Any]],
        missed_ids: Sequence[str],
        entries: Dict[str, Dict[str, Any]],
        out_root: Path,
        version: int,
        rep: Any,
        load_chats_fn: Optional[Callable[..., Sequence[Any]]],
        err_stream: Optional[TextIO],
    ) -> bool:
        """Hydrate uncached chats, update entries, and stream progress."""
        if not missed_ids:
            return False
        total = len(src_keys)
        cache_misses = len(missed_ids)
        cache_hits = total - cache_misses
        cls._emitProgress(
            rep,
            0,
            total,
            f"scanning {cache_misses} uncached chat(s) (hits={cache_hits})",
            err_stream=err_stream,
        )
        ledgers = catalog.TitleAuditor.loadSprintLedgers(paths)
        hydrated = cls._hydrateMissed(paths, account, missed_ids, load_chats_fn)
        dirty = False
        done_m = 0
        for src in src_keys:
            cid = src["chat_id"]
            if cid not in hydrated:
                continue
            entries[cid] = cls._buildEntry(
                hydrated[cid], src, paths, out_root, ledgers, version
            )
            dirty = True
            done_m += 1
            cls._emitProgress(
                rep,
                cache_hits + done_m,
                total,
                f"classified {cid} ({done_m}/{cache_misses} misses)",
                err_stream=err_stream,
            )
        return dirty

    @classmethod
    def _collectSelected(
        cls,
        paths: Any,
        src_keys: Sequence[Mapping[str, Any]],
        entries: Dict[str, Dict[str, Any]],
        out_root: Path,
        version: int,
        *,
        since_ymd: Optional[str],
        until_ymd: Optional[str],
        include_sprints: bool,
        include_duds: bool,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, int], List[str], bool]:
        """Refresh 5-file readiness and filter entries into HCIP results."""
        norm_since = digest.DigestBundler.normYmdBound(since_ymd)
        norm_until = digest.DigestBundler.normYmdBound(until_ymd)
        selected: List[Dict[str, Any]] = []
        skipped: Dict[str, int] = {}
        excluded_sensitive_ids: List[str] = []
        dirty = False

        for src in src_keys:
            cid = src["chat_id"]
            entry = entries.get(cid)
            if not isinstance(entry, dict):
                continue
            readiness, ref_dirty = cls._refreshReadiness(
                entry, paths, out_root, version
            )
            if ref_dirty:
                dirty = True
            ok, reason = cls._applyFilters(
                entry,
                norm_since=norm_since,
                norm_until=norm_until,
                include_sprints=include_sprints,
                include_duds=include_duds,
            )
            if not ok:
                skipped[reason] = skipped.get(reason, 0) + 1
                if reason == "excluded_sensitive":
                    excluded_sensitive_ids.append(cid)
                continue
            ana_dir = paths.chatAnalysisDir(cid).resolve()
            dest_dir = (out_root / str(entry["folder_slug"])).resolve()
            selected.append(
                {
                    "chat_id": cid,
                    "account": str(entry.get("account") or ""),
                    "title": str(entry.get("title") or ""),
                    "date_ymd": str(entry.get("date_ymd") or "0000-00-00"),
                    "turn_count": int(entry.get("turn_count") or 0),
                    "folder_slug": str(entry["folder_slug"]),
                    "ana_dir": ana_dir,
                    "dest_dir": dest_dir,
                    "folder_rel": paths.lexicalRel(dest_dir),
                    "verdict": dict(entry["verdict"]),
                    "match_reason": reason,
                    "readiness": readiness,
                }
            )
        selected.sort(key=lambda r: (r["date_ymd"], r["chat_id"]), reverse=True)
        return selected, skipped, sorted(excluded_sensitive_ids), dirty

    @classmethod
    def scanCatalog(
        cls,
        paths: Any,
        *,
        account: Optional[str] = None,
        chat_ids: Optional[Sequence[str]] = None,
        since_ymd: Optional[str] = None,
        until_ymd: Optional[str] = None,
        version: int = 12,
        include_sprints: bool = False,
        include_duds: bool = False,
        progress: Any = None,
        load_chats_fn: Optional[Callable[..., Sequence[Any]]] = None,
        err_stream: Optional[TextIO] = None,
    ) -> Dict[str, Any]:
        """Scan catalog using persistent cache, hydrating only missed chats."""
        rep = (
            progress
            if callable(progress) or hasattr(progress, "write")
            else takeout.ProgressReporter.coerce(progress, use_scoped_default=False)
        )
        accounts = catalog.ChatCatalog.discoverAccounts(paths, account=account)
        raw_hdrs = catalog.HeaderCache.loadHeaders(
            paths, accounts, dedup_cross_account=False
        )
        headers = cls._dedupHeaders(raw_hdrs, chat_ids, dedup=(account is None))
        cache_doc = cls.loadCache(paths)
        entries: Dict[str, Dict[str, Any]] = dict(cache_doc.get("entries") or {})
        out_root = StrategyChatExporter.defaultOutDir(paths).resolve()
        total = len(headers)

        src_keys: List[Dict[str, Any]] = []
        missed_ids: List[str] = []
        for hdr in headers:
            src = cls.chatSourceKey(paths, hdr)
            src_keys.append(src)
            cached = entries.get(src["chat_id"])
            if not (isinstance(cached, Mapping) and cls._entryMatchesSource(cached, src)):
                missed_ids.append(src["chat_id"])

        cache_misses = len(missed_ids)
        cache_hits = total - cache_misses
        dirty = cls._populateMissed(
            paths, account, src_keys, missed_ids, entries, out_root, version,
            rep, load_chats_fn, err_stream,
        )
        selected, skipped, excluded_sens, ref_dirty = cls._collectSelected(
            paths, src_keys, entries, out_root, version,
            since_ymd=since_ymd, until_ymd=until_ymd,
            include_sprints=include_sprints, include_duds=include_duds,
        )
        if dirty or ref_dirty:
            cache_doc["entries"] = entries
            cls.saveCache(paths, cache_doc)
        if missed_ids:
            cls._emitProgress(
                rep, total, total,
                f"complete (hcip={len(selected)}, hits={cache_hits}, misses={cache_misses})",
                final=True, err_stream=err_stream,
            )
        return {
            "scanned_count": total,
            "cache_hits": cache_hits,
            "cache_misses": cache_misses,
            "cache_rel_path": paths.lexicalRel(cls.cachePath(paths)),
            "selected": selected,
            "skipped_counts": skipped,
            "excluded_sensitive_ids": excluded_sens,
        }
