"""Chronological Tier-1 pack-shard migrator with parity-gated monolith cleanup."""

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from .AtomicUnitStore import AtomicUnitStore
from .MutationDetector import MutationDetector
from .SnapshotManifestStore import SnapshotManifestStore
from mxy import qs  # Paths
from mxy.qs import takeout  # HtmlReader, JsonReader, ProgressReporter


class Tier1Migrator:
    """Migrates existing Takeout snapshots and legacy cells into Tier-1 shards."""

    def __init__(
        self,
        paths: Optional[Any] = None,
        stream: Optional[str] = None,
        storage_mode: str = AtomicUnitStore.MODE_PACK_SHARD,
        clock_fn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind Paths, target stream slug, storage mode, and optional clock."""
        self.paths = paths if paths is not None else qs.Paths()
        self.stream: str = str(stream or self.paths.STREAM_GEMINI).strip().lower()
        self.storage_mode: str = str(
            storage_mode or AtomicUnitStore.MODE_PACK_SHARD
        ).strip().lower()
        self._clock_fn = clock_fn

    def _streamCasDir(self) -> Path:
        """Return Tier-1 stream_cas directory for this migrator's stream."""
        return self.paths.streamCasDir(self.stream)

    def _resolveAccounts(self, account: Optional[str] = None) -> List[str]:
        """Resolve explicit account or all discovered local QS accounts."""
        if account and str(account).strip():
            return [str(account).strip()]
        return list(self.paths.accounts())

    @staticmethod
    def _findRawActivity(act_dir: Path) -> Tuple[Optional[Path], str]:
        """Locate raw MyActivity.json or MyActivity.html inside act_dir."""
        json_p = act_dir / takeout.HtmlReader.JSON_FILENAME
        if json_p.is_file():
            return json_p, "json"
        html_p = act_dir / takeout.HtmlReader.HTML_FILENAME
        if html_p.is_file():
            return html_p, "html"
        return None, ""

    @staticmethod
    def _hashFile(src_file: Path) -> Tuple[int, str]:
        """Stream src_file in 1 MiB chunks and return (size_bytes, sha256)."""
        sha_h = hashlib.sha256()
        total = 0
        with src_file.open("rb") as fh:
            while True:
                blk = fh.read(1024 * 1024)
                if not blk:
                    break
                sha_h.update(blk)
                total += len(blk)
        return total, sha_h.hexdigest()

    def discoverTargets(
        self,
        account: Optional[str] = None,
        snapshots: Optional[Sequence[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Discover chronological snapshot targets containing raw or manifest files."""
        req_snaps = (
            {str(s).strip() for s in snapshots if str(s).strip()}
            if snapshots
            else None
        )
        targets: List[Dict[str, Any]] = []
        for acc in self._resolveAccounts(account):
            for snap_id in self.paths.snapshots(acc):
                if req_snaps is not None and snap_id not in req_snaps:
                    continue
                act_dir = self.paths.geminiDir(acc, snap_id)
                if not act_dir.is_dir():
                    continue
                raw_p, raw_fmt = self._findRawActivity(act_dir)
                m_path = act_dir / SnapshotManifestStore.MANIFEST_FILENAME
                if raw_p is None and not m_path.is_file():
                    continue
                targets.append(
                    {
                        "account": acc,
                        "snapshot_id": snap_id,
                        "activity_dir": act_dir,
                        "raw_path": raw_p,
                        "raw_format": raw_fmt,
                        "raw_bytes": raw_p.stat().st_size if raw_p else 0,
                        "manifest_path": m_path,
                        "has_manifest": m_path.is_file(),
                    }
                )
        targets.sort(key=lambda row: (row["account"], row["snapshot_id"]))
        return targets

    def migrateLegacy(
        self,
        dry_run: bool = False,
        unit_store: Optional[AtomicUnitStore] = None,
    ) -> Dict[str, Any]:
        """Migrate legacy cells.jsonl.gz records into the active AtomicUnitStore."""
        store = unit_store or AtomicUnitStore(
            self._streamCasDir(), mode=self.storage_mode
        )
        leg_path = store.legacyPath()
        if not leg_path.is_file():
            return {
                "legacy_present": False,
                "total_records": 0,
                "novel_records": 0,
                "deduplicated_records": 0,
            }

        legacy_map = store.loadLegacyMap()
        novel = 0
        dedup = 0
        batch: List[Dict[str, Any]] = []
        for sha, rec in legacy_map.items():
            already_pack = (
                store.unitPath(sha).is_file()
                if store.mode == AtomicUnitStore.MODE_UNIT_FILE
                else store.pack_shard.hasSha(sha)
            )
            if already_pack:
                dedup += 1
                continue
            novel += 1
            if not dry_run:
                ident = MutationDetector.extractIdentity(rec, stream=self.stream)
                batch.append(
                    {
                        "content_sha256": sha,
                        "record": rec,
                        "utc_ts": ident["utc_ts"],
                        "logical_id": ident["logical_id"],
                    }
                )
        if batch and not dry_run:
            store.putBatch(batch)
        return {
            "legacy_present": True,
            "total_records": len(legacy_map),
            "novel_records": novel,
            "deduplicated_records": dedup,
        }

    def _iterSnapshotCells(
        self,
        raw_p: Optional[Path],
        raw_fmt: str,
        m_path: Path,
        unit_store: AtomicUnitStore,
    ) -> Tuple[Iterable[Any], Dict[str, Any]]:
        """Return (cell_iterator, source_meta) for a raw or manifest snapshot."""
        if raw_p is not None:
            raw_bytes, raw_sha = self._hashFile(raw_p)
            stream = (
                takeout.JsonReader.iterFile(raw_p)
                if raw_fmt == "json"
                else takeout.HtmlReader.iterHtmlFile(raw_p)
            )
            return stream, {
                "source_filename": raw_p.name,
                "source_format": raw_fmt,
                "source_size_bytes": raw_bytes,
                "source_sha256": raw_sha,
            }
        prev_m = SnapshotManifestStore.readManifest(m_path)
        return SnapshotManifestStore.iterCells(m_path, unit_store), {
            "source_filename": str(prev_m.get("source_filename") or ""),
            "source_format": str(prev_m.get("source_format") or "html"),
            "source_size_bytes": int(prev_m.get("source_size_bytes") or 0),
            "source_sha256": str(prev_m.get("source_sha256") or ""),
        }

    def _dryRunSnapshot(
        self,
        cell_iter: Iterable[Any],
        unit_store: AtomicUnitStore,
        seen_shas: Set[str],
        rep: Any,
        stage_lbl: str,
    ) -> Dict[str, int]:
        """Count novel vs deduplicated cells read-only without disk mutations."""
        total = 0
        novel = 0
        dedup = 0
        for cell in cell_iter:
            total += 1
            sha = cell.cell_sha256
            in_store = (
                unit_store.unitPath(sha).is_file()
                if unit_store.mode == AtomicUnitStore.MODE_UNIT_FILE
                else unit_store.pack_shard.hasSha(sha)
            )
            is_novel = (sha not in seen_shas) and (not in_store)
            seen_shas.add(sha)
            if is_novel:
                novel += 1
            else:
                dedup += 1
            if rep is not None:
                rep.recordEntry(is_novel=is_novel, stage=stage_lbl)
        return {"cell_count": total, "novel_cells": novel, "dedup_cells": dedup}

    def _applySnapshotCells(
        self,
        cell_iter: Iterable[Any],
        snapshot_id: str,
        unit_store: AtomicUnitStore,
        detector: MutationDetector,
        rep: Any,
        stage_lbl: str,
    ) -> Dict[str, Any]:
        """Write novel units, run mutation detection, and collect manifest order."""
        ordered_shas: List[str] = []
        ordered_lids: List[str] = []
        novel_cells = 0
        dedup_cells = 0
        upgrades = 0
        mutations = 0

        for cell in cell_iter:
            sha = cell.cell_sha256
            ordered_shas.append(sha)
            ident = MutationDetector.extractIdentity(cell, stream=self.stream)
            prev_rec = None
            prev_entry = detector.lookupLogical(ident["logical_id"])
            if prev_entry is not None and prev_entry.get("latest_sha") != sha:
                prev_rec = unit_store.getUnit(str(prev_entry["latest_sha"]))

            obs = detector.observe(
                cell, snapshot_id=snapshot_id, prev_record=prev_rec, save=False
            )
            ordered_lids.append(str(obs["logical_id"]))
            if obs["status"] == "format_upgrade":
                upgrades += 1
            elif obs["mutated"]:
                mutations += 1

            put_res = unit_store.putUnit(
                sha,
                cell.toRecordDict(),
                utc_ts=str(ident["utc_ts"] or ""),
                logical_id=str(obs["logical_id"]),
            )
            if put_res["novel"]:
                novel_cells += 1
            else:
                dedup_cells += 1
            if rep is not None:
                rep.recordEntry(is_novel=put_res["novel"], stage=stage_lbl)

        detector.saveIndex()
        return {
            "ordered_shas": ordered_shas,
            "ordered_lids": ordered_lids,
            "novel_cells": novel_cells,
            "dedup_cells": dedup_cells,
            "format_upgrades": upgrades,
            "mutations": mutations,
        }

    def migrateSnapshot(
        self, account: str, snapshot_id: str, delete_raw: bool = True, dry_run: bool = False,
        unit_store: Optional[AtomicUnitStore] = None, detector: Optional[MutationDetector] = None,
        seen_shas: Optional[Set[str]] = None, progress: Any = None
    ) -> Dict[str, Any]:
        """Migrate one snapshot into Tier-1 shards and verify parity before unlink."""
        act_dir = self.paths.geminiDir(account, snapshot_id)
        if not act_dir.is_dir():
            raise FileNotFoundError(f"Gemini Apps activity directory not found: {act_dir}")
        cas_dir = self._streamCasDir()
        store = unit_store or AtomicUnitStore(cas_dir, mode=self.storage_mode)
        det = detector or MutationDetector(cas_dir, stream=self.stream, clock_fn=self._clock_fn)
        raw_p, raw_fmt = self._findRawActivity(act_dir)
        m_path = act_dir / SnapshotManifestStore.MANIFEST_FILENAME
        raw_bytes = raw_p.stat().st_size if raw_p is not None else 0

        rep = takeout.ProgressReporter.coerce(progress)
        stage_lbl = f"migrate:{snapshot_id}"
        if rep is not None:
            rep.reset(stage=stage_lbl)

        with takeout.ProgressReporter.scoped(None):
            cell_iter, src_meta = self._iterSnapshotCells(raw_p, raw_fmt, m_path, store)
            if dry_run:
                counts = self._dryRunSnapshot(
                    cell_iter, store, seen_shas if seen_shas is not None else set(), rep, stage_lbl
                )
                if rep is not None:
                    rep.finish(stage=stage_lbl)
                return {
                    "account": account,
                    "snapshot_id": snapshot_id,
                    "dry_run": True,
                    "source_filename": src_meta["source_filename"],
                    "source_format": src_meta["source_format"],
                    "cell_count": counts["cell_count"],
                    "novel_cells": counts["novel_cells"],
                    "dedup_cells": counts["dedup_cells"],
                    "format_upgrades": 0,
                    "mutations_detected": 0,
                    "parity_ok": True,
                    "raw_deleted": False,
                    "bytes_reclaimed": 0,
                    "reclaimable_bytes": raw_bytes if (delete_raw and raw_p) else 0,
                    "manifest_path": str(m_path),
                }

            applied = self._applySnapshotCells(
                cell_iter, snapshot_id, store, det, rep, stage_lbl
            )
        if rep is not None:
            rep.finish(stage=stage_lbl)

        payload = SnapshotManifestStore.buildPayload(
            account=account,
            snapshot_id=snapshot_id,
            source_filename=src_meta["source_filename"],
            source_format=src_meta["source_format"],
            source_size_bytes=src_meta["source_size_bytes"],
            source_sha256=src_meta["source_sha256"],
            ordered_shas=applied["ordered_shas"],
            ordered_logical_ids=applied["ordered_lids"],
            storage_mode=self.storage_mode,
            novel_count=applied["novel_cells"],
            dedup_count=applied["dedup_cells"],
            mutation_count=applied["mutations"],
            deleted_raw_monolith=False,
        )
        SnapshotManifestStore.writeManifest(m_path, payload)
        parity = SnapshotManifestStore.verifyParity(
            m_path,
            store,
            expected_count=len(applied["ordered_shas"]),
            recompute_digest=True,
        )
        if not parity["ok"]:
            raise RuntimeError(
                f"Parity check failed for {account}/{snapshot_id}: "
                f"missing={len(parity['missing_shas'])}, "
                f"mismatches={len(parity['digest_mismatches'])}"
            )

        raw_deleted = False
        reclaimed = 0
        if delete_raw and raw_p is not None and raw_p.is_file():
            raw_p.unlink()
            SnapshotManifestStore.markRawDeleted(m_path, True)
            raw_deleted = True
            reclaimed = raw_bytes

        return {
            "account": account,
            "snapshot_id": snapshot_id,
            "dry_run": False,
            "source_filename": src_meta["source_filename"],
            "source_format": src_meta["source_format"],
            "cell_count": len(applied["ordered_shas"]),
            "novel_cells": applied["novel_cells"],
            "dedup_cells": applied["dedup_cells"],
            "format_upgrades": applied["format_upgrades"],
            "mutations_detected": applied["mutations"],
            "parity_ok": True,
            "raw_deleted": raw_deleted,
            "bytes_reclaimed": reclaimed,
            "reclaimable_bytes": reclaimed,
            "manifest_path": str(m_path),
        }

    def migrateAll(
        self,
        account: Optional[str] = None,
        snapshots: Optional[Sequence[str]] = None,
        delete_raw: bool = True,
        dry_run: bool = False,
        migrate_legacy: bool = True,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Migrate legacy cells and all discovered snapshots chronologically."""
        cas_dir = self._streamCasDir()
        store = AtomicUnitStore(cas_dir, mode=self.storage_mode)
        det = MutationDetector(
            cas_dir, stream=self.stream, clock_fn=self._clock_fn
        )
        leg_res = (
            self.migrateLegacy(dry_run=dry_run, unit_store=store)
            if migrate_legacy
            else {
                "legacy_present": store.legacyPath().is_file(),
                "total_records": 0,
                "novel_records": 0,
                "deduplicated_records": 0,
            }
        )

        targets = self.discoverTargets(account=account, snapshots=snapshots)
        seen_shas: Set[str] = set()
        per_snap: List[Dict[str, Any]] = []
        for tgt in targets:
            res = self.migrateSnapshot(
                account=tgt["account"],
                snapshot_id=tgt["snapshot_id"],
                delete_raw=delete_raw,
                dry_run=dry_run,
                unit_store=store,
                detector=det,
                seen_shas=seen_shas,
                progress=progress,
            )
            per_snap.append(res)

        return {
            "stream": self.stream,
            "storage_mode": self.storage_mode,
            "dry_run": bool(dry_run),
            "delete_raw": bool(delete_raw),
            "legacy": leg_res,
            "snapshots_processed": len(per_snap),
            "total_cells": sum(r["cell_count"] for r in per_snap),
            "novel_cells": sum(r["novel_cells"] for r in per_snap),
            "dedup_cells": sum(r["dedup_cells"] for r in per_snap),
            "format_upgrades": sum(r["format_upgrades"] for r in per_snap),
            "mutations_detected": sum(r["mutations_detected"] for r in per_snap),
            "raw_deleted_count": sum(1 for r in per_snap if r["raw_deleted"]),
            "bytes_reclaimed": sum(r["bytes_reclaimed"] for r in per_snap),
            "reclaimable_bytes": sum(r["reclaimable_bytes"] for r in per_snap),
            "store_stats": store.stats(),
            "per_snapshot": per_snap,
        }

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register zero-CWD migrate-tier1 subcommand on qs_takeout.py."""
        p_mig = sub.add_parser(
            "migrate-tier1",
            help="Migrate existing Takeout snapshots into seekable Tier-1 pack shards.",
        )
        p_mig.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_mig.add_argument(
            "-s",
            "--snapshot",
            action="append",
            dest="snapshots",
            default=None,
            metavar="ID",
        )
        p_mig.add_argument(
            "--mode",
            choices=sorted(AtomicUnitStore.MODES),
            default=AtomicUnitStore.MODE_PACK_SHARD,
            help="Tier-1 storage mode: pack_shard (default) or unit_file.",
        )
        p_mig.add_argument(
            "--keep-raw",
            action="store_true",
            help="Retain raw MyActivity.{json,html} monoliths after parity passes.",
        )
        p_mig.add_argument(
            "--skip-legacy",
            action="store_true",
            help="Skip migrating legacy cells.jsonl.gz before snapshot compaction.",
        )
        p_mig.add_argument("-q", "--quiet", action="store_true")
        p_mig.add_argument("--dry-run", action="store_true")
        p_mig.add_argument("--json", action="store_true", dest="as_json")
        return p_mig

    @classmethod
    def runCli(
        cls,
        paths: Any,
        args: argparse.Namespace,
        progress: Any = None,
    ) -> int:
        """Execute migrate-tier1 CLI subcommand and print <=80-col summary."""
        eff_paths = paths if paths is not None else qs.Paths()
        as_json = bool(getattr(args, "as_json", False))
        quiet = bool(getattr(args, "quiet", False))
        dry_run = bool(getattr(args, "dry_run", False))
        eff_prog = (
            progress
            if progress is not None
            else (
                None
                if (as_json or quiet)
                else takeout.ProgressReporter.forStderr(
                    stage="migrate-tier1", enabled=True
                )
            )
        )
        migrator = cls(
            paths=eff_paths,
            storage_mode=str(
                getattr(args, "mode", AtomicUnitStore.MODE_PACK_SHARD)
            ),
        )
        res = migrator.migrateAll(
            account=getattr(args, "account", None),
            snapshots=getattr(args, "snapshots", None),
            delete_raw=not bool(getattr(args, "keep_raw", False)),
            dry_run=dry_run,
            migrate_legacy=not bool(getattr(args, "skip_legacy", False)),
            progress=eff_prog,
        )
        if as_json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0

        tag = "[MIGRATE-TIER1 DRY-RUN]" if dry_run else "[MIGRATE-TIER1]"
        recl_mb = (
            res["reclaimable_bytes"] if dry_run else res["bytes_reclaimed"]
        ) / (1024 * 1024)
        print(
            f"{tag} Snaps={res['snapshots_processed']} | "
            f"Cells={res['total_cells']} (novel={res['novel_cells']}, "
            f"dedup={res['dedup_cells']}) | Upgrades={res['format_upgrades']} | "
            f"Mutations={res['mutations_detected']}"
        )
        print(
            f"  RawDeleted={res['raw_deleted_count']} | "
            f"Reclaimed={recl_mb :.2f} MiB | "
            f"LegacyNovel={res['legacy']['novel_records']}"
        )
        cas_rel = eff_paths.lexicalRel(
            eff_paths.streamCasDir(eff_paths.STREAM_GEMINI)
        )
        print(f"  Output: {cas_rel}")
        return 0
