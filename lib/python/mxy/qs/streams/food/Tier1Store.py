"""Tier-1 SeekablePackShard and cursor-watermark store for MetaFood exports."""

from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .FoodExportReader import FoodExportReader
from mxy.qs import streams  # BaseTier1Store


class Tier1Store(streams.BaseTier1Store):
    """Stores deduplicated MetaFood JSONL records in UTC-Month pack shards."""

    STREAM_NAME: str = "food"
    DEFAULT_TZ: str = FoodExportReader.DEFAULT_TZ
    EXTRA_SUM_KEYS = (
        "malformed_lines",
        "filtered_out",
        "meal_records",
        "day_records",
    )

    def _discoverTargets(
        self, sources: Sequence[str | Path], **kwargs: Any
    ) -> List[Dict[str, Any]]:
        """Discover sorted unique *.jsonl and *.jsonl.gz MetaFood exports."""
        _ = kwargs
        files = FoodExportReader.discoverFiles(sources)
        return [
            {
                "path": fp,
                "rel_key": fp.as_posix(),
                "label": fp.name,
            }
            for fp in files
        ]

    @staticmethod
    def _watermarkKey(rel_key: str, scope_filter: str) -> str:
        """Build collision-free watermark key isolating scoped ingest cursors."""
        clean = str(scope_filter or "").strip().lower()
        return f"{rel_key}#scope={clean}" if clean else rel_key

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
        """Incrementally parse one JSONL export, persist shards, and mark cursor."""
        _ = progress
        fp = Path(target["path"]).expanduser().resolve()
        rel_key = str(target.get("rel_key") or fp.as_posix())
        tz = str(kwargs.get("tz") or self.DEFAULT_TZ).strip() or self.DEFAULT_TZ
        scope_filter = str(kwargs.get("scope") or "").strip()
        wm_key = self._watermarkKey(rel_key, scope_filter)
        plan = self._planCursor(
            fp, watermarks.get(wm_key), force_rescan=force_rescan
        )
        if plan["action"] == "skip":
            return {
                "file": rel_key,
                "action": "skip",
                "rotated": False,
                "records_parsed": 0,
                "novel": 0,
                "deduplicated": 0,
                "malformed_lines": 0,
                "filtered_out": 0,
                "meal_records": 0,
                "day_records": 0,
                "novel_records": [] if collect_records else None,
            }

        read_res = FoodExportReader.readFromOffset(
            fp,
            start_offset=int(plan["start_offset"]),
            start_line=int(plan["start_line"]),
            tz=tz,
            scope_filter=scope_filter,
        )
        recs = read_res["records"]
        novel_n, dedup_n, novel_recs = self._storeBatch(
            recs, dry_run=dry_run, id_key="logical_id"
        )
        meal_n = sum(1 for r in recs if r.get("record_kind") == "food_meal")
        day_n = sum(1 for r in recs if r.get("record_kind") == "food_day")
        if not dry_run:
            watermarks[wm_key] = self._buildWatermark(
                fp,
                plan,
                int(read_res["end_offset"]),
                int(read_res["line_number"]),
                extra={"scope_filter": scope_filter, "tz": tz},
            )
        return {
            "file": rel_key,
            "action": plan["action"],
            "rotated": bool(plan["rotated"]),
            "records_parsed": len(recs),
            "novel": novel_n,
            "deduplicated": dedup_n,
            "malformed_lines": int(read_res["malformed_lines"]),
            "filtered_out": int(read_res["filtered_out"]),
            "meal_records": meal_n,
            "day_records": day_n,
            "novel_records": novel_recs if collect_records else None,
        }

    def _statsForIngest(self, **kwargs: Any) -> Dict[str, Any]:
        """Compute Tier-1 summary stats matching optional scope filter."""
        scope = str(kwargs.get("scope") or "").strip() or None
        return self.stats(scope=scope)

    def recordsByScope(
        self, scope: Optional[str] = None
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Group stored Tier-1 food records by normalized scope slug."""
        filt = (
            FoodExportReader.normScope(scope).lower()
            if str(scope or "").strip()
            else ""
        )
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for rec in self.iterRecords():
            rec_scope = FoodExportReader.normScope(str(rec.get("scope") or ""))
            if filt and rec_scope.lower() != filt:
                continue
            grouped.setdefault(rec_scope, []).append(rec)
        for items in grouped.values():
            items.sort(
                key=lambda r: (
                    str(r.get("date_ymd") or ""),
                    int(r.get("epoch_ms") or 0),
                    str(r.get("logical_id") or ""),
                )
            )
        return {k: grouped[k] for k in sorted(grouped.keys())}

    def discoveredScopes(self) -> List[str]:
        """Return sorted unique scope slugs present in Tier-1 shards."""
        return list(self.recordsByScope().keys())

    def stats(
        self,
        host: Optional[str] = None,
        scope: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Return pack-shard, scope, meal/day, and date-span telemetry."""
        base = super().stats(host=host)
        grouped = self.recordsByScope(scope=scope)
        all_recs = [r for items in grouped.values() for r in items]
        dates = sorted(
            {str(r.get("date_ymd") or "") for r in all_recs if r.get("date_ymd")}
        )
        base["record_count"] = len(all_recs)
        base["scopes"] = sorted(grouped.keys())
        base["meal_records"] = sum(
            1 for r in all_recs if r.get("record_kind") == "food_meal"
        )
        base["day_records"] = sum(
            1 for r in all_recs if r.get("record_kind") == "food_day"
        )
        base["date_min"] = dates[0] if dates else None
        base["date_max"] = dates[-1] if dates else None
        if scope:
            base["scope_filter"] = FoodExportReader.normScope(scope)
        return base
