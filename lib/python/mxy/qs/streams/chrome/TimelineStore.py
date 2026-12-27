"""Tier-2 Chrome QsEvent (.pbl.gz and .jsonl) timeline, search, and index store."""

import datetime
import json
from pathlib import Path
import re
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .DwellStitcher import DwellStitcher
from .HistoryReader import HistoryReader
from .UrlScrubber import UrlScrubber
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import proto  # DayLedgerAdapter, EventSchema


class TimelineStore:
    """Persists Chrome visit, search, and session QsEvents under stream/chrome."""

    STREAM_NAME = "chrome"
    KIND_VISIT = DwellStitcher.KIND_VISIT
    KIND_SEARCH = DwellStitcher.KIND_SEARCH
    KIND_SESSION = DwellStitcher.KIND_SESSION
    FMT_BOTH = "both"
    VALID_FORMATS = (
        FMT_BOTH,
        proto.DayLedgerAdapter.FMT_PBL_GZ,
        proto.DayLedgerAdapter.FMT_PBL,
        proto.DayLedgerAdapter.FMT_JSONL,
    )
    DEFAULT_IDLE_CAP_SEC = DwellStitcher.DEFAULT_IDLE_CAP_SEC
    DEFAULT_GAP_MINUTES = DwellStitcher.DEFAULT_GAP_MINUTES

    _KIND_ORDER = {
        KIND_VISIT: 0,
        KIND_SEARCH: 1,
        KIND_SESSION: 2,
    }
    _KIND_ALIASES = {
        "visit": KIND_VISIT,
        "visits": KIND_VISIT,
        "chrome_visit": KIND_VISIT,
        "search": KIND_SEARCH,
        "searches": KIND_SEARCH,
        "chrome_search": KIND_SEARCH,
        "session": KIND_SESSION,
        "sessions": KIND_SESSION,
        "chrome_session": KIND_SESSION,
    }

    def __init__(
        self,
        paths: Any,
        profile: str = HistoryReader.DEFAULT_PROFILE,
        default_privacy_tier: str = "private",
        day_ledger: Optional[Any] = None,
        idle_cap_sec: float = DEFAULT_IDLE_CAP_SEC,
        gap_minutes: float = DEFAULT_GAP_MINUTES,
        day_format: str = FMT_BOTH,
        clock_fn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind Paths, validated profile, DayLedgerAdapter, and dwell settings."""
        self.paths = paths
        self.profile: str = HistoryReader.validateProfile(profile)
        self.default_privacy_tier: str = str(default_privacy_tier or "private").strip()
        self.store_root: Path = paths.streamDir(self.STREAM_NAME, self.profile)
        self.day_ledger: Any = day_ledger or proto.DayLedgerAdapter(
            self.store_root / "days",
            stream=self.STREAM_NAME,
            account=self.profile,
        )
        self.idle_cap_sec: float = max(1.0, float(idle_cap_sec))
        self.gap_minutes: float = max(0.1, float(gap_minutes))
        self.day_format: str = self._normFormat(day_format)
        self._clock_fn: Callable[[], str] = clock_fn or self._defaultClock

    @staticmethod
    def _defaultClock() -> str:
        """Return current UTC ISO-8601 timestamp string."""
        return datetime.datetime.now(tz=datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    @classmethod
    def _normFormat(cls, raw_fmt: Optional[str]) -> str:
        """Validate and normalize target day-ledger output format."""
        cleaned = str(raw_fmt or cls.FMT_BOTH).strip().lower().lstrip(".")
        if cleaned not in cls.VALID_FORMATS:
            raise ValueError(
                f"Unsupported day_format {raw_fmt!r}; expected {cls.VALID_FORMATS}."
            )
        return cleaned

    def _targetFormats(self, day_format: Optional[str] = None) -> Tuple[str, ...]:
        """Resolve concrete DayLedgerAdapter formats to write per day."""
        eff = self._normFormat(day_format if day_format is not None else self.day_format)
        if eff == self.FMT_BOTH:
            return (
                proto.DayLedgerAdapter.FMT_PBL_GZ,
                proto.DayLedgerAdapter.FMT_JSONL,
            )
        return (eff,)

    def daysDir(self) -> Path:
        """Return Tier-2 days/ directory under store_root."""
        return self.day_ledger.days_dir

    def indexPath(self) -> Path:
        """Return canonical Tier-2 index.json path under store_root."""
        return self.store_root / "index.json"

    @staticmethod
    def _visitSignificance(visit: Mapping[str, Any]) -> int:
        """Score visit significance from transition type and search intent."""
        tr = str(visit.get("transition") or "link")
        if str(visit.get("search_query") or "").strip():
            return 60
        if tr in ("typed", "form_submit", "keyword", "generated"):
            return 55
        if tr in ("auto_bookmark", "link"):
            return 45
        return 35

    @classmethod
    def visitToEvent(
        cls,
        visit: Mapping[str, Any],
        profile: str = HistoryReader.DEFAULT_PROFILE,
        privacy_tier: str = "private",
    ) -> Dict[str, Any]:
        """Project one stitched chrome_visit dict into a 17-field QsEvent."""
        eff_prof = str(visit.get("profile") or profile or "primary").strip()
        start_ms = int(visit.get("start_epoch_ms") or 0)
        end_ms = max(start_ms, int(visit.get("end_epoch_ms") or start_ms))
        domain = str(visit.get("domain") or "").strip()
        url = str(visit.get("url") or "").strip()
        page_title = str(visit.get("title") or "").strip()
        trans = str(visit.get("transition") or "link").strip()
        dwell_src = str(visit.get("dwell_source") or DwellStitcher.DWELL_INSTANT)
        was_capped = bool(visit.get("was_capped"))
        red_cnt = int(visit.get("redacted_count") or 0)
        auth_hops = int(visit.get("auth_hops_collapsed") or 0)
        s_query = str(visit.get("search_query") or "").strip()

        tags = [f"transition:{trans}", f"dwell:{dwell_src}"]
        if domain:
            tags.append(f"domain:{domain}")
        if s_query:
            tags.append("search")
        if was_capped:
            tags.append("capped")
        if red_cnt > 0:
            tags.append("redacted")
        if auth_hops > 0:
            tags.append("auth_chain")

        metrics = {
            "duration_sec": float(visit.get("duration_sec") or 0.0),
            "idle_cap_sec": float(visit.get("idle_cap_sec") or cls.DEFAULT_IDLE_CAP_SEC),
            "visit_count": float(visit.get("visit_count") or 0),
            "typed_count": float(visit.get("typed_count") or 0),
            "redacted_count": float(red_cnt),
            "auth_hops_collapsed": float(auth_hops),
        }
        attrs = {
            "profile": eff_prof,
            "visit_id": str(int(visit.get("visit_id") or 0)),
            "url_id": str(int(visit.get("url_id") or 0)),
            "from_visit": str(int(visit.get("from_visit") or 0)),
            "opener_visit": str(int(visit.get("opener_visit") or 0)),
            "originating_cache_guid": str(visit.get("originating_cache_guid") or ""),
            "visit_time_us": str(int(visit.get("visit_time_us") or 0)),
            "timestamp_utc": str(visit.get("timestamp_utc") or ""),
            "dwell_source": dwell_src,
            "was_capped": "true" if was_capped else "false",
            "url": url,
            "scheme": str(visit.get("scheme") or ""),
            "domain": domain,
            "path": str(visit.get("path") or ""),
            "page_title": page_title,
            "search_query": s_query,
            "search_param": str(visit.get("search_param") or ""),
            "search_engine": str(visit.get("search_engine") or ""),
            "transition": trans,
            "transition_qualifiers": ",".join(
                str(q) for q in (visit.get("transition_qualifiers") or ())
            ),
            "visit_source": str(visit.get("visit_source") or ""),
            "source_file": str(visit.get("source_file") or ""),
            "auth_hops_collapsed": str(auth_hops),
            "hidden": "true" if visit.get("hidden") else "false",
            "redacted_params": ",".join(
                str(p) for p in (visit.get("redacted_params") or ())
            ),
            "content_sha256": str(visit.get("content_sha256") or ""),
        }
        label = page_title or str(visit.get("path") or url)
        title = f"[{domain or eff_prof}] {label}"[:80]
        return proto.EventSchema.normalizeEvent(
            {
                "event_id": str(visit.get("event_id") or ""),
                "stream": cls.STREAM_NAME,
                "event_kind": cls.KIND_VISIT,
                "account": eff_prof,
                "actor": eff_prof,
                "start_epoch_ms": start_ms,
                "end_epoch_ms": end_ms,
                "entity_ref": f"{eff_prof}:{domain}" if domain else eff_prof,
                "significance": cls._visitSignificance(visit),
                "privacy_tier": privacy_tier,
                "date_ymd": str(visit.get("date_ymd") or ""),
                "title": title,
                "text_body": url,
                "tags": sorted(set(tags)),
                "metrics": metrics,
                "attrs": attrs,
                "payload_json": "",
            },
            default_stream=cls.STREAM_NAME,
            default_account=eff_prof,
        )

    @classmethod
    def searchToEvent(
        cls,
        search: Mapping[str, Any],
        profile: str = HistoryReader.DEFAULT_PROFILE,
        privacy_tier: str = "private",
    ) -> Dict[str, Any]:
        """Project one chrome_search dict into a duration-0 17-field QsEvent."""
        eff_prof = str(search.get("profile") or profile or "primary").strip()
        start_ms = int(search.get("start_epoch_ms") or 0)
        query = str(search.get("query") or "").strip()
        engine = str(search.get("search_engine") or search.get("domain") or "web")
        param = str(search.get("search_param") or "q")
        red_cnt = int(search.get("redacted_count") or 0)
        tags = ["search", f"engine:{engine}", f"param:{param}"]
        if red_cnt > 0:
            tags.append("redacted")
        attrs = {
            "profile": eff_prof,
            "visit_id": str(int(search.get("visit_id") or 0)),
            "timestamp_utc": str(search.get("timestamp_utc") or ""),
            "query": query,
            "search_query": query,
            "search_param": param,
            "search_engine": engine,
            "domain": str(search.get("domain") or ""),
            "url": str(search.get("url") or ""),
            "page_title": str(search.get("title") or ""),
            "transition": str(search.get("transition") or "generated"),
            "redacted_params": ",".join(
                str(p) for p in (search.get("redacted_params") or ())
            ),
            "content_sha256": str(search.get("content_sha256") or ""),
        }
        return proto.EventSchema.normalizeEvent(
            {
                "event_id": str(search.get("event_id") or ""),
                "stream": cls.STREAM_NAME,
                "event_kind": cls.KIND_SEARCH,
                "account": eff_prof,
                "actor": eff_prof,
                "start_epoch_ms": start_ms,
                "end_epoch_ms": start_ms,
                "entity_ref": f"{eff_prof}:{engine}",
                "significance": 65,
                "privacy_tier": privacy_tier,
                "date_ymd": str(search.get("date_ymd") or ""),
                "title": f"[{engine}] {query}"[:80],
                "text_body": query,
                "tags": sorted(set(tags)),
                "metrics": {
                    "query_chars": float(len(query)),
                    "redacted_count": float(red_cnt),
                },
                "attrs": attrs,
                "payload_json": "",
            },
            default_stream=cls.STREAM_NAME,
            default_account=eff_prof,
        )

    @classmethod
    def sessionToEvent(
        cls,
        sess: Mapping[str, Any],
        profile: str = HistoryReader.DEFAULT_PROFILE,
        privacy_tier: str = "private",
    ) -> Dict[str, Any]:
        """Project one gap-stitched chrome_session dict into a QsEvent."""
        eff_prof = str(sess.get("profile") or profile or "primary").strip()
        start_ms = int(sess.get("start_epoch_ms") or 0)
        end_ms = max(start_ms, int(sess.get("end_epoch_ms") or start_ms))
        v_cnt = int(sess.get("visit_count") or 0)
        s_cnt = int(sess.get("search_count") or 0)
        active = float(sess.get("active_dwell_sec") or 0.0)
        top_doms = [str(d) for d in (sess.get("top_domains") or ())]
        top_tr = [str(t) for t in (sess.get("top_transitions") or ())]
        tags = ["session"]
        if s_cnt > 0:
            tags.append("has_search")
        body = (
            f"Profile {eff_prof}: {v_cnt} visits, {s_cnt} searches, "
            f"{active:.1f}s dwell (top: {', '.join(top_doms) or 'none'})"
        )
        return proto.EventSchema.normalizeEvent(
            {
                "event_id": str(sess.get("event_id") or ""),
                "stream": cls.STREAM_NAME,
                "event_kind": cls.KIND_SESSION,
                "account": eff_prof,
                "actor": eff_prof,
                "start_epoch_ms": start_ms,
                "end_epoch_ms": end_ms,
                "entity_ref": f"{eff_prof}:session",
                "significance": min(85, 50 + min(30, v_cnt * 2)),
                "privacy_tier": privacy_tier,
                "date_ymd": str(sess.get("date_ymd") or ""),
                "title": f"Chrome {eff_prof} ({v_cnt} visits)"[:80],
                "text_body": body,
                "tags": sorted(set(tags)),
                "metrics": {
                    "duration_sec": float(sess.get("duration_sec") or 0.0),
                    "active_dwell_sec": active,
                    "visit_count": float(v_cnt),
                    "search_count": float(s_cnt),
                    "unique_domains": float(sess.get("unique_domains") or 0),
                    "gap_minutes": float(sess.get("gap_minutes") or cls.DEFAULT_GAP_MINUTES),
                    "redacted_count": float(sess.get("redacted_count") or 0),
                },
                "attrs": {
                    "profile": eff_prof,
                    "top_domains": ",".join(top_doms),
                    "top_transitions": ",".join(top_tr),
                    "gap_minutes": str(sess.get("gap_minutes") or cls.DEFAULT_GAP_MINUTES),
                },
                "payload_json": "",
            },
            default_stream=cls.STREAM_NAME,
            default_account=eff_prof,
        )

    @staticmethod
    def _eventToView(ev: Mapping[str, Any]) -> Dict[str, Any]:
        """Project a stored Tier-2 QsEvent back into a flat summary/search dict."""
        attrs = ev.get("attrs") or {}
        metrics = ev.get("metrics") or {}
        kind = str(ev.get("event_kind") or "")
        start_ms = int(ev.get("start_epoch_ms") or 0)
        end_ms = int(ev.get("end_epoch_ms") or start_ms)
        query = str(attrs.get("query") or attrs.get("search_query") or "")
        top_doms = [d for d in str(attrs.get("top_domains") or "").split(",") if d]
        top_tr = [t for t in str(attrs.get("top_transitions") or "").split(",") if t]
        return {
            "event_id": str(ev.get("event_id") or ""),
            "event_kind": kind,
            "profile": str(attrs.get("profile") or ev.get("account") or "primary"),
            "visit_id": int(attrs.get("visit_id") or 0),
            "date_ymd": str(ev.get("date_ymd") or ""),
            "timestamp_utc": str(attrs.get("timestamp_utc") or ""),
            "start_epoch_ms": start_ms,
            "end_epoch_ms": end_ms,
            "duration_sec": float(metrics.get("duration_sec") or 0.0),
            "active_dwell_sec": float(metrics.get("active_dwell_sec") or 0.0),
            "dwell_source": str(attrs.get("dwell_source") or ""),
            "was_capped": str(attrs.get("was_capped") or "").lower() == "true",
            "redacted_count": int(float(metrics.get("redacted_count") or 0)),
            "auth_hops_collapsed": int(float(metrics.get("auth_hops_collapsed") or 0)),
            "domain": str(attrs.get("domain") or (top_doms[0] if top_doms else "")),
            "url": str(attrs.get("url") or ""),
            "path": str(attrs.get("path") or ""),
            "title": str(attrs.get("page_title") or ev.get("title") or ""),
            "query": query,
            "search_query": query,
            "search_engine": str(attrs.get("search_engine") or ""),
            "transition": str(attrs.get("transition") or (top_tr[0] if top_tr else "")),
            "top_domains": top_doms,
            "top_transitions": top_tr,
            "visit_count": int(float(metrics.get("visit_count") or 0)),
            "search_count": int(float(metrics.get("search_count") or 0)),
            "text_body": str(ev.get("text_body") or ""),
        }

    def loadIndex(self) -> Optional[Dict[str, Any]]:
        """Load persisted Tier-2 index.json summary manifest or return None."""
        idx_p = self.indexPath()
        if not idx_p.is_file():
            return None
        try:
            raw = json.loads(idx_p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return dict(raw) if isinstance(raw, Mapping) else None

    def _writeDayLedgers(
        self,
        date_ymd: str,
        events: Sequence[Mapping[str, Any]],
        formats: Sequence[str],
    ) -> List[Path]:
        """Write chronological day events across all configured ledger formats."""
        written: List[Path] = []
        for fmt in formats:
            res = self.day_ledger.writeDay(date_ymd, events, fmt=fmt)
            written.append(Path(res["path"]))
        return written

    def _mergeDay(
        self,
        ymd: str,
        new_visits: Sequence[Mapping[str, Any]],
        new_searches: Sequence[Mapping[str, Any]],
        gap_minutes: float,
        reset: bool,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
        """Deduplicate day visits/searches and rebuild gap-stitched sessions."""
        visits_by_id: Dict[str, Dict[str, Any]] = {}
        searches_by_id: Dict[str, Dict[str, Any]] = {}
        if not reset:
            for old_ev in self.day_ledger.loadDay(ymd, as_day_record=False):
                kind = str(old_ev.get("event_kind") or "")
                eid = str(old_ev.get("event_id") or "")
                if not eid:
                    continue
                if kind == self.KIND_VISIT:
                    visits_by_id[eid] = dict(old_ev)
                elif kind == self.KIND_SEARCH:
                    searches_by_id[eid] = dict(old_ev)

        v_add = v_dup = s_add = s_dup = 0
        for ev in new_visits:
            eid = str(ev["event_id"])
            if eid in visits_by_id:
                v_dup += 1
            else:
                visits_by_id[eid] = dict(ev)
                v_add += 1
        for ev in new_searches:
            eid = str(ev["event_id"])
            if eid in searches_by_id:
                s_dup += 1
            else:
                searches_by_id[eid] = dict(ev)
                s_add += 1

        visit_views = [self._eventToView(ev) for ev in visits_by_id.values()]
        sessions = DwellStitcher.buildSessions(visit_views, gap_minutes=gap_minutes)
        sess_evs = [
            self.sessionToEvent(
                s, profile=self.profile, privacy_tier=self.default_privacy_tier
            )
            for s in sessions
        ]
        combined = sorted(
            [*visits_by_id.values(), *searches_by_id.values(), *sess_evs],
            key=lambda e: (
                int(e.get("start_epoch_ms") or 0),
                self._KIND_ORDER.get(str(e.get("event_kind") or ""), 9),
                str(e.get("event_id") or ""),
            ),
        )
        counts = {
            "visits_added": v_add,
            "visits_deduplicated": v_dup,
            "searches_added": s_add,
            "searches_deduplicated": s_dup,
            "sessions_written": len(sess_evs),
        }
        return combined, counts

    def upsertRecords(
        self,
        records: Iterable[Mapping[str, Any]],
        idle_cap_sec: Optional[float] = None,
        gap_minutes: Optional[float] = None,
        day_format: Optional[str] = None,
        reset: bool = False,
    ) -> Dict[str, Any]:
        """Stitch visits/searches/sessions, deduplicate by day, and update index."""
        eff_cap = self.idle_cap_sec if idle_cap_sec is None else max(1.0, float(idle_cap_sec))
        eff_gap = self.gap_minutes if gap_minutes is None else max(0.1, float(gap_minutes))
        formats = self._targetFormats(day_format)
        if reset:
            for ymd in self.day_ledger.listDates():
                self.day_ledger.pruneDay(ymd)

        visits = DwellStitcher.synthesizeVisits(records, idle_cap_sec=eff_cap)
        searches = DwellStitcher.extractSearches(visits)
        visits_day: Dict[str, List[Dict[str, Any]]] = {}
        searches_day: Dict[str, List[Dict[str, Any]]] = {}
        skipped_undated = 0

        for v in visits:
            ev = self.visitToEvent(
                v, profile=self.profile, privacy_tier=self.default_privacy_tier
            )
            ymd = str(ev.get("date_ymd") or "")
            if not proto.DayLedgerAdapter.isValidYmd(ymd):
                skipped_undated += 1
                continue
            visits_day.setdefault(ymd, []).append(ev)

        for s in searches:
            ev = self.searchToEvent(
                s, profile=self.profile, privacy_tier=self.default_privacy_tier
            )
            ymd = str(ev.get("date_ymd") or "")
            if proto.DayLedgerAdapter.isValidYmd(ymd):
                searches_day.setdefault(ymd, []).append(ev)

        all_days = sorted(set(visits_day.keys()) | set(searches_day.keys()))
        totals = {
            "visits_added": 0,
            "visits_deduplicated": 0,
            "searches_added": 0,
            "searches_deduplicated": 0,
            "sessions_written": 0,
        }
        written_paths: List[Path] = []
        for ymd in all_days:
            combined, day_cnt = self._mergeDay(
                ymd,
                visits_day.get(ymd, ()),
                searches_day.get(ymd, ()),
                gap_minutes=eff_gap,
                reset=reset,
            )
            for k, val in day_cnt.items():
                totals[k] += val
            written_paths.extend(self._writeDayLedgers(ymd, combined, formats))

        index = self.rebuildIndex()
        return {
            "profile": self.profile,
            "days_updated": len(all_days),
            **totals,
            "skipped_undated": skipped_undated,
            "formats": list(formats),
            "written_paths": [str(p) for p in written_paths],
            "index": index,
        }

    def _scanStats(self) -> Dict[str, Any]:
        """Scan Tier-2 daily ledgers and compute profile summary metrics."""
        dates = self.day_ledger.listDates()
        visits: List[Dict[str, Any]] = []
        searches: List[Dict[str, Any]] = []
        sessions: List[Dict[str, Any]] = []
        fmt_counts: Dict[str, int] = {"pbl.gz": 0, "pbl": 0, "jsonl": 0}

        for ymd in dates:
            for ev in self.day_ledger.loadDay(ymd, as_day_record=False):
                kind = str(ev.get("event_kind") or "")
                view = self._eventToView(ev)
                if kind == self.KIND_VISIT:
                    visits.append(view)
                elif kind == self.KIND_SEARCH:
                    searches.append(view)
                elif kind == self.KIND_SESSION:
                    sessions.append(view)
            for fp in self.day_ledger.existingPaths(ymd):
                for sfx in ("pbl.gz", "pbl", "jsonl"):
                    if fp.name.endswith(f".{sfx}"):
                        fmt_counts[sfx] += 1
                        break

        summary = DwellStitcher.summarize(visits, searches, sessions, top_n=10)
        return {
            "schema_version": 1,
            "stream": self.STREAM_NAME,
            "profile": self.profile,
            "updated_at": self._clock_fn(),
            "day_count": len(dates),
            "first_day_ymd": dates[0] if dates else "",
            "last_day_ymd": dates[-1] if dates else "",
            "day_formats": fmt_counts,
            **summary,
        }

    def rebuildIndex(self) -> Dict[str, Any]:
        """Scan all Tier-2 daily ledgers and atomically write index.json."""
        payload = self._scanStats()
        body = json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
        workspace.AtomicFileWriter.write_text_atomic(self.indexPath(), body)
        return payload

    @classmethod
    def _matchesFilters(
        cls,
        view: Mapping[str, Any],
        k_filt: str,
        d_filt: str,
        t_filt: str,
        q_rx: Optional[re.Pattern[str]],
        p_rx: Optional[re.Pattern[str]],
    ) -> bool:
        """Return True when a flattened Chrome event view matches search filters."""
        if k_filt and view["event_kind"] != k_filt:
            return False
        if d_filt:
            doms = [view["domain"].lower(), *(d.lower() for d in view["top_domains"])]
            if not any(d_filt in d for d in doms if d):
                return False
        if t_filt:
            trs = [view["transition"].lower(), *(t.lower() for t in view["top_transitions"])]
            if t_filt not in trs:
                return False
        if q_rx is not None:
            q_txt = str(view.get("query") or view.get("search_query") or "")
            if not q_txt or not q_rx.search(q_txt):
                return False
        if p_rx is not None:
            fields = (
                view["url"],
                view["title"],
                view["domain"],
                view["query"],
                view["text_body"],
            )
            if not any(p_rx.search(f) for f in fields if f):
                return False
        return True

    def search(
        self,
        pattern: Optional[str] = None,
        domain: Optional[str] = None,
        query: Optional[str] = None,
        kind: Optional[str] = None,
        transition: Optional[str] = None,
        since_ymd: Optional[str] = None,
        until_ymd: Optional[str] = None,
        ignore_case: bool = True,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Search Chrome Tier-2 events newest-first by domain, query, or regex."""
        flags = re.IGNORECASE if ignore_case else 0
        p_rx = re.compile(pattern, flags) if pattern else None
        q_rx = re.compile(query, flags) if query else None
        raw_dom = str(domain or "").strip()
        d_filt = UrlScrubber.normalizeDomain(raw_dom) if "://" in raw_dom else raw_dom.lower().removeprefix("www.")
        t_filt = str(transition or "").strip().lower()
        k_raw = str(kind or "").strip().lower()
        k_filt = self._KIND_ALIASES.get(k_raw, k_raw)
        cap = max(1, int(limit))

        dates = [
            d
            for d in reversed(self.day_ledger.listDates())
            if (not since_ymd or d >= since_ymd) and (not until_ymd or d <= until_ymd)
        ]
        matches: List[Dict[str, Any]] = []
        total_matched = 0

        for ymd in dates:
            for ev in reversed(self.day_ledger.loadDay(ymd, as_day_record=False)):
                view = self._eventToView(ev)
                if not self._matchesFilters(view, k_filt, d_filt, t_filt, q_rx, p_rx):
                    continue
                total_matched += 1
                if len(matches) < cap:
                    matches.append(view)

        return {
            "profile": self.profile,
            "pattern": pattern or "",
            "domain": domain or "",
            "query": query or "",
            "scanned_days": len(dates),
            "total_matched": total_matched,
            "returned": len(matches),
            "matches": matches,
        }

    def stats(self) -> Dict[str, Any]:
        """Return persisted index.json summary or rebuild from daily ledgers."""
        loaded = self.loadIndex()
        return loaded if loaded is not None else self.rebuildIndex()
