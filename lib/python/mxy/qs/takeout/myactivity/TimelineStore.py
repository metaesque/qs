"""Tier-2 daily QsEvent ledger and 1.5s twin-dedup store for My Activity."""

import json
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

from mxy.qs import proto, streams  # EntryCodec, EventSchema, BaseTimelineStore

from .ActivityNormalizer import ActivityNormalizer
from .ProductSubdirScanner import ProductSubdirScanner


class TimelineStore(streams.BaseTimelineStore):
    """Persists deduplicated My Activity QsEvents in per-day Tier-2 ledgers."""

    STREAM_NAME: str = "gactivity"
    EVENT_KIND: str = "myactivity_event"
    DEFAULT_DAY_FORMAT: str = streams.BaseTimelineStore.FMT_PBL_GZ

    @staticmethod
    def _csvJoin(items: Sequence[str]) -> str:
        """Join deduplicated non-empty string tokens with commas."""
        cleaned = [str(i).strip() for i in items if str(i or "").strip()]
        return ",".join(dict.fromkeys(cleaned))

    @staticmethod
    def _csvSplit(raw: Any) -> List[str]:
        """Split a comma-separated attrs value into non-empty tokens."""
        return [tok.strip() for tok in str(raw or "").split(",") if tok.strip()]

    @staticmethod
    def _safeJsonList(raw: Any) -> List[Dict[str, Any]]:
        """Parse a JSON list string stored inside QsEvent attrs safely."""
        if not raw:
            return []
        try:
            parsed = json.loads(str(raw))
        except (ValueError, TypeError):
            return []
        if not isinstance(parsed, list):
            return []
        return [dict(item) for item in parsed if isinstance(item, Mapping)]

    @classmethod
    def _formatBody(cls, rec: Mapping[str, Any]) -> str:
        """Build searchable body text from subtitles and attached filenames."""
        parts: List[str] = []
        for sub in rec.get("subtitles") or ():
            if isinstance(sub, Mapping):
                name = str(sub.get("name") or "").strip()
                if name and name not in parts:
                    parts.append(name)
        for att in rec.get("attached_files") or ():
            lbl = str(att or "").strip()
            if lbl and lbl not in parts:
                parts.append(lbl)
        return " | ".join(parts)

    def recordToEvent(self, rec: Mapping[str, Any]) -> Dict[str, Any]:
        """Project one normalized My Activity record into a 25-field QsEvent."""
        slug = ProductSubdirScanner.slugFor(
            str(rec.get("product_slug") or rec.get("product_name") or "unknown")
        )
        prod_name = str(rec.get("product_name") or slug).strip()
        verb = str(rec.get("verb") or "activity").strip().lower()
        subject = str(rec.get("subject") or "").strip()
        domain = str(rec.get("domain") or "").strip().lower()
        epoch_ms = int(rec.get("epoch_ms") or 0)
        twin_key = str(rec.get("twin_key") or ActivityNormalizer.twinKey(rec))
        src_fmt = str(rec.get("source_format") or "html").lower()
        urls = [str(u).strip() for u in (rec.get("urls") or ()) if str(u or "").strip()]
        if not urls and rec.get("primary_url"):
            urls = [str(rec["primary_url"]).strip()]
        attrs: Dict[str, str] = {
            "twin_key": twin_key,
            "source_format": src_fmt,
            "source_formats": self._csvJoin(rec.get("source_formats") or [src_fmt]),
            "has_subsec": "1" if rec.get("has_subsec") else "0",
            "content_sha256": str(rec.get("content_sha256") or ""),
            "cell_sha256s": self._csvJoin(rec.get("cell_sha256s") or ()),
            "snapshot_ids": self._csvJoin(rec.get("snapshot_ids") or ()),
            "products": self._csvJoin(rec.get("products") or [prod_name]),
        }
        subs = list(rec.get("subtitles") or ())
        if subs:
            attrs["subtitles_json"] = json.dumps(subs, ensure_ascii=False, separators=(",", ":"))
        sidecars = list(rec.get("sidecar_refs") or ())
        if sidecars:
            attrs["sidecars_json"] = json.dumps(sidecars, ensure_ascii=False, separators=(",", ":"))
        controls = self._csvJoin(rec.get("activity_controls") or ())
        if controls:
            attrs["controls"] = controls
        attached = self._csvJoin(rec.get("attached_files") or ())
        if attached:
            attrs["attached"] = attached
        tags = list(dict.fromkeys(t for t in (self.STREAM_NAME, slug, verb) if t))
        return proto.EventSchema.normalizeEvent({
            "event_id": f"myact:{twin_key}:{epoch_ms}",
            "stream": self.STREAM_NAME,
            "event_kind": self.EVENT_KIND,
            "account": self.scope,
            "subaccount": slug,
            "actor": "google_takeout",
            "start_epoch_ms": epoch_ms,
            "end_epoch_ms": epoch_ms,
            "duration_sec": 0,
            "entity_ref": domain or slug,
            "significance": 0,
            "privacy_tier": self.default_privacy_tier,
            "date_ymd": str(rec.get("date_ymd") or ""),
            "title": str(rec.get("title") or ""),
            "text_body": self._formatBody(rec),
            "src": prod_name,
            "src2": verb,
            "dest": domain,
            "dest2": subject,
            "url": proto.EntryCodec.joinUrls(urls),
            "tags": tags,
            "metrics": {},
            "attrs": attrs,
            "payload_json": "",
        })

    @classmethod
    def eventToRecord(cls, ev: Mapping[str, Any]) -> Dict[str, Any]:
        """Reconstruct a normalized My Activity record from a stored QsEvent."""
        attrs = ev.get("attrs") or {}
        epoch_ms = int(ev.get("start_epoch_ms") or 0)
        epoch_sec = epoch_ms / 1000.0 if epoch_ms > 0 else 0.0
        has_subsec = str(attrs.get("has_subsec") or "") == "1" or (epoch_ms % 1000 != 0)
        src_fmt = str(attrs.get("source_format") or ("json" if has_subsec else "html")).lower()
        urls = proto.EntryCodec.splitUrls(str(ev.get("url") or ""))
        slug = ProductSubdirScanner.slugFor(str(ev.get("subaccount") or ev.get("src") or "unknown"))
        prod_name = str(ev.get("src") or slug).strip()
        verb = str(ev.get("src2") or "activity").strip().lower()
        subject = str(ev.get("dest2") or "").strip()
        rec: Dict[str, Any] = {
            "account": str(ev.get("account") or ""),
            "product_name": prod_name,
            "product_slug": slug,
            "header_title": prod_name,
            "source_format": src_fmt,
            "source_formats": cls._csvSplit(attrs.get("source_formats")) or [src_fmt],
            "title": str(ev.get("title") or ""),
            "verb": verb,
            "subject": subject,
            "primary_url": urls[0] if urls else "",
            "urls": urls,
            "domain": str(ev.get("dest") or ActivityNormalizer.extractDomain(urls[0] if urls else "")),
            "subtitles": cls._safeJsonList(attrs.get("subtitles_json")),
            "products": cls._csvSplit(attrs.get("products")) or [prod_name],
            "activity_controls": cls._csvSplit(attrs.get("controls")),
            "attached_files": cls._csvSplit(attrs.get("attached")),
            "sidecar_refs": cls._safeJsonList(attrs.get("sidecars_json")),
            "timestamp_utc": "",
            "epoch_sec": epoch_sec,
            "epoch_ms": epoch_ms,
            "date_ymd": str(ev.get("date_ymd") or ""),
            "has_subsec": has_subsec,
            "timestamp_raw": "",
            "content_sha256": str(attrs.get("content_sha256") or ""),
            "cell_sha256s": cls._csvSplit(attrs.get("cell_sha256s")),
            "snapshot_ids": cls._csvSplit(attrs.get("snapshot_ids")),
        }
        rec["twin_key"] = str(attrs.get("twin_key") or ActivityNormalizer.twinKey(rec))
        return rec

    def _normalizeIncoming(self, raw: Any) -> Dict[str, Any]:
        """Coerce an ActivityCell or normalized record mapping into record form."""
        if isinstance(raw, Mapping) and "twin_key" in raw and "epoch_ms" in raw:
            return dict(raw)
        return ActivityNormalizer.normalizeCell(raw, account=self.scope)

    def upsertRecords(
        self,
        records: Iterable[Any],
        *,
        day_format: Optional[str] = None,
        reset: bool = False,
        rebuild_index: bool = True,
        max_dt_sec: float = ActivityNormalizer.TWIN_WINDOW_SEC,
    ) -> Dict[str, Any]:
        """Deduplicate 1.5s HTML/JSON twins, merge daily ledgers, and update index."""
        if reset:
            self.resetLedgers()
        incoming = [self._normalizeIncoming(r) for r in records]
        batch_dedup, batch_st = ActivityNormalizer.dedupRecords(
            incoming, max_dt_sec=max_dt_sec
        )
        by_day: Dict[str, List[Dict[str, Any]]] = {}
        for rec in batch_dedup:
            ymd = str(rec.get("date_ymd") or "")
            if self.day_ledger.isValidYmd(ymd):
                by_day.setdefault(ymd, []).append(rec)

        formats = self._targetFormats(day_format)
        written_paths: List[str] = []
        twins_collapsed = int(batch_st["twins_collapsed"])
        json_upgrades = int(batch_st["json_upgrades"])
        events_written = 0

        for ymd in sorted(by_day.keys()):
            existing_evs = self.day_ledger.loadDay(ymd, as_day_record=False)
            existing_recs = [self.eventToRecord(ev) for ev in existing_evs]
            merged_recs, day_st = ActivityNormalizer.dedupRecords(
                existing_recs + by_day[ymd], max_dt_sec=max_dt_sec
            )
            twins_collapsed += int(day_st["twins_collapsed"])
            json_upgrades += int(day_st["json_upgrades"])
            qs_events = [self.recordToEvent(r) for r in merged_recs]
            qs_events.sort(
                key=lambda e: (int(e.get("start_epoch_ms") or 0), str(e.get("event_id") or ""))
            )
            paths_out = self._writeDayLedgers(ymd, qs_events, formats)
            written_paths.extend(self.paths.lexicalRel(p) for p in paths_out)
            events_written += len(qs_events)

        idx_doc = (
            self.rebuildIndex(
                twins_collapsed=twins_collapsed, json_upgrades=json_upgrades
            )
            if rebuild_index
            else (self.loadIndex() or {})
        )
        if rebuild_index:
            written_paths.append(self.paths.lexicalRel(self.indexPath()))
        return {
            "scope": self.scope,
            "days_updated": len(by_day),
            "input_records": len(incoming),
            "events_written": events_written,
            "twins_collapsed": twins_collapsed,
            "json_upgrades": json_upgrades,
            "total_events": int(idx_doc.get("total_events") or events_written),
            "written_paths": written_paths,
        }

    def rebuildIndex(
        self,
        *,
        twins_collapsed: Optional[int] = None,
        json_upgrades: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Scan Tier-2 daily ledgers and atomically persist index.json."""
        prior = self.loadIndex() or {}
        dates = list(self.day_ledger.listDates())
        total_events = 0
        products: Dict[str, Dict[str, Any]] = {}
        verbs: Dict[str, int] = {}
        domains: Dict[str, int] = {}
        for ymd in dates:
            events = self.day_ledger.loadDay(ymd, as_day_record=False)
            total_events += len(events)
            for ev in events:
                slug = str(ev.get("subaccount") or "unknown")
                pname = str(ev.get("src") or slug)
                pinfo = products.setdefault(
                    slug, {"slug": slug, "name": pname, "count": 0, "min_date": ymd, "max_date": ymd}
                )
                pinfo["count"] += 1
                pinfo["min_date"] = min(pinfo["min_date"], ymd)
                pinfo["max_date"] = max(pinfo["max_date"], ymd)
                verb = str(ev.get("src2") or "").strip()
                if verb:
                    verbs[verb] = verbs.get(verb, 0) + 1
                dom = str(ev.get("dest") or "").strip()
                if dom:
                    domains[dom] = domains.get(dom, 0) + 1
        prior_twins = prior.get("twin_stats") or {}
        eff_collapsed = (
            int(prior_twins.get("twins_collapsed") or 0) + int(twins_collapsed)
            if twins_collapsed is not None
            else int(prior_twins.get("twins_collapsed") or 0)
        )
        eff_upgrades = (
            int(prior_twins.get("json_upgrades") or 0) + int(json_upgrades)
            if json_upgrades is not None
            else int(prior_twins.get("json_upgrades") or 0)
        )
        payload: Dict[str, Any] = {
            "schema_version": 1,
            "stream": self.STREAM_NAME,
            "scope": self.scope,
            "days": len(dates),
            "total_events": total_events,
            "product_count": len(products),
            "min_date": dates[0] if dates else "",
            "max_date": dates[-1] if dates else "",
            "products": {k: products[k] for k in sorted(products.keys())},
            "top_verbs": [
                {"verb": k, "count": v}
                for k, v in sorted(verbs.items(), key=lambda p: (-p[1], p[0]))[:15]
            ],
            "top_domains": [
                {"domain": k, "count": v}
                for k, v in sorted(domains.items(), key=lambda p: (-p[1], p[0]))[:15]
            ],
            "twin_stats": {
                "twins_collapsed": eff_collapsed,
                "json_upgrades": eff_upgrades,
            },
            "formats": self._countDayFormats(dates),
            "updated_at": self._clock_fn(),
        }
        return self.writeIndex(payload)

    def stats(self) -> Dict[str, Any]:
        """Return persisted index.json summary or rebuild from daily ledgers."""
        existing = self.loadIndex()
        if existing is not None:
            return existing
        if self.day_ledger.listDates():
            return self.rebuildIndex()
        return {
            "schema_version": 1,
            "stream": self.STREAM_NAME,
            "scope": self.scope,
            "days": 0,
            "total_events": 0,
            "product_count": 0,
            "min_date": "",
            "max_date": "",
            "products": {},
            "top_verbs": [],
            "top_domains": [],
            "twin_stats": {"twins_collapsed": 0, "json_upgrades": 0},
            "formats": {"pbl.gz": 0, "pbl": 0, "jsonl": 0},
            "updated_at": "",
        }

    def listProducts(self) -> List[Dict[str, Any]]:
        """Return per-product Tier-2 summaries sorted by descending count."""
        prods = self.stats().get("products") or {}
        rows = [dict(v) for v in prods.values() if isinstance(v, Mapping)]
        rows.sort(key=lambda r: (-int(r.get("count") or 0), str(r.get("slug") or "")))
        return rows

    def search(
        self,
        pattern: Optional[str] = None,
        *,
        product: Optional[str] = None,
        verb: Optional[str] = None,
        domain: Optional[str] = None,
        since: Optional[str] = None,
        until: Optional[str] = None,
        case_sensitive: bool = False,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Search Tier-2 My Activity ledgers newest-first with metadata filters."""
        flags = 0 if case_sensitive else re.IGNORECASE
        regex = re.compile(pattern, flags) if pattern else None
        prod_slug = ProductSubdirScanner.slugFor(product) if product else ""
        eff_verb = str(verb or "").strip().lower()
        eff_dom = str(domain or "").strip().lower()
        cap = max(1, int(limit))
        hits: List[Dict[str, Any]] = []
        for ymd in self._scopedDates(since_ymd=since, until_ymd=until, reverse=True):
            events = self.day_ledger.loadDay(ymd, as_day_record=False)
            for ev in reversed(events):
                if prod_slug and str(ev.get("subaccount") or "") != prod_slug:
                    continue
                if eff_verb and str(ev.get("src2") or "").lower() != eff_verb:
                    continue
                if eff_dom and eff_dom not in str(ev.get("dest") or "").lower():
                    continue
                haystack = "\n".join([
                    str(ev.get("src") or ""),
                    str(ev.get("src2") or ""),
                    str(ev.get("title") or ""),
                    str(ev.get("text_body") or ""),
                    str(ev.get("dest") or ""),
                    str(ev.get("url") or ""),
                ])
                if regex is not None and not regex.search(haystack):
                    continue
                hits.append(dict(ev))
                if len(hits) >= cap:
                    return hits
        return hits
