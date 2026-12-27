"""Epoch header parser, non-destructive archiver, and baseline path resolver."""

import hashlib
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .LegacyMigrator import LegacyMigrator
from mxy.core import workspace  # PromptLoader


class EpochArchiver:
    """Manages Layer-A/Layer-B epoch headers, archival rotation, and baselines."""

    DEFAULT_LAYER_A_EPOCH: int = 1
    DEFAULT_LAYER_B_EPOCH: int = 1
    LEGACY_ARCHIVE_DIRNAME: str = "_legacy_archive"
    HEADER_SCAN_LINES: int = 40
    MIN_DETAILS_BYTES: int = 80
    HEX_CHARS = frozenset("0123456789abcdef")
    ALLOWED_BASELINE_EXTS = frozenset({".md", ".json", ".txt", ".dot"})
    H1_VER_RE = re.compile(r"^#\s+[^\n]*\bv(\d+)\b", re.IGNORECASE)
    FILE_VER_RE = re.compile(r"_v(\d+)\.(?:md|json|dot|html)$", re.IGNORECASE)
    DEFAULT_ARCHIVE_DIRS = ("releases/_legacy/v{VER}", "v{VER}")

    @classmethod
    def normEpoch(cls, raw_epoch: Optional[int]) -> int:
        """Normalize and validate a positive integer epoch (default 1)."""
        if raw_epoch is None:
            return cls.DEFAULT_LAYER_A_EPOCH
        if isinstance(raw_epoch, bool):
            raise ValueError("epoch must be an integer >= 1, not bool.")
        val = int(raw_epoch)
        if val < 1:
            raise ValueError(f"epoch must be >= 1; got {raw_epoch!r}.")
        return val

    @classmethod
    def normReanalyzeMin(cls, raw_threshold: Optional[int]) -> Optional[int]:
        """Validate an optional --reanalyze-below-epoch N threshold or None."""
        if raw_threshold is None:
            return None
        if isinstance(raw_threshold, bool):
            raise ValueError("reanalyze_below_epoch must be an int >= 1.")
        val = int(raw_threshold)
        if val < 1:
            raise ValueError(
                f"reanalyze_below_epoch must be >= 1; got {raw_threshold!r}."
            )
        return val

    @classmethod
    def promptSha12(cls, prompt_text: str) -> str:
        """Compute 12-hex SHA-256 prefix over LF-normalized prompt text."""
        canonical = str(prompt_text or "").replace("\r\n", "\n").strip()
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[ : 12]

    @classmethod
    def promptSha12File(cls, projects_root: Path, rel_path: str) -> str:
        """Compute 12-hex SHA-256 from a prompt file when present on disk."""
        full_p = Path(projects_root).expanduser().resolve() / rel_path
        if not full_p.is_file():
            return cls.promptSha12("")
        return cls.promptSha12(full_p.read_text(encoding="utf-8"))

    @staticmethod
    def _extractValueAfterKey(line: str, key_lower: str) -> str:
        """Extract leading alphanumeric token after key_lower and ':' or '='."""
        cleaned = line.replace("*", " ").replace("\x60", " ")
        idx = cleaned.lower().find(key_lower)
        if idx < 0:
            return ""
        tail = cleaned[idx + len(key_lower) : ].lstrip(" _\t")
        if not tail or tail[0] not in (":", "="):
            return ""
        token_chars: List[str] = []
        for ch in tail[1 : ].lstrip(" _\t"):
            if ch.isalnum():
                token_chars.append(ch)
            else:
                break
        return "".join(token_chars)

    @classmethod
    def parseSummaryEpoch(cls, markdown_text: str) -> Dict[str, Any]:
        """Extract layer_a_epoch (0 when absent) and prompt_sha12 from summary."""
        lines = str(markdown_text or "").replace("\r\n", "\n").split("\n")[ : cls.HEADER_SCAN_LINES]
        epoch_val = 0
        sha12_val = ""
        for raw_line in lines:
            if not raw_line.strip():
                continue
            if epoch_val == 0:
                ep_tok = cls._extractValueAfterKey(raw_line, "layer_a_epoch")
                if ep_tok.isdigit():
                    epoch_val = int(ep_tok)
            if not sha12_val:
                sh_tok = cls._extractValueAfterKey(raw_line, "prompt_sha12").lower()
                if len(sh_tok) >= 6 and all(c in cls.HEX_CHARS for c in sh_tok):
                    sha12_val = sh_tok[ : 12]
            if epoch_val > 0 and sha12_val:
                break
        return {
            "layer_a_epoch": epoch_val,
            "prompt_sha12": sha12_val,
            "has_epoch_header": epoch_val > 0,
        }

    @classmethod
    def parseDetailsEpoch(cls, markdown_text: str) -> Dict[str, Any]:
        """Extract project_version, layer_b_epoch, and prompt_sha12 from details."""
        lines = str(markdown_text or "").replace("\r\n", "\n").split("\n")[ : cls.HEADER_SCAN_LINES]
        ver_val = epoch_val = h1_ver = 0
        sha12_val = ""
        for raw_line in lines:
            stripped = raw_line.strip()
            if not stripped:
                continue
            if h1_ver == 0 and stripped.startswith("#"):
                m_h1 = cls.H1_VER_RE.match(stripped)
                if m_h1:
                    h1_ver = int(m_h1.group(1))
            if ver_val == 0:
                v_tok = cls._extractValueAfterKey(raw_line, "project_version")
                if v_tok.isdigit():
                    ver_val = int(v_tok)
            if epoch_val == 0:
                ep_tok = cls._extractValueAfterKey(raw_line, "layer_b_epoch")
                if ep_tok.isdigit():
                    epoch_val = int(ep_tok)
            if not sha12_val:
                sh_tok = cls._extractValueAfterKey(raw_line, "prompt_sha12").lower()
                if len(sh_tok) >= 6 and all(c in cls.HEX_CHARS for c in sh_tok):
                    sha12_val = sh_tok[ : 12]
            if ver_val > 0 and epoch_val > 0 and sha12_val:
                break
        return {
            "project_version": ver_val if ver_val > 0 else h1_ver,
            "layer_b_epoch": epoch_val,
            "prompt_sha12": sha12_val,
            "has_layer_b_header": (ver_val > 0 or epoch_val > 0),
        }

    @classmethod
    def formatEpochLines(
        cls, layer_a_epoch: int = DEFAULT_LAYER_A_EPOCH, prompt_sha12: str = ""
    ) -> List[str]:
        """Render canonical zero-backtick metadata bullets for summary files."""
        eff_epoch = cls.normEpoch(layer_a_epoch)
        clean_sha = str(prompt_sha12 or "").strip().lower()[ : 12] or cls.promptSha12("")
        return [
            f"- **layer_a_epoch:** {eff_epoch}",
            f"- **prompt_sha12:** {clean_sha}",
        ]

    @staticmethod
    def _promptLoader(
        projects_root: Optional[Path] = None,
    ) -> workspace.PromptLoader:
        """Return PromptLoader bound to projects_root when charter exists."""
        if projects_root is not None:
            root = Path(projects_root).expanduser().resolve()
            snip = root / "config" / "prompts" / "snippets" / "corpus_layer_a_charter.md"
            if snip.is_file():
                return workspace.PromptLoader(projects_root=root)
        return workspace.PromptLoader()

    @classmethod
    def formatEpochPrompt(
        cls,
        layer_a_epoch: int = DEFAULT_LAYER_A_EPOCH,
        prompt_sha12: str = "",
        projects_root: Optional[Path] = None,
    ) -> str:
        """Render a zero-backtick Turn-1 prompt instruction from corpus_layer_a_charter."""
        eff_epoch = cls.normEpoch(layer_a_epoch)
        clean_sha = str(prompt_sha12 or "").strip().lower()[ : 12] or cls.promptSha12("")
        loader = cls._promptLoader(projects_root)
        snippets = loader.loadSnippets()
        if "corpus_layer_a_charter" not in snippets:
            raise KeyError("Missing prompt snippet: corpus_layer_a_charter")
        charter = loader.expandSnippets(
            snippets["corpus_layer_a_charter"], snippets=snippets, strict=True
        ).strip()
        rendered = charter.replace(
            "- layer_a_epoch: 1", f"- layer_a_epoch: {eff_epoch}"
        ).replace(
            "(12-hex prompt SHA-256 prefix when provided)", clean_sha
        )
        return rendered.replace("\x60", "")

    @staticmethod
    def _nextFreeDest(legacy_dir: Path, base_stem: str) -> Path:
        """Choose a collision-free archive filename inside _legacy_archive/."""
        return LegacyMigrator.nextFreeDest(legacy_dir, base_stem)

    @staticmethod
    def _formatRelPair(
        src_p: Path, dst_p: Path, projects_root: Optional[Path]
    ) -> Tuple[str, str]:
        """Format source and destination paths relative to projects_root."""
        return LegacyMigrator.formatRelPair(src_p, dst_p, projects_root)

    @classmethod
    def promoteSummary(
        cls,
        item_dir: Path,
        dry_run: bool = False,
        projects_root: Optional[Path] = None,
    ) -> Optional[Dict[str, Any]]:
        """Atomically promote legacy Layer-A summary.md to analysis.md."""
        return LegacyMigrator.promoteSummary(
            item_dir, dry_run=dry_run, projects_root=projects_root
        )

    @classmethod
    def archiveOldSummary(
        cls,
        analysis_dir: Path,
        min_epoch: int,
        dry_run: bool = False,
        projects_root: Optional[Path] = None,
        promote_first: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Move analysis.md or legacy summary.md below min_epoch to archive."""
        return LegacyMigrator.rotateAnalysis(
            analysis_dir,
            min_epoch=cls.normEpoch(min_epoch),
            dry_run=dry_run,
            projects_root=projects_root,
            promote_first=promote_first,
        )

    @classmethod
    def archiveOldDetails(
        cls,
        item_dir: Path,
        target_version: int,
        min_epoch: int = DEFAULT_LAYER_B_EPOCH,
        dry_run: bool = False,
        projects_root: Optional[Path] = None,
        promote_legacy: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Rotate superseded details.md and paired Layer-B1 summary.md."""
        return LegacyMigrator.rotateLayerBPair(
            item_dir,
            target_version=target_version,
            min_epoch=cls.normEpoch(min_epoch),
            dry_run=dry_run,
            projects_root=projects_root,
            promote_legacy=promote_legacy,
        )

    @staticmethod
    def hasRecordsSummary(sum_p: Path) -> bool:
        """Return True when summary.md exists and contains [RECORDS_JSONL]."""
        if not sum_p.is_file() or sum_p.stat().st_size == 0:
            return False
        return "[RECORDS_JSONL]" in sum_p.read_text(encoding="utf-8", errors="ignore")

    @classmethod
    def hasTargetDetails(
        cls, item_dir: Path, ver_int: int, min_epoch: int = DEFAULT_LAYER_B_EPOCH
    ) -> bool:
        """Return True when details.md (or legacy _vN) satisfies ver_int."""
        target_v, req_ep = max(1, int(ver_int)), cls.normEpoch(min_epoch)
        base = Path(item_dir)
        unver_p = base / "details.md"
        if unver_p.is_file() and not unver_p.is_symlink() and unver_p.stat().st_size >= cls.MIN_DETAILS_BYTES:
            hdr = cls.parseDetailsEpoch(unver_p.read_text(encoding="utf-8", errors="ignore"))
            cur_ver, cur_ep = int(hdr["project_version"]), int(hdr["layer_b_epoch"])
            if cur_ver > target_v:
                return True
            if cur_ver == target_v:
                return cur_ep >= req_ep if (req_ep > 1 or cur_ep > 0) else True
            if cur_ver == 0 and req_ep <= 1:
                return True
        if req_ep > 1:
            return False
        det_v, act_v = base / f"details_v{target_v}.md", base / f"actions_v{target_v}.md"
        return (det_v.is_file() and det_v.stat().st_size >= cls.MIN_DETAILS_BYTES) or (
            act_v.is_file() and act_v.stat().st_size >= cls.MIN_DETAILS_BYTES
        )

    @classmethod
    def _computeModeNeeds(
        cls,
        a_dir: Path,
        mode: str,
        eligible_hcip: bool,
        force_reanalyze: bool,
        has_archived: bool,
        has_arch_det: bool,
        superseded_dry: bool,
        has_det: bool,
    ) -> Optional[Tuple[bool, bool]]:
        """Compute (needs_turn1, needs_turn2) tuple for one candidate mode."""
        if mode == "summaries_only":
            ok = False if superseded_dry else LegacyMigrator.hasRecordsLayerA(a_dir)
            return (True, False) if (force_reanalyze or has_archived or not ok) else None
        if mode == "details_only":
            ana_p, sum_p = a_dir / "analysis.md", a_dir / "summary.md"
            has_in = (ana_p.is_file() and ana_p.stat().st_size > 0) or (
                sum_p.is_file() and sum_p.stat().st_size > 0
            )
            if not eligible_hcip or not has_in:
                return None
            return (False, True) if (force_reanalyze or has_arch_det or not has_det) else None
        has_la = False if superseded_dry else LegacyMigrator.hasValidLayerA(a_dir)
        needs_t1 = bool(force_reanalyze or has_archived or not has_la)
        needs_t2 = bool(
            eligible_hcip
            and (force_reanalyze or has_archived or has_arch_det or not has_det)
        )
        return (needs_t1, needs_t2) if (needs_t1 or needs_t2) else None

    @classmethod
    def evalCandidateNeeds(
        cls,
        a_dir: Path,
        ver_int: int,
        eligible_hcip: bool,
        force_reanalyze: bool,
        mode: str,
        reanalyze_below_epoch: Optional[int] = None,
        dry_run: bool = False,
        projects_root: Optional[Path] = None,
        archived_details_out: Optional[List[Dict[str, Any]]] = None,
    ) -> Tuple[Optional[Tuple[bool, bool]], Optional[Dict[str, Any]]]:
        """Evaluate (needs_turn1, needs_turn2) and rotate stale artifacts."""
        threshold = cls.normReanalyzeMin(reanalyze_below_epoch)
        archived_rec = (
            cls.archiveOldSummary(
                a_dir, min_epoch=threshold, dry_run=dry_run, projects_root=projects_root
            )
            if (threshold is not None and mode != "details_only")
            else None
        )
        arch_det: Optional[Dict[str, Any]] = None
        if eligible_hcip and mode != "summaries_only":
            arch_det = cls.archiveOldDetails(
                a_dir, target_version=ver_int, dry_run=dry_run, projects_root=projects_root
            )
            if arch_det is not None and archived_details_out is not None:
                archived_details_out.append(arch_det)

        ana_p, sum_p = a_dir / "analysis.md", a_dir / "summary.md"
        det_dry = arch_det is not None and dry_run
        has_b1 = (not ana_p.is_file()) or (
            not det_dry and sum_p.is_file() and sum_p.stat().st_size >= cls.MIN_DETAILS_BYTES
        )
        has_det = False if det_dry else (cls.hasTargetDetails(a_dir, ver_int) and has_b1)
        needs = cls._computeModeNeeds(
            a_dir=a_dir,
            mode=mode,
            eligible_hcip=eligible_hcip,
            force_reanalyze=force_reanalyze,
            has_archived=archived_rec is not None,
            has_arch_det=arch_det is not None,
            superseded_dry=archived_rec is not None and dry_run,
            has_det=has_det,
        )
        return (needs, archived_rec) if needs is not None else (None, archived_rec)

    @classmethod
    def selectPilotItems(
        cls, candidates: Sequence[Mapping[str, Any]], limit: int = 1
    ) -> List[Dict[str, Any]]:
        """Select bounded limit (default 1) newest eligible pilot candidates."""
        cap = max(1, int(limit))
        if not candidates:
            return []
        ranked = sorted(
            (dict(c) for c in candidates),
            key=lambda c: (str(c.get("date_ymd") or ""), float(c.get("sort_epoch") or 0.0), str(c.get("chat_id") or "")),
            reverse=True,
        )
        chosen = ranked[ : cap]
        chosen.sort(key=lambda c: (str(c.get("date_ymd") or ""), str(c.get("chat_id") or "")))
        return chosen

    @staticmethod
    def _readJsonDict(path: Path) -> Dict[str, Any]:
        """Load a JSON dictionary from path safely, returning {} on error."""
        if not path.is_file():
            return {}
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            return loaded if isinstance(loaded, dict) else {}
        except (OSError, ValueError):
            return {}

    @classmethod
    def _detectProjectVer(
        cls, projects_root: Path, project_id: str = "hcip", fallback: int = 12
    ) -> int:
        """Detect active integer major version from project.json or _vN files."""
        data_dir = Path(projects_root).expanduser().resolve() / project_id / "data"
        proj_cfg = cls._readJsonDict(data_dir / "project.json")
        for key in ("major_version", "active_major_version", "active_version"):
            val = proj_cfg.get(key)
            if isinstance(val, int) and not isinstance(val, bool) and val > 0:
                return val
        ver_str = str(proj_cfg.get("version") or "").strip().lstrip("vV").split(".")[0]
        if ver_str.isdigit() and int(ver_str) > 0:
            return int(ver_str)
        ax_cfg = cls._readJsonDict(data_dir / "audio" / "audiox_project.json")
        def_ver = ax_cfg.get("defaultTargetVersion")
        if isinstance(def_ver, int) and not isinstance(def_ver, bool) and def_ver > 0:
            return def_ver
        max_ver = 0
        if data_dir.is_dir():
            for child in data_dir.iterdir():
                m = cls.FILE_VER_RE.search(child.name) if child.is_file() else None
                if m:
                    max_ver = max(max_ver, int(m.group(1)))
        return max_ver if max_ver > 0 else fallback

    @classmethod
    def _probeAttachmentSpec(
        cls,
        data_dir: Path,
        raw_entry: Any,
        ver_int: int,
        active_ver: int,
        project_id: str,
        archive_dirs: Sequence[str],
    ) -> Optional[Path]:
        """Resolve first existing candidate file under data_dir for one spec."""
        if isinstance(raw_entry, str):
            cands = [raw_entry.strip()] if raw_entry.strip() else []
            same_ver_only = False
        elif isinstance(raw_entry, Mapping):
            raw_list = raw_entry.get("candidates") or raw_entry.get("patterns") or []
            cands = [str(x).strip() for x in raw_list if str(x).strip()]
            single = str(raw_entry.get("pattern") or "").strip()
            if single and single not in cands:
                cands.insert(0, single)
            same_ver_only = bool(raw_entry.get("sameVersionOnly"))
        else:
            return None
        if not cands:
            return None

        unver = [c.replace("{PROJECT}", project_id) for c in cands if "{VER}" not in c]
        ver_pats = [c for c in cands if "{VER}" in c]
        is_add = same_ver_only or any("addendum" in c.lower() for c in cands)

        def _expandVer(v_num: int) -> List[str]:
            out: List[str] = []
            for pat in ver_pats:
                hyd = pat.replace("{VER}", str(v_num)).replace("{PROJECT}", project_id)
                out.append(hyd)
                if "/" not in hyd:
                    for arch in archive_dirs:
                        base = arch.replace("{VER}", str(v_num)).replace("{PROJECT}", project_id).strip("/")
                        if base:
                            out.append(f"{base}/{hyd}")
            return out

        probes = (
            [*unver, *_expandVer(ver_int), *(_expandVer(ver_int - 1) if (ver_int > 1 and not is_add) else [])]
            if ver_int >= active_ver
            else [*_expandVer(ver_int), *(unver if not is_add else [])]
        )
        for rel_cand in probes:
            cand_p = data_dir / rel_cand
            if cand_p.is_file() and cand_p.suffix.lower() in cls.ALLOWED_BASELINE_EXTS:
                return cand_p
        return None

    @staticmethod
    def _fallbackSpecs(project_id: str) -> Tuple[Dict[str, Any], ...]:
        """Return default baseline attachment specs when audiox_project lacks list."""
        return (
            {"candidates": ["spec/compiled/llm.md", f"{project_id}_llm_v{{VER}}.md"]},
            {"candidates": ["SPEC_INDEX.md"]},
            {"candidates": ["spec/compiled/master_addendum.md", f"{project_id}_master_v{{VER}}_addendum.md"], "sameVersionOnly": True},
            {"candidates": ["mail/VENDOR_QUOTES_VS_BOM.md"]},
            {"candidates": ["tasks/FUTURE_TICKLERS.md", f"todo/{project_id}_todo_v{{VER}}.md"]},
        )

    @classmethod
    def resolveBaseFiles(
        cls,
        projects_root: Path,
        project_id: str = "hcip",
        version: Optional[int] = None,
    ) -> List[str]:
        """Resolve categorized project.json and audiox_project.json baselines."""
        root = Path(projects_root).expanduser().resolve()
        data_dir = root / project_id / "data"
        proj_cfg = cls._readJsonDict(data_dir / "project.json")
        ax_cfg = cls._readJsonDict(data_dir / "audio" / "audiox_project.json")
        active_ver = cls._detectProjectVer(root, project_id=project_id, fallback=12)
        ver_int = max(1, int(version)) if version is not None else active_ver

        found: List[Path] = [
            root / rel
            for rel in (
                "AGENTS.md", "config/prompts/profiles/gemini_web.md",
                f"{project_id}/docs/AGENTS.md", f"{project_id}/data/{project_id}_analysis.md",
            )
            if (root / rel).is_file()
        ]
        primer_rel = str(ax_cfg.get("primerAttachment") or f"audiox/{project_id}_primer.md").strip()
        for p_cand in (data_dir / primer_rel, data_dir / "audio" / Path(primer_rel).name):
            if p_cand.is_file():
                found.append(p_cand)
                break

        arch_dirs = tuple(ax_cfg.get("legacyArchiveDirs") or cls.DEFAULT_ARCHIVE_DIRS)
        raw_specs = ax_cfg.get("contextAttachments")
        specs = raw_specs if (isinstance(raw_specs, list) and raw_specs) else cls._fallbackSpecs(project_id)
        for spec_entry in specs:
            hit = cls._probeAttachmentSpec(data_dir, spec_entry, ver_int, active_ver, project_id, arch_dirs)
            if hit is not None:
                found.append(hit)

        canon = proj_cfg.get("canonical_paths")
        if isinstance(canon, Mapping) and ver_int >= active_ver:
            has_llm = (data_dir / str(canon.get("llm_md") or "_")).is_file()
            spec_keys = ("llm_md",) if has_llm else ("whitepaper_md", "master_md")
            for c_key in (*spec_keys, "bom_json", "cpa_json"):
                rel_val = str(canon.get(c_key) or "").strip()
                cp = data_dir / rel_val if rel_val else None
                if cp is not None and cp.is_file() and cp.suffix.lower() in cls.ALLOWED_BASELINE_EXTS:
                    found.append(cp)

        if (root / "WORKSPACE_INVENTORY.md").is_file():
            found.append(root / "WORKSPACE_INVENTORY.md")
        deduped: List[str] = []
        for path_obj in found:
            rel_posix = path_obj.resolve().relative_to(root).as_posix()
            if rel_posix != "config/SPRINTS_BACKLOG.md" and rel_posix not in deduped:
                deduped.append(rel_posix)
        return deduped

    # Legacy snake_case 1-line compatibility aliases.
    promote_legacy_summary = promoteSummary
    normalize_epoch = normEpoch
    normalize_reanalyze_threshold = normReanalyzeMin
    compute_prompt_sha12 = promptSha12
    compute_prompt_sha12_from_file = promptSha12File
    parse_summary_epoch_header = parseSummaryEpoch
    parse_details_epoch_header = parseDetailsEpoch
    format_epoch_header_lines = formatEpochLines
    format_prompt_header_directive = formatEpochPrompt
    archive_superseded_summary = archiveOldSummary
    archive_superseded_details = archiveOldDetails
    has_valid_records_summary = hasRecordsSummary
    has_target_details = hasTargetDetails
    evaluate_candidate_needs = evalCandidateNeeds
    select_pilot_candidates = selectPilotItems
    resolve_project_baseline_files = resolveBaseFiles
    _read_json_dict = _readJsonDict
    _detect_project_version = _detectProjectVer
    _probe_attachment_spec = _probeAttachmentSpec
