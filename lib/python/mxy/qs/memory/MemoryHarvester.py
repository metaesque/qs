"""Fault-tolerant Layer-A RECORDS_JSONL MEM and STORY corpus harvester."""

import argparse
import datetime
import json
from pathlib import Path
import re
import sys
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .MemoryStore import MemoryStore
from mxy import qs  # Paths
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs.takeout.gemini import catalog  # ChatCatalog, HeaderCache


class MemoryHarvester:
    """Scans QS chat and AudioX summary trees and upserts MEM/STORY records."""

    PART_ANALYSIS_RE = re.compile(r"^analysis_part_\d+_of_\d+\.md$", re.IGNORECASE)
    PART_SUMMARY_RE = re.compile(r"^summary_part_\d+_of_\d+\.md$", re.IGNORECASE)
    HEADER_YMD_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
    BARE_TURN_SRC_RE = re.compile(r"^(?:turn\s*|t)\d+\b", re.IGNORECASE)
    LAYER_B_STAMP_RE = re.compile(
        r"^\s*(?:[-*+]\s+)?(?:\*\*)?(?:layer_b_epoch|project_version)\s*:",
        re.IGNORECASE,
    )
    RECORDS_HDR_OPEN_RE = re.compile(
        r"^\s*(?:#{1,6}\s+)?(?:\*\*)?\[RECORDS_JSONL\](?:\*\*)?\s*$",
        re.IGNORECASE,
    )
    RECORDS_HDR_CLOSE_RE = re.compile(
        r"^\s*(?:#{1,6}\s+)?(?:\*\*)?\[/RECORDS_JSONL\](?:\*\*)?\s*$",
        re.IGNORECASE,
    )

    def __init__(
        self,
        paths: Optional[Any] = None,
        store: Optional[Any] = None,
        clock_fn: Optional[Callable[[], str]] = None,
        *,
        clockFn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind Paths, target MemoryStore, and optional ISO-8601 UTC clock."""
        self.paths = paths if paths is not None else qs.Paths()
        eff_clock = clockFn or clock_fn
        self.store = (
            store
            if store is not None
            else MemoryStore(paths=self.paths, clockFn=eff_clock)
        )

    def _loadChatDates(self) -> Dict[str, str]:
        """Load warm cached chat_id -> YYYY-MM-DD map across local accounts."""
        accounts = catalog.ChatCatalog.discoverAccounts(self.paths)
        if not accounts:
            return {}
        date_by_cid: Dict[str, str] = {}
        for hdr in catalog.HeaderCache.loadHeaders(
            self.paths, accounts, dedup_cross_account=True
        ):
            cid = str(hdr.get("chat_id") or "").strip().lower()
            ymd = str(hdr.get("date_ymd") or hdr.get("first_date_ymd") or "").strip()
            if cid and ymd and ymd != "0000-00-00":
                date_by_cid[cid] = ymd
        return date_by_cid

    @classmethod
    def _isValidRegularMd(cls, cand: Path) -> bool:
        """Return True when cand is a non-symlink regular file with content."""
        try:
            return not cand.is_symlink() and cand.is_file() and cand.stat().st_size > 0
        except OSError:
            return False

    @classmethod
    def _isLayerB1Brief(cls, md_path: Path) -> bool:
        """Return True when summary.md is a zero-JSONL Layer-B1 human brief."""
        try:
            text = md_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return False
        if "[RECORDS_JSONL]" in text.upper():
            return False
        return any(cls.LAYER_B_STAMP_RE.match(ln) for ln in text.splitlines()[ : 40])

    @classmethod
    def _selectDirLayerAFiles(cls, item_dir: Path) -> Tuple[str, List[Path]]:
        """Select analysis.md or analysis parts first, then legacy summary files."""
        ana_file = item_dir / "analysis.md"
        if cls._isValidRegularMd(ana_file):
            return "full", [ana_file]
        entries = sorted(item_dir.iterdir(), key=lambda p: p.name)
        ana_parts = [
            p
            for p in entries
            if cls.PART_ANALYSIS_RE.match(p.name) and cls._isValidRegularMd(p)
        ]
        if ana_parts:
            return "part", ana_parts
        sum_parts = [
            p
            for p in entries
            if cls.PART_SUMMARY_RE.match(p.name) and cls._isValidRegularMd(p)
        ]
        sum_file = item_dir / "summary.md"
        if cls._isValidRegularMd(sum_file):
            if sum_parts and cls._isLayerB1Brief(sum_file):
                return "part", sum_parts
            return "full", [sum_file]
        return ("part", sum_parts) if sum_parts else ("none", [])

    def _collectChatTargets(self, seen_paths: Set[Path]) -> List[Dict[str, Any]]:
        """Discover QS chat analysis.md files first with legacy summary fallback."""
        targets: List[Dict[str, Any]] = []
        qs_analysis = self.paths.analysisRootDir()
        if not qs_analysis.is_dir():
            return targets
        for child in sorted(qs_analysis.iterdir(), key=lambda p: p.name):
            if not child.is_dir() or child.name.startswith((".", "_")):
                continue
            cid = child.name.lower()
            kind, chosen = self._selectDirLayerAFiles(child)
            stream = "chat" if kind == "full" else "chat_part"
            for f_path in chosen:
                seen_paths.add(f_path.resolve())
                targets.append(
                    {
                        "path": f_path,
                        "rel_path": self.paths.lexicalRel(f_path),
                        "stream": stream,
                        "chat_id": cid,
                    }
                )
        return targets

    @staticmethod
    def _iterValidExtFiles(scan_base: Path, pattern: str) -> List[Path]:
        """Return sorted non-archived files matching pattern under scan_base."""
        out: List[Path] = []
        for cand in sorted(scan_base.rglob(pattern)):
            rel_parts = cand.relative_to(scan_base).parts
            if any(p.startswith(".") or p == "_legacy_archive" for p in rel_parts):
                continue
            if cand.is_file():
                out.append(cand)
        return out

    def _collectExtTargets(
        self, root_dir: Path, seen_paths: Set[Path]
    ) -> List[Dict[str, Any]]:
        """Discover AudioX analysis.md and part files first with summary fallback."""
        scan_base = root_dir / "data" if (root_dir / "data").is_dir() else root_dir
        qs_analysis = self.paths.analysisRootDir().resolve()
        if not scan_base.is_dir() or scan_base.resolve() == qs_analysis:
            return []

        cand_dirs: Set[Path] = set()
        for md_file in self._iterValidExtFiles(scan_base, "*.md"):
            name = md_file.name
            if (
                name in ("analysis.md", "summary.md")
                or self.PART_ANALYSIS_RE.match(name)
                or self.PART_SUMMARY_RE.match(name)
            ):
                cand_dirs.add(md_file.parent)

        targets: List[Dict[str, Any]] = []
        ordered_dirs = sorted(
            cand_dirs, key=lambda d: d.relative_to(scan_base).as_posix()
        )
        for item_dir in ordered_dirs:
            kind, chosen = self._selectDirLayerAFiles(item_dir)
            stream = "audiox" if kind == "full" else "audiox_part"
            for f_path in chosen:
                resolved = f_path.resolve()
                if resolved in seen_paths:
                    continue
                seen_paths.add(resolved)
                targets.append(
                    {
                        "path": f_path,
                        "rel_path": self.paths.lexicalRel(f_path),
                        "stream": stream,
                        "chat_id": "",
                    }
                )
        return targets

    def discoverTargets(
        self,
        extra_roots: Optional[Sequence[str | Path]] = None,
        include_default_audiox: bool = True,
    ) -> List[Dict[str, Any]]:
        """Discover QS chat summary files and external AudioX summary paths."""
        seen_paths: Set[Path] = set()
        targets = self._collectChatTargets(seen_paths)

        ext_candidates: List[Path] = []
        if include_default_audiox:
            ext_candidates.append(self.paths.projects_root / "audio")
        for raw_ext in extra_roots or ():
            if raw_ext and str(raw_ext).strip():
                ext_candidates.append(Path(raw_ext).expanduser().resolve())

        seen_roots: Set[Path] = set()
        for ext_root in ext_candidates:
            resolved_root = ext_root.resolve()
            if resolved_root in seen_roots:
                continue
            seen_roots.add(resolved_root)
            targets.extend(self._collectExtTargets(resolved_root, seen_paths))
        return targets

    @classmethod
    def inferProvenance(
        cls,
        target: Mapping[str, Any],
        markdown_text: str,
        chat_dates: Optional[Mapping[str, str]] = None,
    ) -> Tuple[str, str]:
        """Resolve default (source_ref, recorded_at) for one summary target."""
        stream = str(target.get("stream") or "")
        cid = str(target.get("chat_id") or "").strip().lower()
        rel_path = str(target.get("rel_path") or "")
        file_path = Path(target["path"])

        if stream == "chat" and cid:
            source_ref = f"@chat:{cid}"
        elif stream == "chat_part" and cid:
            source_ref = f"@chat:{cid}#{file_path.stem}"
        else:
            source_ref = rel_path

        recorded_at = ""
        if cid and chat_dates and chat_dates.get(cid):
            recorded_at = str(chat_dates[cid])
        if not recorded_at:
            head_lines = "\n".join(markdown_text.splitlines()[ : 25])
            m_ymd = cls.HEADER_YMD_RE.search(head_lines)
            if m_ymd:
                recorded_at = m_ymd.group(1)
        if not recorded_at and file_path.exists():
            recorded_at = datetime.datetime.fromtimestamp(
                file_path.stat().st_mtime, tz=datetime.timezone.utc
            ).strftime("%Y-%m-%d")
        return source_ref, recorded_at

    @classmethod
    def _normalizeSourceRef(cls, raw_src: str, default_source_ref: str) -> str:
        """Preserve @chat:id prefix when a record cites a bare Turn number."""
        cleaned = str(raw_src or "").strip()
        if not cleaned:
            return default_source_ref
        if default_source_ref.startswith("@chat:") and "@chat:" not in cleaned:
            base_chat = default_source_ref.split("#", 1)[0]
            if cls.BARE_TURN_SRC_RE.match(cleaned):
                return f"{base_chat} @ {cleaned}"
        return cleaned

    @classmethod
    def harvestMd(
        cls,
        markdown_text: str,
        default_source_ref: str = "",
        default_recorded_at: str = "",
    ) -> Dict[str, Any]:
        """Parse RECORDS_JSONL blocks tolerantly into validated MEM/STORY rows."""
        store_cls = MemoryStore
        in_block = False
        extracted: List[Dict[str, Any]] = []
        rejected_count = 0
        malformed_count = 0
        ignored_kind_count = 0

        for raw_line in str(markdown_text or "").splitlines():
            if store_cls.RECORDS_OPEN_RE.match(raw_line) or cls.RECORDS_HDR_OPEN_RE.match(raw_line):
                in_block = True
                continue
            if store_cls.RECORDS_CLOSE_RE.match(raw_line) or cls.RECORDS_HDR_CLOSE_RE.match(raw_line):
                in_block = False
                continue
            if not in_block:
                continue
            clean = raw_line.strip()
            if not clean or clean.startswith("#") or clean.startswith("\x60\x60\x60"):
                continue
            if store_cls.DO_NOT_INGEST_RE.search(clean):
                rejected_count += 1
                continue
            if not clean.startswith("{"):
                malformed_count += 1
                continue
            try:
                obj = json.loads(clean)
            except json.JSONDecodeError:
                malformed_count += 1
                continue
            if not isinstance(obj, Mapping):
                malformed_count += 1
                continue

            inferred_kind = (
                str(obj.get("kind") or ("STORY" if obj.get("story_slug") else ""))
                .strip()
                .upper()
            )
            if inferred_kind not in store_cls.VALID_KINDS:
                ignored_kind_count += 1
                continue

            prepared = dict(obj)
            raw_src = str(
                prepared.get("source_ref") or prepared.get("source") or ""
            ).strip()
            prepared["source_ref"] = cls._normalizeSourceRef(
                raw_src, default_source_ref
            )
            try:
                rec = store_cls.validateRecord(
                    prepared,
                    default_recorded_at=default_recorded_at,
                    default_source_ref=default_source_ref,
                )
                extracted.append(rec)
            except ValueError:
                rejected_count += 1

        return {
            "records": extracted,
            "extracted_count": len(extracted),
            "rejected_count": rejected_count,
            "malformed_count": malformed_count,
            "ignored_kind_count": ignored_kind_count,
        }

    @classmethod
    def dedupRecords(
        cls, records: Sequence[Mapping[str, Any]]
    ) -> Tuple[List[Dict[str, Any]], int]:
        """Deduplicate MEM by (scope, slug) and STORY by (slug, source_ref)."""
        deduped: List[Dict[str, Any]] = []
        index_by_key: Dict[Tuple[str, ...], int] = {}
        duplicates = 0

        for raw_rec in records:
            rec = dict(raw_rec)
            kind = str(rec.get("kind") or "MEM")
            slug = str(rec.get("slug") or "")
            key: Tuple[str, ...] = (
                ("STORY", slug, str(rec.get("source_ref") or rec.get("summary") or ""))
                if kind == "STORY"
                else ("MEM", str(rec.get("scope") or "user"), slug)
            )
            if key not in index_by_key:
                index_by_key[key] = len(deduped)
                deduped.append(rec)
                continue

            duplicates += 1
            pos = index_by_key[key]
            prev = deduped[pos]
            merged = dict(rec)
            for keep_field in ("details", "recorded_at", "supersedes", "source_ref"):
                if not merged.get(keep_field) and prev.get(keep_field):
                    merged[keep_field] = prev[keep_field]
            if (
                prev.get("privacy_tier", "private") == "private"
                and "privacy_tier" not in raw_rec
            ):
                merged["privacy_tier"] = "private"
            deduped[pos] = merged
        return deduped, duplicates

    def _scanTargets(
        self,
        targets: Sequence[Mapping[str, Any]],
        chat_dates: Mapping[str, str],
    ) -> Dict[str, Any]:
        """Read and parse discovered summary targets into raw record counters."""
        raw_records: List[Dict[str, Any]] = []
        rejected_total = 0
        malformed_total = 0
        ignored_total = 0
        chat_files = 0
        audiox_files = 0

        for tgt in targets:
            f_path = Path(tgt["path"])
            try:
                text = f_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if str(tgt["stream"]).startswith("chat"):
                chat_files += 1
            else:
                audiox_files += 1
            src_ref, rec_at = self.inferProvenance(tgt, text, chat_dates)
            parsed = self.harvestMd(
                text, default_source_ref=src_ref, default_recorded_at=rec_at
            )
            raw_records.extend(parsed["records"])
            rejected_total += parsed["rejected_count"]
            malformed_total += parsed["malformed_count"]
            ignored_total += parsed["ignored_kind_count"]

        return {
            "raw_records": raw_records,
            "rejected": rejected_total,
            "malformed": malformed_total,
            "ignored": ignored_total,
            "chat_files": chat_files,
            "audiox_files": audiox_files,
        }

    def harvestCorpus(
        self,
        extra_roots: Optional[Sequence[str | Path]] = None,
        include_default_audiox: bool = True,
        dry_run: bool = False,
        compile_markdown: bool = True,
        output_path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Scan QS and AudioX summaries, deduplicate rows, and update store."""
        chat_dates = self._loadChatDates()
        targets = self.discoverTargets(
            extra_roots=extra_roots,
            include_default_audiox=include_default_audiox,
        )
        scan = self._scanTargets(targets, chat_dates)
        raw_records = scan["raw_records"]
        deduped, dedup_count = self.dedupRecords(raw_records)
        upsert_meta = {"added": 0, "updated": 0, "unchanged": 0, "total": 0}
        output_rels: List[str] = []

        if not dry_run:
            if deduped:
                up = self.store.upsertRecords(deduped)
                upsert_meta = {
                    "added": up["added"],
                    "updated": up["updated"],
                    "unchanged": up["unchanged"],
                    "total": up["total"],
                }
            if compile_markdown:
                comp = self.store.compileStore(
                    scan_corpus=False, output_path=output_path
                )
                upsert_meta["total"] = comp["upsert"]["total"]
                output_rels = list(comp["output_rel_paths"])
            elif deduped:
                output_rels = [self.paths.lexicalRel(self.paths.memoriesPath())]

        persisted = self.store.loadRecords() if not dry_run else deduped
        report: Dict[str, Any] = {
            "dry_run": bool(dry_run),
            "scanned_files": scan["chat_files"] + scan["audiox_files"],
            "chat_summary_files": scan["chat_files"],
            "audiox_summary_files": scan["audiox_files"],
            "raw_extracted_count": len(raw_records),
            "deduplicated_count": dedup_count,
            "harvested_count": len(deduped),
            "rejected_count": scan["rejected"],
            "malformed_count": scan["malformed"],
            "ignored_kind_count": scan["ignored"],
            "upsert": upsert_meta,
            "mem_count": sum(1 for r in persisted if r.get("kind") == "MEM"),
            "story_count": sum(1 for r in persisted if r.get("kind") == "STORY"),
            "output_rel_paths": output_rels,
        }
        if dry_run and output_path is not None:
            resolved_out = Path(output_path).expanduser().resolve()
            workspace.AtomicFileWriter.write_text_atomic(
                resolved_out,
                json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            )
            report["output_rel_paths"] = [self.paths.lexicalRel(resolved_out)]
        return report

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register the zero-CWD harvest-memories subcommand on qs_takeout.py."""
        p_harv = sub.add_parser(
            "harvest-memories",
            help="Harvest deduplicated MEM and STORY records from analysis.md and summary.md trees.",
        )
        p_harv.add_argument(
            "--audiox-dir",
            action="append",
            dest="audiox_dirs",
            default=None,
            metavar="DIR",
            help="Optional external AudioX directory containing analysis.md or summary.md files.",
        )
        p_harv.add_argument(
            "--no-default-audiox",
            action="store_true",
            help="Skip scanning the sibling audio/data directory by default.",
        )
        p_harv.add_argument("--dry-run", action="store_true")
        p_harv.add_argument("-o", "--output", default=None, metavar="PATH")
        p_harv.add_argument("--json", action="store_true", dest="as_json")
        return p_harv

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute harvest-memories CLI subcommand and emit Output receipts."""
        out_path = (
            Path(args.output).expanduser().resolve()
            if getattr(args, "output", None)
            else None
        )
        try:
            harvester = cls(paths=paths)
            res = harvester.harvestCorpus(
                extra_roots=getattr(args, "audiox_dirs", None),
                include_default_audiox=not bool(
                    getattr(args, "no_default_audiox", False)
                ),
                dry_run=bool(getattr(args, "dry_run", False)),
                output_path=out_path,
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

        if getattr(args, "as_json", False):
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0

        tag = (
            "[HARVEST-MEMORIES DRY-RUN]"
            if res["dry_run"]
            else "[HARVEST-MEMORIES]"
        )
        print(
            f"{tag} Scanned={res['scanned_files']} (chat={res['chat_summary_files']}, "
            f"audiox={res['audiox_summary_files']}) | Harvested={res['harvested_count']} "
            f"(dedup={res['deduplicated_count']}, rejected={res['rejected_count']}, "
            f"malformed={res['malformed_count']}) | Total={res['upsert']['total']} "
            f"(MEM={res['mem_count']}, STORY={res['story_count']})"
        )
        for rel in res["output_rel_paths"]:
            print(f"  Output: {rel}")
        return 0


def _bind_harvester_aliases() -> None:
    """Bind legacy snake_case method wrappers onto MemoryHarvester."""
    for alias, target in (
        ("discover_summary_targets", "discoverTargets"),
        ("infer_target_provenance", "inferProvenance"),
        ("harvest_markdown", "harvestMd"),
        ("deduplicate_records", "dedupRecords"),
        ("harvest_corpus", "harvestCorpus"),
        ("configure_subparser", "configureParser"),
        ("run_cli", "runCli"),
        ("_load_chat_date_map", "_loadChatDates"),
        ("_collect_external_targets", "_collectExtTargets"),
        ("_normalize_provenance_source", "_normalizeSourceRef"),
    ):
        setattr(MemoryHarvester, alias, getattr(MemoryHarvester, target))


_bind_harvester_aliases()
