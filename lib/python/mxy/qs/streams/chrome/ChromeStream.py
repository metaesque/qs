"""Concrete mxy.qs.Stream for multi-profile qchrome form-feed history logs."""

from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional

from .HistoryReader import HistoryReader
from .Tier1Store import Tier1Store
from .TimelineStore import TimelineStore
from mxy import qs  # Paths, Stream


class ChromeStream(qs.Stream):
    """Orchestrates multi-profile Chrome Tier-1 shards and Tier-2 ledgers."""

    STREAM_NAME = "chrome"
    SCOPE_KIND = qs.Stream.SCOPE_HOST
    DEFAULT_PROFILE = HistoryReader.DEFAULT_PROFILE

    def __init__(
        self,
        paths: Optional[Any] = None,
        profile: str = "",
        default_privacy_tier: str = "private",
        idle_cap_sec: float = TimelineStore.DEFAULT_IDLE_CAP_SEC,
        gap_minutes: float = TimelineStore.DEFAULT_GAP_MINUTES,
        day_format: str = TimelineStore.FMT_BOTH,
        clock_fn: Optional[Callable[[], str]] = None,
        *,
        host: str = "",
        scope: str = "",
    ) -> None:
        """Bind Paths, optional profile filter, dwell settings, and clock."""
        raw_prof = str(profile or host or scope or "").strip()
        eff_prof = HistoryReader.validateProfile(raw_prof) if raw_prof else ""
        super().__init__(
            paths=paths,
            account="",
            default_privacy_tier=default_privacy_tier,
            scope=eff_prof,
        )
        self.profile: str = eff_prof
        self.idle_cap_sec: float = max(1.0, float(idle_cap_sec))
        self.gap_minutes: float = max(0.1, float(gap_minutes))
        self.day_format: str = str(day_format or TimelineStore.FMT_BOTH)
        self._clock_fn: Optional[Callable[[], str]] = clock_fn

    def resolveProfile(self, profile: Optional[str] = None) -> str:
        """Resolve explicit profile argument or bound default profile."""
        raw = str(profile if profile is not None else self.profile).strip()
        return HistoryReader.validateProfile(raw or self.DEFAULT_PROFILE)

    def _optionalProfile(
        self,
        profile: Optional[str] = None,
        host: Optional[str] = None,
    ) -> str:
        """Return validated profile filter or empty string for all profiles."""
        raw = str(profile or host or self.profile or "").strip()
        return HistoryReader.validateProfile(raw) if raw else ""

    def chromeRoot(self, explicit_root: Optional[str | Path] = None) -> Path:
        """Return Tier-0 qs/data/raw/chrome root without creating directories."""
        if explicit_root is not None and str(explicit_root).strip():
            return Path(explicit_root).expanduser()
        return self.paths.rawDir(self.streamName())

    def discoverProfiles(
        self,
        profile_filter: Optional[str] = None,
        chrome_root: Optional[str | Path] = None,
    ) -> List[str]:
        """Return sorted discovered raw and Tier-2 Chrome profile names."""
        filt = self._optionalProfile(profile_filter)
        if filt:
            return [filt]
        raw_profs = HistoryReader.discoverProfiles(self.chromeRoot(chrome_root))
        t2_profs = self.paths.streamScopes(self.streamName())
        return sorted(set(raw_profs) | set(t2_profs))

    def interDir(self, account: Optional[str] = None) -> Path:
        """Return Tier-2 qs/data/stream/chrome/<profile> root directory."""
        eff_prof = self.resolveProfile(account)
        return self.paths.streamDir(self.streamName(), eff_prof)

    def tier1Store(self) -> Tier1Store:
        """Return a Tier1Store bound to qs/data/stream_cas/chrome."""
        return Tier1Store(
            self.streamCasDir(),
            granularity=Tier1Store.DEFAULT_GRANULARITY,
            clock_fn=self._clock_fn,
        )

    def timelineStore(
        self,
        profile: Optional[str] = None,
        idle_cap_sec: Optional[float] = None,
        gap_minutes: Optional[float] = None,
        day_format: Optional[str] = None,
    ) -> TimelineStore:
        """Return a TimelineStore bound to profile and self.dayLedger(profile)."""
        eff_prof = self.resolveProfile(profile)
        return TimelineStore(
            paths=self.paths,
            profile=eff_prof,
            default_privacy_tier=self.default_privacy_tier,
            day_ledger=self.dayLedger(scope=eff_prof),
            idle_cap_sec=(
                self.idle_cap_sec if idle_cap_sec is None else float(idle_cap_sec)
            ),
            gap_minutes=(
                self.gap_minutes if gap_minutes is None else float(gap_minutes)
            ),
            day_format=self.day_format if day_format is None else str(day_format),
            clock_fn=self._clock_fn,
        )

    def getRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Discover and ingest symlinked qchrome log-*.txt dumps into Tier-1."""
        eff_prof = self._optionalProfile(kwargs.get("profile"), kwargs.get("host"))
        explicit = kwargs.get("chrome_root") or kwargs.get("history_path")
        root = self.chromeRoot(explicit)
        t1 = self.tier1Store()
        if explicit is not None and root.is_file() and HistoryReader._isSqliteFile(root):
            return t1.ingestProfile(
                root,
                profile=eff_prof or self.DEFAULT_PROFILE,
                force_rescan=bool(kwargs.get("force_rescan", False)),
                dry_run=bool(kwargs.get("dry_run", False)),
                collect_records=bool(kwargs.get("collect_records", False)),
                progress=kwargs.get("progress"),
            )
        return t1.ingestLogs(
            root,
            profile=eff_prof or None,
            force_rescan=bool(kwargs.get("force_rescan", False)),
            dry_run=bool(kwargs.get("dry_run", False)),
            collect_records=bool(kwargs.get("collect_records", False)),
            progress=kwargs.get("progress"),
        )

    def splitRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Partition Tier-1 Chrome visits per profile into Tier-2 daily ledgers."""
        eff_prof = self._optionalProfile(kwargs.get("profile"), kwargs.get("host"))
        records: Iterable[Mapping[str, Any]] = (
            kwargs["records"]
            if kwargs.get("records") is not None
            else self.tier1Store().iterRecords(profile=eff_prof or None)
        )
        by_prof: Dict[str, List[Mapping[str, Any]]] = {}
        for rec in records:
            p_name = HistoryReader.validateProfile(
                str(rec.get("profile") or eff_prof or self.DEFAULT_PROFILE)
            )
            if eff_prof and p_name.lower() != eff_prof.lower():
                continue
            by_prof.setdefault(p_name, []).append(rec)

        per_prof: Dict[str, Dict[str, Any]] = {}
        written: List[str] = []
        days_upd = visits_add = searches_add = sessions_wr = 0
        for p_name in sorted(by_prof.keys()):
            t2 = self.timelineStore(
                profile=p_name,
                idle_cap_sec=kwargs.get("idle_cap_sec"),
                gap_minutes=kwargs.get("gap_minutes"),
                day_format=kwargs.get("day_format"),
            )
            res = t2.upsertRecords(
                by_prof[p_name],
                idle_cap_sec=kwargs.get("idle_cap_sec"),
                gap_minutes=kwargs.get("gap_minutes"),
                day_format=kwargs.get("day_format"),
                reset=bool(kwargs.get("from_scratch", False)),
            )
            per_prof[p_name] = res
            days_upd += int(res.get("days_updated") or 0)
            visits_add += int(res.get("visits_added") or 0)
            searches_add += int(res.get("searches_added") or 0)
            sessions_wr += int(res.get("sessions_written") or 0)
            written.extend(str(p) for p in (res.get("written_paths") or ()))

        profiles = sorted(per_prof.keys())
        events_add = visits_add + searches_add + sessions_wr
        idx_agg = (
            per_prof[profiles[0]].get("index", {})
            if len(profiles) == 1
            else self._aggregateStats({k: v.get("index") or {} for k, v in per_prof.items()})
        )
        return {
            "stream": self.streamName(),
            "scope_kind": self.SCOPE_KIND,
            "profile": eff_prof or (profiles[0] if len(profiles) == 1 else "all"),
            "profiles": profiles,
            "hosts": profiles,
            "days_updated": days_upd,
            "visits_added": visits_add,
            "searches_added": searches_add,
            "sessions_written": sessions_wr,
            "events_added": events_add,
            "per_profile": per_prof,
            "written_paths": list(dict.fromkeys(written)),
            "index": idx_agg,
        }

    @classmethod
    def _aggregateStats(
        cls, per_profile: Mapping[str, Mapping[str, Any]]
    ) -> Dict[str, Any]:
        """Roll up per-profile Tier-2 index dicts into a unified summary."""
        profiles = sorted(per_profile.keys())
        firsts = [str(s["first_day_ymd"]) for s in per_profile.values() if s.get("first_day_ymd")]
        lasts = [str(s["last_day_ymd"]) for s in per_profile.values() if s.get("last_day_ymd")]
        fmts = {"pbl.gz": 0, "pbl": 0, "jsonl": 0}
        dom_cnt: Counter[str] = Counter()
        query_cnt: Counter[str] = Counter()
        trans_cnt: Counter[str] = Counter()
        sums = {
            "day_count": 0,
            "visit_count": 0,
            "search_count": 0,
            "session_count": 0,
            "native_dwell_count": 0,
            "estimated_dwell_count": 0,
            "capped_count": 0,
            "redacted_visits": 0,
            "auth_chains_collapsed": 0,
            "auth_hops_collapsed": 0,
        }
        total_dwell = 0.0
        for st in per_profile.values():
            df = st.get("day_formats")
            if isinstance(df, Mapping):
                for k in fmts:
                    fmts[k] += int(df.get(k) or 0)
            for k in sums:
                sums[k] += int(st.get(k) or 0)
            total_dwell += float(st.get("total_dwell_sec") or 0.0)
            for d in st.get("top_domains") or ():
                dom_cnt[str(d.get("domain") or "")] += int(d.get("visits") or 0)
            for q in st.get("top_queries") or ():
                query_cnt[str(q.get("query") or "")] += int(q.get("count") or 0)
            for t_k, t_v in (st.get("transitions") or {}).items():
                trans_cnt[str(t_k)] += int(t_v or 0)
        dom_cnt.pop("", None)
        query_cnt.pop("", None)
        return {
            **sums,
            "event_count": sums["visit_count"] + sums["search_count"] + sums["session_count"],
            "total_dwell_sec": round(total_dwell, 3),
            "unique_domains": len(dom_cnt),
            "first_day_ymd": min(firsts) if firsts else "",
            "last_day_ymd": max(lasts) if lasts else "",
            "day_formats": fmts,
            "top_domains": [{"domain": d, "visits": c} for d, c in dom_cnt.most_common(10)],
            "top_queries": [{"query": q, "count": c} for q, c in query_cnt.most_common(10)],
            "transitions": dict(trans_cnt.most_common(10)),
            "profiles": profiles,
        }

    def cleanRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Audit Tier-1 pack shards and Tier-2 stats across Chrome profiles."""
        eff_prof = self._optionalProfile(kwargs.get("profile"), kwargs.get("host"))
        t1_stats = self.tier1Store().stats(profile=eff_prof or None)
        scopes = [eff_prof] if eff_prof else self.paths.streamScopes(self.streamName())
        per_prof = {p: self.timelineStore(profile=p).stats() for p in scopes}
        t2_agg = (
            per_prof[eff_prof]
            if (eff_prof and eff_prof in per_prof)
            else self._aggregateStats(per_prof)
        )
        day_cnt = int(t2_agg.get("day_count") or 0)
        visit_cnt = int(t2_agg.get("visit_count") or 0)
        return {
            "stream": self.streamName(),
            "scope_kind": self.SCOPE_KIND,
            "profile": eff_prof or "all",
            "profiles": scopes,
            "hosts": scopes,
            "ready": bool(day_cnt > 0 and visit_cnt > 0),
            "tier1": t1_stats,
            "tier2": t2_agg,
            "per_profile": per_prof,
        }

    def _collectReceipts(
        self,
        t1: Tier1Store,
        inter: Mapping[str, Any],
        dry_run: bool,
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
        for p_name in inter.get("profiles") or ():
            idx_p = self.timelineStore(profile=str(p_name)).indexPath()
            if idx_p.is_file():
                rels.append(self.paths.lexicalRel(idx_p))
        for raw_p in inter.get("written_paths") or ():
            rels.append(self.paths.lexicalRel(Path(raw_p)))
        return list(dict.fromkeys(rels))

    def ingest(
        self,
        profile: Optional[str] = None,
        history_path: Optional[str | Path] = None,
        chrome_root: Optional[str | Path] = None,
        host: str = "",
        idle_cap_sec: Optional[float] = None,
        gap_minutes: Optional[float] = None,
        day_format: Optional[str] = None,
        force_rescan: bool = False,
        from_scratch: bool = False,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Run single-pass multi-profile Tier-1 ingest and Tier-2 ledger build."""
        eff_prof = self._optionalProfile(profile, host)
        raw = self.getRaw(
            profile=eff_prof or None,
            chrome_root=chrome_root,
            history_path=history_path,
            force_rescan=bool(force_rescan or from_scratch),
            dry_run=dry_run,
            collect_records=True,
            progress=progress,
        )
        novel_recs = list(raw.pop("novel_records", None) or ())
        t1 = self.tier1Store()
        raw_profs = [str(p) for p in (raw.get("profiles") or ())]
        if not raw_profs and raw.get("profile"):
            raw_profs = [str(raw["profile"])]
        seen_profs = sorted(
            set(raw_profs)
            | {str(r.get("profile") or "") for r in novel_recs if r.get("profile")}
            | ({eff_prof} if eff_prof else set())
        )

        if dry_run:
            inter: Dict[str, Any] = {
                "stream": self.streamName(),
                "scope_kind": self.SCOPE_KIND,
                "profile": eff_prof or "all",
                "profiles": seen_profs,
                "hosts": seen_profs,
                "days_updated": 0,
                "visits_added": len(novel_recs),
                "searches_added": 0,
                "sessions_written": 0,
                "events_added": len(novel_recs),
                "per_profile": {},
                "written_paths": [],
                "index": {},
            }
        else:
            missing_idx = [
                p for p in seen_profs if self.timelineStore(profile=p).loadIndex() is None
            ]
            t1_total = int((raw.get("tier1_stats") or {}).get("record_count") or 0)
            needs_full = bool(
                from_scratch
                or missing_idx
                or (not self.paths.streamScopes(self.streamName()) and t1_total > 0)
            )
            feed: Any = t1.iterRecords(profile=eff_prof or None) if needs_full else novel_recs
            inter = self.splitRaw(
                profile=eff_prof or None,
                records=feed,
                idle_cap_sec=idle_cap_sec,
                gap_minutes=gap_minutes,
                day_format=day_format,
                from_scratch=from_scratch,
            )

        receipts = self._collectReceipts(t1, inter, dry_run=dry_run)
        final_profs = list(inter.get("profiles") or seen_profs)
        return {
            "stream": self.streamName(),
            "scope_kind": self.SCOPE_KIND,
            "profile": eff_prof or "all",
            "profiles": final_profs,
            "hosts": final_profs,
            "days_updated": int(inter.get("days_updated") or 0),
            "events_added": int(inter.get("events_added") or 0),
            "dry_run": bool(dry_run),
            "raw": raw,
            "intermediary": inter,
            "output_rel_paths": receipts,
        }
