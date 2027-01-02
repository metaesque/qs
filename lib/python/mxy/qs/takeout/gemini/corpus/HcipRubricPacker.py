"""Compiles synthesis schema rubrics, conversation.md, and 5-file HCIP sync."""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .LegacyMigrator import LegacyMigrator
from .ManifestBuilder import ManifestBuilder
from .StrategyChatExporter import StrategyChatExporter
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs.takeout.gemini import digest  # TranscriptExporter

_ANCHOR_PROJECTS_ROOT = Path(__file__).resolve().parents[8]
_FENCE_RE = re.compile(r"^(\x60{3,}|~{3,})")
_GEAR_SLASH_RE = re.compile(
    r"^(?:\[(?:XHIGH|HIGH|MED|MEDIUM|LOW|NONE)\]"
    r"|/(?:carbon|neon|hydrogen|argon|auto)(?:\s+(?:xhigh|high|medium|med|low|none))?)\s*$",
    re.IGNORECASE,
)
_PROTOCOL_LINE_RE = re.compile(
    r"^(?:\[WMC-KV\b|\[WMC-FILE-PAD\b|\[KV-ACK:|-\s*Attached\s+pack:"
    r"|\U0001f4ca\s*Context\s+Telemetry)"
)
_PACK_BANNER_RE = re.compile(
    r"^(?:#\s*METACLAW\s+(?:MULTI-FILE|DISCOVERY)\s+PACK\b|={24,}\s*$)"
)
_DISC_OPEN_RE = re.compile(
    r"^\[(?:READ|PROBE|EMAIL_READ)(?::[^\]]+)?\](?:\s+.*)?$", re.IGNORECASE
)
_DISC_CLOSE_RE = re.compile(
    r"^\[/(?:READ|PROBE|EMAIL_READ)(?::[^\]]+)?\]\s*$", re.IGNORECASE
)
_MODE_B_OPEN_RE = re.compile(
    r"^\[(?:FILE|PATCH|APPEND|SPRINT|SPRINT_UPDATE|ATTACH|MEM|EXEC|READ|PROBE"
    r"|EMAIL_READ|EMAIL_DRAFT|FORM|TODO|REM|ADD|RFQ)(?::[^\]]+|\s+[^\]]+)?\]\s*$",
    re.IGNORECASE,
)
_MODE_B_CLOSE_RE = re.compile(
    r"^\[/(?:FILE|PATCH|APPEND|SPRINT|SPRINT_UPDATE|ATTACH|MEM|EXEC|READ|PROBE"
    r"|EMAIL_READ|EMAIL_DRAFT|FORM|TODO|REM|ADD|RFQ)(?::[^\]]+)?\]\s*$",
    re.IGNORECASE,
)


