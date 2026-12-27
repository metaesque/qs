"""CAS attachment deduplicator and relative symlink manager for Google Chat."""

import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional


class AttachmentArchiver:
    """Deduplicates Google Chat Takeout attachments into CAS relative symlinks."""

    CORE_FILENAMES = frozenset(
        {
            "group_info.json",
            "messages.json",
            "messages.manifest.json.gz",
        }
    )

    @classmethod
    def isCoreFile(cls, path: Path) -> bool:
        """Return True when path is a core group JSON/manifest or hidden file."""
        name = path.name
        return name.startswith(".") or name in cls.CORE_FILENAMES

    @classmethod
    def listAttachments(cls, group_dir: str | Path) -> List[Path]:
        """List sorted non-core attachment files and symlinks in group_dir."""
        g_dir = Path(group_dir).expanduser().resolve()
        if not g_dir.is_dir():
            return []
        found: List[Path] = []
        for entry in sorted(g_dir.iterdir(), key=lambda p: p.name):
            if cls.isCoreFile(entry):
                continue
            if entry.is_symlink() or entry.is_file():
                found.append(entry)
        return found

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
        return f"{sha256[:3]}/{sha256}{ext}" if sha256 else ""

    @staticmethod
    def _mapStatus(raw_status: str, dry_run: bool) -> Dict[str, Any]:
        """Map CasArchiveStore status tokens into AttachmentArchiver status fields."""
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
        group_id: str = "",
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Deduplicate one attachment into CAS and replace with relative symlink."""
        target = Path(file_path)
        cas_root = cls._casRootOf(cas_store, paths)
        gateway: Optional[Path] = None
        if paths is not None and cas_root is not None:
            gateway = cls.ensureGateway(paths, cas_root, dry_run=dry_run)

        res = cas_store.archiveAndLinkFile(
            target,
            preferred_name=target.name,
            source_kind="google_takeout_gchat",
            account=account,
            snapshot_id=snapshot_id,
            extra={"stream": "gchat", "group_id": group_id},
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
    def archiveGroupDir(
        cls,
        group_dir: str | Path,
        cas_store: Any,
        paths: Optional[Any] = None,
        account: str = "",
        snapshot_id: str = "",
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Deduplicate all attachments in group_dir into CAS relative symlinks."""
        g_dir = Path(group_dir).expanduser().resolve()
        files = cls.listAttachments(g_dir)
        by_name: Dict[str, Dict[str, Any]] = {}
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
                group_id=g_dir.name,
                dry_run=dry_run,
            )
            by_name[fp.name] = info
            total_bytes += int(info.get("size_bytes") or 0)
            if info["status"] == "already_symlink":
                already_cnt += 1
            elif info["created"]:
                created_cnt += 1
            else:
                dedup_cnt += 1

        return {
            "group_dir": str(g_dir),
            "dry_run": dry_run,
            "total_attachments": len(files),
            "blobs_created": created_cnt,
            "blobs_deduplicated": dedup_cnt,
            "already_symlinks": already_cnt,
            "total_bytes": total_bytes,
            "by_filename": by_name,
        }

    @classmethod
    def bindMessageMeta(
        cls,
        msg: Mapping[str, Any],
        archived_by_name: Mapping[str, Mapping[str, Any]],
    ) -> Dict[str, Any]:
        """Enrich one message's attached_files entries with CAS sha256 and paths."""
        out = dict(msg)
        enriched: List[Dict[str, Any]] = []
        for item in msg.get("attached_files") or ():
            if not isinstance(item, Mapping):
                continue
            row = dict(item)
            exp_name = str(row.get("export_name") or "").strip()
            orig_name = str(row.get("original_name") or "").strip()
            hit = archived_by_name.get(exp_name) or archived_by_name.get(orig_name)
            if hit is not None:
                row["sha256"] = str(hit.get("sha256") or "")
                row["size_bytes"] = int(hit.get("size_bytes") or 0)
                row["cas_rel_path"] = str(hit.get("cas_rel_path") or "")
                row["symlink_target"] = str(hit.get("symlink_target") or "")
            enriched.append(row)
        out["attached_files"] = enriched
        return out
