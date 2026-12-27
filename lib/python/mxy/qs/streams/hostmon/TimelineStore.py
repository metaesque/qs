"""Tier-2 hostmon QsEvent (.pbl.gz + .jsonl) timeline, index, and search store."""

from pathlib import Path
import re
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

from .EpisodeReader import EpisodeReader
from mxy.qs import proto, streams  # DayLedgerAdapter, EventSchema, BaseTimelineStore


class TimelineStore(streams.BaseTimelineStore):
    """Persists hostmon episode QsEvents into per-host Tier-2 daily ledgers."""

    STREAM_NAME: str = "hostmon"
    DEFAULT_SCOPE: str = EpisodeReader.DEFAULT_HOST
    DEFAULT_DAY_FORMAT: str = streams.BaseTimelineStore.FMT_BOTH
    KIND_APP_FOCUS: str = EpisodeReader.KIND_APP_FOCUS
    KIND_HID_IDLE: str = EpisodeReader.KIND_HID_IDLE
    KIND_NET_CONTEXT: str = EpisodeReader.KIND_NET_CONTEXT
    KIND_COMPUTE_BURST: str = EpisodeReader.KIND_COMPUTE_BURST
    KIND_LISTENER_CHANGE: str = EpisodeReader.KIND_LISTENER_CHANGE

    def __init__(
        self,
        paths: Any,
        scope: str = "",
        default_privacy_tier: str = "private",
        day_ledger: Optional[Any] = None,
        day_format: Optional[str] = None,
        clock_fn: Optional[Callable[[], str]] = None,
        *,
        host: str = "",
        account: str = "",
    ) -> None:
        """Bind Paths, normalized host scope, DayLedgerAdapter, and format."""
        eff_scope = EpisodeReader.normHost(
            scope or host or account or self.DEFAULT_SCOPE,
            fallback=self.DEFAULT_SCOPE,
        )
        super().__init__(
            paths=paths,
            scope=eff_scope,
            default_privacy_tier=default_privacy_tier,
            day_ledger=day_ledger,
            day_format=day_format,
            clock_fn=clock_fn,
        )

    @classmethod
    def _buildBody(
        cls,
        kind: str,
        attrs: Mapping[str, str],
        metrics: Mapping[str, float],
    ) -> str:
        """Synthesize a concise searchable text_body from episode attrs/metrics."""
        parts: List[str] = []
        if kind == cls.KIND_APP_FOCUS:
            if attrs.get("app"):
                parts.append(f"app={attrs['app']}")
            if attrs.get("bundle_id"):
                parts.append(f"bundle_id={attrs['bundle_id']}")
            if "samples" in metrics:
                parts.append(f"samples={int(metrics['samples'])}")
        elif kind == cls.KIND_HID_IDLE:
            if "peak_idle_sec" in metrics:
                parts.append(f"peak_idle_sec={metrics['peak_idle_sec']:g}")
        elif kind == cls.KIND_NET_CONTEXT:
            for key in ("primary_iface", "exposure", "remote_hosts"):
                if attrs.get(key):
                    parts.append(f"{key}={attrs[key]}")
            if "established_count" in metrics:
                parts.append(f"peers={int(metrics['established_count'])}")
        elif kind == cls.KIND_COMPUTE_BURST:
            if attrs.get("top_exe"):
                parts.append(f"top_exe={attrs['top_exe']}")
            for key in ("peak_load1", "peak_cpu_pct"):
                if key in metrics:
                    parts.append(f"{key}={metrics[key]:g}")
        elif kind == cls.KIND_LISTENER_CHANGE:
            for key in ("added", "removed", "exposed_added"):
                if attrs.get(key):
                    parts.append(f"{key}={attrs[key]}")
        else:
            for key, val in sorted(attrs.items()):
                if key not in ("host", "local_iso", "end_local_iso", "source_file", "content_sha256") and val:
                    parts.append(f"{key}={val}")
        if float(metrics.get("duration_sec") or 0.0) > 0.0:
            parts.append(f"duration_sec={metrics['duration_sec']:g}")
        return " | ".join(parts)

    @classmethod
    def recordToEvent(
        cls,
        rec: Mapping[str, Any],
        account: str = "",
        privacy_tier: str = "private",
    ) -> Dict[str, Any]:
        """Project one hostmon episode record into a zero-residual QsEvent."""
        raw_attrs = rec.get("attrs") if isinstance(rec.get("attrs"), Mapping) else {}
        host = EpisodeReader.normHost(
            rec.get("host") or raw_attrs.get("host") or account or cls.DEFAULT_SCOPE,
            fallback=cls.DEFAULT_SCOPE,
        )
        kind = str(rec.get("kind") or "episode").strip().lower() or "episode"
        ts = float(rec.get("ts") or 0.0)
        end_ts = max(ts, float(rec.get("end_ts") or ts))
        start_ms = int(rec.get("start_epoch_ms") or round(ts * 1000.0))
        end_ms = max(start_ms, int(rec.get("end_epoch_ms") or round(end_ts * 1000.0)))
        dur = round(
            max(
                0.0,
                float(rec.get("duration_sec"))
                if rec.get("duration_sec") is not None
                else max(0.0, (end_ms - start_ms) / 1000.0),
            ),
            3,
        )

        title = str(rec.get("title") or f"{kind} ({host})").strip()
        ep_id = str(rec.get("episode_id") or "").strip()
        if not ep_id:
            ep_id = EpisodeReader.episodeId(host, kind, ts, end_ts, title)

        attrs: Dict[str, str] = {
            str(k): str(v) for k, v in sorted(raw_attrs.items())
        }
        attrs["host"] = host
        attrs["local_iso"] = str(rec.get("iso") or "")
        attrs["end_local_iso"] = str(rec.get("end_iso") or "")
        attrs["source_file"] = str(rec.get("source_file") or "")
        attrs["content_sha256"] = str(rec.get("content_sha256") or "")
        if rec.get("tz_assumed"):
            attrs["tz_assumed"] = str(rec["tz_assumed"])

        raw_metrics = rec.get("metrics") if isinstance(rec.get("metrics"), Mapping) else {}
        metrics: Dict[str, float] = {}
        for k, v in sorted(raw_metrics.items()):
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                metrics[str(k)] = round(float(v), 4)
        metrics["duration_sec"] = dur

        tags = sorted(
            {cls.STREAM_NAME, kind}
            | {str(t).strip() for t in (rec.get("tags") or ()) if str(t).strip()}
        )
        eff_acct = str(account or host)
        eff_priv = str(rec.get("privacy_tier") or privacy_tier or "private").strip()
        return proto.EventSchema.normalizeEvent(
            {
                "event_id": ep_id,
                "stream": cls.STREAM_NAME,
                "event_kind": kind,
                "account": eff_acct,
                "actor": host,
                "start_epoch_ms": start_ms,
                "end_epoch_ms": end_ms,
                "entity_ref": f"{host}:{kind}",
                "significance": int(rec.get("significance") or 50),
                "privacy_tier": eff_priv or "private",
                "date_ymd": str(rec.get("date_ymd") or ""),
                "title": title,
                "text_body": cls._buildBody(kind, attrs, metrics),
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
        """Merge incoming day QsEvents idempotently by event_id."""
        existing: Dict[str, Dict[str, Any]] = {}
        if not reset:
            for old_ev in self.day_ledger.loadDay(ymd, as_day_record=False):
                eid = str(old_ev.get("event_id") or "")
                if eid:
                    existing[eid] = dict(old_ev)

        counts = {"added": 0, "updated": 0, "dedup": 0}
        for ev in incoming:
            eid = str(ev["event_id"])
            old = existing.get(eid)
            if old is None:
                existing[eid] = ev
                counts["added"] += 1
            elif old != ev:
                existing[eid] = ev
                counts["updated"] += 1
            else:
                counts["dedup"] += 1

        ordered = sorted(
            existing.values(),
            key=lambda e: (
                int(e.get("start_epoch_ms") or 0),
                str(e.get("event_kind") or ""),
                str(e.get("event_id") or ""),
            ),
        )
        return ordered, counts

    def upsertRecords(
        self,
        records: Iterable[Mapping[str, Any]],
        day_format: Optional[str] = None,
        reset: bool = False,
    ) -> Dict[str, Any]:
        """Project hostmon episodes into daily ledgers and atomic index.json."""
        formats = self._targetFormats(day_format)
        if reset:
            self.resetLedgers()

        by_day: Dict[str, List[Dict[str, Any]]] = {}
        skipped_undated = 0
        for rec in records:
            ev = self.recordToEvent(
                rec, account=self.scope, privacy_tier=self.default_privacy_tier
            )
            ymd = str(ev.get("date_ymd") or "")
            if not proto.DayLedgerAdapter.isValidYmd(ymd):
                skipped_undated += 1
                continue
            by_day.setdefault(ymd, []).append(ev)

        totals = {"added": 0, "updated": 0, "dedup": 0}
        written_paths: List[Path] = []
        for ymd in sorted(by_day.keys()):
            ordered, cnt = self._mergeDayEvents(ymd, by_day[ymd], reset=reset)
            for k in totals:
                totals[k] += cnt[k]
            written_paths.extend(self._writeDayLedgers(ymd, ordered, formats))

        index = self.rebuildIndex()
        return {
            "scope": self.scope,
            "account": self.account,
            "days_updated": len(by_day),
            "events_added": totals["added"],
            "events_updated": totals["updated"],
            "events_deduplicated": totals["dedup"],
            "skipped_undated": skipped_undated,
            "formats": list(formats),
            "written_paths": [str(p) for p in written_paths],
            "index": index,
        }

    @classmethod
    def _eventToView(cls, ev: Mapping[str, Any]) -> Dict[str, Any]:
        """Project one stored hostmon QsEvent into a flat search/stats view."""
        attrs = dict(ev.get("attrs") or {})
        metrics = dict(ev.get("metrics") or {})
        start_ms = int(ev.get("start_epoch_ms") or 0)
        end_ms = int(ev.get("end_epoch_ms") or start_ms)
        dur = float(metrics.get("duration_sec") or max(0.0, (end_ms - start_ms) / 1000.0))
        kind = str(ev.get("event_kind") or "")
        return {
            "event_id": str(ev.get("event_id") or ""),
            "event_kind": kind,
            "kind": kind,
            "date_ymd": str(ev.get("date_ymd") or ""),
            "local_iso": str(attrs.get("local_iso") or ""),
            "end_local_iso": str(attrs.get("end_local_iso") or ""),
            "start_epoch_ms": start_ms,
            "end_epoch_ms": end_ms,
            "duration_sec": round(dur, 3),
            "host": str(attrs.get("host") or ev.get("actor") or cls.DEFAULT_SCOPE),
            "title": str(ev.get("title") or ""),
            "text_body": str(ev.get("text_body") or ""),
            "significance": int(ev.get("significance") or 50),
            "privacy_tier": str(ev.get("privacy_tier") or "private"),
            "tags": list(ev.get("tags") or ()),
            "app": str(attrs.get("app") or ""),
            "primary_iface": str(attrs.get("primary_iface") or ""),
            "top_exe": str(attrs.get("top_exe") or ""),
            "attrs": attrs,
            "metrics": metrics,
        }

    def _scanStats(self, host_filter: str = "") -> Dict[str, Any]:
        """Scan Tier-2 daily ledgers and compute hostmon episode rollups."""
        h_filt = EpisodeReader.normHost(host_filter, fallback="") if str(host_filter or "").strip() else ""
        matched_dates: List[str] = []
        by_kind: Dict[str, int] = {}
        app_dwell: Dict[str, float] = {}
        event_count = 0
        total_dur = 0.0
        sec_events = 0

        for ymd in self.day_ledger.listDates():
            day_matched = 0
            for ev in self.day_ledger.loadDay(ymd, as_day_record=False):
                view = self._eventToView(ev)
                if h_filt and EpisodeReader.normHost(view["host"]) != h_filt:
                    continue
                day_matched += 1
                event_count += 1
                kind = view["event_kind"] or "unknown"
                by_kind[kind] = by_kind.get(kind, 0) + 1
                total_dur += float(view["duration_sec"])
                if kind == self.KIND_APP_FOCUS and view["app"]:
                    app_dwell[view["app"]] = round(
                        app_dwell.get(view["app"], 0.0) + float(view["duration_sec"]),
                        3,
                    )
                if kind == self.KIND_LISTENER_CHANGE:
                    sec_events += 1
            if h_filt and day_matched == 0:
                continue
            matched_dates.append(ymd)

        top_apps = [
            {"app": name, "duration_sec": dur}
            for name, dur in sorted(app_dwell.items(), key=lambda p: (-p[1], p[0]))[:10]
        ]
        payload: Dict[str, Any] = {
            "schema_version": 1,
            "stream": self.STREAM_NAME,
            "scope": self.scope,
            "account": self.account,
            "updated_at": self._clock_fn(),
            "day_count": len(matched_dates),
            "event_count": event_count,
            "first_day_ymd": matched_dates[0] if matched_dates else "",
            "last_day_ymd": matched_dates[-1] if matched_dates else "",
            "day_formats": self._countDayFormats(matched_dates),
            "total_duration_sec": round(total_dur, 3),
            "by_kind": {k: by_kind[k] for k in sorted(by_kind.keys())},
            "top_apps": top_apps,
            "security_events": sec_events,
        }
        if h_filt:
            payload["host_filter"] = h_filt
        return payload

    def rebuildIndex(self) -> Dict[str, Any]:
        """Scan all Tier-2 daily ledgers and atomically persist index.json."""
        return self.writeIndex(self._scanStats())

    def stats(self, host: Optional[str] = None) -> Dict[str, Any]:
        """Return persisted index.json summary or host-filtered ledger stats."""
        if host and str(host).strip():
            return self._scanStats(host_filter=str(host))
        return self.loadIndex() or self.rebuildIndex()

    @staticmethod
    def _matchesView(
        view: Mapping[str, Any],
        rx: Optional[re.Pattern[str]],
        kind_filt: str,
        host_filt: str,
        min_duration: Optional[float],
    ) -> bool:
        """Return True when one hostmon event view satisfies all search filters."""
        if kind_filt and view["event_kind"].lower() != kind_filt:
            return False
        if host_filt and EpisodeReader.normHost(view["host"]) != host_filt:
            return False
        if min_duration is not None and float(view["duration_sec"]) < float(min_duration):
            return False
        if rx is not None:
            fields: List[str] = [
                str(view["title"]),
                str(view["text_body"]),
                str(view["event_kind"]),
                str(view["host"]),
                " ".join(str(t) for t in (view.get("tags") or ())),
            ]
            for val in (view.get("attrs") or {}).values():
                fields.append(str(val))
            if not any(rx.search(f) for f in fields) and not rx.search(" ".join(fields)):
                return False
        return True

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
        """Search hostmon Tier-2 ledgers newest-first with kind/duration filters."""
        flags = re.IGNORECASE if ignore_case else 0
        rx = re.compile(pattern, flags) if pattern else None
        kind_filt = str(kind or "").strip().lower()
        if kind_filt == "all":
            kind_filt = ""
        host_filt = EpisodeReader.normHost(host, fallback="") if str(host or "").strip() else ""
        cap = max(1, int(limit))

        dates = self._scopedDates(
            since_ymd=since_ymd, until_ymd=until_ymd, reverse=True
        )
        matches: List[Dict[str, Any]] = []
        total_matched = 0
        for ymd in dates:
            for ev in reversed(self.day_ledger.loadDay(ymd, as_day_record=False)):
                view = self._eventToView(ev)
                if not self._matchesView(view, rx, kind_filt, host_filt, min_duration):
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
