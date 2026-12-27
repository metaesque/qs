"""Idempotent legacy Layer-A summary.md migrator and paired epoch rotator."""

from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple


class LegacyMigrator:
    """Promotes legacy Layer-A summaries and rotates 5-file epoch artifacts."""

    ANALYSIS_MD: str = "analysis.md"
    SUMMARY_MD: str = "summary.md"
    DETAILS_MD: str = "details.md"
    LEGACY_ARCHIVE_DIRNAME: str = "_legacy_archive"
    HEADER_SCAN_LINES: int = 40
    MIN_BRIEF_BYTES: int = 80
    MIN_LAYER_A_BYTES: int = 200
    HEX_CHARS = frozenset("0123456789abcdef")
    H1_VER_RE = re.compile(r"^#\s+[^\n]*\bv(\d+)\b", re.IGNORECASE)
    SKIP_DIRS = frozenset({"_legacy_archive", "legacy", "old", ".git", "__pycache__"})

    @staticmethod
    def _normEpoch(raw_epoch: Optional[int], default: int = 1) -> int:
        """Validate and normalize a positive integer epoch threshold."""
        if raw_epoch is None:
            return default
        if isinstance(raw_epoch, bool):
            raise ValueError("epoch must be an integer >= 1, not bool.")
        val = int(raw_epoch)
        if val < 1:
            raise ValueError(f"epoch must be >= 1; got {raw_epoch!r}.")
        return val

    @staticmethod
    def _readText(path: Path) -> str:
        """Read UTF-8 text from path safely, returning empty string on error."""
        if not path.is_file() or path.is_symlink():
            return ""
        try:
            return path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return ""

    @staticmethod
    def _extractVal(line: str, key_lower: str) -> str:
        """Extract leading alphanumeric value after key_lower and ':' or '='."""
        cleaned = line.replace("*", " ").replace("\x60", " ")
        idx = cleaned.lower().find(key_lower)
        if idx < 0:
            return ""
        tail = cleaned[idx + len(key_lower) : ].lstrip(" _\t")
        if not tail or tail[0] not in (":", "="):
            return ""
        chars: List[str] = []
        for ch in tail[1 : ].lstrip(" _\t"):
            if ch.isalnum():
                chars.append(ch)
            else:
                break
        return "".join(chars)

    @classmethod
    def parseLayerA(cls, markdown_text: str) -> Dict[str, Any]:
        """Extract layer_a_epoch and prompt_sha12 from top header lines."""
        lines = (
            str(markdown_text or "")
            .replace("\r\n", "\n")
            .split("\n")[ : cls.HEADER_SCAN_LINES]
        )
        epoch_val = 0
        sha12_val = ""
        for raw_line in lines:
            if not raw_line.strip():
                continue
            if epoch_val == 0:
                ep_tok = cls._extractVal(raw_line, "layer_a_epoch")
                if ep_tok.isdigit():
                    epoch_val = int(ep_tok)
            if not sha12_val:
                sh_tok = cls._extractVal(raw_line, "prompt_sha12").lower()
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
    def parseLayerB(cls, markdown_text: str) -> Dict[str, Any]:
        """Extract project_version, layer_b_epoch, and prompt_sha12 from header."""
        lines = (
            str(markdown_text or "")
            .replace("\r\n", "\n")
            .split("\n")[ : cls.HEADER_SCAN_LINES]
        )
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
                v_tok = cls._extractVal(raw_line, "project_version")
                if v_tok.isdigit():
                    ver_val = int(v_tok)
            if epoch_val == 0:
                ep_tok = cls._extractVal(raw_line, "layer_b_epoch")
                if ep_tok.isdigit():
                    epoch_val = int(ep_tok)
            if not sha12_val:
                sh_tok = cls._extractVal(raw_line, "prompt_sha12").lower()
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
    def isLegacyText(cls, markdown_text: str) -> bool:
        """Return True if text carries [RECORDS_JSONL] or layer_a_epoch header."""
        txt = str(markdown_text or "")
        if not txt.strip():
            return False
        if "[RECORDS_JSONL]" in txt:
            return True
        if cls.parseLayerB(txt)["has_layer_b_header"]:
            return False
        return bool(cls.parseLayerA(txt)["has_epoch_header"])

    @classmethod
    def isLegacySummary(cls, item_dir: Path) -> bool:
        """Return True if summary.md is legacy Layer-A and analysis.md is absent."""
        a_dir = Path(item_dir)
        ana_p = a_dir / cls.ANALYSIS_MD
        sum_p = a_dir / cls.SUMMARY_MD
        if ana_p.is_file() or not sum_p.is_file() or sum_p.is_symlink():
            return False
        return cls.isLegacyText(cls._readText(sum_p))

    @staticmethod
    def nextFreeDest(legacy_dir: Path, base_stem: str) -> Path:
        """Choose a collision-free archive filename inside _legacy_archive/."""
        cand = legacy_dir / f"{base_stem}.md"
        if not cand.exists():
            return cand
        seq = 1
        while True:
            numbered = legacy_dir / f"{base_stem}_{seq}.md"
            if not numbered.exists():
                return numbered
            seq += 1

    @staticmethod
    def formatRelPair(
        src_p: Path, dst_p: Path, projects_root: Optional[Path] = None
    ) -> Tuple[str, str]:
        """Format source and destination paths relative to projects_root."""
        if projects_root is None:
            return src_p.as_posix(), dst_p.as_posix()
        root = Path(projects_root).expanduser().resolve()
        src_abs = src_p.parent.resolve() / src_p.name
        dst_abs = dst_p.parent.resolve() / dst_p.name
        try:
            return (
                src_abs.relative_to(root).as_posix(),
                dst_abs.relative_to(root).as_posix(),
            )
        except ValueError:
            return src_p.as_posix(), dst_p.as_posix()

    @classmethod
    def promoteSummary(
        cls,
        item_dir: Path,
        dry_run: bool = False,
        projects_root: Optional[Path] = None,
    ) -> Optional[Dict[str, Any]]:
        """Atomically promote legacy Layer-A summary.md to analysis.md."""
        a_dir = Path(item_dir)
        if not cls.isLegacySummary(a_dir):
            return None
        sum_p = a_dir / cls.SUMMARY_MD
        ana_p = a_dir / cls.ANALYSIS_MD
        raw_txt = cls._readText(sum_p)
        hdr = cls.parseLayerA(raw_txt)
        src_rel, dst_rel = cls.formatRelPair(sum_p, ana_p, projects_root)
        if not dry_run:
            sum_p.rename(ana_p)
        return {
            "item_id": a_dir.name,
            "promoted": True,
            "layer_a_epoch": int(hdr["layer_a_epoch"]),
            "prompt_sha12": str(hdr["prompt_sha12"]),
            "has_records_jsonl": "[RECORDS_JSONL]" in raw_txt,
            "source_rel": src_rel,
            "target_rel": dst_rel,
            "dry_run": bool(dry_run),
        }

    @classmethod
    def promoteTree(
        cls,
        root_dir: Path,
        dry_run: bool = False,
        projects_root: Optional[Path] = None,
    ) -> List[Dict[str, Any]]:
        """Scan item subdirectories under root_dir and promote legacy summaries."""
        base = Path(root_dir)
        if not base.is_dir():
            return []
        candidates: List[Path] = [base]
        for child in sorted(base.iterdir(), key=lambda p: p.name):
            if not child.is_dir() or child.name.startswith(".") or child.name in cls.SKIP_DIRS:
                continue
            candidates.append(child)
            for sub in sorted(child.iterdir(), key=lambda p: p.name):
                if sub.is_dir() and not sub.name.startswith(".") and sub.name not in cls.SKIP_DIRS:
                    candidates.append(sub)
        promoted: List[Dict[str, Any]] = []
        for cand_dir in candidates:
            res = cls.promoteSummary(cand_dir, dry_run=dry_run, projects_root=projects_root)
            if res is not None:
                promoted.append(res)
        return promoted

    @classmethod
    def rotateAnalysis(
        cls,
        item_dir: Path,
        min_epoch: int,
        dry_run: bool = False,
        projects_root: Optional[Path] = None,
        promote_first: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """Rotate analysis.md (or legacy summary.md) below min_epoch to archive."""
        threshold = cls._normEpoch(min_epoch)
        a_dir = Path(item_dir)
        if promote_first and not dry_run:
            cls.promoteSummary(a_dir, dry_run=False, projects_root=projects_root)

        ana_p = a_dir / cls.ANALYSIS_MD
        sum_p = a_dir / cls.SUMMARY_MD
        if ana_p.is_file() and not ana_p.is_symlink():
            src_p, stem_prefix = ana_p, "analysis"
        elif sum_p.is_file() and not sum_p.is_symlink():
            sum_txt = cls._readText(sum_p)
            if cls.parseLayerB(sum_txt)["has_layer_b_header"] and "[RECORDS_JSONL]" not in sum_txt:
                return None
            src_p = sum_p
            stem_prefix = "analysis" if (promote_first and cls.isLegacyText(sum_txt)) else "summary"
        else:
            return None

        hdr = cls.parseLayerA(cls._readText(src_p))
        cur_epoch = int(hdr["layer_a_epoch"])
        if cur_epoch >= threshold:
            return None

        prev_sha = str(hdr["prompt_sha12"])
        sha_part = f"_{prev_sha}" if prev_sha else ""
        legacy_dir = a_dir / cls.LEGACY_ARCHIVE_DIRNAME
        dest_p = cls.nextFreeDest(legacy_dir, f"{stem_prefix}_epoch{cur_epoch}{sha_part}")
        src_rel, dst_rel = cls.formatRelPair(src_p, dest_p, projects_root)
        if not dry_run:
            legacy_dir.mkdir(parents=True, exist_ok=True)
            src_p.rename(dest_p)
        return {
            "chat_id": a_dir.name,
            "item_id": a_dir.name,
            "artifact": src_p.name,
            "previous_epoch": cur_epoch,
            "previous_prompt_sha12": prev_sha,
            "source_rel": src_rel,
            "archived_rel": dst_rel,
            "dry_run": bool(dry_run),
        }

    @classmethod
    def _rotatePairedSummary(
        cls,
        a_dir: Path,
        cur_ver: int,
        eff_ep: int,
        fallback_sha: str,
        dry_run: bool,
        projects_root: Optional[Path],
    ) -> Tuple[str, str]:
        """Rotate paired Layer-B1 summary.md alongside superseded details.md."""
        sum_p = a_dir / cls.SUMMARY_MD
        ana_p = a_dir / cls.ANALYSIS_MD
        if not sum_p.is_file() or sum_p.is_symlink():
            return "", ""
        sum_txt = cls._readText(sum_p)
        if cls.isLegacyText(sum_txt):
            return "", ""
        sum_b = cls.parseLayerB(sum_txt)
        if not (ana_p.is_file() or sum_b["has_layer_b_header"]):
            return "", ""

        s_ver = int(sum_b["project_version"]) if int(sum_b["project_version"]) > 0 else cur_ver
        s_ep = int(sum_b["layer_b_epoch"]) if int(sum_b["layer_b_epoch"]) > 0 else eff_ep
        s_sha = str(sum_b["prompt_sha12"]) or fallback_sha or "nohash"
        legacy_dir = a_dir / cls.LEGACY_ARCHIVE_DIRNAME
        dest_p = cls.nextFreeDest(legacy_dir, f"summary_v{s_ver}_epoch{s_ep}_{s_sha}")
        src_rel, dst_rel = cls.formatRelPair(sum_p, dest_p, projects_root)
        if not dry_run:
            legacy_dir.mkdir(parents=True, exist_ok=True)
            sum_p.rename(dest_p)
        return src_rel, dst_rel

    @classmethod
    def rotateLayerBPair(
        cls,
        item_dir: Path,
        target_version: int,
        min_epoch: int = 1,
        dry_run: bool = False,
        projects_root: Optional[Path] = None,
        promote_legacy: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """Rotate superseded details.md and paired Layer-B1 summary.md."""
        ver_int = max(1, int(target_version))
        req_epoch = cls._normEpoch(min_epoch)
        a_dir = Path(item_dir)
        promoted_rel = ""
        if promote_legacy:
            prom = cls.promoteSummary(a_dir, dry_run=dry_run, projects_root=projects_root)
            if prom is not None:
                promoted_rel = str(prom["target_rel"])

        det_p = a_dir / cls.DETAILS_MD
        if not det_p.is_file() or det_p.is_symlink():
            return None
        hdr = cls.parseLayerB(cls._readText(det_p))
        cur_ver, cur_epoch = int(hdr["project_version"]), int(hdr["layer_b_epoch"])
        ver_stale = cur_ver > 0 and cur_ver < ver_int
        epoch_stale = cur_ver <= ver_int and (
            (req_epoch > 1 and cur_epoch < req_epoch)
            or (cur_ver == ver_int and cur_epoch > 0 and cur_epoch < req_epoch)
        )
        if not (ver_stale or epoch_stale):
            return None

        prev_sha = str(hdr["prompt_sha12"])
        eff_ep = cur_epoch if cur_epoch > 0 else 0
        legacy_dir = a_dir / cls.LEGACY_ARCHIVE_DIRNAME
        dest_p = cls.nextFreeDest(
            legacy_dir, f"details_v{cur_ver}_epoch{eff_ep}_{prev_sha or 'nohash'}"
        )
        src_rel, dst_rel = cls.formatRelPair(det_p, dest_p, projects_root)
        if not dry_run:
            legacy_dir.mkdir(parents=True, exist_ok=True)
            det_p.rename(dest_p)
        sum_src_rel, sum_dst_rel = cls._rotatePairedSummary(
            a_dir, cur_ver, eff_ep, prev_sha, dry_run, projects_root
        )
        return {
            "item_id": a_dir.name,
            "previous_version": cur_ver,
            "previous_epoch": eff_ep,
            "previous_prompt_sha12": prev_sha,
            "source_rel": src_rel,
            "archived_rel": dst_rel,
            "summary_source_rel": sum_src_rel,
            "archived_summary_rel": sum_dst_rel,
            "promoted_rel": promoted_rel,
            "dry_run": bool(dry_run),
        }

    @classmethod
    def hasRecordsLayerA(cls, item_dir: Path) -> bool:
        """Return True when analysis.md (or legacy summary.md) has RECORDS_JSONL."""
        a_dir = Path(item_dir)
        ana_p = a_dir / cls.ANALYSIS_MD
        if ana_p.is_file() and not ana_p.is_symlink():
            return "[RECORDS_JSONL]" in cls._readText(ana_p)
        sum_p = a_dir / cls.SUMMARY_MD
        if sum_p.is_file() and not sum_p.is_symlink():
            return "[RECORDS_JSONL]" in cls._readText(sum_p)
        return False

    @classmethod
    def hasValidLayerA(cls, item_dir: Path) -> bool:
        """Return True when item_dir has >=200B or RECORDS_JSONL Layer-A output."""
        a_dir = Path(item_dir)
        ana_p = a_dir / cls.ANALYSIS_MD
        if ana_p.is_file() and not ana_p.is_symlink():
            return ana_p.stat().st_size >= cls.MIN_LAYER_A_BYTES or (
                "[RECORDS_JSONL]" in cls._readText(ana_p)
            )
        sum_p = a_dir / cls.SUMMARY_MD
        if sum_p.is_file() and not sum_p.is_symlink():
            return sum_p.stat().st_size >= cls.MIN_LAYER_A_BYTES or (
                "[RECORDS_JSONL]" in cls._readText(sum_p)
            )
        return False

    is_legacy_summary = isLegacySummary
    promote_legacy_summary = promoteSummary
    promote_tree = promoteTree
    rotate_superseded_analysis = rotateAnalysis
    rotate_layer_b_pair = rotateLayerBPair
    has_records_layer_a = hasRecordsLayerA
    has_valid_layer_a = hasValidLayerA
