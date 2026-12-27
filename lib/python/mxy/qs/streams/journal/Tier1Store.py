"""Tier-1 SeekablePackShard store for Org-mode daily journal files."""

from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set

from .OrgDayParser import OrgDayParser
from mxy.qs import streams  # BaseTier1Store


class Tier1Store(streams.BaseTier1Store):
    """Ingests daily-<year>.org files into UTC-Month Tier-1 pack shards."""

    STREAM_NAME: str = "journal"
    FILE_GLOB: str = "daily-*.org"

    def _discoverTargets(
        self, sources: Sequence[str | Path], **kwargs: Any
    ) -> List[Dict[str, Any]]:
        """Discover daily-*.org files under sources with optional scope filter."""
        scope_filt = str(
            kwargs.get("scope") or kwargs.get("account") or ""
        ).strip().lower()
        seen: Set[Path] = set()
        found: List[Dict[str, Any]] = []
        for raw_src in sources:
            src_p = Path(raw_src).expanduser().resolve()
            if not src_p.exists():
                continue
            cands = (
                [src_p]
                if src_p.is_file() and src_p.suffix.lower() == ".org"
                else sorted(src_p.rglob(self.FILE_GLOB))
            )
            for fp in cands:
                res_p = fp.resolve()
                if res_p in seen or not res_p.is_file():
                    continue
                seen.add(res_p)
                acct = OrgDayParser.normScope(res_p.parent.name)
                if scope_filt and acct.lower() != scope_filt:
                    continue
                found.append(
                    {
                        "account": acct,
                        "path": res_p,
                        "rel_key": f"{acct}/{res_p.name}",
                    }
                )
        found.sort(key=lambda item: item["rel_key"])
        return found

    def _ingestTarget(
        self,
        target: Mapping[str, Any],
        *,
        watermarks: Dict[str, Dict[str, Any]],
        force_rescan: bool,
        dry_run: bool,
        collect_records: bool,
        progress: Any,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Skip unchanged org files or full-rescan edited files into shards."""
        _ = progress
        fp = Path(target["path"])
        key = str(target["rel_key"])
        acct = str(target["account"])
        tz = str(kwargs.get("tz") or self.DEFAULT_TZ)
        st = fp.stat()
        size_bytes = int(st.st_size)
        mtime_ns = int(st.st_mtime_ns)
        prev = watermarks.get(key)
        unchanged = (
            not force_rescan
            and prev is not None
            and int(prev.get("size_bytes") or -1) == size_bytes
            and int(prev.get("mtime_ns") or -1) == mtime_ns
        )
        if unchanged:
            return {
                "file": key,
                "action": "skip",
                "rotated": False,
                "records_parsed": 0,
                "novel": 0,
                "deduplicated": 0,
                "novel_records": [] if collect_records else None,
            }
        recs = OrgDayParser.parseFile(fp, account=acct, tz=tz)
        novel_n, dedup_n, novel_recs = self._storeBatch(recs, dry_run=dry_run)
        if not dry_run:
            plan = {"size_bytes": size_bytes, "mtime_ns": mtime_ns}
            watermarks[key] = self._buildWatermark(
                fp,
                plan,
                size_bytes,
                len(recs),
                extra={"account": acct, "scope": acct},
            )
        return {
            "file": key,
            "action": "full",
            "rotated": bool(prev is not None),
            "records_parsed": len(recs),
            "novel": novel_n,
            "deduplicated": dedup_n,
            "novel_records": novel_recs if collect_records else None,
        }

    def _statsForIngest(self, **kwargs: Any) -> Dict[str, Any]:
        """Compute Tier-1 stats matching ingestSources account/scope filter."""
        filt = str(kwargs.get("scope") or kwargs.get("account") or "").strip()
        return self.stats(scope=filt or None)

    def recordsByScope(
        self, scope: Optional[str] = None
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Group stored Tier-1 journal records by normalized account scope."""
        filt = str(scope or "").strip().lower()
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for rec in self.iterRecords():
            acct = OrgDayParser.normScope(rec.get("account"))
            if filt and acct.lower() != filt:
                continue
            grouped.setdefault(acct, []).append(rec)
        for acct in grouped:
            grouped[acct].sort(
                key=lambda r: (
                    str(r.get("date_ymd") or ""),
                    int(r.get("start_epoch_ms") or 0),
                    int(r.get("seq_index") or 0),
                    str(r.get("logical_id") or ""),
                )
            )
        return {k: grouped[k] for k in sorted(grouped.keys())}

    def stats(
        self,
        scope: Optional[str] = None,
        host: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Return pack-shard, watermark, and account-scope telemetry."""
        base = dict(self._shard.stats())
        wm_map = self.loadWatermarks()
        filt = str(scope or host or "").strip().lower()
        scope_set: Set[str] = set()
        matched_recs = 0
        for rec in self.iterRecords():
            acct = OrgDayParser.normScope(rec.get("account"))
            scope_set.add(acct)
            if filt and acct.lower() == filt:
                matched_recs += 1
        matched_wm = 0
        for key, meta in wm_map.items():
            acct = OrgDayParser.normScope(
                meta.get("account") or meta.get("scope") or key.split("/", 1)[0]
            )
            scope_set.add(acct)
            if filt and acct.lower() == filt:
                matched_wm += 1
        if filt:
            base["record_count"] = matched_recs
            base["tracked_sources"] = matched_wm
            base["scope_filter"] = filt
        else:
            base["tracked_sources"] = len(wm_map)
        base["scopes"] = sorted(scope_set)
        base["granularity"] = self.granularity
        base["watermarks_path"] = str(self.watermarksPath())
        return base
