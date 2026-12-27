"""Tier-1 pack-shard store, photo CAS archiver, and tree reconstructor."""

import base64
import hashlib
import inspect
import os
from pathlib import Path
import tempfile
from typing import Any, BinaryIO, Dict, Iterator, List, Mapping, Optional, Sequence, Set, Tuple
import uuid

from .TreeStore import TreeStore
from .VcardParser import VcardParser
from mxy.qs.takeout import tier1  # AtomicUnitStore, SnapshotManifestStore

"""Tier-1 pack-shard store, photo CAS archiver, and .vcf reconstructor."""

"""Tier-1 pack-shard store, photo CAS archiver, and tree reconstructor."""

import base64
import hashlib
import inspect
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
from typing import Any, BinaryIO, Dict, Iterator, List, Mapping, Optional, Sequence, Set, Tuple
import uuid

from .SidecarArchiver import SidecarArchiver
from .VcardParser import VcardParser
from mxy.qs.takeout import tier1  # AtomicUnitStore, SnapshotManifestStore


class Tier1Store:
    """Compacts Takeout Contacts .vcf files into Tier-1 shards and photo CAS."""

    HASH_CHUNK_BYTES = 1024 * 1024
    DEFAULT_GRANULARITY = "month"
    PHOTO_SUBDIR = "contacts_photos"
    BYTES_METHODS = ("putBytes", "storeBytes", "archiveBytes", "put_bytes", "store_bytes")
    FILE_METHODS = ("archiveFile", "putFile", "storeFile", "archive_file", "put_file")

    def __init__(
        self,
        stream_cas_dir: str | Path,
        cas_store: Optional[Any] = None,
        cas_root: Optional[str | Path] = None,
        granularity: str = DEFAULT_GRANULARITY,
    ) -> None:
        """Bind Tier-1 stream_cas dir, optional CasArchiveStore, and cas_root."""
        self.stream_cas_dir: Path = Path(stream_cas_dir).expanduser().resolve()
        self.cas_store: Optional[Any] = cas_store
        self.cas_root: Optional[Path] = (
            Path(cas_root).expanduser().resolve() if cas_root is not None else None
        )
        self.unit_store: tier1.AtomicUnitStore = tier1.AtomicUnitStore(
            self.stream_cas_dir,
            mode=tier1.AtomicUnitStore.MODE_PACK_SHARD,
            granularity=granularity,
        )

    @classmethod
    def manifestPathFor(cls, vcf_path: str | Path) -> Path:
        """Return canonical {stem}.manifest.json.gz path beside vcf_path."""
        src = Path(vcf_path)
        return src.parent / f"{src.stem}.manifest.json.gz"

    @classmethod
    def treeManifestPath(cls, contacts_dir: str | Path) -> Path:
        """Return canonical contacts.manifest.json.gz path for a tree root."""
        return TreeStore.manifestPath(contacts_dir)

    @classmethod
    def _hashFile(cls, path: Path) -> Dict[str, Any]:
        """Compute streaming SHA-256 hex digest and byte size in O(1) RAM."""
        digest = hashlib.sha256()
        total = 0
        with path.open("rb") as fh:
            while True:
                chunk = fh.read(cls.HASH_CHUNK_BYTES)
                if not chunk:
                    break
                digest.update(chunk)
                total += len(chunk)
        return {"sha256": digest.hexdigest(), "size_bytes": total}

    @classmethod
    def unitSha256(cls, unit: Mapping[str, Any]) -> str:
        """Recompute 64-hex SHA-256 over the unit's raw vCard bytes."""
        b64_val = str(unit.get("raw_vcard_b64") or "")
        if not b64_val:
            return ""
        raw = base64.b64decode(b64_val.encode("ascii"))
        return hashlib.sha256(raw).hexdigest()

    @classmethod
    def buildUnit(
        cls,
        card: Mapping[str, Any],
        photo_refs: Optional[Sequence[Mapping[str, Any]]] = None,
        label: str = "",
        source_rel: str = "",
    ) -> Dict[str, Any]:
        """Assemble an immutable Tier-1 per-contact JSON unit dictionary."""
        raw_bytes = str(card.get("raw_vcard") or "").encode("utf-8")
        unit_sha = (
            str(card.get("raw_sha256") or "").strip().lower()
            or hashlib.sha256(raw_bytes).hexdigest()
        )
        return {
            "schema_version": 1,
            "content_sha256": unit_sha,
            "cell_sha256": unit_sha,
            "raw_sha256": unit_sha,
            "version": str(card.get("version") or ""),
            "uid": str(card.get("uid") or ""),
            "fn": str(card.get("fn") or ""),
            "rev": str(card.get("rev") or ""),
            "rev_source": str(card.get("rev_source") or ""),
            "label": str(label or ""),
            "source_rel": str(source_rel or ""),
            "card_index": int(card.get("card_index") or 0),
            "source_path": str(card.get("source_path") or ""),
            "photo_refs": [dict(r) for r in (photo_refs or ())],
            "photo_urls": list(card.get("photo_urls") or ()),
            "raw_vcard_b64": base64.b64encode(raw_bytes).decode("ascii"),
        }

    def _callCasBytes(
        self,
        raw_bytes: bytes,
        ext: str,
        sha: str,
        account: str,
        snapshot_id: str,
    ) -> Optional[str]:
        """Invoke a bytes-level method on self.cas_store if available."""
        if self.cas_store is None:
            return None
        fname = f"{sha[:16]}.{ext}" if ext else f"{sha[:16]}.bin"
        meta = {"account": account, "snapshot_id": snapshot_id, "stream": "contacts"}
        for name in self.BYTES_METHODS:
            fn = getattr(self.cas_store, name, None)
            if not callable(fn):
                continue
            params = inspect.signature(fn).parameters
            kwargs: Dict[str, Any] = {}
            for key, val in (
                ("filename", fname), ("ext", ext), ("extension", ext),
                ("account", account), ("snapshot_id", snapshot_id), ("metadata", meta),
            ):
                if key in params:
                    kwargs[key] = val
            return self._extractCasPath(fn(raw_bytes, **kwargs))
        return None

    def _callCasFile(
        self,
        raw_bytes: bytes,
        ext: str,
        sha: str,
        account: str,
        snapshot_id: str,
    ) -> Optional[str]:
        """Invoke a file-level method on self.cas_store via a temp file."""
        if self.cas_store is None:
            return None
        fname = f"{sha[:16]}.{ext}" if ext else f"{sha[:16]}.bin"
        for name in self.FILE_METHODS:
            fn = getattr(self.cas_store, name, None)
            if not callable(fn):
                continue
            with tempfile.TemporaryDirectory() as tmp:
                tmp_file = Path(tmp).resolve() / fname
                tmp_file.write_bytes(raw_bytes)
                params = inspect.signature(fn).parameters
                kwargs: Dict[str, Any] = {}
                for key, val in (("account", account), ("snapshot_id", snapshot_id)):
                    if key in params:
                        kwargs[key] = val
                return self._extractCasPath(fn(tmp_file, **kwargs))
        return None

    @staticmethod
    def _extractCasPath(res: Any) -> str:
        """Extract canonical CAS path string from a cas_store return value."""
        if isinstance(res, Mapping):
            for key in ("cas_path", "path", "blob_path", "rel_path"):
                if res.get(key):
                    return str(res[key])
            return ""
        return str(res) if isinstance(res, (str, Path)) else ""

    def _writeLocalCas(self, raw_bytes: bytes, sha: str, ext: str) -> str:
        """Atomically persist photo bytes under cas_root or stream_cas_dir."""
        base = self.cas_root if self.cas_root is not None else self.stream_cas_dir
        suffix = f".{ext}" if ext else ".bin"
        target = base / self.PHOTO_SUBDIR / sha[:2] / f"{sha}{suffix}"
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp_p = target.parent / f".photo_tmp_{os.getpid()}_{uuid.uuid4().hex[:8]}"
            try:
                tmp_p.write_bytes(raw_bytes)
                os.replace(tmp_p, target)
            finally:
                if tmp_p.exists():
                    tmp_p.unlink()
        return str(target)

    def archivePhoto(
        self,
        photo: Mapping[str, Any],
        *,
        source_dir: Optional[str | Path] = None,
        account: str = "",
        snapshot_id: str = "",
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Archive inline or sidecar photo bytes into CAS and return ref dict."""
        kind = str(photo.get("kind") or "inline")
        uri = str(photo.get("uri") or "").strip()
        raw_bytes = photo.get("bytes")
        if raw_bytes is None and kind == "sidecar" and uri and source_dir is not None:
            base_dir = Path(source_dir).expanduser().resolve()
            cand = (base_dir / uri).resolve()
            try:
                cand.relative_to(base_dir)
                if cand.is_file():
                    raw_bytes = cand.read_bytes()
            except ValueError:
                raw_bytes = None
        if not isinstance(raw_bytes, (bytes, bytearray)) or not raw_bytes:
            return {
                "kind": kind, "sha256": str(photo.get("sha256") or ""),
                "mime": str(photo.get("mime") or ""), "ext": str(photo.get("ext") or ""),
                "size_bytes": int(photo.get("size_bytes") or 0),
                "uri": uri, "cas_path": "", "archived": False,
            }
        blob = bytes(raw_bytes)
        sha = str(photo.get("sha256") or "").strip().lower() or hashlib.sha256(blob).hexdigest()
        mime, ext = str(photo.get("mime") or ""), str(photo.get("ext") or "")
        if not mime or not ext:
            inf_mime, inf_ext = VcardParser._inferMime(blob, {})
            mime, ext = mime or inf_mime, ext or inf_ext
        cas_path = ""
        if not dry_run:
            cas_path = (
                self._callCasBytes(blob, ext, sha, account, snapshot_id)
                or self._callCasFile(blob, ext, sha, account, snapshot_id)
                or self._writeLocalCas(blob, sha, ext)
            )
        return {
            "kind": kind, "sha256": sha, "mime": mime, "ext": ext,
            "size_bytes": len(blob), "uri": uri, "cas_path": cas_path,
            "archived": bool(cas_path) and not dry_run,
        }

    def _finalizeCleanup(
        self,
        src: Path,
        m_path: Path,
        expected_count: int,
        remove_original: bool,
    ) -> Dict[str, Any]:
        """Verify 100% Tier-1 parity before optionally unlinking raw .vcf."""
        parity = self.verifyParity(m_path, expected_count=expected_count)
        deleted_raw = False
        if remove_original and parity["ok"] and src.is_file():
            src.unlink()
            tier1.SnapshotManifestStore.markRawDeleted(m_path, True)
            deleted_raw = True
        return {"parity": parity, "deleted_raw_monolith": deleted_raw}

    def _ingestCard(
        self,
        card: Mapping[str, Any],
        *,
        source_dir: Path,
        account: str,
        snapshot_id: str,
        dry_run: bool,
        counters: Dict[str, int],
        extra_refs: Optional[Sequence[Mapping[str, Any]]] = None,
        label: str = "",
        source_rel: str = "",
    ) -> Dict[str, Any]:
        """Archive card photos, attach sidecar refs, and store Tier-1 unit."""
        refs: List[Dict[str, Any]] = []
        seen: Set[Tuple[str, str]] = set()
        for photo in card.get("photos", ()):
            if str(photo.get("kind") or "").strip().lower() == "uri":
                continue
            ref = self.archivePhoto(
                photo, source_dir=source_dir, account=account,
                snapshot_id=snapshot_id, dry_run=dry_run,
            )
            refs.append(ref)
            if ref.get("sha256"):
                seen.add((str(ref["sha256"]), str(ref.get("uri") or "")))
                counters["photos_archived"] += 1
                counters["photo_bytes"] += int(ref.get("size_bytes") or 0)
        for sref in extra_refs or ():
            key = (str(sref.get("sha256") or ""), str(sref.get("filename") or ""))
            if key not in seen:
                seen.add(key)
                refs.append(dict(sref))
        unit = self.buildUnit(
            card, photo_refs=refs, label=label, source_rel=source_rel
        )
        sha = unit["content_sha256"]
        lid = unit["uid"] or sha
        if dry_run:
            counters["dedup" if self.unit_store.hasUnit(sha) else "novel"] += 1
        else:
            res = self.unit_store.putUnit(sha, unit, utc_ts=unit["rev"], logical_id=lid)
            counters["novel" if res["novel"] else "dedup"] += 1
        return unit

    def compactVcf(
        self,
        vcf_path: str | Path,
        account: str = "",
        snapshot_id: str = "",
        manifest_path: Optional[str | Path] = None,
        remove_original: bool = False,
        dry_run: bool = False,
        progress: Any = None,
        fallback_rev: str = "",
    ) -> Dict[str, Any]:
        """Stream .vcf into Tier-1 shards, archive photos, and write manifest."""
        src = Path(vcf_path).expanduser().resolve()
        if not src.is_file():
            raise FileNotFoundError(f"Contacts vCard file not found: {src}")
        m_path = (
            Path(manifest_path).expanduser().resolve()
            if manifest_path is not None
            else self.manifestPathFor(src)
        )
        eff_rev = fallback_rev or VcardParser.snapshotRev(snapshot_id)
        src_info = self._hashFile(src)
        ordered_shas: List[str] = []
        ordered_lids: List[str] = []
        counters = {"novel": 0, "dedup": 0, "photos_archived": 0, "photo_bytes": 0}
        for card in VcardParser.iterFile(src, fallback_rev=eff_rev):
            unit = self._ingestCard(
                card, source_dir=src.parent, account=account,
                snapshot_id=snapshot_id, dry_run=dry_run,
                counters=counters, source_rel=src.name,
            )
            ordered_shas.append(unit["content_sha256"])
            ordered_lids.append(unit["uid"] or unit["content_sha256"])
            if progress is not None and hasattr(progress, "advance"):
                progress.advance(1)
        parity: Dict[str, Any] = {"ok": True, "verified_count": len(ordered_shas)}
        deleted_raw = False
        if not dry_run:
            payload = tier1.SnapshotManifestStore.buildPayload(
                account=account, snapshot_id=snapshot_id,
                source_filename=src.name, source_format="vcard",
                source_size_bytes=src_info["size_bytes"],
                source_sha256=src_info["sha256"],
                ordered_shas=ordered_shas, ordered_logical_ids=ordered_lids,
                storage_mode=tier1.AtomicUnitStore.MODE_PACK_SHARD,
                novel_count=counters["novel"], dedup_count=counters["dedup"],
                deleted_raw_monolith=False,
            )
            tier1.SnapshotManifestStore.writeManifest(m_path, payload)
            clean = self._finalizeCleanup(
                src, m_path, len(ordered_shas), remove_original
            )
            parity, deleted_raw = clean["parity"], clean["deleted_raw_monolith"]
        return {
            "vcf_path": str(src), "manifest_path": str(m_path),
            "dry_run": dry_run, "source_size_bytes": src_info["size_bytes"],
            "source_sha256": src_info["sha256"], "stored_count": len(ordered_shas),
            "novel_count": counters["novel"], "dedup_count": counters["dedup"],
            "photos_archived": counters["photos_archived"],
            "photo_bytes": counters["photo_bytes"],
            "parity_ok": bool(parity["ok"]), "deleted_raw_monolith": deleted_raw,
        }

    @classmethod
    def discoverTree(cls, contacts_dir: str | Path) -> Dict[str, Any]:
        """Discover per-label .vcf files and loose sidecars under contacts_dir."""
        return TreeStore.discover(contacts_dir)

    def compactTree(
        self,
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
        """Compact a multi-label Takeout/Contacts tree via TreeStore."""
        return TreeStore.compact(
            self, contacts_dir, account=account, snapshot_id=snapshot_id,
            manifest_path=manifest_path, paths=paths, fallback_rev=fallback_rev,
            remove_original=remove_original, dry_run=dry_run, progress=progress,
        )

    def verifyParity(
        self,
        manifest_path: str | Path,
        expected_count: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Verify manifest count, unit presence, and recomputed vCard SHA-256."""
        base = tier1.SnapshotManifestStore.verifyParity(
            manifest_path,
            self.unit_store,
            expected_count=expected_count,
            recompute_digest=True,
        )
        mismatches = list(base.get("digest_mismatches") or ())
        if base["ok"]:
            manifest = tier1.SnapshotManifestStore.readManifest(manifest_path)
            checked: Dict[str, bool] = {}
            for raw_sha in manifest["ordered_cell_sha256s"]:
                sha = str(raw_sha).strip().lower()
                if sha in checked:
                    continue
                unit = self.unit_store.getUnit(sha)
                actual = self.unitSha256(unit) if unit is not None else ""
                if actual != sha:
                    mismatches.append({"expected": sha, "actual": actual})
                    checked[sha] = False
                else:
                    checked[sha] = True
        return {
            **base,
            "ok": bool(base["ok"]) and not mismatches,
            "digest_mismatches": mismatches,
        }

    def iterManifest(
        self, manifest_path: str | Path
    ) -> Iterator[Dict[str, Any]]:
        """Stream immutable per-contact unit dicts in manifest order."""
        manifest = tier1.SnapshotManifestStore.readManifest(manifest_path)
        for raw_sha in manifest["ordered_cell_sha256s"]:
            sha = str(raw_sha).strip().lower()
            unit = self.unit_store.getUnit(sha)
            if unit is None:
                raise KeyError(
                    f"Missing Contacts Tier-1 unit {sha} for {manifest_path}."
                )
            yield unit

    def iterUnits(
        self, wanted_shas: Optional[Set[str]] = None
    ) -> Iterator[Dict[str, Any]]:
        """Yield stored Tier-1 contact units from pack shards in index order."""
        yield from self.unit_store.pack_shard.iterRecords(wanted_shas=wanted_shas)

    def _streamReconstruct(
        self,
        shas: Sequence[str],
        writer: Optional[BinaryIO],
        manifest_path: Path,
    ) -> Dict[str, int]:
        """Stream decoded raw vCard blocks for shas into writer in O(1) RAM."""
        contact_count = 0
        bytes_written = 0
        for raw_sha in shas:
            sha = str(raw_sha).strip().lower()
            unit = self.unit_store.getUnit(sha)
            if unit is None:
                raise KeyError(
                    f"Missing Contacts Tier-1 unit {sha} for {manifest_path}."
                )
            raw_card = base64.b64decode(str(unit["raw_vcard_b64"]).encode("ascii"))
            if not raw_card.endswith(b"\n"):
                raw_card += b"\r\n"
            if writer is not None:
                writer.write(raw_card)
            bytes_written += len(raw_card)
            contact_count += 1
        return {"contact_count": contact_count, "bytes_written": bytes_written}

    def reconstructVcf(
        self,
        manifest_path: str | Path,
        output_path: Optional[str | Path] = None,
        verify_only: bool = False,
    ) -> Dict[str, Any]:
        """Stream approximate .vcf reconstruction from Tier-1 pack shards."""
        m_path = Path(manifest_path).expanduser().resolve()
        manifest = tier1.SnapshotManifestStore.readManifest(m_path)
        shas = manifest["ordered_cell_sha256s"]
        expected = int(manifest.get("cell_count", len(shas)))
        if verify_only or output_path is None:
            res = self._streamReconstruct(shas, None, m_path)
            return {
                "manifest_path": str(m_path), "output_path": "",
                "verify_only": True, "expected_count": expected,
                "ok": res["contact_count"] == expected, **res,
            }
        out_p = Path(output_path).expanduser().resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        tmp_p = out_p.parent / f".vcf_tmp_{os.getpid()}_{uuid.uuid4().hex[:8]}.vcf"
        try:
            with tmp_p.open("wb") as fh:
                res = self._streamReconstruct(shas, fh, m_path)
            os.replace(tmp_p, out_p)
        finally:
            if tmp_p.exists():
                tmp_p.unlink()
        return {
            "manifest_path": str(m_path), "output_path": str(out_p),
            "verify_only": False, "expected_count": expected,
            "ok": res["contact_count"] == expected, **res,
        }

    def reconstructTree(
        self,
        manifest_path: str | Path,
        output_dir: Optional[str | Path] = None,
        verify_only: bool = False,
        cas_root: Optional[str | Path] = None,
    ) -> Dict[str, Any]:
        """Restore multi-label .vcf files and CAS sidecars via TreeStore."""
        return TreeStore.reconstruct(
            self,
            manifest_path,
            output_dir=output_dir,
            verify_only=verify_only,
            cas_root=cas_root,
        )

    def stats(self) -> Dict[str, Any]:
        """Return underlying Tier-1 AtomicUnitStore pack-shard telemetry."""
        return self.unit_store.stats()
