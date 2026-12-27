"""Durable MEM and Story Weaver JSONL store, Layer-A corpus scanner, and Markdown compiler."""

import argparse
import datetime
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .MemoryRenderer import MemoryRenderer
from mxy import qs  # Paths


class MemoryStore:
    """Manages qs/data/memory/memories.jsonl, MEMORY.md, STORIES_INDEX.md, and corpus scans."""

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
    VALID_PRIVACY_TIERS = ("private", "family", "advisor", "public")
    SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,95}$")
    DO_NOT_INGEST_RE = re.compile(r"do[-_\s]*not[-_\s]*ingest", re.IGNORECASE)
    RECORDS_OPEN_RE = re.compile(r"^\s*(?:\*\*)?\[RECORDS_JSONL\](?:\*\*)?\s*$", re.IGNORECASE)
    RECORDS_CLOSE_RE = re.compile(r"^\s*(?:\*\*)?\[/RECORDS_JSONL\](?:\*\*)?\s*$", re.IGNORECASE)

    def __init__(
        self,
        paths: Optional[Any] = None,
        clock_fn: Optional[Callable[[], str]] = None,
        *,
        clockFn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind Paths and optional deterministic ISO-8601 UTC clock callback."""
        self.paths = paths if paths is not None else qs.Paths()
        self._clock_fn: Callable[[], str] = (
            clockFn or clock_fn or self._defaultUtcIso
        )

    @staticmethod
    def _defaultUtcIso() -> str:
        """Return current UTC timestamp formatted as YYYY-MM-DDTHH:MM:SSZ."""
        return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _writeAtomic(target_path: Path, content: str) -> None:
        """Atomically write UTF-8 text to target_path via same-directory temp replacement."""
        target_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{target_path.name}.",
            suffix=".tmp",
            dir=str(target_path.parent),
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(content)
            os.replace(tmp_name, target_path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    @classmethod
    def cleanText(cls, raw_text: Any) -> str:
        """Strip inline backticks, em/en-dashes, and normalize founder names."""
        return MemoryRenderer.cleanText(raw_text)

    @classmethod
    def _normalizeSlug(cls, raw_slug: Any) -> str:
        """Normalize a raw slug or story_slug into lowercase snake_case and validate."""
        cleaned = str(raw_slug or "").strip().lower()
        cleaned = re.sub(r"[\s/]+", "_", cleaned)
        cleaned = re.sub(r"[^a-z0-9_.-]+", "", cleaned).strip("._-")
        if not cleaned or not cls.SLUG_RE.match(cleaned):
            raise ValueError(
                f"Invalid memory slug {raw_slug!r}; expected lowercase [a-z0-9_.-] token."
            )
        return cleaned

    @classmethod
    def _validateEnums(
        cls, raw: Mapping[str, Any]
    ) -> Tuple[str, str, str, str, bool]:
        """Validate kind, scope, category, privacy_tier, and archived fields."""
        raw_kind = (
            str(raw.get("kind") or ("STORY" if raw.get("story_slug") else "MEM"))
            .strip()
            .upper()
        )
        if raw_kind not in cls.VALID_KINDS:
            raise ValueError(
                f"Invalid memory kind {raw_kind!r}; expected one of {cls.VALID_KINDS}."
            )
        raw_scope = str(raw.get("scope") or "user").strip().lower()
        if raw_scope not in cls.VALID_SCOPES:
            raise ValueError(
                f"Invalid memory scope {raw_scope!r}; expected one of {cls.VALID_SCOPES}."
            )
        default_cat = "biography" if raw_kind == "STORY" else "preference"
        raw_cat = str(raw.get("category") or default_cat).strip().lower()
        if raw_cat not in cls.VALID_CATEGORIES:
            raise ValueError(
                f"Invalid memory category {raw_cat!r}; expected one of {cls.VALID_CATEGORIES}."
            )
        raw_tier = str(raw.get("privacy_tier") or "private").strip().lower()
        if raw_tier not in cls.VALID_PRIVACY_TIERS:
            raise ValueError(
                f"Invalid privacy_tier {raw_tier!r}; expected one of {cls.VALID_PRIVACY_TIERS}."
            )
        raw_arch = raw.get("archived", False)
        archived = (
            raw_arch.strip().lower() in ("true", "1", "yes")
            if isinstance(raw_arch, str)
            else bool(raw_arch)
        )
        return raw_kind, raw_scope, raw_cat, raw_tier, archived

    @classmethod
    def validateRecord(
        cls,
        raw: Mapping[str, Any],
        default_recorded_at: str = "",
        default_source_ref: str = "",
    ) -> Dict[str, Any]:
        """Validate a MEM or STORY record while rejecting DO-NOT-INGEST."""
        if not isinstance(raw, Mapping):
            raise ValueError("Memory record must be a JSON object.")
        if cls.DO_NOT_INGEST_RE.search(json.dumps(dict(raw), ensure_ascii=False)):
            raise ValueError(
                "DO-NOT-INGEST content is strictly forbidden in durable memory records."
            )
        raw_kind, raw_scope, raw_cat, raw_tier, archived = cls._validateEnums(raw)
        slug = cls._normalizeSlug(
            raw.get("slug") or raw.get("story_slug") or raw.get("mem_id")
        )
        summary = cls.cleanText(raw.get("summary") or raw.get("fact") or "")
        if not summary:
            raise ValueError(
                f"Memory record '{slug}' requires a non-empty 'summary'."
            )
        details = cls.cleanText(raw.get("details") or raw.get("detail") or "")
        source_ref = cls.cleanText(
            raw.get("source_ref") or raw.get("source") or default_source_ref
        )
        recorded_at = cls.cleanText(
            raw.get("recorded_at") or raw.get("date") or default_recorded_at
        )
        raw_sup = str(raw.get("supersedes") or "").strip()
        rec: Dict[str, Any] = {
            "kind": raw_kind,
            "scope": raw_scope,
            "category": raw_cat,
            "slug": slug,
            "summary": summary,
            "details": details,
            "source_ref": source_ref,
            "recorded_at": recorded_at,
            "supersedes": cls._normalizeSlug(raw_sup) if raw_sup else "",
            "privacy_tier": raw_tier,
            "archived": archived,
        }
        if raw_kind == "STORY":
            rec["story_slug"] = slug
        return rec

    @classmethod
    def parsePayload(
        cls,
        raw_text: str,
        default_recorded_at: str = "",
        default_source_ref: str = "",
    ) -> List[Dict[str, Any]]:
        """Parse JSON object, array, or JSONL lines into validated records."""
        trimmed = str(raw_text or "").strip()
        if not trimmed:
            raise ValueError(
                "Empty memory payload; expected JSON object, array, or JSONL."
            )
        if cls.DO_NOT_INGEST_RE.search(trimmed):
            raise ValueError(
                "DO-NOT-INGEST marker detected in payload; memory ingestion aborted."
            )

        raw_objects: List[Any] = []
        try:
            parsed = json.loads(trimmed)
            if isinstance(parsed, dict):
                raw_objects = [parsed]
            elif isinstance(parsed, list):
                if not parsed:
                    raise ValueError(
                        "Memory JSON array must contain at least 1 record object."
                    )
                raw_objects = parsed
            else:
                raise ValueError(
                    "Memory JSON payload must be an object, array, or JSONL lines."
                )
        except json.JSONDecodeError:
            for line_no, raw_line in enumerate(trimmed.splitlines(), 1):
                clean = raw_line.strip()
                if not clean or clean.startswith("#"):
                    continue
                try:
                    item = json.loads(clean)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"Invalid JSON on line {line_no}: {exc.msg}"
                    ) from exc
                if not isinstance(item, dict):
                    raise ValueError(f"Line {line_no} must be a JSON object.")
                raw_objects.append(item)
            if not raw_objects:
                raise ValueError("Zero JSON objects found in memory payload.")

        return [
            cls.validateRecord(
                obj,
                default_recorded_at=default_recorded_at,
                default_source_ref=default_source_ref,
            )
            for obj in raw_objects
        ]

    @staticmethod
    def _recordIdentityKey(rec: Mapping[str, Any]) -> Tuple[str, ...]:
        """Compute idempotency key: (MEM, scope, slug) or (STORY, slug, source_ref|summary)."""
        kind = str(rec.get("kind") or "MEM")
        slug = str(rec.get("slug") or "")
        if kind == "STORY":
            anchor = str(rec.get("source_ref") or rec.get("summary") or "")
            return ("STORY", slug, anchor)
        return ("MEM", str(rec.get("scope") or "user"), slug)

    def loadRecords(self) -> List[Dict[str, Any]]:
        """Load validated MEM and STORY records from memories.jsonl."""
        jsonl_path = self.paths.memoriesPath()
        if not jsonl_path.is_file():
            return []
        records: List[Dict[str, Any]] = []
        for raw_line in jsonl_path.read_text(encoding="utf-8").splitlines():
            clean = raw_line.strip()
            if not clean:
                continue
            obj = json.loads(clean)
            if isinstance(obj, Mapping):
                records.append(self.validateRecord(obj))
        return records

    def upsertRecords(
        self,
        incoming: Sequence[Mapping[str, Any]],
        default_source_ref: str = "",
    ) -> Dict[str, Any]:
        """Validate and idempotently upsert MEM and STORY records."""
        now_iso = self._clock_fn()
        validated = [
            self.validateRecord(
                item,
                default_recorded_at=now_iso,
                default_source_ref=default_source_ref,
            )
            for item in incoming
        ]
        existing = self.loadRecords()
        index_by_key: Dict[Tuple[str, ...], int] = {
            self._recordIdentityKey(rec): idx for idx, rec in enumerate(existing)
        }
        added = 0
        updated = 0
        unchanged = 0
        for rec in validated:
            key = self._recordIdentityKey(rec)
            if key not in index_by_key:
                index_by_key[key] = len(existing)
                existing.append(rec)
                added += 1
                continue
            pos = index_by_key[key]
            prev = existing[pos]
            merged = dict(rec)
            if not merged.get("recorded_at") and prev.get("recorded_at"):
                merged["recorded_at"] = prev["recorded_at"]
            if merged == prev:
                unchanged += 1
            else:
                existing[pos] = merged
                updated += 1

        jsonl_path = self.paths.memoriesPath()
        serialized = "".join(
            json.dumps(r, ensure_ascii=False) + "\n" for r in existing
        )
        self._writeAtomic(jsonl_path, serialized)
        return {
            "added": added,
            "updated": updated,
            "unchanged": unchanged,
            "total": len(existing),
            "jsonl_path": jsonl_path,
            "jsonl_rel_path": self.paths.lexicalRel(jsonl_path),
        }

    def archiveRecord(
        self,
        slug: str,
        scope: Optional[str] = None,
        kind: Optional[str] = None,
        archived: bool = True,
    ) -> Dict[str, Any]:
        """Set archived state on matching slug record(s) and persist JSONL."""
        target_slug = self._normalizeSlug(slug)
        want_scope = scope.strip().lower() if scope else None
        want_kind = kind.strip().upper() if kind else None
        existing = self.loadRecords()
        matched = 0
        updated = 0
        for rec in existing:
            if rec.get("slug") != target_slug:
                continue
            if want_scope and rec.get("scope") != want_scope:
                continue
            if want_kind and rec.get("kind") != want_kind:
                continue
            matched += 1
            if bool(rec.get("archived", False)) != bool(archived):
                rec["archived"] = bool(archived)
                updated += 1
        jsonl_path = self.paths.memoriesPath()
        if updated > 0:
            serialized = "".join(
                json.dumps(r, ensure_ascii=False) + "\n" for r in existing
            )
            self._writeAtomic(jsonl_path, serialized)
        return {
            "slug": target_slug,
            "matched": matched,
            "updated": updated,
            "archived": bool(archived),
            "total": len(existing),
            "jsonl_rel_path": self.paths.lexicalRel(jsonl_path),
        }

    @classmethod
    def _extractSummary(
        cls,
        markdown_text: str,
        default_source_ref: str = "",
        default_recorded_at: str = "",
    ) -> Tuple[List[Dict[str, Any]], int]:
        """Delegate RECORDS_JSONL block extraction to MemoryRenderer."""
        return MemoryRenderer.extractSummary(
            markdown_text,
            default_source_ref=default_source_ref,
            default_recorded_at=default_recorded_at,
            validator_fn=cls.validateRecord,
        )

    def _scanSummaries(self, audiox_root: Optional[Path] = None) -> Dict[str, Any]:
        """Delegate read-only QS and AudioX summary scan to MemoryRenderer."""
        return MemoryRenderer.scanSummaries(
            self.paths, audiox_root=audiox_root, validator_fn=self.validateRecord
        )

    @classmethod
    def renderMemoryMd(cls, records: Sequence[Mapping[str, Any]]) -> str:
        """Render zero-backtick MEMORY.md via MemoryRenderer."""
        return MemoryRenderer.renderMemoryMd(records)

    @classmethod
    def renderStoriesMd(cls, records: Sequence[Mapping[str, Any]]) -> str:
        """Render chronological STORIES_INDEX.md via MemoryRenderer."""
        return MemoryRenderer.renderStoriesMd(records)

    def compileStore(
        self,
        scan_corpus: bool = True,
        audiox_root: Optional[Path] = None,
        output_path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Scan optional corpus summaries, upsert JSONL, and write indexes."""
        scan_meta = {"scanned_files": 0, "extracted_count": 0, "rejected_count": 0}
        upsert_meta = {"added": 0, "updated": 0, "unchanged": 0, "total": 0}
        if scan_corpus:
            scan_res = self._scanSummaries(audiox_root=audiox_root)
            scan_meta = {
                "scanned_files": scan_res["scanned_files"],
                "extracted_count": scan_res["extracted_count"],
                "rejected_count": scan_res["rejected_count"],
            }
            if scan_res["extracted_records"]:
                upsert_meta = self.upsertRecords(scan_res["extracted_records"])

        records = self.loadRecords()
        jsonl_p = self.paths.memoriesPath()
        if not jsonl_p.is_file():
            self._writeAtomic(jsonl_p, "")
        upsert_meta["total"] = len(records)

        mem_md = self.renderMemoryMd(records)
        stories_md = self.renderStoriesMd(records)
        mem_path = self.paths.memoryMdPath()
        stories_path = self.paths.storiesMdPath()
        self._writeAtomic(mem_path, mem_md)
        self._writeAtomic(stories_path, stories_md)

        written_paths = [jsonl_p, mem_path, stories_path]
        if output_path is not None:
            resolved_out = Path(output_path).expanduser().resolve()
            if resolved_out not in written_paths:
                self._writeAtomic(resolved_out, mem_md + "\n" + stories_md)
                written_paths.append(resolved_out)

        rel_paths = [self.paths.lexicalRel(p) for p in written_paths]
        return {
            "scan": scan_meta,
            "upsert": {
                "added": upsert_meta["added"],
                "updated": upsert_meta["updated"],
                "unchanged": upsert_meta["unchanged"],
                "total": len(records),
            },
            "mem_count": sum(1 for r in records if r.get("kind") == "MEM"),
            "story_count": sum(1 for r in records if r.get("kind") == "STORY"),
            "output_rel_paths": rel_paths,
        }

    def searchRecords(
        self,
        pattern: Optional[str] = None,
        kind: Optional[str] = None,
        story_slug: Optional[str] = None,
        ignore_case: bool = True,
        privacy_tier: Optional[str] = None,
        include_archived: bool = False,
    ) -> List[Dict[str, Any]]:
        """Filter persisted MEM and STORY records by regex, kind, or tier."""
        records = self.loadRecords()
        rx = (
            re.compile(pattern, re.IGNORECASE if ignore_case else 0)
            if pattern
            else None
        )
        want_kind = kind.strip().upper() if kind else None
        want_story = (
            None
            if story_slug in (None, "", "*")
            else self._normalizeSlug(story_slug)
        )
        want_tier = privacy_tier.strip().lower() if privacy_tier else None
        if want_tier and want_tier not in self.VALID_PRIVACY_TIERS:
            raise ValueError(
                f"Invalid privacy_tier {privacy_tier!r}; expected one of {self.VALID_PRIVACY_TIERS}."
            )

        matched: List[Dict[str, Any]] = []
        for rec in records:
            if not include_archived and bool(rec.get("archived", False)):
                continue
            if want_kind and rec.get("kind") != want_kind:
                continue
            if want_tier and rec.get("privacy_tier", "private") != want_tier:
                continue
            if story_slug is not None and rec.get("kind") != "STORY":
                continue
            if want_story and rec.get("slug") != want_story:
                continue
            if rx is not None:
                haystack = " ".join(
                    str(rec.get(k) or "")
                    for k in (
                        "slug",
                        "category",
                        "scope",
                        "summary",
                        "details",
                        "source_ref",
                    )
                )
                if not rx.search(haystack):
                    continue
            matched.append(rec)
        return matched

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register the zero-CWD memory subcommand on qs_takeout.py."""
        return MemoryRenderer.buildStoreParser(sub, cls)

    @classmethod
    def _runCliMutation(
        cls,
        store: "MemoryStore",
        args: argparse.Namespace,
        out_path: Optional[Path],
    ) -> int:
        """Delegate --archive and --add CLI mutations to MemoryRenderer."""
        return MemoryRenderer._runStoreAdd(cls, store, args, out_path)

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute qs_takeout.py memory subcommand via MemoryRenderer."""
        return MemoryRenderer.runStoreCli(cls, paths, args)

def _bind_memory_store_aliases() -> None:
    """Bind legacy snake_case aliases onto MemoryStore."""
    for alias, target in (
        ("_default_utc_iso", "_defaultUtcIso"),
        ("_write_atomic", "_writeAtomic"),
        ("_normalize_slug", "_normalizeSlug"),
        ("_record_identity_key", "_recordIdentityKey"),
        ("_run_cli_mutation", "_runCliMutation"),
        ("extractSummary", "_extractSummary"),
        ("scanSummaries", "_scanSummaries"),
        ("normalize_clean_text", "cleanText"),
        ("validate_record", "validateRecord"),
        ("parse_records_payload", "parsePayload"),
        ("load_records", "loadRecords"),
        ("upsert_records", "upsertRecords"),
        ("archive_record", "archiveRecord"),
        ("extract_summary_records", "_extractSummary"),
        ("scan_corpus_summaries", "_scanSummaries"),
        ("render_memory_markdown", "renderMemoryMd"),
        ("render_stories_markdown", "renderStoriesMd"),
        ("compile_store", "compileStore"),
        ("search_records", "searchRecords"),
        ("configure_subparser", "configureParser"),
        ("run_cli", "runCli"),
    ):
        setattr(MemoryStore, alias, MemoryStore.__dict__[target])


_bind_memory_store_aliases()
