"""Content-aligned cross-source Gemini chat auditor and repair coordinator."""

import argparse
import json
from pathlib import Path
import sys
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional, Sequence, Tuple

from mxy.core import log, workspace  # AtomicFileWriter, ProgressColumn
from mxy.qs import takeout  # ProgressReporter
from mxy.qs.takeout.gemini import catalog, model  # ChatCatalog, Chat, Turn
from .DateShadowHealer import DateShadowHealer

if TYPE_CHECKING:
    from .IntermediaryStore import IntermediaryStore


class ChatSyncAuditor:
    """Audits and repairs cross-source Gemini chat divergences cleanly."""

    @staticmethod
    def _removeTree(target: Path) -> None:
        """Delete files and subdirectories under target bottom-up."""
        if not target.is_dir():
            return
        children = sorted(
            target.rglob("*"), key=lambda p: len(p.parts), reverse=True
        )
        for child in children:
            if child.is_symlink() or child.is_file():
                child.unlink()
            elif child.is_dir():
                child.rmdir()
        target.rmdir()

    @classmethod
    def hydrateMirrorTurns(cls, mirror_dir: Path, m_chat: Any) -> bool:
        """Backfill missing thinking traces from turns/{NNN}/thinking.md."""
        turns_root = mirror_dir / "turns"
        if not turns_root.is_dir():
            return False
        mutated = False
        for pos, turn in enumerate(m_chat.turns, start=1):
            eff_idx = turn.turn_index if turn.turn_index is not None else pos
            th_file = turns_root / f"{max(1, int(eff_idx)) :03d}" / "thinking.md"
            if not turn.thinking_markdown and th_file.is_file():
                raw_th = th_file.read_text(encoding="utf-8").replace("\r\n", "\n").strip()
                if raw_th:
                    raw_t = {**turn.toDict(), "thinking_markdown": raw_th, "thinking_tokens": None, "total_tokens": None}
                    rebuilt = model.Turn.fromDict(raw_t)
                    turn.thinking_markdown, turn.thinking_tokens = rebuilt.thinking_markdown, rebuilt.thinking_tokens
                    turn.total_tokens, turn.token_count_source = rebuilt.total_tokens, rebuilt.token_count_source
                    mutated = True
        return mutated

    @classmethod
    def findOrphanTurnDirs(
        cls, mirror_dir: Path, valid_turn_count: int
    ) -> List[Path]:
        """Return sorted turns/{NNN} subdirectories outside 1..valid_turn_count."""
        turns_root = mirror_dir / "turns"
        if not turns_root.is_dir():
            return []
        cap = max(0, int(valid_turn_count))
        orphans: List[Path] = []
        for child in sorted(turns_root.iterdir(), key=lambda p: p.name):
            if not child.is_dir() or not child.name.isdigit():
                continue
            idx = int(child.name)
            if idx < 1 or idx > cap or child.name != f"{idx :03d}":
                orphans.append(child)
        return orphans

    @classmethod
    def pruneOrphanDirs(cls, mirror_dir: Path, valid_turn_count: int) -> int:
        """Delete orphan trailing turns/{NNN} folders and return pruned count."""
        orphans = cls.findOrphanTurnDirs(mirror_dir, valid_turn_count)
        for folder in orphans:
            cls._removeTree(folder)
        return len(orphans)

    @classmethod
    def syncMirrorDir(cls, mirror_dir: Path, chat: Any) -> Dict[str, int]:
        """Write deduplicated chat.json and turns/001..N files atomically."""
        writer = workspace.AtomicFileWriter
        mirror_dir.mkdir(parents=True, exist_ok=True)
        for pos, turn in enumerate(chat.turns, start=1):
            turn.turn_index = pos
        writer.write_json_atomic(mirror_dir / "chat.json", chat.toDict())
        for pos, turn in enumerate(chat.turns, start=1):
            t_dir = mirror_dir / "turns" / f"{pos :03d}"
            t_dir.mkdir(parents=True, exist_ok=True)
            writer.write_text_atomic(t_dir / "prompt.md", turn.prompt.markdown.rstrip("\n") + "\n")
            writer.write_text_atomic(t_dir / "response.md", turn.response.markdown.rstrip("\n") + "\n")
            th_path = t_dir / "thinking.md"
            if turn.thinking_markdown:
                writer.write_text_atomic(th_path, turn.thinking_markdown.rstrip("\n") + "\n")
            elif th_path.exists():
                th_path.unlink()
            writer.write_json_atomic(t_dir / "turn.json", turn.toDict())
        pruned = cls.pruneOrphanDirs(mirror_dir, len(chat.turns))
        return {"turns_synced": len(chat.turns), "orphan_dirs_pruned": pruned}

    @classmethod
    def inspectSingleChat(
        cls, chat: Any, store_side: str, mirror_dir: Optional[Path] = None
    ) -> List[Dict[str, Any]]:
        """Inspect a standalone mirror or intermediary Chat for twins/orphans."""
        probe = model.Chat.fromDict(chat.toDict())
        dedup = probe.dedupTurns()
        found: List[Dict[str, Any]] = []
        removed = int(dedup["removed"])
        if removed > 0:
            found.append({
                "kind": "duplicate_twin_turns", "chat_id": chat.chat_id,
                "turn_index": None,
                "mirror_duplicates": removed if store_side == "mirror" else 0,
                "intermediary_duplicates": removed if store_side == "intermediary" else 0,
                "detail": (
                    f"Duplicate twin turns persisted in {store_side}-only chat "
                    f"(removed={removed}, raw_turns={len(chat.turns)})"
                ),
            })
        if mirror_dir is not None:
            orphans = cls.findOrphanTurnDirs(mirror_dir, len(probe.turns))
            if orphans and removed == 0:
                found.append({
                    "kind": "orphan_mirror_turn_dirs", "chat_id": chat.chat_id,
                    "turn_index": None, "orphan_count": len(orphans),
                    "detail": f"Mirror has {len(orphans)} orphan turn folder(s) on disk",
                })
        return found

    @classmethod
    def _checkDateAndUpgrade(
        cls, chat_id: str, m_t: Any, i_t: Any,
        eff_idx: Optional[int], sources: List[str], found: List[Dict[str, Any]],
    ) -> None:
        """Append date-shadow and unupgraded Takeout response issues."""
        if (
            (m_t.timestamp_epoch <= 0.0) != (i_t.timestamp_epoch <= 0.0)
            and m_t.date_ymd and i_t.date_ymd and m_t.date_ymd != i_t.date_ymd
        ):
            found.append({
                "kind": "harvest_date_shadow", "chat_id": chat_id,
                "turn_index": eff_idx, "sources": sources,
                "existing_ymd": m_t.date_ymd, "incoming_ymd": i_t.date_ymd,
                "detail": f"Harvest fallback date {m_t.date_ymd} vs real date {i_t.date_ymd} at turn {eff_idx}",
            })
        to_src = model.Turn.CAPTURE_TAKEOUT
        m_unup = (
            i_t.capture_source == to_src and m_t.capture_source != to_src
            and m_t.response.char_count > 0
            and (m_t.response.markdown != i_t.response.markdown or (bool(m_t.thinking_markdown) and not bool(i_t.thinking_markdown)))
        )
        i_unup = (
            m_t.capture_source == to_src and i_t.capture_source != to_src
            and i_t.response.char_count > 0
            and (i_t.response.markdown != m_t.response.markdown or (bool(i_t.thinking_markdown) and not bool(m_t.thinking_markdown)))
        )
        if m_unup or i_unup:
            lbl = "Intermediary" if m_unup else "Mirror"
            found.append({
                "kind": "takeout_response_unupgraded", "chat_id": chat_id,
                "turn_index": eff_idx, "sources": sources,
                "detail": f"{lbl} still holds google_takeout response on turn {eff_idx}",
            })

    @classmethod
    def _compareAlignedPairs(
        cls, chat_id: str,
        paired: Sequence[Tuple[Any, Any, Dict[str, Any]]],
        found: List[Dict[str, Any]],
    ) -> None:
        """Append content, clipped-prompt, date, and upgrade turn issues."""
        for m_t, i_t, match_meta in paired:
            eff_idx = i_t.turn_index if i_t.turn_index is not None else m_t.turn_index
            sources = sorted({m_t.capture_source, i_t.capture_source})
            div = model.Turn.detect_content_divergence(
                m_t, i_t, prefix_chars=model.Chat.CROSS_SOURCE_PREFIX_CHARS
            )
            if div is not None:
                div_entry = {**div, "turn_index": eff_idx}
                found.append(div_entry)
                if div_entry["kind"] == "prompt_divergence":
                    continue
            c_side = match_meta.get("clipped_side")
            if c_side in ("a", "b") and m_t.prompt.markdown != i_t.prompt.markdown:
                side_lbl = "mirror" if c_side == "a" else "intermediary"
                c_chars = int(match_meta.get("clipped_chars") or 0)
                found.append({
                    "kind": "clipped_prompt_recoverable", "chat_id": chat_id,
                    "turn_index": eff_idx, "clipped_side": side_lbl,
                    "clipped_chars": c_chars, "sources": sources,
                    "detail": f"Clipped prompt ({c_chars} leading chars on {side_lbl}) recoverable at turn {eff_idx}",
                })
            cls._checkDateAndUpgrade(chat_id, m_t, i_t, eff_idx, sources, found)

    @classmethod
    def compareChatPair(
        cls, m_chat: Any, i_chat: Any, mirror_dir: Optional[Path] = None
    ) -> List[Dict[str, Any]]:
        """Compare mirror and intermediary Chats by content alignment."""
        if m_chat.chat_id != i_chat.chat_id:
            return []
        aligned = m_chat.align_turns_against(i_chat)
        found: List[Dict[str, Any]] = []
        m_dup = int(aligned["self_dedup"]["removed"])
        i_dup = int(aligned["other_dedup"]["removed"])
        if m_dup > 0 or i_dup > 0:
            found.append({
                "kind": "duplicate_twin_turns", "chat_id": m_chat.chat_id,
                "turn_index": None, "mirror_duplicates": m_dup,
                "intermediary_duplicates": i_dup,
                "mirror_turns": len(m_chat.turns), "intermediary_turns": len(i_chat.turns),
                "detail": (
                    f"Duplicate twin turns persisted (mirror={m_dup}, intermediary={i_dup}; "
                    f"raw counts {len(m_chat.turns)} vs {len(i_chat.turns)})"
                ),
            })
        for kind, extra_turns, label in (
            ("mirror_extra_turns", aligned["self_extra"], "Mirror"),
            ("intermediary_extra_turns", aligned["other_extra"], "Intermediary"),
        ):
            if not extra_turns:
                continue
            idxs = [t.turn_index for t in extra_turns if t.turn_index is not None]
            other_lbl = "intermediary" if label == "Mirror" else "mirror"
            found.append({
                "kind": kind, "chat_id": m_chat.chat_id,
                "turn_index": idxs[0] if len(idxs) == 1 else None,
                "extra_count": len(extra_turns), "turn_indices": idxs,
                "mirror_turns": len(aligned["self_clean"].turns),
                "intermediary_turns": len(aligned["other_clean"].turns),
                "detail": f"{label} has {len(extra_turns)} extra turn(s) absent from {other_lbl} (turns {idxs})",
            })
        if mirror_dir is not None:
            orphans = cls.findOrphanTurnDirs(mirror_dir, len(aligned["self_clean"].turns))
            if orphans and m_dup == 0:
                found.append({
                    "kind": "orphan_mirror_turn_dirs", "chat_id": m_chat.chat_id,
                    "turn_index": None, "orphan_count": len(orphans),
                    "detail": f"Mirror has {len(orphans)} orphan turn folder(s) on disk",
                })
        cls._compareAlignedPairs(m_chat.chat_id, aligned["paired"], found)
        return found

    @classmethod
    def reconcileChatPair(
        cls, account: str, mirror_dir: Path, m_chat: Any, i_chat: Optional[Any],
    ) -> Tuple[Any, Dict[str, int]]:
        """Deduplicate, heal date shadows, collapse suffixes, and reconcile stores."""
        combined = model.Chat.fromDict(m_chat.toDict())
        cls.hydrateMirrorTurns(mirror_dir, combined)
        combined.account = account
        m_dedup = combined.dedupTurns()
        prov_p = mirror_dir / "provenance" / "turns.json"
        prov_doc = json.loads(prov_p.read_text(encoding="utf-8")) if prov_p.is_file() else None
        i_removed, i_unclipped, i_clean = 0, 0, None
        if i_chat is not None:
            i_clean = model.Chat.fromDict(i_chat.toDict())
            i_dedup = i_clean.dedupTurns()
            i_removed, i_unclipped = int(i_dedup["removed"]), int(i_dedup["unclipped"])
        healed = DateShadowHealer.healChatPair(combined, i_clean, prov_doc=prov_doc)
        if i_clean is not None:
            combined.mergeChat(i_clean)
        post_dedup = combined.dedupTurns()
        collapsed, suff_dups = DateShadowHealer.collapseTurns(combined.turns)
        if suff_dups:
            combined.turns = [
                model.Turn.fromDict(t.toDict()) if (t.prompt_tokens is None or t.total_tokens is None) else t
                for t in collapsed
            ]
            DateShadowHealer.archiveGhostSlots(
                mirror_dir, suff_dups, dry_run=False, valid_turn_count=len(combined.turns)
            )
        sync_meta = cls.syncMirrorDir(mirror_dir, combined)
        return combined, {
            "duplicate_turns_removed": int(m_dedup["removed"]) + i_removed + int(post_dedup["removed"]) + len(suff_dups),
            "prompts_unclipped": int(m_dedup["unclipped"]) + i_unclipped + int(post_dedup["unclipped"]),
            "orphan_dirs_pruned": int(sync_meta["orphan_dirs_pruned"]),
            "date_shadows_healed": healed,
        }

    @classmethod
    def findStaleDayRows(
        cls, store: "IntermediaryStore", chats_by_id: Mapping[str, Any]
    ) -> List[Dict[str, Any]]:
        """Find stale gemini_turn records in days/*.jsonl absent from chats."""
        d_root = store.daysDir()
        if not d_root.is_dir():
            return []
        valid_keys = {
            (c.chat_id, t.turn_id, t.date_ymd)
            for c in chats_by_id.values()
            for t in c.turns
        }
        stale: List[Dict[str, Any]] = []
        for d_file in sorted(d_root.rglob("*.jsonl")):
            if d_file.name.startswith(".") or d_file.name.endswith(".tmp"):
                continue
            ymd = d_file.stem
            for raw_line in d_file.read_text(encoding="utf-8").splitlines():
                stripped = raw_line.strip()
                if not stripped:
                    continue
                rec = json.loads(stripped)
                if rec.get("record_kind") != "gemini_turn":
                    continue
                cid = str(rec.get("chat_id") or "")
                tid = str(rec.get("record_id") or rec.get("turn_id") or "")
                if (cid, tid, ymd) not in valid_keys:
                    stale.append({"date_ymd": ymd, "chat_id": cid, "turn_id": tid})
        return stale

    @classmethod
    def _loadInterChats(
        cls, store: "IntermediaryStore", rep: Any = None, every: Optional[int] = None
    ) -> Dict[str, Any]:
        """Load Tier-2 IntermediaryStore chats with an eager streaming progress table."""
        c_dir = store.chatsDir()
        c_paths = (
            sorted(p for p in c_dir.glob("*/*.json") if not p.name.startswith("."))
            if c_dir.is_dir() else []
        )
        cols = [log.ProgressColumn.uidColumn()]
        tbl = rep.startTable("Loading Tier-2 chats", len(c_paths), columns=cols, every=every) if rep is not None else None
        inter_by_id: Dict[str, Any] = {}
        for c_path in c_paths:
            chat = model.Chat.fromDict(json.loads(c_path.read_text(encoding="utf-8")))
            inter_by_id[chat.chat_id] = chat
            if tbl is not None:
                tbl.step(uid=chat.chat_id[ : 8])
        return inter_by_id

    @classmethod
    def _loadMirrorChats(
        cls, eff_mirror: Path, rep: Any = None, every: Optional[int] = None
    ) -> Dict[str, Tuple[Path, Any]]:
        """Load persisted mirror chat.json descriptors keyed by chat_id."""
        mirror_by_id: Dict[str, Tuple[Path, Any]] = {}
        if not eff_mirror.is_dir():
            return mirror_by_id
        cands = [
            child for child in sorted(eff_mirror.iterdir(), key=lambda p: p.name)
            if child.is_dir() and (child / "chat.json").is_file()
        ]
        cols = [log.ProgressColumn.uidColumn()]
        tbl = rep.startTable("Loading mirror chats", len(cands), columns=cols, every=every) if rep is not None else None
        for child in cands:
            mc = model.Chat.fromDict(json.loads((child / "chat.json").read_text(encoding="utf-8")))
            mirror_by_id[mc.chat_id] = (child, mc)
            if tbl is not None:
                tbl.step(uid=mc.chat_id[ : 8])
        return mirror_by_id

    @classmethod
    def _auditCollections(
        cls, store: "IntermediaryStore", inter_by_id: Dict[str, Any],
        mirror_by_id: Mapping[str, Tuple[Path, Any]], repair: bool,
        rep: Any = None, every: Optional[int] = None,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
        """Audit shared, inter-only, and mirror-only chats and apply repairs."""
        shared_ids = sorted(set(inter_by_id) & set(mirror_by_id))
        inter_only_ids = sorted(set(inter_by_id) - set(mirror_by_id))
        mirror_only_ids = sorted(set(mirror_by_id) - set(inter_by_id))
        total = len(shared_ids) + len(inter_only_ids) + len(mirror_only_ids)
        cols = [log.ProgressColumn.uidColumn(), log.ProgressColumn.counterColumn("conflicts", label="conf", width=5)]
        tbl = rep.startTable("Auditing chats", total, columns=cols, every=every) if rep is not None else None
        conflicts: List[Dict[str, Any]] = []
        counts = {"repaired": 0, "dup_removed": 0, "unclipped": 0, "orphans_pruned": 0, "shadows_healed": 0}
        writer = workspace.AtomicFileWriter
        for cid in shared_ids:
            m_dir, m_chat = mirror_by_id[cid]
            issues = cls.compareChatPair(m_chat, inter_by_id[cid], mirror_dir=m_dir)
            conflicts.extend(issues)
            if repair and issues:
                rep_c, meta = cls.reconcileChatPair(store.account, m_dir, m_chat, inter_by_id[cid])
                writer.write_json_atomic(store.chatPath(cid), rep_c.toDict())
                inter_by_id[cid] = rep_c
                counts["repaired"] += 1
                counts["dup_removed"] += meta["duplicate_turns_removed"]
                counts["unclipped"] += meta["prompts_unclipped"]
                counts["orphans_pruned"] += meta["orphan_dirs_pruned"]
                counts["shadows_healed"] += meta.get("date_shadows_healed", 0)
            if tbl is not None:
                tbl.step(uid=cid[ : 8], conflicts=len(conflicts))
        for cid in inter_only_ids:
            i_chat = inter_by_id[cid]
            i_issues = cls.inspectSingleChat(i_chat, store_side="intermediary")
            conflicts.extend(i_issues)
            if repair and i_issues:
                d_res = i_chat.dedupTurns()
                counts["shadows_healed"] += DateShadowHealer.healChatPair(i_chat, None)
                writer.write_json_atomic(store.chatPath(cid), i_chat.toDict())
                counts["repaired"] += 1
                counts["dup_removed"] += int(d_res["removed"])
                counts["unclipped"] += int(d_res["unclipped"])
            if tbl is not None:
                tbl.step(uid=cid[ : 8], conflicts=len(conflicts))
        for cid in mirror_only_ids:
            m_dir, m_chat = mirror_by_id[cid]
            conflicts.extend(cls.inspectSingleChat(m_chat, store_side="mirror", mirror_dir=m_dir))
            if repair:
                rep_c, meta = cls.reconcileChatPair(store.account, m_dir, m_chat, None)
                writer.write_json_atomic(store.chatPath(cid), rep_c.toDict())
                inter_by_id[cid] = rep_c
                counts["repaired"] += 1
                counts["dup_removed"] += meta["duplicate_turns_removed"]
                counts["unclipped"] += meta["prompts_unclipped"]
                counts["orphans_pruned"] += meta["orphan_dirs_pruned"]
                counts["shadows_healed"] += meta.get("date_shadows_healed", 0)
            if tbl is not None:
                tbl.step(uid=cid[ : 8], conflicts=len(conflicts))
        return conflicts, counts

    @classmethod
    def _runHygienePass(
        cls, store: "IntermediaryStore", eff_mirror: Path,
        fix_hygiene: bool, dry_run: bool, inter_by_id: Dict[str, Any],
        sim_out: Dict[str, Dict[str, Any]], rep: Any = None,
        every: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """Run optional MirrorHygieneRepairer pass without mutating Tier-1 CAS."""
        if not fix_hygiene:
            return None
        from .MirrorHygieneRepairer import MirrorHygieneRepairer

        return MirrorHygieneRepairer.repairAccount(
            store.paths, store.account, mirror_root=eff_mirror,
            dry_run=bool(dry_run), sync_intermediary=not bool(dry_run),
            inter_by_id=inter_by_id, progress=rep, progress_every=every,
            simulated_out=sim_out,
        )

    @classmethod
    def _tallyConflicts(
        cls, store: "IntermediaryStore", inter_map: Mapping[str, Any],
        base_conflicts: Sequence[Dict[str, Any]], include_stale_days: bool,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
        """Append optional stale day rows and aggregate conflicts by kind."""
        out = list(base_conflicts)
        if include_stale_days:
            stale = cls.findStaleDayRows(store, inter_map)
            if stale:
                dates = sorted({r["date_ymd"] for r in stale})
                out.append({
                    "kind": "stale_day_ledger_rows", "chat_id": stale[0]["chat_id"],
                    "turn_index": None, "stale_count": len(stale), "dates": dates,
                    "detail": f"Found {len(stale)} stale day JSONL turn row(s) across {dates}",
                })
        by_kind: Dict[str, int] = {}
        for item in out:
            k = str(item.get("kind") or "unknown")
            by_kind[k] = by_kind.get(k, 0) + 1
        return out, by_kind

    @classmethod
    def auditStore(
        cls, store: "IntermediaryStore", mirror_root: Optional[Path] = None,
        repair: bool = False, fix_hygiene: bool = False, dry_run: bool = False,
        progress: Any = None, progress_every: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Audit and optionally repair cross-source conflicts and mirror hygiene."""
        eff_mirror = (
            Path(mirror_root).expanduser().resolve()
            if mirror_root is not None else store.paths.chatMirrorsDir(store.account)
        )
        rep = takeout.ProgressReporter.coerce(progress, use_scoped_default=False)
        every = max(1, int(progress_every)) if progress_every is not None else None
        eff_repair = bool(repair and not dry_run)
        inter_by_id = cls._loadInterChats(store, rep=rep, every=every)
        pre_conflicts, pre_by_kind = None, None
        if fix_hygiene:
            pre_m = cls._loadMirrorChats(eff_mirror, rep=rep, every=every)
            raw_pre, _ = cls._auditCollections(store, dict(inter_by_id), pre_m, False, rep=rep, every=every)
            pre_conflicts, pre_by_kind = cls._tallyConflicts(store, inter_by_id, raw_pre, True)
        sim_chats: Dict[str, Dict[str, Any]] = {}
        hygiene = cls._runHygienePass(
            store, eff_mirror, fix_hygiene, dry_run, inter_by_id, sim_chats, rep=rep, every=every
        )
        mirror_by_id = cls._loadMirrorChats(eff_mirror, rep=rep, every=every)
        eval_i, eval_m = (
            DateShadowHealer.buildSimState(inter_by_id, mirror_by_id, sim_chats)
            if (fix_hygiene and dry_run and sim_chats) else (inter_by_id, mirror_by_id)
        )
        raw_post, counts = cls._auditCollections(store, eval_i, eval_m, eff_repair, rep=rep, every=every)
        stale_rows = cls.findStaleDayRows(store, eval_i)
        inc_stale = not eff_repair and not bool(fix_hygiene and dry_run and sim_chats)
        conflicts, by_kind = cls._tallyConflicts(store, eval_i, raw_post, inc_stale)
        days_rebuilt = bool(hygiene and hygiene["repaired_chat_count"] > 0 and not dry_run)
        if eff_repair and (counts["repaired"] > 0 or stale_rows):
            store.rebuildIndex()
            days_rebuilt = True
        if pre_conflicts is None or pre_by_kind is None:
            pre_conflicts, pre_by_kind = list(conflicts), dict(by_kind)
        h_map = hygiene or {}
        h_shadows = int(h_map.get("healed_date_shadow_count") or 0)
        h_suffix = sum(int(c.get("suffix_duplicate_count") or 0) for c in (h_map.get("chats") or ()))
        return {
            "account": store.account, "dry_run": bool(dry_run), "fix_hygiene": bool(fix_hygiene),
            "intermediary_chat_count": len(eval_i), "mirror_chat_count": len(eval_m),
            "shared_chat_count": len(set(eval_i) & set(eval_m)),
            "intermediary_only_count": len(set(eval_i) - set(eval_m)),
            "mirror_only_count": len(set(eval_m) - set(eval_i)),
            "conflict_count": len(conflicts), "conflicts_by_kind": by_kind, "conflicts": conflicts,
            "pre_hygiene_conflict_count": len(pre_conflicts), "pre_hygiene_conflicts_by_kind": pre_by_kind,
            "pre_hygiene_conflicts": pre_conflicts, "post_hygiene_conflict_count": len(conflicts),
            "post_hygiene_conflicts_by_kind": by_kind, "post_hygiene_conflicts": conflicts,
            "repaired_chat_count": counts["repaired"], "duplicate_turns_removed": counts["dup_removed"],
            "prompts_unclipped": counts["unclipped"], "orphan_turn_dirs_pruned": counts["orphans_pruned"],
            "date_shadows_healed": int(counts["shadows_healed"]) + h_shadows, "days_rebuilt": days_rebuilt,
            "hygiene": hygiene, "hygiene_dirty_chat_count": int(h_map.get("dirty_chat_count") or 0),
            "hygiene_repaired_chat_count": int(h_map.get("repaired_chat_count") or 0),
            "shifted_slot_count": int(h_map.get("shifted_slot_count") or 0),
            "stripped_chip_line_count": int(h_map.get("stripped_chip_line_count") or 0),
            "restored_dunder_count": int(h_map.get("restored_dunder_count") or 0),
            "healed_date_shadow_count": h_shadows, "ghost_duplicate_count": int(h_map.get("ghost_duplicate_count") or 0),
            "suffix_duplicate_count": h_suffix,
        }

    @classmethod
    def formatAuditReport(cls, audit: Mapping[str, Any]) -> str:
        """Render a zero-backtick human-readable summary of auditStore()."""
        tag = "[SYNC-AUDIT DRY-RUN]" if audit.get("dry_run") else "[SYNC-AUDIT]"
        lines = [
            f"{tag} Account={audit.get('account')} | Intermediary={audit.get('intermediary_chat_count')} | "
            f"Mirrors={audit.get('mirror_chat_count')} | Shared={audit.get('shared_chat_count')} | "
            f"MirrorOnly={audit.get('mirror_only_count')} | Conflicts={audit.get('conflict_count')} | "
            f"Repaired={audit.get('repaired_chat_count', 0)}"
        ]
        hygiene = audit.get("hygiene")
        if isinstance(hygiene, Mapping):
            h_mode = "DRY-RUN" if hygiene.get("dry_run") else "APPLIED"
            suff_n = int(audit.get("suffix_duplicate_count") or sum(
                int(c.get("suffix_duplicate_count") or 0) for c in (hygiene.get("chats") or ())
            ))
            suff_seg = f" | SuffixCollapsed={suff_n}" if suff_n > 0 else ""
            lines.append(
                f"  [HYGIENE {h_mode}] Scanned={hygiene.get('scanned_mirror_count', 0)} | "
                f"Dirty={hygiene.get('dirty_chat_count', 0)} | Repaired={hygiene.get('repaired_chat_count', 0)} | "
                f"SlotShifts={hygiene.get('shifted_slot_count', 0)} | ChipsStripped={hygiene.get('stripped_chip_line_count', 0)} | "
                f"DundersRestored={hygiene.get('restored_dunder_count', 0)} | "
                f"DateShadowsHealed={hygiene.get('healed_date_shadow_count', 0)} | "
                f"GhostsPruned={hygiene.get('ghost_duplicate_count', 0)}{suff_seg}"
            )
            pre_n = audit.get("pre_hygiene_conflict_count", audit.get("conflict_count", 0))
            post_n = audit.get("post_hygiene_conflict_count", audit.get("conflict_count", 0))
            lines.append(f"  [CONFLICT-SIM] PreHygiene={pre_n} -> PostHygiene={post_n}")
            for h_chat in hygiene.get("chats") or ():
                lines.append(
                    f"  - [mirror_hygiene] @chat:{h_chat.get('chat_id')}: shifts={h_chat.get('shifted_slot_count', 0)}, "
                    f"chips={h_chat.get('stripped_chip_line_count', 0)}, dunders={h_chat.get('restored_dunder_count', 0)}, "
                    f"shadows={h_chat.get('healed_date_shadow_count', 0)}, ghosts={h_chat.get('ghost_duplicate_count', 0)}"
                )
        for c in audit.get("conflicts") or ():
            t_lbl = f"T{c['turn_index']}" if c.get("turn_index") is not None else "chat"
            detail = str(c.get("detail") or "").replace("\x60", "'")
            lines.append(f"  - [{c.get('kind')}] @chat:{c.get('chat_id')} ({t_lbl}): {detail}")
        return "\n".join(lines)

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register the zero-CWD sync-audit subcommand on qs_takeout.py."""
        p_aud = sub.add_parser(
            "sync-audit",
            help="Audit and repair cross-source conflicts and mirror hygiene.",
        )
        p_aud.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_aud.add_argument("--repair", action="store_true", help="Reconcile cross-source twins, prompts, and day ledgers.")
        p_aud.add_argument("--fix-hygiene", action="store_true", dest="fix_hygiene", help="Repair shifted virtual-scroll slots, chip lines, and bold dunders.")
        p_aud.add_argument("--dry-run", action="store_true", dest="dry_run", help="Preview hygiene and sync repairs without mutating files.")
        p_aud.add_argument("--progress-every", type=int, default=None, dest="progress_every", metavar="N", help="Emit a table row every N chats (default auto ~20 rows).")
        p_aud.add_argument("-q", "--quiet", action="store_true", help="Suppress intermediate progress tables.")
        p_aud.add_argument("--json", action="store_true", dest="as_json")
        return p_aud

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute qs_takeout.py sync-audit across discovered local accounts."""
        from .IntermediaryStore import IntermediaryStore

        accounts = catalog.ChatCatalog.discoverAccounts(paths, account=getattr(args, "account", None))
        if not accounts:
            stream_rel = paths.lexicalRel(paths.streamRootDir())
            print(
                f"Error: No accounts found under qs/data/account/ or {stream_rel}/.",
                file=sys.stderr,
            )
            return 1
        repair, fix_hyg = bool(getattr(args, "repair", False)), bool(getattr(args, "fix_hygiene", False))
        dry_run, as_json = bool(getattr(args, "dry_run", False)), bool(getattr(args, "as_json", False))
        quiet = bool(getattr(args, "quiet", False))
        raw_every = getattr(args, "progress_every", None)
        every = max(1, int(raw_every)) if raw_every is not None else None
        prog_factory = takeout.ProgressReporter.forStderr if as_json else takeout.ProgressReporter.forStdout
        prog = prog_factory(stage="sync-audit", min_interval_sec=0.0, enabled=(not quiet))
        banner_stream = sys.stderr if as_json else sys.stdout
        modes = [
            *(["hygiene-dry-run" if dry_run else "fix-hygiene"] if fix_hyg else []),
            *(["repair-dry-run" if dry_run else "repair"] if repair else []),
        ]
        mode_lbl = " + ".join(modes) if modes else "read-only audit"
        results: List[Dict[str, Any]] = []
        for acct in accounts:
            istore = IntermediaryStore(paths, acct)
            if not quiet:
                n_chats = ((istore.loadIndex() or {}).get("totals") or {}).get("chat_count", "all")
                print(f"[SYNC-AUDIT] Running {mode_lbl} across {n_chats} chats for {acct}...", file=banner_stream, flush=True)
            results.append(
                cls.auditStore(
                    istore, repair=repair, fix_hygiene=fix_hyg, dry_run=dry_run,
                    progress=prog, progress_every=every,
                )
            )
        if as_json:
            print(json.dumps(results[0] if len(results) == 1 else {"accounts": results}, indent=2, ensure_ascii=False))
        else:
            for item in results:
                print(cls.formatAuditReport(item))
        return 0

    # Legacy snake_case 1-line compatibility aliases.
    hydrate_mirror_turn_files = hydrateMirrorTurns
    find_orphan_turn_dirs = findOrphanTurnDirs
    prune_orphan_turn_dirs = pruneOrphanDirs
    sync_mirror_directory = syncMirrorDir
    inspect_single_chat = inspectSingleChat
    compare_chat_pair = compareChatPair
    reconcile_chat_pair = reconcileChatPair
    find_stale_day_rows = findStaleDayRows
    audit_store = auditStore
    format_audit_report = formatAuditReport
    configure_parser = configureParser
    run_cli = runCli
    _compare_aligned_turn_pairs = _compareAlignedPairs
    _load_mirror_chats = _loadMirrorChats
    _audit_and_repair_collections = _auditCollections
