"""Concrete mxy.qs.Stream for Google Takeout Chrome history and bookmarks."""

from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from .BookmarksHtmlParser import BookmarksHtmlParser
from .ChromeHistoryStreamer import ChromeHistoryStreamer
from .ChromeMetaParser import ChromeMetaParser
from .Tier1Store import Tier1Store
from .TimelineStore import TimelineStore
from .VisitUnifier import VisitUnifier
from mxy import qs  # Paths, Stream


class ChromeTakeoutStream(qs.Stream):
    """Orchestrates Chrome Takeout Tier-1 shards, unification, and Tier-2."""

    STREAM_NAME = "chrome_takeout"
    SCOPE_KIND = qs.Stream.SCOPE_ACCOUNT
    TAKEOUT_SUBDIR = "Chrome"

    def __init__(
        self,
        paths: Optional[Any] = None,
        account: str = "",
        default_privacy_tier: str = "private",
        day_format: str = TimelineStore.FMT_BOTH,
        tolerance_ms: int = VisitUnifier.DEFAULT_TOLERANCE_MS,
        clock_fn: Optional[Callable[[], str]] = None,
        *,
        scope: str = "",
    ) -> None:
        """Bind Paths, optional account filter, unification tolerance, and clock."""
        eff_acct = str(account or scope or "").strip()
        super().__init__(
            paths=paths,
            account=eff_acct,
            default_privacy_tier=default_privacy_tier,
            scope=eff_acct,
        )
        self.day_format: str = str(day_format or TimelineStore.FMT_BOTH)
        self.tolerance_ms: int = max(0, int(tolerance_ms))
        self._clock_fn: Optional[Callable[[], str]] = clock_fn

    def tier1Store(self) -> Tier1Store:
        """Return a Tier1Store bound to qs/data/stream_cas/chrome_takeout."""
        return Tier1Store(
            self.streamCasDir(),
            granularity=Tier1Store.DEFAULT_GRANULARITY,
            clock_fn=self._clock_fn,
        )

    def timelineStore(
        self,
        account: Optional[str] = None,
        day_format: Optional[str] = None,
    ) -> TimelineStore:
        """Return a TimelineStore bound to account and its Tier-2 day ledger."""
        eff_acct = self.resolveAccount(account) or "default"
        return TimelineStore(
            paths=self.paths,
            account=eff_acct,
            default_privacy_tier=self.default_privacy_tier,
            day_ledger=self.dayLedger(account=eff_acct),
            day_format=(
                self.day_format if day_format is None else str(day_format)
            ),
            clock_fn=self._clock_fn,
        )

    def _targetAccounts(self, account: Optional[str] = None) -> List[str]:
        """Resolve explicit account filter or all discovered Takeout/Tier-2 scopes."""
        explicit = str(account if account is not None else self.account).strip()
        if explicit:
            return [explicit]
        raw_accts = self.paths.accounts()
        t2_accts = self.paths.streamScopes(self.streamName())
        return sorted(set(raw_accts) | set(t2_accts))

    def discoverSnapshots(
        self,
        account: Optional[str] = None,
        snapshot: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Discover Takeout/Chrome directories across account snapshots."""
        snap_filter = str(snapshot or "").strip()
        found: List[Dict[str, Any]] = []
        for acct in self._targetAccounts(account):
            for snap_id in self.paths.snapshots(acct):
                if snap_filter and snap_filter != "latest" and snap_id != snap_filter:
                    continue
                c_dir = self.paths.takeoutDir(acct, snap_id) / self.TAKEOUT_SUBDIR
                if not c_dir.is_dir():
                    continue
                sources = Tier1Store.discoverSources(c_dir)
                m_path = Tier1Store.manifestPathFor(c_dir)
                if any(sources.values()) or m_path.is_file():
                    found.append(
                        {
                            "account": acct,
                            "snapshot_id": snap_id,
                            "chrome_dir": c_dir,
                            "manifest_path": m_path,
                            "has_manifest": m_path.is_file(),
                        }
                    )
        if snap_filter == "latest" and found:
            return [found[-1]]
        return found

    def getRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Stream Takeout/Chrome monoliths into Tier-1 shards with optional prune."""
        t1 = self.tier1Store()
        prune_raw = bool(kwargs.get("prune_raw", False))
        dry_run = bool(kwargs.get("dry_run", False))
        progress = kwargs.get("progress")
        explicit_dir = kwargs.get("chrome_dir")
        if explicit_dir is not None and str(explicit_dir).strip():
            acct = str(kwargs.get("account") or self.account or "default").strip()
            snap_id = str(kwargs.get("snapshot") or "manual").strip()
            targets = [
                {
                    "account": acct,
                    "snapshot_id": snap_id,
                    "chrome_dir": Path(explicit_dir).expanduser().resolve(),
                }
            ]
        else:
            targets = self.discoverSnapshots(
                account=kwargs.get("account"),
                snapshot=kwargs.get("snapshot"),
            )

        accounts: List[str] = []
        manifests: List[str] = []
        pruned_files: List[str] = []
        per_snap: List[Dict[str, Any]] = []
        tot_rec = nov_rec = dup_rec = rec_bytes = rcl_bytes = 0
        for item in targets:
            res = t1.compactDir(
                item["chrome_dir"],
                account=item["account"],
                snapshot_id=item["snapshot_id"],
                prune_raw=prune_raw,
                dry_run=dry_run,
                progress=progress,
            )
            if item["account"] not in accounts:
                accounts.append(item["account"])
            manifests.append(str(res["manifest_path"]))
            pruned_files.extend(str(f) for f in (res.get("pruned_files") or ()))
            tot_rec += int(res.get("total_records") or 0)
            nov_rec += int(res.get("novel_records") or 0)
            dup_rec += int(res.get("dedup_records") or 0)
            rec_bytes += int(res.get("reclaimable_bytes") or 0)
            rcl_bytes += int(res.get("reclaimed_bytes") or 0)
            per_snap.append(
                {
                    "account": item["account"],
                    "snapshot_id": item["snapshot_id"],
                    **res,
                }
            )
        return {
            "stream": self.streamName(),
            "accounts": sorted(accounts),
            "snapshots_scanned": len(targets),
            "total_records": tot_rec,
            "novel_records": nov_rec,
            "dedup_records": dup_rec,
            "reclaimable_bytes": rec_bytes,
            "reclaimed_bytes": rcl_bytes,
            "pruned_files": pruned_files,
            "manifests": manifests,
            "snapshots": per_snap,
            "dry_run": dry_run,
        }

    def _buildUnifier(
        self,
        local_history: Optional[Sequence[str | Path]] = None,
        local_profiles: Optional[Sequence[str]] = None,
    ) -> Tuple[VisitUnifier, Dict[str, Any]]:
        """Index local Chrome Tier-2 ledgers and optional SQLite History DBs."""
        unifier = VisitUnifier(tolerance_ms=self.tolerance_ms)
        t2_info = unifier.loadTier2(self.paths, profiles=local_profiles)
        sql_loaded: List[Dict[str, Any]] = []
        for raw_p in local_history or ():
            if raw_p and str(raw_p).strip():
                sql_loaded.append(unifier.loadSqlite(raw_p))
        return unifier, {
            "tier2": t2_info,
            "sqlite": sql_loaded,
            "total_signatures": unifier.count(),
        }

    def splitRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Unify Tier-1 Chrome visits with local Chrome and write Tier-2 ledgers."""
        acct_filter = str(kwargs.get("account") or self.account or "").strip()
        records: Iterable[Mapping[str, Any]] = (
            kwargs["records"]
            if kwargs.get("records") is not None
            else self.tier1Store().iterRecords()
        )
        by_acct: Dict[str, Dict[str, List[Mapping[str, Any]]]] = {}
        for rec in records:
            acct = str(rec.get("account") or acct_filter or "default").strip()
            if acct_filter and acct != acct_filter:
                continue
            bucket = by_acct.setdefault(
                acct, {"visits": [], "bookmarks": [], "extensions": [], "settings": []}
            )
            rk = str(rec.get("record_kind") or "")
            if rk == ChromeHistoryStreamer.RECORD_KIND:
                bucket["visits"].append(rec)
            elif rk == BookmarksHtmlParser.RECORD_KIND:
                bucket["bookmarks"].append(rec)
            elif rk == ChromeMetaParser.KIND_EXTENSION:
                bucket["extensions"].append(rec)
            elif rk == ChromeMetaParser.KIND_SETTING:
                bucket["settings"].append(rec)

        unifier, local_info = self._buildUnifier(
            local_history=kwargs.get("local_history"),
            local_profiles=kwargs.get("local_profiles"),
        )
        drop_dups = bool(kwargs.get("drop_duplicates", False))
        reset = bool(kwargs.get("from_scratch", False))
        day_fmt = kwargs.get("day_format")
        per_acct: Dict[str, Dict[str, Any]] = {}
        written_rel: List[str] = []
        days_upd = v_add = b_add = ov_tot = tko_tot = 0

        for acct in sorted(by_acct.keys()):
            grp = by_acct[acct]
            uni = unifier.unifyVisits(grp["visits"], drop_duplicates=drop_dups)
            t2 = self.timelineStore(account=acct, day_format=day_fmt)
            res = t2.upsertRecords(
                uni["visits"],
                bookmarks=grp["bookmarks"],
                extensions=grp["extensions"],
                settings=grp["settings"],
                day_format=day_fmt,
                reset=reset,
            )
            per_acct[acct] = {**res, "unification": {
                "local_overlaps": uni["local_overlaps"],
                "exact_overlaps": uni["exact_overlaps"],
                "tolerance_overlaps": uni["tolerance_overlaps"],
                "takeout_only": uni["takeout_only"],
            }}
            days_upd += int(res.get("days_updated") or 0)
            v_add += int(res.get("visits_added") or 0)
            b_add += int(res.get("bookmarks_added") or 0)
            ov_tot += int(uni["local_overlaps"])
            tko_tot += int(uni["takeout_only"])
            for p_str in res.get("written_paths") or ():
                written_rel.append(self.paths.lexicalRel(p_str))

        accts = sorted(per_acct.keys())
        events_add = v_add + b_add
        return {
            "stream": self.streamName(),
            "scope_kind": self.SCOPE_KIND,
            "accounts": accts,
            "scopes": accts,
            "days_updated": days_upd,
            "visits_added": v_add,
            "bookmarks_added": b_add,
            "events_added": events_add,
            "items": events_add,
            "local_overlaps": ov_tot,
            "takeout_only": tko_tot,
            "local_index": local_info,
            "per_account": per_acct,
            "output_rel_paths": sorted(set(written_rel)),
        }

    def cleanRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Audit Tier-1 shard health and Tier-2 readiness across accounts."""
        t1_stats = self.tier1Store().stats()
        accts = self._targetAccounts(kwargs.get("account"))
        t2_per: Dict[str, Dict[str, Any]] = {}
        tot_visits = tot_bmks = 0
        for acct in accts:
            st = self.timelineStore(account=acct).stats()
            t2_per[acct] = st
            tot_visits += int(st.get("visit_count") or 0)
            tot_bmks += int(st.get("bookmark_count") or 0)
        return {
            "stream": self.streamName(),
            "ready": bool(t1_stats["record_count"] > 0 and (tot_visits > 0 or tot_bmks > 0)),
            "accounts": accts,
            "tier1": t1_stats,
            "tier2": {
                "visit_count": tot_visits,
                "bookmark_count": tot_bmks,
                "per_account": t2_per,
            },
        }

    def ingest(self, **kwargs: Any) -> Dict[str, Any]:
        """Execute full Takeout/Chrome getRaw -> splitRaw pipeline with receipts."""
        raw_res = self.getRaw(**kwargs)
        if bool(kwargs.get("dry_run", False)):
            return {
                "stream": self.streamName(),
                "scope_kind": self.SCOPE_KIND,
                "accounts": raw_res["accounts"],
                "scopes": raw_res["accounts"],
                "days_updated": 0,
                "events_added": 0,
                "items": raw_res["total_records"],
                "dry_run": True,
                "raw": raw_res,
                "tier2": {},
                "output_rel_paths": [],
            }
        t2_res = self.splitRaw(**kwargs)
        return {
            "stream": self.streamName(),
            "scope_kind": self.SCOPE_KIND,
            "accounts": t2_res["accounts"],
            "scopes": t2_res["scopes"],
            "days_updated": t2_res["days_updated"],
            "events_added": t2_res["events_added"],
            "items": t2_res["items"],
            "local_overlaps": t2_res["local_overlaps"],
            "takeout_only": t2_res["takeout_only"],
            "dry_run": False,
            "raw": raw_res,
            "tier2": t2_res,
            "output_rel_paths": t2_res["output_rel_paths"],
        }

    def reconstruct(
        self,
        *,
        account: Optional[str] = None,
        snapshot: str = "latest",
        output_dir: Optional[str | Path] = None,
        verify_only: bool = False,
    ) -> Dict[str, Any]:
        """Verify or reconstruct Chrome Takeout files from a snapshot manifest."""
        snaps = [
            s
            for s in self.discoverSnapshots(account=account, snapshot=snapshot)
            if s["has_manifest"]
        ]
        if not snaps:
            raise FileNotFoundError(
                f"No Chrome Takeout manifest found for account={account or 'all'} "
                f"snapshot={snapshot}."
            )
        target = snaps[-1]
        res = self.tier1Store().reconstructDir(
            target["manifest_path"],
            output_dir=output_dir,
            verify_only=verify_only,
        )
        return {
            "account": target["account"],
            "snapshot_id": target["snapshot_id"],
            **res,
        }
