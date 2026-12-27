"""CAS sidecar archiver, relative symlink manager, and stem linker."""

import hashlib
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
import uuid


class SidecarArchiver:
    """Archives loose Takeout Contacts sidecar photos into CAS symlinks."""

    SIDECAR_EXTS = frozenset({".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"})
    EXT_MIME_MAP = {
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "gif": "image/gif",
        "webp": "image/webp",
        "bmp": "image/bmp",
    }
    DUP_SUFFIX_RE = re.compile(r"^(.*?)\s*\((\d+)\)$")
    NORM_SEP_RE = re.compile(r'[/\\:*?"<>|_]+')
    WS_RE = re.compile(r"\s+")
    HASH_CHUNK = 1024 * 1024

    @classmethod
    def isSidecar(cls, path: Path) -> bool:
        """Return True when path is a non-hidden loose image sidecar file."""
        name = path.name
        if not name or name.startswith("."):
            return False
        return path.suffix.lower() in cls.SIDECAR_EXTS

    @classmethod
    def listSidecars(cls, label_dir: str | Path) -> List[Path]:
        """List sorted loose image sidecar files and symlinks in label_dir."""
        l_dir = Path(label_dir).expanduser().resolve()
        if not l_dir.is_dir():
            return []
        found: List[Path] = []
        for entry in sorted(l_dir.iterdir(), key=lambda p: p.name):
            if not cls.isSidecar(entry):
                continue
            if entry.is_symlink() or entry.is_file():
                found.append(entry)
        return found

    @staticmethod
    def _casRootOf(
        cas_store: Any, paths: Optional[Any] = None
    ) -> Optional[Path]:
        """Resolve physical CAS root directory from cas_store or paths."""
        for attr in ("archive_root", "root_dir", "cas_root", "root"):
            val = getattr(cas_store, attr, None)
            if val is not None:
                return Path(val).expanduser().resolve()
        if paths is not None and hasattr(paths, "casRoot"):
            return Path(paths.casRoot()).expanduser().resolve()
        return None

    @classmethod
    def ensureGateway(
        cls, paths: Any, cas_root: Path, dry_run: bool = False
    ) -> Path:
        """Ensure qs/data/archive symlink points to cas_root unless dry_run."""
        gateway = Path(paths.dataDir()) / "archive"
        if dry_run or gateway.is_symlink() or gateway.exists():
            return gateway
        gateway.parent.mkdir(parents=True, exist_ok=True)
        rel_cas = os.path.relpath(
            str(Path(cas_root).expanduser().resolve()),
            start=str(gateway.parent.resolve()),
        ).replace(os.sep, "/")
        gateway.symlink_to(rel_cas)
        return gateway

    @classmethod
    def _sha256File(cls, path: Path) -> Tuple[str, int]:
        """Compute streaming SHA-256 hex digest and byte length of path."""
        digest = hashlib.sha256()
        total = 0
        with path.open("rb") as fh:
            while True:
                chunk = fh.read(cls.HASH_CHUNK)
                if not chunk:
                    break
                digest.update(chunk)
                total += len(chunk)
        return (digest.hexdigest(), total)

    @classmethod
    def _normKey(cls, text: str) -> str:
        """Normalize contact name or filename stem for deterministic matching."""
        cleaned = cls.NORM_SEP_RE.sub(" ", str(text or "").strip().lower())
        return cls.WS_RE.sub(" ", cleaned).strip()

    @classmethod
    def parseStem(cls, filename: str) -> Dict[str, Any]:
        """Extract base stem, normalized key, and Takeout (N) duplicate index."""
        stem = Path(filename).stem.strip()
        dup_idx = 0
        base = stem
        match = cls.DUP_SUFFIX_RE.match(stem)
        if match and match.group(1).strip():
            base = match.group(1).strip()
            dup_idx = int(match.group(2))
        return {
            "stem": stem,
            "base": base,
            "email_key": base.strip().lower(),
            "norm_key": cls._normKey(base),
            "dup_index": dup_idx,
        }

    @staticmethod
    def _formatCasRel(
        blob_path: Any, cas_root: Optional[Path], sha256: str, ext: str
    ) -> str:
        """Format blob_path relative to cas_root using 3-hex shard fallback."""
        if blob_path is not None and cas_root is not None:
            try:
                return (
                    Path(blob_path)
                    .resolve()
                    .relative_to(cas_root.resolve())
                    .as_posix()
                )
            except ValueError:
                pass
        suffix = ext if ext.startswith(".") else (f".{ext}" if ext else "")
        return f"{sha256[:3]}/{sha256}{suffix}" if sha256 else ""

    @staticmethod
    def _mapStatus(raw_status: str, dry_run: bool) -> Dict[str, Any]:
        """Map CasArchiveStore status tokens into SidecarArchiver fields."""
        if dry_run:
            is_new = raw_status == "would_archive"
            return {
                "status": "dry_run",
                "created": is_new,
                "deduplicated": not is_new,
            }
        if raw_status == "already_linked":
            return {
                "status": "already_symlink",
                "created": False,
                "deduplicated": True,
            }
        if raw_status == "archived":
            return {
                "status": "stored",
                "created": True,
                "deduplicated": False,
            }
        return {
            "status": "deduplicated",
            "created": False,
            "deduplicated": True,
        }

    @classmethod
    def _verifyBlob(cls, blob_path: Path, expected_sha: str) -> None:
        """Verify stored CAS blob exists and matches expected SHA-256."""
        if not blob_path.is_file():
            raise FileNotFoundError(f"Missing CAS blob after store: {blob_path}")
        actual_sha, _ = cls._sha256File(blob_path)
        if expected_sha and actual_sha != expected_sha.lower():
            raise ValueError(
                f"CAS blob digest mismatch for {blob_path}: "
                f"expected {expected_sha}, got {actual_sha}"
            )

    @classmethod
    def _atomicSymlink(
        cls, target: Path, blob_path: Path, gateway: Optional[Path], cas_root: Path
    ) -> str:
        """Atomically replace target with a relative POSIX symlink to blob."""
        if gateway is not None and (gateway.is_symlink() or gateway.exists()):
            rel_inside = blob_path.resolve().relative_to(cas_root.resolve())
            link_dest = gateway / rel_inside
        else:
            link_dest = blob_path.resolve()
        rel_link = os.path.relpath(
            str(link_dest), start=str(target.parent.resolve())
        ).replace(os.sep, "/")
        tmp_link = target.parent / f".sc_link_{os.getpid()}_{uuid.uuid4().hex[:8]}"
        try:
            os.symlink(rel_link, tmp_link)
            os.replace(tmp_link, target)
        finally:
            if tmp_link.is_symlink() or tmp_link.exists():
                tmp_link.unlink()
        return rel_link

    @classmethod
    def _archiveManual(
        cls,
        target: Path,
        cas_root: Path,
        gateway: Optional[Path],
        dry_run: bool,
    ) -> Dict[str, Any]:
        """Fallback verified CAS store and atomic relative symlink replace."""
        sha, size_bytes = cls._sha256File(target)
        ext_dot = target.suffix.lower() or ".bin"
        blob_path = (cas_root / sha[:3] / f"{sha}{ext_dot}").resolve()
        if target.is_symlink() and target.resolve() == blob_path and blob_path.is_file():
            return {
                "status": "already_linked",
                "sha256": sha,
                "size_bytes": size_bytes,
                "canonical_ext": ext_dot,
                "blob_path": blob_path,
                "link_target": os.readlink(target).replace(os.sep, "/"),
            }
        existed = blob_path.is_file()
        if dry_run:
            return {
                "status": "would_dedup" if existed else "would_archive",
                "sha256": sha,
                "size_bytes": size_bytes,
                "canonical_ext": ext_dot,
                "blob_path": blob_path,
                "link_target": "",
            }
        if not existed:
            blob_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_b = blob_path.parent / f".cas_tmp_{os.getpid()}_{uuid.uuid4().hex[:8]}"
            try:
                tmp_b.write_bytes(target.read_bytes())
                os.replace(tmp_b, blob_path)
            finally:
                if tmp_b.exists():
                    tmp_b.unlink()
        cls._verifyBlob(blob_path, sha)
        link_target = cls._atomicSymlink(target, blob_path, gateway, cas_root)
        return {
            "status": "deduplicated" if existed else "archived",
            "sha256": sha,
            "size_bytes": size_bytes,
            "canonical_ext": ext_dot,
            "blob_path": blob_path,
            "link_target": link_target,
        }

    @classmethod
    def archiveFile(
        cls,
        file_path: str | Path,
        cas_store: Any,
        paths: Optional[Any] = None,
        account: str = "",
        snapshot_id: str = "",
        label: str = "",
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Archive one sidecar into CAS and replace with a relative symlink."""
        target = Path(file_path)
        if target.is_symlink() and not target.exists():
            raise FileNotFoundError(f"Broken sidecar symlink: {target}")
        cas_root = cls._casRootOf(cas_store, paths)
        gateway: Optional[Path] = None
        if paths is not None and cas_root is not None:
            gateway = cls.ensureGateway(paths, cas_root, dry_run=dry_run)
        if cas_store is not None and hasattr(cas_store, "archiveAndLinkFile"):
            res = cas_store.archiveAndLinkFile(
                target,
                preferred_name=target.name,
                source_kind="google_takeout_contacts",
                account=account,
                snapshot_id=snapshot_id,
                extra={"stream": "contacts", "label": label},
                link_gateway=gateway,
                dry_run=dry_run,
            )
        elif cas_root is not None:
            res = cls._archiveManual(target, cas_root, gateway, dry_run=dry_run)
        else:
            raise ValueError("SidecarArchiver requires cas_store or paths.casRoot()")
        sha = str(res.get("sha256") or "").lower()
        blob_p = res.get("blob_path")
        if not dry_run and blob_p is not None:
            cls._verifyBlob(Path(blob_p), sha)
        ext_dot = str(res.get("canonical_ext") or target.suffix.lower())
        ext = ext_dot.lstrip(".").lower()
        mapped = cls._mapStatus(str(res.get("status") or ""), dry_run=dry_run)
        stem_info = cls.parseStem(target.name)
        rel_path = f"{label}/{target.name}" if label else target.name
        return {
            "filename": target.name,
            "label": label,
            "rel_path": rel_path,
            "status": mapped["status"],
            "created": mapped["created"],
            "deduplicated": mapped["deduplicated"],
            "sha256": sha,
            "size_bytes": int(res.get("size_bytes") or 0),
            "canonical_ext": ext_dot,
            "ext": ext,
            "mime": cls.EXT_MIME_MAP.get(ext, "application/octet-stream"),
            "cas_rel_path": cls._formatCasRel(blob_p, cas_root, sha, ext_dot),
            "symlink_target": (
                ""
                if dry_run
                else str(res.get("link_target") or "").replace(os.sep, "/")
            ),
            "stem_base": stem_info["base"],
            "dup_index": stem_info["dup_index"],
        }

    @classmethod
    def archiveLabelDir(
        cls,
        label_dir: str | Path,
        cas_store: Any,
        paths: Optional[Any] = None,
        account: str = "",
        snapshot_id: str = "",
        label: Optional[str] = None,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Archive all loose sidecars in label_dir into CAS relative symlinks."""
        l_dir = Path(label_dir).expanduser().resolve()
        lbl = l_dir.name if label is None else label
        files = cls.listSidecars(l_dir)
        by_name: Dict[str, Dict[str, Any]] = {}
        sidecars: List[Dict[str, Any]] = []
        created_cnt = 0
        dedup_cnt = 0
        already_cnt = 0
        total_bytes = 0
        for fp in files:
            info = cls.archiveFile(
                fp,
                cas_store=cas_store,
                paths=paths,
                account=account,
                snapshot_id=snapshot_id,
                label=lbl,
                dry_run=dry_run,
            )
            by_name[fp.name] = info
            sidecars.append(info)
            total_bytes += int(info.get("size_bytes") or 0)
            if info["status"] == "already_symlink":
                already_cnt += 1
            elif info["created"]:
                created_cnt += 1
            else:
                dedup_cnt += 1
        return {
            "label_dir": str(l_dir),
            "label": lbl,
            "dry_run": dry_run,
            "total_sidecars": len(files),
            "blobs_created": created_cnt,
            "blobs_deduplicated": dedup_cnt,
            "already_symlinks": already_cnt,
            "total_bytes": total_bytes,
            "by_filename": by_name,
            "sidecars": sidecars,
        }

    @classmethod
    def _buildCardIndex(
        cls, cards: Sequence[Mapping[str, Any]]
    ) -> Tuple[Dict[str, List[int]], Dict[str, List[int]], Dict[str, List[int]]]:
        """Index card positions by normalized FN, structured N, and email."""
        fn_map: Dict[str, List[int]] = {}
        name_map: Dict[str, List[int]] = {}
        email_map: Dict[str, List[int]] = {}
        for idx, card in enumerate(cards):
            fn_key = cls._normKey(str(card.get("fn") or ""))
            if fn_key:
                fn_map.setdefault(fn_key, []).append(idx)
            n_obj = card.get("n") or {}
            if isinstance(n_obj, Mapping):
                given = str(n_obj.get("given") or "").strip()
                family = str(n_obj.get("family") or "").strip()
                for combo in (f"{given} {family}", f"{family} {given}"):
                    nk = cls._normKey(combo)
                    if nk:
                        name_map.setdefault(nk, []).append(idx)
            for em in card.get("emails") or ():
                raw_em = em.get("value", "") if isinstance(em, Mapping) else str(em)
                ek = str(raw_em).strip().lower()
                if ek:
                    email_map.setdefault(ek, []).append(idx)
        return (fn_map, name_map, email_map)

    @staticmethod
    def _pickCandidate(cands: Sequence[int], dup_index: int) -> int:
        """Select deterministic card position for Takeout (N) duplicate index."""
        if len(cands) == 1 or dup_index <= 0:
            return cands[0]
        if dup_index < len(cands):
            return cands[dup_index]
        return cands[-1]

    @classmethod
    def _matchSidecar(
        cls,
        item: Mapping[str, Any],
        fn_map: Mapping[str, List[int]],
        name_map: Mapping[str, List[int]],
        email_map: Mapping[str, List[int]],
    ) -> Tuple[Optional[int], str, str, int]:
        """Match one sidecar entry to a card index by email, FN, or N stem."""
        parsed = cls.parseStem(str(item.get("filename") or ""))
        dup_idx = int(parsed["dup_index"])
        em_key = str(parsed["email_key"])
        norm_key = str(parsed["norm_key"])
        if em_key and em_key in email_map:
            kind = "email_dup" if dup_idx > 0 else "email"
            return (cls._pickCandidate(email_map[em_key], dup_idx), kind, em_key, dup_idx)
        if norm_key and norm_key in fn_map:
            kind = "fn_dup" if dup_idx > 0 else "fn"
            return (cls._pickCandidate(fn_map[norm_key], dup_idx), kind, norm_key, dup_idx)
        if norm_key and norm_key in name_map:
            kind = "name_dup" if dup_idx > 0 else "name"
            return (cls._pickCandidate(name_map[norm_key], dup_idx), kind, norm_key, dup_idx)
        return (None, "", norm_key or em_key, dup_idx)

    @classmethod
    def linkCards(
        cls,
        cards: Sequence[Mapping[str, Any]],
        archived_items: Sequence[Mapping[str, Any]] | Mapping[str, Mapping[str, Any]],
        label: str = "",
    ) -> Dict[str, Any]:
        """Link archived per-label sidecar SHA-256 refs to parsed contacts."""
        items: List[Mapping[str, Any]] = (
            list(archived_items.values())
            if isinstance(archived_items, Mapping)
            else list(archived_items)
        )
        items.sort(key=lambda r: str(r.get("filename") or ""))
        fn_map, name_map, email_map = cls._buildCardIndex(cards)
        refs_by_index: Dict[int, List[Dict[str, Any]]] = {}
        seen_per_card: Dict[int, set] = {}
        annotated: List[Dict[str, Any]] = []
        orphans: List[Dict[str, Any]] = []
        linked_cnt = 0

        for item in items:
            pos, m_kind, m_key, dup_idx = cls._matchSidecar(
                item, fn_map, name_map, email_map
            )
            lbl = str(item.get("label") or label)
            fname = str(item.get("filename") or "")
            rel_p = str(item.get("rel_path") or (f"{lbl}/{fname}" if lbl else fname))
            ref = {
                "kind": "sidecar",
                "sha256": str(item.get("sha256") or "").lower(),
                "mime": str(item.get("mime") or ""),
                "ext": str(item.get("ext") or ""),
                "size_bytes": int(item.get("size_bytes") or 0),
                "filename": fname,
                "label": lbl,
                "rel_path": rel_p,
                "cas_rel_path": str(item.get("cas_rel_path") or ""),
                "symlink_target": str(item.get("symlink_target") or ""),
                "match_kind": m_kind,
                "match_key": m_key,
                "dup_index": dup_idx,
                "archived": str(item.get("status") or "") != "dry_run",
            }
            if pos is None:
                entry = {**ref, "matched": False, "card_index": None, "card_sha256": ""}
                orphans.append(entry)
                annotated.append(entry)
                continue
            card = cards[pos]
            c_idx = int(card.get("card_index", pos))
            c_sha = str(card.get("raw_sha256") or "")
            dedup_key = (ref["sha256"], fname)
            seen = seen_per_card.setdefault(pos, set())
            if dedup_key not in seen:
                seen.add(dedup_key)
                refs_by_index.setdefault(pos, []).append(ref)
            linked_cnt += 1
            annotated.append(
                {**ref, "matched": True, "card_index": c_idx, "card_sha256": c_sha}
            )

        return {
            "refs_by_pos": refs_by_index,
            "sidecars": annotated,
            "orphans": orphans,
            "linked_count": linked_cnt,
            "orphan_count": len(orphans),
        }

    @classmethod
    def resolveBlob(
        cls,
        cas_root: str | Path,
        sha256: str,
        cas_rel_path: str = "",
        ext: str = "",
    ) -> Optional[Path]:
        """Resolve an archived sidecar blob path inside cas_root if present."""
        root = Path(cas_root).expanduser().resolve()
        if cas_rel_path:
            cand = (root / cas_rel_path).resolve()
            try:
                cand.relative_to(root)
                if cand.is_file():
                    return cand
            except ValueError:
                pass
        sha = str(sha256 or "").strip().lower()
        if len(sha) < 4:
            return None
        exts = [ext.lstrip(".").lower()] if ext else []
        for fallback in ("jpg", "jpeg", "png", "gif", "webp", "bmp", "bin"):
            if fallback not in exts:
                exts.append(fallback)
        for cand_ext in exts:
            cand = (root / sha[:3] / f"{sha}.{cand_ext}").resolve()
            if cand.is_file():
                return cand
        return None
