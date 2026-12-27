"""Concrete HostStream implementation for distilled hostmon episode JSONL files."""

import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional

from .EpisodeReader import EpisodeReader
from .Tier1Store import Tier1Store
from .TimelineStore import TimelineStore
from mxy.qs import streams  # HostStream


class HostmonStream(streams.HostStream):
    """Orchestrates hostmon Tier-1 pack shards and Tier-2 QsEvent timelines."""

    STREAM_NAME: str = "hostmon"
    ENV_LOG_DIR: str = "WMC_HOSTMON_EPISODES_DIR"
    DEFAULT_TZ: str = EpisodeReader.DEFAULT_TZ
    DEFAULT_DAY_FORMAT: str = TimelineStore.DEFAULT_DAY_FORMAT

    def __init__(
        self,
        paths: Optional[Any] = None,
        host: str = "",
        default_privacy_tier: str = "private",
        day_format: str = DEFAULT_DAY_FORMAT,
        tz: str = DEFAULT_TZ,
        environ: Optional[Mapping[str, str]] = None,
        clock_fn: Optional[Callable[[], str]] = None,
        *,
        scope: str = "",
    ) -> None:
        """Bind Paths, optional host scope, day format, timezone, env, and clock."""
        super().__init__(
            paths=paths,
            host=host or scope,
            default_privacy_tier=default_privacy_tier,
            day_format=day_format,
            tz=tz,
            environ=environ,
            clock_fn=clock_fn,
        )

    @staticmethod
    def _recordHost(rec: Mapping[str, Any], fallback: str = "") -> str:
        """Extract normalized non-empty host scope from one Tier-1 episode."""
        return EpisodeReader.normHost(
            rec.get("host") or fallback or EpisodeReader.DEFAULT_HOST,
            fallback=EpisodeReader.DEFAULT_HOST,
        )

    def defaultSources(self) -> List[Path]:
        """Resolve env override, raw/hostmon, or sibling node/data/episodes."""
        env_raw = str(self._environ.get(self.ENV_LOG_DIR) or "").strip()
        if env_raw:
            out = [
                Path(part.strip()).expanduser()
                for part in env_raw.split(os.pathsep)
                if part.strip()
            ]
            if out:
                return out

        raw_dir = self.paths.rawDir(self.STREAM_NAME)
        sibling_dir = self.paths.projects_root / "node" / "data" / "episodes"
        found: List[Path] = []
        for cand in (raw_dir, sibling_dir):
            if cand.exists():
                found.append(cand)
        return found if found else [raw_dir]

    def tier1Store(self) -> Tier1Store:
        """Return Tier1Store bound to qs/data/stream_cas/hostmon."""
        return Tier1Store(
            self.streamCasDir(),
            granularity=Tier1Store.DEFAULT_GRANULARITY,
            clock_fn=self._clock_fn,
        )

    def timelineStore(
        self,
        host: str = "",
        day_format: Optional[str] = None,
    ) -> TimelineStore:
        """Return TimelineStore bound to qs/data/stream/hostmon/<host>/."""
        eff_host = EpisodeReader.normHost(
            host or self.host or EpisodeReader.DEFAULT_HOST,
            fallback=EpisodeReader.DEFAULT_HOST,
        )
        return TimelineStore(
            paths=self.paths,
            scope=eff_host,
            default_privacy_tier=self.default_privacy_tier,
            day_ledger=self.dayLedger(scope=eff_host),
            day_format=(
                self.day_format if day_format is None else str(day_format)
            ),
            clock_fn=self._clock_fn,
        )

    def _aggregateStats(
        self,
        per_host: Mapping[str, Mapping[str, Any]],
        host_filter: str = "",
    ) -> Dict[str, Any]:
        """Merge by_kind, top_apps, and security_events across host scopes."""
        agg = super()._aggregateStats(per_host, host_filter=host_filter)
        by_kind: Dict[str, int] = {}
        app_dwell: Dict[str, float] = {}
        sec_total = 0
        for st in per_host.values():
            sec_total += int(st.get("security_events") or 0)
            for k, cnt in (st.get("by_kind") or {}).items():
                key = str(k)
                by_kind[key] = by_kind.get(key, 0) + int(cnt or 0)
            for row in st.get("top_apps") or ():
                app = str(row.get("app") or "").strip()
                if app:
                    app_dwell[app] = round(
                        app_dwell.get(app, 0.0)
                        + float(row.get("duration_sec") or 0.0),
                        3,
                    )
        agg["by_kind"] = {k: by_kind[k] for k in sorted(by_kind.keys())}
        agg["top_apps"] = [
            {"app": app, "duration_sec": dur}
            for app, dur in sorted(app_dwell.items(), key=lambda p: (-p[1], p[0]))[:10]
        ]
        agg["security_events"] = sec_total
        return agg

    def search(
        self,
        pattern: Optional[str] = None,
        kind: Optional[str] = None,
        host: Optional[str] = None,
        min_duration: Optional[float] = None,
        since_ymd: Optional[str] = None,
        until_ymd: Optional[str] = None,
        ignore_case: bool = True,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Search hostmon QsEvents newest-first across discovered host scopes."""
        scopes = self.discoverHosts(host_filter=str(host or ""))
        cap = max(1, int(limit))
        scanned_days = 0
        total_matched = 0
        all_hits: List[Dict[str, Any]] = []
        for h_name in scopes:
            res = self.timelineStore(h_name).search(
                pattern=pattern,
                kind=kind,
                host=host,
                min_duration=min_duration,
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
