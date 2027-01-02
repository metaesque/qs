"""Concrete mxy.qs.Stream for Takeout/Gemini Gems, Skills, and Schedules."""

from pathlib import Path
import tempfile
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set

from .ConfigStore import ConfigStore
from .GemSkillParser import GemSkillParser
from .ScheduleParser import ScheduleParser
from .Tier1Store import Tier1Store
from mxy import qs  # Stream
from mxy.qs import takeout  # ProgressReporter


class GeminiConfigStream(qs.Stream):
    """Ingests Takeout/Gemini into Tier-1 pack shards and Tier-2 config store."""

    STREAM_NAME = "gemini_config"

    def __init__(
        self,
        paths: Optional[Any] = None,
        account: str = "",
        default_privacy_tier: str = "private",
    ) -> None:
        """Initialize GeminiConfigStream bound to Paths and account scope."""
        super().__init__(
            paths=paths,
            account=account,
            default_privacy_tier=default_privacy_tier,
        )

    def tier1Store(self) -> Tier1Store:
        """Return Tier1Store bound to active qs.Paths."""
        return Tier1Store(self.paths)

    def configStore(self, account: Optional[str] = None) -> ConfigStore:
        """Return Tier-2 ConfigStore bound to the effective account."""
        return ConfigStore(self.paths, self.resolveAccount(account))

    def discoverTargets(
        self,
        account: Optional[str] = None,
        snapshot_ids: Optional[Sequence[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Discover Takeout/Gemini snapshot directories for the target account."""
        eff_acct = self.resolveAccount(account)
        if snapshot_ids is not None and len(snapshot_ids) > 0:
            snaps = [str(s).strip() for s in snapshot_ids if str(s).strip()]
        else:
            snaps = self.paths.snapshots(eff_acct)

        targets: List[Dict[str, Any]] = []
        for snap_id in sorted(dict.fromkeys(snaps)):
            g_dir = self.paths.takeoutDir(eff_acct, snap_id) / "Gemini"
            if not g_dir.is_dir():
                if snapshot_ids is not None and len(snapshot_ids) > 0:
                    raise FileNotFoundError(
                        f"Takeout/Gemini directory not found for {snap_id!r}: {g_dir}"
                    )
                continue
            raw_files = Tier1Store.discoverFiles(g_dir)
            m_path = Tier1Store.manifestPathFor(g_dir)
            if not raw_files and not m_path.is_file():
                continue
            targets.append(
                {
                    "account": eff_acct,
                    "snapshot_id": snap_id,
                    "gemini_dir": g_dir,
                    "raw_file_count": len(raw_files),
                    "has_manifest": m_path.is_file(),
                    "manifest_path": m_path,
                }
            )
        return targets

    @staticmethod
    def _parseUnitsFromManifest(
        t1: Tier1Store, manifest_path: Path
    ) -> List[Dict[str, Any]]:
        """Replay Tier-1 manifest units through GemSkillParser and ScheduleParser."""
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp).resolve()
            for unit in t1.iterManifest(manifest_path):
                rel = str(unit.get("rel_path") or "").strip().lstrip("/")
                if not rel or ".." in rel.split("/") or "\\" in rel:
                    continue
                text_val = unit.get("text")
                if text_val is None:
                    continue
                dest = (stage / rel).resolve()
                if not dest.is_relative_to(stage):
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(str(text_val), encoding="utf-8")
            entities = GemSkillParser.parseDir(stage)
            entities.extend(ScheduleParser.parseDir(stage))
        entities.sort(key=lambda e: (e["kind"], e["entity_id"], e["source_rel"]))
        return entities

    @classmethod
    def _parseTarget(
        cls, target: Mapping[str, Any], t1: Tier1Store
    ) -> List[Dict[str, Any]]:
        """Parse entities from raw Takeout/Gemini files or compacted Tier-1 manifest."""
        g_dir = Path(target["gemini_dir"])
        if Tier1Store.discoverFiles(g_dir):
            entities = GemSkillParser.parseDir(g_dir)
            entities.extend(ScheduleParser.parseDir(g_dir))
            entities.sort(
                key=lambda e: (e["kind"], e["entity_id"], e["source_rel"])
            )
            return entities
        m_path = Path(target["manifest_path"])
        if m_path.is_file():
            return cls._parseUnitsFromManifest(t1, m_path)
        return []

    def getRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Compact Takeout/Gemini snapshots into Tier-1 seekable pack shards."""
        eff_acct = self.resolveAccount(kwargs.get("account"))
        targets = self.discoverTargets(eff_acct, kwargs.get("snapshot_ids"))
        remove_orig = bool(kwargs.get("remove_original", False))
        dry_run = bool(kwargs.get("dry_run", False))
        t1 = self.tier1Store()

        per_snap: List[Dict[str, Any]] = []
        novel = dedup = muts = deleted = 0
        for tgt in targets:
            if int(tgt["raw_file_count"]) == 0:
                continue
            res = t1.compactDir(
                tgt["gemini_dir"],
                eff_acct,
                tgt["snapshot_id"],
                remove_original=remove_orig,
                dry_run=dry_run,
            )
            novel += int(res["novel_units"])
            dedup += int(res["dedup_units"])
            muts += int(res["mutations_detected"])
            deleted += len(res["pruned_files"])
            per_snap.append(res)
        return {
            "account": eff_acct,
            "dry_run": dry_run,
            "snapshots_compacted": [r["snapshot_id"] for r in per_snap],
            "novel_units": novel,
            "dedup_units": dedup,
            "mutations_detected": muts,
            "deleted_raw_files": deleted,
            "per_snapshot": per_snap,
        }

    def splitRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Parse Takeout/Gemini snapshots and upsert versioned Tier-2 entities."""
        eff_acct = self.resolveAccount(kwargs.get("account"))
        targets = self.discoverTargets(eff_acct, kwargs.get("snapshot_ids"))
        dry_run = bool(kwargs.get("dry_run", False))
        skip_ingested = bool(kwargs.get("skip_ingested", False))
        t1 = self.tier1Store()
        cstore = self.configStore(eff_acct)

        ingested: Set[str] = set()
        if skip_ingested:
            idx = cstore.loadIndex()
            if idx is not None:
                ingested.update(str(s) for s in (idx.get("ingested_snapshots") or ()))

        created = updated = unchanged = days_written = 0
        processed: List[str] = []
        skipped: List[str] = []
        out_rels: List[str] = []
        for tgt in targets:
            sid = str(tgt["snapshot_id"])
            if skip_ingested and sid in ingested:
                skipped.append(sid)
                continue
            entities = self._parseTarget(tgt, t1)
            processed.append(sid)
            if dry_run:
                created += len(entities)
                continue
            up = cstore.upsertSnapshot(sid, entities)
            created += int(up["created"])
            updated += int(up["updated"])
            unchanged += int(up["unchanged"])
            days_written += int(up["days_written"])
            out_rels.extend(up.get("output_rel_paths") or ())

        return {
            "account": eff_acct,
            "dry_run": dry_run,
            "snapshots_processed": processed,
            "snapshots_skipped": skipped,
            "created": created,
            "updated": updated,
            "unchanged": unchanged,
            "days_written": days_written,
            "totals": cstore.stats(),
            "output_rel_paths": list(dict.fromkeys(out_rels)),
        }

    def ingest(
        self,
        account: Optional[str] = None,
        snapshot_ids: Optional[Sequence[str]] = None,
        *,
        remove_original: bool = True,
        skip_ingested: bool = False,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Run end-to-end Tier-1 compaction and Tier-2 entity/diff ingestion."""
        eff_acct = self.resolveAccount(account)
        rep = takeout.ProgressReporter.coerce(progress)
        if rep is not None:
            rep.emitMessage("gemini_config", f"Scanning Takeout/Gemini for {eff_acct}")
        raw_res = self.getRaw(
            account=eff_acct,
            snapshot_ids=snapshot_ids,
            remove_original=remove_original,
            dry_run=dry_run,
        )
        t2_res = self.splitRaw(
            account=eff_acct,
            snapshot_ids=snapshot_ids,
            skip_ingested=skip_ingested,
            dry_run=dry_run,
        )
        return {
            "stream": self.STREAM_NAME,
            "account": eff_acct,
            "dry_run": bool(dry_run),
            "raw": raw_res,
            "tier2": t2_res,
            "output_rel_paths": list(t2_res.get("output_rel_paths") or ()),
        }

    def diffRevisions(
        self,
        entity_id: Optional[str] = None,
        account: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Return chronological prompt/config revision diffs for account."""
        cstore = self.configStore(account)
        if entity_id:
            return cstore.diffEntity(entity_id)
        return cstore.loadRevisions()

    def stats(self, account: Optional[str] = None) -> Dict[str, Any]:
        """Return combined Tier-1 pack-shard and Tier-2 config store stats."""
        eff_acct = self.resolveAccount(account)
        return {
            "stream": self.STREAM_NAME,
            "account": eff_acct,
            "tier1": self.tier1Store().stats(),
            "tier2": self.configStore(eff_acct).stats(),
        }

    def cleanRaw(self, **kwargs: Any) -> Dict[str, Any]:
        """Audit Tier-2 gemini_config readiness for downstream indexing."""
        eff_acct = self.resolveAccount(kwargs.get("account"))
        t2 = self.configStore(eff_acct).stats()
        return {
            "status": "deferred_phase_3",
            "stream": self.STREAM_NAME,
            "account": eff_acct,
            "privacy_tier": self.default_privacy_tier,
            "ready_entities": int(t2.get("entity_count") or 0),
            "ready_revisions": int(t2.get("revision_count") or 0),
            "by_kind": dict(t2.get("by_kind") or {}),
        }
