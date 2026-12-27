"""Multi-label Takeout Contacts tree compaction and O(1)-RAM reconstructor."""

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import uuid

from .SidecarArchiver import SidecarArchiver
from .VcardParser import VcardParser
from mxy.qs.takeout import tier1  # AtomicUnitStore, SnapshotManifestStore


class TreeStore:
    """Compacts and reconstructs multi-label Takeout/Contacts directory trees."""

    @classmethod
    def manifestPath(cls, contacts_dir: str | Path) -> Path:
        """Return canonical contacts.manifest.json.gz path for a tree root."""
        return Path(contacts_dir) / "contacts.manifest.json.gz"

    @classmethod
    def discover(cls, contacts_dir: str | Path) -> Dict[str, Any]:
        """Discover per-label .vcf files and loose sidecars under contacts_dir."""
        root = Path(contacts_dir).expanduser().resolve()
        if not root.is_dir():
            return {"contacts_dir": str(root), "labels": []}
        labels: List[Dict[str, Any]] = []
        candidates = [("", root)] + [
            (p.name, p)
            for p in sorted(root.iterdir(), key=lambda x: x.name)
            if p.is_dir() and not p.name.startswith(".")
        ]
        for lbl, folder in candidates:
            vcfs = sorted(
                p for p in folder.iterdir()
                if p.is_file() and p.suffix.lower() == ".vcf"
            )
            sidecars = SidecarArchiver.listSidecars(folder)
            if vcfs or sidecars:
                labels.append({
                    "label": lbl,
                    "dir": folder,
                    "vcf_files": vcfs,
                    "sidecar_files": sidecars,
                })
        return {"contacts_dir": str(root), "labels": labels}

    @staticmethod
    def _sidecarCasArg(store: Any) -> Any:
        """Return cas_store or a fallback cas_root wrapper for SidecarArchiver."""
        if store.cas_store is not None:
            return store.cas_store
        root = store.cas_root if store.cas_root is not None else store.stream_cas_dir
        return SimpleNamespace(cas_root=root)

    @staticmethod
    def _treeDigest(
        vcf_entries: Sequence[Mapping[str, Any]],
        sidecars: Sequence[Mapping[str, Any]],
    ) -> Tuple[str, int]:
        """Compute deterministic manifest SHA-256 and byte sum over tree."""
        digest = hashlib.sha256()
        total = 0
        for row in vcf_entries:
            digest.update(f"v:{row['rel_path']}:{row['sha256']}\n".encode("utf-8"))
            total += int(row["size_bytes"])
        for row in sidecars:
            digest.update(f"s:{row['rel_path']}:{row['sha256']}\n".encode("utf-8"))
            total += int(row["size_bytes"])
        return (digest.hexdigest(), total)

    @classmethod
    def _compactLabel(
        cls,
        store: Any,
        entry: Mapping[str, Any],
        *,
        root: Path,
        account: str,
        snapshot_id: str,
        paths: Optional[Any],
        fallback_rev: str,
        dry_run: bool,
        progress: Any,
        counters: Dict[str, int],
    ) -> Dict[str, Any]:
        """Compact one label directory's .vcf files and loose sidecars."""
        lbl, l_dir = str(entry["label"]), Path(entry["dir"])
        sc_archived: List[Dict[str, Any]] = []
        if entry["sidecar_files"]:
            sc_res = SidecarArchiver.archiveLabelDir(
                l_dir,
                cas_store=cls._sidecarCasArg(store),
                paths=paths,
                account=account,
                snapshot_id=snapshot_id,
                label=lbl,
                dry_run=dry_run,
            )
            sc_archived = list(sc_res["sidecars"])
            counters["sidecars_total"] += sc_res["total_sidecars"]
            counters["sidecars_created"] += sc_res["blobs_created"]
            counters["sidecars_dedup"] += sc_res["blobs_deduplicated"]
            counters["sidecars_already_linked"] += sc_res["already_symlinks"]
            counters["sidecar_bytes"] += sc_res["total_bytes"]
        parsed: List[Tuple[str, Dict[str, Any], List[Dict[str, Any]]]] = []
        all_cards: List[Dict[str, Any]] = []
        for vp in entry["vcf_files"]:
            rel_vcf = vp.resolve().relative_to(root).as_posix()
            cards = list(VcardParser.iterFile(vp, fallback_rev=fallback_rev))
            parsed.append((rel_vcf, store._hashFile(vp), cards))
            all_cards.extend(cards)
        link_res = SidecarArchiver.linkCards(all_cards, sc_archived, label=lbl)
        counters["sidecars_linked"] += link_res["linked_count"]
        counters["sidecars_orphan"] += link_res["orphan_count"]
        vcf_entries: List[Dict[str, Any]] = []
        shas: List[str] = []
        lids: List[str] = []
        pos = 0
        for rel_vcf, info, cards in parsed:
            v_shas: List[str] = []
            v_lids: List[str] = []
            for card in cards:
                u = store._ingestCard(
                    card,
                    source_dir=l_dir,
                    account=account,
                    snapshot_id=snapshot_id,
                    dry_run=dry_run,
                    counters=counters,
                    extra_refs=link_res["refs_by_pos"].get(pos),
                    label=lbl,
                    source_rel=rel_vcf,
                )
                pos += 1
                v_shas.append(u["content_sha256"])
                v_lids.append(u["uid"] or u["content_sha256"])
                if progress is not None and hasattr(progress, "advance"):
                    progress.advance(1)
            shas.extend(v_shas)
            lids.extend(v_lids)
            vcf_entries.append({
                "label": lbl,
                "rel_path": rel_vcf,
                "size_bytes": info["size_bytes"],
                "sha256": info["sha256"],
                "contact_count": len(v_shas),
                "is_empty": info["size_bytes"] == 0,
                "ordered_cell_sha256s": v_shas,
                "ordered_logical_ids": v_lids,
            })
        return {
            "vcf_entries": vcf_entries,
            "sidecars": link_res["sidecars"],
            "shas": shas,
            "lids": lids,
            "raw_vcfs": list(entry["vcf_files"]),
        }

    @classmethod
    def _writeTreeManifest(
        cls,
        store: Any,
        m_path: Path,
        *,
        account: str,
        snapshot_id: str,
        root_name: str,
        total_bytes: int,
        tree_sha: str,
        all_shas: List[str],
        all_lids: List[str],
        counters: Mapping[str, int],
        eff_rev: str,
        label_names: List[str],
        vcf_entries: List[Dict[str, Any]],
        all_sidecars: List[Dict[str, Any]],
        raw_vcfs: Sequence[Path],
        remove_original: bool,
    ) -> Tuple[Dict[str, Any], bool]:
        """Write tree manifest, verify parity, and optionally unlink raw .vcf."""
        payload = tier1.SnapshotManifestStore.buildPayload(
            account=account,
            snapshot_id=snapshot_id,
            source_filename=root_name,
            source_format="vcard_tree",
            source_size_bytes=total_bytes,
            source_sha256=tree_sha,
            ordered_shas=all_shas,
            ordered_logical_ids=all_lids,
            storage_mode=tier1.AtomicUnitStore.MODE_PACK_SHARD,
            novel_count=counters["novel"],
            dedup_count=counters["dedup"],
            deleted_raw_monolith=False,
        )
        payload.update({
            "tree_version": 1,
            "fallback_rev": eff_rev,
            "label_names": label_names,
            "vcf_files": vcf_entries,
            "sidecars": all_sidecars,
        })
        tier1.SnapshotManifestStore.writeManifest(m_path, payload)
        parity = store.verifyParity(m_path, expected_count=len(all_shas))
        deleted_raw = False
        if remove_original and parity["ok"]:
            for vp in raw_vcfs:
                if vp.is_file():
                    vp.unlink()
            tier1.SnapshotManifestStore.markRawDeleted(m_path, True)
            deleted_raw = bool(raw_vcfs)
        return (parity, deleted_raw)

    @classmethod
    def compact(
        cls,
        store: Any,
        contacts_dir: str | Path,
        account: str = "",
        snapshot_id: str = "",
        manifest_path: Optional[str | Path] = None,
        paths: Optional[Any] = None,
        fallback_rev: str = "",
        remove_original: bool = False,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Compact a multi-label Takeout/Contacts tree into Tier-1 and CAS."""
        root = Path(contacts_dir).expanduser().resolve()
        if not root.is_dir():
            raise FileNotFoundError(f"Contacts tree directory not found: {root}")
        m_path = (
            Path(manifest_path).expanduser().resolve()
            if manifest_path is not None
            else cls.manifestPath(root)
        )
        eff_rev = fallback_rev or VcardParser.snapshotRev(snapshot_id)
        tree = cls.discover(root)
        counters: Dict[str, int] = {
            "novel": 0, "dedup": 0, "photos_archived": 0, "photo_bytes": 0,
            "sidecars_total": 0, "sidecars_created": 0, "sidecars_dedup": 0,
            "sidecars_already_linked": 0, "sidecars_linked": 0,
            "sidecars_orphan": 0, "sidecar_bytes": 0,
        }
        all_shas: List[str] = []
        all_lids: List[str] = []
        vcf_entries: List[Dict[str, Any]] = []
        all_sidecars: List[Dict[str, Any]] = []
        raw_vcfs: List[Path] = []
        for entry in tree["labels"]:
            l_res = cls._compactLabel(
                store, entry, root=root, account=account,
                snapshot_id=snapshot_id, paths=paths, fallback_rev=eff_rev,
                dry_run=dry_run, progress=progress, counters=counters,
            )
            vcf_entries.extend(l_res["vcf_entries"])
            all_sidecars.extend(l_res["sidecars"])
            all_shas.extend(l_res["shas"])
            all_lids.extend(l_res["lids"])
            raw_vcfs.extend(l_res["raw_vcfs"])
        tree_sha, total_bytes = cls._treeDigest(vcf_entries, all_sidecars)
        label_names = sorted({e["label"] for e in tree["labels"] if e["label"]})
        parity: Dict[str, Any] = {"ok": True, "verified_count": len(all_shas)}
        deleted_raw = False
        if not dry_run:
            parity, deleted_raw = cls._writeTreeManifest(
                store, m_path, account=account, snapshot_id=snapshot_id,
                root_name=root.name, total_bytes=total_bytes, tree_sha=tree_sha,
                all_shas=all_shas, all_lids=all_lids, counters=counters,
                eff_rev=eff_rev, label_names=label_names, vcf_entries=vcf_entries,
                all_sidecars=all_sidecars, raw_vcfs=raw_vcfs,
                remove_original=remove_original,
            )
        return {
            "contacts_dir": str(root), "manifest_path": str(m_path),
            "dry_run": dry_run, "fallback_rev": eff_rev,
            "label_count": len(label_names), "label_names": label_names,
            "vcf_count": len(vcf_entries),
            "empty_vcf_count": sum(1 for v in vcf_entries if v["is_empty"]),
            "source_size_bytes": total_bytes, "stored_count": len(all_shas),
            "novel_count": counters["novel"], "dedup_count": counters["dedup"],
            "photos_archived": counters["photos_archived"],
            "photo_bytes": counters["photo_bytes"],
            "sidecars_total": counters["sidecars_total"],
            "sidecars_created": counters["sidecars_created"],
            "sidecars_dedup": counters["sidecars_dedup"],
            "sidecars_already_linked": counters["sidecars_already_linked"],
            "sidecars_linked": counters["sidecars_linked"],
            "sidecars_orphan": counters["sidecars_orphan"],
            "sidecar_bytes": counters["sidecar_bytes"],
            "parity_ok": bool(parity["ok"]), "deleted_raw_monolith": deleted_raw,
        }

    @staticmethod
    def _writeTreeVcf(
        store: Any,
        rel_path: str,
        shas: Sequence[str],
        out_dir: Optional[Path],
        manifest_path: Path,
        verify_only: bool,
    ) -> Dict[str, int]:
        """Verify or atomically write one label .vcf (including 0-byte)."""
        if verify_only or out_dir is None:
            return store._streamReconstruct(shas, None, manifest_path)
        dest = (out_dir / rel_path).resolve()
        dest.relative_to(out_dir)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp_p = dest.parent / f".vcf_tmp_{os.getpid()}_{uuid.uuid4().hex[:8]}"
        try:
            with tmp_p.open("wb") as fh:
                res = store._streamReconstruct(shas, fh, manifest_path)
            os.replace(tmp_p, dest)
        finally:
            if tmp_p.exists():
                tmp_p.unlink()
        return res

    @staticmethod
    def _restoreSidecar(
        store: Any,
        sc: Mapping[str, Any],
        eff_cas_root: Path,
        out_dir: Optional[Path],
        verify_only: bool,
    ) -> Dict[str, Any]:
        """Verify and optionally restore one CAS sidecar image to out_dir."""
        rel_path = str(sc.get("rel_path") or "").strip()
        sha = str(sc.get("sha256") or "").strip().lower()
        blob_p = SidecarArchiver.resolveBlob(
            eff_cas_root,
            sha,
            cas_rel_path=str(sc.get("cas_rel_path") or ""),
            ext=str(sc.get("ext") or ""),
        )
        if blob_p is None:
            return {"ok": False, "rel_path": rel_path, "reason": "missing", "bytes": 0}
        info = store._hashFile(blob_p)
        if sha and info["sha256"] != sha:
            return {
                "ok": False, "rel_path": rel_path,
                "reason": "digest_mismatch", "bytes": 0,
            }
        if not verify_only and out_dir is not None and rel_path:
            dest = (out_dir / rel_path).resolve()
            dest.relative_to(out_dir)
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp_p = dest.parent / f".sc_tmp_{os.getpid()}_{uuid.uuid4().hex[:8]}"
            try:
                tmp_p.write_bytes(blob_p.read_bytes())
                os.replace(tmp_p, dest)
            finally:
                if tmp_p.exists():
                    tmp_p.unlink()
        return {"ok": True, "rel_path": rel_path, "bytes": info["size_bytes"]}

    @classmethod
    def reconstruct(
        cls,
        store: Any,
        manifest_path: str | Path,
        output_dir: Optional[str | Path] = None,
        verify_only: bool = False,
        cas_root: Optional[str | Path] = None,
    ) -> Dict[str, Any]:
        """Restore multi-label .vcf files and CAS sidecars in O(1) RAM."""
        m_path = Path(manifest_path).expanduser().resolve()
        manifest = tier1.SnapshotManifestStore.readManifest(m_path)
        vcf_entries = list(manifest.get("vcf_files") or ())
        if not vcf_entries:
            shas = list(manifest.get("ordered_cell_sha256s") or ())
            vcf_entries = [{
                "rel_path": str(manifest.get("source_filename") or "contacts.vcf"),
                "ordered_cell_sha256s": shas,
            }]
        sidecars = list(manifest.get("sidecars") or ())
        expected = int(
            manifest.get("cell_count", len(manifest.get("ordered_cell_sha256s") or ()))
        )
        eff_verify = verify_only or output_dir is None
        out_dir = (
            Path(output_dir).expanduser().resolve()
            if (not eff_verify and output_dir is not None)
            else None
        )
        if out_dir is not None:
            out_dir.mkdir(parents=True, exist_ok=True)
        eff_cas = (
            Path(cas_root).expanduser().resolve()
            if cas_root is not None
            else (
                SidecarArchiver._casRootOf(store.cas_store)
                or store.cas_root
                or store.stream_cas_dir
            )
        )
        contact_count, vcf_bytes, empty_vcfs = 0, 0, 0
        for vf in vcf_entries:
            v_shas = list(vf.get("ordered_cell_sha256s") or ())
            if not v_shas:
                empty_vcfs += 1
            res = cls._writeTreeVcf(
                store, str(vf["rel_path"]), v_shas, out_dir, m_path, eff_verify
            )
            contact_count += res["contact_count"]
            vcf_bytes += res["bytes_written"]
        sc_ok, sc_bytes = 0, 0
        sc_missing: List[Dict[str, Any]] = []
        for sc in sidecars:
            r = cls._restoreSidecar(store, sc, eff_cas, out_dir, eff_verify)
            if r["ok"]:
                sc_ok += 1
                sc_bytes += int(r["bytes"])
            else:
                sc_missing.append(r)
        return {
            "manifest_path": str(m_path),
            "output_dir": str(out_dir) if out_dir is not None else "",
            "verify_only": eff_verify,
            "expected_count": expected,
            "contact_count": contact_count,
            "vcf_count": len(vcf_entries),
            "empty_vcf_count": empty_vcfs,
            "sidecars_expected": len(sidecars),
            "sidecars_restored": sc_ok,
            "sidecars_missing": sc_missing,
            "bytes_written": vcf_bytes + sc_bytes,
            "ok": contact_count == expected and not sc_missing,
        }
