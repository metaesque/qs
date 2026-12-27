"""O(1)-RAM Tier-1 pack-shard store, parity pruner, and reconstructor."""

import hashlib
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Set, Tuple

from mxy.qs import takeout  # HtmlReader, JsonReader, ProgressReporter
from mxy.qs.takeout import tier1  # AtomicUnitStore, MutationDetector, SnapshotManifestStore, TakeoutReconstructor

from .ActivityNormalizer import ActivityNormalizer
from .ProductSubdirScanner import ProductSubdirScanner
from .SidecarArchiver import SidecarArchiver


class Tier1Store:
    """Compacts non-Gemini My Activity monoliths into per-product pack shards."""

    DEFAULT_GRANULARITY = "auto"
    BATCH_FLUSH_SIZE = 256
    HASH_CHUNK_BYTES = 1024 * 1024

    def __init__(
        self,
        stream_cas_dir: str | Path,
        cas_store: Optional[Any] = None,
        paths: Optional[Any] = None,
        granularity: str = DEFAULT_GRANULARITY,
        storage_mode: str = tier1.AtomicUnitStore.MODE_PACK_SHARD,
        clock_fn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind stream_cas root, optional CasArchiveStore, Paths, and mode."""
        self.stream_cas_dir = Path(stream_cas_dir).expanduser().resolve()
        self.cas_store = cas_store
        self.paths = paths
        self.granularity = str(granularity or self.DEFAULT_GRANULARITY)
        self.storage_mode = str(
            storage_mode or tier1.AtomicUnitStore.MODE_PACK_SHARD
        )
        self._clock_fn = clock_fn
        self._stores: Dict[str, Any] = {}
        self._detectors: Dict[str, Any] = {}

    def productCasDir(self, product_slug: str) -> Path:
        """Return per-product Tier-1 CAS directory under stream_cas_dir."""
        slug = ProductSubdirScanner.slugFor(product_slug)
        return self.stream_cas_dir / slug

    def productStore(self, product_slug: str) -> Any:
        """Return cached per-product AtomicUnitStore backed by SeekablePackShard."""
        slug = ProductSubdirScanner.slugFor(product_slug)
        store = self._stores.get(slug)
        if store is None:
            store = tier1.AtomicUnitStore(
                self.productCasDir(slug),
                mode=self.storage_mode,
                granularity=self.granularity,
            )
            self._stores[slug] = store
        return store

    def productDetector(self, product_slug: str) -> Any:
        """Return cached per-product MutationDetector under stream_cas_dir."""
        slug = ProductSubdirScanner.slugFor(product_slug)
        det = self._detectors.get(slug)
        if det is None:
            det = tier1.MutationDetector(
                self.productCasDir(slug),
                stream=f"gactivity:{slug}",
                clock_fn=self._clock_fn,
            )
            self._detectors[slug] = det
        return det

    @classmethod
    def manifestPathFor(cls, product_dir: str | Path) -> Path:
        """Return canonical MyActivity.manifest.json.gz path inside product_dir."""
        return Path(product_dir) / ProductSubdirScanner.MANIFEST_FILENAME

    @classmethod
    def _hashFile(cls, file_path: Path) -> Tuple[int, str]:
        """Compute (size_bytes, sha256_hex) of file_path in O(1) RAM."""
        digest = hashlib.sha256()
        total = 0
        with file_path.open("rb") as fh:
            while True:
                chunk = fh.read(cls.HASH_CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                digest.update(chunk)
        return total, digest.hexdigest()

    @staticmethod
    def _iterSource(src_file: Path, src_fmt: str, progress: Any) -> Iterator[Any]:
        """Stream ActivityCell records from MyActivity.json or MyActivity.html."""
        if src_fmt == "json":
            return takeout.JsonReader.iterFile(src_file, progress=progress)
        return takeout.HtmlReader.iterHtmlFile(src_file, progress=progress)

    @staticmethod
    def _cellUtcTs(cell: Any, slug: str) -> str:
        """Extract canonical UTC timestamp for SeekablePackShard partitioning."""
        if getattr(cell, "json_time", ""):
            return str(cell.json_time)
        norm = ActivityNormalizer.normalizeCell(cell, product_slug=slug)
        return str(norm.get("timestamp_utc") or "")

    def _streamCells(
        self,
        src_file: Path,
        src_fmt: str,
        slug: str,
        snapshot_id: str,
        dry_run: bool,
        rep: Any,
        stage_lbl: str,
    ) -> Dict[str, Any]:
        """Stream source cells into per-product pack shards in bounded batches."""
        store = self.productStore(slug)
        det = None if dry_run else self.productDetector(slug)
        ordered_shas: List[str] = []
        ordered_lids: List[str] = []
        pending: List[Dict[str, Any]] = []
        seen_in_pass: Set[str] = set()
        novel, dedup, upgrades, mutations = 0, 0, 0, 0
        for cell in self._iterSource(src_file, src_fmt, progress=None):
            sha = str(cell.cell_sha256)
            ordered_shas.append(sha)
            is_known = sha in seen_in_pass or store.hasUnit(sha)
            seen_in_pass.add(sha)
            if det is not None:
                obs = det.observe(cell, snapshot_id=snapshot_id, save=False)
                lid = str(obs.get("logical_id") or "")
                ordered_lids.append(lid)
                if obs.get("status") == "format_upgrade":
                    upgrades += 1
                elif obs.get("mutated"):
                    mutations += 1
            else:
                norm = ActivityNormalizer.normalizeCell(cell, product_slug=slug)
                lid = str(norm.get("logical_id") or "")
                ordered_lids.append(lid)
            if is_known:
                dedup += 1
            else:
                novel += 1
                if not dry_run:
                    pending.append({
                        "content_sha256": sha,
                        "record": cell.toRecordDict(),
                        "utc_ts": self._cellUtcTs(cell, slug),
                        "logical_id": lid,
                    })
                    if len(pending) >= self.BATCH_FLUSH_SIZE:
                        store.putBatch(pending)
                        pending.clear()
            if rep is not None:
                rep.recordEntry(1, is_novel=not is_known, stage=stage_lbl)
        if not dry_run:
            if pending:
                store.putBatch(pending)
            if det is not None:
                det.saveIndex()
        return {
            "ordered_shas": ordered_shas, "ordered_lids": ordered_lids,
            "novel_count": novel, "dedup_count": dedup,
            "format_upgrades": upgrades, "mutation_count": mutations,
        }

    def _finalizeManifest(
        self,
        out_manifest: Path,
        src_file: Path,
        src_fmt: str,
        sec_file: Optional[Path],
        account: str,
        snapshot_id: str,
        slug: str,
        collected: Dict[str, Any],
        src_bytes: int,
        src_sha: str,
        remove_original: bool,
    ) -> Dict[str, Any]:
        """Write v2 manifest, enforce 100% parity, and prune raw monoliths."""
        store = self.productStore(slug)
        ordered = collected["ordered_shas"]
        payload = tier1.SnapshotManifestStore.buildPayload(
            account=account,
            snapshot_id=snapshot_id,
            source_filename=src_file.name,
            source_format=src_fmt,
            source_size_bytes=src_bytes,
            source_sha256=src_sha,
            ordered_shas=ordered,
            ordered_logical_ids=collected["ordered_lids"],
            storage_mode=store.mode,
            novel_count=collected["novel_count"],
            dedup_count=collected["dedup_count"],
            mutation_count=collected["mutation_count"],
            deleted_raw_monolith=False,
        )
        tier1.SnapshotManifestStore.writeManifest(out_manifest, payload)
        parity = tier1.SnapshotManifestStore.verifyParity(
            out_manifest, store, expected_count=len(ordered)
        )
        if not parity["ok"]:
            raise RuntimeError(
                f"Tier-1 parity failed for {slug}: missing={len(parity['missing_shas'])}, "
                f"mismatch={len(parity['digest_mismatches'])}"
            )
        pruned: List[str] = []
        if remove_original:
            for cand in (src_file, sec_file):
                if cand is not None and cand.is_file():
                    cand.unlink()
                    pruned.append(cand.name)
            tier1.SnapshotManifestStore.markRawDeleted(out_manifest, True)
        return {
            "parity": parity,
            "deleted_raw_monolith": bool(pruned),
            "pruned_files": pruned,
        }

    def compactProduct(
        self,
        product_dir: str | Path,
        account: str = "",
        snapshot_id: str = "",
        manifest_path: Optional[str | Path] = None,
        archive_sidecars: bool = True,
        remove_original: bool = True,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Compact one non-Gemini My Activity/<Product> dir into Tier-1 shards."""
        p_dir = Path(product_dir).expanduser().resolve()
        if ProductSubdirScanner.isExcluded(p_dir.name):
            raise ValueError(f"Excluded product directory: {p_dir.name}")
        target = ProductSubdirScanner.scanProductDir(
            p_dir, account=account, snapshot_id=snapshot_id
        )
        if target is None or target["primary_path"] is None:
            raise FileNotFoundError(f"No MyActivity stream found in {p_dir}")
        slug = str(target["product_slug"])
        out_manifest = (
            Path(manifest_path)
            if manifest_path is not None
            else self.manifestPathFor(p_dir)
        )
        sidecar_res: Dict[str, Any] = {"total_sidecars": 0, "refs": []}
        if archive_sidecars and self.cas_store is not None:
            sidecar_res = SidecarArchiver.archiveProductDir(
                p_dir, self.cas_store, paths=self.paths, account=account,
                snapshot_id=snapshot_id, product_slug=slug, dry_run=dry_run,
            )
        if target["primary_format"] == "manifest":
            manifest = tier1.SnapshotManifestStore.readManifest(out_manifest)
            parity = self.verifyParity(out_manifest, slug)
            return {
                "product_slug": slug, "product_name": target["product_name"],
                "status": "already_compacted", "dry_run": dry_run,
                "source_format": str(manifest.get("source_format") or ""),
                "cell_count": int(manifest.get("cell_count") or 0),
                "novel_cells": 0, "dedup_cells": int(manifest.get("cell_count") or 0),
                "format_upgrades": 0, "mutations_detected": 0,
                "parity_ok": bool(parity["ok"]), "deleted_raw_monolith": False,
                "pruned_files": [], "manifest_path": str(out_manifest),
                "sidecar_summary": sidecar_res,
            }
        src_file, src_fmt = Path(target["primary_path"]), str(target["primary_format"])
        sec_file = Path(target["secondary_path"]) if target["secondary_path"] else None
        rep = takeout.ProgressReporter.coerce(progress)
        stage_lbl = f"myact:{slug}:{snapshot_id or src_file.name}"
        if rep is not None:
            rep.reset(stage=stage_lbl)
        src_bytes, src_sha = self._hashFile(src_file)
        collected = self._streamCells(
            src_file, src_fmt, slug, snapshot_id, dry_run, rep, stage_lbl
        )
        if rep is not None:
            rep.finish(stage=stage_lbl)
        if dry_run:
            return {
                "product_slug": slug, "product_name": target["product_name"],
                "status": "dry_run", "dry_run": True, "source_format": src_fmt,
                "cell_count": len(collected["ordered_shas"]),
                "novel_cells": collected["novel_count"],
                "dedup_cells": collected["dedup_count"],
                "format_upgrades": collected["format_upgrades"],
                "mutations_detected": collected["mutation_count"],
                "parity_ok": True, "deleted_raw_monolith": False,
                "pruned_files": [], "manifest_path": str(out_manifest),
                "sidecar_summary": sidecar_res,
            }
        fin = self._finalizeManifest(
            out_manifest, src_file, src_fmt, sec_file, account, snapshot_id,
            slug, collected, src_bytes, src_sha, remove_original,
        )
        return {
            "product_slug": slug, "product_name": target["product_name"],
            "status": "compacted", "dry_run": False, "source_format": src_fmt,
            "cell_count": len(collected["ordered_shas"]),
            "novel_cells": collected["novel_count"],
            "dedup_cells": collected["dedup_count"],
            "format_upgrades": collected["format_upgrades"],
            "mutations_detected": collected["mutation_count"],
            "parity_ok": bool(fin["parity"]["ok"]),
            "deleted_raw_monolith": fin["deleted_raw_monolith"],
            "pruned_files": fin["pruned_files"],
            "manifest_path": str(out_manifest),
            "sidecar_summary": sidecar_res,
        }

    def verifyParity(
        self,
        manifest_path: str | Path,
        product_slug: str,
        expected_count: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Verify 100% count and SHA-256 parity for one product manifest."""
        return tier1.SnapshotManifestStore.verifyParity(
            manifest_path,
            self.productStore(product_slug),
            expected_count=expected_count,
        )

    def iterManifest(
        self, manifest_path: str | Path, product_slug: str
    ) -> Iterator[Any]:
        """Stream ActivityCell instances in manifest order in O(1) RAM."""
        return tier1.SnapshotManifestStore.iterCells(
            manifest_path, self.productStore(product_slug)
        )

    def iterProductUnits(
        self, product_slug: str, wanted_shas: Optional[Set[str]] = None
    ) -> Iterator[Dict[str, Any]]:
        """Yield stored Tier-1 cell dicts for product_slug in shard order."""
        return self.productStore(product_slug).iterUnits(wanted_shas=wanted_shas)

    def reconstructProduct(
        self,
        manifest_path: str | Path,
        product_slug: str,
        output_path: Optional[str | Path] = None,
        target_format: str = "auto",
        verify_only: bool = False,
    ) -> Dict[str, Any]:
        """Reconstruct approximate MyActivity.{json,html} in O(1) RAM."""
        return tier1.TakeoutReconstructor.reconstruct(
            manifest_path=manifest_path,
            stream_cas_dir=self.productCasDir(product_slug),
            output_path=output_path,
            target_format=target_format,
            verify_only=verify_only,
        )

    def listProducts(self) -> List[str]:
        """Return sorted product slugs initialized under stream_cas_dir."""
        if not self.stream_cas_dir.is_dir():
            return []
        return sorted(
            c.name
            for c in self.stream_cas_dir.iterdir()
            if c.is_dir() and not c.name.startswith(".")
        )

    def stats(self, product_slug: Optional[str] = None) -> Dict[str, Any]:
        """Return aggregated per-product pack-shard and mutation telemetry."""
        slugs = (
            [ProductSubdirScanner.slugFor(product_slug)]
            if product_slug
            else self.listProducts()
        )
        per_prod: Dict[str, Dict[str, Any]] = {}
        tot_records, tot_shards, tot_bytes, tot_muts = 0, 0, 0, 0
        for slug in slugs:
            if not self.productCasDir(slug).is_dir():
                continue
            st = self.productStore(slug).stats()
            ms = self.productDetector(slug).stats()
            recs = int(st.get("pack_records") or 0) + int(st.get("unit_file_count") or 0)
            shards = int(st.get("pack_shards") or 0)
            cbytes = int(st.get("pack_compressed_bytes") or 0)
            muts = int(ms.get("mutation_count") or 0)
            tot_records += recs
            tot_shards += shards
            tot_bytes += cbytes
            tot_muts += muts
            per_prod[slug] = {
                "total_records": recs,
                "shard_count": shards,
                "compressed_bytes": cbytes,
                "logical_count": int(ms.get("logical_count") or 0),
                "mutation_count": muts,
            }
        return {
            "stream_cas_dir": str(self.stream_cas_dir),
            "product_count": len(per_prod),
            "total_records": tot_records,
            "total_shards": tot_shards,
            "compressed_bytes": tot_bytes,
            "total_mutations": tot_muts,
            "products": per_prod,
        }
