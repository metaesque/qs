"""Tier-2 daily QsEvent ledger and index.json store for the QS food stream."""

import json
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .FoodExportReader import FoodExportReader
from mxy.qs import proto, streams  # EventSchema, BaseTimelineStore


class TimelineStore(streams.BaseTimelineStore):
    """Projects Tier-1 MetaFood records into daily QsEvent ledgers and index."""

    STREAM_NAME: str = "food"
    DEFAULT_DAY_FORMAT: str = streams.BaseTimelineStore.FMT_BOTH

    def recordToEvent(self, rec: Mapping[str, Any]) -> Dict[str, Any]:
        """Convert one normalized Tier-1 food record into a canonical QsEvent."""
        kind = str(rec.get("record_kind") or "food_meal").strip().lower()
        ymd = str(rec.get("date_ymd") or "").strip()
        epoch_ms = int(rec.get("epoch_ms") or 0)
        meal_name = str(rec.get("meal_name") or "meal").strip()
        totals = rec.get("totals") if isinstance(rec.get("totals"), Mapping) else {}
        kcal = round(float(totals.get("kcal") or 0.0), 1)
        prot = round(float(totals.get("protein_g") or 0.0), 1)
        carbs = round(float(totals.get("carbs_g") or 0.0), 1)
        fat = round(float(totals.get("fat_g") or 0.0), 1)
        grams = round(float(rec.get("total_grams") or 0.0), 1)

        title = f"{meal_name}: {kcal:g} kcal, {prot:g}g P ({grams:g}g)"
        body_parts: List[str] = [
            f"kcal={kcal:g} protein_g={prot:g} carbs_g={carbs:g} fat_g={fat:g}"
        ]
        loc = str(rec.get("location") or "").strip()
        if loc:
            body_parts.append(f"location={loc}")
        items = rec.get("items") or ()
        if items:
            labels = ", ".join(
                f"{it.get('label', '?')} ({it.get('grams', 0):g}g)"
                for it in items
                if isinstance(it, Mapping)
            )
            if labels:
                body_parts.append(f"items: {labels}")
        notes = [str(n).strip() for n in (rec.get("notes") or ()) if str(n).strip()]
        if notes:
            body_parts.append("notes: " + "; ".join(notes))

        sha = str(rec.get("content_sha256") or "")
        logical_id = str(rec.get("logical_id") or "")
        event_id = logical_id or f"food:{self.scope}:{ymd}:{sha[:12]}"
        payload = {
            "record_kind": kind,
            "meal_name": meal_name,
            "time_hm": str(rec.get("time_hm") or ""),
            "location": loc,
            "total_grams": grams,
            "meal_count": int(rec.get("meal_count") or 0),
            "totals": dict(totals),
            "items": list(items),
            "notes": notes,
            "unresolved": list(rec.get("unresolved") or ()),
            "content_sha256": sha,
        }
        return proto.EventSchema.normalizeEvent(
            {
                "event_id": event_id,
                "stream": self.STREAM_NAME,
                "event_kind": kind,
                "account": self.scope,
                "start_epoch_ms": epoch_ms,
                "end_epoch_ms": epoch_ms,
                "date_ymd": ymd,
                "title": title,
                "text_body": "\n".join(body_parts),
                "privacy_tier": self.default_privacy_tier,
                "source_ref": str(rec.get("source_file") or ""),
                "payload_json": json.dumps(
                    payload, sort_keys=True, ensure_ascii=False
                ),
            }
        )

    def upsertRecords(
        self,
        records: Sequence[Mapping[str, Any]],
        *,
        day_format: Optional[str] = None,
        rebuild_index: bool = True,
    ) -> Dict[str, Any]:
        """Merge Tier-1 food records into daily QsEvent ledgers idempotently."""
        formats = self._targetFormats(day_format)
        by_day: Dict[str, List[Dict[str, Any]]] = {}
        for rec in records:
            ev = self.recordToEvent(rec)
            ymd = str(ev.get("date_ymd") or "")
            if ymd:
                by_day.setdefault(ymd, []).append(ev)

        written_paths: List[str] = []
        upserted = 0
        for ymd in sorted(by_day.keys()):
            existing = self.day_ledger.loadDay(ymd, as_day_record=False) or []
            merged: Dict[str, Dict[str, Any]] = {
                str(e.get("event_id") or ""): dict(e)
                for e in existing
                if isinstance(e, Mapping) and e.get("event_id")
            }
            for ev in by_day[ymd]:
                merged[str(ev["event_id"])] = ev
                upserted += 1
            ordered = sorted(
                merged.values(),
                key=lambda e: (
                    int(e.get("start_epoch_ms") or 0),
                    str(e.get("event_id") or ""),
                ),
            )
            for fp in self._writeDayLedgers(ymd, ordered, formats):
                written_paths.append(self.paths.lexicalRel(fp))

        idx_summary = self.rebuildIndex() if rebuild_index else self.loadIndex()
        return {
            "scope": self.scope,
            "days_updated": len(by_day),
            "events_upserted": upserted,
            "formats": list(formats),
            "written_paths": written_paths,
            "index": idx_summary,
        }

    @staticmethod
    def _parsePayload(ev: Mapping[str, Any]) -> Dict[str, Any]:
        """Decode optional payload_json dict from one QsEvent record."""
        raw = ev.get("payload_json")
        if isinstance(raw, Mapping):
            return dict(raw)
        if isinstance(raw, str) and raw.strip():
            try:
                parsed = json.loads(raw)
                return dict(parsed) if isinstance(parsed, Mapping) else {}
            except ValueError:
                return {}
        return {}

    def rebuildIndex(self) -> Dict[str, Any]:
        """Scan Tier-2 daily ledgers and atomically persist index.json."""
        dates = self.day_ledger.listDates()
        total_events = 0
        meal_events = 0
        day_events = 0
        kcal_vals: List[float] = []
        prot_vals: List[float] = []

        for ymd in dates:
            events = self.day_ledger.loadDay(ymd, as_day_record=False) or []
            total_events += len(events)
            for ev in events:
                kind = str(ev.get("event_kind") or "")
                payload = self._parsePayload(ev)
                totals = payload.get("totals") or {}
                if kind == "food_meal":
                    meal_events += 1
                elif kind == "food_day":
                    day_events += 1
                    if isinstance(totals, Mapping):
                        kcal_vals.append(float(totals.get("kcal") or 0.0))
                        prot_vals.append(float(totals.get("protein_g") or 0.0))

        payload = {
            "schema_version": 1,
            "stream": self.STREAM_NAME,
            "scope": self.scope,
            "updated_at": self._clock_fn(),
            "day_count": len(dates),
            "event_count": total_events,
            "meal_events": meal_events,
            "day_events": day_events,
            "date_min": dates[0] if dates else None,
            "date_max": dates[-1] if dates else None,
            "mean_daily_kcal": (
                round(sum(kcal_vals) / len(kcal_vals), 1) if kcal_vals else 0.0
            ),
            "mean_daily_protein": (
                round(sum(prot_vals) / len(prot_vals), 1) if prot_vals else 0.0
            ),
            "format_counts": self._countDayFormats(dates),
        }
        return self.writeIndex(payload)

    def stats(self) -> Dict[str, Any]:
        """Return cached index.json summary or rebuild from daily ledgers."""
        cached = self.loadIndex()
        if cached is not None:
            return cached
        return self.rebuildIndex()

    def search(
        self,
        pattern: str,
        *,
        since: Optional[str] = None,
        until: Optional[str] = None,
        case_sensitive: bool = False,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Search food Tier-2 daily ledgers by regex across title and body."""
        flags = 0 if case_sensitive else re.IGNORECASE
        rx = re.compile(str(pattern or "."), flags)
        cap = max(1, int(limit))
        hits: List[Dict[str, Any]] = []
        for ymd in self._scopedDates(since_ymd=since, until_ymd=until, reverse=True):
            events = self.day_ledger.loadDay(ymd, as_day_record=False) or []
            for ev in reversed(events):
                hay = f"{ev.get('title', '')}\n{ev.get('text_body', '')}"
                if rx.search(hay):
                    hits.append(
                        {
                            "date_ymd": ymd,
                            "scope": self.scope,
                            "event_id": str(ev.get("event_id") or ""),
                            "event_kind": str(ev.get("event_kind") or ""),
                            "title": str(ev.get("title") or ""),
                            "text_body": str(ev.get("text_body") or ""),
                        }
                    )
                    if len(hits) >= cap:
                        return hits
        return hits
