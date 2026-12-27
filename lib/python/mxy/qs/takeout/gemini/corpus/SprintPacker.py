"""Packs QS chat and AudioX queues into autonomous GemX SPRINT waves."""

import json
from pathlib import Path
import re
import shutil
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .EpochArchiver import EpochArchiver
from .ManifestBuilder import ManifestBuilder
from .MegaChatSplitter import MegaChatSplitter
from mxy.core import workspace  # AtomicFileWriter, PromptLoader

SPRINT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
BATCH_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,23}$")
FORBIDDEN_SUFFIXES = (".bak", ".done", ".tmp", ".quarantined")


class SprintPacker:
    """Compiles GREEN-bounded wave bundles and Mode B SPRINT manifests."""

    MAX_WAVE_BUNDLE_BYTES: int = 200 * 1024
    MAX_SINGLE_ENTRY_BYTES: int = MegaChatSplitter.MAX_SINGLE_ENTRY_BYTES
    MAX_PART_CHUNK_BYTES: int = MegaChatSplitter.MAX_PART_CHUNK_BYTES
    MAX_BATCHES_PER_SPRINT: int = 10

    CORE_SPRINT_CONTEXT = (
        "AGENTS.md",
        "config/prompts/profiles/gemini_web.md",
        "hcip/docs/AGENTS.md",
        "hcip/data/hcip_analysis.md",
        "hcip/data/audio/hcip_primer.md",
        "hcip/data/hcip_llm_v{VER}.md",
        "hcip/data/hcip_master_v{VER}_addendum.md",
        "hcip/data/mail/VENDOR_QUOTES_VS_BOM.md",
        "hcip/data/tasks/hcip_todo_v{VER}.md",
    )

    DETAILS_WAVE_MAX_BYTES: int = 180 * 1024
    DETAILS_MIN_SUMMARIES_PER_WAVE: int = 4
    DETAILS_MAX_SUMMARIES_PER_WAVE: int = 8
    WAVE_HEADER_RESERVE_BYTES: int = 256

    @staticmethod
    def _joinedWaveBytes(items: Sequence[Tuple[Mapping[str, Any], str, int]]) -> int:
        """Compute UTF-8 byte sum of wave entries plus blank separators."""
        if not items:
            return 0
        return sum(it[2] for it in items) + 2 * (len(items) - 1)

    @classmethod
    def _rebalanceTailWave(
        cls, waves: List[List[Tuple[Mapping[str, Any], str, int]]], byte_cap: int, min_items: int,
        max_items: int
    ) -> None:
        """Rebalance the final two waves into min_items..max_items if safe."""
        if len(waves) < 2 or len(waves[-1]) >= min_items:
            return
        pool = [*waves[-2], *waves[-1]]
        if len(pool) <= max_items and cls._joinedWaveBytes(pool) <= byte_cap:
            waves[-2 : ] = [pool]
            return
        mid = (len(pool) + 1) // 2
        candidates = sorted(range(min_items, len(pool) - min_items + 1), key=lambda k: abs(k - mid))
        for cut in candidates:
            left, right = pool[ : cut], pool[cut : ]
            if (
                len(left) <= max_items
                and len(right) <= max_items
                and cls._joinedWaveBytes(left) <= byte_cap
                and cls._joinedWaveBytes(right) <= byte_cap
            ):
                waves[-2 : ] = [left, right]
                return

    @classmethod
    def validateSchema(
        cls, sprint_obj: Mapping[str, Any], projects_root: Path, virtual_files: Sequence[str] = ()
    ) -> Dict[str, Any]:
        """Validate a SPRINT dict against <=16-char ID and Section 6 rules."""
        from .WavePreflight import WavePreflight

        return WavePreflight.validateSchema(
            sprint_obj, projects_root, virtual_files=virtual_files
        )

    @classmethod
    def resolveWaveCtx(
        cls, projects_root: Path, version: int, wave_pack_rel: str,
        stream: str = "chat", wave_mode: str = ManifestBuilder.WAVE_MODE_BOTH,
    ) -> List[str]:
        """Return <=10 existing context files ending with wave_pack_rel."""
        root = Path(projects_root).expanduser().resolve()
        ver_str = str(max(1, int(version)))
        mode = ManifestBuilder.normWaveMode(wave_mode)
        is_ax = str(stream).lower() == "audiox"
        gov = ("AGENTS.md", "config/prompts/profiles/gemini_web.md")
        hcip_tail = (
            "hcip/data/hcip_analysis.md", "hcip/data/audio/hcip_primer.md",
            "hcip/data/hcip_llm_v{VER}.md",
            "hcip/data/hcip_master_v{VER}_addendum.md",
            "hcip/data/mail/VENDOR_QUOTES_VS_BOM.md",
            "hcip/data/tasks/hcip_todo_v{VER}.md",
        )
        if mode == ManifestBuilder.WAVE_MODE_SUMMARIES:
            pats: Tuple[str, ...] = (
                (*gov, ManifestBuilder.PROMPT_RECORDING_REL, "hcip/data/audio/hcip_primer.md")
                if is_ax else (*gov, ManifestBuilder.PROMPT_CHAT_T1_REL)
            )
        elif is_ax:
            pats = (*gov, ManifestBuilder.PROMPT_RECORDING_REL, "hcip/docs/AGENTS.md", *hcip_tail)
        elif mode == ManifestBuilder.WAVE_MODE_DETAILS:
            pats = (*gov, ManifestBuilder.PROMPT_CHAT_T2_REL, "hcip/docs/AGENTS.md", *hcip_tail)
        else:
            pats = (
                *gov, ManifestBuilder.PROMPT_CHAT_T1_REL,
                ManifestBuilder.PROMPT_CHAT_T2_REL, *hcip_tail,
            )
        files: List[str] = []
        for pat in pats:
            rel = pat.replace("{VER}", ver_str)
            if (root / rel).is_file() and rel not in files:
                files.append(rel)
        return [*files[ : 9], wave_pack_rel]

    @classmethod
    def renderCaptureText(cls, sprint_obj: Mapping[str, Any]) -> str:
        """Wrap a validated SPRINT JSON manifest in a 5-backtick text fence."""
        b5 = "\x60" * 5
        body = json.dumps(sprint_obj, indent=2, ensure_ascii=False)
        return f"{b5}text\n[SPRINT]\n{body}\n[/SPRINT]\n{b5}\n"

    @staticmethod
    def _archivePreV29Item(item_dir: Path, ver_int: int) -> str:
        """Inspect one AudioX item dir and archive pre-v2.9 files if needed."""
        trans_p = item_dir / "transcript.md"
        if not trans_p.is_file() or trans_p.stat().st_size < 200:
            return "skip"
        ana_p, sum_p = item_dir / "analysis.md", item_dir / "summary.md"
        unver_det, ver_det = item_dir / "details.md", item_dir / f"details_v{ver_int}.md"
        la_p = ana_p if ana_p.is_file() else sum_p
        lb_p = unver_det if unver_det.is_file() else ver_det
        if (
            la_p.is_file() and lb_p.is_file()
            and "[RECORDS_JSONL]" in la_p.read_text("utf-8", errors="ignore")
            and "[RECORDS_JSONL]" in lb_p.read_text("utf-8", errors="ignore")
        ):
            return "preserved"
        keep = {"transcript.md", "context.md", "original.m4a", "item_meta.json"}
        leg_names = {"summary.md", "details.md", "conversation.md", "conversation.html", "analysis.md"}
        leg_pfxs = ("actions_v", "details_v", "conversation_v", "meta_v")
        dest_dir = item_dir / "_legacy_archive" / "pre_v29"
        moved = False
        for child in list(item_dir.iterdir()):
            if child.name in keep:
                continue
            if child.is_symlink() and child.name in ("conversation.md", "conversation.html"):
                child.unlink()
                moved = True
            elif child.is_file() and (child.name in leg_names or child.name.startswith(leg_pfxs)):
                dest_dir.mkdir(parents=True, exist_ok=True)
                shutil.move(str(child), str(dest_dir / child.name))
                moved = True
        return "archived" if moved else "skip"

    @classmethod
    def archivePreV29(
        cls, audiox_root: Path, version: int = 11,
        collections: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Move pre-v2.9 AudioX artifacts lacking RECORDS_JSONL to archive."""
        ax_root = Path(audiox_root).expanduser().resolve()
        ver_int = max(1, int(version))
        cols = list(collections) if collections else ["meetings", "moonshots", "misc"]
        archived: List[str] = []
        preserved: List[str] = []
        for col in cols:
            c_dir = ax_root / col
            if not c_dir.is_dir():
                continue
            for item_dir in sorted(c_dir.iterdir(), key=lambda p: p.name):
                if not item_dir.is_dir() or item_dir.name.startswith((".", "_")):
                    continue
                st = cls._archivePreV29Item(item_dir, ver_int)
                if st == "preserved":
                    preserved.append(f"{col}/{item_dir.name}")
                elif st == "archived":
                    archived.append(f"{col}/{item_dir.name}")
        return {
            "archived_count": len(archived), "archived_items": archived,
            "preserved_v29_count": len(preserved), "preserved_v29_items": preserved,
        }

    @classmethod
    def _partitionWaves(
        cls, entries: Sequence[Tuple[Mapping[str, Any], str, int]],
        max_wave_bytes: Optional[int] = None, max_items: Optional[int] = None,
        min_items: Optional[int] = None,
    ) -> List[List[Tuple[Mapping[str, Any], str, int]]]:
        """Split entry tuples into GREEN-safe <=200 KB sprint waves."""
        raw_max = int(max_wave_bytes or cls.MAX_WAVE_BUNDLE_BYTES)
        byte_cap = max(1024, raw_max - cls.WAVE_HEADER_RESERVE_BYTES)
        item_cap = max(1, int(max_items or cls.MAX_BATCHES_PER_SPRINT))
        waves: List[List[Tuple[Mapping[str, Any], str, int]]] = []
        cur: List[Tuple[Mapping[str, Any], str, int]] = []
        cur_bytes = 0
        for item in entries:
            sz, sep_b = item[2], (2 if cur else 0)
            if cur and (len(cur) >= item_cap or cur_bytes + sep_b + sz > byte_cap):
                waves.append(cur)
                cur, cur_bytes = [item], sz
            else:
                cur.append(item)
                cur_bytes += sep_b + sz
        if cur:
            waves.append(cur)
        if min_items is not None and min_items > 1:
            cls._rebalanceTailWave(waves, byte_cap, int(min_items), item_cap)
        return waves

    @staticmethod
    def _renderWavePrompt(
        mode: str,
        master_label: str,
        target_label: str,
        target_dir: str,
        wave_pack_rel: str,
        source_note: str,
        version: int,
        extra_index_note: str,
        section_note: str = "",
        layer_a_epoch: int = EpochArchiver.DEFAULT_LAYER_A_EPOCH,
        prompt_sha12: str = "",
        projects_root: Optional[Path] = None,
    ) -> str:
        """Load and hydrate corpus_wave_{layer_a,layer_b,combined}.md prompt."""
        if mode == ManifestBuilder.WAVE_MODE_SUMMARIES:
            prompt_id = "corpus_wave_layer_a"
        elif mode == ManifestBuilder.WAVE_MODE_DETAILS:
            prompt_id = "corpus_wave_layer_b"
        else:
            prompt_id = "corpus_wave_combined"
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
        rendered = loader.renderPrompt(
            prompt_id,
            variables={
                "MASTER_PROMPT_LABEL": master_label,
                "SOURCE_NOTE": source_note,
                "TARGET_LABEL": target_label,
                "TARGET_DIR": target_dir,
                "WAVE_PACK_REL": wave_pack_rel,
                "VERSION": version,
                "SECTION_NOTE": section_note,
                "EXTRA_INDEX_NOTE": extra_index_note,
            },
            strict=True,
        ).replace("\x60", "")
        eff_ep = EpochArchiver.normEpoch(layer_a_epoch)
        clean_sha = str(prompt_sha12 or "").strip().lower()[ : 12]
        ep_clause = (
            f"layer_a_epoch: {eff_ep}, prompt_sha12: {clean_sha}"
            if clean_sha
            else f"layer_a_epoch: {eff_ep}, prompt_sha12"
        )
        rendered = rendered.replace("layer_a_epoch: 1, prompt_sha12", ep_clause)
        if len(rendered) > 795:
            rendered = rendered[ : 791].rsplit(" ", 1)[0] + "."
        return rendered

    @classmethod
    def _formatChatPrompt(
        cls,
        mode: str,
        cids: Sequence[str],
        src_note: str,
        wave_pack_rel: str,
        version: int,
        layer_a_epoch: int = EpochArchiver.DEFAULT_LAYER_A_EPOCH,
        prompt_sha12: str = "",
        projects_root: Optional[Path] = None,
    ) -> Tuple[str, str]:
        """Build (title, prompt) strings for one 5-file chat synthesis BatchSpec."""
        cid_list = ", ".join(cids)
        extra_idx = ", [CHAT_GEMS_INDEX], [QA_INDEX]"
        if mode == ManifestBuilder.WAVE_MODE_SUMMARIES:
            master_lbl = "Master Prompt B"
            title = f"Chat Layer-A analysis ({cid_list[ : 36]})"
        elif mode == ManifestBuilder.WAVE_MODE_DETAILS:
            master_lbl = "Master Prompt C"
            title = f"Chat Layer-B brief+details v{version} ({cid_list[ : 28]})"
        else:
            master_lbl = "Master Prompts B/C"
            title = f"Chat 5-file forensic synthesis ({cid_list[ : 32]})"
        prompt = cls._renderWavePrompt(
            mode=mode,
            master_label=master_lbl,
            target_label=f"CHAT_ID {cid_list}",
            target_dir="qs/data/analysis/<id>",
            wave_pack_rel=wave_pack_rel,
            source_note=src_note,
            version=version,
            extra_index_note=extra_idx,
            layer_a_epoch=layer_a_epoch,
            prompt_sha12=prompt_sha12,
            projects_root=projects_root,
        )
        return title, prompt

    @classmethod
    def _buildChatBatch(
        cls,
        b_idx: int,
        sess: Mapping[str, Any],
        wave_pack_rel: str,
        version: int,
        wave_mode: str = ManifestBuilder.WAVE_MODE_BOTH,
        layer_a_epoch: int = EpochArchiver.DEFAULT_LAYER_A_EPOCH,
        prompt_sha12: str = "",
        projects_root: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Build a <=800-char Section-6 BatchSpec for 5-file chat synthesis."""
        if sess.get("_part_index") and sess.get("_part_total"):
            return MegaChatSplitter.buildPartBatch(b_idx, sess, wave_pack_rel, projects_root)
        mode = ManifestBuilder.normWaveMode(wave_mode)
        raw_ep = sess.get("layer_a_epoch") if sess.get("layer_a_epoch") is not None else layer_a_epoch
        eff_ep = EpochArchiver.normEpoch(raw_ep)
        eff_sha = str(sess.get("prompt_sha12") or prompt_sha12 or "").strip().lower()[ : 12]
        cids = [str(c) for c in (sess.get("chat_ids") or ())]
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "", cids[0][ : 10]).strip("-_.") or f"chat{b_idx}"
        batch_id = f"C{b_idx :02d}-{slug}"[ : 24].rstrip("-_.")
        if mode == ManifestBuilder.WAVE_MODE_DETAILS:
            t1_exp = list((sess.get("turn_1") or {}).get("expected_outputs") or ())
            expected = t1_exp or [
                p for cid in cids
                for p in (f"qs/data/analysis/{cid}/summary.md", f"qs/data/analysis/{cid}/details.md")
            ]
        else:
            expected = list(sess["turn_1"]["expected_outputs"])
            t2 = sess.get("turn_2")
            if mode == ManifestBuilder.WAVE_MODE_BOTH and t2 and t2.get("expected_outputs"):
                expected.extend(p for p in t2["expected_outputs"] if p not in expected)
        src_note = (
            f"consolidating all {sess['_from_part_summaries']} part digests in {wave_pack_rel}"
            if sess.get("_from_part_summaries") else f"on {wave_pack_rel}"
        )
        title, prompt = cls._formatChatPrompt(
            mode, cids, src_note, wave_pack_rel, version, eff_ep, eff_sha, projects_root
        )
        return {
            "id": batch_id, "title": title, "gear": "HIGH",
            "expected_files": expected, "run_tests": False, "prompt": prompt,
        }

    @classmethod
    def _buildAudioxBatch(
        cls,
        b_idx: int,
        item: Mapping[str, Any],
        rel_dir: str,
        pack_rel: str,
        ver_int: int,
        wave_mode: str = ManifestBuilder.WAVE_MODE_BOTH,
        projects_root: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Build a <=800-char Section-6 BatchSpec for one 5-file AudioX item."""
        if item.get("_part_index") and item.get("_part_total"):
            return MegaChatSplitter.buildAudioxBatch(b_idx, item, pack_rel, projects_root)
        mode = ManifestBuilder.normWaveMode(wave_mode)
        col, name = str(item["collection"]), str(item["item_name"])
        skip_lb = bool(item.get("skip_layer_b") or item.get("skipLayerB"))
        short_id = re.sub(r"[^A-Za-z0-9_.-]+", "", name[ : 14]).strip("-_.") or f"item{b_idx}"
        batch_id = f"A{b_idx :02d}-{short_id}"[ : 24].rstrip("-_.")
        src_note = (
            f"consolidating all {item['_from_part_summaries']} part digests in {pack_rel}"
            if item.get("_from_part_summaries") else f"on {pack_rel}"
        )
        if mode == ManifestBuilder.WAVE_MODE_SUMMARIES:
            def_exp = [f"{rel_dir}/analysis.md", *([f"{rel_dir}/summary.md"] if skip_lb else [])]
            expected = list(item.get("expected_outputs") or def_exp)
            title = f"AudioX Layer-A analysis ({col}/{name[ : 28]})"
        elif mode == ManifestBuilder.WAVE_MODE_DETAILS:
            expected = [f"{rel_dir}/summary.md", f"{rel_dir}/details.md"]
            title = f"AudioX Layer-B brief+details v{ver_int} ({col}/{name[ : 22]})"
        else:
            def_exp = [
                f"{rel_dir}/analysis.md", f"{rel_dir}/summary.md",
                *([] if skip_lb else [f"{rel_dir}/details.md"]),
            ]
            expected = list(item.get("expected_outputs") or def_exp)
            title = f"AudioX 5-file synthesis ({col}/{name[ : 28]})"
        prompt = cls._renderWavePrompt(
            mode=mode,
            master_label="Master Prompt A",
            target_label=f"ITEM {col}/{name}",
            target_dir=rel_dir,
            wave_pack_rel=pack_rel,
            source_note=src_note,
            version=ver_int,
            extra_index_note=" and [QA_INDEX]",
            section_note="speaker-blind ",
            projects_root=projects_root,
        )
        return {
            "id": batch_id, "title": title, "gear": "HIGH",
            "expected_files": expected, "run_tests": False, "prompt": prompt,
        }

    @classmethod
    def _emitWaveRecord(
        cls, root: Path, w_idx: int, mode: str, stream: str,
        target_projects: Sequence[str], ver_int: int, naming: Mapping[str, str],
        pack_path: Path, pack_rel: str, sprint_path: Path, sprint_rel: str,
        wave: Sequence[Tuple[Mapping[str, Any], str, int]],
        batches: Sequence[Mapping[str, Any]], dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Validate, optionally write, and summarize one corpus SPRINT wave."""
        pack_md = naming["banner"] + "\n\n" + "\n\n".join(w[1] for w in wave) + "\n"
        wave_bytes = len(pack_md.encode("utf-8"))
        byte_limit = (
            cls.DETAILS_WAVE_MAX_BYTES if mode == ManifestBuilder.WAVE_MODE_DETAILS
            else cls.MAX_WAVE_BUNDLE_BYTES
        )
        if wave_bytes > byte_limit:
            raise ValueError(f"Wave {naming['sprint_id']} ({wave_bytes} B) exceeds {byte_limit} B ceiling.")
        if not dry_run:
            workspace.AtomicFileWriter.write_text_atomic(pack_path, pack_md)
        ctx_files = cls.resolveWaveCtx(root, ver_int, pack_rel, stream=stream, wave_mode=mode)
        sprint_obj = cls.validateSchema(
            {
                "sprint_id": naming["sprint_id"], "name": naming["title"], "title": naming["title"],
                "data_only": True, "target_projects": list(target_projects),
                "autonomy_mode": "yolo", "max_discovery_turns": 0,
                "context_files": ctx_files, "batches": list(batches),
            },
            root, virtual_files=(pack_rel,) if dry_run else (),
        )
        if not dry_run:
            workspace.AtomicFileWriter.write_text_atomic(sprint_path, cls.renderCaptureText(sprint_obj))
        return {
            "wave_index": w_idx, "wave_mode": mode, "sprint_id": naming["sprint_id"],
            "batch_count": len(batches), "wave_bytes": wave_bytes,
            "max_entry_bytes": max((int(w[2]) for w in wave), default=0),
            "context_files": ctx_files, "wave_pack_rel": pack_rel, "sprint_file_rel": sprint_rel,
        }

    @classmethod
    def _collectChatWaves(
        cls, paths: Any, raw_sessions: Sequence[Mapping[str, Any]],
        mode: str, dry_run: bool,
    ) -> List[List[Tuple[Mapping[str, Any], str, int]]]:
        """Expand and partition chat sessions into bounded wave entry lists."""
        from .WavePreflight import WavePreflight

        if mode == ManifestBuilder.WAVE_MODE_DETAILS:
            det_entries = WavePreflight.expandDetails(
                "chat", paths.projects_root, raw_sessions,
                cls.DETAILS_WAVE_MAX_BYTES, cls.WAVE_HEADER_RESERVE_BYTES, paths=paths,
            )
            return cls._partitionWaves(
                det_entries, cls.DETAILS_WAVE_MAX_BYTES,
                cls.DETAILS_MAX_SUMMARIES_PER_WAVE, cls.DETAILS_MIN_SUMMARIES_PER_WAVE,
            )
        normal: List[Tuple[Mapping[str, Any], str, int]] = []
        segmented: List[Tuple[Mapping[str, Any], str, int]] = []
        solo = [s for s in raw_sessions if not str(s.get("session_mode") or "").startswith("grouped_")]
        tiny = [s for s in raw_sessions if str(s.get("session_mode") or "").startswith("grouped_")]
        for sess in [*reversed(solo), *reversed(tiny)]:
            expand_fn = WavePreflight.expandDrySession if dry_run else MegaChatSplitter.expandSession
            norm_e, seg_e = expand_fn(
                paths, sess, cls.MAX_SINGLE_ENTRY_BYTES, cls.MAX_PART_CHUNK_BYTES
            )
            normal.extend(norm_e)
            segmented.extend(seg_e)
        return cls._partitionWaves([*normal, *segmented])

    @classmethod
    def buildChatWaves(
        cls, paths: Any, manifest: Mapping[str, Any], version: int = 11,
        wave_mode: Optional[str] = None, dry_run: bool = False,
    ) -> List[Dict[str, Any]]:
        """Write <=200 KB newest-first wave packs and SPRINT files for chats."""
        from .WavePreflight import WavePreflight

        root, ver_int = paths.projects_root, max(1, int(version))
        mode = ManifestBuilder.normWaveMode(wave_mode or manifest.get("wave_mode"))
        eff_ep = EpochArchiver.normEpoch(manifest.get("layer_a_epoch"))
        raw_sha = str(manifest.get("prompt_sha12") or "").strip().lower()[ : 12]
        eff_sha = raw_sha or EpochArchiver.promptSha12File(root, ManifestBuilder.PROMPT_CHAT_T1_REL)
        waves = cls._collectChatWaves(paths, list(manifest.get("sessions") or ()), mode, dry_run)
        results: List[Dict[str, Any]] = []
        for w_idx, wave in enumerate(waves, start=1):
            naming = WavePreflight.formatWaveNaming(
                "chat", mode, ver_int, w_idx, len(waves), len(wave)
            )
            pack_path = paths.bundles_dir() / naming["pack_name"]
            pack_rel = paths.format_lexical_rel(pack_path)
            sprint_path = paths.bundles_dir() / naming["sprint_name"]
            batches = [
                cls._buildChatBatch(b_idx, w[0], pack_rel, ver_int, mode, eff_ep, eff_sha, root)
                for b_idx, w in enumerate(wave, start=1)
            ]
            rec = cls._emitWaveRecord(
                root, w_idx, mode, "chat", ["qs"], ver_int, naming, pack_path,
                pack_rel, sprint_path, paths.format_lexical_rel(sprint_path),
                wave, batches, dry_run=dry_run,
            )
            rec["layer_a_epoch"], rec["prompt_sha12"] = eff_ep, eff_sha
            rec["pilot"] = bool(manifest.get("pilot", False))
            results.append(rec)
        return results

    @classmethod
    def buildAudioxWaves(
        cls, projects_root: Path, audiox_root: Path, manifest: Mapping[str, Any],
        version: int = 11, wave_mode: Optional[str] = None, dry_run: bool = False,
    ) -> List[Dict[str, Any]]:
        """Write <=200 KB AudioX wave packs and SPRINT files across modes."""
        from .WavePreflight import WavePreflight

        root = Path(projects_root).expanduser().resolve()
        ax_root = Path(audiox_root).expanduser().resolve()
        ver_int = max(1, int(version))
        mode = ManifestBuilder.normWaveMode(wave_mode or manifest.get("wave_mode"))
        raw_items = list(manifest.get("items") or ())
        if mode == ManifestBuilder.WAVE_MODE_DETAILS:
            det_entries = WavePreflight.expandDetails(
                "audiox", ax_root, raw_items, cls.DETAILS_WAVE_MAX_BYTES, cls.WAVE_HEADER_RESERVE_BYTES
            )
            waves = cls._partitionWaves(
                det_entries, cls.DETAILS_WAVE_MAX_BYTES,
                cls.DETAILS_MAX_SUMMARIES_PER_WAVE, cls.DETAILS_MIN_SUMMARIES_PER_WAVE,
            )
        else:
            normal: List[Tuple[Mapping[str, Any], str, int]] = []
            segmented: List[Tuple[Mapping[str, Any], str, int]] = []
            for item in raw_items:
                n_e, s_e = MegaChatSplitter.expandAudioxItem(
                    root, ax_root, item, cls.MAX_SINGLE_ENTRY_BYTES, cls.MAX_PART_CHUNK_BYTES
                )
                normal.extend(n_e)
                segmented.extend(s_e)
            waves = cls._partitionWaves([*normal, *segmented])

        out_dir = ax_root / "sprint_waves"
        if not dry_run and waves:
            out_dir.mkdir(parents=True, exist_ok=True)
        target_proj = ax_root.relative_to(root).parts[0]
        results: List[Dict[str, Any]] = []
        for w_idx, wave in enumerate(waves, start=1):
            naming = WavePreflight.formatWaveNaming("audiox", mode, ver_int, w_idx, len(waves), len(wave))
            pack_path = out_dir / naming["pack_name"]
            pack_rel = pack_path.relative_to(root).as_posix()
            sprint_path = out_dir / naming["sprint_name"]
            batches = [
                cls._buildAudioxBatch(
                    b_idx, it, (ax_root / str(it["collection"]) / str(it["item_name"])).relative_to(root).as_posix(),
                    pack_rel, ver_int, wave_mode=mode, projects_root=root,
                )
                for b_idx, (it, _, _) in enumerate(wave, start=1)
            ]
            results.append(
                cls._emitWaveRecord(
                    root, w_idx, mode, "audiox", [target_proj], ver_int, naming, pack_path,
                    pack_rel, sprint_path, sprint_path.relative_to(root).as_posix(),
                    wave, batches, dry_run=dry_run,
                )
            )
        return results

    # Legacy snake_case 1-line compatibility aliases.
    validate_sprint_manifest_schema = validateSchema
    resolve_wave_context_files = resolveWaveCtx
    render_sprint_capture_text = renderCaptureText
    archive_pre_v29_audiox_artifacts = archivePreV29
    build_chat_sprint_waves = buildChatWaves
    build_audiox_sprint_waves = buildAudioxWaves
    _joined_wave_bytes = _joinedWaveBytes
    _rebalance_tail_wave = _rebalanceTailWave
    _partition_entries_into_waves = _partitionWaves
    _build_chat_batch_spec = _buildChatBatch
    _build_audiox_batch_spec = _buildAudioxBatch
    _emit_wave_record = _emitWaveRecord
