"""Tier-1 UTC-Month pack-shard store, parity gate, and mboxrd reconstructor."""

import base64
import hashlib
import os
from pathlib import Path
from typing import Any, BinaryIO, Dict, Iterable, Iterator, List, Mapping, Optional
import uuid

from .MboxStreamer import MboxStreamer
from .MimeExtractor import MimeExtractor
from .QuoteStripper import QuoteStripper
from mxy.qs.takeout import tier1  # AtomicUnitStore, SnapshotManifestStore


class Tier1Store:
    """Compacts Gmail .mbox monoliths into Tier-1 pack shards and manifests."""

    HASH_CHUNK_BYTES = 1024 * 1024
    DEFAULT_GRANULARITY = "month"

    def __init__(
        self,
        stream_cas_dir: str | Path,
        cas_store: Optional[Any] = None,
        min_att_bytes: int = MimeExtractor.DEFAULT_MIN_BYTES,
        granularity: str = DEFAULT_GRANULARITY,
    ) -> None:
        """Bind Tier-1 stream_cas root, optional CasArchiveStore, and caps."""
        self.stream_cas_dir: Path = Path(stream_cas_dir).expanduser().resolve()
        self.cas_store: Optional[Any] = cas_store
        self.min_att_bytes: int = max(0, int(min_att_bytes))
        self.unit_store: tier1.AtomicUnitStore = tier1.AtomicUnitStore(
            self.stream_cas_dir,
            mode=tier1.AtomicUnitStore.MODE_PACK_SHARD,
            granularity=granularity,
        )

    @classmethod
    def manifestPathFor(cls, mbox_path: str | Path) -> Path:
        """Return canonical {stem}.manifest.json.gz path beside mbox_path."""
        src = Path(mbox_path)
        return src.parent / f"{src.stem}.manifest.json.gz"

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
        """Recompute 64-hex SHA-256 over the unit's CAS-stripped RFC 822 bytes."""
        b64_val = str(unit.get("stripped_rfc822_b64") or "")
        if not b64_val:
            return ""
        raw = base64.b64decode(b64_val.encode("ascii"))
        return hashlib.sha256(raw).hexdigest()

    @classmethod
    def buildUnit(
        cls,
        msg: Mapping[str, Any],
        ext_res: Mapping[str, Any],
        disc_res: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """Assemble an immutable Tier-1 per-email JSON unit dictionary."""
        stripped_bytes = bytes(ext_res["stripped_bytes"])
        unit_sha = hashlib.sha256(stripped_bytes).hexdigest()
        b64_bytes = base64.b64encode(stripped_bytes).decode("ascii")
        return {
            "schema_version": 1,
            "content_sha256": unit_sha,
            "cell_sha256": unit_sha,
            "raw_sha256": str(msg.get("content_sha256") or ""),
            "from_line": str(msg.get("from_line") or ""),
            "message_id": str(msg.get("message_id") or ""),
            "in_reply_to": str(msg.get("in_reply_to") or ""),
            "references": list(msg.get("references") or ()),
            "gm_thrid": str(msg.get("gm_thrid") or ""),
            "gm_labels": list(msg.get("gm_labels") or ()),
            "subject": str(msg.get("subject") or ""),
            "from_header": str(msg.get("from_header") or ""),
            "to_header": str(msg.get("to_header") or ""),
            "cc_header": str(msg.get("cc_header") or ""),
            "date_raw": str(msg.get("date_raw") or ""),
            "timestamp_epoch_ms": int(msg.get("timestamp_epoch_ms") or 0),
            "timestamp_utc": str(msg.get("timestamp_utc") or ""),
            "date_ymd": str(msg.get("date_ymd") or ""),
            "headers": dict(msg.get("headers") or {}),
            "text_body": str(ext_res.get("text_body") or ""),
            "body_source": str(ext_res.get("body_source") or ""),
            "stripped_body": str(disc_res.get("stripped_body") or ""),
            "fresh_body": str(disc_res.get("fresh_body") or ""),
            "footer_stripped_bytes": int(
                disc_res.get("footer_stripped_bytes") or 0
            ),
            "had_footer": bool(disc_res.get("had_footer")),
            "has_inline_quotes": bool(disc_res.get("has_inline_quotes")),
            "inline_pairs": list(disc_res.get("inline_pairs") or ()),
            "attachments": list(ext_res.get("attachments") or ()),
            "extracted_count": int(ext_res.get("extracted_count") or 0),
            "extracted_bytes": int(ext_res.get("extracted_bytes") or 0),
            "stripped_rfc822_b64": b64_bytes,
        }

    def _processMessage(
        self,
        msg: Mapping[str, Any],
        account: str,
        snapshot_id: str,
        dry_run: bool,
    ) -> Dict[str, Any]:
        """Extract MIME attachments, strip terminal footer, and build unit."""
        ext = MimeExtractor.extractMessage(
            bytes(msg["raw_bytes"]),
            cas_store=self.cas_store,
            min_bytes=self.min_att_bytes,
            account=account,
            snapshot_id=snapshot_id,
            message_id=str(msg.get("message_id") or ""),
            dry_run=dry_run,
        )
        disc = QuoteStripper.splitDiscourse(ext["text_body"])
        return self.buildUnit(msg, ext, disc)

    def _finalizeCleanup(
        self,
        src: Path,
        m_path: Path,
        expected_count: int,
        remove_original: bool,
    ) -> Dict[str, Any]:
        """Verify 100% Tier-1 parity before unlinking raw .mbox monolith."""
        parity = self.verifyParity(m_path, expected_count=expected_count)
        deleted_raw = False
        if remove_original and parity["ok"] and src.is_file():
            src.unlink()
            tier1.SnapshotManifestStore.markRawDeleted(m_path, True)
            deleted_raw = True
        return {"parity": parity, "deleted_raw_monolith": deleted_raw}

    def compactMbox(
        self,
        mbox_path: str | Path,
        account: str = "",
        snapshot_id: str = "",
        manifest_path: Optional[str | Path] = None,
        ignored_labels: Optional[Iterable[str]] = None,
        remove_original: bool = True,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Stream .mbox into UTC-Month pack shards, manifest, and unlink raw."""
        src = Path(mbox_path).expanduser().resolve()
        if not src.is_file():
            raise FileNotFoundError(f"Gmail mbox file not found: {src}")
        m_path = (
            Path(manifest_path).expanduser().resolve()
            if manifest_path is not None
            else self.manifestPathFor(src)
        )
        src_info = self._hashFile(src)
        stream_stats: Dict[str, int] = {}
        ordered_shas: List[str] = []
        ordered_lids: List[str] = []
        counters = {
            "novel": 0,
            "dedup": 0,
            "att_extracted": 0,
            "att_bytes": 0,
            "footer_bytes": 0,
        }

        for msg in MboxStreamer.iterFile(
            src,
            ignored_labels=ignored_labels,
            progress=progress,
            stats_out=stream_stats,
        ):
            unit = self._processMessage(msg, account, snapshot_id, dry_run)
            sha = unit["content_sha256"]
            lid = unit["message_id"] or sha
            ordered_shas.append(sha)
            ordered_lids.append(lid)
            counters["att_extracted"] += unit["extracted_count"]
            counters["att_bytes"] += unit["extracted_bytes"]
            counters["footer_bytes"] += unit["footer_stripped_bytes"]
            if dry_run:
                if self.unit_store.hasUnit(sha):
                    counters["dedup"] += 1
                else:
                    counters["novel"] += 1
            else:
                put_res = self.unit_store.putUnit(
                    sha, unit, utc_ts=unit["timestamp_utc"], logical_id=lid
                )
                if put_res["novel"]:
                    counters["novel"] += 1
                else:
                    counters["dedup"] += 1

        parity: Dict[str, Any] = {"ok": True, "verified_count": len(ordered_shas)}
        deleted_raw = False
        if not dry_run:
            payload = tier1.SnapshotManifestStore.buildPayload(
                account=account,
                snapshot_id=snapshot_id,
                source_filename=src.name,
                source_format="mboxrd",
                source_size_bytes=src_info["size_bytes"],
                source_sha256=src_info["sha256"],
                ordered_shas=ordered_shas,
                ordered_logical_ids=ordered_lids,
                storage_mode=tier1.AtomicUnitStore.MODE_PACK_SHARD,
                novel_count=counters["novel"],
                dedup_count=counters["dedup"],
                deleted_raw_monolith=False,
            )
            tier1.SnapshotManifestStore.writeManifest(m_path, payload)
            clean = self._finalizeCleanup(
                src, m_path, len(ordered_shas), remove_original
            )
            parity = clean["parity"]
            deleted_raw = clean["deleted_raw_monolith"]

        return {
            "mbox_path": str(src),
            "manifest_path": str(m_path),
            "dry_run": dry_run,
            "source_size_bytes": src_info["size_bytes"],
            "source_sha256": src_info["sha256"],
            "scanned_count": stream_stats.get("scanned", 0),
            "skipped_labels_count": stream_stats.get("skipped_labels", 0),
            "stored_count": len(ordered_shas),
            "novel_count": counters["novel"],
            "dedup_count": counters["dedup"],
            "attachments_extracted": counters["att_extracted"],
            "attachments_extracted_bytes": counters["att_bytes"],
            "footer_stripped_bytes": counters["footer_bytes"],
            "parity_ok": bool(parity["ok"]),
            "deleted_raw_monolith": deleted_raw,
        }

    def verifyParity(
        self,
        manifest_path: str | Path,
        expected_count: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Verify manifest count, unit presence, and recomputed RFC 822 SHA-256."""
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
        ok = bool(base["ok"]) and not mismatches
        return {
            **base,
            "ok": ok,
            "digest_mismatches": mismatches,
        }

    def iterManifest(
        self, manifest_path: str | Path
    ) -> Iterator[Dict[str, Any]]:
        """Stream immutable per-email unit dicts in manifest order in O(1) RAM."""
        manifest = tier1.SnapshotManifestStore.readManifest(manifest_path)
        for raw_sha in manifest["ordered_cell_sha256s"]:
            sha = str(raw_sha).strip().lower()
            unit = self.unit_store.getUnit(sha)
            if unit is None:
                raise KeyError(
                    f"Missing Gmail Tier-1 unit {sha} for {manifest_path}."
                )
            yield unit

    def _streamReconstruct(
        self,
        manifest_path: Path,
        writer: Optional[BinaryIO],
        rehydrate_cas: bool,
        strict_cas: bool,
    ) -> Dict[str, Any]:
        """Stream mboxrd records from manifest into writer and collect stats."""
        msg_count = 0
        bytes_written = 0
        cas_restored = 0
        cas_missing = 0
        for unit in self.iterManifest(manifest_path):
            raw_rfc822 = base64.b64decode(
                str(unit["stripped_rfc822_b64"]).encode("ascii")
            )
            if rehydrate_cas:
                res = MimeExtractor.restoreMessage(
                    raw_rfc822, cas_store=self.cas_store, strict=strict_cas
                )
                raw_rfc822 = res["restored_bytes"]
                cas_restored += int(res["restored_count"])
                cas_missing += int(res["missing_count"])
            rec_bytes = MboxStreamer.formatRecord(
                raw_rfc822, from_line=str(unit.get("from_line") or "")
            )
            if writer is not None:
                writer.write(rec_bytes)
            bytes_written += len(rec_bytes)
            msg_count += 1
        return {
            "message_count": msg_count,
            "bytes_written": bytes_written,
            "cas_restored_count": cas_restored,
            "cas_missing_count": cas_missing,
        }

    def reconstructMbox(
        self,
        manifest_path: str | Path,
        output_path: Optional[str | Path] = None,
        rehydrate_cas: bool = False,
        strict_cas: bool = False,
        verify_only: bool = False,
    ) -> Dict[str, Any]:
        """Stream approximate RFC 4155 mboxrd reconstruction from Tier-1 shards."""
        m_path = Path(manifest_path).expanduser().resolve()
        manifest = tier1.SnapshotManifestStore.readManifest(m_path)
        expected = int(
            manifest.get("cell_count", len(manifest["ordered_cell_sha256s"]))
        )
        if verify_only or output_path is None:
            res = self._streamReconstruct(
                m_path, None, rehydrate_cas=rehydrate_cas, strict_cas=strict_cas
            )
            return {
                "manifest_path": str(m_path),
                "output_path": "",
                "verify_only": True,
                "expected_count": expected,
                "ok": res["message_count"] == expected,
                **res,
            }

        out_p = Path(output_path).expanduser().resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        tmp_p = (
            out_p.parent
            / f".mbox_tmp_{os.getpid()}_{uuid.uuid4().hex[:8]}.mbox"
        )
        try:
            with tmp_p.open("wb") as fh:
                res = self._streamReconstruct(
                    m_path,
                    fh,
                    rehydrate_cas=rehydrate_cas,
                    strict_cas=strict_cas,
                )
            os.replace(tmp_p, out_p)
        finally:
            if tmp_p.exists():
                tmp_p.unlink()
        return {
            "manifest_path": str(m_path),
            "output_path": str(out_p),
            "verify_only": False,
            "expected_count": expected,
            "ok": res["message_count"] == expected,
            **res,
        }

    def stats(self) -> Dict[str, Any]:
        """Return underlying Tier-1 AtomicUnitStore pack-shard telemetry."""
        return self.unit_store.stats()
