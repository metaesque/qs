"""Tier-2 Emacs QsEvent (.pbl.gz and .jsonl) timeline, dwell, and search store."""

from pathlib import Path
import re
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from .DwellSynthesizer import DwellSynthesizer
from mxy.qs import proto, streams  # DayLedgerAdapter, EventSchema, BaseTimelineStore


class TimelineStore(streams.BaseTimelineStore):
    """Persists emacs_focus interval and point QsEvents into Tier-2 ledgers."""

    STREAM_NAME = "emacs"
    KIND_FOCUS = DwellSynthesizer.KIND_FOCUS
    DEFAULT_DAY_FORMAT = streams.BaseTimelineStore.FMT_PBL_GZ
    DEFAULT_IDLE_CAP_SEC = DwellSynthesizer.DEFAULT_IDLE_CAP_SEC

    def __init__(
        self,
        paths: Any,
        scope: str = "",
        default_privacy_tier: str = "private",
        day_ledger: Optional[Any] = None,
        idle_cap_sec: float = DEFAULT_IDLE_CAP_SEC,
        day_format: str = streams.BaseTimelineStore.FMT_PBL_GZ,
        clock_fn: Optional[Callable[[], str]] = None,
        *,
        host: str = "",
        account: str = "",
    ) -> None:
        """Bind Paths, host/scope, DayLedgerAdapter, idle cap, and ledger format."""
        eff_scope = str(scope or host or account or "local").strip() or "local"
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
    def _buildFocusMeta(
        cls,
        focus: Mapping[str, Any],
        host: str,
        sess: str,
    ) -> Tuple[List[str], Dict[str, float], Dict[str, str]]:
        """Extract canonical tags, metrics, and attrs from one emacs_focus dict."""
        buf = str(focus.get("buffer") or "").strip()
        fpath = str(focus.get("file_path") or "").strip()
        cwd = str(focus.get("cwd") or "").strip()
        tk = str(focus.get("target_kind") or "").strip()
        proj = str(focus.get("project") or "unknown").strip() or "unknown"
        mode = str(focus.get("major_mode") or "fundamental-mode").strip()
        cat = str(focus.get("category") or "other").strip() or "other"
        subtype = str(focus.get("event_subtype") or DwellSynthesizer.SUBTYPE_POINT)
        cmd = str(focus.get("command") or "").strip()
        was_capped = bool(focus.get("was_capped"))
        red_cnt = int(focus.get("redacted_count") or 0)
        edit_ticks = max(0, int(focus.get("edit_ticks") or 0))

        tags = [cat, f"subtype:{subtype}", f"mode:{mode}", f"project:{proj}"]
        if tk:
            tags.append(f"target:{tk}")
        if was_capped:
            tags.append("capped")
        if red_cnt > 0:
            tags.append("redacted")

        metrics: Dict[str, float] = {
            "duration_sec": float(focus.get("duration_sec") or 0.0),
            "idle_cap_sec": float(focus.get("idle_cap_sec") or cls.DEFAULT_IDLE_CAP_SEC),
            "command_count": float(focus.get("command_count") or 0),
            "edit_ticks": float(edit_ticks),
            "redacted_count": float(red_cnt),
        }
        attrs: Dict[str, str] = {
            "host": host,
            "session_id": sess,
            "local_ts": str(focus.get("local_ts") or "").strip(),
            "tz_assumed": str(focus.get("tz_assumed") or "").strip(),
            "target_kind": tk,
            "buffer": buf,
            "file_path": fpath,
            "cwd": cwd,
            "project": proj,
            "major_mode": mode,
            "category": cat,
            "event_subtype": subtype,
            "was_capped": "true" if was_capped else "false",
            "command": cmd,
            "top_commands": ",".join(str(c) for c in (focus.get("top_commands") or ())),
            "format_kind": str(focus.get("format_kind") or "metaqs"),
            "content_sha256": str(focus.get("content_sha256") or ""),
            "source_file": str(focus.get("source_file") or ""),
        }
        for opt_k in ("org_heading", "tramp_method", "tramp_host", "tramp_user"):
            val = str(focus.get(opt_k) or "").strip()
            if val:
                attrs[opt_k] = val
        if focus.get("pid") is not None:
            attrs["pid"] = str(int(focus["pid"]))
        if focus.get("redacted_categories"):
            attrs["redacted_categories"] = ",".join(
                str(c) for c in focus["redacted_categories"]
            )
        return sorted(set(tags)), metrics, attrs

    @classmethod
    def focusToEvent(
        cls,
        focus: Mapping[str, Any],
        account: str = "",
        privacy_tier: str = "private",
    ) -> Dict[str, Any]:
        """Project one synthesized emacs_focus dict into a 17-field QsEvent."""
        start_ms = int(focus.get("start_epoch_ms") or 0)
        end_ms = max(start_ms, int(focus.get("end_epoch_ms") or start_ms))
        host = str(focus.get("host") or "local").strip() or "local"
        sess = str(focus.get("session_id") or "default").strip() or "default"
        buf = str(focus.get("buffer") or "").strip()
        fpath = str(focus.get("file_path") or "").strip()
        cwd = str(focus.get("cwd") or "").strip()
        proj = str(focus.get("project") or "unknown").strip() or "unknown"
        subtype = str(focus.get("event_subtype") or DwellSynthesizer.SUBTYPE_POINT)
        cmd = str(focus.get("command") or "").strip()
        label = buf or Path(fpath or cwd).name if (buf or fpath or cwd) else subtype
        tags, metrics, attrs = cls._buildFocusMeta(focus, host, sess)

        return proto.EventSchema.normalizeEvent(
            {
                "event_id": str(focus.get("event_id") or ""),
                "stream": cls.STREAM_NAME,
                "event_kind": cls.KIND_FOCUS,
                "account": str(account or ""),
                "actor": str(account or "local"),
                "start_epoch_ms": start_ms,
                "end_epoch_ms": end_ms,
                "entity_ref": f"{host}:{sess}",
                "significance": int(focus.get("significance") or 40),
                "privacy_tier": privacy_tier,
                "date_ymd": str(focus.get("date_ymd") or ""),
                "title": f"[{proj}] {label}"[:80],
                "text_body": fpath or cwd or buf or cmd,
                "tags": tags,
                "metrics": metrics,
                "attrs": attrs,
                "payload_json": "",
            },
            default_stream=cls.STREAM_NAME,
            default_account=account,
        )

    def upsertRecords(
        self,
        records: Iterable[Mapping[str, Any]],
        idle_cap_sec: Optional[float] = None,
        day_format: Optional[str] = None,
        reset: bool = False,
    ) -> Dict[str, Any]:
        """Synthesize emacs_focus QsEvents, deduplicate by day, and update index."""
        eff_cap = (
            self.idle_cap_sec if idle_cap_sec is None else max(1.0, float(idle_cap_sec))
        )
        formats = self._targetFormats(day_format)
        if reset:
            self.resetLedgers()

        synthesized = DwellSynthesizer.synthesize(records, idle_cap_sec=eff_cap)
        by_day: Dict[str, List[Dict[str, Any]]] = {}
        skipped_undated = 0
        for focus in synthesized:
            ev = self.focusToEvent(
                focus, account=self.scope, privacy_tier=self.default_privacy_tier
            )
            ymd = str(ev.get("date_ymd") or "")
            if not proto.DayLedgerAdapter.isValidYmd(ymd):
                skipped_undated += 1
                continue
            by_day.setdefault(ymd, []).append(ev)

        added = dedup = intervals_added = points_added = 0
        written_paths: List[Path] = []
        for ymd in sorted(by_day.keys()):
            existing: Dict[str, Dict[str, Any]] = {}
            if not reset:
                for old_ev in self.day_ledger.loadDay(ymd, as_day_record=False):
                    eid = str(old_ev.get("event_id") or "")
                    if eid:
                        existing[eid] = dict(old_ev)
            for ev in by_day[ymd]:
                eid = str(ev["event_id"])
                if eid in existing:
                    dedup += 1
                else:
                    existing[eid] = ev
                    added += 1
                    if int(ev["end_epoch_ms"]) > int(ev["start_epoch_ms"]):
                        intervals_added += 1
                    else:
                        points_added += 1
            ordered = sorted(
                existing.values(),
                key=lambda e: (
                    int(e.get("start_epoch_ms") or 0),
                    0 if int(e.get("end_epoch_ms") or 0) > int(e.get("start_epoch_ms") or 0) else 1,
                    str(e.get("event_id") or ""),
                ),
            )
            written_paths.extend(self._writeDayLedgers(ymd, ordered, formats))

        index = self.rebuildIndex()
        return {
            "scope": self.scope,
            "account": self.account,
            "days_updated": len(by_day),
            "events_added": added,
            "events_deduplicated": dedup,
            "intervals_added": intervals_added,
            "points_added": points_added,
            "skipped_undated": skipped_undated,
            "formats": list(formats),
            "written_paths": [str(p) for p in written_paths],
            "index": index,
        }

    @staticmethod
    def _eventToFocusView(ev: Mapping[str, Any]) -> Dict[str, Any]:
        """Project a stored QsEvent back into a flat summary/search view."""
        attrs = ev.get("attrs") or {}
        metrics = ev.get("metrics") or {}
        start_ms = int(ev.get("start_epoch_ms") or 0)
        end_ms = int(ev.get("end_epoch_ms") or start_ms)
        return {
            "event_id": str(ev.get("event_id") or ""),
            "date_ymd": str(ev.get("date_ymd") or ""),
            "local_ts": str(attrs.get("local_ts") or ""),
            "tz_assumed": str(attrs.get("tz_assumed") or ""),
            "start_epoch_ms": start_ms,
            "end_epoch_ms": end_ms,
            "is_interval": end_ms > start_ms,
            "duration_sec": float(metrics.get("duration_sec") or 0.0),
            "command_count": int(float(metrics.get("command_count") or 0)),
            "edit_ticks": int(float(metrics.get("edit_ticks") or 0)),
            "redacted_count": int(float(metrics.get("redacted_count") or 0)),
            "was_capped": str(attrs.get("was_capped") or "").lower() == "true",
            "host": str(attrs.get("host") or "local"),
            "session_id": str(attrs.get("session_id") or "default"),
            "target_kind": str(attrs.get("target_kind") or ""),
            "buffer": str(attrs.get("buffer") or ""),
            "file_path": str(attrs.get("file_path") or ""),
            "cwd": str(attrs.get("cwd") or ""),
            "project": str(attrs.get("project") or "unknown"),
            "major_mode": str(attrs.get("major_mode") or "fundamental-mode"),
            "category": str(attrs.get("category") or "other"),
            "event_subtype": str(attrs.get("event_subtype") or ""),
            "command": str(attrs.get("command") or ""),
            "org_heading": str(attrs.get("org_heading") or ""),
            "tramp_method": str(attrs.get("tramp_method") or ""),
            "tramp_host": str(attrs.get("tramp_host") or ""),
            "tramp_user": str(attrs.get("tramp_user") or ""),
            "format_kind": str(attrs.get("format_kind") or "metaqs"),
            "title": str(ev.get("title") or ""),
        }

    def _scanStats(self, host_filter: str = "") -> Dict[str, Any]:
        """Scan Tier-2 daily ledgers and return rollup stats (optionally by host)."""
        h_filt = str(host_filter or "").strip().lower()
        matched_dates: List[str] = []
        views: List[Dict[str, Any]] = []
        for ymd in self.day_ledger.listDates():
            day_views: List[Dict[str, Any]] = []
            for ev in self.day_ledger.loadDay(ymd, as_day_record=False):
                if str(ev.get("event_kind") or "") != self.KIND_FOCUS:
                    continue
                view = self._eventToFocusView(ev)
                if h_filt and view["host"].lower() != h_filt:
                    continue
                day_views.append(view)
            if h_filt and not day_views:
                continue
            matched_dates.append(ymd)
            views.extend(day_views)

        summary = DwellSynthesizer.summarizeDwell(views, top_n=10)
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
        """Search emacs_focus events newest-first with regex and metadata filters."""
        rx = (
            re.compile(pattern, re.IGNORECASE if ignore_case else 0)
            if pattern
            else None
        )
        p_filt = str(project or "").strip().lower()
        m_filt = str(major_mode or "").strip().lower()
        h_filt = str(host or "").strip().lower()
        c_filt = str(category or "").strip().lower()
        cap = max(1, int(limit))

        dates = self._scopedDates(
            since_ymd=since_ymd, until_ymd=until_ymd, reverse=True
        )
        matches: List[Dict[str, Any]] = []
        total_matched = 0
        for ymd in dates:
            for ev in reversed(self.day_ledger.loadDay(ymd, as_day_record=False)):
                if str(ev.get("event_kind") or "") != self.KIND_FOCUS:
                    continue
                view = self._eventToFocusView(ev)
                if intervals_only and not view["is_interval"]:
                    continue
                if p_filt and view["project"].lower() != p_filt:
                    continue
                if m_filt and view["major_mode"].lower() != m_filt:
                    continue
                if h_filt and view["host"].lower() != h_filt:
                    continue
                if c_filt and view["category"].lower() != c_filt:
                    continue
                if rx is not None:
                    fields = (
                        view["buffer"],
                        view["file_path"],
                        view["cwd"],
                        view["command"],
                        view["org_heading"],
                        view["tramp_host"],
                        view["title"],
                    )
                    if not any(rx.search(f) for f in fields) and not rx.search(
                        " ".join(fields)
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
