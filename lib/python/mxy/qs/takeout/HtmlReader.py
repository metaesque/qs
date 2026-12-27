"""O(1)-RAM streaming MyActivity.html parser and cell-CAS manifest compactor."""

import gzip
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple
import uuid

from .ActivityCell import ActivityCell
from .JsonReader import JsonReader
from .ProgressReporter import ProgressReporter
from mxy import qs  # Paths
from mxy.qs.takeout import tier1  # AtomicUnitStore, MutationDetector, SnapshotManifestStore

_LT = "\x3c"
_GT = "\x3e"


class HtmlReader:
    """Streams 100MB+ MyActivity.html files and compacts cells to .jsonl.gz."""

    OUTER_CELL_MARKER = (
        _LT
        + 'div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp"'
        + _GT
    )
    HTML_FILENAME = "MyActivity.html"
    JSON_FILENAME = JsonReader.JSON_FILENAME
    MANIFEST_FILENAME = "MyActivity.manifest.json.gz"
    CELL_STORE_FILENAME = "cells.jsonl.gz"
    DEFAULT_CHUNK_CHARS = 262144

    @classmethod
    def iterHtmlText(cls, html_text: str) -> Iterator[Any]:
        """Yield ActivityCell records from an in-memory MyActivity HTML string."""
        parts = str(html_text or "").split(cls.OUTER_CELL_MARKER)
        for idx, frag in enumerate(parts[1 : ]):
            yield ActivityCell.fromHtmlFragment(frag, cell_index=idx)

    @classmethod
    def iterHtmlFile(
        cls,
        html_path: str | Path,
        chunk_chars: int = DEFAULT_CHUNK_CHARS,
        progress: Any = None,
    ) -> Iterator[Any]:
        """Stream MyActivity.html in O(1) RAM with optional progress updates."""
        path = Path(html_path)
        if not path.is_file():
            raise FileNotFoundError(f"MyActivity.html not found: {path}")

        rep = ProgressReporter.coerce(progress)
        stage_lbl = path.name
        if rep is not None and rep.scanned_entries > 0:
            rep.reset(stage=stage_lbl)

        marker = cls.OUTER_CELL_MARKER
        step = max(4096, int(chunk_chars))
        buf = ""
        started = False
        cell_idx = 0

        with path.open("r", encoding="utf-8", errors="replace") as fh:
            while True:
                chunk = fh.read(step)
                if not chunk:
                    break
                buf += chunk
                if not started:
                    first_pos = buf.find(marker)
                    if first_pos == -1:
                        keep_tail = len(marker)
                        if len(buf) > keep_tail:
                            buf = buf[-keep_tail : ]
                        continue
                    buf = buf[first_pos + len(marker) : ]
                    started = True

                while True:
                    next_pos = buf.find(marker)
                    if next_pos == -1:
                        break
                    frag = buf[ : next_pos]
                    buf = buf[next_pos + len(marker) : ]
                    cell = ActivityCell.fromHtmlFragment(
                        frag, cell_index=cell_idx
                    )
                    cell_idx += 1
                    if rep is not None:
                        rep.recordEntry(stage=stage_lbl)
                    yield cell

        if started and buf.strip():
            cell = ActivityCell.fromHtmlFragment(buf, cell_index=cell_idx)
            if rep is not None:
                rep.recordEntry(stage=stage_lbl)
            yield cell
        if rep is not None:
            rep.finish(stage=stage_lbl)

    @classmethod
    def loadCellMap(
        cls,
        cell_store_path: str | Path,
        wanted_hashes: Optional[Set[str]] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """Read unique cell dicts from Tier-1 pack shards or legacy cells.jsonl.gz."""
        store_path = Path(cell_store_path)
        if store_path.is_file() and store_path.name != cls.CELL_STORE_FILENAME:
            cells_by_sha: Dict[str, Dict[str, Any]] = {}
            with gzip.open(store_path, mode="rt", encoding="utf-8") as gzf:
                for raw_line in gzf:
                    stripped = raw_line.strip()
                    if not stripped:
                        continue
                    rec = json.loads(stripped)
                    sha = str(rec.get("cell_sha256") or "")
                    if sha and (wanted_hashes is None or sha in wanted_hashes):
                        cells_by_sha[sha] = rec
            return cells_by_sha

        cas_dir = (
            store_path
            if store_path.is_dir()
            else store_path.parent
        )
        if not cas_dir.is_dir():
            return {}
        unit_store = tier1.AtomicUnitStore(cas_dir)
        out: Dict[str, Dict[str, Any]] = {}
        for rec in unit_store.iterUnits(wanted_shas=wanted_hashes):
            sha = str(rec.get("cell_sha256") or "").strip().lower()
            if sha:
                out[sha] = rec
        return out

    @classmethod
    def readManifest(cls, manifest_path: str | Path) -> Dict[str, Any]:
        """Load and validate a gzipped v1 or v2 MyActivity manifest payload."""
        return tier1.SnapshotManifestStore.readManifest(manifest_path)

    @classmethod
    def iterManifest(
        cls,
        manifest_path: str | Path,
        stream_cas_dir: str | Path,
        progress: Any = None,
    ) -> Iterator[Any]:
        """Replay ActivityCell instances in O(1) RAM via Tier-1 unit seeks."""
        manifest = cls.readManifest(manifest_path)
        ordered_hashes: List[str] = [
            str(h).strip().lower() for h in manifest["ordered_cell_sha256s"]
        ]
        unit_store = tier1.AtomicUnitStore(stream_cas_dir)
        rep = ProgressReporter.coerce(progress)
        stage_lbl = Path(manifest_path).name
        if rep is not None and rep.scanned_entries > 0:
            rep.reset(stage=stage_lbl)

        for idx, sha in enumerate(ordered_hashes):
            rec = unit_store.getUnit(sha)
            if rec is None:
                raise KeyError(
                    f"Missing cell_sha256 {sha} in {stream_cas_dir} while replaying {manifest_path}."
                )
            cell = ActivityCell.fromRecordDict(rec, cell_index=idx)
            if rep is not None:
                rep.recordEntry(stage=stage_lbl)
            yield cell
        if rep is not None:
            rep.finish(stage=stage_lbl)

    @classmethod
    def iterActivityDir(
        cls,
        activity_dir: str | Path,
        stream_cas_dir: Optional[str | Path] = None,
        progress: Any = None,
    ) -> Iterator[Any]:
        """Yield cells from MyActivity.json, MyActivity.html, or manifest."""
        d_path = Path(activity_dir)
        json_path = d_path / cls.JSON_FILENAME
        if json_path.is_file():
            yield from JsonReader.iterFile(json_path, progress=progress)
            return

        html_path = d_path / cls.HTML_FILENAME
        if html_path.is_file():
            yield from cls.iterHtmlFile(html_path, progress=progress)
            return

        manifest_path = d_path / cls.MANIFEST_FILENAME
        if manifest_path.is_file():
            if stream_cas_dir is None:
                raise ValueError(
                    f"stream_cas_dir is required to replay compacted {manifest_path}."
                )
            yield from cls.iterManifest(
                manifest_path, stream_cas_dir, progress=progress
            )
            return

        raise FileNotFoundError(
            f"None of {cls.JSON_FILENAME}, {cls.HTML_FILENAME}, or "
            f"{cls.MANIFEST_FILENAME} exists in {d_path}."
        )

    @classmethod
    def _resolveSource(cls, source_path: str | Path) -> Tuple[Path, str]:
        """Resolve an activity file or snapshot directory to (path, format)."""
        cand = Path(source_path)
        if cand.is_dir():
            json_cand = cand / cls.JSON_FILENAME
            if json_cand.is_file():
                return json_cand, ActivityCell.FORMAT_JSON
            html_cand = cand / cls.HTML_FILENAME
            if html_cand.is_file():
                return html_cand, ActivityCell.FORMAT_HTML
            raise FileNotFoundError(
                f"Neither {cls.JSON_FILENAME} nor {cls.HTML_FILENAME} found in {cand}."
            )
        if not cand.is_file():
            raise FileNotFoundError(
                f"Cannot compact missing activity file: {cand}"
            )
        is_json = (
            cand.name == cls.JSON_FILENAME or cand.suffix.lower() == ".json"
        )
        fmt = (
            ActivityCell.FORMAT_JSON if is_json else ActivityCell.FORMAT_HTML
        )
        return cand, fmt

    @staticmethod
    def _hashSourceFile(src_file: Path) -> Tuple[int, str]:
        """Stream src_file in 1 MB chunks and return (size_bytes, sha256)."""
        sha_h = hashlib.sha256()
        src_bytes = 0
        with src_file.open("rb") as b_fh:
            while True:
                blk = b_fh.read(1024 * 1024)
                if not blk:
                    break
                sha_h.update(blk)
                src_bytes += len(blk)
        return src_bytes, sha_h.hexdigest()

    @staticmethod
    def _appendNovelCells(store_path: Path, novel_lines: List[str]) -> None:
        """Append novel JSONL lines as a gzip member via atomic replace."""
        cas_dir = store_path.parent
        tmp_store = (
            cas_dir / f".cells_tmp_{os.getpid()}_{uuid.uuid4().hex[ : 8]}.gz"
        )
        with tmp_store.open("wb") as w_raw:
            if store_path.is_file():
                with store_path.open("rb") as r_prev:
                    while True:
                        chunk = r_prev.read(1024 * 1024)
                        if not chunk:
                            break
                        w_raw.write(chunk)
            payload_bytes = ("\n".join(novel_lines) + "\n").encode("utf-8")
            w_raw.write(gzip.compress(payload_bytes, compresslevel=6))
        os.replace(tmp_store, store_path)

    @classmethod
    def _writeAndVerify(
        cls,
        out_manifest: Path,
        unit_store: Any,
        manifest_payload: Dict[str, Any],
        expected_count: int,
    ) -> Dict[str, Any]:
        """Write v2 manifest atomically and verify count plus digest parity."""
        tier1.SnapshotManifestStore.writeManifest(out_manifest, manifest_payload)
        parity = tier1.SnapshotManifestStore.verifyParity(
            out_manifest,
            unit_store,
            expected_count=expected_count,
            recompute_digest=True,
        )
        if not parity["ok"]:
            raise RuntimeError(
                f"Tier-1 parity verification failed: verified={parity['verified_count']}/{expected_count}, "
                f"missing={len(parity['missing_shas'])}, mismatches={len(parity['digest_mismatches'])}"
            )
        return parity

    @classmethod
    def _collectNovelCells(
        cls,
        src_file: Path,
        src_format: str,
        unit_store: Any,
        detector: Any,
        snapshot_id: str,
        rep: Any,
        stage_lbl: str,
    ) -> Dict[str, Any]:
        """Stream cells into Tier-1 unit store and run upstream mutation detection."""
        ordered_hashes: List[str] = []
        ordered_lids: List[str] = []
        novel_count = 0
        dedup_count = 0
        upgrades = 0
        mutations = 0
        with ProgressReporter.scoped(None):
            cell_stream = (
                JsonReader.iterFile(src_file)
                if src_format == ActivityCell.FORMAT_JSON
                else cls.iterHtmlFile(src_file)
            )
            for cell in cell_stream:
                sha = cell.cell_sha256
                ordered_hashes.append(sha)
                ident = tier1.MutationDetector.extractIdentity(
                    cell, stream=detector.stream
                )
                prev_rec = None
                prev_entry = detector.lookupLogical(ident["logical_id"])
                if prev_entry is not None and prev_entry.get("latest_sha") != sha:
                    prev_rec = unit_store.getUnit(str(prev_entry["latest_sha"]))
                obs = detector.observe(
                    cell, snapshot_id=snapshot_id, prev_record=prev_rec, save=False
                )
                ordered_lids.append(str(obs["logical_id"]))
                if obs["status"] == "format_upgrade":
                    upgrades += 1
                elif obs["mutated"]:
                    mutations += 1
                put_res = unit_store.putUnit(
                    sha,
                    cell.toRecordDict(),
                    utc_ts=str(ident["utc_ts"] or ""),
                    logical_id=str(obs["logical_id"]),
                )
                if put_res["novel"]:
                    novel_count += 1
                else:
                    dedup_count += 1
                if rep is not None:
                    rep.recordEntry(is_novel=put_res["novel"], stage=stage_lbl)
        detector.saveIndex()
        return {
            "ordered_hashes": ordered_hashes,
            "ordered_logical_ids": ordered_lids,
            "novel_count": novel_count,
            "dedup_count": dedup_count,
            "format_upgrades": upgrades,
            "mutation_count": mutations,
        }

    @classmethod
    def compactToCas(
        cls,
        source_path: str | Path,
        stream_cas_dir: str | Path,
        manifest_path: Optional[str | Path] = None,
        account: str = "",
        snapshot_id: str = "",
        remove_original: bool = False,
        progress: Any = None,
        storage_mode: str = "pack_shard",
        stream: str = qs.Paths.STREAM_GEMINI,
    ) -> Dict[str, Any]:
        """Deduplicate MyActivity JSON or HTML cells into Tier-1 pack shards."""
        src_file, src_format = cls._resolveSource(source_path)
        cas_dir = Path(stream_cas_dir)
        cas_dir.mkdir(parents=True, exist_ok=True)
        out_manifest = (
            Path(manifest_path)
            if manifest_path is not None
            else (src_file.parent / cls.MANIFEST_FILENAME)
        )
        rep = ProgressReporter.coerce(progress)
        stage_lbl = f"compact:{snapshot_id or src_file.name}"
        if rep is not None:
            rep.reset(stage=stage_lbl)

        src_bytes, src_sha256 = cls._hashSourceFile(src_file)
        unit_store = tier1.AtomicUnitStore(cas_dir, mode=storage_mode)
        detector = tier1.MutationDetector(cas_dir, stream=stream)
        collected = cls._collectNovelCells(
            src_file, src_format, unit_store, detector, snapshot_id, rep, stage_lbl
        )
        if rep is not None:
            rep.finish(stage=stage_lbl)

        ordered_hashes = collected["ordered_hashes"]
        manifest_payload = tier1.SnapshotManifestStore.buildPayload(
            account=account,
            snapshot_id=snapshot_id,
            source_filename=src_file.name,
            source_format=src_format,
            source_size_bytes=src_bytes,
            source_sha256=src_sha256,
            ordered_shas=ordered_hashes,
            ordered_logical_ids=collected["ordered_logical_ids"],
            storage_mode=unit_store.mode,
            novel_count=collected["novel_count"],
            dedup_count=collected["dedup_count"],
            mutation_count=collected["mutation_count"],
            deleted_raw_monolith=False,
        )
        parity = cls._writeAndVerify(
            out_manifest, unit_store, manifest_payload, len(ordered_hashes)
        )
        if remove_original:
            src_file.unlink()
            tier1.SnapshotManifestStore.markRawDeleted(out_manifest, True)

        store_ref = (
            unit_store.unitsDir()
            if unit_store.mode == tier1.AtomicUnitStore.MODE_UNIT_FILE
            else unit_store.pack_shard.indexPath()
        )
        return {
            "cell_count": len(ordered_hashes),
            "novel_cells_added": collected["novel_count"],
            "dedup_cells": collected["dedup_count"],
            "format_upgrades": collected["format_upgrades"],
            "mutations_detected": collected["mutation_count"],
            "parity_ok": bool(parity["ok"]),
            "storage_mode": unit_store.mode,
            "source_filename": src_file.name,
            "source_format": src_format,
            "source_size_bytes": src_bytes,
            "source_sha256": src_sha256,
            "manifest_path": out_manifest,
            "manifest_size_bytes": out_manifest.stat().st_size,
            "cell_store_path": store_ref,
            "removed_original": bool(remove_original),
        }

    @classmethod
    def compactHtmlToCas(
        cls,
        html_path: str | Path,
        stream_cas_dir: str | Path,
        manifest_path: Optional[str | Path] = None,
        account: str = "",
        snapshot_id: str = "",
        remove_original: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Delegate HTML compaction to compactToCas for backward parity."""
        return cls.compactToCas(
            source_path=html_path,
            stream_cas_dir=stream_cas_dir,
            manifest_path=manifest_path,
            account=account,
            snapshot_id=snapshot_id,
            remove_original=remove_original,
            progress=progress,
        )


for _hr_alias, _hr_target in (
    ("iter_html_text", "iterHtmlText"),
    ("iter_html_file", "iterHtmlFile"),
    ("load_cell_store_map", "loadCellMap"),
    ("read_manifest", "readManifest"),
    ("iter_manifest_cells", "iterManifest"),
    ("iter_activity_dir", "iterActivityDir"),
    ("compact_activity_to_cell_cas", "compactToCas"),
    ("compact_html_to_cell_cas", "compactHtmlToCas"),
    ("_resolve_activity_source", "_resolveSource"),
    ("_hash_source_file", "_hashSourceFile"),
    ("_append_novel_cells_atomic", "_appendNovelCells"),
    ("_write_compacted_manifest_and_verify", "_writeAndVerify"),
):
    setattr(HtmlReader, _hr_alias, getattr(HtmlReader, _hr_target))