class HcipRubricPacker:
    """Packs full 5-file synthesis rubrics and syncs conversation.md views."""

    LAYER_A_FILENAME = "hcip_chat_rubric_layer_a.md"
    LAYER_B_FILENAME = "hcip_chat_rubric_layer_b.md"
    FIVE_FILES = StrategyChatExporter.FIVE_FILES
    SNIPPET_RELS: Tuple[str, ...] = (
        "config/prompts/snippets/corpus_5file_contract.md",
        "config/prompts/snippets/corpus_layer_a_charter.md",
        "config/prompts/snippets/corpus_layer_b_brief_rule.md",
        "config/prompts/snippets/corpus_layer_b_h1_meta.md",
        "config/prompts/snippets/schema_records_jsonl_9kind.md",
        "config/prompts/snippets/schema_person_mem_story.md",
        "config/prompts/snippets/schema_qa_and_gems_index.md",
        "config/prompts/snippets/schema_topics_default_24.md",
    )
    LAYER_A_SOURCES: Tuple[str, ...] = (
        ManifestBuilder.PROMPT_CHAT_T1_REL,
        *SNIPPET_RELS,
    )
    LAYER_B_SOURCES: Tuple[str, ...] = (
        ManifestBuilder.PROMPT_CHAT_T2_REL,
        *SNIPPET_RELS,
    )

    @classmethod
    def rubricPaths(cls, paths: Any) -> Dict[str, Path]:
        """Return canonical Layer-A and Layer-B rubric bundle paths."""
        b_dir = paths.bundlesDir()
        return {
            "layer_a": b_dir / cls.LAYER_A_FILENAME,
            "layer_b": b_dir / cls.LAYER_B_FILENAME,
        }

    @staticmethod
    def _readSourceText(
        projects_root: Path, rel_path: str, fallback_root: Optional[Path]
    ) -> Optional[str]:
        """Read one prompt or schema snippet verbatim from root or fallback."""
        primary = projects_root / rel_path
        if primary.is_file():
            return primary.read_text(encoding="utf-8").strip()
        if fallback_root is not None:
            alt = fallback_root / rel_path
            if alt.is_file():
                return alt.read_text(encoding="utf-8").strip()
        return None

    @classmethod
    def buildRubricText(
        cls,
        projects_root: Path,
        layer: str,
        fallback_root: Optional[Path] = _ANCHOR_PROJECTS_ROOT,
    ) -> Tuple[str, List[str]]:
        """Assemble non-truncated Layer-A or Layer-B synthesis schema rubric."""
        root = Path(projects_root).expanduser().resolve()
        fb = Path(fallback_root).expanduser().resolve() if fallback_root else None
        norm = str(layer or "").strip().lower()
        if norm in ("a", "layer_a", "summaries_only"):
            sources = cls.LAYER_A_SOURCES
            heading = "# HCIP Chat 5-File Synthesis Rubric - Layer A (analysis.md)"
        elif norm in ("b", "layer_b", "details_only"):
            sources = cls.LAYER_B_SOURCES
            heading = (
                "# HCIP Chat 5-File Synthesis Rubric - Layer B "
                "(summary.md + details.md)"
            )
        else:
            raise ValueError(f"Unknown rubric layer: {layer!r}")

        sections: List[str] = [heading]
        included: List[str] = []
        for rel in sources:
            body = cls._readSourceText(root, rel, fb)
            if not body:
                continue
            clean = body.replace("\x60", "'")
            sections.append(f"## Rubric Source: {rel}\n\n{clean}")
            included.append(rel)
        return "\n\n".join(sections).strip() + "\n", included

    @classmethod
    def compileRubrics(
        cls,
        paths: Any,
        *,
        dry_run: bool = False,
        fallback_root: Optional[Path] = _ANCHOR_PROJECTS_ROOT,
    ) -> Dict[str, Any]:
        """Compile and optionally persist Layer-A and Layer-B rubric packs."""
        targets = cls.rubricPaths(paths)
        la_txt, la_srcs = cls.buildRubricText(
            paths.projects_root, "layer_a", fallback_root=fallback_root
        )
        lb_txt, lb_srcs = cls.buildRubricText(
            paths.projects_root, "layer_b", fallback_root=fallback_root
        )
        if not dry_run:
            targets["layer_a"].parent.mkdir(parents=True, exist_ok=True)
            workspace.AtomicFileWriter.write_text_atomic(targets["layer_a"], la_txt)
            workspace.AtomicFileWriter.write_text_atomic(targets["layer_b"], lb_txt)
        return {
            "dry_run": bool(dry_run),
            "layer_a_rel": paths.lexicalRel(targets["layer_a"]),
            "layer_b_rel": paths.lexicalRel(targets["layer_b"]),
            "layer_a_bytes": len(la_txt.encode("utf-8")),
            "layer_b_bytes": len(lb_txt.encode("utf-8")),
            "layer_a_sources": la_srcs,
            "layer_b_sources": lb_srcs,
        }

    @classmethod
    def cleanPromptMd(cls, raw_prompt: str) -> str:
        """Strip stamps, discovery dumps, and attached packs from user prompt."""
        debloated = digest.TranscriptExporter.debloatPromptMd(raw_prompt or "")
        kept: List[str] = []
        in_fence = False
        fence_tok = ""
        in_disc = False
        for ln in debloated.splitlines():
            s = ln.strip()
            if not in_fence and _PACK_BANNER_RE.match(s):
                break
            m_f = _FENCE_RE.match(s)
            if m_f:
                tok = m_f.group(1)
                if not in_fence:
                    in_fence, fence_tok = True, tok
                elif s.startswith(fence_tok[0] * len(fence_tok)):
                    in_fence, fence_tok = False, ""
                kept.append(ln)
                continue
            if not in_fence:
                if not kept and _GEAR_SLASH_RE.match(s):
                    continue
                if _DISC_OPEN_RE.match(s):
                    if " " not in s or not s.lower().startswith("[read] "):
                        in_disc = True
                    continue
                if in_disc:
                    if _DISC_CLOSE_RE.match(s):
                        in_disc = False
                    continue
                if _PROTOCOL_LINE_RE.match(s):
                    continue
            kept.append(ln)
        return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()

    @staticmethod
    def _stripUnfencedModeB(lines: List[str]) -> List[str]:
        """Remove unfenced Mode-B blocks and protocol footers from lines."""
        kept: List[str] = []
        in_mb = False
        for ln in lines:
            s = ln.strip()
            if _MODE_B_OPEN_RE.match(s):
                in_mb = True
                continue
            if in_mb:
                if _MODE_B_CLOSE_RE.match(s):
                    in_mb = False
                continue
            if _PROTOCOL_LINE_RE.match(s):
                continue
            kept.append(ln)
        return kept

    @classmethod
    def cleanResponseMd(cls, raw_response: str) -> str:
        """Preserve full assistant prose/tables while stripping Mode-B fences."""
        lines = (raw_response or "").replace("\r\n", "\n").splitlines()
        out: List[str] = []
        idx = 0
        n = len(lines)
        while idx < n:
            s = lines[idx].strip()
            m_f = _FENCE_RE.match(s)
            if not m_f:
                out.append(lines[idx])
                idx += 1
                continue
            marker = m_f.group(1)
            close_pat = marker[0] * len(marker)
            block = [lines[idx]]
            idx += 1
            has_mode_b = False
            while idx < n:
                bs = lines[idx].strip()
                if _MODE_B_OPEN_RE.match(bs) or _MODE_B_CLOSE_RE.match(bs):
                    has_mode_b = True
                block.append(lines[idx])
                idx += 1
                if bs.startswith(close_pat):
                    break
            if not has_mode_b:
                out.extend(block)
        cleaned = cls._stripUnfencedModeB(out)
        return re.sub(r"\n{3,}", "\n\n", "\n".join(cleaned)).strip()

    @classmethod
    def renderConversation(cls, chat: Any) -> str:
        """Render non-truncated reader-friendly conversation.md for one Chat."""
        title = str(chat.title() or chat.chat_id).replace("\x60", "'").strip()
        start_ymd, end_ymd = chat.dateSpanYmd()
        eff_ymd = end_ymd if (end_ymd and end_ymd != "0000-00-00") else (start_ymd or "unknown")
        turns = list(getattr(chat, "turns", None) or ())
        parts: List[str] = [
            f"# {title}",
            "",
            f"- Chat ID: {chat.chat_id}",
            f"- Date: {eff_ymd}",
            f"- Turns: {len(turns)}",
        ]
        for idx, turn in enumerate(turns, start=1):
            ts = str(getattr(turn, "timestamp_iso", "") or getattr(turn, "date_ymd", "") or "")
            hdr = f"## Turn {idx}" + (f" ({ts})" if ts else "")
            p_txt = cls.cleanPromptMd(str(getattr(turn.prompt, "markdown", "") or ""))
            r_txt = cls.cleanResponseMd(str(getattr(turn.response, "markdown", "") or ""))
            parts.extend(["", hdr, "", "### User", "", p_txt or "(empty prompt)"])
            parts.extend(["", "### Assistant", "", r_txt or "(Mode-B payload elided)"])
        return "\n".join(parts).strip() + "\n"

    @classmethod
    def ensureConversation(
        cls,
        chat: Any,
        paths: Any,
        *,
        dest_dir: Optional[Path] = None,
        dry_run: bool = False,
        force: bool = False,
    ) -> Dict[str, Any]:
        """Write missing conversation.md to analysis and optional HCIP folder."""
        ana_dir = paths.chatAnalysisDir(chat.chat_id).resolve()
        ana_conv = ana_dir / "conversation.md"
        dst_conv = (Path(dest_dir).resolve() / "conversation.md") if dest_dir else None
        have_ana = ana_conv.is_file() and ana_conv.stat().st_size > 0
        have_dst = dst_conv is not None and dst_conv.is_file() and dst_conv.stat().st_size > 0
        if not force and (have_ana or have_dst):
            src = ana_conv if have_ana else dst_conv
            assert src is not None
            body = src.read_text(encoding="utf-8")
            written = False
        else:
            body = cls.renderConversation(chat)
            written = True
        if not dry_run:
            if force or not have_ana:
                ana_dir.mkdir(parents=True, exist_ok=True)
                workspace.AtomicFileWriter.write_text_atomic(ana_conv, body)
            if dst_conv is not None and (force or not have_dst):
                dst_conv.parent.mkdir(parents=True, exist_ok=True)
                workspace.AtomicFileWriter.write_text_atomic(dst_conv, body)
        target = dst_conv if dst_conv is not None else ana_conv
        return {
            "chat_id": str(chat.chat_id),
            "written": written,
            "bytes": len(body.encode("utf-8")),
            "conversation_rel": paths.lexicalRel(target),
        }

    @staticmethod
    def _refreshItemMeta(
        paths: Any, dest_dir: Path, present: Mapping[str, bool]
    ) -> None:
        """Refresh five_files and missing_files inside dest_dir/item_meta.json."""
        meta_p = dest_dir / "item_meta.json"
        if not meta_p.is_file():
            return
        try:
            raw = json.loads(meta_p.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return
        if not isinstance(raw, Mapping):
            return
        five_rels = {
            fn: paths.lexicalRel(dest_dir / fn)
            for fn in StrategyChatExporter.FIVE_FILES
            if present.get(fn)
        }
        missing = [
            fn for fn in StrategyChatExporter.FIVE_FILES if not present.get(fn)
        ]
        updated = {
            **dict(raw),
            "five_files": five_rels,
            "missing_files": missing,
            "five_file_complete": len(missing) == 0,
        }
        if updated != dict(raw):
            workspace.AtomicFileWriter.write_json_atomic(meta_p, updated)

    @classmethod
    def syncFiveFiles(
        cls,
        paths: Any,
        chat_id: str,
        *,
        dest_dir: Optional[Path] = None,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Synchronize 5-file artifacts across analysis and HCIP chat folders."""
        ana_dir = paths.chatAnalysisDir(chat_id).resolve()
        dst_dir = Path(dest_dir).resolve() if dest_dir is not None else None
        roots = [d for d in (dst_dir, ana_dir) if d is not None]
        for r_dir in roots:
            if r_dir.is_dir():
                LegacyMigrator.promoteSummary(r_dir, dry_run=dry_run)
        present: Dict[str, bool] = {}
        for fn in cls.FIVE_FILES:
            sources = [
                d / fn
                for d in roots
                if (d / fn).is_file() and (d / fn).stat().st_size > 0
            ]
            if not sources:
                present[fn] = False
                continue
            present[fn] = True
            if dry_run:
                continue
            body = sources[0].read_text(encoding="utf-8")
            for target_root in roots:
                tp = target_root / fn
                if not tp.is_file() or tp.stat().st_size == 0:
                    target_root.mkdir(parents=True, exist_ok=True)
                    workspace.AtomicFileWriter.write_text_atomic(tp, body)
        if not dry_run and dst_dir is not None:
            cls._refreshItemMeta(paths, dst_dir, present)
        missing = [fn for fn in cls.FIVE_FILES if not present.get(fn)]
        return {
            "chat_id": str(chat_id),
            "present": present,
            "missing_files": missing,
            "five_file_complete": len(missing) == 0,
        }
