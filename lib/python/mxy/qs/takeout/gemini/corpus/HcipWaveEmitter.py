"""Expands non-truncated HCIP Layer-A/B entries, SPRINT waves, and CLI tables."""

from __future__ import annotations

import hashlib
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from .ManifestBuilder import ManifestBuilder
from .MegaChatSplitter import MegaChatSplitter
from .SprintPacker import SprintPacker
from .WavePreflight import WavePreflight
from mxy.core import log, workspace  # AtomicFileWriter, ProgressColumn, TextTable
from mxy.qs.takeout.gemini import digest  # TranscriptExporter


class HcipWaveEmitter:
    """Packs non-truncated HCIP Layer-A/Layer-B waves and renders tables."""

    LAYER_A_WAVE_BYTES = 200 * 1024
    LAYER_A_ENTRY_BYTES = 185 * 1024
    LAYER_A_PART_BYTES = 155 * 1024
    LAYER_B_WAVE_BYTES = 180 * 1024
    STATIC_CTX_CAP_BYTES = 96 * 1024
    MAX_BATCHES = 8

    @staticmethod
    def _readTranscript(item: Mapping[str, Any], paths: Any) -> Tuple[str, str]:
        """Load non-truncated transcript.md and optional context.md strings."""
        for root in (item["ana_dir"], item["dest_dir"]):
            tp = Path(root) / "transcript.md"
            if tp.is_file() and tp.stat().st_size > 0:
                raw_t = tp.read_text(encoding="utf-8")
                break
        else:
            raw_t, _ = digest.TranscriptExporter.renderTranscript(
                item["chat"], paths.projects_root
            )
        cp = Path(item["ana_dir"]) / "context.md"
        raw_c = cp.read_text(encoding="utf-8").strip() if cp.is_file() else ""
        return raw_t, raw_c

    @classmethod
    def expandLayerA(
        cls, items: Sequence[Mapping[str, Any]], paths: Any, force: bool = False
    ) -> List[Dict[str, Any]]:
        """Expand Layer-A items into non-truncated whole or turn-part entries."""
        entries: List[Dict[str, Any]] = []
        for item in items:
            if not item.get("needs_layer_a"):
                continue
            cid = str(item["chat_id"])
            raw_t, raw_c = cls._readTranscript(item, paths)
            body = (
                f"### Human Context (context.md)\n{raw_c}\n\n---\n\n{raw_t}"
                if raw_c
                else raw_t
            ).strip()
            whole = f"===== BEGIN CHAT_ID: {cid} =====\n\n{body}\n\n===== END CHAT_ID: {cid} ====="
            w_bytes = len(whole.encode("utf-8"))
            if w_bytes <= cls.LAYER_A_ENTRY_BYTES:
                entries.append({
                    "chat_id": cid, "kind": "layer_a_full", "chunk": whole,
                    "bytes": w_bytes, "expected": [f"qs/data/analysis/{cid}/analysis.md"],
                })
                continue
            entries.extend(cls._splitMegaLayerA(item, cid, raw_t, raw_c, force))
        return entries

    @classmethod
    def _splitMegaLayerA(
        cls, item: Mapping[str, Any], cid: str, raw_t: str, raw_c: str, force: bool
    ) -> List[Dict[str, Any]]:
        """Split an oversized Layer-A transcript into turn parts or consolidation."""
        ana_dir = Path(item["ana_dir"])
        parts = MegaChatSplitter.splitParts(raw_t, raw_c, max_part_bytes=cls.LAYER_A_PART_BYTES)
        tot = len(parts)
        part_paths = [ana_dir / f"analysis_part_{i:02d}_of_{tot:02d}.md" for i in range(1, tot + 1)]
        tr_p = ana_dir / "transcript.md"
        tr_mt = tr_p.stat().st_mtime if tr_p.is_file() else 0.0
        if not force and MegaChatSplitter.hasPartSummaries(part_paths, tr_mt):
            joined = "\n\n---\n\n".join(p.read_text(encoding="utf-8").strip() for p in part_paths)
            cons = (
                f"===== BEGIN CHAT_PART_SUMMARIES: {cid} ({tot} PARTS) =====\n\n"
                f"{joined}\n\n===== END CHAT_PART_SUMMARIES: {cid} ====="
            )
            return [{
                "chat_id": cid, "kind": "layer_a_consolidate", "part_total": tot,
                "chunk": cons, "bytes": len(cons.encode("utf-8")),
                "expected": [f"qs/data/analysis/{cid}/analysis.md"],
            }]
        out: List[Dict[str, Any]] = []
        for idx, p_txt in enumerate(parts, start=1):
            tag = f"CHAT_ID: {cid} (PART {idx} OF {tot})"
            p_chunk = f"===== BEGIN {tag} =====\n\n{p_txt.strip()}\n\n===== END {tag} ====="
            out.append({
                "chat_id": cid, "kind": "layer_a_part", "part_index": idx, "part_total": tot,
                "chunk": p_chunk, "bytes": len(p_chunk.encode("utf-8")),
                "expected": [f"qs/data/analysis/{cid}/analysis_part_{idx:02d}_of_{tot:02d}.md"],
            })
        return out

    @classmethod
    def expandLayerB(cls, items: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        """Expand ready Layer-B items verbatim with zero _clipUtf8Lines cuts."""
        entries: List[Dict[str, Any]] = []
        for item in items:
            if not item.get("ready_layer_b"):
                continue
            cid = str(item["chat_id"])
            ana_dir = Path(item["ana_dir"])
            dest_dir = Path(item["dest_dir"])
            s_txt = WavePreflight._readLayerAText(ana_dir) or WavePreflight._readLayerAText(dest_dir)
            if not s_txt:
                continue
            cp = ana_dir / "context.md"
            c_txt = cp.read_text(encoding="utf-8").strip() if cp.is_file() else ""
            body = f"### Human Context (context.md)\n{c_txt}\n\n---\n\n{s_txt}" if c_txt else s_txt
            chunk = f"===== BEGIN CHAT_SUMMARY: {cid} =====\n\n{body.strip()}\n\n===== END CHAT_SUMMARY: {cid} ====="
            entries.append({
                "chat_id": cid, "kind": "layer_b_full", "chunk": chunk,
                "bytes": len(chunk.encode("utf-8")),
                "expected": [
                    f"qs/data/analysis/{cid}/summary.md",
                    f"qs/data/analysis/{cid}/details.md",
                ],
            })
        return entries

    @classmethod
    def buildBatchSpec(
        cls,
        b_idx: int,
        entry: Mapping[str, Any],
        *,
        rubric_rel: str,
        pack_rel: str,
        ver_int: int,
        epoch: int,
        sha12: str,
    ) -> Dict[str, Any]:
        """Build a <=800-char zero-backtick Section-6 BatchSpec for one entry."""
        cid = str(entry["chat_id"])
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "", cid[:10]).strip("-_.") or f"hcip{b_idx}"
        kind = str(entry["kind"])
        if kind == "layer_a_part":
            p_i, p_n = int(entry["part_index"]), int(entry["part_total"])
            bid = f"LA{b_idx:02d}-{slug}-p{p_i:02d}"[:24].rstrip("-_.")
            title = f"HCIP Layer-A part {p_i}/{p_n} ({cid[:16]})"
            out_rel = entry["expected"][0]
            prompt = (
                f"Execute Layer-A synthesis following attached rubric {rubric_rel} on "
                f"CHAT_ID {cid} PART {p_i} OF {p_n} in {pack_rel}. Emit complete non-truncated "
                f"[FILE:{out_rel}] with header bullets (layer_a_epoch: {epoch}, prompt_sha12: {sha12}), "
                "all 6 forensic sections, [RECORDS_JSONL], [CHAT_GEMS_INDEX], and [QA_INDEX]. "
                "Enforce zero inline backticks and zero silent omissions."
            )
        elif kind in ("layer_a_full", "layer_a_consolidate"):
            bid = f"LA{b_idx:02d}-{slug}"[:24].rstrip("-_.")
            src_lbl = (
                f"all {entry['part_total']} part digests for CHAT_ID {cid}"
                if kind == "layer_a_consolidate"
                else f"CHAT_ID {cid}"
            )
            title = f"HCIP Layer-A forensic analysis ({cid[:20]})"
            out_rel = entry["expected"][0]
            prompt = (
                f"Execute Layer-A timeless synthesis following attached rubric {rubric_rel} on "
                f"{src_lbl} in {pack_rel}. Emit complete non-truncated [FILE:{out_rel}] starting "
                f"with metadata bullets (layer_a_epoch: {epoch}, prompt_sha12: {sha12}), all 6 "
                "forensic sections, 9-kind [RECORDS_JSONL], [CHAT_GEMS_INDEX], and [QA_INDEX]. "
                "Enforce zero inline backticks and zero silent truncation."
            )
        else:
            bid = f"LB{b_idx:02d}-{slug}"[:24].rstrip("-_.")
            title = f"HCIP Layer-B v{ver_int} brief+details ({cid[:18]})"
            sum_rel, det_rel = entry["expected"][0], entry["expected"][1]
            prompt = (
                f"Execute Layer-B v{ver_int} synthesis following attached rubric {rubric_rel} on "
                f"CHAT_SUMMARY {cid} in {pack_rel} against attached HCIP v{ver_int} baselines. "
                f"Emit complete non-truncated [FILE:{sum_rel}] (<=3500 chars, zero JSONL) and "
                f"[FILE:{det_rel}] (project_version: v{ver_int}, layer_b_epoch: 1, "
                f"prompt_sha12: {sha12}) with delta tables and [RECORDS_JSONL]. Zero backticks."
            )
        return {
            "id": bid, "title": title, "gear": "HIGH",
            "expected_files": list(entry["expected"]), "run_tests": False,
            "prompt": prompt[:800],
        }

    @classmethod
    def resolveCtxFiles(
        cls, root: Path, layer: str, ver_int: int, rubric_rel: str, pack_rel: str
    ) -> List[str]:
        """Assemble <=10 existing context_files attaching full rubric bundle."""
        files: List[str] = []
        for rel in ("AGENTS.md", "config/prompts/profiles/gemini_web.md"):
            if (root / rel).is_file():
                files.append(rel)
        files.append(rubric_rel)
        if layer == "layer_a":
            for extra in ("hcip/docs/AGENTS.md", "hcip/data/audio/hcip_primer.md"):
                if (root / extra).is_file() and extra not in files:
                    files.append(extra)
        else:
            for bf in ManifestBuilder.resolveHcipFiles(root, version=ver_int):
                if (root / bf).is_file() and bf not in files and len(files) < 9:
                    files.append(bf)
        return [*files[:9], pack_rel]

    @staticmethod
    def _waveNaming(
        is_lb: bool, ver_int: int, w_idx: int, total: int, count: int
    ) -> Tuple[str, str, str, str, str]:
        """Return (sprint_id, pack_name, sprint_name, title, banner) for a wave."""
        w2, tot2 = f"{w_idx:02d}", f"{total:02d}"
        if is_lb:
            return (
                f"hcip-lb-v{ver_int}-w{w2}"[:16],
                f"corpus_hcip_chat_lb_v{ver_int}_w{w2}.md",
                f"sprint_hcip_chats_lb_v{ver_int}_w{w2}.txt",
                f"HCIP v{ver_int} Chat Layer-B 5-File Synthesis - Wave {w2}/{tot2}",
                f"# HCIP Chat Layer-B Synthesis Wave {w2} ({count} item(s))",
            )
        return (
            f"hcip-la-w{w2}"[:16],
            f"corpus_hcip_chat_la_w{w2}.md",
            f"sprint_hcip_chats_la_w{w2}.txt",
            f"HCIP Chat Layer-A 5-File Forensic Synthesis - Wave {w2}/{tot2}",
            f"# HCIP Chat Layer-A Synthesis Wave {w2} ({count} item(s))",
        )

    @classmethod
    def emitLayerWaves(
        cls,
        paths: Any,
        layer: str,
        entries: Sequence[Mapping[str, Any]],
        *,
        rubric_rel: str,
        ver_int: int,
        epoch: int,
        sha12: str,
        dry_run: bool,
    ) -> List[Dict[str, Any]]:
        """Partition entries without truncation, validate schema, and emit waves."""
        if not entries:
            return []
        tuples = [(e, str(e["chunk"]), int(e["bytes"])) for e in entries]
        is_lb = layer == "layer_b"
        byte_cap = cls.LAYER_B_WAVE_BYTES if is_lb else cls.LAYER_A_WAVE_BYTES
        min_it = 4 if (is_lb and len(tuples) >= 8) else None
        waves = SprintPacker._partitionWaves(
            tuples, max_wave_bytes=byte_cap, max_items=cls.MAX_BATCHES, min_items=min_it
        )
        root = paths.projects_root
        out: List[Dict[str, Any]] = []
        for w_idx, wave in enumerate(waves, start=1):
            sid, p_name, s_name, title, banner = cls._waveNaming(
                is_lb, ver_int, w_idx, len(waves), len(wave)
            )
            pack_p, sprint_p = paths.bundlesDir() / p_name, paths.bundlesDir() / s_name
            pack_rel, sprint_rel = paths.lexicalRel(pack_p), paths.lexicalRel(sprint_p)
            pack_md = banner + "\n\n" + "\n\n".join(w[1] for w in wave) + "\n"
            w_bytes = len(pack_md.encode("utf-8"))
            w_sha12 = hashlib.sha256(pack_md.encode("utf-8")).hexdigest()[:12]
            if not dry_run:
                pack_p.parent.mkdir(parents=True, exist_ok=True)
                workspace.AtomicFileWriter.write_text_atomic(pack_p, pack_md)
            ctx_files = cls.resolveCtxFiles(root, layer, ver_int, rubric_rel, pack_rel)
            batches = [
                cls.buildBatchSpec(
                    b_i, w[0], rubric_rel=rubric_rel, pack_rel=pack_rel,
                    ver_int=ver_int, epoch=epoch, sha12=sha12,
                )
                for b_i, w in enumerate(wave, start=1)
            ]
            sprint_obj = WavePreflight.validateSchema(
                {
                    "sprint_id": sid, "name": title, "title": title,
                    "data_only": True, "target_projects": ["qs"],
                    "autonomy_mode": "yolo", "max_discovery_turns": 0,
                    "context_files": ctx_files, "batches": batches,
                },
                root, virtual_files=(rubric_rel, pack_rel) if dry_run else (),
            )
            if not dry_run:
                workspace.AtomicFileWriter.write_text_atomic(
                    sprint_p, SprintPacker.renderCaptureText(sprint_obj)
                )
            static_b, _ = WavePreflight.measureStaticCtx(root, ctx_files, pack_rel)
            solo_over = len(wave) == 1 and int(wave[0][2]) > (byte_cap - 256)
            cap_ok = bool(
                len(sid) <= 16
                and (w_bytes <= byte_cap or solo_over)
                and (is_lb or static_b <= cls.STATIC_CTX_CAP_BYTES)
            )
            out.append({
                "layer": layer, "wave_index": w_idx, "sprint_id": sid,
                "wave_sha12": w_sha12, "batch_count": len(batches),
                "chat_ids": list(dict.fromkeys(str(w[0]["chat_id"]) for w in wave)),
                "static_bytes": static_b, "wave_bytes": w_bytes,
                "max_entry_bytes": max((int(w[2]) for w in wave), default=0),
                "induced_turn1_bytes": static_b + w_bytes,
                "rubric_rel": rubric_rel, "context_files": ctx_files,
                "wave_pack_rel": pack_rel, "sprint_file_rel": sprint_rel, "cap_ok": cap_ok,
            })
        return out

    @classmethod
    def formatStatus(cls, report: Mapping[str, Any], max_width: int = 80) -> str:
        """Render <=80-col zero-backtick HCIP 5-file synthesis status report."""
        sk = report.get("skipped_counts") or {}
        fc = report.get("file_counts") or {}
        sens_n = int(sk.get("excluded_sensitive") or 0)
        lines = [
            (
                f"[HCIP-WAVES STATUS] HCIP={report['hcip_chat_count']} "
                f"(5File={report['complete_five_file_count']}/{report['hcip_chat_count']}) | "
                f"PendLA={report['pending_layer_a_count']} "
                f"ReadyLB={report['ready_layer_b_count']} | SensExcl={sens_n}"
            )[:max_width],
            (
                f"  5-File Counts: transcript={fc.get('transcript.md', 0)} "
                f"analysis={fc.get('analysis.md', 0)} summary={fc.get('summary.md', 0)} "
                f"details={fc.get('details.md', 0)} conv={fc.get('conversation.md', 0)}"
            )[:max_width],
        ]
        chats = list(report.get("chats") or ())
        if chats:
            cols = [
                log.ProgressColumn("DATE", width=10, align="left"),
                log.ProgressColumn("CHAT_ID", width=10, align="left"),
                log.ProgressColumn("T", width=3, align="right"),
                log.ProgressColumn("STATE", width=8, align="left"),
                log.ProgressColumn("TITLE", width=max(16, max_width - 43), align="left"),
            ]
            rows = [
                {
                    "DATE": str(c["date_ymd"])[:10],
                    "CHAT_ID": str(c["chat_id"])[:10],
                    "T": str(int(c["turn_count"])),
                    "STATE": "5-FILE" if c["five_file_complete"] else (
                        "NEED-LA" if c["needs_layer_a"] else "READY-LB"
                    ),
                    "TITLE": str(c["title"]).replace("\x60", "'"),
                }
                for c in chats[:25]
            ]
            lines.append(log.TextTable(cols, max_width=max_width).render(rows))
        return "\n".join(lines)

    @classmethod
    def formatPreflight(cls, report: Mapping[str, Any], max_width: int = 80) -> str:
        """Render <=80-col zero-backtick wave preflight table and receipts."""
        waves = list(report.get("waves") or ())
        gate = "PASS" if report.get("all_caps_ok", True) else "OVER_CAP"
        tag = "[HCIP-WAVES PREFLIGHT DRY-RUN]" if report.get("dry_run") else "[HCIP-WAVES PREFLIGHT]"
        lines = [
            (
                f"{tag} v{report['target_version']} | HCIP={report['hcip_chat_count']} | "
                f"Waves={len(waves)} (LA={len(report['layer_a_waves'])}, "
                f"LB={len(report['layer_b_waves'])}) | {gate}"
            )[:max_width]
        ]
        if waves:
            cols = [
                log.ProgressColumn("LYR", width=3, align="left"),
                log.ProgressColumn("SPRINT_ID", width=16, align="left"),
                log.ProgressColumn("BCH", width=3, align="right"),
                log.ProgressColumn("STAT_KB", width=8, align="right"),
                log.ProgressColumn("WAVE_KB", width=8, align="right"),
                log.ProgressColumn("IND_KB", width=8, align="right"),
                log.ProgressColumn("GATE", width=4, align="left"),
            ]
            rows = [
                {
                    "LYR": "LA" if w["layer"] == "layer_a" else "LB",
                    "SPRINT_ID": str(w["sprint_id"])[:16],
                    "BCH": str(int(w["batch_count"])),
                    "STAT_KB": WavePreflight.formatKb(w["static_bytes"]),
                    "WAVE_KB": WavePreflight.formatKb(w["wave_bytes"]),
                    "IND_KB": WavePreflight.formatKb(w["induced_turn1_bytes"]),
                    "GATE": "OK" if w["cap_ok"] else "FAIL",
                }
                for w in waves
            ]
            lines.append(log.TextTable(cols, max_width=max_width).render(rows))
        if not report.get("dry_run"):
            for w in waves:
                lines.append(f"  Output: {w['sprint_file_rel']}")
            lines.append(f"  Output: {report['manifest_rel_path']}")
        return "\n".join(lines)
