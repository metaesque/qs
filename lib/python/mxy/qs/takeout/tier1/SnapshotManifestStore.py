"""v2 snapshot manifest persistence, parity verifier, and incremental delta engine."""

import gzip
import json
import os
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Set
import uuid

from .AtomicUnitStore import AtomicUnitStore
from mxy.qs import takeout  # ActivityCell


class SnapshotManifestStore:
    """Reads/writes gzipped v2 Takeout manifests and verifies count+digest parity."""

    MANIFEST_FILENAME = "MyActivity.manifest.json.gz"
    SCHEMA_VERSION = 2

    @classmethod
    def buildPayload(
        cls,
        account: str,
        snapshot_id: str,
        source_filename: str,
        source_format: str,
        source_size_bytes: int,
        source_sha256: str,
        ordered_shas: Sequence[str],
        ordered_logical_ids: Optional[Sequence[str]] = None,
        storage_mode: str = AtomicUnitStore.MODE_PACK_SHARD,
        novel_count: int = 0,
        dedup_count: int = 0,
        mutation_count: int = 0,
        deleted_raw_monolith: bool = False,
    ) -> Dict[str, Any]:
        """Build a v2 manifest dict preserving v1 ordered_cell_sha256s keys."""
        shas = [str(h).strip().lower() for h in ordered_shas]
        payload: Dict[str, Any] = {
            "schema_version": cls.SCHEMA_VERSION,
            "storage_mode": str(storage_mode or AtomicUnitStore.MODE_PACK_SHARD),
            "account": str(account or ""),
            "snapshot_id": str(snapshot_id or ""),
            "source_filename": str(source_filename or ""),
            "source_format": str(source_format or "html"),
            "source_size_bytes": int(source_size_bytes),
            "source_sha256": str(source_sha256 or ""),
            "cell_count": len(shas),
            "unique_cell_count": len(set(shas)),
            "novel_cell_count": int(novel_count),
            "dedup_cell_count": int(dedup_count),
            "mutation_count": int(mutation_count),
            "deleted_raw_monolith": bool(deleted_raw_monolith),
            "ordered_cell_sha256s": shas,
        }
        if ordered_logical_ids is not None:
            payload["ordered_logical_ids"] = [
                str(lid or "") for lid in ordered_logical_ids
            ]
        return payload

    @classmethod
    def writeManifest(
        cls, manifest_path: str | Path, payload: Mapping[str, Any]
    ) -> Path:
        """Write a gzipped manifest JSON file atomically via os.replace."""
        out_p = Path(manifest_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        tmp_p = (
            out_p.parent
            / f".manifest_tmp_{os.getpid()}_{uuid.uuid4().hex[ : 8]}.gz"
        )
        raw_bytes = (
            json.dumps(dict(payload), indent=2, ensure_ascii=False) + "\n"
        ).encode("utf-8")
        try:
            tmp_p.write_bytes(gzip.compress(raw_bytes, compresslevel=6))
            os.replace(tmp_p, out_p)
        finally:
            if tmp_p.exists():
                tmp_p.unlink()
        return out_p

    @classmethod
    def readManifest(cls, manifest_path: str | Path) -> Dict[str, Any]:
        """Load and validate a v1 or v2 gzipped MyActivity manifest."""
        m_path = Path(manifest_path)
        if not m_path.is_file():
            raise FileNotFoundError(f"MyActivity manifest not found: {m_path}")
        with gzip.open(m_path, mode="rt", encoding="utf-8") as gzf:
            parsed = json.load(gzf)
        if not isinstance(parsed, dict) or not isinstance(
            parsed.get("ordered_cell_sha256s"), list
        ):
            raise ValueError(f"Invalid MyActivity manifest schema: {m_path}")
        return parsed

    @staticmethod
    def _recomputeCellSha(rec: Mapping[str, Any]) -> Optional[str]:
        """Recompute canonical ActivityCell SHA-256 from stored record fields."""
        if (
            "header_title" not in rec
            and "body_html" not in rec
            and "json_title" not in rec
        ):
            val = str(rec.get("cell_sha256") or "").strip().lower()
            return val or None
        raw_copy = dict(rec)
        raw_copy["cell_sha256"] = ""
        cell = takeout.ActivityCell.fromRecordDict(raw_copy)
        return cell.cell_sha256

    @classmethod
    def verifyParity(
        cls,
        manifest_path: str | Path,
        unit_store: AtomicUnitStore,
        expected_count: Optional[int] = None,
        recompute_digest: bool = True,
    ) -> Dict[str, Any]:
        """Verify 100% count and re-hashed SHA-256 parity across unit_store."""
        m_path = Path(manifest_path)
        manifest = cls.readManifest(m_path)
        ordered = [
            str(h).strip().lower() for h in manifest["ordered_cell_sha256s"]
        ]
        manifest_count = int(manifest.get("cell_count", len(ordered)))
        target_count = (
            int(expected_count)
            if expected_count is not None
            else manifest_count
        )

        missing_shas: List[str] = []
        digest_mismatches: List[Dict[str, str]] = []
        checked_cache: Dict[str, bool] = {}
        verified_count = 0

        for sha in ordered:
            cached = checked_cache.get(sha)
            if cached is True:
                verified_count += 1
                continue
            if cached is False:
                continue
            rec = unit_store.getUnit(sha)
            if rec is None:
                missing_shas.append(sha)
                checked_cache[sha] = False
                continue
            if recompute_digest:
                recomputed = cls._recomputeCellSha(rec)
                if recomputed is not None and recomputed != sha:
                    digest_mismatches.append(
                        {"expected": sha, "actual": recomputed}
                    )
                    checked_cache[sha] = False
                    continue
            checked_cache[sha] = True
            verified_count += 1

        count_ok = (
            verified_count == len(ordered)
            and len(ordered) == target_count
            and len(ordered) == manifest_count
        )
        ok = count_ok and not missing_shas and not digest_mismatches
        return {
            "ok": ok,
            "manifest_path": str(m_path),
            "verified_count": verified_count,
            "expected_count": target_count,
            "missing_shas": missing_shas,
            "digest_mismatches": digest_mismatches,
        }

    @classmethod
    def markRawDeleted(
        cls, manifest_path: str | Path, deleted: bool = True
    ) -> Dict[str, Any]:
        """Update deleted_raw_monolith flag on an existing manifest atomically."""
        m_path = Path(manifest_path)
        payload = cls.readManifest(m_path)
        payload["deleted_raw_monolith"] = bool(deleted)
        cls.writeManifest(m_path, payload)
        return payload

    @classmethod
    def computeDelta(
        cls,
        current_manifest: Mapping[str, Any],
        prior_manifests: Sequence[Mapping[str, Any]],
    ) -> Dict[str, Any]:
        """Compute strictly novel and mutated SHAs relative to prior manifests."""
        prior_shas: Set[str] = set()
        prior_logical: Dict[str, Set[str]] = {}
        for prior in prior_manifests:
            p_shas = [
                str(h).strip().lower()
                for h in (prior.get("ordered_cell_sha256s") or ())
            ]
            prior_shas.update(p_shas)
            p_lids = prior.get("ordered_logical_ids")
            if isinstance(p_lids, list) and len(p_lids) == len(p_shas):
                for lid, sha in zip(p_lids, p_shas):
                    if lid:
                        prior_logical.setdefault(str(lid), set()).add(sha)

        curr_shas = [
            str(h).strip().lower()
            for h in (current_manifest.get("ordered_cell_sha256s") or ())
        ]
        curr_lids = current_manifest.get("ordered_logical_ids")
        has_lids = isinstance(curr_lids, list) and len(curr_lids) == len(
            curr_shas
        )

        novel_shas: List[str] = []
        seen_novel: Set[str] = set()
        mutated_lids: List[str] = []
        seen_mut: Set[str] = set()
        unchanged = 0

        for idx, sha in enumerate(curr_shas):
            if sha in prior_shas:
                unchanged += 1
                continue
            if sha not in seen_novel:
                seen_novel.add(sha)
                novel_shas.append(sha)
            if has_lids:
                lid = str(curr_lids[idx] or "")
                if lid and lid in prior_logical and sha not in prior_logical[lid]:
                    if lid not in seen_mut:
                        seen_mut.add(lid)
                        mutated_lids.append(lid)

        return {
            "total_count": len(curr_shas),
            "novel_shas": novel_shas,
            "novel_count": len(novel_shas),
            "unchanged_count": unchanged,
            "mutated_logical_ids": mutated_lids,
        }

    @classmethod
    def iterCells(
        cls,
        manifest_path: str | Path,
        unit_store: AtomicUnitStore,
    ) -> Iterator[Any]:
        """Yield hydrated ActivityCell instances in snapshot manifest order."""
        manifest = cls.readManifest(manifest_path)
        for idx, raw_sha in enumerate(manifest["ordered_cell_sha256s"]):
            sha = str(raw_sha).strip().lower()
            rec = unit_store.getUnit(sha)
            if rec is None:
                raise KeyError(
                    f"Missing content_sha256 {sha} while replaying {manifest_path}."
                )
            yield takeout.ActivityCell.fromRecordDict(rec, cell_index=idx)
