"""Concrete mxy.qs.Stream implementation for Google Takeout Gmail archives."""

from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set

from .EmailClassifier import EmailClassifier
from .MboxStreamer import MboxStreamer
from .MimeExtractor import MimeExtractor
from .QuoteStripper import QuoteStripper
from .ThreadStore import ThreadStore
from .Tier1Store import Tier1Store
from mxy import qs  # Stream
from mxy.core import archive  # CasArchiveStore
from mxy.qs import takeout  # ProgressReporter


class GmailStream(qs.Stream):
    """Orchestrates Tier-1 mbox compaction and Tier-2 Gmail thread/day merges."""

    STREAM_NAME = "gmail"

    def __init__(
        self,
        paths: Optional[Any] = None,
        account: str = "",
        cas_store: Optional[Any] = None,
        default_privacy_tier: str = "private",
        min_att_bytes: int = MimeExtractor.DEFAULT_MIN_BYTES,
    ) -> None:
        """Bind Paths, account, CasArchiveStore, privacy tier, and CAS threshold."""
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
        self.min_att_bytes: int = max(0, int(min_att_bytes))

    def tier1Store(self) -> Tier1Store:
        """Return a Tier1Store bound to stream_cas/gmail and CasArchiveStore."""
        return Tier1Store(
            self.streamCasDir(),
            cas_store=self.cas_store,
            min_att_bytes=self.min_att_bytes,
        )

    def threadStore(self, account: Optional[str] = None) -> ThreadStore:
        """Return a ThreadStore bound to account and self.dayLedger(account)."""
        eff_acct = self.resolveAccount(account)
        return ThreadStore(
            paths=self.paths,
            account=eff_acct,
            default_privacy_tier=self.default_privacy_tier,
            day_ledger=self.dayLedger(eff_acct),
        )

    def mailDir(self, account: str, snap: str) -> Path:
        """Return {snapshot_dir}/Takeout/Mail directory for account and snap."""
        return self.paths.takeoutDir(account, snap) / "Mail"

    @staticmethod
    def _discoverInMailDir(
        mail_dir: Path, snapshot_id: str
    ) -> List[Dict[str, Any]]:
        """Discover paired .mbox and .manifest.json.gz targets inside mail_dir."""
        if not mail_dir.is_dir():
            return []
        by_stem: Dict[str, Dict[str, Any]] = {}
        for fp in sorted(mail_dir.iterdir(), key=lambda p: p.name):
            if not fp.is_file() or fp.name.startswith("."):
                continue
            if fp.name.endswith(".manifest.json.gz"):
                stem = fp.name[: -len(".manifest.json.gz")]
                entry = by_stem.setdefault(
                    stem,
                    {
                        "snapshot_id": snapshot_id,
                        "stem": stem,
                        "mbox_path": None,
                        "manifest_path": None,
                    },
                )
                entry["manifest_path"] = fp
            elif fp.suffix.lower() == ".mbox":
                stem = fp.stem
                entry = by_stem.setdefault(
                    stem,
                    {
                        "snapshot_id": snapshot_id,
                        "stem": stem,
                        "mbox_path": None,
                        "manifest_path": None,
                    },
                )
                entry["mbox_path"] = fp
        return [by_stem[k] for k in sorted(by_stem.keys())]

    def discoverTargets(
        self,
        account: Optional[str] = None,
        snapshot_ids: Optional[Sequence[str]] = None,
        mbox_paths: Optional[Sequence[str | Path]] = None,
    ) -> List[Dict[str, Any]]:
        """Discover Gmail .mbox and manifest targets across snapshots or paths."""
        if mbox_paths is not None:
            explicit: List[Dict[str, Any]] = []
            for raw_p in mbox_paths:
                p = Path(raw_p).expanduser().resolve()
                if p.name.endswith(".manifest.json.gz"):
                    stem = p.name[: -len(".manifest.json.gz")]
                    explicit.append({
                        "snapshot_id": p.parent.name,
                        "stem": stem,
                        "mbox_path": None,
                        "manifest_path": p,
                    })
                else:
                    m_cand = Tier1Store.manifestPathFor(p)
                    explicit.append({
                        "snapshot_id": p.parent.name,
                        "stem": p.stem,
                        "mbox_path": p,
                        "manifest_path": m_cand if m_cand.is_file() else None,
                    })
            return explicit

        eff_acct = self.resolveAccount(account)
        snaps = (
            list(snapshot_ids)
            if snapshot_ids is not None
            else self.paths.snapshots(eff_acct)
        )
        targets: List[Dict[str, Any]] = []
        for snap in snaps:
            targets.extend(
                self._discoverInMailDir(self.mailDir(eff_acct, snap), snap)
            )
        return targets

    def getRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Compact discovered .mbox files into Tier-1 shards and unlink raw."""
        eff_acct = self.resolveAccount(kwargs.get("account"))
        targets = kwargs.get("targets")
        if targets is None:
            targets = self.discoverTargets(
                account=eff_acct,
                snapshot_ids=kwargs.get("snapshot_ids"),
                mbox_paths=kwargs.get("mbox_paths"),
            )
        ignored = kwargs.get("ignored_labels")
        remove_orig = bool(kwargs.get("remove_original", True))
        dry_run = bool(kwargs.get("dry_run", False))
        rep = takeout.ProgressReporter.coerce(kwargs.get("progress"))
        t1 = self.tier1Store()

        results: List[Dict[str, Any]] = []
        totals = {
            "scanned": 0,
            "skipped_labels": 0,
            "stored": 0,
            "novel": 0,
            "dedup": 0,
            "attachments_extracted": 0,
            "attachments_extracted_bytes": 0,
            "footer_stripped_bytes": 0,
            "deleted_monoliths": 0,
            "reused_manifests": 0,
        }

        for tgt in targets:
            mbox_p = tgt.get("mbox_path")
            man_p = tgt.get("manifest_path")
            snap_id = str(tgt.get("snapshot_id") or "")
            if mbox_p is not None and Path(mbox_p).is_file():
                comp = t1.compactMbox(
                    mbox_p,
                    account=eff_acct,
                    snapshot_id=snap_id,
                    manifest_path=man_p,
                    ignored_labels=ignored,
                    remove_original=remove_orig,
                    dry_run=dry_run,
                    progress=rep,
                )
                results.append(comp)
                totals["scanned"] += int(comp["scanned_count"])
                totals["skipped_labels"] += int(comp["skipped_labels_count"])
                totals["stored"] += int(comp["stored_count"])
                totals["novel"] += int(comp["novel_count"])
                totals["dedup"] += int(comp["dedup_count"])
                totals["attachments_extracted"] += int(
                    comp["attachments_extracted"]
                )
                totals["attachments_extracted_bytes"] += int(
                    comp["attachments_extracted_bytes"]
                )
                totals["footer_stripped_bytes"] += int(
                    comp["footer_stripped_bytes"]
                )
                if comp["deleted_raw_monolith"]:
                    totals["deleted_monoliths"] += 1
            elif man_p is not None and Path(man_p).is_file():
                totals["reused_manifests"] += 1
                results.append({
                    "mbox_path": "",
                    "manifest_path": str(man_p),
                    "reused_manifest": True,
                    "dry_run": dry_run,
                })

        return {
            "account": eff_acct,
            "dry_run": dry_run,
            "targets_processed": len(results),
            "results": results,
            **totals,
        }

    def _dryRunUnits(
        self,
        tgt: Mapping[str, Any],
        t1: Tier1Store,
        ignored_labels: Optional[Iterable[str]],
    ) -> List[Dict[str, Any]]:
        """Load or stream per-email units in memory for dry-run Tier-2 stats."""
        man_p = tgt.get("manifest_path")
        if man_p is not None and Path(man_p).is_file():
            return list(t1.iterManifest(man_p))
        mbox_p = tgt.get("mbox_path")
        if mbox_p is None or not Path(mbox_p).is_file():
            return []
        units: List[Dict[str, Any]] = []
        for msg in MboxStreamer.iterFile(mbox_p, ignored_labels=ignored_labels):
            ext = MimeExtractor.extractMessage(
                bytes(msg["raw_bytes"]),
                cas_store=None,
                min_bytes=self.min_att_bytes,
                dry_run=True,
            )
            disc = QuoteStripper.splitDiscourse(ext["text_body"])
            units.append(Tier1Store.buildUnit(msg, ext, disc))
        return units

    def _dryRunSplit(
        self,
        eff_acct: str,
        targets: Sequence[Mapping[str, Any]],
        t1: Tier1Store,
        owner_emails: Optional[Iterable[str]],
        ignored_labels: Optional[Iterable[str]],
    ) -> Dict[str, Any]:
        """Compute dry-run 4-tier and exchange_unit stats without writing."""
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for tgt in targets:
            for unit in self._dryRunUnits(tgt, t1, ignored_labels):
                tid = ThreadStore.resolveThreadId(unit)
                grouped.setdefault(tid, []).append(unit)
        all_enriched: List[Dict[str, Any]] = []
        for msgs in grouped.values():
            all_enriched.extend(
                EmailClassifier.enrichThread(
                    msgs, owner_emails=owner_emails, account=eff_acct
                )
            )
        t_sum = EmailClassifier.summarizeTiers(all_enriched)
        return {
            "account": eff_acct,
            "dry_run": True,
            "thread_count": len(grouped),
            "message_count": t_sum["total_messages"],
            "tier_counts": t_sum["tier_counts"],
            "exchange_units_total": t_sum["exchange_units_total"],
            "inline_exchange_units": t_sum["inline_exchange_units"],
            "parent_exchange_units": t_sum["parent_exchange_units"],
        }

    def splitRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Build Tier-2 union-merged thread JSON and .pbl.gz QsEvent ledgers."""
        eff_acct = self.resolveAccount(kwargs.get("account"))
        targets = kwargs.get("targets")
        if targets is None:
            targets = self.discoverTargets(
                account=eff_acct,
                snapshot_ids=kwargs.get("snapshot_ids"),
                mbox_paths=kwargs.get("mbox_paths"),
            )
        owner_emails = kwargs.get("owner_emails")
        ignored_labels = kwargs.get("ignored_labels")
        from_scratch = bool(kwargs.get("from_scratch", False))
        dry_run = bool(kwargs.get("dry_run", False))
        t1 = self.tier1Store()

        if dry_run:
            return self._dryRunSplit(
                eff_acct, targets, t1, owner_emails, ignored_labels
            )

        t_store = self.threadStore(eff_acct)
        first_write = True
        threads_updated = 0
        messages_added = 0
        days_written = 0
        last_index: Optional[Dict[str, Any]] = None

        for tgt in targets:
            man_p = tgt.get("manifest_path")
            if man_p is None and tgt.get("mbox_path") is not None:
                cand = Tier1Store.manifestPathFor(tgt["mbox_path"])
                if cand.is_file():
                    man_p = cand
            if man_p is None or not Path(man_p).is_file():
                continue
            units = list(t1.iterManifest(man_p))
            res = t_store.upsertMessages(
                units,
                snapshot_id=str(tgt.get("snapshot_id") or ""),
                owner_emails=owner_emails,
                reset=(from_scratch and first_write),
            )
            first_write = False
            threads_updated += int(res["threads_updated"])
            messages_added += int(res["messages_added"])
            days_written += int(res["days_written"])
            last_index = res["index"]

        if last_index is None:
            last_index = t_store.loadIndex() or {
                "thread_count": 0,
                "message_count": 0,
                "day_count": 0,
                "tier_counts": {"S": 0, "A": 0, "B": 0, "C": 0},
                "exchange_units_total": 0,
                "inline_exchange_units": 0,
                "parent_exchange_units": 0,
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
        """Audit Tier-2 thread and .pbl.gz day ledger readiness for Tier-3."""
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

    def ingest(
        self,
        account: Optional[str] = None,
        snapshot_ids: Optional[Sequence[str]] = None,
        mbox_paths: Optional[Sequence[str | Path]] = None,
        owner_emails: Optional[Iterable[str]] = None,
        ignored_labels: Optional[Iterable[str]] = None,
        remove_original: bool = True,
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
            mbox_paths=mbox_paths,
        )
        if skip_ingested and not from_scratch and mbox_paths is None:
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
            ignored_labels=ignored_labels,
            remove_original=remove_original,
            dry_run=dry_run,
            progress=progress,
        )
        # Attach newly created manifest paths for splitRaw.
        for tgt, comp in zip(targets, raw_res["results"]):
            if comp.get("manifest_path") and not dry_run:
                tgt["manifest_path"] = Path(str(comp["manifest_path"]))

        split_res = self.splitRaw(
            account=eff_acct,
            targets=targets,
            owner_emails=owner_emails,
            ignored_labels=ignored_labels,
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
        }
