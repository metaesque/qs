"""Non-destructive Write-If-Missing Markdown and JSON mirror store for chats."""

import datetime
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .ChatSyncAuditor import ChatSyncAuditor
from .DateShadowHealer import DateShadowHealer
from .IntermediaryStore import IntermediaryStore
from .MirrorHygieneRepairer import MirrorHygieneRepairer
from .ProvenanceStore import ProvenanceStore
from mxy import qs  # Paths
from mxy.core import archive, workspace  # CasArchiveStore, AtomicFileWriter, GeminiTokenCounter
from mxy.qs import takeout  # Attachment
from mxy.qs.takeout.gemini import model  # Chat, Prompt, Response, Turn


class ChatMirrorStore:
    """Persists Write-If-Missing UTF-8 Markdown mirrors and syncs Tier-2 store."""

    SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
    SAFE_ACCOUNT_CLEAN_RE = re.compile(r"[^A-Za-z0-9_.@-]+")
    FORBIDDEN_TRACKED_SEGMENTS = frozenset({"lib", "bin", "docs", "tests", "config", "ext"})

    def __init__(self, paths: Optional[Any] = None, account: str = "", cas_store: Optional[Any] = None) -> None:
        """Bind Paths, target account slug, and fallback-safe CasArchiveStore."""
        self.paths: Any = paths if paths is not None else qs.Paths()
        self.account: str = self.resolveAccountSlug(self.paths, account=account)
        self.mirror_root: Path = self.ensureGitignored(self.account)
        self.cas_store: Any = cas_store or archive.CasArchiveStore(
            archive_root=self.paths.cas_archive_root(), link_gateway=self.paths.archive_gateway_path(),
            projects_root=self.paths.projects_root,
        )

    @classmethod
    def resolveAccountSlug(
        cls, paths: Any, account: str = "", account_email: str = "",
        gaia_user_id: str = "", url_user_slot: str = "",
    ) -> str:
        """Resolve a safe account directory slug from account or identity."""
        if account and str(account).strip():
            return cls.SAFE_ACCOUNT_CLEAN_RE.sub("_", str(account).strip()).strip(".") or "default"
        existing: List[str] = list(paths.discover_accounts())
        inter_base = paths.streamDir(qs.Paths.STREAM_GEMINI)
        if inter_base.is_dir():
            for child in sorted(inter_base.iterdir(), key=lambda p: p.name):
                if child.is_dir() and not child.name.startswith((".", "_")) and child.name not in existing:
                    existing.append(child.name)
        email_clean = str(account_email or "").strip().lower()
        if email_clean:
            local_part = email_clean.split("@", 1)[0]
            for cand in existing:
                if cand.lower() in (email_clean, local_part):
                    return cand
            return cls.SAFE_ACCOUNT_CLEAN_RE.sub("_", email_clean).strip(".") or "default"
        if len(existing) == 1:
            return existing[0]
        if gaia_user_id and str(gaia_user_id).strip():
            return "gaia_" + re.sub(r"[^A-Za-z0-9_-]+", "_", str(gaia_user_id).strip())
        if url_user_slot is not None and str(url_user_slot).strip() != "":
            return "u_" + re.sub(r"[^A-Za-z0-9_-]+", "_", str(url_user_slot).strip())
        return "default"

    def ensureGitignored(self, account: Optional[str] = None) -> Path:
        """Ensure qs/data/.gitignore exists outside tracked source trees."""
        eff_account = account or self.account
        data_root = self.paths.data_dir().resolve()
        try:
            rel_to_proj = data_root.relative_to(self.paths.projects_root.resolve())
            if any(part in self.FORBIDDEN_TRACKED_SEGMENTS for part in rel_to_proj.parts):
                raise ValueError(f"Refusing to place chat archive inside tracked path: {data_root}")
        except ValueError as exc:
            if "Refusing to place" in str(exc):
                raise
        data_root.mkdir(parents=True, exist_ok=True)
        gitignore_path = data_root / ".gitignore"
        if not gitignore_path.exists():
            workspace.AtomicFileWriter.write_text_atomic(gitignore_path, "*\n!.gitignore\n")
        target_dir = self.paths.chat_mirrors_dir(eff_account)
        target_dir.mkdir(parents=True, exist_ok=True)
        return target_dir

    @classmethod
    def sanitizeChatUid(cls, raw_chat_id: str) -> str:
        """Validate and normalize chat_id into a lowercase safe stem."""
        cleaned = str(raw_chat_id or "").strip().lower()
        if not cleaned or not cls.SAFE_ID_RE.match(cleaned) or ".." in cleaned:
            raise ValueError(f"Invalid chat_id: {raw_chat_id!r}")
        return cleaned

    def chatMirrorDir(self, chat_id: str) -> Path:
        """Return {mirror_root}/{chat_uid} directory path."""
        return self.mirror_root / self.sanitizeChatUid(chat_id)

    def turnMirrorDir(self, chat_id: str, turn_index: int) -> Path:
        """Return {mirror_root}/{chat_uid}/turns/{NNN} directory path."""
        return self.chatMirrorDir(chat_id) / "turns" / f"{max(1, int(turn_index)) :03d}"

    def abortedAttemptDir(self, chat_id: str, attempt_index: int) -> Path:
        """Return {mirror_root}/{chat_uid}/attempts/{MM}_aborted path."""
        return self.chatMirrorDir(chat_id) / "attempts" / f"{max(1, int(attempt_index)) :02d}_aborted"

    def directMirrorPath(self, chat_id: str) -> Path:
        """Return account-agnostic qs/data/gemini/mirrors/{uid}/chat.json."""
        return self.paths.data_dir() / "gemini" / "mirrors" / self.sanitizeChatUid(chat_id) / "chat.json"

    def syncDirectLink(self, chat_id: str, canonical_chat_json: Optional[Path] = None) -> Path:
        """Maintain lexical relative symlink at directMirrorPath(chat_id)."""
        clean_cid = self.sanitizeChatUid(chat_id)
        target_json = canonical_chat_json or (self.chatMirrorDir(clean_cid) / "chat.json")
        link_path = self.directMirrorPath(clean_cid)
        link_dir = link_path.parent
        link_dir.mkdir(parents=True, exist_ok=True)
        rel_target = Path(os.path.relpath(target_json.resolve(), start=link_dir.resolve())).as_posix()
        if link_path.is_symlink() and os.readlink(link_path) == rel_target:
            return link_path
        tmp_link = link_dir / f".chat.json.tmp.{os.getpid()}"
        try:
            if tmp_link.exists() or tmp_link.is_symlink():
                tmp_link.unlink()
            os.symlink(rel_target, tmp_link)
            os.replace(tmp_link, link_path)
        except OSError:
            if tmp_link.exists() or tmp_link.is_symlink():
                tmp_link.unlink()
            if link_path.is_symlink():
                link_path.unlink()
            workspace.AtomicFileWriter.write_json_atomic(
                link_path,
                {"chat_id": clean_cid, "account": self.account, "canonical_rel_path": rel_target},
            )
        return link_path

    @staticmethod
    def _coerceOptMs(raw_val: Any) -> Optional[int]:
        """Normalize optional epoch-millisecond value to positive int."""
        if raw_val is None or isinstance(raw_val, bool) or str(raw_val).strip() == "":
            return None
        parsed = int(float(raw_val))
        return parsed if parsed > 0 else None

    @classmethod
    def _parseTimestamps(cls, raw: Mapping[str, Any]) -> Dict[str, Any]:
        """Extract or synthesize UTC/ISO/epoch/YMD timestamp fields."""
        now_dt = datetime.datetime.now(datetime.timezone.utc)
        raw_epoch = raw.get("timestamp_epoch")
        raw_utc = str(raw.get("timestamp_utc") or "").strip()
        raw_iso = str(raw.get("timestamp_iso") or "").strip()
        raw_ymd = str(raw.get("date_ymd") or "").strip()
        if raw_epoch is not None and float(raw_epoch) > 0.0:
            epoch = float(raw_epoch)
            dt_utc = datetime.datetime.fromtimestamp(epoch, tz=datetime.timezone.utc)
            utc_str = raw_utc or dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
            return {"epoch": epoch, "utc": utc_str, "iso": raw_iso or utc_str, "ymd": raw_ymd or dt_utc.strftime("%Y-%m-%d")}
        if raw_utc:
            try:
                dt_p = datetime.datetime.fromisoformat(raw_utc.replace("Z", "+00:00"))
                return {"epoch": dt_p.timestamp(), "utc": raw_utc, "iso": raw_iso or raw_utc, "ymd": raw_ymd or dt_p.strftime("%Y-%m-%d")}
            except ValueError:
                pass
        if str(raw.get("capture_source") or "").strip().lower() == model.Turn.CAPTURE_GEMX_HARVEST and not raw_iso:
            return {"epoch": 0.0, "utc": "", "iso": "", "ymd": raw_ymd or now_dt.strftime("%Y-%m-%d")}
        utc_now = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        return {"epoch": now_dt.timestamp(), "utc": raw_utc or utc_now, "iso": raw_iso or utc_now, "ymd": raw_ymd or now_dt.strftime("%Y-%m-%d")}

    @staticmethod
    def _parseAttachments(raw_turn: Mapping[str, Any]) -> List[Any]:
        """Extract normalized Attachment models from a raw turn payload."""
        atts: List[Any] = []
        for item in raw_turn.get("attachments") or raw_turn.get("attached_chips") or ():
            if isinstance(item, Mapping):
                fname = str(item.get("filename") or item.get("name") or item.get("logical_name") or "").strip()
                approx = item.get("approx_bytes") if item.get("approx_bytes") is not None else item.get("size_bytes")
                if fname:
                    sz = int(approx) if approx is not None and int(approx) > 0 else None
                    atts.append(takeout.Attachment(href=fname, display_name=fname, logical_name=fname, size_bytes=sz))
            elif isinstance(item, str) and item.strip():
                s_item = item.strip()
                atts.append(takeout.Attachment(href=s_item, display_name=s_item, logical_name=s_item))
        return atts

    @classmethod
    def _extractStopwatch(cls, raw_turn: Mapping[str, Any]) -> Dict[str, Optional[int]]:
        """Extract 4-phase millisecond stopwatch marks from a turn payload."""
        nested = raw_turn.get("stopwatch") if isinstance(raw_turn.get("stopwatch"), Mapping) else {}
        keys = ("staged_at_ms", "sent_at_ms", "first_chunk_at_ms", "completed_at_ms")
        return {
            k: cls._coerceOptMs(raw_turn.get(k) if raw_turn.get(k) is not None else nested.get(k))
            for k in keys
        }

    @classmethod
    def buildTurnPayload(
        cls, chat_id: str, raw_turn: Mapping[str, Any], default_index: int = 1,
        default_source: str = model.Turn.CAPTURE_GEMX_LIVE, chat_meta: Optional[Mapping[str, Any]] = None,
    ) -> Any:
        """Hydrate a Turn model from a GemX payload or serialized Turn dict."""
        clean_cid = cls.sanitizeChatUid(chat_id)
        sw = cls._extractStopwatch(raw_turn)
        if isinstance(raw_turn.get("prompt"), Mapping) and isinstance(raw_turn.get("response"), Mapping):
            merged_raw = {"model_slug": (chat_meta or {}).get("model_slug"), **sw, **raw_turn, "chat_id": clean_cid}
            if merged_raw.get("turn_index") is None:
                merged_raw["turn_index"] = int(default_index)
            return model.Turn.fromDict(merged_raw)
        meta = chat_meta or {}
        p_raw, r_raw = raw_turn.get("prompt_markdown"), raw_turn.get("response_markdown")
        prompt_md = str(p_raw if p_raw is not None else (raw_turn.get("prompt_text") or raw_turn.get("prompt") or ""))
        resp_md = str(r_raw if r_raw is not None else (raw_turn.get("response_text") or raw_turn.get("response") or ""))
        src = str(raw_turn.get("capture_source") or meta.get("capture_source") or default_source)
        ts_info = cls._parseTimestamps({**raw_turn, "capture_source": src})
        t_idx = int(raw_turn.get("turn_index") or raw_turn.get("turn_number") or default_index)
        raw_think = raw_turn.get("thinking_markdown")
        think_md = str(raw_think) if raw_think is not None and str(raw_think).strip() != "" else None
        tok_src = str(raw_turn["token_count_source"]) if raw_turn.get("token_count_source") else None
        tok = lambda k: int(raw_turn[k]) if tok_src and raw_turn.get(k) is not None else None
        return model.Turn(
            chat_id=clean_cid, timestamp_iso=ts_info["iso"], timestamp_utc=ts_info["utc"],
            timestamp_epoch=ts_info["epoch"], date_ymd=ts_info["ymd"],
            prompt=model.Prompt(markdown=prompt_md, attachments=cls._parseAttachments(raw_turn), prompt_gear=raw_turn.get("prompt_gear")),
            response=model.Response(markdown=resp_md), turn_id=str(raw_turn.get("turn_id") or ""),
            turn_index=t_idx, details_url=str(raw_turn.get("url") or meta.get("url") or f"https://gemini.google.com/app/{clean_cid}"),
            thinking_markdown=think_md, thought_duration_sec=raw_turn.get("thought_duration_sec"),
            step_headings=raw_turn.get("step_headings"), capture_source=src,
            sprint_id=raw_turn.get("sprint_id") or meta.get("sprint_id"),
            account_email=raw_turn.get("account_email") or meta.get("account_email"),
            gaia_user_id=raw_turn.get("gaia_user_id") or meta.get("gaia_user_id"),
            url_user_slot=raw_turn.get("url_user_slot") or meta.get("url_user_slot"),
            prompt_tokens=tok("prompt_tokens"), thinking_tokens=tok("thinking_tokens"),
            response_tokens=tok("response_tokens"), total_tokens=tok("total_tokens"),
            token_count_source=tok_src,
            model_slug=raw_turn.get("model_slug") or raw_turn.get("model") or meta.get("model_slug") or meta.get("model"),
            **sw,
        )

    @staticmethod
    def _hasBackfillable(inc_turn: Any, existing: Optional[Any] = None) -> bool:
        """Return True when inc_turn carries unclipped prompts or upgrades."""
        to_src = model.Turn.CAPTURE_TAKEOUT
        can_unclip = (
            existing is not None and existing.prompt.markdown != inc_turn.prompt.markdown
            and model.Turn.prompts_match_with_clipping(existing.prompt.markdown, inc_turn.prompt.markdown).get("clipped_side") == "a"
        )
        can_upgrade = (existing is None or existing.capture_source == to_src) and inc_turn.capture_source != to_src and inc_turn.response.char_count > 0
        can_fix_ep = inc_turn.timestamp_epoch > 0.0 and (existing is None or existing.timestamp_epoch <= 0.0)
        can_fill = existing is not None and existing.response.char_count == 0 and inc_turn.response.char_count > 0
        has_sw = any(
            getattr(inc_turn, k) is not None and (existing is None or getattr(existing, k) is None)
            for k in ("staged_at_ms", "sent_at_ms", "first_chunk_at_ms", "completed_at_ms")
        )
        has_meta = bool(
            inc_turn.snapshot_ids or inc_turn.cell_sha256 or inc_turn.thinking_markdown or inc_turn.thought_duration_sec is not None
            or inc_turn.step_headings or inc_turn.sprint_id or inc_turn.account_email or inc_turn.gaia_user_id or inc_turn.url_user_slot
            or inc_turn.prompt.attachments or inc_turn.response.media_attachments
            or inc_turn.token_count_source != "bytes_estimate" or inc_turn.model_slug != qs.ProviderSpec.MODEL_UNVERIFIED
        )
        return bool(can_unclip or can_upgrade or can_fix_ep or can_fill or has_sw or has_meta)

    def _writeTurnDir(
        self, chat_id: str, idx: int, inc_turn: Any, conflicts_out: Optional[List[Dict[str, Any]]] = None,
    ) -> Tuple[Any, str]:
        """Enforce Write-If-Missing on turns/{NNN} while backfilling upgrades."""
        writer, t_dir = workspace.AtomicFileWriter, self.turnMirrorDir(chat_id, idx)
        turn_json, prompt_md = t_dir / "turn.json", t_dir / "prompt.md"
        thinking_md, response_md = t_dir / "thinking.md", t_dir / "response.md"
        to_src = model.Turn.CAPTURE_TAKEOUT
        if turn_json.is_file():
            raw_ex = json.loads(turn_json.read_text(encoding="utf-8"))
            existing = model.Turn.fromDict(raw_ex)
            if conflicts_out is not None and (existing.capture_source == to_src) != (inc_turn.capture_source == to_src):
                conflict = model.Turn.detect_content_divergence(existing, inc_turn)
                if conflict is not None:
                    conflicts_out.append(conflict)
            missing_tok = "token_count_source" not in raw_ex
            if not missing_tok and not self._hasBackfillable(inc_turn, existing):
                return existing, "skipped"
            up_prompt = existing.upgrade_clipped_prompt_from(inc_turn)
            up_resp = existing.upgrade_takeout_response_from(inc_turn)
            backfilled = existing.backfill_optional_from(inc_turn)
            mutated = up_prompt or up_resp or backfilled or missing_tok
            wrote_md = False
            if up_prompt or not prompt_md.exists():
                writer.write_text_atomic(prompt_md, existing.prompt.markdown.rstrip("\n") + "\n")
                wrote_md = True
            if up_resp or not response_md.exists():
                writer.write_text_atomic(response_md, existing.response.markdown.rstrip("\n") + "\n")
                wrote_md = True
            if existing.thinking_markdown and not thinking_md.exists():
                writer.write_text_atomic(thinking_md, existing.thinking_markdown.rstrip("\n") + "\n")
                wrote_md = True
            if mutated:
                writer.write_json_atomic(turn_json, existing.toDict())
            return existing, ("backfilled" if (mutated or wrote_md) else "skipped")
        t_dir.mkdir(parents=True, exist_ok=True)
        inc_turn.turn_index = idx
        if not prompt_md.exists():
            writer.write_text_atomic(prompt_md, inc_turn.prompt.markdown.rstrip("\n") + "\n")
        if not response_md.exists():
            writer.write_text_atomic(response_md, inc_turn.response.markdown.rstrip("\n") + "\n")
        if inc_turn.thinking_markdown and not thinking_md.exists():
            writer.write_text_atomic(thinking_md, inc_turn.thinking_markdown.rstrip("\n") + "\n")
        writer.write_json_atomic(turn_json, inc_turn.toDict())
        return inc_turn, "written"

    def _loadExistingChat(self, clean_cid: str, chat_json: Path, sync_intermediary: bool) -> Optional[Any]:
        """Load existing Chat from mirror chat.json or hydrate intermediary."""
        if chat_json.is_file():
            raw_doc = json.loads(chat_json.read_text(encoding="utf-8"))
            slot_map = MirrorHygieneRepairer.captureSlotMap(raw_doc.get("turns") or ())
            loaded = model.Chat.fromDict(raw_doc)
            MirrorHygieneRepairer.dedupKeepSlots(loaded, slot_map=slot_map)
            ProvenanceStore(self.paths, self.account).recordChat(loaded, only_missing_sources=True)
            return loaded
        if not sync_intermediary:
            return None
        inter_ex = IntermediaryStore(self.paths, self.account).loadChat(clean_cid)
        if inter_ex is not None:
            MirrorHygieneRepairer.dedupKeepSlots(inter_ex)
            ProvenanceStore(self.paths, self.account).recordChat(inter_ex, only_missing_sources=True)
            for ex_i, ex_t in enumerate(inter_ex.turns, start=1):
                self._writeTurnDir(clean_cid, ex_t.turn_index or ex_i, ex_t)
        return inter_ex

    def _mergePayloadTurns(
        self, clean_cid: str, payload: Mapping[str, Any], existing_chat: Optional[Any], default_src: str
    ) -> Tuple[List[Any], List[Any], Dict[str, int], List[Dict[str, Any]]]:
        """Merge incoming payload turns over existing mirror turns."""
        counts = {"written": 0, "backfilled": 0, "skipped": 0, "collapsed": 0}
        conflicts, raw_incoming = [], []
        rehyd = lambda t: model.Turn.fromDict(t.toDict()) if (t.prompt_tokens is None or t.total_tokens is None) else t
        inc_turns = [
            self.buildTurnPayload(clean_cid, rt, default_index=i, default_source=default_src, chat_meta=payload)
            for i, rt in enumerate(payload.get("turns") or (), start=1) if isinstance(rt, Mapping)
        ]
        ex_turns = list(existing_chat.turns) if existing_chat is not None else []
        n_ex, n_inc = len(ex_turns), len(inc_turns)
        shift = next(
            (s for s in range(1, n_inc - n_ex + 1) if all(DateShadowHealer._turnsMatch(ex_turns[i], inc_turns[s + i]) for i in range(n_ex))),
            0,
        ) if (n_ex >= 2 and n_inc > n_ex) else 0
        if shift > 0:
            for pos, t_obj in enumerate(inc_turns, start=1):
                raw_incoming.append(model.Turn.fromDict({**t_obj.toDict(), "turn_index": pos}))
            for i, ex_t in enumerate(ex_turns):
                DateShadowHealer._mergeTurnFields(inc_turns[shift + i], ex_t)
                inc_turns[shift + i] = rehyd(inc_turns[shift + i])
            for pos, t_obj in enumerate(inc_turns, start=1):
                t_obj.turn_index = pos
            counts["written"], counts["backfilled"], counts["collapsed"] = n_inc - n_ex, n_ex, n_ex
            return inc_turns, raw_incoming, counts, conflicts
        final_turns: Dict[int, Any] = {(ex_t.turn_index or pos): ex_t for pos, ex_t in enumerate(ex_turns, start=1)}
        for seq_i, inc_t in enumerate(inc_turns, start=1):
            eff_idx = inc_t.turn_index or seq_i
            matched = DateShadowHealer.findContentMatch(list(final_turns.values()), inc_t) or next(
                (v for v in final_turns.values() if DateShadowHealer._turnsMatch(v, inc_t)), None
            )
            if matched is not None:
                eff_idx = int(next((k for k, v in final_turns.items() if v is matched), matched.turn_index or eff_idx))
                inc_t.turn_index = eff_idx
            raw_incoming.append(model.Turn.fromDict({**inc_t.toDict(), "turn_index": eff_idx}))
            if matched is not None and not (self.turnMirrorDir(clean_cid, eff_idx) / "turn.json").is_file():
                DateShadowHealer._mergeTurnFields(matched, inc_t)
                inc_t = rehyd(matched)
            final_turns[eff_idx], status = self._writeTurnDir(clean_cid, eff_idx, inc_t, conflicts_out=conflicts)
            counts[status] += 1
        return [final_turns[k] for k in sorted(final_turns)], raw_incoming, counts, conflicts

    def _syncIntermediaryTitle(
        self, clean_cid: str, title: str, reason: str, updated_at: str
    ) -> Tuple[bool, bool, str, List[str]]:
        """Apply title onto Tier-2 chat JSON and patch index.json in place."""
        istore = IntermediaryStore(self.paths, self.account)
        i_path = istore.chatPath(clean_cid)
        i_chat = istore.loadChat(clean_cid) if i_path.is_file() else None
        if i_chat is None:
            return False, False, "", []
        prev_title = i_chat.title()
        if not i_chat.applyTitle(title, reason=reason, updated_at=updated_at, source="ChatMirrorStore"):
            return True, False, prev_title, []
        workspace.AtomicFileWriter.write_json_atomic(i_path, i_chat.toDict())
        written = [self.paths.format_lexical_rel(i_path)]
        idx_path = istore.indexPath()
        idx_doc = istore.loadIndex() if idx_path.is_file() else None
        if isinstance(idx_doc, dict) and isinstance(idx_doc.get("chats"), list):
            hits = [e for e in idx_doc["chats"] if isinstance(e, dict) and str(e.get("chat_id") or "").lower() == clean_cid]
            for entry in hits:
                entry["title"] = title
            if hits:
                idx_doc["updated_at_utc"] = updated_at
                workspace.AtomicFileWriter.write_json_atomic(idx_path, idx_doc)
                written.append(self.paths.format_lexical_rel(idx_path))
        return True, True, prev_title, written

    def _updateChatTitle(
        self, chat_id: str, new_title: str, reason: str = "canonical_sprint_title", sync_intermediary: bool = True,
    ) -> Dict[str, Any]:
        """Sync title in place across mirror chat.json and Tier-2 without touching turns."""
        clean_cid, clean_title = self.sanitizeChatUid(chat_id), str(new_title or "").strip()
        if not clean_title:
            return {
                "ok": False, "updated": False, "chat_id": clean_cid, "account": self.account,
                "title": "", "previous_title": "", "written_paths": [], "error": "empty_title",
            }
        stamp, chat_json = IntermediaryStore.utcNowIso(), self.chatMirrorDir(clean_cid) / "chat.json"
        m_found, m_upd, prev_title, written = chat_json.is_file(), False, "", []
        if m_found:
            m_chat = model.Chat.fromDict(json.loads(chat_json.read_text(encoding="utf-8")))
            prev_title = m_chat.title()
            if m_chat.applyTitle(clean_title, reason=reason, updated_at=stamp, source="ChatMirrorStore"):
                workspace.AtomicFileWriter.write_json_atomic(chat_json, m_chat.toDict())
                written.append(self.paths.format_lexical_rel(chat_json))
                m_upd = True
        i_found, i_upd, i_prev, i_written = self._syncIntermediaryTitle(clean_cid, clean_title, reason, stamp) if sync_intermediary else (False, False, "", [])
        written.extend(i_written)
        if m_upd or i_upd:
            MirrorHygieneRepairer.clearTurnCache()
        return {
            "ok": bool(m_found or i_found), "updated": bool(m_upd or i_upd),
            "mirror_updated": m_upd, "intermediary_updated": i_upd,
            "chat_id": clean_cid, "account": self.account, "title": clean_title,
            "previous_title": prev_title or i_prev, "written_paths": written,
        }

    def archiveChat(self, payload: Mapping[str, Any], sync_intermediary: bool = True) -> Dict[str, Any]:
        """Persist a multi-turn chat with Write-If-Missing and symlink sync."""
        clean_cid = self.sanitizeChatUid(str(payload.get("chat_id") or ""))
        eff_account = self.resolveAccountSlug(
            self.paths, account=str(payload.get("account") or self.account), account_email=str(payload.get("account_email") or ""),
            gaia_user_id=str(payload.get("gaia_user_id") or ""), url_user_slot=str(payload.get("url_user_slot") or ""),
        )
        if eff_account != self.account:
            self.account, self.mirror_root = eff_account, self.ensureGitignored(eff_account)
        c_dir = self.chatMirrorDir(clean_cid)
        c_dir.mkdir(parents=True, exist_ok=True)
        chat_json, default_src = c_dir / "chat.json", str(payload.get("capture_source") or model.Turn.CAPTURE_GEMX_HARVEST)
        existing_chat = self._loadExistingChat(clean_cid, chat_json, sync_intermediary)
        turns, raw_inc, counts, conflicts = self._mergePayloadTurns(clean_cid, payload, existing_chat, default_src)
        slot_map = MirrorHygieneRepairer.captureSlotMap(turns)
        forced_title = str(payload.get("canonical_title") or (payload.get("title") if payload.get("force_title") else "") or "").strip()
        prev_title = existing_chat.title() if existing_chat is not None else ""
        inc_chat = model.Chat(
            chat_id=clean_cid, account=self.account, url=str(payload.get("url") or f"https://gemini.google.com/app/{clean_cid}"),
            turns=turns, title=(prev_title if forced_title else (str(payload.get("title") or "").strip() or prev_title)),
            snapshot_ids=payload.get("snapshot_ids"), capture_source=default_src, sprint_id=payload.get("sprint_id"),
            parent_chat_id=payload.get("parent_chat_id"), account_email=payload.get("account_email"),
            gaia_user_id=payload.get("gaia_user_id"), url_user_slot=payload.get("url_user_slot"),
            title_history=existing_chat.title_history if existing_chat is not None else None,
        )
        if raw_inc:
            snap_id = str((payload.get("snapshot_ids") or ("",))[0] or "")
            ProvenanceStore(self.paths, self.account).recordTurns(clean_cid, raw_inc, snapshot_id=snap_id, provider=inc_chat.provider)
        dedup_res = MirrorHygieneRepairer.dedupKeepSlots(inc_chat, slot_map=slot_map)
        collapsed, suff_dups = DateShadowHealer.collapseTurns(inc_chat.turns)
        rehyd = lambda seq: [model.Turn.fromDict(t.toDict()) if (t.prompt_tokens is None or t.total_tokens is None) else t for t in seq]
        if suff_dups:
            inc_chat.turns = rehyd(collapsed)
            DateShadowHealer.archiveGhostSlots(c_dir, suff_dups, dry_run=False, valid_turn_count=len(inc_chat.turns))
        if existing_chat is not None:
            existing_chat.backfillMeta(inc_chat)
            inc_chat.backfillMeta(existing_chat)
        title_reason, title_stamp = str(payload.get("title_reason") or "canonical_sprint_title"), IntermediaryStore.utcNowIso()
        title_mutated = bool(forced_title and inc_chat.applyTitle(forced_title, reason=title_reason, updated_at=title_stamp, source="ChatMirrorStore"))
        did_collapse = bool(suff_dups or counts.get("collapsed", 0) > 0)
        if dedup_res["removed"] > 0 or did_collapse:
            ChatSyncAuditor.syncMirrorDir(c_dir, inc_chat)
        else:
            ChatSyncAuditor.pruneOrphanDirs(c_dir, max([len(inc_chat.turns), *(int(t.turn_index or 0) for t in inc_chat.turns)]))
        chat_dict, direct_link = inc_chat.toDict(), self.syncDirectLink(clean_cid, chat_json)
        stats, mutated = chat_dict["summary_stats"], workspace.AtomicFileWriter.write_json_atomic(chat_json, chat_dict)
        MirrorHygieneRepairer.clearTurnCache()
        if sync_intermediary and (mutated or title_mutated or did_collapse or counts["written"] > 0 or counts["backfilled"] > 0):
            istore = IntermediaryStore(self.paths, self.account)
            if did_collapse:
                merged_i = DateShadowHealer.syncInterChat(self.account, inc_chat, istore.loadChat(clean_cid))
                merged_i.turns = rehyd(merged_i.turns)
                workspace.AtomicFileWriter.write_json_atomic(istore.chatPath(clean_cid), merged_i.toDict())
                istore.rebuildIndex()
            else:
                istore.upsertChats(chats=[inc_chat], record_provenance=False)
            if forced_title:
                self._syncIntermediaryTitle(clean_cid, forced_title, title_reason, title_stamp)
        return {
            "ok": True, "chat_id": clean_cid, "account": self.account, "title": inc_chat.title(), "turn_count": len(inc_chat.turns),
            "turns_written": counts["written"], "turns_backfilled": counts["backfilled"], "turns_skipped": counts["skipped"],
            "suffix_collapsed": len(suff_dups) + int(counts.get("collapsed", 0)), "conflicts": conflicts,
            "prompt_tokens": stats["prompt_tokens"], "thinking_tokens": stats["thinking_tokens"], "response_tokens": stats["response_tokens"],
            "total_tokens": stats["total_tokens"], "token_count_source": stats["token_count_source"],
            "mirror_dir": self.paths.format_lexical_rel(c_dir), "direct_chat_json": self.paths.format_lexical_rel(direct_link), "shorthand": f"@chat:{clean_cid}",
        }

    def recordAbortedTurn(self, chat_id: str, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """Snapshot an aborted streaming turn into attempts/{MM}_aborted/."""
        writer = workspace.AtomicFileWriter
        clean_cid = self.sanitizeChatUid(chat_id)
        attempts_root = self.chatMirrorDir(clean_cid) / "attempts"
        attempts_root.mkdir(parents=True, exist_ok=True)
        prompt_md = str(payload.get("prompt_markdown") or payload.get("prompt") or "")
        resp_md = str(payload.get("response_markdown") or payload.get("partial_response") or payload.get("response") or "")
        raw_think = payload.get("thinking_markdown")
        think_md = str(raw_think) if raw_think is not None and str(raw_think).strip() != "" else None
        sig = hashlib.sha256(f"{payload.get('turn_index')}|{prompt_md}|{think_md or ''}|{resp_md}".encode("utf-8")).hexdigest()[:16]
        existing_dirs = sorted(p for p in attempts_root.iterdir() if p.is_dir() and p.name.endswith("_aborted"))
        if existing_dirs and (existing_dirs[-1] / "attempt.json").is_file():
            prev_meta = json.loads((existing_dirs[-1] / "attempt.json").read_text(encoding="utf-8"))
            if prev_meta.get("dedup_sig") == sig:
                return {
                    "ok": True, "chat_id": clean_cid, "aborted": True, "deduplicated": True,
                    "attempt_index": int(prev_meta.get("attempt_index") or len(existing_dirs)),
                    "attempt_dir": self.paths.format_lexical_rel(existing_dirs[-1]),
                }
        tok_parts = workspace.GeminiTokenCounter.get_default().count_turn_parts(prompt_md, think_md, resp_md)
        next_idx = len(existing_dirs) + 1
        a_dir = self.abortedAttemptDir(clean_cid, next_idx)
        a_dir.mkdir(parents=True, exist_ok=True)
        writer.write_text_atomic(a_dir / "prompt.md", prompt_md.rstrip("\n") + "\n")
        writer.write_text_atomic(a_dir / "response.md", resp_md.rstrip("\n") + "\n")
        if think_md:
            writer.write_text_atomic(a_dir / "thinking.md", think_md.rstrip("\n") + "\n")
        writer.write_json_atomic(
            a_dir / "attempt.json",
            {
                "chat_id": clean_cid, "attempt_index": next_idx, "turn_index": payload.get("turn_index") or payload.get("turn_number"),
                "reason": str(payload.get("error_text") or payload.get("reason") or "stream_aborted"),
                "captured_at": IntermediaryStore.utcNowIso(), "capture_source": str(payload.get("capture_source") or model.Turn.CAPTURE_GEMX_LIVE),
                "thinking_markdown": think_md, "dedup_sig": sig, **tok_parts,
            },
        )
        return {
            "ok": True, "chat_id": clean_cid, "aborted": True, "deduplicated": False,
            "attempt_index": next_idx, "attempt_dir": self.paths.format_lexical_rel(a_dir), **tok_parts,
        }

    def archiveTurn(self, payload: Mapping[str, Any], sync_intermediary: bool = True) -> Dict[str, Any]:
        """Archive one settled live turn or snapshot an aborted attempt."""
        clean_cid = self.sanitizeChatUid(str(payload.get("chat_id") or ""))
        if bool(payload.get("aborted")) or str(payload.get("status") or "").lower() == "aborted":
            return self.recordAbortedTurn(clean_cid, payload)
        turn_entry = payload.get("turn") if isinstance(payload.get("turn"), Mapping) else payload
        return self.archiveChat(
            {
                "chat_id": clean_cid, "account": payload.get("account") or self.account,
                "title": payload.get("title") or "", "url": payload.get("url") or "",
                "capture_source": payload.get("capture_source") or model.Turn.CAPTURE_GEMX_LIVE,
                "sprint_id": payload.get("sprint_id"), "parent_chat_id": payload.get("parent_chat_id"),
                "account_email": payload.get("account_email"), "gaia_user_id": payload.get("gaia_user_id"),
                "url_user_slot": payload.get("url_user_slot"), "turns": [turn_entry],
            },
            sync_intermediary=sync_intermediary,
        )

    def loadMirroredChat(self, chat_id: str) -> Optional[Any]:
        """Load Chat from account mirror, direct link, or IntermediaryStore."""
        clean_cid = self.sanitizeChatUid(chat_id)
        chat_json = self.chatMirrorDir(clean_cid) / "chat.json"
        if chat_json.is_file():
            return model.Chat.fromDict(json.loads(chat_json.read_text(encoding="utf-8")))
        direct_json = self.directMirrorPath(clean_cid)
        if direct_json.is_file():
            raw = json.loads(direct_json.read_text(encoding="utf-8"))
            if isinstance(raw, Mapping) and "turns" in raw:
                return model.Chat.fromDict(raw)
            rel_ptr = str((raw or {}).get("canonical_rel_path") or "").strip() if isinstance(raw, Mapping) else ""
            if rel_ptr:
                ptr_target = (direct_json.parent / rel_ptr).resolve()
                if ptr_target.is_file():
                    return model.Chat.fromDict(json.loads(ptr_target.read_text(encoding="utf-8")))
        return IntermediaryStore(self.paths, self.account).loadChat(clean_cid)

    def archivedTurnNums(self, chat_id: str) -> List[int]:
        """Return sorted 1-based archived turn numbers in O(1)."""
        return MirrorHygieneRepairer.archivedTurnNums(self.paths, chat_id, account=self.account)

    def hudTurnStatus(self, chat_id: str, expected_total: Optional[int] = None) -> Dict[str, Any]:
        """Return O(1) HUD T{k}/{N} archived-turn status metadata."""
        return MirrorHygieneRepairer.hudTurnStatus(
            self.paths, chat_id, expected_total=expected_total, account=self.account
        )

    @staticmethod
    def _buildMirrorEntry(inter_store: Any, chat: Any) -> Dict[str, Any]:
        """Project a mirrored Chat into an index summary dictionary."""
        stats, (first_ymd, last_ymd) = chat.summaryStats(), chat.dateSpanYmd()
        c_path = inter_store.chatPath(chat.chat_id)
        try:
            rel_str = c_path.relative_to(inter_store.store_root).as_posix()
        except ValueError:
            rel_str = str(c_path)
        return {
            "chat_id": chat.chat_id, "rel_path": rel_str, "title": chat.title(), "url": chat.url,
            "capture_source": chat.capture_source, "capture_sources": stats.get("capture_sources", [chat.capture_source]),
            "sprint_id": chat.sprint_id, "parent_chat_id": chat.parent_chat_id, "account_email": chat.account_email,
            "gaia_user_id": chat.gaia_user_id, "url_user_slot": chat.url_user_slot, "turn_count": stats["turn_count"],
            "first_turn_at": chat.firstTurnAt(), "last_turn_at": chat.lastTurnAt(), "first_date_ymd": first_ymd,
            "last_date_ymd": last_ymd, "prompt_chars": stats["prompt_chars"], "thinking_chars": stats.get("thinking_chars", 0),
            "thinking_turn_count": stats.get("thinking_turn_count", 0), "response_chars": stats["response_chars"],
            "attachment_count": stats["attachment_count"], "unique_attachment_names": stats["unique_attachment_names"],
            "emitted_files": stats["emitted_files"], "capture_channels": stats["capture_channels"],
            "max_context_tokens_est": stats["max_context_tokens_est"], "tombstoned": stats["tombstoned"],
            "compacted": stats["compacted"], "snapshot_ids": list(chat.snapshot_ids),
        }

    def listArchivedChats(self) -> List[Dict[str, Any]]:
        """List metadata summaries across mirrored and intermediary chats."""
        by_id: Dict[str, Dict[str, Any]] = {}
        inter_store = IntermediaryStore(self.paths, self.account)
        idx_payload = inter_store.loadIndex()
        if idx_payload and isinstance(idx_payload.get("chats"), list):
            for entry in idx_payload["chats"]:
                if isinstance(entry, dict) and entry.get("chat_id"):
                    cid = str(entry["chat_id"])
                    by_id[cid] = {**entry, "account": self.account, "chat_json_path": inter_store.chatPath(cid)}
        if self.mirror_root.is_dir():
            for child in sorted(self.mirror_root.iterdir(), key=lambda p: p.name):
                c_json = child / "chat.json"
                if child.is_dir() and c_json.is_file():
                    chat = model.Chat.fromDict(json.loads(c_json.read_text(encoding="utf-8")))
                    entry = self._buildMirrorEntry(inter_store, chat)
                    by_id[chat.chat_id] = {**entry, "account": self.account, "chat_json_path": c_json}
        return sorted(
            by_id.values(),
            key=lambda e: (str(e.get("last_turn_at") or ""), str(e.get("chat_id") or "")),
            reverse=True,
        )

    # Legacy snake_case 1-line compatibility aliases.
    resolve_account_slug = resolveAccountSlug
    ensure_gitignored_storage = ensureGitignored
    ensure_gitignored = ensureGitignored
    sanitize_chat_uid = sanitizeChatUid
    chat_mirror_dir = chatMirrorDir
    turn_mirror_dir = turnMirrorDir
    aborted_attempt_dir = abortedAttemptDir
    direct_chat_mirror_path = directMirrorPath
    direct_mirror_path = directMirrorPath
    sync_direct_mirror_link = syncDirectLink
    sync_direct_link = syncDirectLink
    build_turn_from_payload = buildTurnPayload
    build_turn_payload = buildTurnPayload
    archive_chat = archiveChat
    record_aborted_turn = recordAbortedTurn
    archive_turn = archiveTurn
    load_mirrored_chat = loadMirroredChat
    list_archived_chats = listArchivedChats
    archived_turn_nums = archivedTurnNums
    hud_turn_status = hudTurnStatus
    updateChatTitle = _updateChatTitle
    update_chat_title = _updateChatTitle
    _parse_timestamp_fields = _parseTimestamps
    _parse_payload_attachments = _parseAttachments
    _extract_stopwatch_fields = _extractStopwatch
    _has_backfillable_fields = _hasBackfillable
    _write_or_backfill_turn_dir = _writeTurnDir
    _load_or_hydrate_existing_chat = _loadExistingChat
