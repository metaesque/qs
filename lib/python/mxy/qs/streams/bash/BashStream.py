"""Concrete HostStream implementation for per-host MetaQS v1/v2 Bash logs."""

from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from .Tier1Store import Tier1Store
from .TimelineStore import TimelineStore
from mxy.qs import streams  # HostLayout, HostStream


class BashStream(streams.HostStream):
    """Orchestrates per-host Bash Tier-1 pack shards and Tier-2 QsEvent timelines."""

    STREAM_NAME = "bash"
    ENV_LOG_DIR = "WMC_BASH_HISTORY_DIR"
    ENV_HISTORY_DIR = ENV_LOG_DIR
    DEFAULT_DAY_FORMAT = TimelineStore.DEFAULT_DAY_FORMAT

    def __init__(
        self,
        paths: Optional[Any] = None,
        host: str = "",
        default_privacy_tier: str = "private",
        gap_minutes: float = TimelineStore.DEFAULT_GAP_MINUTES,
        day_format: str = TimelineStore.DEFAULT_DAY_FORMAT,
        tz: str = streams.HostLayout.DEFAULT_TZ,
        environ: Optional[Mapping[str, str]] = None,
        clock_fn: Optional[Callable[[], str]] = None,
        *,
        scope: str = "",
    ) -> None:
        """Bind Paths, optional host scope, gap, day format, timezone, and env."""
        super().__init__(
            paths=paths,
            host=host or scope,
            default_privacy_tier=default_privacy_tier,
            day_format=day_format,
            tz=tz,
            environ=environ,
            clock_fn=clock_fn,
        )
        self.gap_minutes: float = max(0.1, float(gap_minutes))

    def tier1Store(self) -> Tier1Store:
        """Return a Tier1Store bound to qs/data/stream_cas/bash."""
        return Tier1Store(
            self.streamCasDir(),
            granularity=Tier1Store.DEFAULT_GRANULARITY,
            clock_fn=self._clock_fn,
        )

    def timelineStore(
        self,
        host: str = "",
        gap_minutes: Optional[float] = None,
        day_format: Optional[str] = None,
    ) -> TimelineStore:
        """Return a TimelineStore bound to qs/data/stream/bash/<host>/."""
        eff_host = str(host or self.host or "local").strip() or "local"
        return TimelineStore(
            paths=self.paths,
            scope=eff_host,
            default_privacy_tier=self.default_privacy_tier,
            day_ledger=self.dayLedger(scope=eff_host),
            gap_minutes=(
                self.gap_minutes if gap_minutes is None else float(gap_minutes)
            ),
            day_format=(
                self.day_format if day_format is None else str(day_format)
            ),
            clock_fn=self._clock_fn,
        )

    def _rawIngestKwargs(
        self, eff_host: str, eff_tz: str, kwargs: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Forward shell/terminal filter into Tier1Store.ingestSources."""
        _ = (eff_host, eff_tz)
        return {"shell": str(kwargs.get("shell") or kwargs.get("terminal") or "")}

    def _timelineKwargs(self, kwargs: Mapping[str, Any]) -> Dict[str, Any]:
        """Forward gap_minutes and day_format into timelineStore()."""
        out = super()._timelineKwargs(kwargs)
        if kwargs.get("gap_minutes") is not None:
            out["gap_minutes"] = kwargs["gap_minutes"]
        return out

    def _upsertKwargs(self, kwargs: Mapping[str, Any]) -> Dict[str, Any]:
        """Forward gap_minutes, day_format, and reset into upsertRecords()."""
        out = super()._upsertKwargs(kwargs)
        if kwargs.get("gap_minutes") is not None:
            out["gap_minutes"] = kwargs["gap_minutes"]
        return out

    def _statsKwargs(self, kwargs: Mapping[str, Any]) -> Dict[str, Any]:
        """Forward optional shell/terminal filter into Tier-1/Tier-2 stats()."""
        eff_shell = str(kwargs.get("shell") or kwargs.get("terminal") or "").strip()
        return {"shell": eff_shell} if eff_shell else {}

    def _aggregateStats(
        self,
        per_host: Mapping[str, Mapping[str, Any]],
        host_filter: str = "",
    ) -> Dict[str, Any]:
        """Merge top_verbs, top_shells, and categories across host scopes."""
        agg = super()._aggregateStats(per_host, host_filter=host_filter)
        verbs: Dict[str, int] = {}
        shells: Dict[str, int] = {}
        cats: Dict[str, int] = {}
        for st in per_host.values():
            for row in st.get("top_verbs") or ():
                v = str(row.get("verb") or "")
                if v:
                    verbs[v] = verbs.get(v, 0) + int(row.get("count") or 0)
            for row in st.get("top_shells") or st.get("top_terminals") or ():
                s = str(row.get("shell") or row.get("terminal") or "")
                if s:
                    shells[s] = shells.get(s, 0) + int(row.get("count") or 0)
            for k, val in (st.get("categories") or {}).items():
                cats[str(k)] = cats.get(str(k), 0) + int(val or 0)
        ranked_shells = sorted(shells.items(), key=lambda p: (-p[1], p[0]))[:15]
        agg["top_verbs"] = [
            {"verb": k, "count": v}
            for k, v in sorted(verbs.items(), key=lambda p: (-p[1], p[0]))[:15]
        ]
        agg["top_shells"] = [{"shell": k, "count": v} for k, v in ranked_shells]
        agg["top_terminals"] = [{"terminal": k, "count": v} for k, v in ranked_shells]
        agg["categories"] = dict(sorted(cats.items(), key=lambda p: (-p[1], p[0])))
        return agg

    def cleanRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Audit Tier-1 pack shards and aggregate Tier-2 stats across hosts."""
        res = super().cleanRaw(**kwargs)
        res["shell_filter"] = str(
            kwargs.get("shell") or kwargs.get("terminal") or ""
        ).strip()
        return res

    def search(
        self,
        pattern: Optional[str] = None,
        shell: Optional[str] = None,
        terminal: Optional[str] = None,
        host: Optional[str] = None,
        verb: Optional[str] = None,
        category: Optional[str] = None,
        failed_only: bool = False,
        since_ymd: Optional[str] = None,
        until_ymd: Optional[str] = None,
        ignore_case: bool = True,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Search bash_command events newest-first across discovered host scopes."""
        scopes = self.discoverHosts(host_filter=str(host or ""))
        eff_shell = shell or terminal
        cap = max(1, int(limit))
        scanned_days = 0
        total_matched = 0
        all_hits: List[Dict[str, Any]] = []
        for h_name in scopes:
            res = self.timelineStore(h_name).search(
                pattern=pattern,
                shell=eff_shell,
                host=host,
                verb=verb,
                category=category,
                failed_only=failed_only,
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
        shell: str = "",
        terminal: str = "",
        tz: Optional[str] = None,
        gap_minutes: Optional[float] = None,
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
            shell=str(shell or terminal or ""),
            gap_minutes=gap_minutes,
        )
