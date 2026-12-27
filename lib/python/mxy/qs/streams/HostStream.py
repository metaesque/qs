"""Abstract host-scoped mxy.qs.Stream base partitioning Tier-2 ledgers by host."""

import os
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from .BaseTimelineStore import BaseTimelineStore
from .HostLayout import HostLayout
from mxy import qs  # Stream


class HostStream(qs.Stream):
    """Shared base for host-scoped streams under qs/data/stream/<stream>/<host>/."""

    STREAM_NAME: str = "host"
    SCOPE_KIND: str = qs.Stream.SCOPE_HOST
    ENV_LOG_DIR: str = ""
    DEFAULT_TZ: str = HostLayout.DEFAULT_TZ
    DEFAULT_DAY_FORMAT: str = BaseTimelineStore.FMT_PBL_GZ

    def __init__(
        self,
        paths: Optional[Any] = None,
        host: str = "",
        default_privacy_tier: str = "private",
        day_format: Optional[str] = None,
        tz: str = DEFAULT_TZ,
        environ: Optional[Mapping[str, str]] = None,
        clock_fn: Optional[Callable[[], str]] = None,
        *,
        scope: str = "",
    ) -> None:
        """Bind Paths, optional host scope, day format, timezone, env, and clock."""
        eff_host = str(host or scope or "").strip()
        super().__init__(
            paths=paths,
            account="",
            default_privacy_tier=default_privacy_tier,
            scope=eff_host,
        )
        self.host: str = eff_host
        self.day_format: str = str(day_format or self.DEFAULT_DAY_FORMAT).strip()
        self.tz: str = str(tz or self.DEFAULT_TZ).strip() or self.DEFAULT_TZ
        self._environ: Mapping[str, str] = (
            environ if environ is not None else os.environ
        )
        self._clock_fn: Optional[Callable[[], str]] = clock_fn

    def tier1Store(self) -> Any:
        """Return stream Tier-1 store; subclasses must override."""
        raise NotImplementedError("HostStream subclass must implement tier1Store().")

    def timelineStore(self, host: str, **kwargs: Any) -> Any:
        """Return Tier-2 TimelineStore bound to one host scope; subclasses override."""
        _ = (host, kwargs)
        raise NotImplementedError("HostStream subclass must implement timelineStore().")

    def defaultSources(self) -> List[Path]:
        """Resolve default raw sources from ENV_LOG_DIR or paths.rawHostDir()."""
        if self.ENV_LOG_DIR:
            env_raw = str(self._environ.get(self.ENV_LOG_DIR) or "").strip()
            if env_raw:
                out = [
                    Path(part.strip()).expanduser()
                    for part in env_raw.split(os.pathsep)
                    if part.strip()
                ]
                if out:
                    return out
        return [self.rawHostDir()]

    def resolveSources(
        self, sources: Optional[Sequence[str | Path]] = None
    ) -> List[Path]:
        """Return explicit source paths or fall back to defaultSources()."""
        if sources:
            return [Path(s).expanduser() for s in sources if str(s).strip()]
        return self.defaultSources()

    def discoverHosts(self, host_filter: str = "") -> List[str]:
        """List discovered Tier-2 host scopes filtered by optional host name."""
        scopes = self.paths.streamScopes(self.streamName())
        filt = str(host_filter or self.host or "").strip().lower()
        if not filt:
            return scopes
        return [h for h in scopes if h.lower() == filt]

    def _rawIngestKwargs(
        self, eff_host: str, eff_tz: str, kwargs: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Build extra keyword arguments forwarded to tier1Store().ingestSources."""
        _ = (eff_host, eff_tz, kwargs)
        return {}

    def _timelineKwargs(self, kwargs: Mapping[str, Any]) -> Dict[str, Any]:
        """Build extra keyword arguments forwarded to timelineStore(host)."""
        out: Dict[str, Any] = {}
        if kwargs.get("day_format") is not None:
            out["day_format"] = kwargs["day_format"]
        return out

    def _upsertKwargs(self, kwargs: Mapping[str, Any]) -> Dict[str, Any]:
        """Build extra keyword arguments forwarded to timelineStore.upsertRecords."""
        out: Dict[str, Any] = {"reset": bool(kwargs.get("from_scratch", False))}
        if kwargs.get("day_format") is not None:
            out["day_format"] = kwargs["day_format"]
        return out

    def _statsKwargs(self, kwargs: Mapping[str, Any]) -> Dict[str, Any]:
        """Build extra filter kwargs forwarded to Tier-1/Tier-2 stats calls."""
        _ = kwargs
        return {}

    @staticmethod
    def _recordHost(rec: Mapping[str, Any], fallback: str = "") -> str:
        """Extract canonical non-empty host scope from one Tier-1 record."""
        return str(rec.get("host") or fallback or "local").strip() or "local"

    def getRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Discover and ingest per-host raw logs into Tier-1 pack shards."""
        sources = self.resolveSources(kwargs.get("sources"))
        eff_host = str(kwargs.get("host") or self.host or "").strip()
        eff_tz = str(kwargs.get("tz") or self.tz or self.DEFAULT_TZ).strip()
        HostLayout.resolveZone(eff_tz)
        t1 = self.tier1Store()
        extra = self._rawIngestKwargs(eff_host, eff_tz, kwargs)
        res = t1.ingestSources(
            sources,
            host=eff_host,
            tz=eff_tz,
            force_rescan=bool(kwargs.get("force_rescan", False)),
            dry_run=bool(kwargs.get("dry_run", False)),
            collect_records=bool(kwargs.get("collect_records", False)),
            progress=kwargs.get("progress"),
            **extra,
        )
        res["sources"] = [str(p) for p in sources]
        return res

    def _summarizeSplit(
        self, per_host: Mapping[str, Mapping[str, Any]]
    ) -> Dict[str, Any]:
        """Roll up per-host upsert summaries into a unified splitRaw result."""
        hosts = sorted(per_host.keys())
        written: List[str] = []
        sums: Dict[str, int] = {"days_updated": 0}
        for res in per_host.values():
            for raw_p in res.get("written_paths") or ():
                written.append(str(raw_p))
            for k, v in res.items():
                if isinstance(v, int) and not isinstance(v, bool):
                    sums[k] = sums.get(k, 0) + v
        return {
            **sums,
            "stream": self.streamName(),
            "scope_kind": self.SCOPE_KIND,
            "hosts": hosts,
            "per_host": dict(per_host),
            "written_paths": list(dict.fromkeys(written)),
        }

    def splitRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Partition Tier-1 records strictly by host under stream/<stream>/<host>/."""
        host_filt = str(kwargs.get("host") or self.host or "").strip()
        filt_low = host_filt.lower()
        records: Iterable[Mapping[str, Any]] = (
            kwargs["records"]
            if kwargs.get("records") is not None
            else self.tier1Store().iterRecords()
        )
        by_host: Dict[str, List[Mapping[str, Any]]] = {}
        for rec in records:
            rec_host = self._recordHost(rec, host_filt)
            if filt_low and rec_host.lower() != filt_low:
                continue
            by_host.setdefault(rec_host, []).append(rec)

        t2_kw = self._timelineKwargs(kwargs)
        up_kw = self._upsertKwargs(kwargs)
        per_host: Dict[str, Dict[str, Any]] = {}
        for h_name in sorted(by_host.keys()):
            t2 = self.timelineStore(h_name, **t2_kw)
            per_host[h_name] = t2.upsertRecords(by_host[h_name], **up_kw)
        return self._summarizeSplit(per_host)

    def _aggregateStats(
        self,
        per_host: Mapping[str, Mapping[str, Any]],
        host_filter: str = "",
    ) -> Dict[str, Any]:
        """Aggregate per-host Tier-2 stats dictionaries into a unified summary."""
        hosts = sorted(per_host.keys())
        firsts = [str(s["first_day_ymd"]) for s in per_host.values() if s.get("first_day_ymd")]
        lasts = [str(s["last_day_ymd"]) for s in per_host.values() if s.get("last_day_ymd")]
        fmts = {"pbl.gz": 0, "pbl": 0, "jsonl": 0}
        sums: Dict[str, Any] = {}
        for st in per_host.values():
            df = st.get("day_formats")
            if isinstance(df, Mapping):
                for k in fmts:
                    fmts[k] += int(df.get(k) or 0)
            for k, v in st.items():
                if k == "schema_version" or isinstance(v, bool):
                    continue
                if isinstance(v, int):
                    sums[k] = int(sums.get(k, 0)) + v
                elif isinstance(v, float):
                    sums[k] = round(float(sums.get(k, 0.0)) + v, 3)
        out: Dict[str, Any] = {
            **sums,
            "stream": self.streamName(),
            "scope_kind": self.SCOPE_KIND,
            "hosts": hosts,
            "day_count": int(sums.get("day_count", 0)),
            "first_day_ymd": min(firsts) if firsts else "",
            "last_day_ymd": max(lasts) if lasts else "",
            "day_formats": fmts,
            "per_host": dict(per_host),
        }
        if host_filter:
            out["host_filter"] = host_filter
        return out

    def cleanRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Audit Tier-1 shards and aggregate Tier-2 stats across host scopes."""
        host_filt = str(kwargs.get("host") or self.host or "").strip()
        extra = self._statsKwargs(kwargs)
        t1_stats = self.tier1Store().stats(host=host_filt or None, **extra)
        scopes = self.discoverHosts(host_filter=host_filt)
        per_host: Dict[str, Dict[str, Any]] = {}
        for h_name in scopes:
            t2 = self.timelineStore(h_name)
            per_host[h_name] = t2.stats(**extra)
        t2_agg = self._aggregateStats(per_host, host_filter=host_filt)
        day_count = int(t2_agg.get("day_count") or 0)
        item_count = int(
            t2_agg.get("event_count")
            or t2_agg.get("command_count")
            or t2_agg.get("record_count")
            or 0
        )
        return {
            "stream": self.streamName(),
            "scope_kind": self.SCOPE_KIND,
            "hosts": scopes,
            "host_filter": host_filt,
            "ready": bool(day_count > 0 and item_count > 0),
            "tier1": t1_stats,
            "tier2": t2_agg,
        }

    def _collectReceipts(
        self, t1: Any, inter: Mapping[str, Any], dry_run: bool
    ) -> List[str]:
        """Collect deduplicated workspace-relative Output receipt paths."""
        if dry_run:
            return []
        rels: List[str] = []
        if t1.watermarksPath().is_file():
            rels.append(self.paths.lexicalRel(t1.watermarksPath()))
        t1_idx = t1.root_dir / "index.jsonl"
        if t1_idx.is_file():
            rels.append(self.paths.lexicalRel(t1_idx))
        for h_name in inter.get("hosts") or ():
            idx_p = self.timelineStore(str(h_name)).indexPath()
            if idx_p.is_file():
                rels.append(self.paths.lexicalRel(idx_p))
        for raw_p in inter.get("written_paths") or ():
            rels.append(self.paths.lexicalRel(Path(raw_p)))
        return list(dict.fromkeys(rels))

    def ingest(
        self,
        sources: Optional[Sequence[str | Path]] = None,
        host: str = "",
        tz: Optional[str] = None,
        day_format: Optional[str] = None,
        force_rescan: bool = False,
        from_scratch: bool = False,
        dry_run: bool = False,
        progress: Any = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Run single-pass Tier-1 ingest and per-host Tier-2 timeline update."""
        eff_host = str(host or self.host or "").strip()
        eff_tz = str(tz or self.tz or self.DEFAULT_TZ).strip() or self.DEFAULT_TZ
        raw = self.getRaw(
            sources=sources,
            host=eff_host,
            tz=eff_tz,
            force_rescan=bool(force_rescan or from_scratch),
            dry_run=dry_run,
            collect_records=True,
            progress=progress,
            **kwargs,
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
            novel_hosts = sorted({self._recordHost(r, eff_host) for r in novel_recs})
            missing_idx = [
                h for h in novel_hosts if self.timelineStore(h).loadIndex() is None
            ]
            t1_total = int((raw.get("tier1_stats") or {}).get("record_count") or 0)
            needs_full = bool(
                from_scratch
                or missing_idx
                or (not self.discoverHosts(eff_host) and t1_total > 0)
            )
            feed: Any = t1.iterRecords() if needs_full else novel_recs
            inter = self.splitRaw(
                records=feed,
                host=eff_host,
                day_format=day_format,
                from_scratch=from_scratch,
                **kwargs,
            )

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
