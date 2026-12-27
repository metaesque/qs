"""Unifies Takeout Chrome history visits with local Chrome SQLite and Tier-2."""

from pathlib import Path
import shutil
import sqlite3
import tempfile
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from mxy.qs import proto  # DayLedgerAdapter
from mxy.qs.streams import chrome  # UrlScrubber


class VisitUnifier:
    """Indexes local Chrome visits to deduplicate overlapping Takeout visits."""

    DEFAULT_TOLERANCE_MS = 1000
    WEBKIT_OFFSET_US = 11644473600000000
    LOCAL_STREAM = "chrome"

    def __init__(self, tolerance_ms: int = DEFAULT_TOLERANCE_MS) -> None:
        """Initialize exact and bucketed local Chrome visit signature indexes."""
        self.tolerance_ms: int = max(0, int(tolerance_ms))
        self._bucket_ms: int = max(1, self.tolerance_ms or 1000)
        self._exact: Dict[Tuple[int, str], str] = {}
        self._buckets: Dict[Tuple[int, str], List[Tuple[int, str]]] = {}

    def count(self) -> int:
        """Return number of unique indexed local (utc_ms, url) signatures."""
        return len(self._exact)

    def addLocalVisit(
        self, utc_ms: int, url: str, source: str = "local"
    ) -> bool:
        """Scrub url and register one local Chrome visit signature."""
        ms = int(utc_ms or 0)
        raw_url = str(url or "").strip()
        if ms <= 0 or not raw_url:
            return False
        clean_url = chrome.UrlScrubber.scrubUrl(raw_url)["url"]
        if not clean_url:
            return False
        key = (ms, clean_url)
        if key in self._exact:
            return False
        src = str(source or "local").strip()
        self._exact[key] = src
        b_key = (ms // self._bucket_ms, clean_url)
        self._buckets.setdefault(b_key, []).append((ms, src))
        return True

    def loadTier2(
        self,
        paths: Any,
        profiles: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Index local chrome_visit events from qs/data/stream/chrome/*/days."""
        target_profs = (
            [str(p).strip() for p in profiles if str(p).strip()]
            if profiles is not None
            else list(paths.streamScopes(self.LOCAL_STREAM))
        )
        indexed = 0
        scanned = 0
        used_profs: List[str] = []
        for prof in sorted(set(target_profs)):
            days_dir = paths.streamDir(self.LOCAL_STREAM, prof) / "days"
            if not days_dir.is_dir():
                continue
            adapter = proto.DayLedgerAdapter(
                days_dir, stream=self.LOCAL_STREAM, account=prof
            )
            days = adapter.listDates()
            if not days:
                continue
            used_profs.append(prof)
            src = f"local_tier2:{prof}"
            for day in days:
                for ev in adapter.loadDay(day, as_day_record=False):
                    if ev.get("event_kind") != "chrome_visit":
                        continue
                    scanned += 1
                    attrs = ev.get("attrs") or {}
                    ms = int(ev.get("start_epoch_ms") or 0)
                    url = str(attrs.get("url") or "").strip()
                    if self.addLocalVisit(ms, url, source=src):
                        indexed += 1
        return {
            "profiles": used_profs,
            "scanned": scanned,
            "indexed": indexed,
            "total_signatures": self.count(),
        }

    def loadSqlite(
        self,
        history_path: str | Path,
        profile: str = "sqlite",
    ) -> Dict[str, Any]:
        """Copy local Chrome History SQLite DB to TempDir and index visits."""
        src_path = Path(history_path).expanduser()
        if not src_path.is_file():
            raise FileNotFoundError(
                f"Local Chrome History SQLite DB not found: {src_path}"
            )
        indexed = 0
        scanned = 0
        src_label = f"local_sqlite:{str(profile or src_path.parent.name).strip()}"
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp).resolve() / "History"
            shutil.copy2(src_path, dst)
            for suffix in ("-wal", "-shm"):
                side = src_path.with_name(src_path.name + suffix)
                if side.is_file():
                    shutil.copy2(side, dst.with_name(dst.name + suffix))
            conn = sqlite3.connect(f"file:{dst}?mode=ro", uri=True)
            try:
                conn.execute("PRAGMA query_only = ON")
                cur = conn.execute(
                    "SELECT v.visit_time, u.url "
                    "FROM visits v JOIN urls u ON v.url = u.id"
                )
                for raw_time, raw_url in cur:
                    scanned += 1
                    try:
                        wk_us = int(raw_time)
                    except (TypeError, ValueError):
                        continue
                    unix_us = wk_us - self.WEBKIT_OFFSET_US
                    if unix_us <= 0:
                        continue
                    if self.addLocalVisit(
                        unix_us // 1000, str(raw_url or ""), source=src_label
                    ):
                        indexed += 1
            finally:
                conn.close()
        return {
            "source": src_label,
            "scanned": scanned,
            "indexed": indexed,
            "total_signatures": self.count(),
        }

    def matchVisit(self, visit: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        """Match one Takeout visit against indexed local Chrome signatures."""
        ms = int(visit.get("utc_ms") or visit.get("timestamp_epoch_ms") or 0)
        url = str(visit.get("url") or "").strip()
        if ms <= 0 or not url:
            return None
        exact_src = self._exact.get((ms, url))
        if exact_src is not None:
            return {
                "match_kind": "exact",
                "local_source": exact_src,
                "delta_ms": 0,
            }
        if self.tolerance_ms <= 0:
            return None
        base_bucket = ms // self._bucket_ms
        best: Optional[Tuple[int, str]] = None
        for offset in (-1, 0, 1):
            cands = self._buckets.get((base_bucket + offset, url))
            if not cands:
                continue
            for local_ms, src in cands:
                delta = abs(local_ms - ms)
                if delta <= self.tolerance_ms:
                    if best is None or delta < best[0]:
                        best = (delta, src)
        if best is None:
            return None
        return {
            "match_kind": "tolerance",
            "local_source": best[1],
            "delta_ms": best[0],
        }

    def unifyVisits(
        self,
        visits: Iterable[Mapping[str, Any]],
        *,
        drop_duplicates: bool = False,
    ) -> Dict[str, Any]:
        """Unify Takeout visits against local Chrome signatures without doubles."""
        seen_takeout: Set[Tuple[int, str]] = set()
        out: List[Dict[str, Any]] = []
        total_in = exact_ov = tol_ov = tko_dups = tko_only = 0
        for raw in visits:
            total_in += 1
            ms = int(raw.get("utc_ms") or raw.get("timestamp_epoch_ms") or 0)
            url = str(raw.get("url") or "").strip()
            sig = (ms, url)
            if sig in seen_takeout:
                tko_dups += 1
                continue
            seen_takeout.add(sig)
            hit = self.matchVisit(raw)
            rec = dict(raw)
            if hit is not None:
                if hit["match_kind"] == "exact":
                    exact_ov += 1
                else:
                    tol_ov += 1
                rec["local_overlap"] = True
                rec["local_match_kind"] = hit["match_kind"]
                rec["local_source"] = hit["local_source"]
                rec["local_delta_ms"] = hit["delta_ms"]
                if drop_duplicates:
                    continue
            else:
                tko_only += 1
                rec["local_overlap"] = False
                rec["local_match_kind"] = ""
                rec["local_source"] = ""
                rec["local_delta_ms"] = 0
            out.append(rec)
        return {
            "visits": out,
            "total_in": total_in,
            "kept": len(out),
            "exact_overlaps": exact_ov,
            "tolerance_overlaps": tol_ov,
            "local_overlaps": exact_ov + tol_ov,
            "takeout_dups": tko_dups,
            "takeout_only": tko_only,
        }
