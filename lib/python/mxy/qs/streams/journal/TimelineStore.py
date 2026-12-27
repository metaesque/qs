"""Tier-2 daily QsEvent ledger and index store for Org journal entries."""

from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from mxy.qs import proto, streams  # EventSchema, BaseTimelineStore


class TimelineStore(streams.BaseTimelineStore):
    """Projects journal Tier-1 records into per-day canonical QsEvent ledgers."""

    STREAM_NAME: str = "journal"
    EVENT_KIND: str = "journal_entry"

    @staticmethod
    def _buildTitle(src: str, src2: str) -> str:
        """Synthesize a concise timeline card title from topic and subtopic."""
        if src and src2:
            return f"{src}: {src2}"
        return src or src2 or "Journal entry"

    def toQsEvent(self, record: Mapping[str, Any]) -> Dict[str, Any]:
        """Convert one Tier-1 journal record into a 25-field canonical QsEvent."""
        src = str(record.get("src") or "").strip()
        src2 = str(record.get("src2") or "").strip()
        start_ms = int(record.get("start_epoch_ms") or 0)
        dur_sec = int(record.get("duration_sec") or 0)
        end_ms = int(record.get("end_epoch_ms") or start_ms)
        if end_ms < start_ms and dur_sec > 0:
            end_ms = start_ms + dur_sec * 1000
        subaccount = str(record.get("subaccount") or "").strip()
        source_file = str(record.get("source_file") or "").strip()
        attrs: Dict[str, str] = {}
        if source_file:
            attrs["source_file"] = source_file
        day_abbrev = str(record.get("day_abbrev") or "").strip()
        if day_abbrev:
            attrs["day_abbrev"] = day_abbrev
        return proto.EventSchema.normalizeEvent(
            {
                "event_id": str(
                    record.get("logical_id") or record.get("content_sha256") or ""
                ),
                "stream": self.STREAM_NAME,
                "event_kind": self.EVENT_KIND,
                "account": self.scope,
                "subaccount": subaccount,
                "actor": "org_parser",
                "start_epoch_ms": start_ms,
                "end_epoch_ms": end_ms,
                "duration_sec": dur_sec,
                "entity_ref": subaccount or source_file,
                "significance": 0,
                "privacy_tier": self.default_privacy_tier,
                "date_ymd": str(record.get("date_ymd") or ""),
                "title": self._buildTitle(src, src2),
                "text_body": str(record.get("text_body") or ""),
                "src": src,
                "src2": src2,
                "dest": "",
                "dest2": "",
                "url": str(record.get("url") or ""),
                "tags": [self.STREAM_NAME],
                "metrics": {},
                "attrs": attrs,
                "payload_json": "",
            }
        )

    def _rebuildIndex(self) -> Dict[str, Any]:
        """Recompute and persist index.json summary across all day ledgers."""
        dates = list(self.day_ledger.listDates())
        total_events = 0
        topic_counts: Dict[str, int] = {}
        subaccounts: set = set()
        for ymd in dates:
            events = self.day_ledger.loadDay(ymd, as_day_record=False)
            total_events += len(events)
            for ev in events:
                topic = str(ev.get("src") or "").strip()
                if topic:
                    topic_counts[topic] = topic_counts.get(topic, 0) + 1
                sub = str(ev.get("subaccount") or "").strip()
                if sub:
                    subaccounts.add(sub)
        top_topics = sorted(
            topic_counts.items(), key=lambda pair: (-pair[1], pair[0])
        )[:15]
        payload: Dict[str, Any] = {
            "schema_version": 1,
            "stream": self.STREAM_NAME,
            "scope": self.scope,
            "days": len(dates),
            "total_events": total_events,
            "min_date": dates[0] if dates else "",
            "max_date": dates[-1] if dates else "",
            "subaccounts": sorted(subaccounts),
            "top_topics": [{"topic": k, "count": v} for k, v in top_topics],
            "formats": self._countDayFormats(dates),
            "updated_at": self._clock_fn(),
        }
        return self.writeIndex(payload)

    def upsertRecords(
        self,
        records: Sequence[Mapping[str, Any]],
        *,
        day_format: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Project and merge Tier-1 journal records into per-day QsEvent ledgers."""
        by_day: Dict[str, List[Dict[str, Any]]] = {}
        for rec in records:
            ev = self.toQsEvent(rec)
            ymd = ev["date_ymd"]
            if ymd:
                by_day.setdefault(ymd, []).append(ev)

        formats = self._targetFormats(day_format)
        written_paths: List[str] = []
        upserted = 0
        for ymd in sorted(by_day.keys()):
            existing = self.day_ledger.loadDay(ymd, as_day_record=False)
            merged_map: Dict[str, Dict[str, Any]] = {
                str(ev.get("event_id") or ""): dict(ev) for ev in existing
            }
            for ev in by_day[ymd]:
                merged_map[ev["event_id"]] = ev
                upserted += 1
            ordered = sorted(
                merged_map.values(),
                key=lambda e: (int(e.get("start_epoch_ms") or 0), str(e.get("event_id") or "")),
            )
            paths_out = self._writeDayLedgers(ymd, ordered, formats)
            written_paths.extend(self.paths.lexicalRel(p) for p in paths_out)

        idx_doc = self._rebuildIndex()
        written_paths.append(self.paths.lexicalRel(self.indexPath()))
        return {
            "scope": self.scope,
            "days_updated": len(by_day),
            "events_upserted": upserted,
            "total_events": int(idx_doc["total_events"]),
            "written_paths": written_paths,
        }

    def stats(self) -> Dict[str, Any]:
        """Return Tier-2 journal ledger summary stats from index.json."""
        existing = self.loadIndex()
        if existing is not None:
            return existing
        dates = list(self.day_ledger.listDates())
        if dates:
            return self._rebuildIndex()
        return {
            "schema_version": 1,
            "stream": self.STREAM_NAME,
            "scope": self.scope,
            "days": 0,
            "total_events": 0,
            "min_date": "",
            "max_date": "",
            "subaccounts": [],
            "top_topics": [],
            "formats": {"pbl.gz": 0, "pbl": 0, "jsonl": 0},
            "updated_at": "",
        }

    def search(
        self,
        pattern: Optional[str] = None,
        *,
        since: Optional[str] = None,
        until: Optional[str] = None,
        case_sensitive: bool = False,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Search Tier-2 journal daily ledgers by optional regex and date window."""
        flags = 0 if case_sensitive else re.IGNORECASE
        regex = re.compile(pattern, flags) if pattern else None
        cap = max(1, int(limit))
        hits: List[Dict[str, Any]] = []
        for ymd in self._scopedDates(since_ymd=since, until_ymd=until, reverse=True):
            events = self.day_ledger.loadDay(ymd, as_day_record=False)
            for ev in reversed(events):
                haystack = "\n".join(
                    [
                        str(ev.get("src") or ""),
                        str(ev.get("src2") or ""),
                        str(ev.get("title") or ""),
                        str(ev.get("text_body") or ""),
                        str(ev.get("url") or ""),
                        str(ev.get("subaccount") or ""),
                    ]
                )
                if regex is not None and not regex.search(haystack):
                    continue
                hits.append(dict(ev))
                if len(hits) >= cap:
                    return hits
        return hits
