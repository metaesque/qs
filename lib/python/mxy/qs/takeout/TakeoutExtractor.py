"""Multi-service Google Takeout Downloads unpacker and Tier-1 depositor."""

import argparse
import datetime
import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .ArchiveImporter import ArchiveImporter
from .ProgressReporter import ProgressReporter
from .StreamRouter import StreamRouter
from .TakeoutCatalog import TakeoutCatalog
from mxy import qs  # Paths
from mxy.core import archive, log, workspace  # CasArchiveStore, TextTable, AtomicFileWriter
from mxy.qs.takeout.gemini import catalog, store  # ChatCatalog, HeaderCache, GeminiStream

_AtomicWriter = getattr(
    workspace.AtomicFileWriter,
    "AtomicFileWriter",
    workspace.AtomicFileWriter,
)


class TakeoutExtractor:
    """Unpacks ~/Downloads Takeout archives across all 60 cataloged services."""

    SAMPLE_FILE_LIMIT = 50

    def __init__(
        self,
        paths: Optional[Any] = None,
        clock_fn: Optional[Callable[[], str]] = None,
        cas_store: Optional[Any] = None,
    ) -> None:
        """Bind Paths, deterministic UTC clock, and CasArchiveStore."""
        self.paths = paths if paths is not None else qs.Paths()
        self._clock_fn: Callable[[], str] = clock_fn or (
            lambda: datetime.datetime.now(datetime.timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
        )
        self._cas_store: Optional[Any] = cas_store

    def _cas(self) -> Any:
        """Lazily initialize CasArchiveStore bound to active Paths."""
        if self._cas_store is None:
            self._cas_store = archive.CasArchiveStore(
                archive_root=self.paths.casRoot(),
                link_gateway=self.paths.archiveGateway(),
                projects_root=self.paths.projects_root,
            )
        return self._cas_store

    def resolveAccount(self, account: Optional[str] = None) -> str:
        """Resolve explicit --account or single discovered local account."""
        return ArchiveImporter(paths=self.paths).resolveAccount(account)

    @staticmethod
    def _scanDirFiles(root: Path, exclude_top: Optional[Set[str]] = None) -> Tuple[int, int, List[str]]:
        """Count regular/symlink files, total bytes, and sorted sample rel paths."""
        count, total_bytes = 0, 0
        samples: List[str] = []
        excl = exclude_top or set()
        if not root.is_dir():
            return 0, 0, []
        for fp in sorted(root.rglob("*"), key=lambda p: p.as_posix()):
            if fp.name.startswith(".") or (not fp.is_file() and not fp.is_symlink()):
                continue
            rel = fp.relative_to(root).as_posix()
            if excl and rel.split("/", 1)[0] in excl:
                continue
            count += 1
            if fp.exists():
                total_bytes += int(fp.stat().st_size)
            if len(samples) < TakeoutExtractor.SAMPLE_FILE_LIMIT:
                samples.append(rel)
        return count, total_bytes, samples

    @classmethod
    def classifyServices(cls, takeout_dir: Path) -> List[Dict[str, Any]]:
        """Inspect Takeout/<Service>/ folders and match against TakeoutCatalog."""
        if not takeout_dir.is_dir():
            return []
        rows: List[Dict[str, Any]] = []
        for child in sorted(takeout_dir.iterdir(), key=lambda p: p.name):
            if not child.is_dir() or child.name.startswith((".", "_")):
                continue
            if child.name == "My Activity":
                gem_dir = child / "Gemini Apps"
                if gem_dir.is_dir():
                    fc, tb, sm = cls._scanDirFiles(gem_dir)
                    gem_meta = TakeoutCatalog.byDataId("gemini") or {}
                    rows.append(
                        {
                            "folder": "My Activity/Gemini Apps",
                            "path": gem_dir,
                            "recognized": True,
                            "data_id": "gemini",
                            "service_name": "Gemini Apps",
                            "stream": str(gem_meta.get("stream") or "gemini"),
                            "tier": str(gem_meta.get("tier") or "B"),
                            "file_count": fc,
                            "total_bytes": tb,
                            "sample_files": sm,
                        }
                    )
                fc, tb, sm = cls._scanDirFiles(child, exclude_top={"Gemini Apps"})
                if fc > 0:
                    ma = TakeoutCatalog.byDataId("my_activity") or {}
                    rows.append(
                        {
                            "folder": child.name,
                            "path": child,
                            "recognized": True,
                            "data_id": "my_activity",
                            "service_name": str(ma.get("name") or "My Activity"),
                            "stream": str(ma.get("stream") or "gactivity"),
                            "tier": str(ma.get("tier") or "A"),
                            "file_count": fc,
                            "total_bytes": tb,
                            "sample_files": sm,
                        }
                    )
                continue

            meta = TakeoutCatalog.byFolder(child.name)
            fc, tb, sm = cls._scanDirFiles(child)
            stream_slug = (
                "gemini_config"
                if child.name.lower() == "gemini"
                else (str(meta["stream"]) if meta else "unknown")
            )
            rows.append(
                {
                    "folder": child.name,
                    "path": child,
                    "recognized": meta is not None,
                    "data_id": str(meta["data_id"]) if meta else "",
                    "service_name": str(meta["name"]) if meta else child.name,
                    "stream": stream_slug,
                    "tier": str(meta["tier"]) if meta else "?",
                    "file_count": fc,
                    "total_bytes": tb,
                    "sample_files": sm,
                }
            )
        return rows

    def _unpackGroup(
        self,
        account: str,
        group: Mapping[str, Any],
        dry_run: bool,
        remove_archives: bool,
    ) -> Dict[str, Any]:
        """Extract unrecorded archive parts for one snapshot group safely."""
        snap_id = str(group["snapshot_id"])
        snap_dir = self.paths.snapshotDir(account, snap_id)
        receipt_p = snap_dir / ArchiveImporter.RECEIPT_FILENAME
        recorded: Set[str] = set()
        if receipt_p.is_file():
            raw_rec = json.loads(receipt_p.read_text(encoding="utf-8"))
            recorded.update(str(n) for n in (raw_rec.get("extracted_archives") or ()))

        extracted_now: List[str] = []
        skipped: List[str] = []
        files_n, bytes_n = 0, 0
        for arc_p in group["archive_paths"]:
            if arc_p.name in recorded:
                skipped.append(arc_p.name)
                continue
            st = ArchiveImporter.extractSafely(arc_p, snap_dir, dry_run=dry_run)
            extracted_now.append(arc_p.name)
            files_n += int(st["files_extracted"])
            bytes_n += int(st["bytes_extracted"])

        if extracted_now and not dry_run:
            _AtomicWriter.write_json_atomic(
                receipt_p,
                {
                    "schema_version": 1,
                    "account": account,
                    "snapshot_id": snap_id,
                    "updated_at": self._clock_fn(),
                    "extracted_archives": sorted(recorded | set(extracted_now)),
                },
            )
            if remove_archives:
                for arc_p in group["archive_paths"]:
                    if arc_p.is_file():
                        arc_p.unlink()
        return {
            "snapshot_id": snap_id,
            "snapshot_rel_path": self.paths.lexicalRel(snap_dir),
            "extracted_archives": extracted_now,
            "skipped_archives": skipped,
            "files_extracted": files_n,
            "bytes_extracted": bytes_n,
        }

    def _dedupGchatExtras(
        self,
        gchat_dir: Path,
        account: str,
        snapshot_id: str,
        dry_run: bool,
    ) -> Dict[str, int]:
        """Preserve Users/Groups metadata and CAS-link unlinked File-* media."""
        stats = {
            "groups_found": 0,
            "users_found": 0,
            "group_info_files": 0,
            "user_info_files": 0,
            "cas_linked": 0,
            "cas_dedup": 0,
        }
        groups_dir = gchat_dir / "Groups"
        users_dir = gchat_dir / "Users"
        if users_dir.is_dir():
            for entry in sorted(users_dir.iterdir(), key=lambda p: p.name):
                if entry.is_dir() and not entry.name.startswith("."):
                    stats["users_found"] += 1
                    if (entry / "user_info.json").is_file():
                        stats["user_info_files"] += 1
            if (users_dir / "user_info.json").is_file():
                stats["user_info_files"] += 1

        if not groups_dir.is_dir():
            return stats
        cas = self._cas()
        link_fn = getattr(cas, "archiveAndLinkFile", None) or cas.archive_and_link_file
        for grp in sorted(groups_dir.iterdir(), key=lambda p: p.name):
            if not grp.is_dir() or grp.name.startswith("."):
                continue
            stats["groups_found"] += 1
            if (grp / "group_info.json").is_file():
                stats["group_info_files"] += 1
            for fp in sorted(grp.iterdir(), key=lambda p: p.name):
                if not fp.name.startswith("File-") or fp.is_symlink() or not fp.is_file():
                    continue
                res = link_fn(
                    fp,
                    preferred_name=fp.name,
                    source_kind="google_takeout_gchat",
                    account=account,
                    snapshot_id=snapshot_id,
                    dry_run=dry_run,
                )
                status = str(res.get("status") or "")
                if status in ("archived", "would_archive"):
                    stats["cas_linked"] += 1
                elif status in ("deduplicated", "would_dedup", "already_linked"):
                    stats["cas_dedup"] += 1
        return stats

    def _depositTier1Manifest(
        self,
        account: str,
        snapshot_id: str,
        svc: Mapping[str, Any],
        dry_run: bool,
        extra: Optional[Mapping[str, Any]] = None,
    ) -> Optional[str]:
        """Write near-original Tier-1 snapshot manifest under stream_cas/<stream>/."""
        if not svc.get("recognized"):
            return None
        stream_slug = str(svc["stream"])
        safe_acct = account.replace("/", "_")
        out_p = (
            self.paths.streamCasDir(stream_slug)
            / "snapshots"
            / f"{safe_acct}_{snapshot_id}.json"
        )
        payload: Dict[str, Any] = {
            "schema_version": 1,
            "recorded_at": self._clock_fn(),
            "account": account,
            "snapshot_id": snapshot_id,
            "service_name": svc["service_name"],
            "data_id": svc["data_id"],
            "stream": stream_slug,
            "tier": svc["tier"],
            "takeout_rel_dir": self.paths.lexicalRel(svc["path"]),
            "file_count": int(svc["file_count"]),
            "total_bytes": int(svc["total_bytes"]),
            "sample_files": list(svc["sample_files"]),
        }
        if extra:
            payload["details"] = dict(extra)
        if not dry_run:
            _AtomicWriter.write_json_atomic(out_p, payload)
        return self.paths.lexicalRel(out_p)

    def _runActiveStreams(
        self,
        account: str,
        newly_unpacked: Set[str],
        *,
        compact_activity: bool,
        remove_original: bool,
        skip_ingested: bool,
        dry_run: bool,
        progress: Any,
    ) -> Dict[str, Any]:
        """Run Gemini, GeminiConfig, Mail, and Google Chat pipelines when present."""
        gem_stream = store.GeminiStream(paths=self.paths, account=account)
        ingested: Set[str] = set()
        if skip_ingested:
            idx = gem_stream.intermediaryStore(account).loadIndex()
            if idx is not None:
                ingested.update(str(s) for s in (idx.get("ingested_snapshots") or ()))
        gem_snaps = [
            s
            for s in gem_stream.resolveSnapshots(account)
            if (self.paths.geminiDir(account, s).is_dir())
            and ((not skip_ingested) or (s not in ingested) or (s in newly_unpacked))
        ]
        gem_sum: Optional[Dict[str, Any]] = None
        if gem_snaps:
            g_res = gem_stream.ingest(
                account=account,
                snapshot_ids=gem_snaps,
                archive_files=True,
                compact_html=compact_activity,
                remove_original_html=remove_original and compact_activity,
                skip_ingested=False,
                dry_run=dry_run,
                progress=progress,
            )
            if not dry_run:
                catalog.HeaderCache.loadHeaders(self.paths, [account])
            gem_sum = {
                "snapshots_ingested": gem_snaps,
                "chats_created": int(g_res["chats_created"]),
                "turns_added": int(g_res["turns_added"]),
                "blobs_created": int(g_res["blobs_created"]),
                "blobs_deduplicated": int(g_res["blobs_deduplicated"]),
            }
        sec = StreamRouter(self.paths).ingestSecondary(
            account,
            newly_unpacked,
            remove_original=remove_original,
            skip_ingested=skip_ingested,
            dry_run=dry_run,
            progress=progress,
        )
        return {
            "gemini_summary": gem_sum,
            "gemini_config_summary": sec.get("gemini_config_summary"),
            "gmail_summary": sec["gmail_summary"],
            "gchat_summary": sec["gchat_summary"],
            "output_rel_paths": list(sec["output_rel_paths"]),
        }

    def _depositSnapshotServices(
        self,
        account: str,
        snaps: Sequence[str],
        filt_set: Set[str],
        dry_run: bool,
        rep: Any,
    ) -> Tuple[List[Dict[str, Any]], List[str]]:
        """Classify services across snapshots and deposit Tier-1 manifests."""
        rows: List[Dict[str, Any]] = []
        rels: List[str] = []
        for snap_id in snaps:
            t_dir = self.paths.takeoutDir(account, snap_id)
            for svc in self.classifyServices(t_dir):
                if filt_set and not (
                    svc["stream"].lower() in filt_set
                    or svc["data_id"].lower() in filt_set
                    or svc["service_name"].lower() in filt_set
                ):
                    continue
                extra: Optional[Dict[str, Any]] = None
                if svc["data_id"] == "hangouts_chat":
                    extra = self._dedupGchatExtras(
                        svc["path"], account, snap_id, dry_run=dry_run
                    )
                man_rel = self._depositTier1Manifest(
                    account, snap_id, svc, dry_run=dry_run, extra=extra
                )
                if man_rel and not dry_run:
                    rels.append(man_rel)
                status = (
                    "tier1-staged"
                    if svc["recognized"]
                    else "unrecognized"
                )
                rows.append(
                    {
                        "snapshot_id": snap_id,
                        "service_name": svc["service_name"],
                        "data_id": svc["data_id"],
                        "stream": svc["stream"],
                        "tier": svc["tier"],
                        "recognized": svc["recognized"],
                        "file_count": svc["file_count"],
                        "total_bytes": svc["total_bytes"],
                        "status": "dry-run" if dry_run else status,
                        "manifest_rel_path": man_rel or "",
                        "details": extra or {},
                    }
                )
                if rep is not None:
                    rep.emitMessage(
                        "service",
                        f"{snap_id}: {svc['service_name']} -> {svc['stream']} ({svc['file_count']} files)",
                    )
        return rows, rels

    def extractDownloads(
        self,
        account: Optional[str] = None,
        downloads_dir: Optional[str | Path] = None,
        *,
        services_filter: Optional[Sequence[str]] = None,
        ingest_active: bool = True,
        compact_activity: bool = True,
        remove_original: bool = True,
        remove_archives: bool = False,
        skip_ingested: bool = True,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Unpack ~/Downloads Takeout archives and deposit Tier-1 artifacts."""
        eff_acct = self.resolveAccount(account)
        eff_dl = (
            Path(downloads_dir).expanduser().resolve()
            if downloads_dir is not None
            else (Path.home() / "Downloads").resolve()
        )
        rep = ProgressReporter.coerce(progress)
        groups = ArchiveImporter.discoverGroups(eff_dl)
        unpack_results: List[Dict[str, Any]] = []
        newly_unpacked: Set[str] = set()
        for grp in groups:
            u_res = self._unpackGroup(
                eff_acct, grp, dry_run=dry_run, remove_archives=remove_archives
            )
            unpack_results.append(u_res)
            if u_res["extracted_archives"]:
                newly_unpacked.add(u_res["snapshot_id"])
                if rep is not None:
                    rep.emitMessage(
                        "unpack",
                        f"Unpacked {len(u_res['extracted_archives'])} part(s) -> {u_res['snapshot_id']}",
                    )

        target_snaps = sorted(
            newly_unpacked if newly_unpacked else set(self.paths.snapshots(eff_acct))
        )
        active: Dict[str, Any] = {
            "gemini_summary": None,
            "gemini_config_summary": None,
            "gmail_summary": None,
            "gchat_summary": None,
            "output_rel_paths": [],
        }
        if ingest_active and target_snaps:
            active = self._runActiveStreams(
                eff_acct,
                newly_unpacked,
                compact_activity=compact_activity,
                remove_original=remove_original,
                skip_ingested=skip_ingested,
                dry_run=dry_run,
                progress=rep,
            )

        filt_set = {str(s).strip().lower() for s in (services_filter or ()) if str(s).strip()}
        svc_rows, man_rels = self._depositSnapshotServices(
            eff_acct, target_snaps, filt_set, dry_run=dry_run, rep=rep
        )
        all_rels = list(dict.fromkeys([*man_rels, *active["output_rel_paths"]]))
        return {
            "account": eff_acct,
            "downloads_dir": str(eff_dl),
            "dry_run": bool(dry_run),
            "archive_groups_found": len(groups),
            "unpack_results": unpack_results,
            "snapshots_scanned": target_snaps,
            "services": svc_rows,
            "gemini_summary": active["gemini_summary"],
            "gemini_config_summary": active.get("gemini_config_summary"),
            "gmail_summary": active["gmail_summary"],
            "gchat_summary": active["gchat_summary"],
            "output_rel_paths": all_rels,
        }

    @staticmethod
    def _formatBytes(num_bytes: int) -> str:
        """Format byte counts compactly as B, KB, MB, or GB."""
        val = float(max(0, int(num_bytes)))
        for unit in ("B", "KB", "MB", "GB"):
            if val < 1024.0 or unit == "GB":
                return f"{int(val)}{unit}" if unit == "B" else f"{val:.1f}{unit}"
            val /= 1024.0
        return f"{int(num_bytes)}B"

    @classmethod
    def formatSummary(cls, result: Mapping[str, Any], max_width: int = 80) -> str:
        """Render <=80-column per-service TextTable summary and Output lines."""
        tag = "[TAKEOUT DRY-RUN]" if result.get("dry_run") else "[TAKEOUT EXTRACT]"
        unpacked = sum(len(u["extracted_archives"]) for u in (result.get("unpack_results") or ()))
        lines: List[str] = [
            f"{tag} acct={result.get('account')} groups={result.get('archive_groups_found', 0)} "
            f"parts={unpacked} snaps={len(result.get('snapshots_scanned') or ())}"
        ]
        svcs = list(result.get("services") or ())
        if svcs:
            tbl = log.TextTable(
                [
                    {"key": "service", "label": "SERVICE", "width": 22, "align": "left"},
                    {"key": "stream", "label": "STREAM", "width": 13, "align": "left"},
                    {"key": "files", "label": "FILES", "width": 6, "align": "right"},
                    {"key": "size", "label": "SIZE", "width": 8, "align": "right"},
                    {"key": "status", "label": "STATUS", "width": max(12, max_width - 57), "align": "left"},
                ],
                title="Extracted Takeout Services",
                max_width=max_width,
            )
            table_rows = [
                {
                    "service": str(s["service_name"]),
                    "stream": str(s["stream"]),
                    "files": int(s["file_count"]),
                    "size": cls._formatBytes(int(s["total_bytes"])),
                    "status": str(s["status"]),
                }
                for s in svcs
            ]
            lines.append(tbl.render(table_rows))
        lines.extend(StreamRouter.formatLines(result))
        rels = list(result.get("output_rel_paths") or ())
        if len(rels) <= 20:
            lines.extend(f"  Output: {r}" for r in rels)
        else:
            samples = ", ".join([*rels[:3], rels[-1]])
            lines.append(
                f"  Output pattern: qs/data/stream_cas/<stream>/snapshots/*.json "
                f"({len(rels)} files; samples: {samples})"
            )
        return "\n".join(lines)

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register standalone takeout-extract parser flags."""
        p = sub.add_parser(
            "takeout",
            help="Unpack ~/Downloads Takeout archives across all 60 services.",
        )
        p.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p.add_argument("-d", "--downloads-dir", default=None, metavar="DIR")
        p.add_argument("--service", action="append", dest="services", default=None)
        p.add_argument("--no-ingest", action="store_true")
        p.add_argument("--remove-archives", action="store_true")
        p.add_argument("--keep-raw", action="store_true")
        p.add_argument("--reingest-all", action="store_true")
        p.add_argument("-q", "--quiet", action="store_true")
        p.add_argument("--dry-run", action="store_true")
        p.add_argument("--json", action="store_true", dest="as_json")
        return p

    @classmethod
    def runCli(
        cls,
        paths: Any,
        args: argparse.Namespace,
        progress: Any = None,
    ) -> int:
        """Execute TakeoutExtractor from CLI args and print summary or JSON."""
        as_json = bool(getattr(args, "as_json", False))
        quiet = bool(getattr(args, "quiet", False))
        eff_prog = (
            progress
            if progress is not None
            else (
                None
                if (as_json or quiet)
                else ProgressReporter.forStderr(stage="takeout-get", enabled=True)
            )
        )
        extractor = cls(paths=paths)
        res = extractor.extractDownloads(
            account=getattr(args, "account", None),
            downloads_dir=getattr(args, "downloads_dir", None),
            services_filter=getattr(args, "services", None),
            ingest_active=not bool(getattr(args, "no_ingest", False)),
            remove_original=not bool(getattr(args, "keep_raw", False)),
            remove_archives=bool(getattr(args, "remove_archives", False)),
            skip_ingested=not bool(getattr(args, "reingest_all", False)),
            dry_run=bool(getattr(args, "dry_run", False)),
            progress=eff_prog,
        )
        if as_json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(cls.formatSummary(res))
        return 0
