"""CAS sidecar archiver and relative symlink manager for My Activity folders."""

import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from .ProductSubdirScanner import ProductSubdirScanner


class SidecarArchiver:
    """Archives loose My Activity product sidecars into CAS relative symlinks."""

    SOURCE_KIND = "google_takeout_myactivity"
    STREAM_NAME = "gactivity"

    @classmethod
    def listSidecars(cls, product_dir: str | Path) -> List[Path]:
        """List sorted non-core loose sidecar files and symlinks in product_dir."""
        p_dir = Path(product_dir).expanduser().resolve()
        if not p_dir.is_dir():
            return []
        return sorted(
            (e for e in p_dir.iterdir() if ProductSubdirScanner.isSidecar(e)),
            key=lambda p: p.name,
        )

    @staticmethod
    def _casRootOf(cas_store: Any, paths: Optional[Any] = None) -> Optional[Path]:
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

    @staticmethod
    def _formatCasRel(
        blob_path: Any, cas_root: Optional[Path], sha256: str, ext: str
    ) -> str:
        """Format blob_path relative to cas_root with 3-hex shard fallback."""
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
        return f"{sha256[:3]}/{sha256}{ext}" if sha256 else ""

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
    def archiveFile(
        cls,
        file_path: str | Path,
        cas_store: Any,
        paths: Optional[Any] = None,
        account: str = "",
        snapshot_id: str = "",
        product_slug: str = "",
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Archive one sidecar into CAS and swap it with a relative symlink."""
        target = Path(file_path)
        eff_slug = product_slug or ProductSubdirScanner.slugFor(target.parent.name)
        cas_root = cls._casRootOf(cas_store, paths)
        gateway: Optional[Path] = None
        if paths is not None and cas_root is not None:
            gateway = cls.ensureGateway(paths, cas_root, dry_run=dry_run)

        res = cas_store.archiveAndLinkFile(
            target,
            preferred_name=target.name,
            source_kind=cls.SOURCE_KIND,
            account=account,
            snapshot_id=snapshot_id,
            extra={"stream": cls.STREAM_NAME, "product": eff_slug},
            link_gateway=gateway,
            dry_run=dry_run,
        )
        sha = str(res.get("sha256") or "").lower()
        ext = str(res.get("canonical_ext") or "")
        mapped = cls._mapStatus(str(res.get("status") or ""), dry_run=dry_run)
        cas_rel = cls._formatCasRel(res.get("blob_path"), cas_root, sha, ext)
        link_target = (
            ""
            if dry_run
            else str(res.get("link_target") or "").replace(os.sep, "/")
        )
        return {
            "filename": target.name,
            "product_slug": eff_slug,
            "status": mapped["status"],
            "created": mapped["created"],
            "deduplicated": mapped["deduplicated"],
            "sha256": sha,
            "size_bytes": int(res.get("size_bytes") or 0),
            "canonical_ext": ext,
            "cas_rel_path": cas_rel,
            "symlink_target": link_target,
        }

    @classmethod
    def archiveProductDir(
        cls,
        product_dir: str | Path,
        cas_store: Any,
        paths: Optional[Any] = None,
        account: str = "",
        snapshot_id: str = "",
        product_slug: str = "",
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Archive all loose sidecars in product_dir into CAS relative symlinks."""
        p_dir = Path(product_dir).expanduser().resolve()
        eff_slug = product_slug or ProductSubdirScanner.slugFor(p_dir.name)
        files = cls.listSidecars(p_dir)
        by_name: Dict[str, Dict[str, Any]] = {}
        refs: List[Dict[str, Any]] = []
        created_cnt, dedup_cnt, already_cnt, total_bytes = 0, 0, 0, 0

        for fp in files:
            info = cls.archiveFile(
                fp,
                cas_store=cas_store,
                paths=paths,
                account=account,
                snapshot_id=snapshot_id,
                product_slug=eff_slug,
                dry_run=dry_run,
            )
            by_name[fp.name] = info
            refs.append(
                {
                    "filename": info["filename"],
                    "sha256": info["sha256"],
                    "size_bytes": info["size_bytes"],
                    "canonical_ext": info["canonical_ext"],
                    "cas_rel_path": info["cas_rel_path"],
                }
            )
            total_bytes += int(info.get("size_bytes") or 0)
            if info["status"] == "already_symlink":
                already_cnt += 1
            elif info["created"]:
                created_cnt += 1
            else:
                dedup_cnt += 1

        return {
            "product_dir": str(p_dir),
            "product_slug": eff_slug,
            "dry_run": dry_run,
            "total_sidecars": len(files),
            "blobs_created": created_cnt,
            "blobs_deduplicated": dedup_cnt,
            "already_symlinks": already_cnt,
            "total_bytes": total_bytes,
            "by_filename": by_name,
            "refs": refs,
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
            if cand.is_file() and cand.is_relative_to(root):
                return cand
        norm = str(sha256 or "").strip().lower()
        if len(norm) < 6:
            return None
        s_dir = root / norm[:3]
        if not s_dir.is_dir():
            return None
        if ext:
            eff_ext = ext if ext.startswith(".") else f".{ext}"
            direct = s_dir / f"{norm}{eff_ext}"
            if direct.is_file():
                return direct
        for item in sorted(s_dir.iterdir(), key=lambda p: p.name):
            if item.name.startswith(".") or item.name.endswith((".jsonl", ".tmp")):
                continue
            if (item.name == norm or item.name.startswith(norm + ".")) and item.is_file():
                return item
        return None
