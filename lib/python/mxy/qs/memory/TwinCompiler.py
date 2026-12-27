"""Privacy-tiered Story Weaver Digital Twin compiler for MEM and STORY records."""

import argparse
import datetime
import json
from pathlib import Path
import re
import sys
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .MemoryHarvester import MemoryHarvester
from .MemoryStore import MemoryStore
from mxy import qs  # Paths
from mxy.core import workspace  # AtomicFileWriter

_AtomicWriter = getattr(
    workspace.AtomicFileWriter,
    "AtomicFileWriter",
    workspace.AtomicFileWriter,
)


class TwinCompiler:
    """Compiles privacy-tiered zero-backtick Digital Twin packs and catalogs."""

    TIERS: Tuple[str, ...] = ("public", "family", "advisor", "private")
    VISIBLE_SOURCE_TIERS: Dict[str, Tuple[str, ...]] = {
        "public": ("public",),
        "family": ("public", "family"),
        "advisor": ("public", "advisor"),
        "private": ("public", "family", "advisor", "private"),
    }
    TIER_RBAC_SPEC: Dict[str, Dict[str, Any]] = {
        "public": {
            "read_scope": "public",
            "roles": ("public", "family", "advisor", "root"),
        },
        "family": {"read_scope": "family", "roles": ("family", "root")},
        "advisor": {"read_scope": "advisor", "roles": ("advisor", "root")},
        "private": {"read_scope": "root", "roles": ("root",)},
    }
    ARTIFACT_SPECS: Tuple[Tuple[str, str], ...] = (
        ("TWIN_TIMELINE.md", "Biographical and Project Timeline"),
        ("CORE_VALUES_AND_PILLARS.md", "Core Values and Five Pillars"),
        ("MENTAL_MODELS_AND_NOTATIONS.md", "Durable Notations and Mental Models"),
        ("COMMUNICATION_STYLE.md", "Communication and Collaboration Norms"),
        ("LLM_PERSONA_PACK.md", "Reusable Clean-Room LLM Persona Pack"),
    )
    SENSITIVE_GUARD_RE = re.compile(
        r"(?:do[-_\s]*not[-_\s]*ingest|root[-_\s]*only|private[-_\s]*only|"
        r"secret[-_\s]*key|api[-_\s]*key|password|passphrase)",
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
        """Bind Paths, MemoryStore, and optional ISO-8601 UTC clock callback."""
        self.paths = paths if paths is not None else qs.Paths()
        self._clock_fn: Callable[[], str] = (
            clockFn or clock_fn or self._defaultUtcIso
        )
        self.store = (
            store
            if store is not None
            else MemoryStore(paths=self.paths, clockFn=self._clock_fn)
        )

    @staticmethod
    def _defaultUtcIso() -> str:
        """Return current UTC timestamp formatted as YYYY-MM-DDTHH:MM:SSZ."""
        return datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    @classmethod
    def _clean(cls, text: Any) -> str:
        """Sanitize output line with zero inline backticks and clean names."""
        return MemoryStore.cleanText(text)

    @classmethod
    def _formatEntryBullet(
        cls, item: Mapping[str, Any], include_date: bool = True
    ) -> str:
        """Format one validated MEM or STORY record as a clean bullet."""
        slug = cls._clean(item.get("slug") or item.get("story_slug") or "entry")
        summary = cls._clean(item.get("summary") or "")
        details = cls._clean(item.get("details") or "")
        rec_at = cls._clean(item.get("recorded_at") or "")
        src = cls._clean(item.get("source_ref") or "")
        meta_tokens = [
            tok for tok in ((rec_at if include_date else ""), src) if tok
        ]
        meta_sfx = f" ({'; '.join(meta_tokens)})" if meta_tokens else ""
        detail_sfx = f" Details: {details}" if details else ""
        return f"- **{slug}:** {summary}{detail_sfx}{meta_sfx}"

    @classmethod
    def projectTier(
        cls, records: Sequence[Mapping[str, Any]], target_tier: str
    ) -> List[Dict[str, Any]]:
        """Project active non-archived MEM and STORY records into target_tier."""
        tier = str(target_tier or "").strip().lower()
        if tier not in cls.VISIBLE_SOURCE_TIERS:
            raise ValueError(
                f"Invalid Story Weaver tier {target_tier!r}; expected {cls.TIERS}."
            )
        allowed_tiers = set(cls.VISIBLE_SOURCE_TIERS[tier])
        deny_re = MemoryStore.DO_NOT_INGEST_RE

        candidates: List[Dict[str, Any]] = []
        for raw in records:
            if bool(raw.get("archived", False)):
                continue
            rec_tier = str(raw.get("privacy_tier") or "private").strip().lower()
            if rec_tier not in allowed_tiers:
                continue
            blob = (
                f"{raw.get('slug', '')} "
                f"{raw.get('summary', '')} "
                f"{raw.get('details', '')}"
            )
            if deny_re.search(blob):
                continue
            if tier != "private" and cls.SENSITIVE_GUARD_RE.search(blob):
                continue
            candidates.append(dict(raw))

        superseded_slugs = {
            str(r.get("supersedes")).strip()
            for r in candidates
            if r.get("kind") == "MEM" and str(r.get("supersedes") or "").strip()
        }
        projected = [
            r
            for r in candidates
            if not (
                r.get("kind") == "MEM" and str(r.get("slug")) in superseded_slugs
            )
        ]
        projected.sort(
            key=lambda r: (
                str(r.get("recorded_at") or "9999-99-99"),
                str(r.get("kind") or ""),
                str(r.get("slug") or ""),
                str(r.get("source_ref") or ""),
            )
        )
        return projected

    @classmethod
    def renderTimelineMd(
        cls, records: Sequence[Mapping[str, Any]], tier: str
    ) -> str:
        """Render chronological TWIN_TIMELINE.md from projected records."""
        stories = [r for r in records if r.get("kind") == "STORY"]
        milestones = [
            r
            for r in records
            if r.get("kind") == "MEM"
            and (
                r.get("category") in ("biography", "architecture")
                or r.get("scope") == "project"
            )
        ]
        lines: List[str] = [
            f"# Story Weaver Biographical and Project Timeline ({tier.upper()} Scope)",
            "",
            (
                f"Privacy scope: {tier} | Story tellings: {len(stories)} | "
                f"Project and biographical milestones: {len(milestones)}"
            ),
            "",
            "## Chronological Story Tellings",
            "",
        ]
        if not stories:
            lines.append(
                "- **status:** Zero story tellings projected at this privacy scope."
            )
        for entry in stories:
            rec_at = cls._clean(entry.get("recorded_at") or "undated")
            slug = cls._clean(entry.get("slug") or "story")
            src = cls._clean(entry.get("source_ref") or "unspecified")
            summary = cls._clean(entry.get("summary") or "")
            details = cls._clean(entry.get("details") or "")
            det_sfx = f" Details: {details}" if details else ""
            lines.append(f"- **[{rec_at} | {slug}]:** {summary}{det_sfx} ({src})")

        lines.extend(["", "## Biographical and Project Milestones", ""])
        if not milestones:
            lines.append(
                "- **status:** Zero milestone memories projected at this privacy scope."
            )
        for item in milestones:
            lines.append(cls._formatEntryBullet(item))
        return "\n".join(lines).rstrip() + "\n"

    @classmethod
    def renderValuesMd(
        cls, records: Sequence[Mapping[str, Any]], tier: str
    ) -> str:
        """Render CORE_VALUES_AND_PILLARS.md covering values and pillars."""
        mems = [r for r in records if r.get("kind") == "MEM"]
        principles = [
            r for r in mems if r.get("category") in ("mental_model", "biography")
        ]
        relationships = [r for r in mems if r.get("category") == "relationship"]
        lines: List[str] = [
            f"# Story Weaver Core Values and Pillars ({tier.upper()} Scope)",
            "",
            (
                f"Privacy scope: {tier} | Value and biography records: {len(principles)} | "
                f"Relationship anchors: {len(relationships)}"
            ),
            "",
            "## Guiding Principles and Well-Being Pillars",
            "",
        ]
        if not principles:
            lines.append(
                "- **baseline:** Reality-aligned decision making across life and engineering."
            )
        for item in sorted(principles, key=lambda r: str(r.get("slug") or "")):
            lines.append(cls._formatEntryBullet(item))

        lines.extend(["", "## Community and Relationship Context", ""])
        if not relationships:
            lines.append(
                "- **status:** Zero relationship records projected at this privacy scope."
            )
        for item in sorted(relationships, key=lambda r: str(r.get("slug") or "")):
            lines.append(cls._formatEntryBullet(item))
        return "\n".join(lines).rstrip() + "\n"

    @classmethod
    def renderModelsMd(
        cls, records: Sequence[Mapping[str, Any]], tier: str
    ) -> str:
        """Render MENTAL_MODELS_AND_NOTATIONS.md for Meta(X) and architecture."""
        mems = [r for r in records if r.get("kind") == "MEM"]
        notations = [r for r in mems if r.get("category") == "notation"]
        models = [
            r
            for r in mems
            if r.get("category") in ("mental_model", "architecture")
        ]
        lines: List[str] = [
            f"# Story Weaver Durable Notations and Mental Models ({tier.upper()} Scope)",
            "",
            (
                f"Privacy scope: {tier} | Notations: {len(notations)} | "
                f"Mental models and architecture: {len(models)}"
            ),
            "",
            "## Parameterized Notations and Symbolic Shorthands",
            "",
        ]
        if not notations:
            lines.append(
                "- **meta_x_notation:** Parameterized Meta(X) framing models structural "
                "meta-layers cleanly over any target domain X."
            )
        for item in sorted(notations, key=lambda r: str(r.get("slug") or "")):
            lines.append(cls._formatEntryBullet(item))

        lines.extend(["", "## Systems Architecture and Reasoning Models", ""])
        if not models:
            lines.append(
                "- **status:** Zero architecture or mental model records projected here."
            )
        for item in sorted(models, key=lambda r: str(r.get("slug") or "")):
            lines.append(cls._formatEntryBullet(item))
        return "\n".join(lines).rstrip() + "\n"

    @classmethod
    def renderStyleMd(
        cls, records: Sequence[Mapping[str, Any]], tier: str
    ) -> str:
        """Render COMMUNICATION_STYLE.md from projected preference records."""
        style_mems = [
            r
            for r in records
            if r.get("kind") == "MEM"
            and r.get("category") in ("preference", "notation")
        ]
        lines: List[str] = [
            f"# Story Weaver Communication and Collaboration Style ({tier.upper()} Scope)",
            "",
            (
                f"Privacy scope: {tier} | Active preference and style norms: "
                f"{len(style_mems)}"
            ),
            "",
            "## Core Editorial and Interaction Standards",
            "",
            "- **candor_and_rigor:** Prioritize factual accuracy, direct analysis, and zero sycophancy.",
            "- **typography_hygiene:** Enforce zero inline backticks and zero em-dashes in prose.",
            "",
            "## Curated Preferences and Workflow Norms",
            "",
        ]
        if not style_mems:
            lines.append(
                "- **status:** Zero additional preference records projected at this scope."
            )
        for item in sorted(style_mems, key=lambda r: str(r.get("slug") or "")):
            lines.append(cls._formatEntryBullet(item))
        return "\n".join(lines).rstrip() + "\n"

    @classmethod
    def renderPersonaMd(
        cls, records: Sequence[Mapping[str, Any]], tier: str
    ) -> str:
        """Render consolidated LLM_PERSONA_PACK.md bounded to tier records."""
        mems = [r for r in records if r.get("kind") == "MEM"]
        stories = [r for r in records if r.get("kind") == "STORY"]
        allowed = ", ".join(cls.VISIBLE_SOURCE_TIERS[tier])
        lines: List[str] = [
            f"# Story Weaver Digital Twin Persona Context Pack ({tier.upper()})",
            "",
            (
                f"Target privacy tier: {tier} | Allowed source tiers: {allowed} | "
                f"Active MEM: {len(mems)} | Active STORY: {len(stories)}"
            ),
            "",
            "## 1. Collaboration Contract",
            "",
            "- **alignment:** Calibrate every claim to physical laws, statutes, and verified data.",
            "- **formatting:** Never emit inline backticks or em-dashes in prose or outbound memos.",
            "- **nomenclature:** Write Wade Holst and Paige Holst when using full names.",
            "",
            "## 2. Active Durable Memories",
            "",
        ]
        if not mems:
            lines.append(
                "- **status:** Zero durable MEM records projected in this tier pack."
            )
        for item in sorted(
            mems,
            key=lambda r: (str(r.get("category") or ""), str(r.get("slug") or "")),
        ):
            lines.append(cls._formatEntryBullet(item, include_date=False))

        lines.extend(
            ["", "## 3. Recurring Biographical and Project Stories", ""]
        )
        if not stories:
            lines.append(
                "- **status:** Zero STORY tellings projected in this tier pack."
            )
        for entry in stories:
            lines.append(cls._formatEntryBullet(entry, include_date=True))
        return "\n".join(lines).rstrip() + "\n"

    def compileTier(
        self,
        records: Sequence[Mapping[str, Any]],
        tier: str,
        output_root: Optional[Path] = None,
        generated_at: str = "",
    ) -> Dict[str, Any]:
        """Compile and atomically write all 5 artifacts and manifest for tier."""
        projected = self.projectTier(records, tier)
        root_dir = (
            Path(output_root).expanduser().resolve()
            if output_root is not None
            else self.paths.twinDir()
        )
        tier_dir = root_dir / tier
        ts_iso = generated_at or self._clock_fn()
        rbac = self.TIER_RBAC_SPEC[tier]

        rendered_map = {
            "TWIN_TIMELINE.md": self.renderTimelineMd(projected, tier),
            "CORE_VALUES_AND_PILLARS.md": self.renderValuesMd(projected, tier),
            "MENTAL_MODELS_AND_NOTATIONS.md": self.renderModelsMd(projected, tier),
            "COMMUNICATION_STYLE.md": self.renderStyleMd(projected, tier),
            "LLM_PERSONA_PACK.md": self.renderPersonaMd(projected, tier),
        }

        catalog_entries: List[Dict[str, Any]] = []
        written_rels: List[str] = []
        for fname, title_suffix in self.ARTIFACT_SPECS:
            body = (
                rendered_map[fname]
                .replace("`", "")
                .replace("\u2014", " - ")
                .replace("\u2013", "-")
            )
            target = tier_dir / fname
            _AtomicWriter.write_text_atomic(target, body)
            rel_path = self.paths.lexicalRel(target)
            written_rels.append(rel_path)
            rel_key = f"story_weaver/{tier}/{fname}"
            catalog_entries.append(
                {
                    "id": rel_key,
                    "key": rel_key,
                    "path": rel_key,
                    "source_rel_path": rel_path,
                    "title": f"Story Weaver ({tier}) - {title_suffix}",
                    "tier": tier,
                    "content_type": "text/markdown; charset=utf-8",
                    "size_bytes": len(body.encode("utf-8")),
                    "read_scope": rbac["read_scope"],
                    "roles": list(rbac["roles"]),
                    "write_roles": ["root"],
                    "write_scope": "qs:admin",
                }
            )

        manifest_path = tier_dir / "twin_manifest.json"
        manifest_payload = {
            "tier": tier,
            "generated_at": ts_iso,
            "visible_source_tiers": list(self.VISIBLE_SOURCE_TIERS[tier]),
            "read_scope": rbac["read_scope"],
            "allowed_roles": list(rbac["roles"]),
            "mem_count": sum(1 for r in projected if r.get("kind") == "MEM"),
            "story_count": sum(1 for r in projected if r.get("kind") == "STORY"),
            "total_records": len(projected),
            "artifacts": [it["path"] for it in catalog_entries],
        }
        _AtomicWriter.write_json_atomic(manifest_path, manifest_payload)
        written_rels.append(self.paths.lexicalRel(manifest_path))
        return {
            "tier": tier,
            "mem_count": manifest_payload["mem_count"],
            "story_count": manifest_payload["story_count"],
            "total_records": len(projected),
            "catalog_entries": catalog_entries,
            "output_rel_paths": written_rels,
        }

    def compileAll(
        self,
        harvest_first: bool = False,
        extra_audiox_roots: Optional[Sequence[str | Path]] = None,
        tiers: Optional[Sequence[str]] = None,
        output_root: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Optionally harvest memories, compile requested tiers, write catalog."""
        harvest_meta: Optional[Dict[str, Any]] = None
        if harvest_first:
            harvester = MemoryHarvester(paths=self.paths, store=self.store)
            harvest_meta = harvester.harvestCorpus(extra_roots=extra_audiox_roots)

        selected_tiers = tuple(
            str(t).strip().lower() for t in (tiers if tiers else self.TIERS)
        )
        for t_name in selected_tiers:
            if t_name not in self.TIERS:
                raise ValueError(
                    f"Invalid Story Weaver tier {t_name!r}; expected {self.TIERS}."
                )

        root_dir = (
            Path(output_root).expanduser().resolve()
            if output_root is not None
            else self.paths.twinDir()
        )
        now_iso = self._clock_fn()
        all_records = self.store.loadRecords()
        tier_summaries: Dict[str, Dict[str, Any]] = {}
        catalog_items: List[Dict[str, Any]] = []
        output_rels: List[str] = (
            list(harvest_meta["output_rel_paths"]) if harvest_meta else []
        )

        for t_name in selected_tiers:
            bundle = self.compileTier(
                all_records, t_name, output_root=root_dir, generated_at=now_iso
            )
            tier_summaries[t_name] = {
                "mem_count": bundle["mem_count"],
                "story_count": bundle["story_count"],
                "total_records": bundle["total_records"],
            }
            catalog_items.extend(bundle["catalog_entries"])
            output_rels.extend(bundle["output_rel_paths"])

        catalog_path = root_dir / "catalog.json"
        _AtomicWriter.write_json_atomic(
            catalog_path,
            {
                "generated_at": now_iso,
                "tiers": list(selected_tiers),
                "artifact_count": len(catalog_items),
                "artifacts": catalog_items,
            },
        )
        output_rels.append(self.paths.lexicalRel(catalog_path))
        dedup_rels = list(dict.fromkeys(output_rels))
        return {
            "generated_at": now_iso,
            "harvest": harvest_meta,
            "tiers": tier_summaries,
            "artifact_count": len(catalog_items),
            "catalog_rel_path": self.paths.lexicalRel(catalog_path),
            "output_rel_paths": dedup_rels,
        }

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register the zero-CWD story-weaver subcommand on qs_takeout.py."""
        p_sw = sub.add_parser(
            "story-weaver",
            help="Compile privacy-tiered Story Weaver Digital Twin packs.",
        )
        p_sw.add_argument(
            "--harvest",
            action="store_true",
            help="Harvest Layer-A summary.md records before compiling twin packs.",
        )
        p_sw.add_argument(
            "--audiox-dir",
            action="append",
            dest="audiox_dirs",
            default=None,
            metavar="DIR",
        )
        p_sw.add_argument(
            "--tier",
            action="append",
            dest="tiers",
            choices=cls.TIERS,
            default=None,
            help="Restrict compilation to one or more tiers (defaults to all 4).",
        )
        p_sw.add_argument("-o", "--output", default=None, metavar="DIR")
        p_sw.add_argument("--json", action="store_true", dest="as_json")
        return p_sw

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute story-weaver CLI subcommand and emit Output receipts."""
        out_dir = (
            Path(args.output).expanduser().resolve()
            if getattr(args, "output", None)
            else None
        )
        try:
            compiler = cls(paths=paths)
            res = compiler.compileAll(
                harvest_first=bool(getattr(args, "harvest", False)),
                extra_audiox_roots=getattr(args, "audiox_dirs", None),
                tiers=getattr(args, "tiers", None),
                output_root=out_dir,
            )
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

        if getattr(args, "as_json", False):
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0

        tier_stats = ", ".join(
            f"{t}={meta['total_records']}" for t, meta in res["tiers"].items()
        )
        print(
            f"[STORY-WEAVER] Tiers=({tier_stats}) | Artifacts={res['artifact_count']} "
            f"| Catalog={res['catalog_rel_path']}"
        )
        for rel in res["output_rel_paths"]:
            print(f"  Output: {rel}")
        return 0


def _bind_twin_aliases() -> None:
    """Bind legacy snake_case method wrappers onto TwinCompiler."""
    for alias, target in (
        ("project_records_for_tier", "projectTier"),
        ("render_timeline_markdown", "renderTimelineMd"),
        ("render_values_markdown", "renderValuesMd"),
        ("render_models_markdown", "renderModelsMd"),
        ("render_style_markdown", "renderStyleMd"),
        ("render_persona_pack_markdown", "renderPersonaMd"),
        ("compile_tier_bundle", "compileTier"),
        ("compile_all", "compileAll"),
        ("configure_subparser", "configureParser"),
        ("run_cli", "runCli"),
        ("_default_utc_iso", "_defaultUtcIso"),
        ("_format_entry_bullet", "_formatEntryBullet"),
    ):
        setattr(TwinCompiler, alias, getattr(TwinCompiler, target))


_bind_twin_aliases()
