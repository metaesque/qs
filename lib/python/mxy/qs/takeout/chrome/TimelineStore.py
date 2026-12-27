"""Tier-2 Chrome Takeout web_visit/bookmark QsEvent ledgers and rollups."""

from collections import Counter
import datetime
import json
from pathlib import Path
import re
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .BookmarksHtmlParser import BookmarksHtmlParser
from .ChromeHistoryStreamer import ChromeHistoryStreamer
from .ChromeMetaParser import ChromeMetaParser
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import proto  # DayLedgerAdapter, EventSchema


class TimelineStore:
    """Persists Chrome Takeout web_visit and bookmark QsEvents and metadata."""

    STREAM_NAME = "chrome_takeout"
    KIND_VISIT = "web_visit"
    KIND_BOOKMARK = "bookmark"
    FMT_BOTH = "both"
    VALID_FORMATS = (
        FMT_BOTH,
        proto.DayLedgerAdapter.FMT_PBL_GZ,
        proto.DayLedgerAdapter.FMT_PBL,
        proto.DayLedgerAdapter.FMT_JSONL,
    )
    _KIND_ORDER = {KIND_VISIT: 0, KIND_BOOKMARK: 1}
    _KIND_ALIASES = {
        "visit": KIND_VISIT,
        "visits": KIND_VISIT,
        "web_visit": KIND_VISIT,
        "bookmark": KIND_BOOKMARK,
        "bookmarks": KIND_BOOKMARK,
    }
    _META_FILES = {
        "bookmarks": "bookmarks.json",
        "extensions": "extensions.json",
        "sync_settings": "sync_settings.json",
    }

    def __init__(
        self,
        paths: Any,
        account: str = "default",
        default_privacy_tier: str = "private",
        day_ledger: Optional[Any] = None,
        day_format: str = FMT_BOTH,
        clock_fn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind Paths, account scope, DayLedgerAdapter, and UTC clock."""
        self.paths = paths
        self.account: str = str(account or "default").strip() or "default"
        self.default_privacy_tier: str = (
            str(default_privacy_tier or "private").strip() or "private"
        )
        self.store_root: Path = paths.streamDir(self.STREAM_NAME, self.account)
        self.day_ledger: Any = day_ledger or proto.DayLedgerAdapter(
            self.store_root / "days",
            stream=self.STREAM_NAME,
            account=self.account,
        )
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

    def _metaPath(self, kind: str) -> Path:
        """Return path for bookmarks.json, extensions.json, or sync_settings.json."""
        fname = self._META_FILES.get(str(kind or "").strip().lower())
        if not fname:
            raise ValueError(f"Unsupported metadata kind: {kind!r}")
        return self.store_root / fname

    @staticmethod
    def _visitSig(visit: Mapping[str, Any]) -> int:
        """Score web_visit significance from transition and search intent."""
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
        account: str = "default",
        privacy_tier: str = "private",
    ) -> Dict[str, Any]:
        """Project one unified Takeout visit dict into a 17-field QsEvent."""
        eff_acct = str(visit.get("account") or account or "default").strip()
        start_ms = int(visit.get("utc_ms") or visit.get("timestamp_epoch_ms") or 0)
        domain = str(visit.get("domain") or "").strip()
        url = str(visit.get("url") or "").strip()
        page_title = str(visit.get("title") or "").strip()
        trans = str(visit.get("transition") or "link").strip()
        s_query = str(visit.get("search_query") or "").strip()
        red_cnt = int(visit.get("redacted_count") or 0)
        overlap = bool(visit.get("local_overlap"))
        delta_ms = int(visit.get("local_delta_ms") or 0)

        tags = [f"transition:{trans}", "local_overlap" if overlap else "takeout_only"]
        if domain:
            tags.append(f"domain:{domain}")
        if s_query:
            tags.append("search")
        if red_cnt > 0:
            tags.append("redacted")
        attrs = {
            "url": url,
            "scheme": str(visit.get("scheme") or ""),
            "domain": domain,
            "path": str(visit.get("path") or ""),
            "page_title": page_title,
            "transition": trans,
            "client_id": str(visit.get("client_id") or ""),
            "source_file": str(visit.get("source_file") or "History.json"),
            "timestamp_utc": str(visit.get("timestamp_utc") or ""),
            "search_query": s_query,
            "search_param": str(visit.get("search_param") or ""),
            "search_engine": str(visit.get("search_engine") or ""),
            "local_overlap": "true" if overlap else "false",
            "local_match_kind": str(visit.get("local_match_kind") or ""),
            "local_source": str(visit.get("local_source") or ""),
            "local_delta_ms": str(delta_ms),
            "redacted_params": ",".join(
                str(p) for p in (visit.get("redacted_params") or ())
            ),
            "content_sha256": str(visit.get("content_sha256") or ""),
        }
        label = page_title or str(visit.get("path") or url)
        return proto.EventSchema.normalizeEvent(
            {
                "event_id": str(visit.get("event_id") or ""),
                "stream": cls.STREAM_NAME,
                "account": eff_acct,
                "event_kind": cls.KIND_VISIT,
                "start_epoch_ms": start_ms,
                "end_epoch_ms": start_ms,
                "title": f"[{domain or eff_acct}] {label}"[:80],
                "text_body": s_query or page_title or url,
                "privacy_tier": str(privacy_tier or "private"),
                "significance": cls._visitSig(visit),
                "tags": tags,
                "metrics": {
                    "redacted_count": float(red_cnt),
                    "local_delta_ms": float(delta_ms),
                },
                "attrs": attrs,
                "payload_json": "",
            }
        )

    @classmethod
    def bookmarkToEvent(
        cls,
        bmk: Mapping[str, Any],
        account: str = "default",
        privacy_tier: str = "private",
    ) -> Dict[str, Any]:
        """Project one normalized bookmark dict into a 17-field QsEvent."""
        eff_acct = str(bmk.get("account") or account or "default").strip()
        start_ms = int(bmk.get("utc_ms") or 0)
        domain = str(bmk.get("domain") or "").strip()
        url = str(bmk.get("url") or "").strip()
        page_title = str(bmk.get("title") or "").strip()
        folders = list(bmk.get("folder_path") or ())
        folder = str(bmk.get("folder") or "/".join(folders)).strip()
        red_cnt = int(bmk.get("redacted_count") or 0)
        tags = ["bookmark"]
        if domain:
            tags.append(f"domain:{domain}")
        if folder:
            tags.append(f"folder:{folder}")
        if red_cnt > 0:
            tags.append("redacted")
        attrs = {
            "bookmark_id": str(bmk.get("bookmark_id") or ""),
            "url": url,
            "scheme": str(bmk.get("scheme") or ""),
            "domain": domain,
            "path": str(bmk.get("path") or ""),
            "page_title": page_title,
            "folder": folder,
            "source_file": str(bmk.get("source_file") or "Bookmarks.html"),
            "timestamp_utc": str(bmk.get("timestamp_utc") or ""),
            "last_modified_utc": str(bmk.get("last_modified_utc") or ""),
            "icon_uri": str(bmk.get("icon_uri") or ""),
            "redacted_params": ",".join(
                str(p) for p in (bmk.get("redacted_params") or ())
            ),
            "content_sha256": str(bmk.get("content_sha256") or ""),
        }
        body = f"{folder}: {page_title or url}" if folder else (page_title or url)
        return proto.EventSchema.normalizeEvent(
            {
                "event_id": str(bmk.get("event_id") or ""),
                "stream": cls.STREAM_NAME,
                "account": eff_acct,
                "event_kind": cls.KIND_BOOKMARK,
                "start_epoch_ms": start_ms,
                "end_epoch_ms": start_ms,
                "title": f"[bmk:{domain or eff_acct}] {page_title or url}"[:80],
                "text_body": body,
                "privacy_tier": str(privacy_tier or "private"),
                "significance": 50,
                "tags": tags,
                "metrics": {
                    "redacted_count": float(red_cnt),
                    "folder_depth": float(len(folders)),
                },
                "attrs": attrs,
                "payload_json": "",
            }
        )

    @classmethod
    def buildFolderTree(cls, bookmarks: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
        """Build deterministic nested folder tree from normalized bookmarks."""
        root: Dict[str, Any] = {"name": "root", "folders": {}, "bookmarks": []}
        for bmk in sorted(
            bookmarks,
            key=lambda b: (
                str(b.get("folder") or ""),
                str(b.get("title") or ""),
                str(b.get("url") or ""),
            ),
        ):
            node = root
            for seg in bmk.get("folder_path") or ():
                label = str(seg).strip()
                if not label:
                    continue
                folders = node["folders"]
                if label not in folders:
                    folders[label] = {"name": label, "folders": {}, "bookmarks": []}
                node = folders[label]
            node["bookmarks"].append(
                {
                    "bookmark_id": str(bmk.get("bookmark_id") or ""),
                    "title": str(bmk.get("title") or ""),
                    "url": str(bmk.get("url") or ""),
                    "domain": str(bmk.get("domain") or ""),
                    "timestamp_utc": str(bmk.get("timestamp_utc") or ""),
                }
            )
        return root

    def loadMeta(self, kind: str = "bookmarks") -> Dict[str, Any]:
        """Load bookmarks.json, extensions.json, or sync_settings.json if present."""
        path = self._metaPath(kind)
        if not path.is_file():
            key = "settings" if kind == "sync_settings" else kind
            return {"account": self.account, "count": 0, key: []}
        return json.loads(path.read_text(encoding="utf-8"))

    def _partitionRecords(
        self,
        records: Iterable[Mapping[str, Any]],
        bookmarks: Optional[Iterable[Mapping[str, Any]]],
        extensions: Optional[Iterable[Mapping[str, Any]]],
        settings: Optional[Iterable[Mapping[str, Any]]],
    ) -> Tuple[
        Dict[str, List[Dict[str, Any]]],
        List[Dict[str, Any]],
        List[Dict[str, Any]],
        List[Dict[str, Any]],
    ]:
        """Partition incoming records into per-day QsEvents and metadata lists."""
        by_day: Dict[str, List[Dict[str, Any]]] = {}
        bmk_list: List[Dict[str, Any]] = []
        ext_list: List[Dict[str, Any]] = []
        set_list: List[Dict[str, Any]] = []
        all_items: List[Mapping[str, Any]] = list(records)
        if bookmarks:
            all_items.extend(bookmarks)
        if extensions:
            all_items.extend(extensions)
        if settings:
            all_items.extend(settings)
        for rec in all_items:
            rk = str(rec.get("record_kind") or "")
            if rk == ChromeHistoryStreamer.RECORD_KIND or (
                not rk and "url" in rec and "folder_path" not in rec
            ):
                ymd = str(rec.get("date_ymd") or "")
                if proto.DayLedgerAdapter.isValidYmd(ymd):
                    ev = self.visitToEvent(
                        rec, self.account, self.default_privacy_tier
                    )
                    by_day.setdefault(ymd, []).append(ev)
            elif rk == BookmarksHtmlParser.RECORD_KIND:
                bmk_list.append(dict(rec))
                ymd = str(rec.get("date_ymd") or "")
                if proto.DayLedgerAdapter.isValidYmd(ymd):
                    ev = self.bookmarkToEvent(
                        rec, self.account, self.default_privacy_tier
                    )
                    by_day.setdefault(ymd, []).append(ev)
            elif rk == ChromeMetaParser.KIND_EXTENSION:
                ext_list.append(dict(rec))
            elif rk == ChromeMetaParser.KIND_SETTING:
                set_list.append(dict(rec))
        return by_day, bmk_list, ext_list, set_list

    def _mergeDay(
        self,
        date_ymd: str,
        incoming: Sequence[Mapping[str, Any]],
        formats: Tuple[str, ...],
        reset: bool,
    ) -> Tuple[int, int, int, int, List[str]]:
        """Deduplicate and atomically write one day's web_visit/bookmark ledger."""
        existing = (
            []
            if reset
            else self.day_ledger.loadDay(date_ymd, as_day_record=False)
        )
        by_id: Dict[str, Dict[str, Any]] = {}
        for ev in existing:
            eid = str(ev.get("event_id") or "")
            if eid:
                by_id[eid] = dict(ev)
        v_add = v_dup = b_add = b_dup = 0
        for ev in incoming:
            eid = str(ev.get("event_id") or "")
            kind = str(ev.get("event_kind") or "")
            if eid in by_id:
                if kind == self.KIND_BOOKMARK:
                    b_dup += 1
                else:
                    v_dup += 1
                continue
            by_id[eid] = dict(ev)
            if kind == self.KIND_BOOKMARK:
                b_add += 1
            else:
                v_add += 1
        ordered = sorted(
            by_id.values(),
            key=lambda e: (
                int(e.get("start_epoch_ms") or 0),
                self._KIND_ORDER.get(str(e.get("event_kind") or ""), 9),
                str(e.get("event_id") or ""),
            ),
        )
        written: List[str] = []
        for fmt in formats:
            res = self.day_ledger.writeDay(date_ymd, ordered, fmt=fmt)
            written.append(str(res["path"]))
        return v_add, v_dup, b_add, b_dup, written

    def _writeMetaFiles(
        self,
        bmk_list: Sequence[Mapping[str, Any]],
        ext_list: Sequence[Mapping[str, Any]],
        set_list: Sequence[Mapping[str, Any]],
        reset: bool,
    ) -> Tuple[int, int, int, List[str]]:
        """Merge and atomically persist bookmarks, extensions, and sync settings."""
        now_utc = self._clock_fn()
        written: List[str] = []
        prev_b = [] if reset else list(self.loadMeta("bookmarks").get("bookmarks") or ())
        b_map = {str(b.get("bookmark_id") or b.get("content_sha256")): dict(b) for b in prev_b}
        for b in bmk_list:
            b_map[str(b.get("bookmark_id") or b.get("content_sha256"))] = dict(b)
        bmks = sorted(
            b_map.values(),
            key=lambda b: (str(b.get("folder") or ""), str(b.get("title") or ""), str(b.get("url") or "")),
        )
        if bmks or reset or bmk_list:
            folders = {str(b.get("folder") or "") for b in bmks if b.get("folder")}
            b_doc = {
                "account": self.account,
                "updated_utc": now_utc,
                "count": len(bmks),
                "folder_count": len(folders),
                "tree": self.buildFolderTree(bmks),
                "bookmarks": bmks,
            }
            b_path = self._metaPath("bookmarks")
            workspace.AtomicFileWriter.write_text_atomic(
                b_path, json.dumps(b_doc, indent=2, ensure_ascii=False) + "\n"
            )
            written.append(str(b_path))

        prev_e = [] if reset else list(self.loadMeta("extensions").get("extensions") or ())
        e_map = {str(e.get("extension_id") or e.get("content_sha256")): dict(e) for e in prev_e}
        for e in ext_list:
            e_map[str(e.get("extension_id") or e.get("content_sha256"))] = dict(e)
        exts = sorted(e_map.values(), key=lambda e: (str(e.get("name") or ""), str(e.get("extension_id") or "")))
        if exts or reset or ext_list:
            e_path = self._metaPath("extensions")
            workspace.AtomicFileWriter.write_text_atomic(
                e_path,
                json.dumps(
                    {"account": self.account, "updated_utc": now_utc, "count": len(exts), "extensions": exts},
                    indent=2,
                    ensure_ascii=False,
                )
                + "\n",
            )
            written.append(str(e_path))

        prev_s = [] if reset else list(self.loadMeta("sync_settings").get("settings") or ())
        s_map = {str(s.get("content_sha256") or s.get("event_id")): dict(s) for s in prev_s}
        for s in set_list:
            s_map[str(s.get("content_sha256") or s.get("event_id"))] = dict(s)
        sets = sorted(s_map.values(), key=lambda s: (str(s.get("section") or ""), str(s.get("setting_key") or "")))
        if sets or reset or set_list:
            s_path = self._metaPath("sync_settings")
            workspace.AtomicFileWriter.write_text_atomic(
                s_path,
                json.dumps(
                    {"account": self.account, "updated_utc": now_utc, "count": len(sets), "settings": sets},
                    indent=2,
                    ensure_ascii=False,
                )
                + "\n",
            )
            written.append(str(s_path))
        return len(bmks), len(exts), len(sets), written

    def upsertRecords(
        self,
        records: Iterable[Mapping[str, Any]],
        *,
        bookmarks: Optional[Iterable[Mapping[str, Any]]] = None,
        extensions: Optional[Iterable[Mapping[str, Any]]] = None,
        settings: Optional[Iterable[Mapping[str, Any]]] = None,
        day_format: Optional[str] = None,
        reset: bool = False,
    ) -> Dict[str, Any]:
        """Upsert unified visits, bookmarks, extensions, and sync settings."""
        formats = self._targetFormats(day_format)
        if reset:
            for old_day in self.day_ledger.listDates():
                self.day_ledger.pruneDay(old_day)
        by_day, bmk_list, ext_list, set_list = self._partitionRecords(
            records, bookmarks, extensions, settings
        )
        written: List[str] = []
        v_add = v_dup = b_add = b_dup = 0
        for date_ymd in sorted(by_day.keys()):
            va, vd, ba, bd, paths_w = self._mergeDay(
                date_ymd, by_day[date_ymd], formats, reset
            )
            v_add += va
            v_dup += vd
            b_add += ba
            b_dup += bd
            written.extend(paths_w)
        b_tot, e_tot, s_tot, meta_w = self._writeMetaFiles(
            bmk_list, ext_list, set_list, reset
        )
        written.extend(meta_w)
        idx = self.rebuildIndex()
        written.append(str(self.indexPath()))
        return {
            "account": self.account,
            "days_updated": len(by_day),
            "visits_added": v_add,
            "visits_deduplicated": v_dup,
            "bookmarks_added": b_add,
            "bookmarks_deduplicated": b_dup,
            "bookmarks_stored": b_tot,
            "extensions_stored": e_tot,
            "settings_stored": s_tot,
            "written_paths": written,
            "index": idx,
        }

    def rebuildIndex(self) -> Dict[str, Any]:
        """Scan Tier-2 daily ledgers and metadata stores to rebuild index.json."""
        dates = self.day_ledger.listDates()
        v_cnt = b_ev_cnt = ov_cnt = tko_only = red_v = red_b = 0
        dom_counts: Counter[str] = Counter()
        q_counts: Counter[str] = Counter()
        fmt_counts: Counter[str] = Counter()
        for date_ymd in dates:
            for fp in self.day_ledger.existingPaths(date_ymd):
                if fp.name.endswith(".pbl.gz"):
                    fmt_counts["pbl.gz"] += 1
                elif fp.name.endswith(".pbl"):
                    fmt_counts["pbl"] += 1
                elif fp.name.endswith(".jsonl"):
                    fmt_counts["jsonl"] += 1
            for ev in self.day_ledger.loadDay(date_ymd, as_day_record=False):
                kind = str(ev.get("event_kind") or "")
                attrs = ev.get("attrs") or {}
                metrics = ev.get("metrics") or {}
                dom = str(attrs.get("domain") or "")
                red = int(float(metrics.get("redacted_count") or 0))
                if kind == self.KIND_VISIT:
                    v_cnt += 1
                    if dom:
                        dom_counts[dom] += 1
                    sq = str(attrs.get("search_query") or "").strip()
                    if sq:
                        q_counts[sq] += 1
                    if attrs.get("local_overlap") == "true":
                        ov_cnt += 1
                    else:
                        tko_only += 1
                    if red > 0:
                        red_v += 1
                elif kind == self.KIND_BOOKMARK:
                    b_ev_cnt += 1
                    if red > 0:
                        red_b += 1
        b_meta = self.loadMeta("bookmarks")
        e_meta = self.loadMeta("extensions")
        s_meta = self.loadMeta("sync_settings")
        idx = {
            "stream": self.STREAM_NAME,
            "account": self.account,
            "updated_utc": self._clock_fn(),
            "day_count": len(dates),
            "first_date": dates[0] if dates else "",
            "last_date": dates[-1] if dates else "",
            "visit_count": v_cnt,
            "bookmark_event_count": b_ev_cnt,
            "bookmark_count": int(b_meta.get("count") or 0),
            "folder_count": int(b_meta.get("folder_count") or 0),
            "extension_count": int(e_meta.get("count") or 0),
            "setting_count": int(s_meta.get("count") or 0),
            "local_overlap_count": ov_cnt,
            "takeout_only_count": tko_only,
            "redacted_visits": red_v,
            "redacted_bookmarks": red_b,
            "day_formats": dict(sorted(fmt_counts.items())),
            "top_domains": [
                {"domain": d, "count": c} for d, c in dom_counts.most_common(15)
            ],
            "top_queries": [
                {"query": q, "count": c} for q, c in q_counts.most_common(15)
            ],
        }
        workspace.AtomicFileWriter.write_text_atomic(
            self.indexPath(), json.dumps(idx, indent=2, ensure_ascii=False) + "\n"
        )
        return idx

    def stats(self) -> Dict[str, Any]:
        """Return cached index.json rollup or rebuild it when absent."""
        idx_p = self.indexPath()
        if idx_p.is_file():
            return json.loads(idx_p.read_text(encoding="utf-8"))
        return self.rebuildIndex()

    def search(
        self,
        *,
        pattern: str = "",
        domain: str = "",
        query: str = "",
        folder: str = "",
        kind: str = "",
        since: str = "",
        until: str = "",
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Search Tier-2 web_visit and bookmark ledgers by regex and facets."""
        want_kind = self._KIND_ALIASES.get(str(kind or "").strip().lower(), "")
        dom_f = str(domain or "").strip().lower()
        q_f = str(query or "").strip().lower()
        fol_f = str(folder or "").strip().lower()
        rx = re.compile(pattern, re.IGNORECASE) if pattern else None
        cap = max(1, int(limit))
        matches: List[Dict[str, Any]] = []
        total = 0
        for date_ymd in self.day_ledger.listDates():
            if since and date_ymd < since:
                continue
            if until and date_ymd > until:
                continue
            for ev in self.day_ledger.loadDay(date_ymd, as_day_record=False):
                ek = str(ev.get("event_kind") or "")
                if want_kind and ek != want_kind:
                    continue
                attrs = ev.get("attrs") or {}
                ev_dom = str(attrs.get("domain") or "").lower()
                ev_q = str(attrs.get("search_query") or "").lower()
                ev_fol = str(attrs.get("folder") or "").lower()
                if dom_f and dom_f not in ev_dom:
                    continue
                if q_f and q_f not in ev_q:
                    continue
                if fol_f and fol_f not in ev_fol:
                    continue
                hay = " ".join(
                    [
                        str(ev.get("title") or ""),
                        str(ev.get("text_body") or ""),
                        str(attrs.get("url") or ""),
                        str(attrs.get("folder") or ""),
                    ]
                )
                if rx is not None and not rx.search(hay):
                    continue
                total += 1
                if len(matches) < cap:
                    matches.append(
                        {
                            "date_ymd": date_ymd,
                            "event_id": str(ev.get("event_id") or ""),
                            "event_kind": ek,
                            "timestamp_utc": str(attrs.get("timestamp_utc") or ""),
                            "domain": str(attrs.get("domain") or ""),
                            "url": str(attrs.get("url") or ""),
                            "title": str(attrs.get("page_title") or ev.get("title") or ""),
                            "query": str(attrs.get("search_query") or ""),
                            "folder": str(attrs.get("folder") or ""),
                            "local_overlap": attrs.get("local_overlap") == "true",
                        }
                    )
        return {
            "account": self.account,
            "total_matched": total,
            "matches": matches,
        }

    def searchBookmarks(
        self,
        *,
        folder: str = "",
        pattern: str = "",
        domain: str = "",
        limit: int = 100,
    ) -> Dict[str, Any]:
        """Search structured bookmarks.json across dated and undated entries."""
        meta = self.loadMeta("bookmarks")
        fol_f = str(folder or "").strip().lower()
        dom_f = str(domain or "").strip().lower()
        rx = re.compile(pattern, re.IGNORECASE) if pattern else None
        cap = max(1, int(limit))
        matches: List[Dict[str, Any]] = []
        total = 0
        for bmk in meta.get("bookmarks") or ():
            b_fol = str(bmk.get("folder") or "").lower()
            b_dom = str(bmk.get("domain") or "").lower()
            if fol_f and fol_f not in b_fol:
                continue
            if dom_f and dom_f not in b_dom:
                continue
            hay = f"{bmk.get('title', '')} {bmk.get('url', '')} {bmk.get('folder', '')}"
            if rx is not None and not rx.search(hay):
                continue
            total += 1
            if len(matches) < cap:
                matches.append(dict(bmk))
        return {
            "account": self.account,
            "total_matched": total,
            "matches": matches,
        }
