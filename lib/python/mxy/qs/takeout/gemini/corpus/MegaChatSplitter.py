"""Splits >200 KB QS chat and AudioX transcripts into <=180 KB bounded parts."""

from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from mxy.core import workspace  # PromptLoader


class MegaChatSplitter:
    """Partitions oversized chat and AudioX transcripts into <=180 KB sprint parts."""

    MAX_SINGLE_ENTRY_BYTES: int = 200 * 1024
    MAX_PART_CHUNK_BYTES: int = 180 * 1024
    TURN_SEP: str = "\n\n---\n\n"
    WRAPPER_RESERVE_BYTES: int = 512
    WAVE_BANNER_RESERVE_BYTES: int = 256
    MAX_REPEATED_HEADER_BYTES: int = 16 * 1024

    @classmethod
    def _effectiveEntryCap(cls, max_single_bytes: Optional[int] = None) -> int:
        """Compute per-entry UTF-8 ceiling reserving wave-banner bytes below 200 KB."""
        raw_cap = max(2048, int(max_single_bytes or cls.MAX_SINGLE_ENTRY_BYTES))
        reserve = min(cls.WAVE_BANNER_RESERVE_BYTES, raw_cap // 8)
        return max(1024, raw_cap - reserve)

    @staticmethod
    def _splitOversizedLine(line: str, max_bytes: int) -> List[str]:
        """Slice a line exceeding max_bytes cleanly on UTF-8 character boundaries."""
        limit = max(64, int(max_bytes))
        if len(line.encode("utf-8")) <= limit:
            return [line]
        slices: List[str] = []
        buf: List[str] = []
        cur_b = 0
        for ch in line:
            ch_b = len(ch.encode("utf-8"))
            if buf and cur_b + ch_b > limit:
                chunk = "".join(buf)
                ws = chunk.rfind(" ")
                if ws > len(chunk) // 2:
                    slices.append(chunk[ : ws])
                    rem = chunk[ws + 1 : ] + ch
                    buf, cur_b = [rem], len(rem.encode("utf-8"))
                else:
                    slices.append(chunk)
                    buf, cur_b = [ch], ch_b
            else:
                buf.append(ch)
                cur_b += ch_b
        if buf:
            slices.append("".join(buf))
        return slices

    @classmethod
    def _splitBlockByLines(cls, text: str, max_bytes: int) -> List[str]:
        """Split text on whole-line boundaries so every chunk stays <= max_bytes."""
        limit = max(64, int(max_bytes))
        raw_lines = text.splitlines(keepends=False)
        if not raw_lines:
            return []
        chunks: List[str] = []
        cur_lines: List[str] = []
        cur_bytes = 0
        for raw_ln in raw_lines:
            for ln in cls._splitOversizedLine(raw_ln, limit):
                ln_b = len(ln.encode("utf-8"))
                sep_b = 1 if cur_lines else 0
                if cur_lines and cur_bytes + sep_b + ln_b > limit:
                    chunks.append("\n".join(cur_lines))
                    cur_lines, cur_bytes = [ln], ln_b
                else:
                    cur_lines.append(ln)
                    cur_bytes += sep_b + ln_b
        if cur_lines:
            chunks.append("\n".join(cur_lines))
        return chunks

    @classmethod
    def _wrapBoundedBody(
        cls, begin_line: str, body: str, end_line: str, max_entry_bytes: int
    ) -> Tuple[str, int]:
        """Wrap body inside begin/end markers while clamping to <= max_entry_bytes."""
        clean_body = body.strip()
        wrapped = f"{begin_line}\n\n{clean_body}\n\n{end_line}"
        w_bytes = len(wrapped.encode("utf-8"))
        if w_bytes <= max_entry_bytes:
            return wrapped, w_bytes
        overhead = len(f"{begin_line}\n\n\n\n{end_line}".encode("utf-8")) + 16
        inner_cap = max(64, max_entry_bytes - overhead)
        clipped = cls._splitBlockByLines(clean_body, inner_cap)[0] if clean_body else ""
        bounded = f"{begin_line}\n\n{clipped}\n\n{end_line}"
        return bounded, len(bounded.encode("utf-8"))

    @classmethod
    def splitParts(
        cls,
        transcript_md: str,
        context_md: str = "",
        max_part_bytes: Optional[int] = None,
    ) -> List[str]:
        """Split an oversized transcript on turn boundaries with line fallback."""
        cap = max(1024, int(max_part_bytes or cls.MAX_PART_CHUNK_BYTES))
        stripped, ctx_clean = transcript_md.strip(), context_md.strip()
        ctx_pfx = f"### Human Context (context.md)\n{ctx_clean}{cls.TURN_SEP}" if ctx_clean else ""
        if not stripped:
            return cls._splitBlockByLines(ctx_pfx.rstrip(), cap) if ctx_clean else [""]

        sections = stripped.split(cls.TURN_SEP)
        if len(sections) >= 2 and sections[0].lstrip().startswith("# "):
            cand_hdr = ctx_pfx + sections[0].strip()
            blocks = [s.strip() for s in sections[1 : ] if s.strip()]
        else:
            cand_hdr = ctx_pfx.rstrip()
            blocks = [s.strip() for s in sections if s.strip()]

        hdr_pfx = f"{cand_hdr}{cls.TURN_SEP}" if cand_hdr else ""
        hdr_bytes = len(hdr_pfx.encode("utf-8"))
        if hdr_bytes > min(cap // 4, cls.MAX_REPEATED_HEADER_BYTES) or not blocks:
            full_doc = f"{ctx_pfx}{stripped}" if ctx_pfx else stripped
            return [full_doc] if len(full_doc.encode("utf-8")) <= cap else cls._splitBlockByLines(full_doc, cap)

        budget = cap - hdr_bytes
        sep_bytes = len(cls.TURN_SEP.encode("utf-8"))
        parts: List[str] = []
        cur_blocks: List[str] = []
        cur_bytes = 0
        for blk in blocks:
            b_bytes = len(blk.encode("utf-8"))
            if b_bytes > budget:
                if cur_blocks:
                    parts.append(f"{hdr_pfx}{cls.TURN_SEP.join(cur_blocks)}")
                    cur_blocks, cur_bytes = [], 0
                parts.extend(f"{hdr_pfx}{lc}" for lc in cls._splitBlockByLines(blk, budget))
                continue
            added = (sep_bytes + b_bytes) if cur_blocks else b_bytes
            if cur_blocks and cur_bytes + added > budget:
                parts.append(f"{hdr_pfx}{cls.TURN_SEP.join(cur_blocks)}")
                cur_blocks, cur_bytes = [blk], b_bytes
            else:
                cur_blocks.append(blk)
                cur_bytes += added
        if cur_blocks:
            parts.append(f"{hdr_pfx}{cls.TURN_SEP.join(cur_blocks)}")
        return parts

    @staticmethod
    def hasPartSummaries(part_paths: Sequence[Path], transcript_mtime: float) -> bool:
        """Return True when every expected summary_part_XX_of_YY.md is fresh."""
        return bool(part_paths) and all(
            p.is_file() and p.stat().st_size >= 200 and p.stat().st_mtime >= transcript_mtime - 0.5
            for p in part_paths
        )

    @classmethod
    def _splitGroupedSession(
        cls, paths: Any, sess: Mapping[str, Any], entry_cap: int, part_cap: int
    ) -> Tuple[List[Tuple[Mapping[str, Any], str, int]], List[Tuple[Mapping[str, Any], str, int]]]:
        """Decompose an oversized grouped session into single-chat entries."""
        norm_all: List[Tuple[Mapping[str, Any], str, int]] = []
        seg_all: List[Tuple[Mapping[str, Any], str, int]] = []
        t1_base = dict(sess.get("turn_1") or {})
        t2_base = dict(sess["turn_2"]) if isinstance(sess.get("turn_2"), Mapping) else None
        is_sum_only = str(sess.get("session_mode") or "").endswith("_summary_1_turn")
        solo_mode = "solo_summary_1_turn" if is_sum_only else "solo_2_turn"
        for cid in sess.get("chat_ids") or ():
            cid_str = str(cid)
            t1_outs = [p for p in (t1_base.get("expected_outputs") or ()) if f"/{cid_str}/" in str(p)]
            sub_t2 = None
            if t2_base is not None and not is_sum_only:
                t2_outs = [p for p in (t2_base.get("expected_outputs") or ()) if f"/{cid_str}/" in str(p)]
                if t2_outs:
                    sub_t2 = {**t2_base, "expected_outputs": t2_outs}
            sub_sess = {
                **dict(sess), "chat_ids": [cid_str], "session_mode": solo_mode,
                "turn_1": {**t1_base, "expected_outputs": t1_outs or [f"qs/data/analysis/{cid_str}/analysis.md"]},
                "turn_2": sub_t2,
            }
            n_sub, s_sub = cls.expandSession(paths, sub_sess, entry_cap, part_cap)
            norm_all.extend(n_sub)
            seg_all.extend(s_sub)
        return norm_all, seg_all

    @classmethod
    def _discoverPartPaths(
        cls, item_dir: Path, transcript_mtime: float, expected_total: int
    ) -> Optional[List[Path]]:
        """Return complete fresh analysis_part (or legacy summary_part) paths."""
        for stem in ("analysis_part", "summary_part"):
            if expected_total > 1:
                primary = [
                    item_dir / f"{stem}_{i :02d}_of_{expected_total :02d}.md"
                    for i in range(1, expected_total + 1)
                ]
                if cls.hasPartSummaries(primary, transcript_mtime):
                    return primary
            if not item_dir.is_dir():
                continue
            for first_p in sorted(item_dir.glob(f"{stem}_01_of_*.md")):
                m = re.match(rf"^{stem}_01_of_(\d+)\.md$", first_p.name)
                if not m:
                    continue
                cand_tot = int(m.group(1))
                if cand_tot <= 1 or cand_tot == expected_total:
                    continue
                cands = [
                    item_dir / f"{stem}_{i :02d}_of_{cand_tot :02d}.md"
                    for i in range(1, cand_tot + 1)
                ]
                if cls.hasPartSummaries(cands, transcript_mtime):
                    return cands
        return None

    @classmethod
    def _fusePartSummaries(
        cls, part_paths: Sequence[Path], consol_tag: str, eff_cap: int
    ) -> Tuple[str, int]:
        """Fuse completed part summaries into one <= eff_cap consolidated entry."""
        n_parts = len(part_paths)
        begin_ln, end_ln = f"===== BEGIN {consol_tag} (1..{n_parts}) =====", f"===== END {consol_tag} ====="
        sections = [
            f"### Part {i}/{n_parts} Digest ({p.name})\n\n{p.read_text(encoding='utf-8').strip()}"
            for i, p in enumerate(part_paths, start=1)
        ]
        full_wrapped = f"{begin_ln}\n\n{cls.TURN_SEP.join(sections)}\n\n{end_ln}"
        if len(full_wrapped.encode("utf-8")) <= eff_cap:
            return full_wrapped, len(full_wrapped.encode("utf-8"))
        wrap_ov = len(f"{begin_ln}\n\n\n\n{end_ln}".encode("utf-8")) + 32
        sep_tot = len(cls.TURN_SEP.encode("utf-8")) * max(0, n_parts - 1)
        per_cap = max(128, (eff_cap - wrap_ov - sep_tot) // max(1, n_parts))
        trimmed = [cls._splitBlockByLines(sec, per_cap)[0] for sec in sections]
        return cls._wrapBoundedBody(begin_ln, cls.TURN_SEP.join(trimmed), end_ln, eff_cap)

    @classmethod
    def _buildTwoPassEntries(
        cls, base_item: Mapping[str, Any], raw_t: str, raw_c: str,
        trans_mtime: float, item_dir: Path, out_rel_prefix: str,
        begin_tag: str, consol_tag: str, eff_cap: int, part_cap: int, is_chat: bool,
    ) -> Tuple[List[Tuple[Mapping[str, Any], str, int]], List[Tuple[Mapping[str, Any], str, int]]]:
        """Build Pass-1 analysis_part entries or Pass-2 consolidated digest entry."""
        wrap_pad = len(
            f"===== BEGIN {begin_tag} (PART 99 OF 99) =====\n\n\n\n"
            f"===== END {begin_tag} (PART 99 OF 99) =====".encode("utf-8")
        ) + 32
        part_texts = cls.splitParts(raw_t, raw_c, max_part_bytes=min(part_cap, max(512, eff_cap - wrap_pad)))
        total_p = len(part_texts)
        done_paths = cls._discoverPartPaths(item_dir, trans_mtime, total_p)
        if done_paths is not None:
            wrapped, w_bytes = cls._fusePartSummaries(done_paths, consol_tag, eff_cap)
            return [({**dict(base_item), "_from_part_summaries": len(done_paths)}, wrapped, w_bytes)], []

        seg_entries: List[Tuple[Mapping[str, Any], str, int]] = []
        for idx, p_txt in enumerate(part_texts, start=1):
            out_rel = f"{out_rel_prefix}/analysis_part_{idx :02d}_of_{total_p :02d}.md"
            p_chunk, p_bytes = cls._wrapBoundedBody(
                f"===== BEGIN {begin_tag} (PART {idx} OF {total_p}) =====",
                p_txt,
                f"===== END {begin_tag} (PART {idx} OF {total_p}) =====",
                eff_cap,
            )
            if is_chat:
                p_obj: Dict[str, Any] = {
                    **dict(base_item), "_part_index": idx, "_part_total": total_p,
                    "turn_1": {**dict(base_item["turn_1"]), "expected_outputs": [out_rel]}, "turn_2": None,
                }
            else:
                p_obj = {**dict(base_item), "_part_index": idx, "_part_total": total_p, "expected_outputs": [out_rel]}
            seg_entries.append((p_obj, p_chunk, p_bytes))
        return [], seg_entries

    @classmethod
    def expandSession(
        cls, paths: Any, sess: Mapping[str, Any],
        max_single_bytes: Optional[int] = None, max_part_bytes: Optional[int] = None,
    ) -> Tuple[List[Tuple[Mapping[str, Any], str, int]], List[Tuple[Mapping[str, Any], str, int]]]:
        """Return (normal_or_consolidated_entries, pass1_part_entries) <=200 KB."""
        raw_cap = max(2048, int(max_single_bytes or cls.MAX_SINGLE_ENTRY_BYTES))
        eff_cap = cls._effectiveEntryCap(raw_cap)
        part_cap = min(int(max_part_bytes or cls.MAX_PART_CHUNK_BYTES), max(1024, eff_cap - cls.WRAPPER_RESERVE_BYTES))
        cids = list(sess.get("chat_ids") or ())
        chunks: List[str] = []
        raw_t = raw_c = ""
        trans_mtime = 0.0

        for cid in cids:
            a_dir = paths.chat_analysis_dir(cid)
            trans_p = a_dir / "transcript.md"
            trans_mtime = trans_p.stat().st_mtime
            raw_t = trans_p.read_text(encoding="utf-8")
            c_path = a_dir / "context.md"
            raw_c = c_path.read_text(encoding="utf-8").strip() if c_path.is_file() else ""
            body = f"### Human Context (context.md)\n{raw_c}{cls.TURN_SEP}{raw_t}" if raw_c else raw_t
            chunks.append(f"===== BEGIN CHAT_ID: {cid} =====\n\n{body.strip()}\n\n===== END CHAT_ID: {cid} =====")

        joined = "\n\n".join(chunks)
        j_bytes = len(joined.encode("utf-8"))
        if j_bytes <= eff_cap or not cids:
            return [(sess, joined, j_bytes)], []
        if len(cids) > 1:
            return cls._splitGroupedSession(paths, sess, raw_cap, part_cap)
        cid = str(cids[0])
        return cls._buildTwoPassEntries(
            sess, raw_t, raw_c, trans_mtime, paths.chat_analysis_dir(cid),
            f"qs/data/analysis/{cid}", f"CHAT_ID: {cid}", f"CHAT_PART_SUMMARIES: {cid}",
            eff_cap, part_cap, is_chat=True,
        )

    @classmethod
    def expandAudioxItem(
        cls, projects_root: Path, audiox_root: Path, item: Mapping[str, Any],
        max_single_bytes: Optional[int] = None, max_part_bytes: Optional[int] = None,
    ) -> Tuple[List[Tuple[Mapping[str, Any], str, int]], List[Tuple[Mapping[str, Any], str, int]]]:
        """Return (normal_or_consolidated_entries, pass1_part_entries) for AudioX."""
        root = Path(projects_root).expanduser().resolve()
        ax_root = Path(audiox_root).expanduser().resolve()
        eff_cap = cls._effectiveEntryCap(max_single_bytes)
        part_cap = min(int(max_part_bytes or cls.MAX_PART_CHUNK_BYTES), max(1024, eff_cap - cls.WRAPPER_RESERVE_BYTES))
        col, name = str(item["collection"]), str(item["item_name"])
        item_dir = ax_root / col / name
        rel_dir = item_dir.relative_to(root).as_posix()
        trans_p = item_dir / "transcript.md"
        trans_mtime = trans_p.stat().st_mtime
        raw_t = trans_p.read_text(encoding="utf-8")
        c_path = item_dir / "context.md"
        raw_c = c_path.read_text(encoding="utf-8").strip() if c_path.is_file() else ""
        body = f"### Human Context (context.md)\n{raw_c}{cls.TURN_SEP}{raw_t}" if raw_c else raw_t
        chunk = f"===== BEGIN ITEM: {col}/{name} =====\n\n{body.strip()}\n\n===== END ITEM: {col}/{name} ====="
        c_bytes = len(chunk.encode("utf-8"))
        if c_bytes <= eff_cap:
            return [(item, chunk, c_bytes)], []
        return cls._buildTwoPassEntries(
            item, raw_t, raw_c, trans_mtime, item_dir, rel_dir,
            f"ITEM: {col}/{name}", f"ITEM_PART_SUMMARIES: {col}/{name}",
            eff_cap, part_cap, is_chat=False,
        )

    @staticmethod
    def _renderPartPrompt(
        target_label: str,
        p_idx: int,
        p_tot: int,
        wave_pack_rel: str,
        out_rel: str,
        projects_root: Optional[Path] = None,
    ) -> str:
        """Load and hydrate corpus_megachat_part.md via PromptLoader."""
        prompt_id = "corpus_megachat_part"
        if projects_root is not None:
            root = Path(projects_root).expanduser().resolve()
            cand = root / "config" / "prompts" / f"{prompt_id}.md"
            loader = (
                workspace.PromptLoader(projects_root=root)
                if cand.is_file()
                else workspace.PromptLoader()
            )
        else:
            loader = workspace.PromptLoader()
        prompt = loader.renderPrompt(
            prompt_id,
            variables={
                "PART_NUM": p_idx,
                "TOTAL_PARTS": p_tot,
                "WAVE_PACK_REL": wave_pack_rel,
                "TARGET_LABEL": target_label,
                "PART_OUT_REL": out_rel,
            },
            strict=True,
        ).replace("\x60", "")
        if len(prompt) > 780:
            prompt = prompt[ : 776].rsplit(" ", 1)[0] + "."
        return prompt

    @classmethod
    def buildPartBatch(
        cls,
        b_idx: int,
        sess: Mapping[str, Any],
        wave_pack_rel: str,
        projects_root: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Build a <=800-char Section-6 BatchSpec for one Pass-1 mega-chat part."""
        cid = str(list(sess.get("chat_ids") or [])[0])
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "", cid[ : 10]).strip("-_.") or f"chat{b_idx}"
        p_idx, p_tot = int(sess["_part_index"]), int(sess["_part_total"])
        out_rel = str(sess["turn_1"]["expected_outputs"][0])
        batch_id = f"C{b_idx :02d}-{slug}-p{p_idx :02d}"[ : 24].rstrip("-_.")
        prompt = cls._renderPartPrompt(
            f"CHAT_ID {cid}", p_idx, p_tot, wave_pack_rel, out_rel, projects_root
        )
        return {
            "id": batch_id, "title": f"Chat Layer-A part {p_idx}/{p_tot} ({cid[ : 24]})",
            "gear": "HIGH", "expected_files": [out_rel], "run_tests": False, "prompt": prompt,
        }

    @classmethod
    def buildAudioxBatch(
        cls,
        b_idx: int,
        item: Mapping[str, Any],
        wave_pack_rel: str,
        projects_root: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Build a <=800-char Section-6 BatchSpec for one Pass-1 AudioX part."""
        col, name = str(item["collection"]), str(item["item_name"])
        short_id = re.sub(r"[^A-Za-z0-9_.-]+", "", name[ : 11]).strip("-_.") or f"item{b_idx}"
        p_idx, p_tot = int(item["_part_index"]), int(item["_part_total"])
        out_rel = str(item["expected_outputs"][0])
        batch_id = f"A{b_idx :02d}-{short_id}-p{p_idx :02d}"[ : 24].rstrip("-_.")
        prompt = cls._renderPartPrompt(
            f"ITEM {col}/{name}", p_idx, p_tot, wave_pack_rel, out_rel, projects_root
        )
        return {
            "id": batch_id, "title": f"AudioX Layer-A part {p_idx}/{p_tot} ({col}/{name[ : 20]})",
            "gear": "HIGH", "expected_files": [out_rel], "run_tests": False, "prompt": prompt,
        }

    # Legacy snake_case 1-line compatibility aliases.
    split_transcript_parts = splitParts
    has_complete_part_summaries = hasPartSummaries
    expand_session_entries = expandSession
    expand_audiox_item_entries = expandAudioxItem
    build_part_batch_spec = buildPartBatch
    build_audiox_part_batch_spec = buildAudioxBatch
    _effective_entry_cap = _effectiveEntryCap
    _split_block_by_lines = _splitBlockByLines
    _wrap_bounded_single_body = _wrapBoundedBody
