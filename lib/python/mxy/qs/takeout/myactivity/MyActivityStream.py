"""Concrete qs.Stream plugin for non-Gemini Google Takeout My Activity logs."""

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from mxy import qs  # Paths, Stream
from mxy.core import archive  # CasArchiveStore
from mxy.qs import takeout  # ProgressReporter

from .ActivityNormalizer import ActivityNormalizer
from .ProductSubdirScanner import ProductSubdirScanner
from .Tier1Store import Tier1Store
from .TimelineStore import TimelineStore


class MyActivityStream(qs.Stream):
    """Orchestrates My Activity Tier-1 shards, sidecar CAS, and Tier-2 ledgers."""

    STREAM_NAME: str = "gactivity"
    SCOPE_KIND: str = "account"

    def __init__(
        self,
        paths: Optional[Any] = None,
        account: str = "",
        cas_store: Optional[Any] = None,
        default_privacy_tier: str = "private",
        day_format: str = TimelineStore.DEFAULT_DAY_FORMAT,
        granularity: str = Tier1Store.DEFAULT_GRANULARITY,
        clock_fn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind Paths, account scope, CasArchiveStore, format, and clock."""
        super().__init__(
            paths=paths,
            account=account,
            default_privacy_tier=default_privacy_tier,
        )
        self.cas_store = (
            cas_store
            if cas_store is not None
            else archive.CasArchiveStore(self.paths.casRoot())
        )
        self.day_format = str(day_format or TimelineStore.DEFAULT_DAY_FORMAT)
        self.granularity = str(granularity or Tier1Store.DEFAULT_GRANULARITY)
        self._clock_fn = clock_fn

    def _effectiveAccount(self, account: Optional[str] = None) -> str:
        """Resolve explicit, bound, or single discovered account slug."""
        eff = self.resolveAccount(account)
        if eff:
            return eff
        found = list(self.paths.accounts())
        if len(found) == 1:
            return found[0]
        raise ValueError(
            "Unable to resolve account; pass explicit account parameter."
        )

    def tier1Store(self) -> Tier1Store:
        """Return a Tier1Store bound to stream_cas/gactivity and CAS."""
        return Tier1Store(
            self.streamCasDir(),
            cas_store=self.cas_store,
            paths=self.paths,
            granularity=self.granularity,
            clock_fn=self._clock_fn,
        )

    def timelineStore(
        self,
        account: Optional[str] = None,
        day_format: Optional[str] = None,
    ) -> TimelineStore:
        """Return a TimelineStore bound to account and self.dayLedger."""
        eff = self._effectiveAccount(account)
        return TimelineStore(
            paths=self.paths,
            scope=eff,
            default_privacy_tier=self.default_privacy_tier,
            day_ledger=self.dayLedger(eff),
            day_format=self.day_format if day_format is None else day_format,
            clock_fn=self._clock_fn,
        )

    def discoverTargets(
        self,
        account: Optional[str] = None,
        snapshot_ids: Optional[Sequence[str]] = None,
        products: Optional[Sequence[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Discover non-Gemini Takeout/My Activity/<Product>/ targets."""
        eff = self._effectiveAccount(account)
        return ProductSubdirScanner.scanAccount(
            self.paths,
            eff,
            snapshot_ids=snapshot_ids,
            products=products,
        )

    def getRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Compact discovered My Activity product folders into Tier-1 shards."""
        eff = self._effectiveAccount(kwargs.get("account"))
        targets = self.discoverTargets(
            account=eff,
            snapshot_ids=kwargs.get("snapshot_ids"),
            products=kwargs.get("products"),
        )
        archive_sidecars = bool(kwargs.get("archive_sidecars", True))
        remove_original = bool(kwargs.get("remove_original", True))
        skip_ingested = bool(kwargs.get("skip_ingested", False))
        dry_run = bool(kwargs.get("dry_run", False))
        progress = kwargs.get("progress")
        t1 = self.tier1Store()
        totals: Dict[str, Any] = {
            "account": eff,
            "targets_found": len(targets),
            "products_compacted": 0,
            "products_skipped": 0,
            "total_cells": 0,
            "novel_cells": 0,
            "dedup_cells": 0,
            "deleted_monoliths": 0,
            "sidecars_archived": 0,
            "dry_run": dry_run,
            "results": [],
        }
        for tgt in targets:
            if skip_ingested and tgt["primary_format"] == "manifest":
                totals["products_skipped"] += 1
                continue
            res = t1.compactProduct(
                tgt["product_dir"],
                account=eff,
                snapshot_id=tgt["snapshot_id"],
                archive_sidecars=archive_sidecars,
                remove_original=remove_original,
                dry_run=dry_run,
                progress=progress,
            )
            totals["results"].append(res)
            totals["products_compacted"] += 1
            totals["total_cells"] += int(res.get("cell_count") or 0)
            totals["novel_cells"] += int(res.get("novel_cells") or 0)
            totals["dedup_cells"] += int(res.get("dedup_cells") or 0)
            totals["deleted_monoliths"] += len(res.get("pruned_files") or ())
            sc = res.get("sidecar_summary") or {}
            totals["sidecars_archived"] += int(sc.get("total_sidecars") or 0)
        return totals

    def _collectNormalized(
        self,
        targets: Sequence[Mapping[str, Any]],
        t1: Tier1Store,
        account: str,
    ) -> List[Dict[str, Any]]:
        """Stream compacted product manifests into normalized activity records."""
        records: List[Dict[str, Any]] = []
        for tgt in targets:
            m_path = t1.manifestPathFor(tgt["product_dir"])
            if not m_path.is_file():
                continue
            slug = str(tgt["product_slug"])
            pname = str(tgt["product_name"])
            snap = str(tgt["snapshot_id"])
            for cell in t1.iterManifest(m_path, slug):
                records.append(
                    ActivityNormalizer.normalizeCell(
                        cell,
                        product_name=pname,
                        product_slug=slug,
                        account=account,
                        snapshot_id=snap,
                    )
                )
        return records

    def splitRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Deduplicate 1.5s twins from Tier-1 into Tier-2 daily QsEvents."""
        eff = self._effectiveAccount(kwargs.get("account"))
        dry_run = bool(kwargs.get("dry_run", False))
        reset = bool(kwargs.get("reset", False) or kwargs.get("from_scratch", False))
        targets = self.discoverTargets(
            account=eff,
            snapshot_ids=kwargs.get("snapshot_ids"),
            products=kwargs.get("products"),
        )
        if dry_run:
            return {
                "scope": eff,
                "days_updated": 0,
                "input_records": 0,
                "events_written": 0,
                "twins_collapsed": 0,
                "json_upgrades": 0,
                "total_events": 0,
                "written_paths": [],
                "dry_run": True,
            }
        t1 = self.tier1Store()
        records = self._collectNormalized(targets, t1, eff)
        tl = self.timelineStore(eff, day_format=kwargs.get("day_format"))
        return tl.upsertRecords(records, reset=reset)

    def cleanRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Audit Tier-1 pack-shard health and Tier-2 ledger summary stats."""
        eff = self._effectiveAccount(kwargs.get("account"))
        t1_stats = self.tier1Store().stats(product_slug=kwargs.get("product"))
        tl_stats = self.timelineStore(eff).stats()
        return {
            "stream": self.STREAM_NAME,
            "account": eff,
            "tier1": t1_stats,
            "tier2": tl_stats,
        }

    def ingest(
        self,
        account: Optional[str] = None,
        snapshot_ids: Optional[Sequence[str]] = None,
        products: Optional[Sequence[str]] = None,
        archive_sidecars: bool = True,
        remove_original: bool = True,
        day_format: Optional[str] = None,
        from_scratch: bool = False,
        skip_ingested: bool = False,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Run single-pass Tier-1 compaction and Tier-2 twin-dedup merge."""
        eff = self._effectiveAccount(account)
        rep = takeout.ProgressReporter.coerce(progress)
        raw = self.getRaw(
            account=eff,
            snapshot_ids=snapshot_ids,
            products=products,
            archive_sidecars=archive_sidecars,
            remove_original=remove_original,
            skip_ingested=skip_ingested and not from_scratch,
            dry_run=dry_run,
            progress=rep,
        )
        tier2 = self.splitRaw(
            account=eff,
            snapshot_ids=snapshot_ids,
            products=products,
            day_format=day_format,
            from_scratch=from_scratch,
            dry_run=dry_run,
        )
        return {
            "stream": self.STREAM_NAME,
            "account": eff,
            "dry_run": dry_run,
            "raw": raw,
            "tier2": tier2,
        }

    def search(
        self,
        pattern: Optional[str] = None,
        *,
        account: Optional[str] = None,
        product: Optional[str] = None,
        verb: Optional[str] = None,
        domain: Optional[str] = None,
        since: Optional[str] = None,
        until: Optional[str] = None,
        case_sensitive: bool = False,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Search Tier-2 My Activity events newest-first with filters."""
        eff = self._effectiveAccount(account)
        hits = self.timelineStore(eff).search(
            pattern,
            product=product,
            verb=verb,
            domain=domain,
            since=since,
            until=until,
            case_sensitive=case_sensitive,
            limit=limit,
        )
        return {
            "stream": self.STREAM_NAME,
            "account": eff,
            "pattern": pattern or "",
            "product": product or "",
            "hit_count": len(hits),
            "hits": hits,
        }

    def reconstruct(
        self,
        account: Optional[str] = None,
        snapshot_id: str = "latest",
        product: str = "",
        output_path: Optional[str | Path] = None,
        target_format: str = "auto",
        verify_only: bool = False,
    ) -> Dict[str, Any]:
        """Verify or reconstruct MyActivity.{json,html} from Tier-1 shards."""
        eff = self._effectiveAccount(account)
        products = [product] if product else None
        snaps = None if snapshot_id == "latest" else [snapshot_id]
        targets = [
            t
            for t in self.discoverTargets(
                account=eff, snapshot_ids=snaps, products=products
            )
            if t["manifest_path"] is not None
        ]
        if not targets:
            raise FileNotFoundError(
                f"No compacted My Activity manifests found for {eff!r}."
            )
        chosen_snap = (
            max(t["snapshot_id"] for t in targets)
            if snapshot_id == "latest"
            else snapshot_id
        )
        scoped = [t for t in targets if t["snapshot_id"] == chosen_snap]
        t1 = self.tier1Store()
        if product:
            tgt = scoped[0]
            res = t1.reconstructProduct(
                tgt["manifest_path"],
                tgt["product_slug"],
                output_path=output_path,
                target_format=target_format,
                verify_only=verify_only,
            )
            res["account"] = eff
            res["snapshot_id"] = chosen_snap
            res["product_slug"] = tgt["product_slug"]
            return res

        results: List[Dict[str, Any]] = []
        emitted_total = 0
        all_ok = True
        for tgt in scoped:
            out_p = (
                Path(output_path) / f"{tgt['product_slug']}.reconstructed.{target_format}"
                if output_path is not None and not verify_only
                else None
            )
            item = t1.reconstructProduct(
                tgt["manifest_path"],
                tgt["product_slug"],
                output_path=out_p,
                target_format=target_format,
                verify_only=verify_only,
            )
            item["product_slug"] = tgt["product_slug"]
            results.append(item)
            emitted_total += int(item.get("emitted_count") or 0)
            all_ok = all_ok and bool(item.get("parity_ok", True))
        return {
            "account": eff,
            "snapshot_id": chosen_snap,
            "verify_only": verify_only,
            "product_count": len(results),
            "emitted_count": emitted_total,
            "parity_ok": all_ok,
            "results": results,
        }
