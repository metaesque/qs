"""Auto-discovered QS Stream plugin ingesting MetaFood JSONL exports."""

import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from .FoodExportReader import FoodExportReader
from .Tier1Store import Tier1Store
from .TimelineStore import TimelineStore
from mxy import qs  # Paths, Stream


class FoodStream(qs.Stream):
    """Three-tier QS Stream ingesting decoupled MetaFood JSONL exports."""

    STREAM_NAME: str = "food"
    SCOPE_KIND: str = qs.Stream.SCOPE_ACCOUNT
    ENV_EXPORT_DIR: str = "WMC_FOOD_EXPORT_DIR"
    DEFAULT_SCOPE: str = FoodExportReader.DEFAULT_SCOPE

    def __init__(
        self,
        paths: Optional[Any] = None,
        account: str = "",
        default_privacy_tier: str = "private",
        *,
        scope: str = "",
        environ: Optional[Mapping[str, str]] = None,
        clock_fn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind Paths, default scope, env override, and optional UTC clock."""
        eff_scope = str(scope or account or self.DEFAULT_SCOPE).strip() or self.DEFAULT_SCOPE
        super().__init__(
            paths=paths,
            account=eff_scope,
            default_privacy_tier=default_privacy_tier,
            scope=eff_scope,
        )
        self._environ: Mapping[str, str] = (
            environ if environ is not None else os.environ
        )
        self._clock_fn = clock_fn

    def discoverSources(
        self, sources: Optional[Sequence[str | Path]] = None
    ) -> List[Path]:
        """Resolve explicit, env, qs/data/raw/food, or metafood export dirs."""
        if sources:
            return [Path(s).expanduser().resolve() for s in sources]
        found: List[Path] = []
        env_raw = str(self._environ.get(self.ENV_EXPORT_DIR) or "").strip()
        if env_raw:
            env_p = Path(env_raw).expanduser().resolve()
            if env_p.exists():
                found.append(env_p)
        raw_food = self.paths.rawDir(self.STREAM_NAME)
        if raw_food.exists():
            found.append(raw_food.resolve())
        sibling_exp = self.paths.projects_root / "food" / "data" / "exports"
        if sibling_exp.exists():
            found.append(sibling_exp.resolve())
        return found

    def tier1Store(self) -> Tier1Store:
        """Return Tier1Store bound to qs/data/stream_cas/food/."""
        return Tier1Store(
            self.streamCasDir(),
            clock_fn=self._clock_fn,
        )

    def timelineStore(
        self,
        scope: Optional[str] = None,
        *,
        day_format: Optional[str] = None,
    ) -> TimelineStore:
        """Return TimelineStore bound to qs/data/stream/food/{scope}/."""
        eff_scope = FoodExportReader.normScope(scope or self.scope)
        return TimelineStore(
            self.paths,
            scope=eff_scope,
            default_privacy_tier=self.default_privacy_tier,
            day_format=day_format,
            clock_fn=self._clock_fn,
        )

    def getRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Ingest MetaFood JSONL exports into Tier-1 SeekablePackShard store."""
        sources = self.discoverSources(kwargs.get("sources"))
        scope_filter = str(kwargs.get("scope") or kwargs.get("account") or "").strip()
        t1 = self.tier1Store()
        res = t1.ingestSources(
            sources,
            force_rescan=bool(kwargs.get("force_rescan", False)),
            dry_run=bool(kwargs.get("dry_run", False)),
            collect_records=bool(kwargs.get("collect_records", False)),
            progress=kwargs.get("progress"),
            tz=str(kwargs.get("tz") or FoodExportReader.DEFAULT_TZ),
            scope=scope_filter,
        )
        res["sources"] = [str(p) for p in sources]
        return res

    def splitRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Project Tier-1 food records into per-scope Tier-2 QsEvent ledgers."""
        scope_filter = str(kwargs.get("scope") or kwargs.get("account") or "").strip()
        dry_run = bool(kwargs.get("dry_run", False))
        from_scratch = bool(kwargs.get("from_scratch", False))
        day_format = kwargs.get("day_format")
        t1 = self.tier1Store()
        grouped = t1.recordsByScope(scope=scope_filter or None)

        per_scope: Dict[str, Any] = {}
        written_paths: List[str] = []
        total_days = 0
        total_events = 0
        for sc, recs in grouped.items():
            tl = self.timelineStore(sc, day_format=day_format)
            if dry_run:
                day_set = {str(r.get("date_ymd") or "") for r in recs if r.get("date_ymd")}
                per_scope[sc] = {
                    "scope": sc,
                    "days_updated": len(day_set),
                    "events_upserted": len(recs),
                    "dry_run": True,
                }
                total_days += len(day_set)
                total_events += len(recs)
                continue
            if from_scratch:
                tl.resetLedgers()
            up = tl.upsertRecords(recs, day_format=day_format)
            per_scope[sc] = up
            total_days += int(up["days_updated"])
            total_events += int(up["events_upserted"])
            written_paths.extend(up["written_paths"])

        return {
            "stream": self.STREAM_NAME,
            "scopes": sorted(grouped.keys()),
            "days_updated": total_days,
            "events_upserted": total_events,
            "dry_run": dry_run,
            "per_scope": per_scope,
            "written_paths": written_paths,
        }

    def cleanRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Report Tier-3 readiness summary across projected food scopes."""
        _ = kwargs
        return {
            "stream": self.STREAM_NAME,
            "ready": True,
            "scopes": self.paths.streamScopes(self.STREAM_NAME),
        }

    def stats(self, scope: Optional[str] = None) -> Dict[str, Any]:
        """Return combined Tier-1 shard and Tier-2 timeline stats for food."""
        t1_stats = self.tier1Store().stats(scope=scope)
        scopes = (
            [FoodExportReader.normScope(scope)]
            if str(scope or "").strip()
            else sorted(
                set(self.paths.streamScopes(self.STREAM_NAME))
                | set(t1_stats.get("scopes") or ())
            )
        )
        tier2_by_scope = {sc: self.timelineStore(sc).stats() for sc in scopes}
        return {
            "stream": self.STREAM_NAME,
            "scopes": scopes,
            "tier1": t1_stats,
            "tier2": tier2_by_scope,
        }

    def search(
        self,
        pattern: str,
        *,
        scope: Optional[str] = None,
        since: Optional[str] = None,
        until: Optional[str] = None,
        case_sensitive: bool = False,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Search Tier-2 food daily ledgers across one or all scopes."""
        scopes = (
            [FoodExportReader.normScope(scope)]
            if str(scope or "").strip()
            else self.paths.streamScopes(self.STREAM_NAME)
        )
        hits: List[Dict[str, Any]] = []
        cap = max(1, int(limit))
        for sc in scopes:
            rem = cap - len(hits)
            if rem <= 0:
                break
            hits.extend(
                self.timelineStore(sc).search(
                    pattern,
                    since=since,
                    until=until,
                    case_sensitive=case_sensitive,
                    limit=rem,
                )
            )
        return hits[:cap]
