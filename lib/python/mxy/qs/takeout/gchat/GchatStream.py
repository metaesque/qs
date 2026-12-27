"""Concrete mxy.qs.Stream implementation for Google Chat Takeout archives."""

from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set

from .ChatStreamer import ChatStreamer
from .ThreadStitcher import ThreadStitcher
from .ThreadStore import ThreadStore
from .Tier1Store import Tier1Store
from mxy import qs  # Stream
from mxy.core import archive  # CasArchiveStore
from mxy.qs import proto, takeout  # DayLedgerAdapter, ProgressReporter


class GchatStream(qs.Stream):
    """Orchestrates Google Chat Tier-1 adaptive compaction and Tier-2 stitching."""

    STREAM_NAME = "gchat"

    def __init__(
        self,
        paths: Optional[Any] = None,
        account: str = "",
        cas_store: Optional[Any] = None,
        default_privacy_tier: str = "private",
        month_promote_count: int = Tier1Store.DEFAULT_MONTH_PROMOTE_COUNT,
        day_promote_count: int = Tier1Store.DEFAULT_DAY_PROMOTE_COUNT,
        gap_minutes: float = ThreadStitcher.DEFAULT_GAP_MINUTES,
        day_format: str = proto.DayLedgerAdapter.FMT_PBL_GZ,
    ) -> None:
        """Bind Paths, account, CasArchiveStore, adaptive caps, and threader."""
        super().__init__(
            paths=paths,
            account=account,
            default_privacy_tier=default_privacy_tier,
        )
        self.cas_store: Any = (
            cas_store
            if cas_store is not None
            else archive.CasArchiveStore(self.paths.casRoot())
        )
        self.month_promote_count: int = max(1, int(month_promote_count))
        self.day_promote_count: int = max(1, int(day_promote_count))
        self.gap_minutes: float = max(0.0, float(gap_minutes))
        self.day_format: str = str(
            day_format or proto.DayLedgerAdapter.FMT_PBL_GZ
        ).strip().lower()

    def tier1Store(self) -> Tier1Store:
        """Return a Tier1Store bound to stream_cas/gchat and CasArchiveStore."""
        return Tier1Store(
            self.streamCasDir(),
            cas_store=self.cas_store,
            paths=self.paths,
            month_promote_count=self.month_promote_count,
            day_promote_count=self.day_promote_count,
        )

    def threadStore(
        self,
        account: Optional[str] = None,
        gap_minutes: Optional[float] = None,
        day_format: Optional[str] = None,
    ) -> ThreadStore:
        """Return a ThreadStore bound to account and self.dayLedger(account)."""
        eff_acct = self.resolveAccount(account)
        return ThreadStore(
            paths=self.paths,
            account=eff_acct,
            default_privacy_tier=self.default_privacy_tier,
            day_ledger=self.dayLedger(eff_acct),
            gap_minutes=(
                self.gap_minutes if gap_minutes is None else float(gap_minutes)
            ),
            day_format=day_format or self.day_format,
        )

    def groupsDir(self, account: str, snap: str) -> Path:
        """Return {snapshot_dir}/Takeout/Google Chat/Groups directory."""
        return self.paths.takeoutDir(account, snap) / "Google Chat" / "Groups"

    @staticmethod
    def _targetForDir(group_dir: Path, snapshot_id: str) -> Optional[Dict[str, Any]]:
        """Build target dict for one Google Chat group folder if populated."""
        if not group_dir.is_dir():
            return None
        msg_p = group_dir / ChatStreamer.MESSAGES_FILE
        man_p = Tier1Store.manifestPathFor(group_dir)
        if not msg_p.is_file() and not man_p.is_file():
            return None
        return {
            "snapshot_id": snapshot_id,
            "group_id": group_dir.name,
            "group_slug": ChatStreamer.groupSlug(group_dir.name),
            "group_dir": group_dir,
            "messages_path": msg_p if msg_p.is_file() else None,
            "manifest_path": man_p if man_p.is_file() else None,
        }

    def discoverTargets(
        self,
        account: Optional[str] = None,
        snapshot_ids: Optional[Sequence[str]] = None,
        group_dirs: Optional[Sequence[str | Path]] = None,
    ) -> List[Dict[str, Any]]:
        """Discover Google Chat group directories across snapshots or paths."""
        if group_dirs is not None:
            explicit: List[Dict[str, Any]] = []
            for raw_dir in group_dirs:
                g_dir = Path(raw_dir).expanduser().resolve()
                tgt = self._targetForDir(g_dir, g_dir.parent.name)
                if tgt is not None:
                    explicit.append(tgt)
            return explicit

        eff_acct = self.resolveAccount(account)
        snaps = (
            list(snapshot_ids)
            if snapshot_ids is not None
            else self.paths.snapshots(eff_acct)
        )
        targets: List[Dict[str, Any]] = []
        for snap in snaps:
            g_root = self.groupsDir(eff_acct, snap)
            if not g_root.is_dir():
                continue
            for entry in sorted(g_root.iterdir(), key=lambda p: p.name):
                if entry.name.startswith("."):
                    continue
                tgt = self._targetForDir(entry, snap)
                if tgt is not None:
                    targets.append(tgt)
        return targets

    @staticmethod
    def _emptyRawTotals() -> Dict[str, Any]:
        """Initialize zeroed Tier-1 compaction counters."""
        return {
            "stored": 0,
            "novel": 0,
            "dedup": 0,
            "mutations": 0,
            "attachments_total": 0,
            "blobs_created": 0,
            "blobs_deduplicated": 0,
            "deleted_monoliths": 0,
            "reused_manifests": 0,
            "promoted_groups": [],
        }

    def getRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Compact discovered Google Chat groups into Tier-1 slices and CAS."""
        eff_acct = self.resolveAccount(kwargs.get("account"))
        targets = kwargs.get("targets")
        if targets is None:
            targets = self.discoverTargets(
                account=eff_acct,
                snapshot_ids=kwargs.get("snapshot_ids"),
                group_dirs=kwargs.get("group_dirs"),
            )
        archive_att = bool(kwargs.get("archive_attachments", True))
        remove_orig = bool(kwargs.get("remove_original", True))
        dry_run = bool(kwargs.get("dry_run", False))
        rep = takeout.ProgressReporter.coerce(kwargs.get("progress"))
        t1 = self.tier1Store()

        results: List[Dict[str, Any]] = []
        totals = self._emptyRawTotals()
        promoted: Set[str] = set()

        for tgt in targets:
            msg_p = tgt.get("messages_path")
            man_p = tgt.get("manifest_path")
            snap_id = str(tgt.get("snapshot_id") or "")
            if msg_p is not None and Path(msg_p).is_file():
                comp = t1.compactGroup(
                    tgt["group_dir"],
                    account=eff_acct,
                    snapshot_id=snap_id,
                    manifest_path=man_p,
                    archive_attachments=archive_att,
                    remove_original=remove_orig,
                    dry_run=dry_run,
                    progress=rep,
                )
                results.append(comp)
                totals["stored"] += int(comp["stored_count"])
                totals["novel"] += int(comp["novel_count"])
                totals["dedup"] += int(comp["dedup_count"])
                totals["mutations"] += int(comp["mutation_count"])
                totals["attachments_total"] += int(comp["attachments_total"])
                totals["blobs_created"] += int(comp["blobs_created"])
                totals["blobs_deduplicated"] += int(comp["blobs_deduplicated"])
                if comp["deleted_raw_monolith"]:
                    totals["deleted_monoliths"] += 1
                if comp.get("promoted_months"):
                    promoted.add(str(comp["group_slug"]))
            elif man_p is not None and Path(man_p).is_file():
                totals["reused_manifests"] += 1
                results.append(
                    {
                        "group_id": tgt["group_id"],
                        "group_slug": tgt["group_slug"],
                        "manifest_path": str(man_p),
                        "reused_manifest": True,
                        "dry_run": dry_run,
                    }
                )

        totals["promoted_groups"] = sorted(promoted)
        return {
            "account": eff_acct,
            "dry_run": dry_run,
            "targets_processed": len(results),
            "results": results,
            **totals,
        }

    def _dryRunSplit(
        self,
        eff_acct: str,
        targets: Sequence[Mapping[str, Any]],
        t1: Tier1Store,
        owner_emails: Optional[Iterable[str]],
        gap_minutes: float,
    ) -> Dict[str, Any]:
        """Preview stitched thread and tier totals in memory without disk writes."""
        all_threads: List[Dict[str, Any]] = []
        group_slugs: Set[str] = set()
        for tgt in targets:
            g_dir = Path(tgt["group_dir"])
            g_info = ChatStreamer.readGroupInfo(g_dir)
            man_p = tgt.get("manifest_path")
            msg_p = tgt.get("messages_path")
            if man_p is not None and Path(man_p).is_file():
                units = list(t1.iterManifest(man_p, group_slug=g_info["group_slug"]))
            elif msg_p is not None and Path(msg_p).is_file():
                units = list(ChatStreamer.iterFile(msg_p, group_info=g_info))
            else:
                units = []
            if units:
                group_slugs.add(g_info["group_slug"])
                all_threads.extend(
                    ThreadStitcher.stitchGroup(
                        units,
                        group_info=g_info,
                        gap_minutes=gap_minutes,
                        owner_emails=owner_emails,
                        account=eff_acct,
                    )
                )
        t_sum = ThreadStitcher.summarizeThreads(all_threads)
        return {
            "account": eff_acct,
            "dry_run": True,
            "group_count": len(group_slugs),
            "gap_minutes": gap_minutes,
            **t_sum,
        }

    def splitRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Build Tier-2 stitched threads and duration-0 QsEvent daily ledgers."""
        eff_acct = self.resolveAccount(kwargs.get("account"))
        targets = kwargs.get("targets")
        if targets is None:
            targets = self.discoverTargets(
                account=eff_acct,
                snapshot_ids=kwargs.get("snapshot_ids"),
                group_dirs=kwargs.get("group_dirs"),
            )
        owner_emails = kwargs.get("owner_emails")
        eff_gap = (
            self.gap_minutes
            if kwargs.get("gap_minutes") is None
            else float(kwargs["gap_minutes"])
        )
        eff_fmt = kwargs.get("day_format") or self.day_format
        from_scratch = bool(kwargs.get("from_scratch", False))
        dry_run = bool(kwargs.get("dry_run", False))
        t1 = self.tier1Store()

        if dry_run:
            return self._dryRunSplit(eff_acct, targets, t1, owner_emails, eff_gap)

        t_store = self.threadStore(
            eff_acct, gap_minutes=eff_gap, day_format=eff_fmt
        )
        first_write = True
        threads_updated = 0
        messages_added = 0
        days_written = 0
        last_index: Optional[Dict[str, Any]] = None

        for tgt in targets:
            g_dir = Path(tgt["group_dir"])
            man_p = tgt.get("manifest_path") or Tier1Store.manifestPathFor(g_dir)
            if not Path(man_p).is_file():
                continue
            g_info = ChatStreamer.readGroupInfo(g_dir)
            units = list(t1.iterManifest(man_p, group_slug=g_info["group_slug"]))
            res = t_store.upsertGroup(
                g_info,
                units,
                snapshot_id=str(tgt.get("snapshot_id") or ""),
                owner_emails=owner_emails,
                gap_minutes=eff_gap,
                reset=(from_scratch and first_write),
            )
            first_write = False
            threads_updated += int(res["threads_updated"])
            messages_added += int(res["messages_added"])
            days_written += int(res["days_written"])
            last_index = res["index"]

        if last_index is None:
            last_index = t_store.loadIndex() or {
                "group_count": 0,
                "thread_count": 0,
                "native_topic_threads": 0,
                "gap_heuristic_threads": 0,
                "message_count": 0,
                "day_count": 0,
                "tier_counts": {"S": 0, "A": 0, "C": 0},
                "ingested_snapshots": [],
            }
        return {
            "account": eff_acct,
            "dry_run": False,
            "threads_updated": threads_updated,
            "messages_added": messages_added,
            "days_written": days_written,
            "index": last_index,
        }

    def cleanRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Audit Tier-1 adaptive shards, mutations, and Tier-2 readiness."""
        eff_acct = self.resolveAccount(kwargs.get("account"))
        t_store = self.threadStore(eff_acct)
        idx = t_store.loadIndex()
        t1_stats = self.tier1Store().stats()
        day_dates = self.dayLedger(eff_acct).listDates()
        return {
            "stream": self.STREAM_NAME,
            "account": eff_acct,
            "ready": bool(idx and int(idx.get("message_count") or 0) > 0),
            "tier1": t1_stats,
            "tier2": idx or {},
            "day_ledger_count": len(day_dates),
            "first_day_ymd": day_dates[0] if day_dates else "",
            "last_day_ymd": day_dates[-1] if day_dates else "",
        }

    def _collectOutputs(
        self, eff_acct: str, targets: Sequence[Mapping[str, Any]], dry_run: bool
    ) -> List[str]:
        """Collect workspace-relative Output receipt paths written during ingest."""
        if dry_run or not targets:
            return []
        rels: List[str] = []
        t1 = self.tier1Store()
        if t1.logicalIndexPath().is_file():
            rels.append(self.paths.lexicalRel(t1.logicalIndexPath()))
        if t1.mutationsPath().is_file():
            rels.append(self.paths.lexicalRel(t1.mutationsPath()))
        t_store = self.threadStore(eff_acct)
        if t_store.indexPath().is_file():
            rels.append(self.paths.lexicalRel(t_store.indexPath()))
        for tgt in targets:
            man_p = tgt.get("manifest_path")
            if man_p is not None and Path(man_p).is_file():
                rels.append(self.paths.lexicalRel(Path(man_p)))
        return list(dict.fromkeys(rels))

    def ingest(
        self,
        account: Optional[str] = None,
        snapshot_ids: Optional[Sequence[str]] = None,
        group_dirs: Optional[Sequence[str | Path]] = None,
        owner_emails: Optional[Iterable[str]] = None,
        archive_attachments: bool = True,
        remove_original: bool = True,
        gap_minutes: Optional[float] = None,
        day_format: Optional[str] = None,
        from_scratch: bool = False,
        skip_ingested: bool = False,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Run single-pass Tier-1 compaction and Tier-2 thread/day ingestion."""
        eff_acct = self.resolveAccount(account)
        targets = self.discoverTargets(
            account=eff_acct,
            snapshot_ids=snapshot_ids,
            group_dirs=group_dirs,
        )
        if skip_ingested and not from_scratch and group_dirs is None:
            idx = self.threadStore(eff_acct).loadIndex()
            ingested: Set[str] = (
                {str(s) for s in (idx.get("ingested_snapshots") or ())}
                if idx is not None
                else set()
            )
            targets = [
                t for t in targets if str(t.get("snapshot_id") or "") not in ingested
            ]

        raw_res = self.getRaw(
            account=eff_acct,
            targets=targets,
            archive_attachments=archive_attachments,
            remove_original=remove_original,
            dry_run=dry_run,
            progress=progress,
        )
        for tgt, comp in zip(targets, raw_res["results"]):
            if comp.get("manifest_path") and not dry_run:
                tgt["manifest_path"] = Path(str(comp["manifest_path"]))

        split_res = self.splitRaw(
            account=eff_acct,
            targets=targets,
            owner_emails=owner_emails,
            gap_minutes=gap_minutes,
            day_format=day_format,
            from_scratch=from_scratch,
            dry_run=dry_run,
        )
        return {
            "stream": self.STREAM_NAME,
            "account": eff_acct,
            "dry_run": dry_run,
            "targets_found": len(targets),
            "raw": raw_res,
            "intermediary": split_res,
            "output_rel_paths": self._collectOutputs(eff_acct, targets, dry_run),
        }
