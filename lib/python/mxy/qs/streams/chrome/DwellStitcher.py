"""Chrome visit dwell estimator, search extractor, and session stitcher."""

from collections import Counter
import datetime
import hashlib
import json
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple

from .UrlScrubber import UrlScrubber


class DwellStitcher:
    """Computes native-first visit dwell, search rows, and browsing sessions."""

    DEFAULT_IDLE_CAP_SEC = 300.0
    DEFAULT_GAP_MINUTES = 30.0
    AUTH_CHAIN_WINDOW_MS = 1000
    KIND_VISIT = "chrome_visit"
    KIND_SEARCH = "chrome_search"
    KIND_SESSION = "chrome_session"
    DWELL_NATIVE = "native"
    DWELL_BOUNDED = "bounded_next"
    DWELL_INSTANT = "instant"

    @staticmethod
    def _msToDateYmd(ts_ms: int) -> str:
        """Convert UTC epoch milliseconds into a YYYY-MM-DD date string."""
        if ts_ms <= 0:
            return ""
        dt = datetime.datetime.fromtimestamp(
            ts_ms / 1000.0, tz=datetime.timezone.utc
        )
        return dt.strftime("%Y-%m-%d")

    @staticmethod
    def _makeId(prefix: str, payload: Mapping[str, Any]) -> str:
        """Compute deterministic prefixed 20-hex identifier from payload."""
        blob = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        digest = hashlib.sha256(blob.encode("utf-8")).hexdigest()[:20]
        return f"{prefix}_{digest}"

    @classmethod
    def dedupVisits(
        cls, records: Iterable[Mapping[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Deduplicate by (profile, utc_ms, scrubbed_url) and sort per profile."""
        seen_shas = set()
        kept_by_key: Dict[Tuple[str, int, str], Dict[str, Any]] = {}

        for raw in records:
            ts_ms = int(
                raw.get("utc_ms")
                or raw.get("timestamp_epoch_ms")
                or raw.get("start_epoch_ms")
                or 0
            )
            if ts_ms <= 0:
                continue
            profile = str(raw.get("profile") or "primary").strip() or "primary"
            visit_id = int(raw.get("visit_id") or 0)
            url = str(raw.get("url") or "").strip()
            if not url:
                continue
            sha = str(raw.get("content_sha256") or "")
            key = (profile, ts_ms, url)
            if key in kept_by_key:
                prev = kept_by_key[key]
                if not str(prev.get("title") or "").strip() and str(raw.get("title") or "").strip():
                    prev["title"] = str(raw["title"]).strip()
                continue
            if sha and sha in seen_shas:
                continue
            if sha:
                seen_shas.add(sha)

            rec = dict(raw)
            rec["profile"] = profile
            rec["visit_id"] = visit_id
            rec["utc_ms"] = ts_ms
            rec["timestamp_epoch_ms"] = ts_ms
            rec["url"] = url
            if not rec.get("date_ymd"):
                rec["date_ymd"] = cls._msToDateYmd(ts_ms)
            kept_by_key[key] = rec

        kept = list(kept_by_key.values())
        kept.sort(
            key=lambda r: (
                str(r["profile"]),
                int(r["timestamp_epoch_ms"]),
                int(r["visit_id"]),
                str(r.get("url") or ""),
                str(r.get("content_sha256") or ""),
            )
        )
        return kept

    @staticmethod
    def _isAuthStep(rec: Mapping[str, Any]) -> bool:
        """Return True when record represents a Google auth redirect step."""
        if "is_auth_redirect" in rec:
            return bool(rec["is_auth_redirect"])
        return UrlScrubber.isAuthRedirect(str(rec.get("url") or ""))

    @classmethod
    def _collapseProfileAuth(
        cls,
        items: Sequence[Mapping[str, Any]],
        window_ms: int,
    ) -> List[Dict[str, Any]]:
        """Collapse sub-second Google auth redirect chains for one profile."""
        out: List[Dict[str, Any]] = []
        n = len(items)
        idx = 0
        while idx < n:
            cur = items[idx]
            if not cls._isAuthStep(cur):
                rec = dict(cur)
                rec.setdefault("auth_hops_collapsed", 0)
                rec.setdefault("auth_chain_collapsed", False)
                out.append(rec)
                idx += 1
                continue

            chain_start = idx
            prev_ms = int(cur["timestamp_epoch_ms"])
            end_idx = idx
            while end_idx + 1 < n:
                nxt = items[end_idx + 1]
                nxt_ms = int(nxt["timestamp_epoch_ms"])
                if cls._isAuthStep(nxt) and 0 <= (nxt_ms - prev_ms) <= window_ms:
                    end_idx += 1
                    prev_ms = nxt_ms
                else:
                    break

            auth_len = end_idx - chain_start + 1
            dest_idx: int = -1
            if end_idx + 1 < n:
                cand = items[end_idx + 1]
                cand_ms = int(cand["timestamp_epoch_ms"])
                if not cls._isAuthStep(cand) and 0 <= (cand_ms - prev_ms) <= window_ms:
                    dest_idx = end_idx + 1

            if dest_idx >= 0:
                merged = dict(items[dest_idx])
                merged["auth_hops_collapsed"] = auth_len
                merged["auth_chain_collapsed"] = True
                merged["auth_chain_start_ms"] = int(items[chain_start]["timestamp_epoch_ms"])
                out.append(merged)
                idx = dest_idx + 1
            elif auth_len > 1:
                merged = dict(items[end_idx])
                merged["auth_hops_collapsed"] = auth_len - 1
                merged["auth_chain_collapsed"] = True
                merged["auth_chain_start_ms"] = int(items[chain_start]["timestamp_epoch_ms"])
                out.append(merged)
                idx = end_idx + 1
            else:
                rec = dict(cur)
                rec.setdefault("auth_hops_collapsed", 0)
                rec.setdefault("auth_chain_collapsed", False)
                out.append(rec)
                idx += 1
        return out

    @classmethod
    def collapseAuthChains(
        cls,
        records: Iterable[Mapping[str, Any]],
        max_gap_ms: int = AUTH_CHAIN_WINDOW_MS,
    ) -> List[Dict[str, Any]]:
        """Collapse identical-timestamp or sub-second Google auth redirect chains."""
        window_ms = max(0, int(max_gap_ms))
        ordered = cls.dedupVisits(records)
        by_profile: Dict[str, List[Dict[str, Any]]] = {}
        for rec in ordered:
            by_profile.setdefault(str(rec["profile"]), []).append(rec)

        collapsed: List[Dict[str, Any]] = []
        for _prof, items in sorted(by_profile.items()):
            collapsed.extend(cls._collapseProfileAuth(items, window_ms))

        collapsed.sort(
            key=lambda r: (
                str(r["profile"]),
                int(r["timestamp_epoch_ms"]),
                int(r["visit_id"]),
                str(r.get("url") or ""),
            )
        )
        return collapsed

    @classmethod
    def _computeDwell(
        cls,
        rec: Mapping[str, Any],
        next_start_ms: int,
        cap_ms: int,
    ) -> Tuple[int, float, str, bool]:
        """Compute (end_ms, duration_sec, dwell_source, was_capped) for visit."""
        start_ms = int(rec["timestamp_epoch_ms"])
        native_us = max(0, int(rec.get("visit_duration_us") or 0))
        native_sec = max(0.0, float(rec.get("visit_duration_sec") or 0.0))

        if native_us > 0:
            dur_ms = max(1, int(round(native_us / 1000.0)))
            dur_sec = round(native_us / 1_000_000.0, 3)
            return start_ms + dur_ms, dur_sec, cls.DWELL_NATIVE, False
        if native_sec > 0.0:
            dur_ms = max(1, int(round(native_sec * 1000.0)))
            return start_ms + dur_ms, round(native_sec, 3), cls.DWELL_NATIVE, False

        if next_start_ms > start_ms:
            raw_delta = next_start_ms - start_ms
            was_capped = raw_delta > cap_ms
            eff_ms = min(raw_delta, cap_ms)
            dur_sec = round(eff_ms / 1000.0, 3)
            return start_ms + eff_ms, dur_sec, cls.DWELL_BOUNDED, was_capped

        return start_ms, 0.0, cls.DWELL_INSTANT, False

    @classmethod
    def _normalizeVisit(
        cls,
        rec: Mapping[str, Any],
        next_start_ms: int,
        cap_ms: int,
        idle_cap_sec: float,
    ) -> Dict[str, Any]:
        """Build one normalized chrome_visit record with dwell metadata."""
        start_ms = int(rec["timestamp_epoch_ms"])
        end_ms, dur_sec, src, capped = cls._computeDwell(rec, next_start_ms, cap_ms)
        eid = str(rec.get("event_id") or "").strip()
        if not eid:
            eid = cls._makeId(
                "chv",
                {
                    "profile": rec["profile"],
                    "visit_id": rec["visit_id"],
                    "start_ms": start_ms,
                    "url": rec["url"],
                    "sha": rec.get("content_sha256") or "",
                },
            )
        domain = str(rec.get("domain") or UrlScrubber.normalizeDomain(rec["url"]))
        auth_hops = int(rec.get("auth_hops_collapsed") or 0)
        return {
            "event_id": eid,
            "event_kind": cls.KIND_VISIT,
            "profile": rec["profile"],
            "visit_id": int(rec["visit_id"]),
            "url_id": int(rec.get("url_id") or 0),
            "from_visit": int(rec.get("from_visit") or 0),
            "opener_visit": int(rec.get("opener_visit") or 0),
            "originating_cache_guid": str(rec.get("originating_cache_guid") or ""),
            "visit_time_us": int(rec.get("visit_time_us") or 0),
            "start_epoch_ms": start_ms,
            "end_epoch_ms": end_ms,
            "is_interval": end_ms > start_ms,
            "date_ymd": str(rec.get("date_ymd") or cls._msToDateYmd(start_ms)),
            "timestamp_utc": str(rec.get("timestamp_utc") or ""),
            "duration_sec": dur_sec,
            "dwell_source": src,
            "was_capped": capped,
            "idle_cap_sec": round(float(idle_cap_sec), 3),
            "url": rec["url"],
            "scheme": str(rec.get("scheme") or ""),
            "domain": domain,
            "path": str(rec.get("path") or ""),
            "title": str(rec.get("title") or "").strip(),
            "search_query": str(rec.get("search_query") or "").strip(),
            "search_param": str(rec.get("search_param") or "").strip(),
            "search_engine": str(rec.get("search_engine") or "").strip(),
            "transition": str(rec.get("transition") or "link"),
            "transition_id": int(rec.get("transition_id") or 0),
            "transition_qualifiers": list(rec.get("transition_qualifiers") or ()),
            "visit_source": str(rec.get("visit_source") or ""),
            "source_file": str(rec.get("source_file") or ""),
            "visit_count": int(rec.get("visit_count") or 0),
            "typed_count": int(rec.get("typed_count") or 0),
            "hidden": bool(rec.get("hidden", False)),
            "auth_hops_collapsed": auth_hops,
            "auth_chain_collapsed": bool(auth_hops > 0),
            "redacted_count": int(rec.get("redacted_count") or 0),
            "redacted_params": list(rec.get("redacted_params") or ()),
            "content_sha256": str(rec.get("content_sha256") or ""),
        }

    @classmethod
    def synthesizeVisits(
        cls,
        records: Iterable[Mapping[str, Any]],
        idle_cap_sec: float = DEFAULT_IDLE_CAP_SEC,
        auth_window_ms: int = AUTH_CHAIN_WINDOW_MS,
    ) -> List[Dict[str, Any]]:
        """Synthesize per-profile chrome_visit events after dedup and auth collapse."""
        eff_cap = max(1.0, float(idle_cap_sec))
        cap_ms = max(1000, int(round(eff_cap * 1000.0)))
        cleaned = cls.collapseAuthChains(records, max_gap_ms=auth_window_ms)

        by_profile: Dict[str, List[Dict[str, Any]]] = {}
        for rec in cleaned:
            by_profile.setdefault(str(rec["profile"]), []).append(rec)

        visits: List[Dict[str, Any]] = []
        for _prof, items in sorted(by_profile.items()):
            total = len(items)
            for idx, rec in enumerate(items):
                next_ms = (
                    int(items[idx + 1]["timestamp_epoch_ms"])
                    if idx + 1 < total
                    else 0
                )
                visits.append(cls._normalizeVisit(rec, next_ms, cap_ms, eff_cap))

        visits.sort(
            key=lambda v: (
                int(v["start_epoch_ms"]),
                str(v["profile"]),
                int(v["visit_id"]),
                str(v["event_id"]),
            )
        )
        return visits

    @classmethod
    def extractSearches(
        cls, visits: Iterable[Mapping[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Extract normalized chrome_search rows from visits with query terms."""
        searches: List[Dict[str, Any]] = []
        seen_ids = set()

        for v in visits:
            start_ms = int(v.get("start_epoch_ms") or v.get("timestamp_epoch_ms") or 0)
            if start_ms <= 0:
                continue
            url = str(v.get("url") or "").strip()
            query = str(v.get("search_query") or "").strip()
            param = str(v.get("search_param") or "").strip()
            engine = str(v.get("search_engine") or "").strip()
            if not query and url:
                extracted = UrlScrubber.extractSearch(url)
                query = extracted["query"]
                param = extracted["param"]
                engine = extracted["engine"]
            if not query:
                continue

            profile = str(v.get("profile") or "primary").strip() or "primary"
            visit_id = int(v.get("visit_id") or 0)
            domain = str(v.get("domain") or UrlScrubber.normalizeDomain(url))
            eid = cls._makeId(
                "chs",
                {
                    "profile": profile,
                    "visit_id": visit_id,
                    "start_ms": start_ms,
                    "query": query,
                    "engine": engine,
                },
            )
            if eid in seen_ids:
                continue
            seen_ids.add(eid)
            searches.append(
                {
                    "event_id": eid,
                    "event_kind": cls.KIND_SEARCH,
                    "profile": profile,
                    "visit_id": visit_id,
                    "start_epoch_ms": start_ms,
                    "end_epoch_ms": start_ms,
                    "date_ymd": str(v.get("date_ymd") or cls._msToDateYmd(start_ms)),
                    "timestamp_utc": str(v.get("timestamp_utc") or ""),
                    "query": query,
                    "search_param": param or "q",
                    "search_engine": engine or domain,
                    "domain": domain,
                    "url": url,
                    "title": str(v.get("title") or "").strip(),
                    "transition": str(v.get("transition") or "generated"),
                    "redacted_count": int(v.get("redacted_count") or 0),
                    "redacted_params": list(v.get("redacted_params") or ()),
                    "content_sha256": str(v.get("content_sha256") or ""),
                }
            )

        searches.sort(
            key=lambda s: (
                int(s["start_epoch_ms"]),
                str(s["profile"]),
                int(s["visit_id"]),
                str(s["event_id"]),
            )
        )
        return searches

    @classmethod
    def _makeSession(
        cls,
        profile: str,
        burst: Sequence[Mapping[str, Any]],
        gap_minutes: float,
    ) -> Dict[str, Any]:
        """Build one gap-stitched chrome_session summary dictionary."""
        first = burst[0]
        start_ms = int(first["start_epoch_ms"])
        end_ms = max(
            int(v.get("end_epoch_ms") or v["start_epoch_ms"]) for v in burst
        )
        end_ms = max(start_ms, end_ms)
        dom_counts: Counter[str] = Counter()
        trans_counts: Counter[str] = Counter()
        active_dwell = 0.0
        search_cnt = 0
        red_cnt = 0

        for v in burst:
            dom = str(v.get("domain") or "").strip()
            if dom:
                dom_counts[dom] += 1
            tr = str(v.get("transition") or "link")
            trans_counts[tr] += 1
            active_dwell += max(0.0, float(v.get("duration_sec") or 0.0))
            if str(v.get("search_query") or "").strip():
                search_cnt += 1
            red_cnt += int(v.get("redacted_count") or 0)

        top_doms = [d for d, _ in dom_counts.most_common(5)]
        top_trans = [t for t, _ in trans_counts.most_common(5)]
        date_ymd = str(first.get("date_ymd") or cls._msToDateYmd(start_ms))
        eid = cls._makeId(
            "chses",
            {
                "profile": profile,
                "date_ymd": date_ymd,
                "start_ms": start_ms,
                "first_event_id": first.get("event_id") or "",
            },
        )
        return {
            "event_id": eid,
            "event_kind": cls.KIND_SESSION,
            "profile": profile,
            "start_epoch_ms": start_ms,
            "end_epoch_ms": end_ms,
            "date_ymd": date_ymd,
            "duration_sec": round((end_ms - start_ms) / 1000.0, 3),
            "active_dwell_sec": round(active_dwell, 3),
            "visit_count": len(burst),
            "search_count": search_cnt,
            "unique_domains": len(dom_counts),
            "top_domains": top_doms,
            "top_transitions": top_trans,
            "gap_minutes": round(float(gap_minutes), 3),
            "redacted_count": red_cnt,
        }

    @classmethod
    def buildSessions(
        cls,
        visits: Sequence[Mapping[str, Any]],
        gap_minutes: float = DEFAULT_GAP_MINUTES,
    ) -> List[Dict[str, Any]]:
        """Group chrome_visit records per profile into gap-stitched sessions."""
        eff_gap = max(0.1, float(gap_minutes))
        gap_ms = int(round(eff_gap * 60.0 * 1000.0))
        by_profile: Dict[str, List[Mapping[str, Any]]] = {}

        for v in visits:
            start_ms = int(v.get("start_epoch_ms") or v.get("timestamp_epoch_ms") or 0)
            if start_ms <= 0:
                continue
            prof = str(v.get("profile") or "primary").strip() or "primary"
            by_profile.setdefault(prof, []).append(v)

        sessions: List[Dict[str, Any]] = []
        for prof, items in sorted(by_profile.items()):
            ordered = sorted(
                items,
                key=lambda v: (
                    int(v.get("start_epoch_ms") or v.get("timestamp_epoch_ms") or 0),
                    int(v.get("visit_id") or 0),
                    str(v.get("event_id") or ""),
                ),
            )
            burst: List[Mapping[str, Any]] = []
            prev_anchor = 0
            for v in ordered:
                st = int(v.get("start_epoch_ms") or v.get("timestamp_epoch_ms") or 0)
                en = max(st, int(v.get("end_epoch_ms") or st))
                if burst and (st - prev_anchor) > gap_ms:
                    sessions.append(cls._makeSession(prof, burst, eff_gap))
                    burst = []
                burst.append(v)
                prev_anchor = max(prev_anchor, en)
            if burst:
                sessions.append(cls._makeSession(prof, burst, eff_gap))

        sessions.sort(
            key=lambda s: (int(s["start_epoch_ms"]), str(s["profile"]), str(s["event_id"]))
        )
        return sessions

    @classmethod
    def stitchAll(
        cls,
        records: Iterable[Mapping[str, Any]],
        idle_cap_sec: float = DEFAULT_IDLE_CAP_SEC,
        gap_minutes: float = DEFAULT_GAP_MINUTES,
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Synthesize visits, searches, and gap-stitched sessions in one pass."""
        visits = cls.synthesizeVisits(records, idle_cap_sec=idle_cap_sec)
        searches = cls.extractSearches(visits)
        sessions = cls.buildSessions(visits, gap_minutes=gap_minutes)
        return {
            "visits": visits,
            "searches": searches,
            "sessions": sessions,
        }

    @classmethod
    def summarize(
        cls,
        visits: Sequence[Mapping[str, Any]],
        searches: Sequence[Mapping[str, Any]] = (),
        sessions: Sequence[Mapping[str, Any]] = (),
        top_n: int = 10,
    ) -> Dict[str, Any]:
        """Aggregate dwell seconds, domain, query, auth-collapse, and profile stats."""
        total_dwell = 0.0
        native_cnt = est_cnt = capped_cnt = red_visits = auth_chains = auth_hops = 0
        dom_visits: Counter[str] = Counter()
        dom_dwell: Counter[str] = Counter()
        trans_cnt: Counter[str] = Counter()
        query_cnt: Counter[str] = Counter()
        prof_visits: Counter[str] = Counter()
        prof_dwell: Counter[str] = Counter()

        for v in visits:
            dur = max(0.0, float(v.get("duration_sec") or 0.0))
            total_dwell += dur
            src = str(v.get("dwell_source") or "")
            if src == cls.DWELL_NATIVE:
                native_cnt += 1
            elif src == cls.DWELL_BOUNDED:
                est_cnt += 1
            if v.get("was_capped"):
                capped_cnt += 1
            if int(v.get("redacted_count") or 0) > 0:
                red_visits += 1
            hops = int(v.get("auth_hops_collapsed") or 0)
            if hops > 0:
                auth_chains += 1
                auth_hops += hops
            dom = str(v.get("domain") or "").strip() or "unknown"
            dom_visits[dom] += 1
            dom_dwell[dom] += dur
            trans_cnt[str(v.get("transition") or "link")] += 1
            prof = str(v.get("profile") or "primary")
            prof_visits[prof] += 1
            prof_dwell[prof] += dur

        for s in searches:
            q = str(s.get("query") or s.get("search_query") or "").strip().lower()
            if q:
                query_cnt[q] += 1

        cap = max(1, int(top_n))
        ranked_doms = sorted(
            dom_visits.keys(),
            key=lambda d: (-dom_visits[d], -round(dom_dwell[d], 3), d),
        )[:cap]
        top_domains = [
            {"domain": d, "visits": int(dom_visits[d]), "dwell_sec": round(dom_dwell[d], 3)}
            for d in ranked_doms
        ]
        top_queries = [
            {"query": q, "count": int(c)}
            for q, c in sorted(query_cnt.items(), key=lambda p: (-p[1], p[0]))[:cap]
        ]
        profiles = {
            p: {"visits": int(prof_visits[p]), "dwell_sec": round(prof_dwell[p], 3)}
            for p in sorted(prof_visits.keys())
        }
        return {
            "visit_count": len(visits),
            "search_count": len(searches),
            "session_count": len(sessions),
            "total_dwell_sec": round(total_dwell, 3),
            "native_dwell_count": native_cnt,
            "estimated_dwell_count": est_cnt,
            "capped_count": capped_cnt,
            "redacted_visits": red_visits,
            "auth_chains_collapsed": auth_chains,
            "auth_hops_collapsed": auth_hops,
            "unique_domains": len(dom_visits),
            "top_domains": top_domains,
            "top_queries": top_queries,
            "transitions": dict(sorted(trans_cnt.items(), key=lambda p: (-p[1], p[0]))),
            "profiles": profiles,
        }
