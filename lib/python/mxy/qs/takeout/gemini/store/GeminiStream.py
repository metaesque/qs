"""Concrete mxy.qs.Stream implementation for Takeout Gemini Apps activity."""

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set

from .IntermediaryStore import IntermediaryStore
from .MirrorMerger import MirrorMerger
from mxy import qs  # Stream
from mxy.core import archive  # CasArchiveStore
from mxy.qs import takeout  # Attachment, HtmlReader, ProgressReporter
from mxy.qs.takeout import tier1  # SnapshotManifestStore


class GeminiStream(qs.Stream):
    """Orchestrates Tier-1 CAS archival and Tier-2 chat/day merging."""

    STREAM_NAME = qs.Paths.STREAM_GEMINI
    CORE_ACTIVITY_FILENAMES = frozenset(
        {
            takeout.HtmlReader.JSON_FILENAME,
            takeout.HtmlReader.HTML_FILENAME,
            takeout.HtmlReader.MANIFEST_FILENAME,
            ".DS_Store",
        }
    )
    TRANSIENT_TMP_PREFIXES = (
        ".cas_link_tmp_",
        ".manifest_tmp_",
        ".gw_tmp_",
        ".cells_tmp_",
    )

    def __init__(
        self,
        paths: Optional[Any] = None,
        account: str = "",
        cas_store: Optional[Any] = None,
        default_privacy_tier: str = "private",
    ) -> None:
        """Initialize GeminiStream with Paths and shared CasArchiveStore."""
        super().__init__(
            paths=paths,
            account=account,
            default_privacy_tier=default_privacy_tier,
        )
        self.cas_store: Any = (
            cas_store
            if cas_store is not None
            else archive.CasArchiveStore(
                archive_root=self.paths.cas_archive_root(),
                link_gateway=self.paths.archive_gateway_path(),
                projects_root=self.paths.projects_root,
            )
        )

    @classmethod
    def listSnapshotFiles(cls, activity_dir: Path) -> List[str]:
        """List non-core files and symlinks inside a Takeout activity dir."""
        act_path = Path(activity_dir)
        if not act_path.is_dir():
            return []
        found: List[str] = []
        for entry in sorted(act_path.iterdir(), key=lambda p: p.name):
            name = entry.name
            if name in cls.CORE_ACTIVITY_FILENAMES:
                continue
            if name.startswith(cls.TRANSIENT_TMP_PREFIXES):
                continue
            if entry.is_symlink() or entry.is_file():
                found.append(name)
        return found

    @staticmethod
    def _recordCasStatus(cas_stats: Dict[str, Any], status: str) -> None:
        """Increment CAS blob creation, deduplication, or link counters."""
        if status in ("archived", "would_archive"):
            cas_stats["blobs_created"] += 1
        elif status in ("deduplicated", "would_dedup"):
            cas_stats["blobs_deduplicated"] += 1
        elif status == "already_linked":
            cas_stats["already_linked"] += 1

    @classmethod
    def _archiveLinkedAtts(
        cls,
        act_path: Path,
        chats: Sequence[Any],
        account: str,
        snapshot_id: str,
        cas_store: Any,
        dry_run: bool,
        cas_cache: Dict[str, Dict[str, Any]],
        cas_stats: Dict[str, Any],
    ) -> None:
        """Archive linked prompt/response attachments into CasArchiveStore."""
        for chat in chats:
            for turn in chat.turns:
                for att in turn.all_attachments():
                    if not att.resolved_filename:
                        if att.href:
                            cas_stats["unresolved_attachment_refs"].append(att.href)
                        continue
                    fname = att.resolved_filename
                    if fname not in cas_cache:
                        res = cas_store.archive_and_link_file(
                            act_path / fname,
                            preferred_name=att.display_name or att.logical_name,
                            source_kind="google_takeout_gemini",
                            account=account,
                            snapshot_id=snapshot_id,
                            logical_name=att.logical_name,
                            turn_token=att.turn_token,
                            extra={
                                "chat_id": chat.chat_id,
                                "turn_id": turn.turn_id,
                                "role": att.role,
                            },
                            dry_run=dry_run,
                        )
                        cas_cache[fname] = res
                        cas_stats["linked_files_processed"] += 1
                        cls._recordCasStatus(cas_stats, res["status"])
                    att.apply_cas_result(cas_cache[fname])

    @classmethod
    def archiveAttachments(
        cls,
        act_path: Path,
        chats: Sequence[Any],
        all_disk_filenames: Sequence[str],
        account: str,
        snapshot_id: str,
        cas_store: Optional[Any],
        archive_files: bool,
        archive_unlinked_tokens: bool = True,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Archive linked and unlinked -16hex Takeout files into CAS."""
        enabled = bool(archive_files and cas_store is not None)
        cas_stats: Dict[str, Any] = {
            "enabled": enabled,
            "dry_run": bool(dry_run),
            "linked_files_processed": 0,
            "unlinked_takeout_files_processed": 0,
            "blobs_created": 0,
            "blobs_deduplicated": 0,
            "already_linked": 0,
            "unresolved_attachment_refs": [],
            "skipped_non_takeout_files": [],
        }
        att_cls = takeout.Attachment
        if not enabled:
            for chat in chats:
                for turn in chat.turns:
                    for att in turn.all_attachments():
                        if not att.resolved_filename and att.href:
                            cas_stats["unresolved_attachment_refs"].append(att.href)
            for fname in all_disk_filenames:
                if not att_cls.is_takeout_artifact_filename(fname):
                    cas_stats["skipped_non_takeout_files"].append(fname)
            return cas_stats

        cas_cache: Dict[str, Dict[str, Any]] = {}
        cls._archiveLinkedAtts(
            Path(act_path), chats, account, snapshot_id, cas_store, dry_run, cas_cache, cas_stats
        )
        for fname in all_disk_filenames:
            if fname in cas_cache:
                continue
            if not att_cls.is_takeout_artifact_filename(fname):
                cas_stats["skipped_non_takeout_files"].append(fname)
            elif archive_unlinked_tokens:
                parsed_tok = att_cls.parse_takeout_filename(fname)
                res = cas_store.archive_and_link_file(
                    Path(act_path) / fname,
                    preferred_name=parsed_tok["logical_name"],
                    source_kind="google_takeout_gemini",
                    account=account,
                    snapshot_id=snapshot_id,
                    logical_name=parsed_tok["logical_name"],
                    turn_token=parsed_tok["turn_token"],
                    extra={"role": "unlinked_takeout_artifact"},
                    dry_run=dry_run,
                )
                cas_cache[fname] = res
                cas_stats["unlinked_takeout_files_processed"] += 1
                cls._recordCasStatus(cas_stats, res["status"])
        return cas_stats

    def intermediaryStore(
        self, account: Optional[str] = None
    ) -> IntermediaryStore:
        """Return IntermediaryStore bound to the effective account."""
        eff_account = self.resolve_account(account)
        return IntermediaryStore(self.paths, eff_account)

    def resolveSnapshots(
        self,
        account: Optional[str] = None,
        snapshot_ids: Optional[Sequence[str]] = None,
    ) -> List[str]:
        """Resolve explicit snapshot_ids or discover snapshots on disk."""
        eff_account = self.resolve_account(account)
        if snapshot_ids is not None and len(snapshot_ids) > 0:
            resolved: List[str] = []
            for raw_snap in snapshot_ids:
                snap = str(raw_snap or "").strip()
                if not snap:
                    continue
                act_dir = self.paths.geminiDir(eff_account, snap)
                if not act_dir.is_dir():
                    raise FileNotFoundError(
                        f"Gemini Apps Takeout directory not found for {snap!r}: {act_dir}"
                    )
                if snap not in resolved:
                    resolved.append(snap)
            return resolved
        return [
            cand
            for cand in self.paths.discover_snapshots(eff_account)
            if self.paths.geminiDir(eff_account, cand).is_dir()
        ]

    def _loadPriorManifests(
        self,
        eff_account: str,
        snap_id: str,
        ingested_snaps: Set[str],
    ) -> List[Dict[str, Any]]:
        """Load persisted manifests for already-ingested snapshots prior to snap_id."""
        manifests: List[Dict[str, Any]] = []
        for prev_snap in sorted(ingested_snaps):
            if prev_snap == snap_id or prev_snap > snap_id:
                continue
            m_path = (
                self.paths.geminiDir(eff_account, prev_snap)
                / tier1.SnapshotManifestStore.MANIFEST_FILENAME
            )
            if m_path.is_file():
                manifests.append(tier1.SnapshotManifestStore.readManifest(m_path))
        return manifests

    def _compactIfNeeded(
        self,
        act_dir: Path,
        eff_account: str,
        snap_id: str,
        eff_compact: bool,
        eff_remove: bool,
        dry_run: bool,
    ) -> Optional[Dict[str, Any]]:
        """Compact raw MyActivity file into Tier-1 pack shards before delta read."""
        if not eff_compact or dry_run:
            return None
        reader = takeout.HtmlReader
        json_f = act_dir / reader.JSON_FILENAME
        html_f = act_dir / reader.HTML_FILENAME
        src_act = json_f if json_f.is_file() else (html_f if html_f.is_file() else None)
        if src_act is None:
            return None
        return reader.compactToCas(
            src_act,
            stream_cas_dir=self.stream_cas_dir(),
            account=eff_account,
            snapshot_id=snap_id,
            remove_original=eff_remove,
        )

    def getRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Execute Tier-1 CAS attachment deduplication and cell compaction."""
        from .ActivityParser import ActivityParser

        eff_account = self.resolve_account(kwargs.get("account"))
        target_snaps = self.resolveSnapshots(eff_account, kwargs.get("snapshot_ids"))
        archive_files = bool(kwargs.get("archive_files", True))
        compact_flag = bool(
            kwargs.get("compact_activity", kwargs.get("compact_html", False))
        )
        raw_rem = kwargs.get(
            "remove_original_activity", kwargs.get("remove_original_html", None)
        )
        remove_orig = compact_flag if raw_rem is None else (bool(raw_rem) and compact_flag)
        dry_run = bool(kwargs.get("dry_run", False))
        rep = takeout.ProgressReporter.coerce(kwargs.get("progress"))

        per_snapshot: List[Dict[str, Any]] = []
        blobs_created = blobs_deduped = 0
        for snap_id in target_snaps:
            act_dir = self.paths.geminiDir(eff_account, snap_id)
            if rep is not None:
                rep.reset(stage=f"archive:{snap_id}")
            with takeout.ProgressReporter.scoped(rep):
                parsed = ActivityParser.parseSnapshotDir(
                    act_dir,
                    account=eff_account,
                    snapshot_id=snap_id,
                    cas_store=self.cas_store,
                    archive_files=archive_files,
                    compact_html=compact_flag,
                    remove_original_html=remove_orig,
                    stream_cas_dir=self.stream_cas_dir(),
                    dry_run=dry_run,
                )
            st = parsed["stats"]
            blobs_created += int(st["cas"]["blobs_created"])
            blobs_deduped += int(st["cas"]["blobs_deduplicated"])
            per_snapshot.append({"snapshot_id": snap_id, "stats": st})
        return {
            "account": eff_account,
            "dry_run": dry_run,
            "snapshots_processed": [it["snapshot_id"] for it in per_snapshot],
            "blobs_created": blobs_created,
            "blobs_deduplicated": blobs_deduped,
            "per_snapshot": per_snapshot,
        }

    def splitRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Parse Tier-1 snapshots into Tier-2 chats, days, events, and index."""
        raw_rem = kwargs.get(
            "remove_original_activity", kwargs.get("remove_original_html", None)
        )
        return self.ingest(
            account=kwargs.get("account"),
            snapshot_ids=kwargs.get("snapshot_ids"),
            archive_files=bool(kwargs.get("archive_files", False)),
            compact_html=bool(
                kwargs.get("compact_activity", kwargs.get("compact_html", False))
            ),
            remove_original_html=raw_rem,
            from_scratch=bool(kwargs.get("from_scratch", False)),
            skip_ingested=bool(kwargs.get("skip_ingested", False)),
            dry_run=bool(kwargs.get("dry_run", False)),
            progress=kwargs.get("progress"),
        )

    def _ingestSingle(
        self,
        eff_account: str,
        snap_id: str,
        istore: IntermediaryStore,
        archive_files: bool,
        eff_compact: bool,
        eff_remove: bool,
        dry_run: bool,
        rep: Optional[Any],
        prior_manifests: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Compact, compute incremental delta, parse, merge mirror, and upsert."""
        from .ActivityParser import ActivityParser

        act_dir = self.paths.geminiDir(eff_account, snap_id)
        if rep is not None:
            rep.reset(stage=f"ingest:{snap_id}")
        with takeout.ProgressReporter.scoped(rep):
            compaction = self._compactIfNeeded(
                act_dir, eff_account, snap_id, eff_compact, eff_remove, dry_run
            )
            delta_shas: Optional[Set[str]] = None
            m_path = act_dir / tier1.SnapshotManifestStore.MANIFEST_FILENAME
            if prior_manifests and m_path.is_file():
                curr_m = tier1.SnapshotManifestStore.readManifest(m_path)
                delta = tier1.SnapshotManifestStore.computeDelta(
                    curr_m, prior_manifests
                )
                delta_shas = set(delta["novel_shas"])
            parsed = ActivityParser.parseSnapshotDir(
                act_dir,
                account=eff_account,
                snapshot_id=snap_id,
                cas_store=self.cas_store,
                archive_files=archive_files,
                compact_html=False,
                remove_original_html=False,
                stream_cas_dir=self.stream_cas_dir(),
                dry_run=dry_run,
                delta_shas=delta_shas,
            )
        if compaction is not None:
            parsed["stats"]["html_compaction"] = compaction
        if parsed.get("chats"):
            merged_chats, m_stats = MirrorMerger.mergeBatch(
                self.paths, eff_account, parsed["chats"], dry_run=dry_run
            )
            parsed["chats"] = merged_chats
            parsed["stats"]["mirror_merge"] = m_stats
        upsert_res: Optional[Dict[str, Any]] = None
        if not dry_run:
            upsert_res = istore.upsertSnapshot(parsed, reset=False)
            if rep is not None:
                rep.emitMessage(
                    f"merge:{snap_id}",
                    f"chats +{upsert_res['chats_created']} "
                    f"(upd={upsert_res['chats_updated']}) "
                    f"turns +{upsert_res['turns_added']}",
                )
        return {
            "snapshot_id": snap_id,
            "parse_stats": parsed["stats"],
            "store_upsert": upsert_res,
        }

    def ingest(
        self,
        account: Optional[str] = None,
        snapshot_ids: Optional[Sequence[str]] = None,
        archive_files: bool = True,
        compact_html: bool = False,
        remove_original_html: Optional[bool] = None,
        from_scratch: bool = False,
        skip_ingested: bool = False,
        dry_run: bool = False,
        compact_activity: Optional[bool] = None,
        remove_original_activity: Optional[bool] = None,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Single-pass Tier-1 pack-shard compaction, delta parse, and merge."""
        eff_account = self.resolve_account(account)
        eff_compact = (
            bool(compact_activity)
            if compact_activity is not None
            else bool(compact_html)
        )
        raw_rem = (
            remove_original_activity
            if remove_original_activity is not None
            else remove_original_html
        )
        eff_remove = eff_compact if raw_rem is None else (bool(raw_rem) and eff_compact)
        rep = takeout.ProgressReporter.coerce(progress)
        istore = self.intermediaryStore(eff_account)
        target_snaps = self.resolveSnapshots(eff_account, snapshot_ids)
        if from_scratch and not dry_run:
            istore.clearStore()

        idx = istore.loadIndex() if not from_scratch else None
        ingested_snaps: Set[str] = (
            set(idx.get("ingested_snapshots") or ()) if idx is not None else set()
        )
        already = set(ingested_snaps) if (skip_ingested and not from_scratch) else set()

        processed: List[str] = []
        skipped: List[str] = []
        per_snapshot: List[Dict[str, Any]] = []
        c_new = c_upd = t_add = e_add = b_new = b_ded = d_skip = muts = 0
        for snap_id in target_snaps:
            if snap_id in already:
                skipped.append(snap_id)
                continue
            prior_ms = (
                []
                if from_scratch
                else self._loadPriorManifests(eff_account, snap_id, ingested_snaps)
            )
            item = self._ingestSingle(
                eff_account, snap_id, istore, archive_files, eff_compact, eff_remove, dry_run, rep, prior_ms
            )
            p_stats = item["parse_stats"]
            b_new += int(p_stats["cas"]["blobs_created"])
            b_ded += int(p_stats["cas"]["blobs_deduplicated"])
            d_skip += int(p_stats.get("skipped_unchanged_cells") or 0)
            comp = p_stats.get("html_compaction") or {}
            muts += int(comp.get("mutations_detected") or 0)
            up = item["store_upsert"]
            if up is not None:
                c_new += int(up["chats_created"])
                c_upd += int(up["chats_updated"])
                t_add += int(up["turns_added"])
                e_add += int(up["events_added"])
                ingested_snaps.add(snap_id)
            processed.append(snap_id)
            per_snapshot.append(item)

        final_index = istore.loadIndex() if not dry_run else None
        return {
            "account": eff_account,
            "dry_run": dry_run,
            "from_scratch": from_scratch,
            "snapshots_processed": processed,
            "snapshots_skipped": skipped,
            "chats_created": c_new,
            "chats_updated": c_upd,
            "turns_added": t_add,
            "events_added": e_add,
            "blobs_created": b_new,
            "blobs_deduplicated": b_ded,
            "delta_cells_skipped": d_skip,
            "mutations_detected": muts,
            "totals": final_index["totals"] if final_index else None,
            "per_snapshot": per_snapshot,
        }

    def cleanRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Audit Tier-2 readiness for Phase-3 VictoriaLogs/pgvector export."""
        eff_account = self.resolve_account(kwargs.get("account"))
        istore = self.intermediaryStore(eff_account)
        idx = istore.loadIndex()
        totals = idx["totals"] if idx else {"chat_count": 0, "turn_count": 0}
        return {
            "status": "deferred_phase_3",
            "stream": self.stream_name(),
            "account": eff_account,
            "privacy_tier": self.default_privacy_tier,
            "ready_chats": int(totals.get("chat_count") or 0),
            "ready_turns": int(totals.get("turn_count") or 0),
        }

    # Legacy snake_case 1-line compatibility aliases.
    get_intermediary_store = intermediaryStore
    intermediary_store = intermediaryStore
    resolve_snapshots = resolveSnapshots
    get_raw_data = getRaw
    get_raw = getRaw
    split_raw_data = splitRaw
    split_raw = splitRaw
    clean_raw_data = cleanRaw
    clean_raw = cleanRaw
    list_snapshot_files = listSnapshotFiles
    _list_candidate_snapshot_files = listSnapshotFiles
    archive_attachments = archiveAttachments
    _archive_snapshot_attachments = archiveAttachments
    _ingest_single_snapshot = _ingestSingle
    _record_cas_status = _recordCasStatus
