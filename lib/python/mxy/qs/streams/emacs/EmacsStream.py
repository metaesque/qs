"""Concrete HostStream implementation for per-host MetaQS v1/v2 Emacs logs."""

from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from .Tier1Store import Tier1Store
from .TimelineStore import TimelineStore
from mxy.qs import streams  # HostLayout, HostStream


class EmacsStream(streams.HostStream):
    """Orchestrates per-host Emacs Tier-1 pack shards and Tier-2 dwell timelines."""

    STREAM_NAME = "emacs"
    ENV_LOG_DIR = "WMC_EMACS_LOG_DIR"
    DEFAULT_DAY_FORMAT = TimelineStore.DEFAULT_DAY_FORMAT

    def __init__(
        self,
        paths: Optional[Any] = None,
        host: str = "",
        default_privacy_tier: str = "private",
        idle_cap_sec: float = TimelineStore.DEFAULT_IDLE_CAP_SEC,
        day_format: str = TimelineStore.DEFAULT_DAY_FORMAT,
        tz: str = streams.HostLayout.DEFAULT_TZ,
        environ: Optional[Mapping[str, str]] = None,
        clock_fn: Optional[Callable[[], str]] = None,
        *,
        scope: str = "",
    ) -> None:
        """Bind Paths, optional host scope, idle cap, format, tz, and env."""
        super().__init__(
            paths=paths,
            host=host or scope,
            default_privacy_tier=default_privacy_tier,
            day_format=day_format,
            tz=tz,
            environ=environ,
            clock_fn=clock_fn,
        )
        self.idle_cap_sec: float = max(1.0, float(idle_cap_sec))

    def tier1Store(self) -> Tier1Store:
        """Return a Tier1Store bound to qs/data/stream_cas/emacs."""
        return Tier1Store(
            self.streamCasDir(),
            granularity=Tier1Store.DEFAULT_GRANULARITY,
            clock_fn=self._clock_fn,
        )

    def timelineStore(
        self,
        host: str = "",
        idle_cap_sec: Optional[float] = None,
        day_format: Optional[str] = None,
    ) -> TimelineStore:
        """Return a TimelineStore bound to qs/data/stream/emacs/<host>/."""
        eff_host = str(host or self.host or "local").strip() or "local"
        return TimelineStore(
            paths=self.paths,
            scope=eff_host,
            default_privacy_tier=self.default_privacy_tier,
            day_ledger=self.dayLedger(scope=eff_host),
            idle_cap_sec=(
                self.idle_cap_sec if idle_cap_sec is None else float(idle_cap_sec)
            ),
            day_format=(
                self.day_format if day_format is None else str(day_format)
            ),
            clock_fn=self._clock_fn,
        )

    def _rawIngestKwargs(
        self, eff_host: str, eff_tz: str, kwargs: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Forward optional session_id filter into Tier1Store.ingestSources."""
        _ = (eff_host, eff_tz)
        return {"session_id": str(kwargs.get("session_id") or "")}

    def _timelineKwargs(self, kwargs: Mapping[str, Any]) -> Dict[str, Any]:
        """Forward idle_cap_sec and day_format into timelineStore()."""
        out = super()._timelineKwargs(kwargs)
        if kwargs.get("idle_cap_sec") is not None:
            out["idle_cap_sec"] = kwargs["idle_cap_sec"]
        return out

    def _upsertKwargs(self, kwargs: Mapping[str, Any]) -> Dict[str, Any]:
        """Forward idle_cap_sec, day_format, and reset into upsertRecords()."""
        out = super()._upsertKwargs(kwargs)
        if kwargs.get("idle_cap_sec") is not None:
            out["idle_cap_sec"] = kwargs["idle_cap_sec"]
        return out

    def _aggregateStats(
        self,
        per_host: Mapping[str, Mapping[str, Any]],
        host_filter: str = "",
    ) -> Dict[str, Any]:
        """Merge top_projects and top_modes dwell totals across host scopes."""
        agg = super()._aggregateStats(per_host, host_filter=host_filter)
        projs: Dict[str, float] = {}
        modes: Dict[str, float] = {}
        for st in per_host.values():
            for row in st.get("top_projects") or ():
                key = str(row.get("project") or "")
                if key:
                    projs[key] = round(projs.get(key, 0.0) + float(row.get("dwell_sec") or 0.0), 3)
            for row in st.get("top_modes") or ():
                key = str(row.get("major_mode") or "")
                if key:
                    modes[key] = round(modes.get(key, 0.0) + float(row.get("dwell_sec") or 0.0), 3)
        agg["top_projects"] = [
            {"project": k, "dwell_sec": v}
            for k, v in sorted(projs.items(), key=lambda p: (-p[1], p[0]))[:10]
        ]
        agg["top_modes"] = [
            {"major_mode": k, "dwell_sec": v}
            for k, v in sorted(modes.items(), key=lambda p: (-p[1], p[0]))[:10]
        ]
        return agg

    def search(
        self,
        pattern: Optional[str] = None,
        project: Optional[str] = None,
        major_mode: Optional[str] = None,
        host: Optional[str] = None,
        category: Optional[str] = None,
        intervals_only: bool = False,
        since_ymd: Optional[str] = None,
        until_ymd: Optional[str] = None,
        ignore_case: bool = True,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Search emacs_focus events newest-first across discovered host scopes."""
        scopes = self.discoverHosts(host_filter=str(host or ""))
        cap = max(1, int(limit))
        scanned_days = 0
        total_matched = 0
        all_hits: List[Dict[str, Any]] = []
        for h_name in scopes:
            res = self.timelineStore(h_name).search(
                pattern=pattern,
                project=project,
                major_mode=major_mode,
                host=host,
                category=category,
                intervals_only=intervals_only,
                since_ymd=since_ymd,
                until_ymd=until_ymd,
                ignore_case=ignore_case,
                limit=cap,
            )
            scanned_days += int(res.get("scanned_days") or 0)
            total_matched += int(res.get("total_matched") or 0)
            all_hits.extend(res.get("matches") or ())
        all_hits.sort(
            key=lambda m: (
                int(m.get("start_epoch_ms") or 0),
                str(m.get("event_id") or ""),
            ),
            reverse=True,
        )
        sliced = all_hits[:cap]
        return {
            "stream": self.streamName(),
            "scope_kind": self.SCOPE_KIND,
            "hosts": scopes,
            "pattern": pattern or "",
            "scanned_days": scanned_days,
            "total_matched": total_matched,
            "returned": len(sliced),
            "matches": sliced,
        }

    def ingest(
        self,
        sources: Optional[Sequence[Any]] = None,
        host: str = "",
        session_id: str = "",
        tz: Optional[str] = None,
        idle_cap_sec: Optional[float] = None,
        day_format: Optional[str] = None,
        force_rescan: bool = False,
        from_scratch: bool = False,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Run single-pass Tier-1 pack-shard ingest and per-host Tier-2 update."""
        return super().ingest(
            sources=sources,
            host=host,
            tz=tz,
            day_format=day_format,
            force_rescan=force_rescan,
            from_scratch=from_scratch,
            dry_run=dry_run,
            progress=progress,
            session_id=session_id,
            idle_cap_sec=idle_cap_sec,
        )
