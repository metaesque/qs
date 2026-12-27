"""Tier-2 intermediary store with cross-snapshot union merging for Gemini."""

import datetime
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Set, Tuple

from .ChatSyncAuditor import ChatSyncAuditor
from .ProvenanceStore import ProvenanceStore
from mxy import qs  # Paths
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import proto  # DayLedgerAdapter
from mxy.qs.takeout.gemini import model  # Chat


class IntermediaryStore:
    """Manages sharded chats/, per-day days/ JSONL ledgers, events/, and index."""

    STREAM_NAME = qs.Paths.STREAM_GEMINI
    SCHEMA_VERSION = 1
    VALID_YMD_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

    def __init__(self, paths: Any, account: str) -> None:
        """Bind Paths and target Google account identifier."""
        self.paths: Any = paths
        self.account: str = str(account or "").strip()
        if not self.account:
            raise ValueError(
                f"{self.__class__.__name__} requires a non-empty account."
            )
        self.store_root: Path = self.paths.streamDir(
            self.STREAM_NAME, self.account
        )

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

    @staticmethod
    def _utcNowIso() -> str:
        """Return current UTC timestamp formatted as YYYY-MM-DDTHH:MM:SSZ."""
        return datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    @staticmethod
    def _chatShard(chat_id: str) -> str:
        """Return 2-character lowercase shard directory prefix for chat_id."""
        cleaned = re.sub(r"[^a-z0-9_-]", "_", str(chat_id or "").strip().lower())
        if len(cleaned) >= 2:
            return cleaned[ : 2]
        return (cleaned + "__")[ : 2]

    @classmethod
    def isValidYmd(cls, date_ymd: str) -> bool:
        """Return True if date_ymd is a non-zero YYYY-MM-DD date string."""
        cleaned = str(date_ymd or "").strip()
        return bool(cls.VALID_YMD_RE.match(cleaned)) and cleaned != "0000-00-00"

    def chatsDir(self) -> Path:
        """Return chats root directory inside store_root."""
        return self.store_root / "chats"

    def daysDir(self) -> Path:
        """Return days root directory inside store_root."""
        return self.store_root / "days"

    def _dayAdapter(self) -> Any:
        """Return a dual-read DayLedgerAdapter bound to daysDir()."""
        return proto.DayLedgerAdapter(
            self.daysDir(), stream=self.STREAM_NAME, account=self.account
        )

    def _eventsDir(self) -> Path:
        """Return events root directory inside store_root."""
        return self.store_root / "events"

    def _chatPath(self, chat_id: str) -> Path:
        """Return path-stable chats/{shard}/{chat_id}.json file path."""
        clean_id = str(chat_id or "").strip().lower()
        if (
            not clean_id
            or "/" in clean_id
            or "\\" in clean_id
            or ".." in clean_id
        ):
            raise ValueError(f"Invalid chat_id: {chat_id!r}")
        return self.chatsDir() / self._chatShard(clean_id) / f"{clean_id}.json"

    def _dayPath(self, date_ymd: str) -> Path:
        """Return days/{YYYY}/{YYYY-MM-DD}.jsonl file path."""
        if not self.isValidYmd(date_ymd):
            raise ValueError(f"Invalid YYYY-MM-DD date string: {date_ymd!r}")
        year = date_ymd[ : 4]
        return self.daysDir() / year / f"{date_ymd}.jsonl"

    def _eventsPath(self) -> Path:
        """Return events/canvas_and_feedback.jsonl file path."""
        return self._eventsDir() / "canvas_and_feedback.jsonl"

    def indexPath(self) -> Path:
        """Return index.json catalog path inside store_root."""
        return self.store_root / "index.json"

    def clearStore(self) -> None:
        """Delete Tier-2 chats/, days/, events/, and index.json."""
        for sub in (self.chatsDir(), self.daysDir(), self._eventsDir()):
            self._removeTree(sub)
        idx = self.indexPath()
        if idx.exists():
            idx.unlink()

    def loadChat(self, chat_id: str) -> Optional[Any]:
        """Load a single Chat from disk if present, else return None."""
        c_path = self._chatPath(chat_id)
        if not c_path.is_file():
            return None
        raw = json.loads(c_path.read_text(encoding="utf-8"))
        return model.Chat.fromDict(raw)

    def iterChats(self) -> Iterator[Any]:
        """Yield all persisted Chat objects sorted by first turn and chat_id."""
        c_root = self.chatsDir()
        if not c_root.is_dir():
            return
        loaded: List[Any] = []
        for json_file in sorted(c_root.rglob("*.json")):
            if json_file.name.startswith(".") or json_file.name.endswith(".tmp"):
                continue
            raw = json.loads(json_file.read_text(encoding="utf-8"))
            loaded.append(model.Chat.fromDict(raw))
        loaded.sort(
            key=lambda c: (
                c.turns[0].timestamp_epoch if c.turns else 0.0,
                c.chat_id,
            )
        )
        yield from loaded

    def loadEvents(self) -> List[Dict[str, Any]]:
        """Load non-Prompted Gemini activity events from events JSONL."""
        ev_file = self._eventsPath()
        if not ev_file.is_file():
            return []
        events: List[Dict[str, Any]] = []
        for raw_line in ev_file.read_text(encoding="utf-8").splitlines():
            stripped = raw_line.strip()
            if stripped:
                events.append(json.loads(stripped))
        return events

    def loadDayRecords(self, date_ymd: str) -> List[Dict[str, Any]]:
        """Load chronological turn and event records for a YYYY-MM-DD day."""
        return self._dayAdapter().loadDay(date_ymd, as_day_record=True)

    def loadIndex(self) -> Optional[Dict[str, Any]]:
        """Load index.json summary manifest if present, else return None."""
        idx_file = self.indexPath()
        if not idx_file.is_file():
            return None
        parsed = json.loads(idx_file.read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, dict) else None

    def _buildChatEntry(self, chat: Any) -> Dict[str, Any]:
        """Project a Chat into a compact catalog entry for index.json."""
        stats = chat.summaryStats()
        first_ymd, last_ymd = chat.dateSpanYmd()
        c_path = self._chatPath(chat.chat_id)
        try:
            rel_str = c_path.relative_to(self.store_root).as_posix()
        except ValueError:
            rel_str = str(c_path)
        return {
            "chat_id": chat.chat_id,
            "rel_path": rel_str,
            "title": chat.title(),
            "url": chat.url,
            "capture_source": chat.capture_source,
            "capture_sources": stats.get(
                "capture_sources", [chat.capture_source]
            ),
            "sprint_id": chat.sprint_id,
            "parent_chat_id": chat.parent_chat_id,
            "account_email": chat.account_email,
            "gaia_user_id": chat.gaia_user_id,
            "url_user_slot": chat.url_user_slot,
            "turn_count": stats["turn_count"],
            "first_turn_at": chat.firstTurnAt(),
            "last_turn_at": chat.lastTurnAt(),
            "first_date_ymd": first_ymd,
            "last_date_ymd": last_ymd,
            "prompt_chars": stats["prompt_chars"],
            "thinking_chars": stats.get("thinking_chars", 0),
            "thinking_turn_count": stats.get("thinking_turn_count", 0),
            "response_chars": stats["response_chars"],
            "attachment_count": stats["attachment_count"],
            "unique_attachment_names": stats["unique_attachment_names"],
            "emitted_files": stats["emitted_files"],
            "capture_channels": stats["capture_channels"],
            "max_context_tokens_est": stats["max_context_tokens_est"],
            "tombstoned": stats["tombstoned"],
            "compacted": stats["compacted"],
            "snapshot_ids": list(chat.snapshot_ids),
        }

    @staticmethod
    def _turnToDayRecord(
        chat: Any, turn_dict: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Format a Turn dictionary as a self-contained daily ledger record."""
        rec: Dict[str, Any] = {
            "record_kind": "gemini_turn",
            "record_id": str(turn_dict.get("turn_id") or ""),
            "chat_title": chat.title(),
        }
        rec.update(turn_dict)
        return rec

    @staticmethod
    def _eventToDayRecord(ev: Mapping[str, Any]) -> Dict[str, Any]:
        """Format a non-Prompted Gemini event dictionary for daily ledgers."""
        rec = dict(ev)
        rec["record_kind"] = str(ev.get("record_kind") or "gemini_event")
        rec["record_id"] = str(ev.get("event_id") or "")
        return rec

    @staticmethod
    def _dayRecordSortKey(rec: Mapping[str, Any]) -> tuple:
        """Deterministic chronological sort key across daily turn and events."""
        return (
            float(rec.get("timestamp_epoch") or 0.0),
            str(rec.get("timestamp_utc") or ""),
            0 if rec.get("record_kind") == "gemini_turn" else 1,
            str(rec.get("record_id") or ""),
        )

    def _countDayFiles(self) -> int:
        """Count unique YYYY-MM-DD day ledgers across .pbl.gz, .pbl, and .jsonl."""
        return self._dayAdapter().countDays()

    @classmethod
    def _collectIndexMetrics(
        cls,
        ordered_entries: Sequence[Mapping[str, Any]],
        all_events: Sequence[Mapping[str, Any]],
        all_snaps: Set[str],
    ) -> Dict[str, Any]:
        """Aggregate turn, character, attachment, canvas, and date bounds."""
        turns, p_chars, r_chars, atts, canvas = 0, 0, 0, 0, 0
        dates: List[str] = []
        for entry in ordered_entries:
            turns += int(entry.get("turn_count") or 0)
            p_chars += int(entry.get("prompt_chars") or 0)
            r_chars += int(entry.get("response_chars") or 0)
            atts += int(entry.get("attachment_count") or 0)
            for key in ("first_date_ymd", "last_date_ymd"):
                if entry.get(key):
                    dates.append(str(entry[key]))
            for s_id in entry.get("snapshot_ids") or ():
                if s_id:
                    all_snaps.add(str(s_id))
        for ev in all_events:
            if ev.get("event_type") == "canvas_created":
                canvas += 1
            ev_ymd = str(ev.get("date_ymd") or "")
            if cls.isValidYmd(ev_ymd):
                dates.append(ev_ymd)
            for s_id in ev.get("snapshot_ids") or ():
                if s_id:
                    all_snaps.add(str(s_id))
        return {
            "turn_count": turns,
            "canvas_count": canvas,
            "prompt_chars": p_chars,
            "response_chars": r_chars,
            "attachment_count": atts,
            "first_date_ymd": min(dates) if dates else None,
            "last_date_ymd": max(dates) if dates else None,
        }

    def _composeIndex(
        self,
        chat_entries_by_id: Mapping[str, Dict[str, Any]],
        all_events: Sequence[Mapping[str, Any]],
        ingested_snapshots: Set[str],
    ) -> Dict[str, Any]:
        """Assemble canonical index.json dictionary from chat metadata."""
        ordered_entries = sorted(
            chat_entries_by_id.values(),
            key=lambda e: (
                str(e.get("first_turn_at") or ""),
                str(e.get("chat_id") or ""),
            ),
        )
        all_snaps = set(ingested_snapshots)
        agg = self._collectIndexMetrics(ordered_entries, all_events, all_snaps)
        return {
            "schema_version": self.SCHEMA_VERSION,
            "stream": self.STREAM_NAME,
            "account": self.account,
            "updated_at": self._utcNowIso(),
            "ingested_snapshots": sorted(all_snaps),
            "totals": {
                "chat_count": len(ordered_entries),
                "turn_count": agg["turn_count"],
                "event_count": len(all_events),
                "canvas_count": agg["canvas_count"],
                "day_count": self._countDayFiles(),
                "prompt_chars": agg["prompt_chars"],
                "response_chars": agg["response_chars"],
                "attachment_count": agg["attachment_count"],
                "first_date_ymd": agg["first_date_ymd"],
                "last_date_ymd": agg["last_date_ymd"],
            },
            "chats": ordered_entries,
        }

    def _upsertChatBatch(
        self,
        chats: Sequence[Any],
        chat_entries_by_id: Dict[str, Dict[str, Any]],
        touched_dates: Set[str],
        touched_chats_by_date: Dict[str, Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Merge incoming chats, record migrated dates, and collect conflicts."""
        created, updated, unchanged, turns_added = 0, 0, 0, 0
        conflicts: List[Dict[str, Any]] = []
        writer = workspace.AtomicFileWriter
        for inc_chat in chats:
            existing = self.loadChat(inc_chat.chat_id)
            prev_dates: Set[str] = set()
            if existing is None:
                merged = model.Chat.fromDict(inc_chat.toDict())
                if not merged.account:
                    merged.account = self.account
                writer.write_json_atomic(
                    self._chatPath(merged.chat_id), merged.toDict()
                )
                created += 1
                turns_added += len(merged.turns)
                mutated = True
            else:
                prev_dates = {
                    t.date_ymd
                    for t in existing.turns
                    if self.isValidYmd(t.date_ymd)
                }
                res = existing.mergeChat(inc_chat)
                merged = existing
                conflicts.extend(res.get("conflicts") or ())
                if res["mutated"] > 0:
                    writer.write_json_atomic(
                        self._chatPath(merged.chat_id), merged.toDict()
                    )
                    updated += 1
                    turns_added += int(res["added"])
                    mutated = True
                else:
                    unchanged += 1
                    mutated = False
            chat_entries_by_id[merged.chat_id] = self._buildChatEntry(merged)
            if mutated:
                new_dates = {
                    t.date_ymd
                    for t in merged.turns
                    if self.isValidYmd(t.date_ymd)
                }
                for ymd in prev_dates | new_dates:
                    touched_dates.add(ymd)
                    touched_chats_by_date.setdefault(ymd, {})[
                        merged.chat_id
                    ] = merged
        return {
            "chats_created": created,
            "chats_updated": updated,
            "chats_unchanged": unchanged,
            "turns_added": turns_added,
            "conflicts": conflicts,
        }

    def _upsertEventBatch(
        self,
        events: Sequence[Mapping[str, Any]],
        snapshot_id: str,
        touched_dates: Set[str],
    ) -> Tuple[List[Dict[str, Any]], int]:
        """Union-merge non-Prompted activity events and persist events JSONL."""
        events_by_id: Dict[str, Dict[str, Any]] = {
            str(ev["event_id"]): dict(ev)
            for ev in self.loadEvents()
            if isinstance(ev, Mapping) and ev.get("event_id")
        }
        added, mutated = 0, 0
        for raw_ev in events:
            ev_id = str(raw_ev.get("event_id") or "").strip()
            if not ev_id:
                continue
            inc_ev = dict(raw_ev)
            inc_snaps = {
                str(s).strip()
                for s in (inc_ev.get("snapshot_ids") or ())
                if str(s).strip()
            }
            if snapshot_id:
                inc_snaps.add(str(snapshot_id).strip())
            inc_ev["snapshot_ids"] = sorted(inc_snaps)
            cur_ev = events_by_id.get(ev_id)
            if cur_ev is None:
                events_by_id[ev_id] = inc_ev
                added += 1
                mutated += 1
                ev_ymd = str(inc_ev.get("date_ymd") or "")
                if self.isValidYmd(ev_ymd):
                    touched_dates.add(ev_ymd)
                continue
            union_snaps = sorted(set(cur_ev.get("snapshot_ids") or ()) | inc_snaps)
            inc_md = str(inc_ev.get("content_markdown") or "")
            cur_md = str(cur_ev.get("content_markdown") or "")
            if union_snaps != cur_ev.get("snapshot_ids") or len(inc_md) > len(cur_md):
                cur_ev["snapshot_ids"] = union_snaps
                if len(inc_md) > len(cur_md):
                    cur_ev["content_markdown"] = inc_ev["content_markdown"]
                mutated += 1
                ev_ymd = str(cur_ev.get("date_ymd") or "")
                if self.isValidYmd(ev_ymd):
                    touched_dates.add(ev_ymd)
        ordered = sorted(
            events_by_id.values(),
            key=lambda e: (
                float(e.get("timestamp_epoch") or 0.0),
                str(e.get("timestamp_utc") or ""),
                str(e.get("event_id") or ""),
            ),
        )
        if mutated > 0 or (ordered and not self._eventsPath().is_file()):
            lines = [
                json.dumps(ev, ensure_ascii=False, separators=(",", ":"))
                for ev in ordered
            ]
            workspace.AtomicFileWriter.write_text_atomic(
                self._eventsPath(), "\n".join(lines) + "\n"
            )
        return ordered, added

    def _syncTouchedDays(
        self,
        touched_dates: Set[str],
        touched_chats_by_date: Mapping[str, Mapping[str, Any]],
        ordered_events: Sequence[Mapping[str, Any]],
    ) -> Tuple[int, int]:
        """Update affected day JSONL ledgers and prune migrated turn rows."""
        events_by_ymd: Dict[str, List[Mapping[str, Any]]] = {}
        for ev in ordered_events:
            ev_ymd = str(ev.get("date_ymd") or "")
            if ev_ymd in touched_dates:
                events_by_ymd.setdefault(ev_ymd, []).append(ev)
        days_written, days_pruned = 0, 0
        for ymd in sorted(touched_dates):
            mutated_chats = touched_chats_by_date.get(ymd) or {}
            mutated_cids = set(mutated_chats.keys())
            day_map: Dict[tuple, Dict[str, Any]] = {}
            for rec in self.loadDayRecords(ymd):
                rk = str(rec.get("record_kind") or "")
                if rk == "gemini_turn" and str(rec.get("chat_id") or "") in mutated_cids:
                    continue
                rid = str(
                    rec.get("record_id")
                    or rec.get("turn_id")
                    or rec.get("event_id")
                    or ""
                )
                if rk and rid:
                    day_map[(rk, rid)] = rec
            for chat in mutated_chats.values():
                for turn in chat.turns:
                    if turn.date_ymd == ymd:
                        t_rec = self._turnToDayRecord(chat, turn.toDict())
                        day_map[("gemini_turn", turn.turn_id)] = t_rec
            for ev in events_by_ymd.get(ymd, ()):
                e_rec = self._eventToDayRecord(ev)
                day_map[(e_rec["record_kind"], e_rec["record_id"])] = e_rec
            if not day_map:
                if self._dayAdapter().pruneDay(ymd) > 0:
                    days_pruned += 1
                continue
            d_file = self._dayPath(ymd)
            ordered = sorted(day_map.values(), key=self._dayRecordSortKey)
            lines = [
                json.dumps(r, ensure_ascii=False, separators=(",", ":"))
                for r in ordered
            ]
            if workspace.AtomicFileWriter.write_text_atomic(
                d_file, "\n".join(lines) + "\n"
            ):
                days_written += 1
        return days_written, days_pruned

    def upsertChats(
        self,
        chats: Sequence[Any],
        events: Sequence[Mapping[str, Any]] = (),
        snapshot_id: str = "",
        reset: bool = False,
        record_provenance: bool = True,
    ) -> Dict[str, Any]:
        """Idempotently union-merge Chats and Events into Tier-2 store."""
        if reset:
            self.clearStore()
        self.store_root.mkdir(parents=True, exist_ok=True)
        if record_provenance and chats:
            ProvenanceStore(self.paths, self.account).recordBatch(
                chats, snapshot_id=snapshot_id
            )
        prev_index = self.loadIndex()
        chat_entries_by_id: Dict[str, Dict[str, Any]] = {}
        ingested_snaps: Set[str] = set()
        if prev_index is not None:
            for s_id in prev_index.get("ingested_snapshots") or ():
                if s_id:
                    ingested_snaps.add(str(s_id))
            for item in prev_index.get("chats") or ():
                if isinstance(item, dict) and item.get("chat_id"):
                    chat_entries_by_id[str(item["chat_id"])] = dict(item)
        else:
            for disk_chat in self.iterChats():
                chat_entries_by_id[disk_chat.chat_id] = self._buildChatEntry(
                    disk_chat
                )
        if snapshot_id:
            ingested_snaps.add(str(snapshot_id).strip())
        touched_dates: Set[str] = set()
        touched_chats_by_date: Dict[str, Dict[str, Any]] = {}
        chat_res = self._upsertChatBatch(
            chats, chat_entries_by_id, touched_dates, touched_chats_by_date
        )
        ordered_events, events_added = self._upsertEventBatch(
            events, snapshot_id, touched_dates
        )
        days_written, days_pruned = self._syncTouchedDays(
            touched_dates, touched_chats_by_date, ordered_events
        )
        index_payload = self._composeIndex(
            chat_entries_by_id, ordered_events, ingested_snaps
        )
        workspace.AtomicFileWriter.write_json_atomic(
            self.indexPath(), index_payload
        )
        return {
            "account": self.account,
            "store_root": self.store_root,
            "chats_created": chat_res["chats_created"],
            "chats_updated": chat_res["chats_updated"],
            "chats_unchanged": chat_res["chats_unchanged"],
            "turns_added": chat_res["turns_added"],
            "events_added": events_added,
            "days_updated": days_written,
            "days_pruned": days_pruned,
            "conflicts": chat_res["conflicts"],
            "totals": index_payload["totals"],
        }

    def upsertSnapshot(
        self,
        parsed_snapshot: Mapping[str, Any],
        reset: bool = False,
    ) -> Dict[str, Any]:
        """Persist a parsed snapshot dictionary of chats and events."""
        snap_id = str(parsed_snapshot.get("snapshot_id") or "").strip()
        chats: Sequence[Any] = parsed_snapshot.get("chats") or ()
        events: Sequence[Mapping[str, Any]] = parsed_snapshot.get("events") or ()
        return self.upsertChats(
            chats=chats, events=events, snapshot_id=snap_id, reset=reset
        )

    def rebuildIndex(self) -> Dict[str, Any]:
        """Recompute all daily JSONL ledgers and index.json from disk."""
        self._removeTree(self.daysDir())
        prev_index = self.loadIndex()
        ingested_snaps: Set[str] = set(
            (prev_index.get("ingested_snapshots") or ()) if prev_index else ()
        )
        chat_entries_by_id: Dict[str, Dict[str, Any]] = {}
        by_ymd: Dict[str, Dict[tuple, Dict[str, Any]]] = {}
        for chat in self.iterChats():
            chat_entries_by_id[chat.chat_id] = self._buildChatEntry(chat)
            for turn in chat.turns:
                if self.isValidYmd(turn.date_ymd):
                    t_rec = self._turnToDayRecord(chat, turn.toDict())
                    by_ymd.setdefault(turn.date_ymd, {})[
                        ("gemini_turn", turn.turn_id)
                    ] = t_rec
        all_events = self.loadEvents()
        for ev in all_events:
            ev_ymd = str(ev.get("date_ymd") or "")
            if self.isValidYmd(ev_ymd):
                e_rec = self._eventToDayRecord(ev)
                by_ymd.setdefault(ev_ymd, {})[
                    (e_rec["record_kind"], e_rec["record_id"])
                ] = e_rec
        for ymd, rec_map in sorted(by_ymd.items()):
            ordered = sorted(rec_map.values(), key=self._dayRecordSortKey)
            lines = [
                json.dumps(r, ensure_ascii=False, separators=(",", ":"))
                for r in ordered
            ]
            workspace.AtomicFileWriter.write_text_atomic(
                self._dayPath(ymd), "\n".join(lines) + "\n"
            )
        index_payload = self._composeIndex(
            chat_entries_by_id, all_events, ingested_snaps
        )
        workspace.AtomicFileWriter.write_json_atomic(
            self.indexPath(), index_payload
        )
        return index_payload

    @staticmethod
    def _compareChatPair(m_chat: Any, i_chat: Any) -> List[Dict[str, Any]]:
        """Compare mirror and intermediary Chats via ChatSyncAuditor."""
        return ChatSyncAuditor.compareChatPair(m_chat, i_chat)

    def _repairChatPair(
        self, mirror_dir: Path, m_chat: Any, i_chat: Optional[Any]
    ) -> Any:
        """Reconcile mirror_dir and intermediary store for one Chat."""
        repaired, _ = ChatSyncAuditor.reconcileChatPair(
            self.account, mirror_dir, m_chat, i_chat
        )
        return repaired

    def auditConflicts(
        self, mirror_root: Optional[Path] = None, repair: bool = False
    ) -> Dict[str, Any]:
        """Audit cross-source divergences between chats/ and mirror files."""
        return ChatSyncAuditor.auditStore(
            self, mirror_root=mirror_root, repair=repair
        )

    @classmethod
    def formatAuditReport(cls, audit: Mapping[str, Any]) -> str:
        """Render a zero-backtick summary of auditConflicts()."""
        return ChatSyncAuditor.formatAuditReport(audit)

    # Path/time and legacy snake_case 1-line compatibility aliases.
    utcNowIso = _utcNowIso
    utc_now_iso = _utcNowIso
    chatShard = _chatShard
    chat_shard = _chatShard
    is_valid_ymd = isValidYmd
    chats_dir = chatsDir
    days_dir = daysDir
    eventsDir = _eventsDir
    events_dir = _eventsDir
    chatPath = _chatPath
    chat_path = _chatPath
    dayPath = _dayPath
    day_path = _dayPath
    eventsPath = _eventsPath
    events_path = _eventsPath
    index_path = indexPath
    clear_store = clearStore
    load_chat = loadChat
    iter_all_chats = iterChats
    iter_chats = iterChats
    load_events = loadEvents
    load_day_records = loadDayRecords
    load_index = loadIndex
    upsert_chats_and_events = upsertChats
    upsert_chats = upsertChats
    upsert_snapshot_result = upsertSnapshot
    upsert_snapshot = upsertSnapshot
    rebuild_days_and_index = rebuildIndex
    rebuild_index = rebuildIndex
    audit_cross_source_conflicts = auditConflicts
    audit_conflicts = auditConflicts
    format_conflict_audit_report = formatAuditReport
    format_audit_report = formatAuditReport
    _build_chat_index_entry = _buildChatEntry
    _turn_to_day_record = _turnToDayRecord
    _event_to_day_record = _eventToDayRecord
    _day_record_sort_key = _dayRecordSortKey
    _count_existing_day_files = _countDayFiles
    _compose_index_payload = _composeIndex
    _upsert_chat_batch = _upsertChatBatch
    _upsert_event_batch = _upsertEventBatch
    _sync_touched_day_files = _syncTouchedDays
    _compare_chat_pair_for_audit = _compareChatPair
    _repair_mirror_and_intermediary_pair = _repairChatPair
