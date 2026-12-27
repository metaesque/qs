"""Concrete HostStream implementation for WMH Python VLC wrapper logs."""

import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from .Tier1Store import Tier1Store
from .TimelineStore import TimelineStore
from .VlcLogReader import VlcLogReader
from mxy.qs import streams  # HostStream


class VlcStream(streams.HostStream):
    """Orchestrates VLC Tier-1 pack shards and Tier-2 watch session ledgers."""

    STREAM_NAME = "vlc"
    ENV_LOG_DIR = "WMC_VLC_LOG_DIR"
    DEFAULT_SCOPE = TimelineStore.DEFAULT_SCOPE
    DEFAULT_TZ = VlcLogReader.DEFAULT_LEGACY_TZ
    DEFAULT_DAY_FORMAT = TimelineStore.DEFAULT_DAY_FORMAT

    def __init__(
        self,
        paths: Optional[Any] = None,
        host: str = "",
        default_privacy_tier: str = "private",
        idle_cap_sec: float = TimelineStore.DEFAULT_IDLE_CAP_SEC,
        day_format: str = DEFAULT_DAY_FORMAT,
        tz: str = DEFAULT_TZ,
        environ: Optional[Mapping[str, str]] = None,
        clock_fn: Optional[Callable[[], str]] = None,
        *,
        scope: str = "",
        legacy_tz: str = "",
    ) -> None:
        """Bind Paths, optional host scope, idle cap, format, legacy_tz, env."""
        eff_tz = str(legacy_tz or tz or self.DEFAULT_TZ).strip() or self.DEFAULT_TZ
        super().__init__(
            paths=paths,
            host=host or scope,
            default_privacy_tier=default_privacy_tier,
            day_format=day_format,
            tz=eff_tz,
            environ=environ,
            clock_fn=clock_fn,
        )
        self.idle_cap_sec: float = max(1.0, float(idle_cap_sec))

    @staticmethod
    def _recordHost(rec: Mapping[str, Any], fallback: str = "") -> str:
        """Extract canonical non-empty host scope defaulting to 'default'."""
        return (
            str(rec.get("host") or fallback or TimelineStore.DEFAULT_SCOPE).strip()
            or TimelineStore.DEFAULT_SCOPE
        )

    def defaultSources(self) -> List[Path]:
        """Resolve ENV_LOG_DIR or qs/data/raw/vlc without creating directories."""
        env_raw = str(self._environ.get(self.ENV_LOG_DIR) or "").strip()
        if env_raw:
            out = [
                Path(part.strip()).expanduser()
                for part in env_raw.split(os.pathsep)
                if part.strip()
            ]
            if out:
                return out
        return [self.paths.rawDir(self.STREAM_NAME)]

    def tier1Store(self) -> Tier1Store:
        """Return a Tier1Store bound to qs/data/stream_cas/vlc."""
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
        """Return a TimelineStore bound to qs/data/stream/vlc/<host>/."""
        eff_host = (
            str(host or self.host or self.DEFAULT_SCOPE).strip()
            or self.DEFAULT_SCOPE
        )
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
        """Forward legacy_tz and tz_overrides into Tier1Store.ingestSources."""
        _ = eff_host
        return {
            "legacy_tz": str(kwargs.get("legacy_tz") or eff_tz),
            "tz_overrides": kwargs.get("tz_overrides"),
        }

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

    def getRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Ingest vlc.log[.gz] into Tier-1 shards honoring legacy_tz override."""
        merged = dict(kwargs)
        if merged.get("legacy_tz") and not merged.get("tz"):
            merged["tz"] = str(merged["legacy_tz"])
        return super().getRaw(**merged)

    def _aggregateStats(
        self,
        per_host: Mapping[str, Mapping[str, Any]],
        host_filter: str = "",
    ) -> Dict[str, Any]:
        """Merge top_media, top_dirs, and weighted completion across hosts."""
        agg = super()._aggregateStats(per_host, host_filter=host_filter)
        media: Dict[str, float] = {}
        dirs: Dict[str, float] = {}
        weighted_comp = 0.0
        total_sess = 0
        for st in per_host.values():
            s_cnt = int(st.get("session_count") or 0)
            if s_cnt > 0:
                weighted_comp += float(st.get("avg_completion") or 0.0) * s_cnt
                total_sess += s_cnt
            for row in st.get("top_media") or ():
                key = str(row.get("media") or "")
                if key:
                    media[key] = round(
                        media.get(key, 0.0) + float(row.get("dwell_sec") or 0.0), 3
                    )
            for row in st.get("top_dirs") or ():
                key = str(row.get("media_dir") or "")
                if key:
                    dirs[key] = round(
                        dirs.get(key, 0.0) + float(row.get("dwell_sec") or 0.0), 3
                    )
        agg["avg_completion"] = (
            round(weighted_comp / total_sess, 4) if total_sess > 0 else 0.0
        )
        agg["top_media"] = [
            {"media": k, "dwell_sec": v}
            for k, v in sorted(media.items(), key=lambda p: (-p[1], p[0]))[:10]
        ]
        agg["top_dirs"] = [
            {"media_dir": k, "dwell_sec": v}
            for k, v in sorted(dirs.items(), key=lambda p: (-p[1], p[0]))[:10]
        ]
        return agg

    def search(
        self,
        pattern: Optional[str] = None,
        media: Optional[str] = None,
        min_dwell: Optional[float] = None,
        event_kind: Optional[str] = None,
        host: Optional[str] = None,
        since_ymd: Optional[str] = None,
        until_ymd: Optional[str] = None,
        ignore_case: bool = True,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Search VLC watch sessions and actions newest-first across scopes."""
        scopes = self.discoverHosts(host_filter=str(host or ""))
        cap = max(1, int(limit))
        scanned_days = 0
        total_matched = 0
        all_hits: List[Dict[str, Any]] = []
        for h_name in scopes:
            res = self.timelineStore(h_name).search(
                pattern=pattern,
                media=media,
                min_dwell=min_dwell,
                event_kind=event_kind,
                host=host,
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
        tz: Optional[str] = None,
        legacy_tz: Optional[str] = None,
        tz_overrides: Optional[Mapping[str, str]] = None,
        idle_cap_sec: Optional[float] = None,
        day_format: Optional[str] = None,
        force_rescan: bool = False,
        from_scratch: bool = False,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Run Tier-1 ingest and full-state Tier-2 re-synthesis on novel lines."""
        eff_host = str(host or self.host or "").strip()
        eff_tz = str(legacy_tz or tz or self.tz or self.DEFAULT_TZ).strip()
        eff_tz = eff_tz or self.DEFAULT_TZ
        raw = self.getRaw(
            sources=sources,
            host=eff_host,
            tz=eff_tz,
            legacy_tz=eff_tz,
            tz_overrides=tz_overrides,
            force_rescan=bool(force_rescan or from_scratch),
            dry_run=dry_run,
            collect_records=True,
            progress=progress,
        )
        novel_recs = list(raw.pop("novel_records", None) or ())
        t1 = self.tier1Store()
        if dry_run:
            dry_hosts = sorted({self._recordHost(r, eff_host) for r in novel_recs})
            inter: Dict[str, Any] = {
                "stream": self.streamName(),
                "scope_kind": self.SCOPE_KIND,
                "hosts": dry_hosts,
                "days_updated": 0,
                "records_added": len(novel_recs),
                "per_host": {},
                "written_paths": [],
            }
        else:
            t1_total = int((raw.get("tier1_stats") or {}).get("record_count") or 0)
            existing_hosts = self.discoverHosts(eff_host)
            novel_hosts = sorted({self._recordHost(r, eff_host) for r in novel_recs})
            missing_idx = [
                h for h in novel_hosts if self.timelineStore(h).loadIndex() is None
            ]
            needs_sync = bool(
                from_scratch
                or novel_recs
                or missing_idx
                or (not existing_hosts and t1_total > 0)
            )
            if needs_sync:
                inter = self.splitRaw(
                    records=t1.iterRecords(),
                    host=eff_host,
                    day_format=day_format,
                    from_scratch=from_scratch,
                    idle_cap_sec=idle_cap_sec,
                )
            else:
                inter = self._summarizeSplit({})
                inter["hosts"] = existing_hosts

        receipts = self._collectReceipts(t1, inter, dry_run=dry_run)
        return {
            "stream": self.streamName(),
            "scope_kind": self.SCOPE_KIND,
            "hosts": list(inter.get("hosts") or ()),
            "tz_assumed": eff_tz,
            "dry_run": bool(dry_run),
            "raw": raw,
            "intermediary": inter,
            "output_rel_paths": receipts,
        }
