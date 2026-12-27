"""Tier-1 UTC-Month SeekablePackShard store and verified raw monolith pruner."""

import datetime
import hashlib
import html
import json
from pathlib import Path
import re
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Sequence, Set, Tuple

from .BookmarksHtmlParser import BookmarksHtmlParser
from .ChromeHistoryStreamer import ChromeHistoryStreamer
from .ChromeMetaParser import ChromeMetaParser
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import takeout  # ProgressReporter
from mxy.qs.takeout import tier1  # SeekablePackShard, SnapshotManifestStore


class Tier1Store:
    """Compacts Takeout/Chrome monoliths into UTC-Month shards with verification."""

    MANIFEST_FILENAME = "chrome.manifest.json.gz"
    DEFAULT_GRANULARITY = "month"
    BATCH_FLUSH_SIZE = 256
    HASH_CHUNK_BYTES = 1024 * 1024
    SOURCE_ORDER: Tuple[str, ...] = (
        "history",
        "bookmarks",
        "extensions",
        "sync_settings",
    )

    _SNAP_DT_RE = re.compile(r"(\d{4})(\d{2})(\d{2})(?:[-_T]?(\d{2})(\d{2})(\d{2}))?")

    def __init__(
        self,
        stream_cas_dir: str | Path,
        *,
        granularity: str = DEFAULT_GRANULARITY,
        max_shard_bytes: int = tier1.SeekablePackShard.DEFAULT_MAX_SHARD_BYTES,
        clock_fn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind stream_cas root, UTC-Month SeekablePackShard, and UTC clock."""
        self.stream_cas_dir: Path = Path(stream_cas_dir).expanduser().resolve()
        self.granularity: str = str(granularity or self.DEFAULT_GRANULARITY)
        self.shard: Any = tier1.SeekablePackShard(
            self.stream_cas_dir,
            max_shard_bytes=max_shard_bytes,
            granularity=self.granularity,
        )
        self._clock_fn: Callable[[], str] = clock_fn or self._defaultClock

    @staticmethod
    def _defaultClock() -> str:
        """Return current UTC ISO-8601 timestamp string."""
        return datetime.datetime.now(tz=datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    @classmethod
    def manifestPathFor(cls, chrome_dir: str | Path) -> Path:
        """Return canonical chrome.manifest.json.gz path inside chrome_dir."""
        return Path(chrome_dir) / cls.MANIFEST_FILENAME

    @classmethod
    def discoverSources(cls, chrome_dir: str | Path) -> Dict[str, Optional[Path]]:
        """Discover Takeout/Chrome history, bookmarks, extensions, and settings."""
        root = Path(chrome_dir)
        meta = ChromeMetaParser.findMetaFiles(root)
        return {
            "history": ChromeHistoryStreamer.findHistoryFile(root),
            "bookmarks": BookmarksHtmlParser.findBookmarksFile(root),
            "extensions": meta["extensions"],
            "sync_settings": meta["sync_settings"],
        }

    @classmethod
    def _hashFile(cls, path: Path) -> Tuple[int, str]:
        """Compute (size_bytes, sha256_hex) of path in O(1) RAM."""
        digest = hashlib.sha256()
        total = 0
        with path.open("rb") as fh:
            while True:
                chunk = fh.read(cls.HASH_CHUNK_BYTES)
                if not chunk:
                    break
                total += len(chunk)
                digest.update(chunk)
        return total, digest.hexdigest()

    def _fallbackUtcTs(self, snapshot_id: str) -> str:
        """Derive fallback UTC timestamp from snapshot_id or clock_fn."""
        match = self._SNAP_DT_RE.search(str(snapshot_id or ""))
        if match:
            yyyy, mm, dd = match.group(1), match.group(2), match.group(3)
            hh = match.group(4) or "00"
            mi = match.group(5) or "00"
            ss = match.group(6) or "00"
            return f"{yyyy}-{mm}-{dd}T{hh}:{mi}:{ss}Z"
        return self._clock_fn()

    @staticmethod
    def _iterSourceRecords(
        kind: str, path: Path, account: str
    ) -> Iterator[Dict[str, Any]]:
        """Stream normalized, scrubbed records for one Chrome Takeout file."""
        if kind == "history":
            yield from ChromeHistoryStreamer.iterFile(path, account=account)
        elif kind == "bookmarks":
            yield from BookmarksHtmlParser.iterFile(path, account=account)
        elif kind == "extensions":
            yield from ChromeMetaParser.parseExtensions(path, account=account)
        elif kind == "sync_settings":
            yield from ChromeMetaParser.parseSyncSettings(path, account=account)

    @classmethod
    def _recomputeDigest(cls, rec: Mapping[str, Any]) -> str:
        """Recompute canonical content_sha256 for one stored Chrome record."""
        kind = str(rec.get("record_kind") or "")
        if kind == ChromeHistoryStreamer.RECORD_KIND:
            return ChromeHistoryStreamer._buildDigest(
                int(rec.get("utc_ms") or 0),
                str(rec.get("url") or ""),
                str(rec.get("title") or ""),
                str(rec.get("transition") or "link"),
                str(rec.get("client_id") or ""),
            )
        if kind == BookmarksHtmlParser.RECORD_KIND:
            return BookmarksHtmlParser._buildDigest(
                str(rec.get("url") or ""),
                str(rec.get("title") or ""),
                list(rec.get("folder_path") or ()),
                int(rec.get("utc_ms") or 0),
            )
        if kind == ChromeMetaParser.KIND_EXTENSION:
            return ChromeMetaParser._digestPayload(
                {
                    "disable_reasons": list(rec.get("disable_reasons") or ()),
                    "enabled": bool(rec.get("enabled", True)),
                    "id": str(rec.get("extension_id") or ""),
                    "incognito_enabled": bool(rec.get("incognito_enabled", False)),
                    "name": str(rec.get("name") or ""),
                    "update_url": str(rec.get("update_url") or ""),
                    "version": str(rec.get("version") or ""),
                }
            )
        if kind == ChromeMetaParser.KIND_SETTING:
            return ChromeMetaParser._digestPayload(
                {
                    "key": str(rec.get("setting_key") or ""),
                    "section": str(rec.get("section") or ""),
                    "value": rec.get("value"),
                }
            )
        return str(rec.get("content_sha256") or "").strip().lower()

    def _streamSource(
        self,
        kind: str,
        path: Path,
        account: str,
        fallback_ts: str,
        dry_run: bool,
        seen_pass: Set[str],
        rep: Any,
    ) -> Dict[str, Any]:
        """Stream one raw monolith into SeekablePackShard in bounded batches."""
        size_b, file_sha = self._hashFile(path)
        ordered_shas: List[str] = []
        ordered_lids: List[str] = []
        pending: List[Dict[str, Any]] = []
        novel = dedup = redacted = 0
        for rec in self._iterSourceRecords(kind, path, account):
            sha = str(rec.get("content_sha256") or "").strip().lower()
            lid = str(rec.get("event_id") or "")
            utc_ts = str(rec.get("timestamp_utc") or "").strip() or fallback_ts
            ordered_shas.append(sha)
            ordered_lids.append(lid)
            redacted += int(rec.get("redacted_count") or 0)
            is_known = sha in seen_pass or self.shard.hasSha(sha)
            seen_pass.add(sha)
            if is_known:
                dedup += 1
            else:
                novel += 1
                if not dry_run:
                    pending.append(
                        {
                            "content_sha256": sha,
                            "record": rec,
                            "utc_ts": utc_ts,
                            "logical_id": lid,
                        }
                    )
                    if len(pending) >= self.BATCH_FLUSH_SIZE:
                        self.shard.putBatch(pending)
                        pending.clear()
            if rep is not None:
                rep.recordEntry(1, is_novel=not is_known, stage=path.name)
        if not dry_run and pending:
            self.shard.putBatch(pending)
        return {
            "kind": kind,
            "filename": path.name,
            "size_bytes": size_b,
            "sha256": file_sha,
            "record_count": len(ordered_shas),
            "novel_count": novel,
            "dedup_count": dedup,
            "redacted_count": redacted,
            "ordered_shas": ordered_shas,
            "ordered_lids": ordered_lids,
        }

    def verifyManifest(
        self,
        manifest_path: str | Path,
        expected_count: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Read back every ordered SHA from pack shards and verify digests."""
        m_path = Path(manifest_path)
        manifest = tier1.SnapshotManifestStore.readManifest(m_path)
        ordered = [
            str(h).strip().lower() for h in manifest["ordered_cell_sha256s"]
        ]
        manifest_count = int(manifest.get("cell_count", len(ordered)))
        target = (
            int(expected_count)
            if expected_count is not None
            else manifest_count
        )
        missing: List[str] = []
        mismatches: List[Dict[str, str]] = []
        checked: Dict[str, bool] = {}
        verified = 0
        for sha in ordered:
            cached = checked.get(sha)
            if cached is True:
                verified += 1
                continue
            if cached is False:
                continue
            rec = self.shard.readBySha(sha)
            if rec is None:
                missing.append(sha)
                checked[sha] = False
                continue
            actual = self._recomputeDigest(rec)
            stored = str(rec.get("content_sha256") or "").strip().lower()
            if actual != sha or stored != sha:
                mismatches.append({"expected": sha, "actual": actual or stored})
                checked[sha] = False
                continue
            checked[sha] = True
            verified += 1
        count_ok = (
            verified == len(ordered)
            and len(ordered) == target
            and len(ordered) == manifest_count
        )
        return {
            "ok": count_ok and not missing and not mismatches,
            "manifest_path": str(m_path),
            "verified_count": verified,
            "expected_count": target,
            "missing_shas": missing,
            "digest_mismatches": mismatches,
        }

    def _pruneVerified(
        self,
        m_path: Path,
        active_files: Sequence[Path],
        expected_count: int,
        prune_raw: bool,
    ) -> Tuple[Dict[str, Any], List[str], int]:
        """Verify 100% shard read-back parity and prune raw monoliths if set."""
        parity = self.verifyManifest(m_path, expected_count=expected_count)
        if not parity["ok"]:
            raise RuntimeError(
                f"Tier-1 parity failed for {m_path.name}: "
                f"missing={len(parity['missing_shas'])}, "
                f"mismatch={len(parity['digest_mismatches'])}"
            )
        pruned: List[str] = []
        reclaimed = 0
        if prune_raw:
            for src in active_files:
                if src.is_file():
                    reclaimed += src.stat().st_size
                    src.unlink()
                    pruned.append(src.name)
            payload = tier1.SnapshotManifestStore.readManifest(m_path)
            payload["deleted_raw_monolith"] = bool(pruned)
            payload["pruned_files"] = list(pruned)
            tier1.SnapshotManifestStore.writeManifest(m_path, payload)
        return parity, pruned, reclaimed

    def compactDir(
        self, chrome_dir: str | Path, *, account: str = "", snapshot_id: str = "",
        prune_raw: bool = False, dry_run: bool = False, progress: Any = None
    ) -> Dict[str, Any]:
        """Stream Takeout/Chrome monoliths to Tier-1 shards and prune if verified."""
        root = Path(chrome_dir)
        if not root.is_dir():
            raise FileNotFoundError(f"Takeout Chrome directory not found: {root}")
        m_path = self.manifestPathFor(root)
        sources = self.discoverSources(root)
        active = [(k, sources[k]) for k in self.SOURCE_ORDER if sources[k] is not None]
        if not active and m_path.is_file():
            parity = self.verifyManifest(m_path)
            return {
                "status": "already_compacted", "manifest_path": str(m_path),
                "parity_ok": parity["ok"], "total_records": parity["verified_count"],
                "novel_records": 0, "dedup_records": 0, "reclaimable_bytes": 0,
                "reclaimed_bytes": 0, "pruned_files": [], "deleted_raw_monolith": True
            }
        rep = takeout.ProgressReporter.coerce(progress)
        fallback_ts = self._fallbackUtcTs(snapshot_id)
        seen_pass: Set[str] = set()
        all_shas: List[str] = []
        all_lids: List[str] = []
        file_meta: Dict[str, Dict[str, Any]] = {}
        novel = dedup = redacted = total_bytes = 0
        for kind, src_path in active:
            assert src_path is not None
            info = self._streamSource(
                kind, src_path, account, fallback_ts, dry_run, seen_pass, rep
            )
            all_shas.extend(info["ordered_shas"])
            all_lids.extend(info["ordered_lids"])
            novel += info["novel_count"]
            dedup += info["dedup_count"]
            redacted += info["redacted_count"]
            total_bytes += info["size_bytes"]
            file_meta[kind] = {
                "filename": info["filename"],
                "size_bytes": info["size_bytes"],
                "sha256": info["sha256"],
                "record_count": info["record_count"],
                "ordered_shas": info["ordered_shas"],
            }
        if rep is not None:
            rep.finish(stage="chrome_takeout")
        if dry_run:
            return {
                "status": "dry_run",
                "manifest_path": str(m_path),
                "parity_ok": True,
                "total_records": len(all_shas),
                "novel_records": novel,
                "dedup_records": dedup,
                "redacted_count": redacted,
                "reclaimable_bytes": total_bytes,
                "reclaimed_bytes": 0,
                "pruned_files": [],
                "deleted_raw_monolith": False,
                "files": {
                    k: {"filename": v["filename"], "record_count": v["record_count"]}
                    for k, v in file_meta.items()
                },
            }
        src_digest = hashlib.sha256(
            "|".join(
                f"{k}:{file_meta[k]['sha256']}" for k in sorted(file_meta.keys())
            ).encode("utf-8")
        ).hexdigest()
        payload = tier1.SnapshotManifestStore.buildPayload(
            account=account,
            snapshot_id=snapshot_id,
            source_filename="Chrome",
            source_format="chrome_takeout",
            source_size_bytes=total_bytes,
            source_sha256=src_digest,
            ordered_shas=all_shas,
            ordered_logical_ids=all_lids,
            novel_count=novel,
            dedup_count=dedup,
            deleted_raw_monolith=False,
        )
        payload["files"] = file_meta
        payload["pruned_files"] = []
        tier1.SnapshotManifestStore.writeManifest(m_path, payload)
        src_paths = [p for _k, p in active if p is not None]
        parity, pruned, reclaimed = self._pruneVerified(
            m_path, src_paths, len(all_shas), prune_raw
        )
        return {
            "status": "compacted",
            "manifest_path": str(m_path),
            "parity_ok": parity["ok"],
            "total_records": len(all_shas),
            "novel_records": novel,
            "dedup_records": dedup,
            "redacted_count": redacted,
            "reclaimable_bytes": 0 if pruned else total_bytes,
            "reclaimed_bytes": reclaimed,
            "pruned_files": pruned,
            "deleted_raw_monolith": bool(pruned),
            "files": {
                k: {"filename": v["filename"], "record_count": v["record_count"]}
                for k, v in file_meta.items()
            },
        }

    def iterManifest(
        self,
        manifest_path: str | Path,
        *,
        record_kind: Optional[str] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield stored Tier-1 Chrome records in snapshot manifest order."""
        manifest = tier1.SnapshotManifestStore.readManifest(manifest_path)
        want_kind = str(record_kind or "").strip()
        for raw_sha in manifest["ordered_cell_sha256s"]:
            sha = str(raw_sha).strip().lower()
            rec = self.shard.readBySha(sha)
            if rec is None:
                raise KeyError(
                    f"Missing content_sha256 {sha} in {manifest_path}."
                )
            if want_kind and str(rec.get("record_kind") or "") != want_kind:
                continue
            yield rec

    def iterRecords(
        self,
        *,
        record_kind: Optional[str] = None,
        wanted_shas: Optional[Set[str]] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield stored Tier-1 records from pack shards with optional filters."""
        want_kind = str(record_kind or "").strip()
        for rec in self.shard.iterRecords(wanted_shas=wanted_shas):
            if want_kind and str(rec.get("record_kind") or "") != want_kind:
                continue
            yield rec

    def readBySha(self, content_sha256: str) -> Optional[Dict[str, Any]]:
        """Return one stored Chrome Takeout record in O(1) seek time."""
        return self.shard.readBySha(content_sha256)

    def stats(self) -> Dict[str, Any]:
        """Return SeekablePackShard record, shard, and compressed byte stats."""
        st = self.shard.stats()
        return {
            "stream_cas_dir": str(self.stream_cas_dir),
            "granularity": st["granularity"],
            "record_count": st["record_count"],
            "shard_count": st["shard_count"],
            "shards": st["shards"],
            "compressed_bytes": st["compressed_bytes"],
        }

    @staticmethod
    def _writeRebuiltFiles(
        out_dir: Path,
        manifest: Mapping[str, Any],
        records_fn: Callable[[], Iterator[Dict[str, Any]]],
    ) -> Dict[str, int]:
        """Write reconstructed History, Bookmarks, Extensions, and SyncSettings."""
        out_dir.mkdir(parents=True, exist_ok=True)
        files_meta = manifest.get("files") or {}
        counts = {"history": 0, "bookmarks": 0, "extensions": 0, "sync_settings": 0}
        exts: List[Dict[str, Any]] = []
        prefs: Dict[str, List[Dict[str, Any]]] = {}
        hist_path = out_dir / "History.json"
        bmk_path = out_dir / "Bookmarks.html"
        has_hist = "history" in files_meta
        has_bmk = "bookmarks" in files_meta
        h_fh = hist_path.open("w", encoding="utf-8") if has_hist else None
        b_fh = bmk_path.open("w", encoding="utf-8") if has_bmk else None
        try:
            if h_fh is not None:
                h_fh.write('{"Browser History": [\n')
            if b_fh is not None:
                b_fh.write("<!DOCTYPE NETSCAPE-Bookmark-file-1>\n<DL>\n")
            for rec in records_fn():
                rk = str(rec.get("record_kind") or "")
                if rk == ChromeHistoryStreamer.RECORD_KIND and h_fh is not None:
                    prefix = ",\n" if counts["history"] > 0 else ""
                    item = {
                        "url": rec.get("url", ""),
                        "title": rec.get("title", ""),
                        "page_transition": str(rec.get("transition") or "link").upper(),
                        "client_id": rec.get("client_id", ""),
                        "time_usec": int(rec.get("time_usec") or 0),
                    }
                    h_fh.write(prefix + json.dumps(item, ensure_ascii=False))
                    counts["history"] += 1
                elif rk == BookmarksHtmlParser.RECORD_KIND and b_fh is not None:
                    href = html.escape(str(rec.get("url") or ""), quote=True)
                    title = html.escape(str(rec.get("title") or ""))
                    add_sec = int(rec.get("utc_ms") or 0) // 1000
                    b_fh.write(
                        f'<DT><A HREF="{href}" ADD_DATE="{add_sec}">{title}</A>\n'
                    )
                    counts["bookmarks"] += 1
                elif rk == ChromeMetaParser.KIND_EXTENSION:
                    exts.append(
                        {
                            "id": rec.get("extension_id", ""),
                            "name": rec.get("name", ""),
                            "version": rec.get("version", ""),
                            "enabled": bool(rec.get("enabled", True)),
                            "incognito_enabled": bool(
                                rec.get("incognito_enabled", False)
                            ),
                            "update_url": rec.get("update_url", ""),
                        }
                    )
                    counts["extensions"] += 1
                elif rk == ChromeMetaParser.KIND_SETTING:
                    sec = str(rec.get("section") or "general")
                    prefs.setdefault(sec, []).append(
                        {
                            "name": rec.get("setting_key", ""),
                            "value": rec.get("value"),
                        }
                    )
                    counts["sync_settings"] += 1
            if h_fh is not None:
                h_fh.write("\n]}\n")
            if b_fh is not None:
                b_fh.write("</DL>\n")
        finally:
            if h_fh is not None:
                h_fh.close()
            if b_fh is not None:
                b_fh.close()
        if "extensions" in files_meta:
            workspace.AtomicFileWriter.write_text_atomic(
                out_dir / "Extensions.json",
                json.dumps({"Extensions": exts}, indent=2, ensure_ascii=False)
                + "\n",
            )
        if "sync_settings" in files_meta:
            workspace.AtomicFileWriter.write_text_atomic(
                out_dir / "SyncSettings.json",
                json.dumps(prefs, indent=2, ensure_ascii=False) + "\n",
            )
        return counts

    def reconstructDir(
        self,
        manifest_path: str | Path,
        *,
        output_dir: Optional[str | Path] = None,
        verify_only: bool = False,
    ) -> Dict[str, Any]:
        """Verify manifest parity and optionally rebuild Chrome Takeout files."""
        m_path = Path(manifest_path)
        manifest = tier1.SnapshotManifestStore.readManifest(m_path)
        parity = self.verifyManifest(m_path)
        if not parity["ok"]:
            return {
                "ok": False,
                "verify_only": bool(verify_only),
                "manifest_path": str(m_path),
                "parity": parity,
                "counts": {},
            }
        if verify_only or output_dir is None:
            counts = {"history": 0, "bookmarks": 0, "extensions": 0, "sync_settings": 0}
            for rec in self.iterManifest(m_path):
                rk = str(rec.get("record_kind") or "")
                if rk == ChromeHistoryStreamer.RECORD_KIND:
                    counts["history"] += 1
                elif rk == BookmarksHtmlParser.RECORD_KIND:
                    counts["bookmarks"] += 1
                elif rk == ChromeMetaParser.KIND_EXTENSION:
                    counts["extensions"] += 1
                elif rk == ChromeMetaParser.KIND_SETTING:
                    counts["sync_settings"] += 1
            return {
                "ok": True,
                "verify_only": True,
                "manifest_path": str(m_path),
                "total_records": parity["verified_count"],
                "counts": counts,
            }
        out_p = Path(output_dir).expanduser().resolve()
        counts = self._writeRebuiltFiles(
            out_p, manifest, lambda: self.iterManifest(m_path)
        )
        return {
            "ok": True,
            "verify_only": False,
            "manifest_path": str(m_path),
            "output_dir": str(out_p),
            "total_records": parity["verified_count"],
            "counts": counts,
        }
