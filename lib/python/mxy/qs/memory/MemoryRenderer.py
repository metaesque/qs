"""Layer-A summary scanner and zero-backtick Markdown renderer for MemoryStore."""

import argparse
import datetime
import json
from pathlib import Path
import re
import sys
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import privacy  # SensitivityClassifier


class MemoryRenderer:
    """Extracts RECORDS_JSONL rows and renders MEMORY.md and STORIES_INDEX.md."""

    VALID_KINDS = ("MEM", "STORY")
    VALID_SCOPES = ("user", "workspace", "project")
    VALID_CATEGORIES = (
        "notation",
        "preference",
        "mental_model",
        "biography",
        "relationship",
        "architecture",
    )
    RECORDS_OPEN_RE = re.compile(
        r"^\s*(?:#{1,6}\s+)?(?:\*\*)?\[RECORDS_JSONL\](?:\*\*)?\s*$",
        re.IGNORECASE,
    )
    RECORDS_CLOSE_RE = re.compile(
        r"^\s*(?:#{1,6}\s+)?(?:\*\*)?\[/RECORDS_JSONL\](?:\*\*)?\s*$",
        re.IGNORECASE,
    )
    PART_ANALYSIS_RE = re.compile(r"^analysis_part_\d+_of_\d+\.md$", re.IGNORECASE)
    PART_SUMMARY_RE = re.compile(r"^summary_part_\d+_of_\d+\.md$", re.IGNORECASE)
    LAYER_B_STAMP_RE = re.compile(
        r"^\s*(?:[-*+]\s+)?(?:\*\*)?(?:layer_b_epoch|project_version)\s*:",
        re.IGNORECASE,
    )

    @classmethod
    def cleanText(cls, raw_text: Any) -> str:
        """Strip inline backticks, em/en-dashes, and normalize founder names."""
        text = str(raw_text or "").replace("`", "")
        text = text.replace("\u2014", " - ").replace("\u2013", "-")
        text = re.sub(r"\bWade\s+Martin\s+Holst\b", "Wade Holst", text)
        text = re.sub(r"\bPaige\s+Fletcher\b", "Paige Holst", text)
        return " ".join(text.split()).strip()

    @classmethod
    def extractSummary(
        cls,
        markdown_text: str,
        default_source_ref: str = "",
        default_recorded_at: str = "",
        validator_fn: Optional[Callable[..., Dict[str, Any]]] = None,
    ) -> Tuple[List[Dict[str, Any]], int]:
        """Extract MEM and STORY lines from 9-Kind RECORDS_JSONL blocks."""
        if validator_fn is None:
            from .MemoryStore import MemoryStore

            validate = MemoryStore.validateRecord
        else:
            validate = validator_fn
        in_block = False
        extracted: List[Dict[str, Any]] = []
        rejected = 0
        for raw_line in str(markdown_text or "").splitlines():
            if cls.RECORDS_OPEN_RE.match(raw_line):
                in_block = True
                continue
            if cls.RECORDS_CLOSE_RE.match(raw_line):
                in_block = False
                continue
            if not in_block:
                continue
            clean = raw_line.strip()
            if not clean or clean.startswith("#") or clean.startswith("\x60\x60\x60"):
                continue
            if not clean.startswith("{"):
                continue
            try:
                obj = json.loads(clean)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, Mapping):
                continue
            kind = (
                str(obj.get("kind") or ("STORY" if obj.get("story_slug") else ""))
                .strip()
                .upper()
            )
            if kind not in cls.VALID_KINDS:
                continue
            prepared = dict(obj)
            if not prepared.get("source_ref") and prepared.get("source"):
                prepared["source_ref"] = str(prepared["source"]).strip()
            try:
                rec = validate(
                    prepared,
                    default_recorded_at=default_recorded_at,
                    default_source_ref=default_source_ref,
                )
                extracted.append(rec)
            except ValueError:
                rejected += 1
        return extracted, rejected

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
    def _selectDirLayerAFiles(cls, item_dir: Path) -> List[Path]:
        """Select analysis.md or analysis parts first, then legacy summary files."""
        ana_p = item_dir / "analysis.md"
        if cls._isValidRegularMd(ana_p):
            return [ana_p]
        entries = sorted(item_dir.iterdir(), key=lambda p: p.name)
        ana_parts = [
            p
            for p in entries
            if cls.PART_ANALYSIS_RE.match(p.name) and cls._isValidRegularMd(p)
        ]
        if ana_parts:
            return ana_parts
        sum_parts = [
            p
            for p in entries
            if cls.PART_SUMMARY_RE.match(p.name) and cls._isValidRegularMd(p)
        ]
        sum_p = item_dir / "summary.md"
        if cls._isValidRegularMd(sum_p):
            if sum_parts and cls._isLayerB1Brief(sum_p):
                return sum_parts
            return [sum_p]
        return sum_parts

    @classmethod
    def _collectChatLayerAFiles(cls, qs_analysis: Path) -> List[Path]:
        """Collect per-chat analysis.md or part files with legacy summary fallback."""
        if not qs_analysis.is_dir():
            return []
        found: List[Path] = []
        for child in sorted(qs_analysis.iterdir(), key=lambda p: p.name):
            if not child.is_dir() or child.name.startswith((".", "_")):
                continue
            found.extend(cls._selectDirLayerAFiles(child))
        return found

    @classmethod
    def _collectAudioxLayerAFiles(
        cls, audiox_data: Path, qs_analysis: Path
    ) -> List[Path]:
        """Collect AudioX analysis.md or part files first with summary fallback."""
        if not audiox_data.is_dir() or audiox_data.resolve() == qs_analysis.resolve():
            return []
        cand_dirs: Set[Path] = set()
        for cand in sorted(audiox_data.rglob("*.md")):
            rel_parts = cand.relative_to(audiox_data).parts
            if any(p.startswith(".") or p == "_legacy_archive" for p in rel_parts):
                continue
            name = cand.name
            if (
                name in ("analysis.md", "summary.md")
                or cls.PART_ANALYSIS_RE.match(name)
                or cls.PART_SUMMARY_RE.match(name)
            ):
                cand_dirs.add(cand.parent)

        found: List[Path] = []
        ordered_dirs = sorted(
            cand_dirs, key=lambda d: d.relative_to(audiox_data).as_posix()
        )
        for item_dir in ordered_dirs:
            found.extend(cls._selectDirLayerAFiles(item_dir))
        return found

    @classmethod
    def scanSummaries(
        cls,
        paths: Any,
        audiox_root: Optional[Path] = None,
        validator_fn: Optional[Callable[..., Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Read-only scan QS and AudioX analysis.md/summary.md trees for MEM/STORY."""
        qs_analysis = paths.analysisRootDir()
        summary_files = cls._collectChatLayerAFiles(qs_analysis)

        eff_audiox = (
            Path(audiox_root).expanduser().resolve()
            if audiox_root is not None
            else (paths.projects_root / "audio")
        )
        audiox_data = (
            eff_audiox / "data" if (eff_audiox / "data").is_dir() else eff_audiox
        )
        summary_files.extend(cls._collectAudioxLayerAFiles(audiox_data, qs_analysis))

        discovered: List[Dict[str, Any]] = []
        rejected_total = 0
        for sum_path in summary_files:
            rel_ref = paths.lexicalRel(sum_path)
            mtime_ymd = datetime.datetime.fromtimestamp(
                sum_path.stat().st_mtime, tz=datetime.timezone.utc
            ).strftime("%Y-%m-%d")
            recs, rej = cls.extractSummary(
                sum_path.read_text(encoding="utf-8", errors="replace"),
                default_source_ref=rel_ref,
                default_recorded_at=mtime_ymd,
                validator_fn=validator_fn,
            )
            discovered.extend(recs)
            rejected_total += rej

        return {
            "scanned_files": len(summary_files),
            "extracted_records": discovered,
            "extracted_count": len(discovered),
            "rejected_count": rejected_total,
        }

    @classmethod
    def _filterByPrivacy(
        cls,
        records: Sequence[Mapping[str, Any]],
        max_tier: str,
        classifier: Optional[Any] = None,
    ) -> List[Mapping[str, Any]]:
        """Exclude tainted or over-tier MEM/STORY records for non-root renders."""
        clf_cls = privacy.SensitivityClassifier
        eff_max = clf_cls.normalizeFilter(max_tier)
        if eff_max == clf_cls.FILTER_ALL:
            return list(records)
        clf = classifier if classifier is not None else clf_cls()
        kept: List[Mapping[str, Any]] = []
        for rec in records:
            ev = {
                "title": str(rec.get("slug") or rec.get("story_slug") or ""),
                "summary": str(rec.get("summary") or ""),
                "text_body": str(rec.get("details") or ""),
                "privacy_tier": str(rec.get("privacy_tier") or ""),
                "facets": rec.get("facets"),
            }
            verdict = clf.classify(
                ev, stream="memory", scope=str(rec.get("scope") or "")
            )
            if clf.isAllowed(verdict["tier"], eff_max):
                kept.append(rec)
        return kept

    @classmethod
    def renderMemoryMd(
        cls,
        records: Sequence[Mapping[str, Any]],
        *,
        max_tier: str = privacy.SensitivityClassifier.TIER_CONFIDENTIAL,
        classifier: Optional[Any] = None,
    ) -> str:
        """Render zero-backtick MEMORY.md grouped by scope and category."""
        safe_records = cls._filterByPrivacy(records, max_tier, classifier=classifier)
        mem_items = [
            r
            for r in safe_records
            if str(r.get("kind")) == "MEM" and not bool(r.get("archived", False))
        ]
        superseded_slugs = {
            str(r.get("supersedes")).strip()
            for r in mem_items
            if str(r.get("supersedes") or "").strip()
        }
        active = [r for r in mem_items if str(r.get("slug")) not in superseded_slugs]
        superseded = [r for r in mem_items if str(r.get("slug")) in superseded_slugs]

        lines: List[str] = [
            "# MetaClaw Durable Memory Index",
            "",
            (
                f"Active MEM records: {len(active)} | "
                f"Superseded MEM records: {len(superseded)} | "
                "Zero inline backticks enforced."
            ),
            "",
        ]
        for scope in cls.VALID_SCOPES:
            scoped = [r for r in active if r.get("scope") == scope]
            if not scoped:
                continue
            lines.append(f"## Scope: {scope}")
            lines.append("")
            for cat in cls.VALID_CATEGORIES:
                cat_items = sorted(
                    (r for r in scoped if r.get("category") == cat),
                    key=lambda item: str(item.get("slug") or ""),
                )
                if not cat_items:
                    continue
                lines.append(f"### Category: {cat}")
                lines.append("")
                for item in cat_items:
                    lines.append(cls._formatMemBullet(item))
                lines.append("")

        if superseded:
            lines.append("## Superseded Memories")
            lines.append("")
            for item in sorted(superseded, key=lambda r: str(r.get("slug") or "")):
                slug = cls.cleanText(item.get("slug"))
                summary = cls.cleanText(item.get("summary"))
                src = cls.cleanText(item.get("source_ref"))
                src_sfx = f" ({src})" if src else ""
                lines.append(f"- **{slug}:** {summary}{src_sfx}")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    @classmethod
    def _formatMemBullet(cls, item: Mapping[str, Any]) -> str:
        """Format one active MEM record line with metadata suffix."""
        slug = cls.cleanText(item.get("slug"))
        summary = cls.cleanText(item.get("summary"))
        details = cls.cleanText(item.get("details"))
        src = cls.cleanText(item.get("source_ref"))
        rec_at = cls.cleanText(item.get("recorded_at"))
        sup = cls.cleanText(item.get("supersedes"))
        meta_parts = [
            p for p in (rec_at, src, f"supersedes {sup}" if sup else "") if p
        ]
        meta_sfx = f" ({'; '.join(meta_parts)})" if meta_parts else ""
        detail_sfx = f" Details: {details}" if details else ""
        return f"- **{slug}:** {summary}{detail_sfx}{meta_sfx}"

    @classmethod
    def renderStoriesMd(
        cls,
        records: Sequence[Mapping[str, Any]],
        *,
        max_tier: str = privacy.SensitivityClassifier.TIER_CONFIDENTIAL,
        classifier: Optional[Any] = None,
    ) -> str:
        """Render chronological STORIES_INDEX.md grouped by story_slug."""
        safe_records = cls._filterByPrivacy(records, max_tier, classifier=classifier)
        stories = [
            r
            for r in safe_records
            if str(r.get("kind")) == "STORY" and not bool(r.get("archived", False))
        ]
        by_slug: Dict[str, List[Mapping[str, Any]]] = {}
        for item in stories:
            slug = str(item.get("slug") or item.get("story_slug") or "")
            by_slug.setdefault(slug, []).append(item)

        ordered_groups: List[Tuple[str, List[Mapping[str, Any]]]] = []
        for slug, items in by_slug.items():
            sorted_items = sorted(
                items,
                key=lambda r: (
                    str(r.get("recorded_at") or "9999"),
                    str(r.get("source_ref") or ""),
                ),
            )
            ordered_groups.append((slug, sorted_items))
        ordered_groups.sort(
            key=lambda pair: (str(pair[1][0].get("recorded_at") or "9999"), pair[0])
        )

        lines: List[str] = [
            "# MetaClaw Story Weaver Index",
            "",
            (
                f"Unique recurring stories: {len(ordered_groups)} | "
                f"Total tellings indexed: {len(stories)}"
            ),
            "",
        ]
        for slug, items in ordered_groups:
            lead = items[0]
            cat = cls.cleanText(lead.get("category") or "biography")
            scope = cls.cleanText(lead.get("scope") or "user")
            clean_slug = cls.cleanText(slug)
            lines.append(
                f"## {clean_slug} ({len(items)} telling(s), {scope}/{cat})"
            )
            lines.append("")
            for entry in items:
                rec_at = cls.cleanText(entry.get("recorded_at") or "undated")
                src = cls.cleanText(entry.get("source_ref") or "unspecified")
                summary = cls.cleanText(entry.get("summary"))
                details = cls.cleanText(entry.get("details"))
                detail_sfx = f" Details: {details}" if details else ""
                lines.append(f"- **[{rec_at} | {src}]:** {summary}{detail_sfx}")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    @classmethod
    def buildStoreParser(
        cls, sub: Any, store_cls: Any
    ) -> argparse.ArgumentParser:
        """Register the zero-CWD memory subcommand on qs_takeout.py."""
        p_mem = sub.add_parser(
            "memory",
            help="Compile, add, archive, and query durable MEM and STORY records.",
        )
        p_mem.add_argument(
            "--compile",
            action="store_true",
            dest="do_compile",
            help="Scan Layer-A analysis.md and summary.md files and compile MEMORY.md.",
        )
        p_mem.add_argument("--add", default=None, metavar="JSON_OR_SUMMARY")
        p_mem.add_argument("--archive", default=None, metavar="SLUG")
        p_mem.add_argument("--search", default=None, metavar="REGEX")
        p_mem.add_argument(
            "--story", nargs="?", const="*", default=None, metavar="STORY_SLUG"
        )
        p_mem.add_argument("--kind", choices=store_cls.VALID_KINDS, default=None)
        p_mem.add_argument(
            "--scope", choices=store_cls.VALID_SCOPES, default="user"
        )
        p_mem.add_argument(
            "--category", choices=store_cls.VALID_CATEGORIES, default=None
        )
        p_mem.add_argument(
            "--privacy-tier",
            choices=store_cls.VALID_PRIVACY_TIERS,
            default=None,
        )
        p_mem.add_argument("--include-archived", action="store_true")
        p_mem.add_argument("--slug", default=None, metavar="SLUG")
        p_mem.add_argument("--details", default="", metavar="TEXT")
        p_mem.add_argument("--source-ref", default="cli", metavar="REF")
        p_mem.add_argument("--recorded-at", default="", metavar="ISO")
        p_mem.add_argument("--supersedes", default="", metavar="SLUG")
        p_mem.add_argument("-o", "--output", default=None, metavar="PATH")
        p_mem.add_argument("--json", action="store_true", dest="as_json")
        return p_mem

    @classmethod
    def _runStoreArchive(
        cls, store: Any, args: argparse.Namespace, out_path: Optional[Path]
    ) -> int:
        """Execute --archive CLI mutation with recompile and Output receipts."""
        arch_res = store.archiveRecord(args.archive, kind=args.kind)
        comp_res = store.compileStore(
            scan_corpus=bool(args.do_compile), output_path=out_path
        )
        payload = {**comp_res, "archive": arch_res}
        if args.as_json:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
            return 0
        print(
            f"[MEMORY ARCHIVE] Slug={arch_res['slug']} "
            f"Matched={arch_res['matched']} Updated={arch_res['updated']}"
        )
        for rel in comp_res["output_rel_paths"]:
            print(f"  Output: {rel}")
        return 0

    @classmethod
    def _runStoreAdd(
        cls,
        store_cls: Any,
        store: Any,
        args: argparse.Namespace,
        out_path: Optional[Path],
    ) -> int:
        """Execute --add CLI mutation with recompile and Output receipts."""
        if getattr(args, "archive", None):
            return cls._runStoreArchive(store, args, out_path)
        raw_add = str(args.add).strip()
        if raw_add.startswith(("{", "[")):
            incoming = store_cls.parsePayload(
                raw_add, default_source_ref=args.source_ref
            )
            if getattr(args, "privacy_tier", None):
                for item in incoming:
                    item["privacy_tier"] = args.privacy_tier
        else:
            eff_kind = args.kind or ("STORY" if args.story is not None else "MEM")
            eff_slug = args.slug or (
                args.story if args.story not in (None, "*") else ""
            )
            def_cat = "biography" if eff_kind == "STORY" else "preference"
            incoming = [
                {
                    "kind": eff_kind,
                    "scope": args.scope,
                    "category": args.category or def_cat,
                    "slug": eff_slug,
                    "summary": raw_add,
                    "details": args.details,
                    "source_ref": args.source_ref,
                    "recorded_at": args.recorded_at,
                    "supersedes": args.supersedes,
                    "privacy_tier": getattr(args, "privacy_tier", None)
                    or "private",
                }
            ]
        up_res = store.upsertRecords(incoming, default_source_ref=args.source_ref)
        comp_res = store.compileStore(
            scan_corpus=bool(args.do_compile), output_path=out_path
        )
        added_up = {k: v for k, v in up_res.items() if k != "jsonl_path"}
        if args.as_json:
            print(
                json.dumps(
                    {**comp_res, "added_upsert": added_up},
                    indent=2,
                    ensure_ascii=False,
                )
            )
            return 0
        print(
            f"[MEMORY ADD] Added={up_res['added']} Updated={up_res['updated']} "
            f"Total={comp_res['upsert']['total']} "
            f"(MEM={comp_res['mem_count']}, STORY={comp_res['story_count']})"
        )
        for rel in comp_res["output_rel_paths"]:
            print(f"  Output: {rel}")
        return 0

    @classmethod
    def runStoreCli(
        cls, store_cls: Any, paths: Any, args: argparse.Namespace
    ) -> int:
        """Execute qs_takeout.py memory subcommand and emit Output receipts."""
        store = store_cls(paths=paths)
        out_p = Path(args.output).expanduser().resolve() if args.output else None
        try:
            if args.add is not None or getattr(args, "archive", None):
                return cls._runStoreAdd(store_cls, store, args, out_p)
            has_query = any(
                x is not None
                for x in (
                    args.search,
                    args.story,
                    args.kind,
                    getattr(args, "privacy_tier", None),
                )
            ) or bool(getattr(args, "include_archived", False))
            if args.do_compile or not has_query:
                comp = store.compileStore(scan_corpus=True, output_path=out_p)
                if args.as_json:
                    print(json.dumps(comp, indent=2, ensure_ascii=False))
                    return 0
                print(
                    f"[MEMORY COMPILE] Scanned={comp['scan']['scanned_files']} "
                    f"Extracted={comp['scan']['extracted_count']} "
                    f"Total={comp['upsert']['total']} "
                    f"(MEM={comp['mem_count']}, STORY={comp['story_count']})"
                )
                for rel in comp["output_rel_paths"]:
                    print(f"  Output: {rel}")
                return 0

            matches = store.searchRecords(
                pattern=args.search,
                kind=args.kind,
                story_slug=args.story,
                privacy_tier=getattr(args, "privacy_tier", None),
                include_archived=bool(getattr(args, "include_archived", False)),
            )
            rels: List[str] = []
            if out_p is not None:
                body = (
                    json.dumps(
                        {"count": len(matches), "matches": matches},
                        indent=2,
                        ensure_ascii=False,
                    )
                    + "\n"
                    if args.as_json
                    else (
                        cls.renderStoriesMd(matches)
                        if args.story is not None
                        else cls.renderMemoryMd(matches)
                    )
                )
                workspace.AtomicFileWriter.write_text_atomic(out_p, body)
                rels.append(paths.lexicalRel(out_p))
            if args.as_json:
                print(
                    json.dumps(
                        {"count": len(matches), "matches": matches, "output_rel_paths": rels},
                        indent=2,
                        ensure_ascii=False,
                    )
                )
                return 0
            print(f"[MEMORY QUERY] Matches={len(matches)}")
            for rec in matches:
                print(
                    f"  - [{rec['kind']}:{rec['scope']}/{rec['category']}] "
                    f"{rec['slug']}: {rec['summary']}"
                )
            for rel in rels:
                print(f"  Output: {rel}")
            return 0
        except (ValueError, re.error) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
