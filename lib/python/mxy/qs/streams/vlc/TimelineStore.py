"""Tier-2 VLC QsEvent (.pbl.gz + .jsonl) timeline, session, and search store."""

from pathlib import Path
import re
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from .PlaybackSynthesizer import PlaybackSynthesizer
from .VlcLogReader import VlcLogReader
from mxy.qs import proto, streams  # DayLedgerAdapter, EventSchema, BaseTimelineStore


class TimelineStore(streams.BaseTimelineStore):
    """Persists vlc_watch_session and vlc_action QsEvents into Tier-2 days."""

    STREAM_NAME = "vlc"
    DEFAULT_SCOPE = VlcLogReader.DEFAULT_HOST
    KIND_SESSION = PlaybackSynthesizer.KIND_SESSION
    KIND_ACTION = PlaybackSynthesizer.KIND_ACTION
    DEFAULT_DAY_FORMAT = streams.BaseTimelineStore.FMT_BOTH
    DEFAULT_IDLE_CAP_SEC = PlaybackSynthesizer.DEFAULT_IDLE_CAP_SEC

    def __init__(
        self,
        paths: Any,
        scope: str = "",
        default_privacy_tier: str = "private",
        day_ledger: Optional[Any] = None,
        idle_cap_sec: float = DEFAULT_IDLE_CAP_SEC,
        day_format: str = DEFAULT_DAY_FORMAT,
        clock_fn: Optional[Callable[[], str]] = None,
        *,
        host: str = "",
        account: str = "",
    ) -> None:
        """Bind Paths, default scope, DayLedgerAdapter, idle cap, and format."""
        eff_scope = (
            str(scope or host or account or self.DEFAULT_SCOPE).strip()
            or self.DEFAULT_SCOPE
        )
        super().__init__(
            paths=paths,
            scope=eff_scope,
            default_privacy_tier=default_privacy_tier,
            day_ledger=day_ledger,
            day_format=day_format,
            clock_fn=clock_fn,
        )
        self.idle_cap_sec: float = max(1.0, float(idle_cap_sec))

    @classmethod
    def _buildSessionMeta(
        cls, rec: Mapping[str, Any], host: str
    ) -> Tuple[List[str], Dict[str, float], Dict[str, str]]:
        """Extract canonical tags, metrics, and attrs for vlc_watch_session."""
        close_reason = str(rec.get("close_reason") or "eof").strip() or "eof"
        was_capped = bool(rec.get("was_capped"))
        tags = ["vlc_session", f"close:{close_reason}"]
        if was_capped:
            tags.append("capped")
        if str(rec.get("media_url") or "") == "?":
            tags.append("unknown_media")

        metrics: Dict[str, float] = {
            "dwell_sec": float(rec.get("dwell_sec") or 0.0),
            "unique_coverage_sec": float(rec.get("unique_coverage_sec") or 0.0),
            "skipped_sec": float(rec.get("skipped_sec") or 0.0),
            "rewound_sec": float(rec.get("rewound_sec") or 0.0),
            "seek_count": float(rec.get("seek_count") or 0),
            "completion_ratio": float(rec.get("completion_ratio") or 0.0),
            "duration_sec": float(rec.get("duration_sec") or -1),
            "paused_sec": float(rec.get("paused_sec") or 0.0),
            "rate": float(rec.get("rate") or PlaybackSynthesizer.DEFAULT_RATE),
            "pause_count": float(rec.get("pause_count") or 0),
            "action_count": float(rec.get("action_count") or 0),
            "final_playhead_sec": float(rec.get("final_playhead_sec") or 0.0),
        }
        attrs: Dict[str, str] = {
            "host": host,
            "pid": str(int(rec.get("pid") or 0)),
            "local_ts": str(rec.get("local_ts") or ""),
            "tz_assumed": str(rec.get("tz_assumed") or ""),
            "media_url": str(rec.get("media_url") or ""),
            "media_path": str(rec.get("media_path") or ""),
            "media_dir": str(rec.get("media_dir") or ""),
            "media_name": str(rec.get("media_name") or ""),
            "action_kind": "watch_session",
            "close_reason": close_reason,
            "was_capped": "true" if was_capped else "false",
            "source_file": str(rec.get("source_file") or ""),
        }
        return sorted(set(tags)), metrics, attrs

    @classmethod
    def _buildActionMeta(
        cls, rec: Mapping[str, Any], host: str
    ) -> Tuple[List[str], Dict[str, float], Dict[str, str]]:
        """Extract canonical tags, metrics, and attrs for vlc_action."""
        act_kind = str(rec.get("action_kind") or VlcLogReader.KIND_UNKNOWN)
        tags = ["vlc_action", f"action:{act_kind}"]
        metrics: Dict[str, float] = {
            "dwell_sec": 0.0,
            "unique_coverage_sec": 0.0,
            "skipped_sec": 0.0,
            "rewound_sec": 0.0,
            "seek_count": 0.0,
            "completion_ratio": 0.0,
            "duration_sec": float(rec.get("duration_sec") or -1),
            "paused_sec": 0.0,
            "rate": float(rec.get("rate") or PlaybackSynthesizer.DEFAULT_RATE),
            "jump_delta_sec": float(rec.get("jump_delta_sec") or 0.0),
            "playhead_sec": float(rec.get("playhead_sec") or 0.0),
        }
        attrs: Dict[str, str] = {
            "host": host,
            "pid": str(int(rec.get("pid") or 0)),
            "local_ts": str(rec.get("local_ts") or ""),
            "tz_assumed": str(rec.get("tz_assumed") or ""),
            "media_url": str(rec.get("media_url") or ""),
            "media_path": str(rec.get("media_path") or ""),
            "media_dir": str(rec.get("media_dir") or ""),
            "media_name": str(rec.get("media_name") or ""),
            "action_kind": act_kind,
            "close_reason": "",
            "raw_action": str(rec.get("raw_action") or ""),
            "session_id": str(rec.get("session_id") or ""),
            "key": str(rec.get("key") or ""),
            "vlc_cmd": str(rec.get("vlc_cmd") or ""),
            "special_cmd": str(rec.get("special_cmd") or ""),
            "content_sha256": str(rec.get("content_sha256") or ""),
            "source_file": str(rec.get("source_file") or ""),
        }
        return sorted(set(tags)), metrics, attrs

    @classmethod
    def recordToEvent(
        cls,
        rec: Mapping[str, Any],
        account: str = "",
        privacy_tier: str = "private",
    ) -> Dict[str, Any]:
        """Project one synthesized VLC session or action into a QsEvent."""
        kind = str(rec.get("event_kind") or cls.KIND_ACTION)
        host = str(rec.get("host") or cls.DEFAULT_SCOPE).strip() or cls.DEFAULT_SCOPE
        pid = int(rec.get("pid") or 0)
        start_ms = int(rec.get("start_epoch_ms") or 0)
        end_ms = max(start_ms, int(rec.get("end_epoch_ms") or start_ms))
        m_name = str(rec.get("media_name") or rec.get("media_path") or rec.get("media_url") or "")
        m_body = str(rec.get("media_path") or rec.get("media_url") or rec.get("raw_action") or "")

        if kind == cls.KIND_SESSION:
            tags, metrics, attrs = cls._buildSessionMeta(rec, host)
            title = f"[vlc] {m_name or 'unknown'}"[:80]
            sig = int(rec.get("significance") or 40)
        else:
            tags, metrics, attrs = cls._buildActionMeta(rec, host)
            raw_act = str(rec.get("raw_action") or attrs["action_kind"])
            title = f"[vlc:{attrs['action_kind']}] {raw_act}"[:80]
            sig = int(rec.get("significance") or 25)

        eff_acct = str(account or host)
        return proto.EventSchema.normalizeEvent(
            {
                "event_id": str(rec.get("event_id") or ""),
                "stream": cls.STREAM_NAME,
                "event_kind": kind,
                "account": eff_acct,
                "actor": eff_acct,
                "start_epoch_ms": start_ms,
                "end_epoch_ms": end_ms,
                "entity_ref": f"{host}:pid={pid}",
                "significance": sig,
                "privacy_tier": privacy_tier,
                "date_ymd": str(rec.get("date_ymd") or ""),
                "title": title,
                "text_body": m_body,
                "tags": tags,
                "metrics": metrics,
                "attrs": attrs,
                "payload_json": "",
            },
            default_stream=cls.STREAM_NAME,
            default_account=eff_acct,
        )

    def _mergeDayEvents(
        self,
        ymd: str,
        incoming: List[Dict[str, Any]],
        reset: bool,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
        """Merge incoming day QsEvents, updating extended watch sessions."""
        existing: Dict[str, Dict[str, Any]] = {}
        if not reset:
            for old_ev in self.day_ledger.loadDay(ymd, as_day_record=False):
                eid = str(old_ev.get("event_id") or "")
                if eid:
                    existing[eid] = dict(old_ev)

        counts = {
            "added": 0,
            "updated": 0,
            "dedup": 0,
            "sessions_added": 0,
            "actions_added": 0,
        }
        for ev in incoming:
            eid = str(ev["event_id"])
            old = existing.get(eid)
            if old is None:
                existing[eid] = ev
                counts["added"] += 1
                if ev["event_kind"] == self.KIND_SESSION:
                    counts["sessions_added"] += 1
                else:
                    counts["actions_added"] += 1
            elif ev["event_kind"] == self.KIND_SESSION and old != ev:
                existing[eid] = ev
                counts["updated"] += 1
            else:
                counts["dedup"] += 1

        ordered = sorted(
            existing.values(),
            key=lambda e: (
                int(e.get("start_epoch_ms") or 0),
                0 if e.get("event_kind") == self.KIND_SESSION else 1,
                str(e.get("event_id") or ""),
            ),
        )
        return ordered, counts

    def upsertRecords(
        self,
        records: Iterable[Mapping[str, Any]],
        idle_cap_sec: Optional[float] = None,
        day_format: Optional[str] = None,
        reset: bool = False,
    ) -> Dict[str, Any]:
        """Synthesize VLC QsEvents, update extended sessions, and write ledgers."""
        eff_cap = (
            self.idle_cap_sec
            if idle_cap_sec is None
            else max(1.0, float(idle_cap_sec))
        )
        formats = self._targetFormats(day_format)
        if reset:
            self.resetLedgers()

        synthesized = PlaybackSynthesizer.synthesize(records, idle_cap_sec=eff_cap)
        by_day: Dict[str, List[Dict[str, Any]]] = {}
        skipped_undated = 0
        for item in synthesized:
            ev = self.recordToEvent(
                item, account=self.scope, privacy_tier=self.default_privacy_tier
            )
            ymd = str(ev.get("date_ymd") or "")
            if not proto.DayLedgerAdapter.isValidYmd(ymd):
                skipped_undated += 1
                continue
            by_day.setdefault(ymd, []).append(ev)

        totals = {
            "added": 0,
            "updated": 0,
            "dedup": 0,
            "sessions_added": 0,
            "actions_added": 0,
        }
        written_paths: List[Path] = []
        for ymd in sorted(by_day.keys()):
            ordered, c = self._mergeDayEvents(ymd, by_day[ymd], reset=reset)
            for k in totals:
                totals[k] += c[k]
            written_paths.extend(self._writeDayLedgers(ymd, ordered, formats))

        index = self.rebuildIndex()
        return {
            "scope": self.scope,
            "account": self.account,
            "days_updated": len(by_day),
            "events_added": totals["added"],
            "events_updated": totals["updated"],
            "events_deduplicated": totals["dedup"],
            "sessions_added": totals["sessions_added"],
            "actions_added": totals["actions_added"],
            "skipped_undated": skipped_undated,
            "formats": list(formats),
            "written_paths": [str(p) for p in written_paths],
            "index": index,
        }

    @classmethod
    def _eventToView(cls, ev: Mapping[str, Any]) -> Dict[str, Any]:
        """Project a stored QsEvent back into a flat summary/search dict."""
        attrs = ev.get("attrs") or {}
        metrics = ev.get("metrics") or {}
        start_ms = int(ev.get("start_epoch_ms") or 0)
        end_ms = int(ev.get("end_epoch_ms") or start_ms)
        return {
            "event_id": str(ev.get("event_id") or ""),
            "event_kind": str(ev.get("event_kind") or ""),
            "date_ymd": str(ev.get("date_ymd") or ""),
            "local_ts": str(attrs.get("local_ts") or ""),
            "tz_assumed": str(attrs.get("tz_assumed") or ""),
            "start_epoch_ms": start_ms,
            "end_epoch_ms": end_ms,
            "host": str(attrs.get("host") or cls.DEFAULT_SCOPE),
            "pid": int(attrs.get("pid") or 0),
            "media_url": str(attrs.get("media_url") or ""),
            "media_path": str(attrs.get("media_path") or ""),
            "media_dir": str(attrs.get("media_dir") or ""),
            "media_name": str(attrs.get("media_name") or ""),
            "action_kind": str(attrs.get("action_kind") or ""),
            "close_reason": str(attrs.get("close_reason") or ""),
            "raw_action": str(attrs.get("raw_action") or ""),
            "vlc_cmd": str(attrs.get("vlc_cmd") or ""),
            "special_cmd": str(attrs.get("special_cmd") or ""),
            "was_capped": str(attrs.get("was_capped") or "").lower() == "true",
            "duration_sec": int(float(metrics.get("duration_sec") or -1)),
            "dwell_sec": float(metrics.get("dwell_sec") or 0.0),
            "unique_coverage_sec": float(metrics.get("unique_coverage_sec") or 0.0),
            "paused_sec": float(metrics.get("paused_sec") or 0.0),
            "skipped_sec": float(metrics.get("skipped_sec") or 0.0),
            "rewound_sec": float(metrics.get("rewound_sec") or 0.0),
            "seek_count": int(float(metrics.get("seek_count") or 0)),
            "completion_ratio": float(metrics.get("completion_ratio") or 0.0),
            "rate": float(metrics.get("rate") or PlaybackSynthesizer.DEFAULT_RATE),
            "title": str(ev.get("title") or ""),
        }

    def _scanStats(self, host_filter: str = "") -> Dict[str, Any]:
        """Scan Tier-2 daily ledgers and return session/action rollup stats."""
        h_filt = str(host_filter or "").strip().lower()
        matched_dates: List[str] = []
        views: List[Dict[str, Any]] = []
        for ymd in self.day_ledger.listDates():
            day_views: List[Dict[str, Any]] = []
            for ev in self.day_ledger.loadDay(ymd, as_day_record=False):
                kind = str(ev.get("event_kind") or "")
                if kind not in (self.KIND_SESSION, self.KIND_ACTION):
                    continue
                view = self._eventToView(ev)
                if h_filt and view["host"].lower() != h_filt:
                    continue
                day_views.append(view)
            if h_filt and not day_views:
                continue
            matched_dates.append(ymd)
            views.extend(day_views)

        summary = PlaybackSynthesizer.summarizeSessions(views, top_n=10)
        payload: Dict[str, Any] = {
            "schema_version": 1,
            "stream": self.STREAM_NAME,
            "scope": self.scope,
            "account": self.account,
            "updated_at": self._clock_fn(),
            "day_count": len(matched_dates),
            "first_day_ymd": matched_dates[0] if matched_dates else "",
            "last_day_ymd": matched_dates[-1] if matched_dates else "",
            "day_formats": self._countDayFormats(matched_dates),
            **summary,
        }
        if h_filt:
            payload["host_filter"] = h_filt
        return payload

    def rebuildIndex(self) -> Dict[str, Any]:
        """Scan all Tier-2 daily ledgers and atomically write index.json."""
        return self.writeIndex(self._scanStats())

    @classmethod
    def _normKindFilter(cls, event_kind: Optional[str]) -> str:
        """Normalize shorthand kind filters (session, action, all) to canonical."""
        raw = str(event_kind or "").strip().lower()
        if raw in ("", "all"):
            return ""
        if raw in ("session", cls.KIND_SESSION):
            return cls.KIND_SESSION
        if raw in ("action", cls.KIND_ACTION):
            return cls.KIND_ACTION
        return raw

    @staticmethod
    def _matchesView(
        view: Mapping[str, Any],
        rx: Optional[re.Pattern[str]],
        media_rx: Optional[re.Pattern[str]],
        min_dwell: Optional[float],
        kind_filt: str,
        host_filt: str,
    ) -> bool:
        """Return True when one VLC event view satisfies all search filters."""
        if kind_filt and view["event_kind"] != kind_filt:
            return False
        if host_filt and view["host"].lower() != host_filt:
            return False
        if min_dwell is not None and float(view["dwell_sec"]) < float(min_dwell):
            return False
        if media_rx is not None:
            m_fields = (
                view["media_url"],
                view["media_path"],
                view["media_dir"],
                view["media_name"],
            )
            if not any(media_rx.search(f) for f in m_fields):
                return False
        if rx is not None:
            fields = (
                view["media_url"],
                view["media_path"],
                view["media_dir"],
                view["media_name"],
                view["raw_action"],
                view["vlc_cmd"],
                view["special_cmd"],
                view["title"],
            )
            if not any(rx.search(f) for f in fields) and not rx.search(
                " ".join(fields)
            ):
                return False
        return True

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
        """Search VLC sessions and actions newest-first with media/dwell filters."""
        flags = re.IGNORECASE if ignore_case else 0
        rx = re.compile(pattern, flags) if pattern else None
        media_rx = re.compile(media, flags) if media else None
        kind_filt = self._normKindFilter(event_kind)
        host_filt = str(host or "").strip().lower()
        cap = max(1, int(limit))

        dates = self._scopedDates(
            since_ymd=since_ymd, until_ymd=until_ymd, reverse=True
        )
        matches: List[Dict[str, Any]] = []
        total_matched = 0
        for ymd in dates:
            for ev in reversed(self.day_ledger.loadDay(ymd, as_day_record=False)):
                if str(ev.get("event_kind") or "") not in (
                    self.KIND_SESSION,
                    self.KIND_ACTION,
                ):
                    continue
                view = self._eventToView(ev)
                if not self._matchesView(
                    view, rx, media_rx, min_dwell, kind_filt, host_filt
                ):
                    continue
                total_matched += 1
                if len(matches) < cap:
                    matches.append(view)

        return {
            "scope": self.scope,
            "account": self.account,
            "scanned_days": len(dates),
            "total_matched": total_matched,
            "returned": len(matches),
            "matches": matches,
        }

    def stats(self, host: Optional[str] = None) -> Dict[str, Any]:
        """Return persisted index.json summary or host-filtered ledger stats."""
        if host and str(host).strip():
            return self._scanStats(host_filter=str(host))
        return self.loadIndex() or self.rebuildIndex()
