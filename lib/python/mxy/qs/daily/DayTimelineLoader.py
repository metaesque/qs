"""Cross-stream Tier-2 daily ledger loader with read-time privacy gating."""

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from mxy import qs  # Paths
from mxy.qs import privacy, proto  # SensitivityClassifier, DayLedgerAdapter, EventFrameStore, EventSchema


class DayTimelineLoader:
    """Loads, normalizes, and privacy-filters per-day events across streams."""

    _DAY_FMTS: Tuple[str, ...] = (
        proto.DayLedgerAdapter.FMT_PBL_GZ,
        proto.DayLedgerAdapter.FMT_PBL,
        proto.DayLedgerAdapter.FMT_JSONL,
    )

    def __init__(
        self,
        paths: Optional[Any] = None,
        classifier: Optional[Any] = None,
        config_path: Optional[str | Path] = None,
    ) -> None:
        """Bind qs.Paths and read-only SensitivityClassifier."""
        self.paths = paths if paths is not None else qs.Paths()
        self.classifier = (
            classifier
            if classifier is not None
            else privacy.SensitivityClassifier.fromPaths(
                self.paths, config_path=config_path
            )
        )

    def discoverStreams(
        self,
        streams: Optional[Sequence[str]] = None,
        scopes: Optional[Sequence[str]] = None,
    ) -> List[Tuple[str, str, Path]]:
        """Discover (stream, scope, days_dir) entries dynamically on disk."""
        root = self.paths.streamRootDir()
        if not root.is_dir():
            return []
        s_filt = {
            self.paths.canonicalStream(str(s).strip()).lower()
            for s in (streams or ())
            if str(s).strip()
        }
        sc_filt = {str(s).strip().lower() for s in (scopes or ()) if str(s).strip()}
        found: List[Tuple[str, str, Path]] = []
        for s_dir in sorted(root.iterdir(), key=lambda p: p.name):
            if not s_dir.is_dir() or s_dir.name.startswith((".", "_")):
                continue
            s_name = s_dir.name
            if s_filt and s_name.lower() not in s_filt:
                continue
            for sc_dir in sorted(s_dir.iterdir(), key=lambda p: p.name):
                if not sc_dir.is_dir() or sc_dir.name.startswith((".", "_")):
                    continue
                if sc_filt and sc_dir.name.lower() not in sc_filt:
                    continue
                days_dir = sc_dir / "days"
                if days_dir.is_dir():
                    found.append((s_name, sc_dir.name, days_dir))
        return found

    def listDates(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        streams: Optional[Sequence[str]] = None,
        scopes: Optional[Sequence[str]] = None,
    ) -> List[str]:
        """Return sorted unique YYYY-MM-DD dates present across streams."""
        if start_date and not proto.DayLedgerAdapter.isValidYmd(start_date):
            raise ValueError(f"Invalid start_date: {start_date!r}")
        if end_date and not proto.DayLedgerAdapter.isValidYmd(end_date):
            raise ValueError(f"Invalid end_date: {end_date!r}")
        dates: Set[str] = set()
        for s_name, sc_name, days_dir in self.discoverStreams(
            streams=streams, scopes=scopes
        ):
            adapter = proto.DayLedgerAdapter(days_dir, stream=s_name, account=sc_name)
            for ymd in adapter.listDates():
                if start_date and ymd < start_date:
                    continue
                if end_date and ymd > end_date:
                    continue
                dates.add(ymd)
        return sorted(dates)

    @classmethod
    def _readRawDay(
        cls, adapter: Any, days_dir: Path, date_ymd: str
    ) -> List[Dict[str, Any]]:
        """Read daily records from nested days/YYYY/ or flat days/ fallback."""
        if adapter.existingPaths(date_ymd):
            return list(adapter.loadDay(date_ymd, as_day_record=False))
        for fmt in cls._DAY_FMTS:
            flat_p = days_dir / f"{date_ymd}.{fmt}"
            if not flat_p.is_file():
                continue
            if fmt == proto.DayLedgerAdapter.FMT_JSONL:
                rows: List[Dict[str, Any]] = []
                for line in flat_p.read_text(encoding="utf-8").splitlines():
                    stripped = line.strip()
                    if stripped:
                        rows.append(json.loads(stripped))
                return rows
            return list(
                proto.EventFrameStore.readEvents(
                    flat_p, recover_tail=True, as_day_record=False
                )
            )
        return []

    @staticmethod
    def _computeDuration(
        start_ms: int,
        end_ms: int,
        attrs: Mapping[str, Any],
        metrics: Mapping[str, Any],
    ) -> float:
        """Compute event duration/dwell in seconds from timestamps or metadata."""
        if end_ms > start_ms > 0:
            return round((end_ms - start_ms) / 1000.0, 3)
        for key in ("dwell_sec", "duration_sec"):
            for src in (metrics, attrs):
                val = src.get(key)
                if val is not None and str(val).strip() != "":
                    try:
                        return round(max(0.0, float(val)), 3)
                    except (TypeError, ValueError):
                        pass
        for key in ("dur_ms", "duration_ms", "dwell_ms"):
            for src in (metrics, attrs):
                val = src.get(key)
                if val is not None and str(val).strip() != "":
                    try:
                        return round(max(0.0, float(val)) / 1000.0, 3)
                    except (TypeError, ValueError):
                        pass
        return 0.0

    @classmethod
    def normalizeEvent(
        cls,
        raw: Mapping[str, Any],
        *,
        stream: str,
        scope: str,
        date_ymd: str,
    ) -> Dict[str, Any]:
        """Normalize a QsEvent or legacy day record into a timeline item."""
        if "record_kind" in raw or (
            "start_epoch_ms" not in raw and "timestamp_epoch" in raw
        ):
            ev = proto.EventSchema.fromDayRecord(
                raw, stream=stream, account=scope
            )
        else:
            ev = proto.EventSchema.normalizeEvent(
                raw, default_stream=stream, default_account=scope
            )
        start_ms = int(ev.get("start_epoch_ms") or 0)
        end_ms = int(ev.get("end_epoch_ms") or start_ms)
        attrs = dict(ev.get("attrs") or {})
        metrics = dict(ev.get("metrics") or {})
        dur_sec = cls._computeDuration(start_ms, end_ms, attrs, metrics)
        if end_ms <= start_ms and dur_sec > 0.0 and start_ms > 0:
            end_ms = start_ms + int(round(dur_sec * 1000.0))
        return {
            "event_id": str(ev.get("event_id") or ""),
            "stream": str(ev.get("stream") or stream),
            "scope": str(scope or ev.get("account") or ""),
            "event_kind": str(ev.get("event_kind") or "event"),
            "actor": str(ev.get("actor") or ""),
            "date_ymd": str(ev.get("date_ymd") or date_ymd),
            "start_epoch_ms": start_ms,
            "end_epoch_ms": end_ms,
            "duration_sec": dur_sec,
            "title": str(ev.get("title") or ""),
            "text_body": str(ev.get("text_body") or ""),
            "entity_ref": str(ev.get("entity_ref") or ""),
            "tags": list(ev.get("tags") or ()),
            "attrs": attrs,
            "metrics": metrics,
            "raw_privacy_tier": str(ev.get("privacy_tier") or "private"),
        }

    def _resolvePolicy(
        self,
        max_tier: str,
        audience: Optional[str],
        allowed_facets: Optional[Sequence[str]],
    ) -> Tuple[str, Optional[str], Optional[Tuple[str, ...]], bool]:
        """Resolve effective max_tier, audience, allowed_facets, and tombstone."""
        eff_aud: Optional[str] = None
        eff_facets: Optional[Tuple[str, ...]] = (
            tuple(allowed_facets) if allowed_facets is not None else None
        )
        zero_tombstone = False
        eff_max = max_tier
        if audience is not None and str(audience).strip():
            preset = self.classifier.resolveAudience(audience)
            eff_aud = preset["audience"]
            eff_max = preset["max_tier"]
            zero_tombstone = bool(preset["zero_tombstone"])
            if eff_facets is None:
                eff_facets = preset["allowed_facets"]
        return (
            self.classifier.normalizeFilter(eff_max),
            eff_aud,
            eff_facets,
            zero_tombstone,
        )

    def loadDay(
        self,
        date_ymd: str,
        *,
        max_tier: str = privacy.SensitivityClassifier.TIER_PERSONAL,
        audience: Optional[str] = None,
        allowed_facets: Optional[Sequence[str]] = None,
        streams: Optional[Sequence[str]] = None,
        scopes: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Load, classify, and privacy-filter all events for one YYYY-MM-DD."""
        if not proto.DayLedgerAdapter.isValidYmd(date_ymd):
            raise ValueError(f"Invalid YYYY-MM-DD date: {date_ymd!r}")
        eff_max, eff_aud, eff_facets, zero_tombstone = self._resolvePolicy(
            max_tier, audience, allowed_facets
        )
        visible: List[Dict[str, Any]] = []
        redacted_by_stream: Dict[str, int] = {}
        stream_counts: Dict[str, int] = {}
        scope_counts: Dict[str, int] = {}
        tier_counts: Dict[str, int] = {
            t: 0 for t in privacy.SensitivityClassifier.TIERS
        }
        total_events = 0
        redacted_count = 0

        for s_name, sc_name, days_dir in self.discoverStreams(
            streams=streams, scopes=scopes
        ):
            adapter = proto.DayLedgerAdapter(days_dir, stream=s_name, account=sc_name)
            for raw in self._readRawDay(adapter, days_dir, date_ymd):
                total_events += 1
                item = self.normalizeEvent(
                    raw, stream=s_name, scope=sc_name, date_ymd=date_ymd
                )
                verdict = self.classifier.classify(
                    {**item, "privacy_tier": item["raw_privacy_tier"]},
                    stream=s_name,
                    scope=sc_name,
                )
                tier = verdict["tier"]
                tier_counts[tier] += 1
                if self.classifier.isAllowed(
                    tier,
                    eff_max,
                    facets=verdict.get("facets"),
                    allowed_facets=eff_facets,
                ):
                    item["privacy_tier"] = tier
                    item["privacy_facets"] = list(verdict.get("facets") or ())
                    item["privacy_reasons"] = list(verdict["reasons"])
                    visible.append(item)
                    stream_counts[s_name] = stream_counts.get(s_name, 0) + 1
                    scope_counts[sc_name] = scope_counts.get(sc_name, 0) + 1
                else:
                    redacted_count += 1
                    redacted_by_stream[s_name] = (
                        redacted_by_stream.get(s_name, 0) + 1
                    )

        visible.sort(
            key=lambda e: (
                int(e["start_epoch_ms"]),
                str(e["stream"]),
                str(e["scope"]),
                str(e["event_id"]),
            )
        )
        return {
            "date_ymd": date_ymd,
            "max_tier": eff_max,
            "audience": eff_aud,
            "allowed_facets": None if eff_facets is None else list(eff_facets),
            "zero_tombstone": zero_tombstone,
            "events": visible,
            "total_events": total_events,
            "visible_count": len(visible),
            "redacted_count": redacted_count,
            "redacted_by_stream": redacted_by_stream,
            "stream_counts": stream_counts,
            "scope_counts": scope_counts,
            "tier_counts": tier_counts,
        }

    def loadRange(
        self,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        *,
        max_tier: str = privacy.SensitivityClassifier.TIER_PERSONAL,
        audience: Optional[str] = None,
        allowed_facets: Optional[Sequence[str]] = None,
        streams: Optional[Sequence[str]] = None,
        scopes: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Load filtered timelines across all discovered dates in [start, end]."""
        eff_max, eff_aud, eff_facets, zero_tombstone = self._resolvePolicy(
            max_tier, audience, allowed_facets
        )
        dates = self.listDates(
            start_date=start_date,
            end_date=end_date,
            streams=streams,
            scopes=scopes,
        )
        days: Dict[str, Dict[str, Any]] = {}
        streams_present: Set[str] = set()
        total_visible = 0
        total_redacted = 0
        for ymd in dates:
            day_doc = self.loadDay(
                ymd,
                max_tier=eff_max,
                audience=eff_aud,
                allowed_facets=eff_facets,
                streams=streams,
                scopes=scopes,
            )
            days[ymd] = day_doc
            total_visible += int(day_doc["visible_count"])
            total_redacted += int(day_doc["redacted_count"])
            streams_present.update(day_doc["stream_counts"].keys())
        return {
            "start_date": start_date or (dates[0] if dates else ""),
            "end_date": end_date or (dates[-1] if dates else ""),
            "max_tier": eff_max,
            "audience": eff_aud,
            "allowed_facets": None if eff_facets is None else list(eff_facets),
            "zero_tombstone": zero_tombstone,
            "dates": dates,
            "days": days,
            "total_visible": total_visible,
            "total_redacted": total_redacted,
            "streams_present": sorted(streams_present),
        }
