"""Traversal-safe Google Takeout Downloads scanner, unpacker, and importer."""

import argparse
import datetime
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import tarfile
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple
import zipfile

from .ProgressReporter import ProgressReporter
from .StreamRouter import StreamRouter
from mxy import qs  # Paths
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs.takeout.gemini import catalog, store  # ChatCatalog, HeaderCache, GeminiStream

_AtomicWriter = getattr(
    workspace.AtomicFileWriter,
    "AtomicFileWriter",
    workspace.AtomicFileWriter,
)


class ArchiveImporter:
    """Scans Downloads for Takeout archives, extracts safely, and ingests."""

    ARCHIVE_NAME_RE = re.compile(
        r"^takeout-(?P<ymd>\d{8})T(?P<hms>\d{6})Z"
        r"(?:-(?P<tail>.+?))?"
        r"(?:\s*\(\d+\))?"
        r"(?P<ext>\.tar\.gz|\.tgz|\.zip)$",
        re.IGNORECASE,
    )
    RECEIPT_FILENAME = "import_receipt.json"
    STREAM_CHUNK_BYTES = 1024 * 1024

    def __init__(
        self,
        paths: Optional[Any] = None,
        clock_fn: Optional[Callable[[], str]] = None,
        *,
        clockFn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind Paths and optional deterministic ISO-8601 UTC clock."""
        self.paths = paths if paths is not None else qs.Paths()
        self._clock_fn: Callable[[], str] = (
            clockFn
            or clock_fn
            or (
                lambda: datetime.datetime.now(datetime.timezone.utc).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                )
            )
        )

    @classmethod
    def parseArchiveName(cls, filename: str) -> Optional[Dict[str, Any]]:
        """Parse a takeout-YYYYMMDDTHHMMSSZ-*.tgz|.tar.gz|.zip leaf name."""
        leaf = Path(str(filename or "").strip()).name
        m = cls.ARCHIVE_NAME_RE.match(leaf)
        if not m:
            return None
        ymd = m.group("ymd")
        hms = m.group("hms")
        tail = str(m.group("tail") or "")
        ext = m.group("ext").lower()
        nums = [int(tok) for tok in re.findall(r"\d+", tail)]
        return {
            "filename": leaf,
            "snapshot_id": f"{ymd}-{hms}",
            "archive_kind": "zip" if ext == ".zip" else "tar",
            "part_numbers": tuple(nums) if nums else (1,),
            "ext": ext,
        }

    @classmethod
    def discoverGroups(
        cls, downloads_dir: str | Path
    ) -> List[Dict[str, Any]]:
        """Scan downloads_dir for Takeout archives grouped by snapshot_id."""
        dl_path = Path(downloads_dir).expanduser().resolve()
        if not dl_path.is_dir():
            return []
        by_snap: Dict[
            str, List[Tuple[Tuple[int, ...], str, Path, Dict[str, Any]]]
        ] = {}
        for entry in sorted(dl_path.iterdir(), key=lambda p: p.name):
            if not entry.is_file() or entry.name.startswith("."):
                continue
            meta = cls.parseArchiveName(entry.name)
            if meta is None:
                continue
            by_snap.setdefault(meta["snapshot_id"], []).append(
                (meta["part_numbers"], entry.name, entry, meta)
            )

        groups: List[Dict[str, Any]] = []
        for snap_id in sorted(by_snap.keys()):
            items = sorted(by_snap[snap_id], key=lambda row: (row[0], row[1]))
            groups.append(
                {
                    "snapshot_id": snap_id,
                    "archive_paths": [row[2] for row in items],
                    "archive_names": [row[1] for row in items],
                    "part_count": len(items),
                    "total_bytes": sum(
                        row[2].stat().st_size for row in items
                    ),
                }
            )
        return groups

    @classmethod
    def validateMemberPath(
        cls, dest_root: Path, raw_member_name: str
    ) -> Path:
        """Validate archive member path inside dest_root without traversal."""
        raw = str(raw_member_name or "")
        if not raw or "\x00" in raw or "\\" in raw:
            raise ValueError(f"Unsafe archive member path: {raw_member_name!r}")
        if re.match(r"^[A-Za-z]:", raw):
            raise ValueError(
                f"Drive-prefixed archive member rejected: {raw_member_name!r}"
            )
        posix = PurePosixPath(raw)
        if posix.is_absolute():
            raise ValueError(
                f"Absolute archive member path rejected: {raw_member_name!r}"
            )

        clean_parts: List[str] = []
        for part in posix.parts:
            if part in ("", "."):
                continue
            if part == "..":
                raise ValueError(
                    f"Path traversal ('..') in archive member: {raw_member_name!r}"
                )
            clean_parts.append(part)
        if not clean_parts:
            raise ValueError(
                f"Empty normalized archive member path: {raw_member_name!r}"
            )

        root_resolved = dest_root.resolve()
        cur = root_resolved
        for part in clean_parts:
            cur = cur / part
            if cur.is_symlink():
                raise ValueError(
                    f"Refusing to traverse pre-existing symlink {cur} for {raw_member_name!r}"
                )
        resolved_target = root_resolved.joinpath(*clean_parts)
        try:
            resolved_target.relative_to(root_resolved)
        except ValueError as exc:
            raise ValueError(
                f"Member escapes destination root: {raw_member_name!r}"
            ) from exc
        return resolved_target

    @classmethod
    def _writeStream(cls, src_stream: Any, target_path: Path) -> int:
        """Stream bytes from archive handle to target_path atomically."""
        target_path.parent.mkdir(parents=True, exist_ok=True)
        if target_path.is_symlink():
            return 0
        tmp_path = (
            target_path.parent / f".extract_tmp_{os.getpid()}_{target_path.name}"
        )
        written = 0
        try:
            with tmp_path.open("wb") as out_fh:
                while True:
                    chunk = src_stream.read(cls.STREAM_CHUNK_BYTES)
                    if not chunk:
                        break
                    out_fh.write(chunk)
                    written += len(chunk)
            os.replace(tmp_path, target_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink()
        return written

    @classmethod
    def _extractTar(
        cls, archive_path: Path, dest_dir: Path, dry_run: bool = False
    ) -> Dict[str, int]:
        """Validate every tar member before extracting files and dirs."""
        files_extracted, bytes_extracted = 0, 0
        with tarfile.open(archive_path, mode="r:*") as tf:
            validated: List[Tuple[tarfile.TarInfo, Path]] = []
            for member in tf.getmembers():
                if member.name in ("", ".", "./"):
                    continue
                if member.issym() or member.islnk():
                    raise ValueError(
                        f"Symlink/hardlink tar member rejected in {archive_path.name}: {member.name!r}"
                    )
                if not (member.isdir() or member.isfile()):
                    raise ValueError(
                        f"Unsupported tar special member in {archive_path.name}: {member.name!r}"
                    )
                target = cls.validateMemberPath(dest_dir, member.name)
                validated.append((member, target))

            if dry_run:
                return {
                    "files_extracted": sum(
                        1 for m, _ in validated if m.isfile()
                    ),
                    "bytes_extracted": sum(
                        int(m.size) for m, _ in validated if m.isfile()
                    ),
                }

            for member, target in validated:
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                extracted_fh = tf.extractfile(member)
                if extracted_fh is None:
                    continue
                with extracted_fh:
                    bytes_extracted += cls._writeStream(extracted_fh, target)
                files_extracted += 1
        return {
            "files_extracted": files_extracted,
            "bytes_extracted": bytes_extracted,
        }

    @classmethod
    def _extractZip(
        cls, archive_path: Path, dest_dir: Path, dry_run: bool = False
    ) -> Dict[str, int]:
        """Validate every zip member including symlink mode bits and extract."""
        files_extracted, bytes_extracted = 0, 0
        with zipfile.ZipFile(archive_path, mode="r") as zf:
            validated: List[Tuple[zipfile.ZipInfo, Path]] = []
            for info in zf.infolist():
                if info.filename in ("", ".", "./"):
                    continue
                unix_mode = (info.external_attr >> 16) & 0xFFFF
                if stat.S_ISLNK(unix_mode):
                    raise ValueError(
                        f"Zip symlink member rejected in {archive_path.name}: {info.filename!r}"
                    )
                target = cls.validateMemberPath(dest_dir, info.filename)
                validated.append((info, target))

            if dry_run:
                return {
                    "files_extracted": sum(
                        1 for i, _ in validated if not i.is_dir()
                    ),
                    "bytes_extracted": sum(
                        int(i.file_size) for i, _ in validated if not i.is_dir()
                    ),
                }

            for info, target in validated:
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                with zf.open(info, mode="r") as src_fh:
                    bytes_extracted += cls._writeStream(src_fh, target)
                files_extracted += 1
        return {
            "files_extracted": files_extracted,
            "bytes_extracted": bytes_extracted,
        }

    @classmethod
    def extractSafely(
        cls,
        archive_path: str | Path,
        dest_dir: str | Path,
        dry_run: bool = False,
    ) -> Dict[str, int]:
        """Extract one .tgz, .tar.gz, or .zip archive into dest_dir safely."""
        arc = Path(archive_path).expanduser().resolve()
        dst = Path(dest_dir).expanduser().resolve()
        if not dry_run:
            dst.mkdir(parents=True, exist_ok=True)
        if arc.name.lower().endswith(".zip"):
            return cls._extractZip(arc, dst, dry_run=dry_run)
        return cls._extractTar(arc, dst, dry_run=dry_run)

    def resolveAccount(self, explicit_account: Optional[str] = None) -> str:
        """Resolve explicit account or single discovered local QS account."""
        if explicit_account and str(explicit_account).strip():
            return str(explicit_account).strip()
        accounts = catalog.ChatCatalog.discoverAccounts(self.paths)
        if len(accounts) == 1:
            return accounts[0]
        if not accounts:
            raise ValueError(
                f"No accounts found under qs/data/account/ or qs/data/{self.paths.TIER2_DIR}/; pass --account."
            )
        raise ValueError(
            f"Multiple accounts discovered ({', '.join(accounts)}); pass --account."
        )

    def _unpackGroup(
        self,
        account: str,
        group: Mapping[str, Any],
        dry_run: bool,
        remove_archives: bool,
    ) -> Dict[str, Any]:
        """Extract any unrecorded archive parts for group into snapshotDir."""
        snap_id = str(group["snapshot_id"])
        snap_dir = self.paths.snapshotDir(account, snap_id)
        receipt_path = snap_dir / self.RECEIPT_FILENAME
        recorded_parts: Set[str] = set()
        if receipt_path.is_file():
            raw_rec = json.loads(receipt_path.read_text(encoding="utf-8"))
            recorded_parts.update(
                str(n) for n in (raw_rec.get("extracted_archives") or ())
            )

        extracted_now: List[str] = []
        skipped_parts: List[str] = []
        files_n, bytes_n = 0, 0
        for arc_path in group["archive_paths"]:
            if arc_path.name in recorded_parts:
                skipped_parts.append(arc_path.name)
                continue
            stats = self.extractSafely(arc_path, snap_dir, dry_run=dry_run)
            extracted_now.append(arc_path.name)
            files_n += stats["files_extracted"]
            bytes_n += stats["bytes_extracted"]

        if extracted_now and not dry_run:
            all_parts = sorted(recorded_parts | set(extracted_now))
            _AtomicWriter.write_json_atomic(
                receipt_path,
                {
                    "schema_version": 1,
                    "account": account,
                    "snapshot_id": snap_id,
                    "updated_at": self._clock_fn(),
                    "extracted_archives": all_parts,
                },
            )
            if remove_archives:
                for arc_path in group["archive_paths"]:
                    if arc_path.is_file():
                        arc_path.unlink()

        return {
            "snapshot_id": snap_id,
            "snapshot_rel_path": self.paths.lexicalRel(snap_dir),
            "extracted_archives": extracted_now,
            "skipped_archives": skipped_parts,
            "files_extracted": files_n,
            "bytes_extracted": bytes_n,
        }

    def _collectOutputRels(
        self,
        account: str,
        stream: Any,
        processed_snaps: Sequence[str],
        compact_activity: bool,
        remove_original_activity: bool,
        dry_run: bool,
    ) -> List[str]:
        """Collect deduplicated workspace-relative output paths from import."""
        _ = remove_original_activity
        istore = stream.intermediaryStore(account)
        rels: List[str] = [self.paths.lexicalRel(self.paths.archiveGateway())]
        for snap_id in processed_snaps:
            snap_dir = self.paths.snapshotDir(account, snap_id)
            act_dir = self.paths.geminiDir(account, snap_id)
            rels.append(
                self.paths.lexicalRel(act_dir if act_dir.is_dir() else snap_dir)
            )
            manifest_p = act_dir / "MyActivity.manifest.json.gz"
            if manifest_p.is_file():
                rels.append(self.paths.lexicalRel(manifest_p))
        if compact_activity:
            cas_dir = self.paths.streamCasDir(qs.Paths.STREAM_GEMINI)
            idx_p = cas_dir / "index.jsonl"
            if dry_run or idx_p.is_file():
                rels.append(self.paths.lexicalRel(idx_p))
            for extra_name in ("logical_index.json", "upstream_mutations.jsonl"):
                ep = cas_dir / extra_name
                if ep.is_file():
                    rels.append(self.paths.lexicalRel(ep))
            packs_dir = cas_dir / "packs"
            if not dry_run and packs_dir.is_dir():
                rels.extend(
                    self.paths.lexicalRel(p)
                    for p in sorted(packs_dir.rglob("*.jsonl.gz"))
                )
        rels.append(self.paths.lexicalRel(istore.indexPath()))
        if not dry_run:
            if istore.eventsPath().is_file():
                rels.append(self.paths.lexicalRel(istore.eventsPath()))
            if istore.chatsDir().is_dir():
                rels.extend(
                    self.paths.lexicalRel(p)
                    for p in sorted(istore.chatsDir().glob("*/*.json"))
                )
            if istore.daysDir().is_dir():
                rels.extend(
                    self.paths.lexicalRel(p)
                    for p in sorted(istore.daysDir().glob("*/*.jsonl"))
                )
        return list(dict.fromkeys(rels))

    def _unpackGroups(
        self,
        account: str,
        groups: Sequence[Mapping[str, Any]],
        dry_run: bool,
        remove_archives: bool,
        rep: Any,
    ) -> Tuple[List[Dict[str, Any]], Set[str]]:
        """Unpack discovered archive groups and track newly extracted snaps."""
        unpack_results: List[Dict[str, Any]] = []
        newly_unpacked: Set[str] = set()
        for grp in groups:
            u_res = self._unpackGroup(
                account,
                grp,
                dry_run=dry_run,
                remove_archives=remove_archives,
            )
            unpack_results.append(u_res)
            if u_res["extracted_archives"]:
                newly_unpacked.add(u_res["snapshot_id"])
                if rep is not None:
                    rep.emitMessage(
                        "unpack",
                        f"Extracted {len(u_res['extracted_archives'])} archive part(s) "
                        f"into {u_res['snapshot_id']}",
                    )
        return unpack_results, newly_unpacked

    @staticmethod
    def _summarizeIngest(
        ingest_res: Optional[Mapping[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """Project compact chat, turn, event, and CAS counters from ingest."""
        if ingest_res is None:
            return None
        return {
            "chats_created": ingest_res["chats_created"],
            "chats_updated": ingest_res["chats_updated"],
            "turns_added": ingest_res["turns_added"],
            "events_added": ingest_res["events_added"],
            "blobs_created": ingest_res["blobs_created"],
            "blobs_deduplicated": ingest_res["blobs_deduplicated"],
        }

    def importDownloads(
        self,
        account: Optional[str] = None,
        downloads_dir: Optional[str | Path] = None,
        compact_activity: bool = True,
        remove_original_activity: Optional[bool] = None,
        remove_archives: bool = False,
        skip_ingested: bool = True,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Unpack Downloads Takeout archives and run CAS + Tier-2 merge."""
        eff_account = self.resolveAccount(account)
        eff_dl = (
            Path(downloads_dir).expanduser().resolve()
            if downloads_dir is not None
            else (Path.home() / "Downloads").resolve()
        )
        eff_remove = (
            bool(compact_activity)
            if remove_original_activity is None
            else (bool(remove_original_activity) and bool(compact_activity))
        )
        rep = ProgressReporter.coerce(progress)
        groups = self.discoverGroups(eff_dl)
        unpack_results, newly_unpacked = self._unpackGroups(
            eff_account, groups, dry_run, remove_archives, rep
        )
        stream = store.GeminiStream(paths=self.paths, account=eff_account)
        ingested_set: Set[str] = set()
        if skip_ingested:
            idx = stream.intermediaryStore(eff_account).loadIndex()
            if idx is not None:
                ingested_set.update(str(s) for s in (idx.get("ingested_snapshots") or ()))
        target_snaps = [
            s
            for s in stream.resolveSnapshots(eff_account)
            if (not skip_ingested) or (s not in ingested_set) or (s in newly_unpacked)
        ]
        ingest_res: Optional[Dict[str, Any]] = None
        if target_snaps:
            ingest_res = stream.ingest(
                account=eff_account, snapshot_ids=target_snaps, archive_files=True,
                compact_html=compact_activity, remove_original_html=eff_remove,
                skip_ingested=False, dry_run=dry_run, progress=rep,
            )
            if not dry_run:
                catalog.HeaderCache.loadHeaders(self.paths, [eff_account])
        sec = StreamRouter(self.paths).ingestSecondary(
            eff_account, newly_unpacked, remove_original=eff_remove,
            skip_ingested=skip_ingested, dry_run=dry_run, progress=rep,
        )
        base_rels = (
            self._collectOutputRels(
                eff_account, stream, target_snaps, compact_activity, eff_remove, dry_run
            )
            if (target_snaps or unpack_results)
            else []
        )
        output_rels = list(dict.fromkeys([*base_rels, *sec["output_rel_paths"]]))
        return {
            "account": eff_account, "downloads_dir": str(eff_dl),
            "dry_run": dry_run, "archive_groups_found": len(groups),
            "unpack_results": unpack_results, "snapshots_ingested": list(target_snaps),
            "ingest_summary": self._summarizeIngest(ingest_res),
            "gmail_summary": sec["gmail_summary"],
            "gchat_summary": sec["gchat_summary"],
            "output_rel_paths": output_rels,
        }

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register zero-CWD import-downloads subcommand on qs_takeout.py."""
        p_imp = sub.add_parser(
            "import-downloads",
            help="Unpack ~/Downloads Takeout archives and run CAS + Tier-2 merge.",
        )
        p_imp.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_imp.add_argument(
            "-d",
            "--downloads-dir",
            default=None,
            metavar="DIR",
            help="Directory containing takeout-YYYYMMDDTHHMMSSZ-*.tgz|.zip files.",
        )
        p_imp.add_argument(
            "--compact",
            action=argparse.BooleanOptionalAction,
            default=True,
            help="Compact MyActivity.json or MyActivity.html into Tier-1 pack shards.",
        )
        p_imp.add_argument(
            "--remove-original-activity",
            action=argparse.BooleanOptionalAction,
            default=True,
            help="Unlink raw MyActivity files after verified parity compaction.",
        )
        p_imp.add_argument(
            "--remove-archives",
            action="store_true",
            help="Delete source archive files in Downloads after extraction.",
        )
        p_imp.add_argument(
            "--reingest-all",
            action="store_true",
            help="Re-run ingestion across already-ingested snapshots.",
        )
        p_imp.add_argument(
            "-q",
            "--quiet",
            action="store_true",
            help="Suppress periodic stderr progress lines during import.",
        )
        p_imp.add_argument("--dry-run", action="store_true")
        p_imp.add_argument("--json", action="store_true", dest="as_json")
        return p_imp

    @staticmethod
    def _printImportSummary(res: Mapping[str, Any]) -> None:
        """Emit human-readable Takeout import summary and Output receipts."""
        tag = (
            "[TAKEOUT-IMPORT DRY-RUN]"
            if res["dry_run"]
            else "[TAKEOUT-IMPORT]"
        )
        unpacked = sum(
            len(u["extracted_archives"]) for u in res["unpack_results"]
        )
        ing = res["ingest_summary"] or {}
        print(
            f"{tag} Account={res['account']} | ArchiveGroups={res['archive_groups_found']} "
            f"(extracted_parts={unpacked}) | SnapshotsIngested={len(res['snapshots_ingested'])} | "
            f"Chats +{ing.get('chats_created', 0)} (updated={ing.get('chats_updated', 0)}) | "
            f"Turns +{ing.get('turns_added', 0)} | CAS new={ing.get('blobs_created', 0)} "
            f"dedup={ing.get('blobs_deduplicated', 0)}"
        )
        for sec_line in StreamRouter.formatLines(res):
            print(sec_line)
        rels = list(res["output_rel_paths"])
        if not rels:
            print(
                f"  Output pattern: qs/data/account/{res['account']}/<YYYYMMDD-HHMMSS>/ (0 files written)"
            )
        elif len(rels) <= 20:
            for rel in rels:
                print(f"  Output: {rel}")
        else:
            samples = ", ".join([*rels[ : 3], rels[-1]])
            print(
                f"  Output pattern: qs/data/{qs.Paths.TIER2_DIR}/{qs.Paths.STREAM_GEMINI}/"
                f"{res['account']}/chats/<shard>/<chat_id>.json "
                f"({len(rels)} files written; samples: {samples})"
            )

    @classmethod
    def runCli(
        cls,
        paths: Any,
        args: argparse.Namespace,
        progress: Any = None,
    ) -> int:
        """Execute import-downloads CLI subcommand and emit Output paths."""
        as_json = bool(getattr(args, "as_json", False))
        quiet = bool(getattr(args, "quiet", False))
        eff_prog = (
            progress
            if progress is not None
            else (
                None
                if (as_json or quiet)
                else ProgressReporter.forStderr(
                    stage="takeout-import", enabled=True
                )
            )
        )
        compact_flag = bool(getattr(args, "compact", True))
        remove_flag = (
            bool(getattr(args, "remove_original_activity", True))
            and compact_flag
        )
        importer = cls(paths=paths)
        res = importer.importDownloads(
            account=getattr(args, "account", None),
            downloads_dir=getattr(args, "downloads_dir", None),
            compact_activity=compact_flag,
            remove_original_activity=remove_flag,
            remove_archives=bool(getattr(args, "remove_archives", False)),
            skip_ingested=not bool(getattr(args, "reingest_all", False)),
            dry_run=bool(getattr(args, "dry_run", False)),
            progress=eff_prog,
        )
        if as_json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        cls._printImportSummary(res)
        return 0


for _ai_alias, _ai_target in (
    ("parse_archive_filename", "parseArchiveName"),
    ("discover_archive_groups", "discoverGroups"),
    ("validate_member_rel_path", "validateMemberPath"),
    ("extract_archive_safely", "extractSafely"),
    ("resolve_target_account", "resolveAccount"),
    ("import_downloads", "importDownloads"),
    ("configure_subparser", "configureParser"),
    ("run_cli", "runCli"),
    ("_write_stream_to_target", "_writeStream"),
    ("_extract_tar_safely", "_extractTar"),
    ("_extract_zip_safely", "_extractZip"),
    ("_unpack_group_if_needed", "_unpackGroup"),
    ("_collect_output_rel_paths", "_collectOutputRels"),
):
    setattr(ArchiveImporter, _ai_alias, getattr(ArchiveImporter, _ai_target))
