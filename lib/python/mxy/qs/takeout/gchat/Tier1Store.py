"""Adaptive per-group Tier-1 store, mutation ledger, and messages.json rebuild."""

import datetime
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Set, TextIO, Tuple
import uuid

from .AttachmentArchiver import AttachmentArchiver
from .ChatStreamer import ChatStreamer
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs.takeout import tier1  # AtomicUnitStore, SnapshotManifestStore


class Tier1Store:
    """Compacts Google Chat messages.json into adaptive UTC-Month/UTC-Day shards."""

    MANIFEST_FILENAME = "messages.manifest.json.gz"
    GROUPS_DIRNAME = "groups"
    LOGICAL_INDEX_FILE = "logical_index.json"
    MUTATIONS_FILE = "upstream_mutations.jsonl"
    HASH_CHUNK_BYTES = 1024 * 1024
    DEFAULT_MONTH_PROMOTE_COUNT = 1000
    DEFAULT_DAY_PROMOTE_COUNT = 100

    def __init__(
        self,
        stream_cas_dir: str | Path,
        cas_store: Optional[Any] = None,
        paths: Optional[Any] = None,
        month_promote_count: int = DEFAULT_MONTH_PROMOTE_COUNT,
        day_promote_count: int = DEFAULT_DAY_PROMOTE_COUNT,
        granularity: str = "auto",
        clock_fn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind stream_cas root, CAS store, adaptive thresholds, and clock."""
        self.stream_cas_dir: Path = Path(stream_cas_dir).expanduser().resolve()
        self.cas_store: Optional[Any] = cas_store
        self.paths: Optional[Any] = paths
        self.month_promote_count: int = max(1, int(month_promote_count))
        self.day_promote_count: int = max(1, int(day_promote_count))
        self.granularity: str = str(granularity or "auto").strip().lower()
        self._clock_fn: Callable[[], str] = clock_fn or (
            lambda: datetime.datetime.now(datetime.timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
        )
        self._group_stores: Dict[str, Any] = {}

    def groupStore(self, group_slug: str) -> Any:
        """Return cached per-group AtomicUnitStore with adaptive day promotion."""
        slug = ChatStreamer.groupSlug(group_slug)
        cached = self._group_stores.get(slug)
        if cached is not None:
            return cached
        g_root = self.stream_cas_dir / self.GROUPS_DIRNAME / slug
        store = tier1.AtomicUnitStore(
            g_root,
            mode=tier1.AtomicUnitStore.MODE_PACK_SHARD,
            day_promote_count=self.month_promote_count,
            daily_burst_count=self.day_promote_count,
            granularity=self.granularity,
        )
        self._group_stores[slug] = store
        return store

    @classmethod
    def manifestPathFor(cls, group_dir: str | Path) -> Path:
        """Return canonical messages.manifest.json.gz path inside group_dir."""
        return Path(group_dir) / cls.MANIFEST_FILENAME

    def logicalIndexPath(self) -> Path:
        """Return logical_index.json path under stream_cas_dir."""
        return self.stream_cas_dir / self.LOGICAL_INDEX_FILE

    def mutationsPath(self) -> Path:
        """Return append-only upstream_mutations.jsonl path under stream_cas_dir."""
        return self.stream_cas_dir / self.MUTATIONS_FILE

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
        """Recompute canonical 64-hex SHA-256 over the unit's raw_message dict."""
        raw_msg = unit.get("raw_message")
        if not isinstance(raw_msg, Mapping):
            return ""
        canon = json.dumps(
            dict(raw_msg),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(canon.encode("utf-8")).hexdigest()

    def _loadLogicalIndex(self) -> Dict[str, Any]:
        """Load persisted logical_index.json or initialize an empty schema."""
        idx_p = self.logicalIndexPath()
        if not idx_p.is_file():
            return {"schema_version": 1, "entries": {}, "groups": {}}
        loaded = json.loads(idx_p.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            return {"schema_version": 1, "entries": {}, "groups": {}}
        entries = loaded.get("entries")
        groups = loaded.get("groups")
        return {
            "schema_version": int(loaded.get("schema_version") or 1),
            "entries": dict(entries) if isinstance(entries, Mapping) else {},
            "groups": dict(groups) if isinstance(groups, Mapping) else {},
        }

    def _saveLogicalIndex(self, doc: Mapping[str, Any]) -> Path:
        """Persist logical_index.json atomically via AtomicFileWriter."""
        idx_p = self.logicalIndexPath()
        workspace.AtomicFileWriter.write_text_atomic(
            idx_p, json.dumps(dict(doc), indent=2, ensure_ascii=False) + "\n"
        )
        return idx_p

    def _appendMutations(self, rows: List[Dict[str, Any]]) -> None:
        """Append structured cross-Takeout edit/delete rows to JSONL ledger."""
        if not rows:
            return
        m_path = self.mutationsPath()
        m_path.parent.mkdir(parents=True, exist_ok=True)
        payload = "".join(
            json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n"
            for r in rows
        )
        with m_path.open("a", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()

    def loadMutations(self) -> List[Dict[str, Any]]:
        """Read all appended edit and deletion mutation records from disk."""
        m_path = self.mutationsPath()
        if not m_path.is_file():
            return []
        rows: List[Dict[str, Any]] = []
        for raw_line in m_path.read_text(encoding="utf-8").splitlines():
            stripped = raw_line.strip()
            if stripped:
                rows.append(json.loads(stripped))
        return rows

    def _observeMessage(
        self,
        entries: Dict[str, Dict[str, Any]],
        msg: Mapping[str, Any],
        snapshot_id: str,
        now_utc: str,
    ) -> Optional[Dict[str, Any]]:
        """Update logical entry and return mutation row on edit or DELETED."""
        lid = str(msg["logical_id"])
        sha = str(msg["content_sha256"])
        is_del = bool(msg.get("is_deleted"))
        text_prev = str(msg.get("text") or "")[:160]
        prev = entries.get(lid)
        mutation: Optional[Dict[str, Any]] = None

        if prev is None:
            if is_del:
                mutation = {
                    "detected_at": now_utc,
                    "kind": "deleted",
                    "reason": "message_state_deleted",
                    "group_slug": msg["group_slug"],
                    "snapshot_id": snapshot_id,
                    "prev_snapshot_id": "",
                    "logical_id": lid,
                    "prev_sha256": "",
                    "new_sha256": sha,
                    "prev_text": "",
                    "new_text": text_prev,
                }
        elif str(prev.get("content_sha256") or "") != sha:
            kind = "deleted" if is_del else "edited"
            mutation = {
                "detected_at": now_utc,
                "kind": kind,
                "reason": "message_state_deleted" if is_del else "content_changed",
                "group_slug": msg["group_slug"],
                "snapshot_id": snapshot_id,
                "prev_snapshot_id": str(prev.get("last_snapshot_id") or ""),
                "logical_id": lid,
                "prev_sha256": str(prev.get("content_sha256") or ""),
                "new_sha256": sha,
                "prev_text": str(prev.get("text_preview") or ""),
                "new_text": text_prev,
            }

        entries[lid] = {
            "group_slug": msg["group_slug"],
            "content_sha256": sha,
            "message_state": str(msg.get("message_state") or "ACTIVE"),
            "deleted": is_del,
            "text_preview": text_prev,
            "first_snapshot_id": (
                str(prev.get("first_snapshot_id") or snapshot_id)
                if prev is not None
                else snapshot_id
            ),
            "last_snapshot_id": snapshot_id,
        }
        return mutation

    def _detectMissingDeletions(
        self,
        entries: Dict[str, Dict[str, Any]],
        groups_map: Dict[str, List[str]],
        group_slug: str,
        seen_lids: Set[str],
        snapshot_id: str,
        now_utc: str,
    ) -> List[Dict[str, Any]]:
        """Log deletions for logical_ids previously seen in group but now absent."""
        prev_lids = set(str(x) for x in (groups_map.get(group_slug) or ()))
        rows: List[Dict[str, Any]] = []
        for old_lid in sorted(prev_lids - seen_lids):
            rec = entries.get(old_lid)
            if rec is None or rec.get("deleted"):
                continue
            rows.append(
                {
                    "detected_at": now_utc,
                    "kind": "deleted",
                    "reason": "absent_in_snapshot",
                    "group_slug": group_slug,
                    "snapshot_id": snapshot_id,
                    "prev_snapshot_id": str(rec.get("last_snapshot_id") or ""),
                    "logical_id": old_lid,
                    "prev_sha256": str(rec.get("content_sha256") or ""),
                    "new_sha256": "",
                    "prev_text": str(rec.get("text_preview") or ""),
                    "new_text": "",
                }
            )
            rec["deleted"] = True
            rec["message_state"] = "DELETED"
            rec["last_snapshot_id"] = snapshot_id
        groups_map[group_slug] = sorted(prev_lids | seen_lids)
        return rows

    def _finalizeCleanup(
        self,
        msg_p: Path,
        m_path: Path,
        group_slug: str,
        expected_count: int,
        remove_original: bool,
    ) -> Dict[str, Any]:
        """Verify 100% SHA-256 parity before unlinking raw messages.json."""
        parity = self.verifyParity(
            m_path, group_slug=group_slug, expected_count=expected_count
        )
        deleted_raw = False
        if remove_original and parity["ok"] and msg_p.is_file():
            msg_p.unlink()
            tier1.SnapshotManifestStore.markRawDeleted(m_path, True)
            deleted_raw = True
        return {"parity": parity, "deleted_raw_monolith": deleted_raw}

    def _archiveAttachments(
        self,
        g_dir: Path,
        account: str,
        snapshot_id: str,
        archive_attachments: bool,
        dry_run: bool,
    ) -> Dict[str, Any]:
        """Archive group media attachments into CAS when enabled."""
        if archive_attachments and self.cas_store is not None:
            return AttachmentArchiver.archiveGroupDir(
                g_dir,
                cas_store=self.cas_store,
                paths=self.paths,
                account=account,
                snapshot_id=snapshot_id,
                dry_run=dry_run,
            )
        return {
            "total_attachments": 0,
            "blobs_created": 0,
            "blobs_deduplicated": 0,
            "already_symlinks": 0,
            "by_filename": {},
        }

    def _ingestGroupUnits(
        self,
        msg_p: Path,
        g_info: Mapping[str, Any],
        u_store: Any,
        idx_doc: Dict[str, Any],
        by_filename: Mapping[str, Mapping[str, Any]],
        snapshot_id: str,
        now_utc: str,
        dry_run: bool,
        progress: Any,
    ) -> Dict[str, Any]:
        """Stream messages.json into u_store and collect SHAs and mutations."""
        entries = idx_doc["entries"]
        groups_map = idx_doc["groups"]
        ordered_shas: List[str] = []
        ordered_lids: List[str] = []
        seen_lids: Set[str] = set()
        mutations: List[Dict[str, Any]] = []
        novel = 0
        dedup = 0

        for raw_unit in ChatStreamer.iterFile(
            msg_p, group_info=g_info, progress=progress
        ):
            unit = AttachmentArchiver.bindMessageMeta(raw_unit, by_filename)
            sha = unit["content_sha256"]
            lid = unit["logical_id"]
            ordered_shas.append(sha)
            ordered_lids.append(lid)
            seen_lids.add(lid)
            mut = self._observeMessage(entries, unit, snapshot_id, now_utc)
            if mut is not None:
                mutations.append(mut)
            if dry_run:
                if u_store.hasUnit(sha):
                    dedup += 1
                else:
                    novel += 1
            else:
                put_res = u_store.putUnit(
                    sha, unit, utc_ts=unit["timestamp_utc"], logical_id=lid
                )
                if put_res["novel"]:
                    novel += 1
                else:
                    dedup += 1

        mutations.extend(
            self._detectMissingDeletions(
                entries,
                groups_map,
                str(g_info["group_slug"]),
                seen_lids,
                snapshot_id,
                now_utc,
            )
        )
        return {
            "ordered_shas": ordered_shas,
            "ordered_lids": ordered_lids,
            "mutations": mutations,
            "novel": novel,
            "dedup": dedup,
        }

    def _commitCompaction(
        self,
        msg_p: Path,
        m_path: Path,
        g_info: Mapping[str, Any],
        src_info: Mapping[str, Any],
        idx_doc: Mapping[str, Any],
        ing: Mapping[str, Any],
        account: str,
        snapshot_id: str,
        remove_original: bool,
    ) -> Dict[str, Any]:
        """Persist logical index, mutations, manifest, and parity-gated unlink."""
        slug = str(g_info["group_slug"])
        self._saveLogicalIndex(idx_doc)
        self._appendMutations(list(ing["mutations"]))
        payload = tier1.SnapshotManifestStore.buildPayload(
            account=account,
            snapshot_id=snapshot_id,
            source_filename=msg_p.name,
            source_format="gchat_json",
            source_size_bytes=int(src_info["size_bytes"]),
            source_sha256=str(src_info["sha256"]),
            ordered_shas=ing["ordered_shas"],
            ordered_logical_ids=ing["ordered_lids"],
            storage_mode=tier1.AtomicUnitStore.MODE_PACK_SHARD,
            novel_count=int(ing["novel"]),
            dedup_count=int(ing["dedup"]),
            mutation_count=len(ing["mutations"]),
            deleted_raw_monolith=False,
        )
        payload["group_id"] = g_info["group_id"]
        payload["group_slug"] = slug
        payload["group_info"] = dict(g_info)
        tier1.SnapshotManifestStore.writeManifest(m_path, payload)
        return self._finalizeCleanup(
            msg_p, m_path, slug, len(ing["ordered_shas"]), remove_original
        )

    def compactGroup(
        self,
        group_dir: str | Path,
        account: str = "",
        snapshot_id: str = "",
        manifest_path: Optional[str | Path] = None,
        archive_attachments: bool = True,
        remove_original: bool = True,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Compact one Google Chat group into adaptive Tier-1 shards and manifest."""
        g_dir = Path(group_dir).expanduser().resolve()
        msg_p = g_dir / ChatStreamer.MESSAGES_FILE
        if not msg_p.is_file():
            raise FileNotFoundError(f"Google Chat messages.json not found: {msg_p}")
        m_path = (
            Path(manifest_path).expanduser().resolve()
            if manifest_path is not None
            else self.manifestPathFor(g_dir)
        )
        g_info = ChatStreamer.readGroupInfo(g_dir)
        slug = g_info["group_slug"]
        att_res = self._archiveAttachments(
            g_dir, account, snapshot_id, archive_attachments, dry_run
        )
        src_info = self._hashFile(msg_p)
        u_store = self.groupStore(slug)
        idx_doc = self._loadLogicalIndex()
        ing = self._ingestGroupUnits(
            msg_p, g_info, u_store, idx_doc, att_res["by_filename"],
            snapshot_id, self._clock_fn(), dry_run, progress,
        )
        parity: Dict[str, Any] = {
            "ok": True, "verified_count": len(ing["ordered_shas"])
        }
        deleted_raw = False
        if not dry_run:
            clean = self._commitCompaction(
                msg_p, m_path, g_info, src_info, idx_doc, ing,
                account, snapshot_id, remove_original,
            )
            parity = clean["parity"]
            deleted_raw = clean["deleted_raw_monolith"]
        st = u_store.stats()
        return {
            "group_id": g_info["group_id"],
            "group_slug": slug,
            "group_dir": str(g_dir),
            "manifest_path": str(m_path),
            "dry_run": dry_run,
            "source_size_bytes": src_info["size_bytes"],
            "source_sha256": src_info["sha256"],
            "stored_count": len(ing["ordered_shas"]),
            "novel_count": ing["novel"],
            "dedup_count": ing["dedup"],
            "mutation_count": len(ing["mutations"]),
            "promoted_months": list(st.get("promoted_months") or ()),
            "attachments_total": int(att_res.get("total_attachments") or 0),
            "blobs_created": int(att_res.get("blobs_created") or 0),
            "blobs_deduplicated": int(att_res.get("blobs_deduplicated") or 0),
            "parity_ok": bool(parity["ok"]),
            "deleted_raw_monolith": deleted_raw,
        }

    def _resolveSlug(
        self, manifest: Mapping[str, Any], manifest_path: Path, group_slug: str
    ) -> str:
        """Resolve canonical group_slug from explicit arg, manifest, or parent."""
        if group_slug:
            return ChatStreamer.groupSlug(group_slug)
        if manifest.get("group_slug"):
            return ChatStreamer.groupSlug(str(manifest["group_slug"]))
        return ChatStreamer.groupSlug(manifest_path.parent.name)

    def verifyParity(
        self,
        manifest_path: str | Path,
        group_slug: str = "",
        expected_count: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Verify manifest count, unit presence, and recomputed message SHA-256."""
        m_path = Path(manifest_path).expanduser().resolve()
        manifest = tier1.SnapshotManifestStore.readManifest(m_path)
        slug = self._resolveSlug(manifest, m_path, group_slug)
        u_store = self.groupStore(slug)
        base = tier1.SnapshotManifestStore.verifyParity(
            m_path, u_store, expected_count=expected_count, recompute_digest=True
        )
        mismatches = list(base.get("digest_mismatches") or ())
        if base["ok"]:
            checked: Dict[str, bool] = {}
            for raw_sha in manifest["ordered_cell_sha256s"]:
                sha = str(raw_sha).strip().lower()
                if sha in checked:
                    continue
                unit = u_store.getUnit(sha)
                actual = self.unitSha256(unit) if unit is not None else ""
                if actual != sha:
                    mismatches.append({"expected": sha, "actual": actual})
                    checked[sha] = False
                else:
                    checked[sha] = True
        return {**base, "ok": bool(base["ok"]) and not mismatches, "digest_mismatches": mismatches}

    def iterManifest(
        self, manifest_path: str | Path, group_slug: str = ""
    ) -> Iterator[Dict[str, Any]]:
        """Stream stored per-message units in manifest order in O(1) RAM."""
        m_path = Path(manifest_path).expanduser().resolve()
        manifest = tier1.SnapshotManifestStore.readManifest(m_path)
        slug = self._resolveSlug(manifest, m_path, group_slug)
        u_store = self.groupStore(slug)
        for raw_sha in manifest["ordered_cell_sha256s"]:
            sha = str(raw_sha).strip().lower()
            unit = u_store.getUnit(sha)
            if unit is None:
                raise KeyError(
                    f"Missing Google Chat Tier-1 unit {sha} for {m_path}."
                )
            yield unit

    def _streamReconstruct(
        self,
        manifest_path: Path,
        group_slug: str,
        writer: Optional[TextIO],
    ) -> Tuple[int, int]:
        """Stream approximate messages.json text to writer in O(1) RAM."""
        msg_count = 0
        bytes_written = 0
        head = '{"messages":[\n'
        if writer is not None:
            writer.write(head)
        bytes_written += len(head.encode("utf-8"))
        for unit in self.iterManifest(manifest_path, group_slug=group_slug):
            raw_obj = unit.get("raw_message") or {}
            line = json.dumps(raw_obj, ensure_ascii=False, separators=(",", ":"))
            prefix = ",\n" if msg_count > 0 else ""
            chunk = prefix + line
            if writer is not None:
                writer.write(chunk)
            bytes_written += len(chunk.encode("utf-8"))
            msg_count += 1
        tail = "\n]}\n"
        if writer is not None:
            writer.write(tail)
        bytes_written += len(tail.encode("utf-8"))
        return msg_count, bytes_written

    def reconstructMessages(
        self,
        manifest_path: str | Path,
        output_path: Optional[str | Path] = None,
        group_slug: str = "",
        verify_only: bool = False,
    ) -> Dict[str, Any]:
        """Reconstruct approximate messages.json from Tier-1 shards in O(1) RAM."""
        m_path = Path(manifest_path).expanduser().resolve()
        manifest = tier1.SnapshotManifestStore.readManifest(m_path)
        slug = self._resolveSlug(manifest, m_path, group_slug)
        expected = int(
            manifest.get("cell_count", len(manifest["ordered_cell_sha256s"]))
        )
        if verify_only or output_path is None:
            cnt, size_b = self._streamReconstruct(m_path, slug, None)
            return {
                "manifest_path": str(m_path),
                "group_slug": slug,
                "output_path": "",
                "verify_only": True,
                "expected_count": expected,
                "message_count": cnt,
                "bytes_written": size_b,
                "ok": cnt == expected,
            }

        out_p = Path(output_path).expanduser().resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        tmp_p = (
            out_p.parent / f".gchat_tmp_{os.getpid()}_{uuid.uuid4().hex[:8]}.json"
        )
        try:
            with tmp_p.open("w", encoding="utf-8") as fh:
                cnt, size_b = self._streamReconstruct(m_path, slug, fh)
            os.replace(tmp_p, out_p)
        finally:
            if tmp_p.exists():
                tmp_p.unlink()
        return {
            "manifest_path": str(m_path),
            "group_slug": slug,
            "output_path": str(out_p),
            "verify_only": False,
            "expected_count": expected,
            "message_count": cnt,
            "bytes_written": size_b,
            "ok": cnt == expected,
        }

    def stats(self) -> Dict[str, Any]:
        """Aggregate per-group pack-shard, UTC-Day promotion, and mutation stats."""
        groups_root = self.stream_cas_dir / self.GROUPS_DIRNAME
        group_dirs = (
            sorted(p for p in groups_root.iterdir() if p.is_dir())
            if groups_root.is_dir()
            else []
        )
        pack_records = 0
        pack_shards = 0
        compressed_bytes = 0
        promoted_groups: List[str] = []
        per_group: Dict[str, Dict[str, Any]] = {}

        for g_path in group_dirs:
            st = self.groupStore(g_path.name).stats()
            pack_records += int(st["pack_records"])
            pack_shards += int(st["pack_shards"])
            compressed_bytes += int(st["pack_compressed_bytes"])
            prom = list(st.get("promoted_months") or ())
            if prom:
                promoted_groups.append(g_path.name)
            per_group[g_path.name] = {
                "pack_records": int(st["pack_records"]),
                "pack_shards": int(st["pack_shards"]),
                "pack_compressed_bytes": int(st["pack_compressed_bytes"]),
                "promoted_months": prom,
            }

        idx_doc = self._loadLogicalIndex()
        return {
            "root_dir": str(self.stream_cas_dir),
            "group_count": len(group_dirs),
            "pack_records": pack_records,
            "pack_shards": pack_shards,
            "pack_compressed_bytes": compressed_bytes,
            "promoted_groups": sorted(promoted_groups),
            "logical_count": len(idx_doc["entries"]),
            "mutation_count": len(self.loadMutations()),
            "groups": per_group,
        }
