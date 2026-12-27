"""Wave naming, Section-6 schema validation, Layer-B expansion, and preflight."""

"""Wave naming, Section-6 schema validation, Layer-B expansion, and preflight."""

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .EpochArchiver import EpochArchiver
from .ManifestBuilder import ManifestBuilder
from .MegaChatSplitter import MegaChatSplitter
from .SprintPacker import SprintPacker
from mxy.core import log  # ProgressColumn, TextTable
from mxy.qs.takeout.gemini import catalog, digest  # ChatCatalog, HeaderCache, TranscriptExporter

SPRINT_ID_16_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,15}$")
BATCH_ID_24_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,23}$")
FORBIDDEN_SUFFIXES = (".bak", ".done", ".tmp", ".quarantined")


class WavePreflight:
    """Validates <=16-char wave schemas, expands Layer-B, and renders tables."""

    STATIC_SUMMARIES_CAP_BYTES: int = 45 * 1024
    WAVE_BUNDLE_CAP_BYTES: int = 200 * 1024
    DETAILS_WAVE_CAP_BYTES: int = 180 * 1024

    @staticmethod
    def formatKb(byte_count: int) -> str:
        """Format an integer byte count as a 1-decimal KB string."""
        return f"{int(byte_count) / 1024.0 :.1f}"

    @classmethod
    def isSafeRelPath(cls, rel_path: Any) -> bool:
        """Return True when rel_path is a safe workspace-relative POSIX path."""
        if not isinstance(rel_path, str) or not rel_path.strip():
            return False
        s = rel_path.strip()
        if s.startswith(("/", "~")) or "\\" in s or ".." in s.split("/"):
            return False
        if s.endswith(FORBIDDEN_SUFFIXES) or s.startswith("config/probe/"):
            return False
        if "lib/javascript/mxy/core/" in s and not s.startswith("core/"):
            return False
        return True

    @classmethod
    def _validateBatchSpec(cls, b: Any, allowed_keys: set[str], seen_ids: set[str]) -> None:
        """Validate one Section-6 BatchSpec entry inside validateSchema."""
        if not isinstance(b, Mapping) or set(b.keys()) - allowed_keys:
            raise ValueError(f"Disallowed BatchSpec keys in {b!r}")
        bid = str(b.get("id") or "")
        if not BATCH_ID_24_RE.match(bid) or bid.lower() in seen_ids:
            raise ValueError(f"Invalid or duplicate batch id: {bid!r}")
        seen_ids.add(bid.lower())
        if b.get("gear", "MED") not in ("HIGH", "MED", "LOW") or not isinstance(
            b.get("run_tests", True), bool
        ):
            raise ValueError(f"Invalid gear or run_tests on batch {bid!r}")
        exp = b.get("expected_files")
        if (
            not isinstance(exp, Sequence)
            or isinstance(exp, (str, bytes))
            or not exp
        ):
            raise ValueError(f"Batch {bid} expected_files must be non-empty.")
        if any(not cls.isSafeRelPath(ef) for ef in exp):
            raise ValueError(f"Unsafe expected_file in batch {bid}.")
        prompt_str = str(b.get("prompt") or "")
        if not prompt_str.strip() or len(prompt_str) > 800:
            raise ValueError(f"Batch {bid} prompt must be 1..800 chars.")

    @classmethod
    def validateSchema(
        cls, sprint_obj: Mapping[str, Any], projects_root: Path, virtual_files: Sequence[str] = ()
    ) -> Dict[str, Any]:
        """Validate a SPRINT dict against <=16-char ID and Section 6 rules."""
        if not isinstance(sprint_obj, Mapping):
            raise ValueError("SPRINT manifest must be a JSON object.")
        root = Path(projects_root).expanduser().resolve()
        virt_set = {str(v) for v in virtual_files if v}
        sprint_id = str(sprint_obj.get("sprint_id") or "")
        if not SPRINT_ID_16_RE.match(sprint_id):
            raise ValueError(f"Invalid or >16-char sprint_id: {sprint_id!r}")
        if not str(sprint_obj.get("title") or "").strip():
            raise ValueError("SPRINT title must be non-empty.")
        if "name" in sprint_obj and not str(sprint_obj.get("name") or "").strip():
            raise ValueError("SPRINT name must be non-empty when provided.")
        if "data_only" in sprint_obj and not isinstance(sprint_obj.get("data_only"), bool):
            raise ValueError("SPRINT data_only must be a boolean.")

        t_projs = sprint_obj.get("target_projects")
        if (
            not isinstance(t_projs, Sequence)
            or isinstance(t_projs, (str, bytes))
            or not t_projs
        ):
            raise ValueError("target_projects must be a non-empty list.")
        max_disc = sprint_obj.get("max_discovery_turns", 1)
        if (
            not isinstance(max_disc, int)
            or isinstance(max_disc, bool)
            or not (0 <= max_disc <= 3)
        ):
            raise ValueError("max_discovery_turns must be an integer in 0..3.")
        for cf in sprint_obj.get("context_files") or []:
            cf_str = str(cf)
            if not cls.isSafeRelPath(cf_str) or (
                cf_str not in virt_set and not (root / cf_str).is_file()
            ):
                raise ValueError(f"Invalid or missing context_file: {cf!r}")

        batches = sprint_obj.get("batches")
        if (
            not isinstance(batches, Sequence)
            or isinstance(batches, (str, bytes))
            or not (1 <= len(batches) <= 32)
        ):
            raise ValueError("batches must contain 1..32 BatchSpec entries.")
        allowed = {"id", "title", "gear", "expected_files", "run_tests", "prompt"}
        seen_ids: set[str] = set()
        for b in batches:
            cls._validateBatchSpec(b, allowed, seen_ids)
        return dict(sprint_obj)

    @staticmethod
    def formatWaveNaming(
        stream: str, mode: str, ver_int: int, w_idx: int,
        total_waves: int, item_count: int,
    ) -> Dict[str, str]:
        """Return <=16-char sprint_id, pack/sprint filenames, title, banner."""
        is_ax = str(stream).lower() == "audiox"
        w2, tot2 = f"{w_idx :02d}", f"{total_waves :02d}"
        table = {
            (True, ManifestBuilder.WAVE_MODE_SUMMARIES): (
                f"corpus_audiox_summary_wave_{w2}.md", f"sprint_audiox_summary_wave_{w2}.txt",
                f"ax-sum-w{w2}", f"AudioX Layer-A Timeless Summary Generation - Wave {w2}/{tot2}",
                f"# AudioX Transcript Summary Wave {w2} ({item_count} item(s))",
            ),
            (True, ManifestBuilder.WAVE_MODE_DETAILS): (
                f"corpus_audiox_details_v{ver_int}_wave_{w2}.md",
                f"sprint_audiox_details_v{ver_int}_wave_{w2}.txt", f"ax-det-v{ver_int}-w{w2}",
                f"HCIP v{ver_int} AudioX Layer-B Details Reconciliation - Wave {w2}/{tot2}",
                f"# AudioX Layer-B Summary Wave {w2} ({item_count} summary(s))",
            ),
            (True, ManifestBuilder.WAVE_MODE_BOTH): (
                f"corpus_audiox_wave_{w2}.md", f"sprint_audiox_wave_{w2}.txt",
                f"ax-v{ver_int}-w{w2}", f"HCIP v{ver_int} AudioX v2.9 Corpus Regeneration - Wave {w2}/{tot2}",
                f"# AudioX Transcript Wave {w2} ({item_count} item(s))",
            ),
            (False, ManifestBuilder.WAVE_MODE_SUMMARIES): (
                f"corpus_chat_summary_wave_{w2}.md", f"sprint_qs_chats_summary_wave_{w2}.txt",
                f"qs-sum-w{w2}", f"QS Chat Layer-A Timeless Summary Generation - Wave {w2}/{tot2}",
                f"# QS Debloated Chat Summary Wave {w2} ({item_count} session(s))",
            ),
            (False, ManifestBuilder.WAVE_MODE_DETAILS): (
                f"corpus_chat_details_v{ver_int}_wave_{w2}.md",
                f"sprint_qs_chats_details_v{ver_int}_wave_{w2}.txt", f"qs-det-v{ver_int}-w{w2}",
                f"HCIP v{ver_int} Chat Layer-B Details Reconciliation - Wave {w2}/{tot2}",
                f"# QS Chat Layer-B Summary Wave {w2} ({item_count} summary(s))",
            ),
        }
        default_spec = (
            f"corpus_chat_wave_{w2}.md", f"sprint_qs_chats_wave_{w2}.txt",
            f"qs-chat-v{ver_int}-w{w2}",
            f"HCIP v{ver_int} Chat Corpus v1.3 Regeneration - Wave {w2}/{tot2}",
            f"# QS Debloated Chat Wave {w2} ({item_count} session(s))",
        )
        p_name, s_name, sid, title, banner = table.get((is_ax, mode), default_spec)
        return {
            "pack_name": p_name, "sprint_name": s_name,
            "sprint_id": sid[ : 16], "title": title, "banner": banner,
        }

    @staticmethod
    def _clipUtf8Lines(text: str, max_bytes: int) -> str:
        """Clip text on whole-line or UTF-8 char boundaries within max_bytes."""
        limit = max(64, int(max_bytes))
        if len(text.encode("utf-8")) <= limit:
            return text
        kept: List[str] = []
        used = 0
        for ln in text.splitlines():
            ln_b = len(ln.encode("utf-8"))
            sep = 1 if kept else 0
            if kept and used + sep + ln_b > limit:
                break
            if not kept and ln_b > limit:
                out_chars: List[str] = []
                c_b = 0
                for ch in ln:
                    ch_len = len(ch.encode("utf-8"))
                    if c_b + ch_len > limit:
                        break
                    out_chars.append(ch)
                    c_b += ch_len
                return "".join(out_chars)
            kept.append(ln)
            used += sep + ln_b
        return "\n".join(kept)

    @classmethod
    def _wrapBoundedBody(
        cls, begin_line: str, body: str, end_line: str, max_entry_bytes: int
    ) -> Tuple[str, int]:
        """Wrap body inside begin/end markers clamped to <= max_entry_bytes."""
        clean = body.strip()
        wrapped = f"{begin_line}\n\n{clean}\n\n{end_line}"
        w_bytes = len(wrapped.encode("utf-8"))
        if w_bytes <= max_entry_bytes:
            return wrapped, w_bytes
        overhead = len(f"{begin_line}\n\n\n\n{end_line}".encode("utf-8")) + 16
        clipped = cls._clipUtf8Lines(clean, max(64, max_entry_bytes - overhead))
        bounded = f"{begin_line}\n\n{clipped}\n\n{end_line}"
        return bounded, len(bounded.encode("utf-8"))

    @staticmethod
    def _readLayerAText(item_dir: Path) -> str:
        """Read analysis.md or analysis parts first, falling back to legacy summary."""
        if not item_dir.is_dir():
            return ""
        ana_p = item_dir / "analysis.md"
        if ana_p.is_file():
            txt = ana_p.read_text(encoding="utf-8").strip()
            if txt:
                return txt
        ana_parts = sorted(item_dir.glob("analysis_part_*_of_*.md"))
        if ana_parts:
            joined = "\n\n---\n\n".join(
                p.read_text(encoding="utf-8").strip() for p in ana_parts if p.is_file()
            ).strip()
            if joined:
                return joined
        sum_p = item_dir / "summary.md"
        if sum_p.is_file():
            txt = sum_p.read_text(encoding="utf-8").strip()
            if txt:
                return txt
        sum_parts = sorted(item_dir.glob("summary_part_*_of_*.md"))
        if sum_parts:
            return "\n\n---\n\n".join(
                p.read_text(encoding="utf-8").strip() for p in sum_parts if p.is_file()
            ).strip()
        return ""

    @classmethod
    def expandDetails(
        cls, stream: str, base_root: Path, items: Sequence[Mapping[str, Any]],
        max_wave_bytes: int, reserve_bytes: int, paths: Optional[Any] = None,
    ) -> List[Tuple[Mapping[str, Any], str, int]]:
        """Build newest-first Layer-B wave entries from analysis.md or legacy summary.md."""
        cap = int(max_wave_bytes) - int(reserve_bytes) - 128
        is_ax = str(stream).lower() == "audiox"
        entries: List[Tuple[Mapping[str, Any], str, int]] = []
        for entry in reversed(list(items)):
            if is_ax:
                col, name = str(entry["collection"]), str(entry["item_name"])
                item_dir, tag = base_root / col / name, f"ITEM_SUMMARY: {col}/{name}"
            else:
                cids = list(entry.get("chat_ids") or ())
                if not cids or paths is None:
                    continue
                label = str(cids[0])
                item_dir, tag = paths.chat_analysis_dir(label), f"CHAT_SUMMARY: {label}"
            s_txt = cls._readLayerAText(item_dir)
            if not s_txt:
                continue
            ctx_p = item_dir / "context.md"
            c_txt = ctx_p.read_text(encoding="utf-8").strip() if ctx_p.is_file() else ""
            body = f"### Human Context (context.md)\n{c_txt}\n\n---\n\n{s_txt}" if c_txt else s_txt
            if len(body.encode("utf-8")) > cap:
                body = cls._clipUtf8Lines(body, cap)
            chunk = f"===== BEGIN {tag} =====\n\n{body}\n\n===== END {tag} ====="
            entries.append((entry, chunk, len(chunk.encode("utf-8"))))
        return entries

    @classmethod
    def _loadOrRenderChat(cls, paths: Any, chat_id: str) -> str:
        """Read existing transcript.md or render it in memory without disk IO."""
        trans_p = paths.chat_analysis_dir(chat_id) / "transcript.md"
        if trans_p.is_file():
            return trans_p.read_text(encoding="utf-8")
        for acct in catalog.ChatCatalog.discoverAccounts(paths):
            chat = catalog.HeaderCache.hydrateChat(paths, acct, chat_id)
            if chat is not None:
                md, _ = digest.TranscriptExporter.renderTranscript(
                    chat, paths.projects_root
                )
                return md
        return ""

    @classmethod
    def _expandDryParts(
        cls, sess: Mapping[str, Any], cid: str, raw_t: str, raw_c: str,
        eff_cap: int, part_cap: int,
    ) -> List[Tuple[Mapping[str, Any], str, int]]:
        """Split an oversized single-chat dry-run transcript into analysis part tuples."""
        parts = MegaChatSplitter.splitParts(raw_t, raw_c, max_part_bytes=part_cap)
        tot_p = len(parts)
        seg_entries: List[Tuple[Mapping[str, Any], str, int]] = []
        for idx, p_txt in enumerate(parts, start=1):
            out_rel = f"qs/data/analysis/{cid}/analysis_part_{idx :02d}_of_{tot_p :02d}.md"
            tag = f"CHAT_ID: {cid} (PART {idx} OF {tot_p})"
            p_chunk, p_bytes = cls._wrapBoundedBody(
                f"===== BEGIN {tag} =====", p_txt, f"===== END {tag} =====", eff_cap
            )
            p_sess = {
                **dict(sess), "_part_index": idx, "_part_total": tot_p,
                "turn_1": {**dict(sess["turn_1"]), "expected_outputs": [out_rel]},
                "turn_2": None,
            }
            seg_entries.append((p_sess, p_chunk, p_bytes))
        return seg_entries

    @classmethod
    def expandDrySession(
        cls, paths: Any, sess: Mapping[str, Any],
        max_single_bytes: int = MegaChatSplitter.MAX_SINGLE_ENTRY_BYTES,
        max_part_bytes: int = MegaChatSplitter.MAX_PART_CHUNK_BYTES,
    ) -> Tuple[List[Tuple[Mapping[str, Any], str, int]], List[Tuple[Mapping[str, Any], str, int]]]:
        """Expand a QS chat session in memory for dry-run preflight."""
        cids = [str(c) for c in (sess.get("chat_ids") or ())]
        if cids and all((paths.chat_analysis_dir(c) / "transcript.md").is_file() for c in cids):
            return MegaChatSplitter.expandSession(paths, sess, max_single_bytes, max_part_bytes)
        raw_cap = max(2048, int(max_single_bytes))
        eff_cap = max(1024, raw_cap - min(MegaChatSplitter.WAVE_BANNER_RESERVE_BYTES, raw_cap // 8))
        part_cap = min(int(max_part_bytes), max(1024, eff_cap - MegaChatSplitter.WRAPPER_RESERVE_BYTES))
        chunks: List[str] = []
        raw_t = raw_c = ""
        for cid in cids:
            raw_t = cls._loadOrRenderChat(paths, cid)
            c_path = paths.chat_analysis_dir(cid) / "context.md"
            raw_c = c_path.read_text(encoding="utf-8").strip() if c_path.is_file() else ""
            body = f"### Human Context (context.md)\n{raw_c}{MegaChatSplitter.TURN_SEP}{raw_t}" if raw_c else raw_t
            chunks.append(f"===== BEGIN CHAT_ID: {cid} =====\n\n{body.strip()}\n\n===== END CHAT_ID: {cid} =====")
        joined = "\n\n".join(chunks)
        j_bytes = len(joined.encode("utf-8"))
        if j_bytes <= eff_cap or not cids:
            return [(sess, joined, j_bytes)], []
        if len(cids) > 1:
            norm_all: List[Tuple[Mapping[str, Any], str, int]] = []
            seg_all: List[Tuple[Mapping[str, Any], str, int]] = []
            t1_base = dict(sess.get("turn_1") or {})
            base_outs = [str(x) for x in (t1_base.get("expected_outputs") or ())]
            for cid in cids:
                cid_prefix = f"qs/data/analysis/{cid}/"
                sub_outs = [p for p in base_outs if p.startswith(cid_prefix)] or [f"{cid_prefix}analysis.md"]
                sub = {
                    **dict(sess), "chat_ids": [cid], "session_mode": "solo_summary_1_turn",
                    "turn_1": {**t1_base, "expected_outputs": sub_outs},
                    "turn_2": None,
                }
                n_s, s_s = cls.expandDrySession(paths, sub, max_single_bytes, max_part_bytes)
                norm_all.extend(n_s)
                seg_all.extend(s_s)
            return norm_all, seg_all
        return [], cls._expandDryParts(sess, cids[0], raw_t, raw_c, eff_cap, part_cap)

    @classmethod
    def measureStaticCtx(
        cls,
        projects_root: Path,
        context_files: Sequence[str],
        wave_pack_rel: str,
    ) -> Tuple[int, List[Dict[str, Any]]]:
        """Sum on-disk UTF-8 byte sizes of static context_files."""
        root = Path(projects_root).expanduser().resolve()
        rows: List[Dict[str, Any]] = []
        total = 0
        for rel in context_files:
            rel_str = str(rel)
            if rel_str == wave_pack_rel:
                continue
            p = root / rel_str
            sz = p.stat().st_size if p.is_file() else 0
            total += sz
            rows.append(
                {"rel_path": rel_str, "bytes": sz, "kb": round(sz / 1024.0, 2)}
            )
        return total, rows

    @classmethod
    def summarizeWaves(
        cls, projects_root: Path, waves: Sequence[Mapping[str, Any]],
        stream: str = "chat", wave_mode: str = ManifestBuilder.WAVE_MODE_BOTH,
    ) -> Dict[str, Any]:
        """Compute static KB, wave KB, max entry KB, and induced Turn-1 KB."""
        root = Path(projects_root).expanduser().resolve()
        mode = ManifestBuilder.normWaveMode(wave_mode)
        is_det = mode == ManifestBuilder.WAVE_MODE_DETAILS
        wave_cap = cls.DETAILS_WAVE_CAP_BYTES if is_det else cls.WAVE_BUNDLE_CAP_BYTES
        rows: List[Dict[str, Any]] = []
        for w in waves:
            pack_rel = str(w.get("wave_pack_rel") or "")
            static_b, static_files = cls.measureStaticCtx(root, list(w.get("context_files") or ()), pack_rel)
            wave_b = int(w.get("wave_bytes") or 0)
            entry_b = int(w.get("max_entry_bytes") or wave_b)
            static_ok = static_b < cls.STATIC_SUMMARIES_CAP_BYTES if mode == ManifestBuilder.WAVE_MODE_SUMMARIES else True
            sid = str(w.get("sprint_id") or "")
            cap_ok = bool(len(sid) <= 16 and wave_b <= wave_cap and entry_b <= cls.WAVE_BUNDLE_CAP_BYTES and static_ok)
            rows.append({
                "wave_index": int(w["wave_index"]), "sprint_id": sid,
                "batch_count": int(w["batch_count"]), "static_bytes": static_b,
                "wave_bytes": wave_b, "max_entry_bytes": entry_b,
                "induced_turn1_bytes": static_b + wave_b, "static_files": static_files,
                "wave_pack_rel": pack_rel, "sprint_file_rel": str(w.get("sprint_file_rel") or ""),
                "cap_ok": cap_ok,
            })
        return {
            "stream": str(stream), "wave_mode": mode, "wave_count": len(rows),
            "total_batches": sum(r["batch_count"] for r in rows),
            "static_bytes": rows[0]["static_bytes"] if rows else 0,
            "max_wave_bytes": max((r["wave_bytes"] for r in rows), default=0),
            "max_entry_bytes": max((r["max_entry_bytes"] for r in rows), default=0),
            "max_induced_turn1_bytes": max((r["induced_turn1_bytes"] for r in rows), default=0),
            "all_caps_ok": all(r["cap_ok"] for r in rows), "waves": rows,
        }

    @classmethod
    def renderTable(cls, report: Mapping[str, Any]) -> str:
        """Render a zero-backtick ASCII induced-KB preflight table for stdout."""
        rows = list(report.get("waves") or ())
        status_lbl = "PASS" if report.get("all_caps_ok", True) else "OVER_CAP"
        st_kb = cls.formatKb(int(report.get("static_bytes") or 0))
        mw_kb = cls.formatKb(int(report.get("max_wave_bytes") or 0))
        mi_kb = cls.formatKb(int(report.get("max_induced_turn1_bytes") or 0))
        hdr = (
            f"[PREFLIGHT] Stream={report.get('stream')} | "
            f"Mode={report.get('wave_mode')} | "
            f"Waves={report.get('wave_count', 0)} | "
            f"Batches={report.get('total_batches', 0)} | "
            f"Static={st_kb} KB | MaxWave={mw_kb} KB | "
            f"MaxInduced={mi_kb} KB | {status_lbl}"
        )
        if not rows:
            return hdr
        cols = (
            "  Wave | Sprint ID        | Batches | Static KB | Wave KB | "
            "MaxEntry KB | Induced KB | Gate"
        )
        sep = (
            "  -----+------------------+---------+-----------+---------+"
            "-------------+------------+-----"
        )
        body = [hdr, cols, sep]
        for r in rows:
            gate = "OK" if r["cap_ok"] else "FAIL"
            body.append(
                f"  {r['wave_index'] :02d}   | {r['sprint_id'] :<16} | "
                f"{r['batch_count'] :>7d} | "
                f"{cls.formatKb(r['static_bytes']) :>9} | "
                f"{cls.formatKb(r['wave_bytes']) :>7} | "
                f"{cls.formatKb(r['max_entry_bytes']) :>11} | "
                f"{cls.formatKb(r['induced_turn1_bytes']) :>10} | {gate}"
            )
        return "\n".join(body)

    @classmethod
    def _renderPilotTable(
        cls, manifest: Mapping[str, Any], report: Mapping[str, Any]
    ) -> str:
        """Render an <=80-col TextTable pilot wave readiness report."""
        rows = list(report.get("waves") or ())
        status = "PASS" if report.get("all_caps_ok", True) else "OVER_CAP"
        sessions = list(manifest.get("sessions") or ())
        cid = str((sessions[0].get("chat_ids") or ("none",))[0])[:16] if sessions else "none"
        hdr = (
            f"[PILOT-READY] Chat={cid} | Mode={report.get('wave_mode')} | "
            f"Waves={report.get('wave_count', 0)} | {status}"
        )[:80]
        if not rows:
            return hdr
        cols = [
            log.ProgressColumn("W", width=2, align="right"),
            log.ProgressColumn("SPRINT_ID", width=16, align="left"),
            log.ProgressColumn("BCH", width=3, align="right"),
            log.ProgressColumn("STATIC", width=8, align="right"),
            log.ProgressColumn("WAVE_KB", width=8, align="right"),
            log.ProgressColumn("INDUCED", width=8, align="right"),
            log.ProgressColumn("GATE", width=6, align="left"),
        ]
        data = [
            {
                "W": f"{int(r['wave_index']):02d}",
                "SPRINT_ID": str(r["sprint_id"])[:16],
                "BCH": str(int(r["batch_count"])),
                "STATIC": cls.formatKb(r["static_bytes"]),
                "WAVE_KB": cls.formatKb(r["wave_bytes"]),
                "INDUCED": cls.formatKb(r["induced_turn1_bytes"]),
                "GATE": "OK" if r["cap_ok"] else "FAIL",
            }
            for r in rows
        ]
        table = log.TextTable(cols, max_width=80).render(data)
        return f"{hdr}\n{table}"

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register the zero-CWD export-queue subcommand on qs_takeout.py."""
        p_exp = sub.add_parser(
            "export-queue",
            help="Export 2-turn, layer-separated, or 1-item pilot meta-chat waves.",
        )
        p_exp.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_exp.add_argument("--target-version", type=int, default=11, metavar="VER")
        p_exp.add_argument("--start", default=None, metavar="YYYY-MM-DD")
        p_exp.add_argument("--end", default=None, metavar="YYYY-MM-DD")
        p_exp.add_argument("--include-other", action="store_true")
        p_exp.add_argument("--force", action="store_true")
        p_exp.add_argument(
            "--layer-a-epoch", type=int, default=EpochArchiver.DEFAULT_LAYER_A_EPOCH,
            metavar="N", help="Integer Layer-A summary schema epoch header (default 1).",
        )
        p_exp.add_argument(
            "--reanalyze-below-epoch", type=int, default=None, metavar="N",
            help="Archive summary.md files below epoch N via Path.rename.",
        )
        p_exp.add_argument("--pilot", action="store_true", help="Select 1 newest eligible chat.")
        p_exp.add_argument("--export-sprints", action="store_true")
        p_exp.add_argument("--preflight", action="store_true", help="Print induced-KB preflight table.")
        layer_grp = p_exp.add_mutually_exclusive_group()
        layer_grp.add_argument("--summaries-only", action="store_true")
        layer_grp.add_argument("--details-only", action="store_true")
        p_exp.add_argument("-o", "--output", default=None, metavar="PATH")
        p_exp.add_argument("--json", action="store_true", dest="as_json")
        return p_exp

    @staticmethod
    def _formatOutputLines(
        rel_paths: Sequence[str], pattern_hint: str
    ) -> List[str]:
        """Format <=20 output paths verbatim or >20 as pattern + samples."""
        ordered = list(dict.fromkeys(str(p) for p in rel_paths if p))
        if not ordered:
            return [f"  Output pattern: {pattern_hint} (0 files written)"]
        if len(ordered) <= 20:
            return [f"  Output: {rel}" for rel in ordered]
        samples = ", ".join([*ordered[ : 3], ordered[-1]])
        return [
            f"  Output pattern: {pattern_hint} "
            f"({len(ordered)} files written; samples: {samples})"
        ]

    @classmethod
    def _printQueueReport(
        cls, wave_mode: str, q_rel: str, manifest: Mapping[str, Any],
        waves: Sequence[Mapping[str, Any]], preflight_report: Optional[Mapping[str, Any]],
        is_dry: bool,
    ) -> None:
        """Print export-queue summary, preflight or pilot table, and Output receipts."""
        p_lbl = " PILOT" if manifest.get("pilot") else ""
        tag = f"[EXPORT-QUEUE{p_lbl} DRY-RUN]" if is_dry else f"[EXPORT-QUEUE{p_lbl}]"
        print(
            f"{tag} Mode={wave_mode} | Epoch={manifest.get('layer_a_epoch', 1)} | "
            f"SHA12={manifest.get('prompt_sha12', '')} | Candidates={manifest['candidate_chat_count']} | "
            f"Sessions={manifest['session_count']} (solo={manifest['solo_session_count']}, "
            f"tiny_grouped={manifest['grouped_tiny_session_count']}) -> {q_rel}"
        )
        if preflight_report is not None:
            rendered = (
                cls._renderPilotTable(manifest, preflight_report)
                if manifest.get("pilot")
                else cls.renderTable(preflight_report)
            )
            print(rendered)
        if is_dry:
            for ln in cls._formatOutputLines([], q_rel):
                print(ln)
            return
        written: List[str] = [q_rel, *(str(r) for r in (manifest.get("archived_legacy_summaries") or ()) if r)]
        for w in waves:
            print(f"  [SPRINT-WAVE {w['wave_index'] :02d}] {w['batch_count']} batch(es) ({w['wave_bytes']} B) -> {w['sprint_file_rel']}")
            written.extend(str(w[k]) for k in ("wave_pack_rel", "sprint_file_rel") if w.get(k))
        written.extend(str(p) for p in (manifest.get("transcript_rel_paths") or ()) if p)
        for ln in cls._formatOutputLines(written, q_rel):
            print(ln)

    @classmethod
    def runCli(
        cls, paths: Any, args: argparse.Namespace, show_progress: Optional[bool] = None,
    ) -> int:
        """Execute export-queue across 2-turn, layer, preflight, and pilot."""
        sum_only = bool(getattr(args, "summaries_only", False))
        det_only = bool(getattr(args, "details_only", False))
        preflight = bool(getattr(args, "preflight", False))
        pilot = bool(getattr(args, "pilot", False))
        export_sprints = bool(getattr(args, "export_sprints", False))
        is_dry = preflight and not export_sprints
        show_prog = (not bool(getattr(args, "as_json", False))) if show_progress is None else bool(show_progress)
        wave_mode = ManifestBuilder.normWaveMode(summaries_only=sum_only, details_only=det_only)
        if show_prog:
            print(
                f"[EXPORT-QUEUE] Preparing {wave_mode} queue for v{args.target_version} meta-chat sessions...",
                file=sys.stderr, flush=True,
            )
        p_tag = "pilot_" if pilot else ""
        sfx = "summaries_queue" if sum_only else ("details_queue" if det_only else "queue")
        q_stem = f"gemini_meta_chat_{p_tag}{sfx}_v{args.target_version}.json"
        out_q = Path(args.output).expanduser().resolve() if args.output else (paths.bundles_dir() / q_stem)
        manifest = ManifestBuilder.buildChatManifest(
            paths=paths, version=args.target_version, account=args.account,
            start_ymd=args.start, end_ymd=args.end, include_other=args.include_other,
            force_reanalyze=args.force, out_path=out_q, show_progress=show_prog,
            wave_mode=wave_mode, dry_run=is_dry,
            layer_a_epoch=getattr(args, "layer_a_epoch", EpochArchiver.DEFAULT_LAYER_A_EPOCH),
            reanalyze_below_epoch=getattr(args, "reanalyze_below_epoch", None), pilot=pilot,
        )
        waves: List[Dict[str, Any]] = []
        preflight_report: Optional[Dict[str, Any]] = None
        if export_sprints or sum_only or det_only or preflight or pilot:
            waves = SprintPacker.buildChatWaves(
                paths, manifest, version=args.target_version, wave_mode=wave_mode, dry_run=is_dry
            )
            manifest["sprint_waves"] = waves
            if preflight or pilot:
                preflight_report = cls.summarizeWaves(paths.projects_root, waves, stream="chat", wave_mode=wave_mode)
                manifest["preflight"] = preflight_report
        if getattr(args, "as_json", False):
            print(json.dumps(manifest, indent=2, ensure_ascii=False))
            return 0
        cls._printQueueReport(wave_mode, paths.format_lexical_rel(out_q), manifest, waves, preflight_report, is_dry)
        return 0

    # Legacy snake_case 1-line compatibility aliases.
    format_kb = formatKb
    is_safe_rel_path = isSafeRelPath
    validate_sprint_manifest_schema = validateSchema
    format_wave_naming = formatWaveNaming
    expand_details_entries = expandDetails
    expand_dry_run_chat_session = expandDrySession
    measure_static_context_bytes = measureStaticCtx
    summarize_waves = summarizeWaves
    render_preflight_table = renderTable
    configure_export_queue_parser = configureParser
    configure_subparser = configureParser
    run_export_queue_cli = runCli
    run_cli = runCli
    _load_or_render_chat_transcript = _loadOrRenderChat
    _format_output_paths_lines = _formatOutputLines
    _print_export_queue_report = _printQueueReport
