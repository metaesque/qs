"""Tier-2 Google Chat group/thread store and instantaneous QsEvent daily ledgers."""

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Set

from .ChatStreamer import ChatStreamer
from .ThreadStitcher import ThreadStitcher
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import proto  # DayLedgerAdapter

_AtomicWriter = getattr(
    workspace.AtomicFileWriter,
    "AtomicFileWriter",
    workspace.AtomicFileWriter,
)


class ThreadStore:
    """Persists union-merged Google Chat groups, stitched threads, and days."""

    STREAM_NAME = "gchat"
    EVENT_KIND = "gchat_message"
    INDEX_FILENAME = "index.json"

    def __init__(
        self,
        paths: Any,
        account: str,
        default_privacy_tier: str = "private",
        day_ledger: Optional[Any] = None,
        gap_minutes: float = ThreadStitcher.DEFAULT_GAP_MINUTES,
        day_format: str = proto.DayLedgerAdapter.FMT_PBL_GZ,
    ) -> None:
        """Bind Paths, account, privacy tier, DayLedgerAdapter, and gap config."""
        acct = str(account or "").strip()
        if not acct:
            raise ValueError("ThreadStore requires a non-empty account.")
        self.paths = paths
        self.account: str = acct
        self.default_privacy_tier: str = (
            str(default_privacy_tier or "private").strip().lower()
        )
        self.gap_minutes: float = max(0.0, float(gap_minutes))
        self.day_format: str = str(
            day_format or proto.DayLedgerAdapter.FMT_PBL_GZ
        ).strip().lower()
        self.store_root: Path = self.paths.interStreamDir(
            self.STREAM_NAME, self.account
        )
        self.day_ledger: Any = (
            day_ledger
            if day_ledger is not None
            else proto.DayLedgerAdapter(
                self.store_root / "days",
                stream=self.STREAM_NAME,
                account=self.account,
            )
        )

    def groupsDir(self) -> Path:
        """Return groups/ directory under store_root."""
        return self.store_root / "groups"

    def threadsDir(self) -> Path:
        """Return sharded threads/ directory under store_root."""
        return self.store_root / "threads"

    def indexPath(self) -> Path:
        """Return Tier-2 index.json path under store_root."""
        return self.store_root / self.INDEX_FILENAME

    def groupPath(self, group_slug: str) -> Path:
        """Return groups/{group_slug}.json path for group_slug."""
        slug = ChatStreamer.groupSlug(group_slug)
        return self.groupsDir() / f"{slug}.json"

    def threadPath(self, thread_id: str) -> Path:
        """Return threads/{shard}/{thread_id}.json path for thread_id."""
        stem = ChatStreamer.groupSlug(thread_id)
        shard = stem[-2:] if len(stem) >= 2 else f"{stem:0>2}"
        return self.threadsDir() / shard / f"{stem}.json"

    @staticmethod
    def _eventId(msg: Mapping[str, Any], thread_id: str) -> str:
        """Build deterministic QsEvent event_id for one Google Chat message."""
        lid = str(msg.get("logical_id") or "").strip()
        if lid:
            digest = hashlib.sha256(lid.encode("utf-8")).hexdigest()[:24]
            return f"gchat_{digest}"
        sha = str(msg.get("content_sha256") or "").strip().lower()
        if sha:
            return f"gchat_{sha[:24]}"
        raw = f"{thread_id}|{msg.get('timestamp_epoch_ms') or 0}"
        return f"gchat_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:24]}"

    @classmethod
    def messageToEvent(
        cls,
        msg: Mapping[str, Any],
        thread_id: str,
        account: str = "",
        privacy_tier: str = "private",
        stitch_mode: str = ThreadStitcher.MODE_GAP,
        gap_minutes: float = ThreadStitcher.DEFAULT_GAP_MINUTES,
    ) -> Dict[str, Any]:
        """Project one Google Chat message into a duration-0 17-field QsEvent."""
        ts_ms = int(msg.get("timestamp_epoch_ms") or 0)
        tier = str(msg.get("tier") or ThreadStitcher.TIER_A)
        sig = int(msg.get("significance") or 80)
        group_slug = str(msg.get("group_slug") or "")
        group_id = str(msg.get("group_id") or "")
        title = str(msg.get("group_name") or group_id or group_slug)
        actor = str(
            msg.get("sender_email") or msg.get("sender_name") or ""
        ).strip()
        atts = list(msg.get("attached_files") or ())
        reactions = list(msg.get("reactions") or ())
        tags = [f"stitch:{stitch_mode}", f"tier:{tier}"]
        if group_slug:
            tags.append(f"group:{group_slug}")
        if bool(msg.get("is_deleted")):
            tags.append("deleted")
        payload_obj = {
            "content_sha256": str(msg.get("content_sha256") or ""),
            "attached_files": atts,
            "reactions": reactions,
            "message_state": str(msg.get("message_state") or "ACTIVE"),
            "snapshot_ids": list(msg.get("snapshot_ids") or ()),
        }
        return {
            "event_id": cls._eventId(msg, thread_id),
            "stream": cls.STREAM_NAME,
            "event_kind": cls.EVENT_KIND,
            "account": str(account or ""),
            "actor": actor,
            "start_epoch_ms": ts_ms,
            "end_epoch_ms": ts_ms,
            "entity_ref": str(thread_id),
            "significance": sig,
            "privacy_tier": str(privacy_tier or "private"),
            "date_ymd": str(msg.get("date_ymd") or ""),
            "title": title,
            "text_body": str(msg.get("text") or ""),
            "tags": list(dict.fromkeys(tags)),
            "metrics": {
                "attachments_count": float(len(atts)),
                "gap_minutes": float(gap_minutes),
                "reactions_count": float(len(reactions)),
            },
            "attrs": {
                "group_id": group_id,
                "group_slug": group_slug,
                "logical_id": str(msg.get("logical_id") or ""),
                "message_id": str(msg.get("message_id") or ""),
                "sender_type": str(msg.get("sender_type") or "Human"),
                "stitch_mode": str(stitch_mode),
                "topic_id": str(msg.get("topic_id") or ""),
            },
            "payload_json": json.dumps(
                payload_obj,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ),
        }

    def _clearTree(self) -> None:
        """Delete groups/, threads/, days/, and index.json without shutil.rmtree."""
        for subdir in (
            self.groupsDir(),
            self.threadsDir(),
            self.store_root / "days",
        ):
            if not subdir.is_dir():
                continue
            for p in sorted(
                subdir.rglob("*"), key=lambda x: len(x.parts), reverse=True
            ):
                if p.is_file() or p.is_symlink():
                    p.unlink()
                elif p.is_dir():
                    p.rmdir()
            subdir.rmdir()
        idx_p = self.indexPath()
        if idx_p.is_file():
            idx_p.unlink()

    def loadGroup(self, group_slug: str) -> Optional[Dict[str, Any]]:
        """Load one persisted Tier-2 group JSON document or return None."""
        gp = self.groupPath(group_slug)
        if not gp.is_file():
            return None
        parsed = json.loads(gp.read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, dict) else None

    def loadThread(self, thread_id: str) -> Optional[Dict[str, Any]]:
        """Load one persisted Tier-2 stitched thread JSON document or None."""
        tp = self.threadPath(thread_id)
        if not tp.is_file():
            return None
        parsed = json.loads(tp.read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, dict) else None

    def iterThreads(self) -> Iterator[Dict[str, Any]]:
        """Yield all persisted Tier-2 thread dicts sorted by thread_id."""
        t_dir = self.threadsDir()
        if not t_dir.is_dir():
            return
        for fp in sorted(t_dir.glob("*/*.json")):
            if fp.name.startswith("."):
                continue
            parsed = json.loads(fp.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                yield parsed

    def loadIndex(self) -> Optional[Dict[str, Any]]:
        """Load persisted Tier-2 index.json summary manifest or return None."""
        idx_p = self.indexPath()
        if not idx_p.is_file():
            return None
        parsed = json.loads(idx_p.read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, dict) else None

    @staticmethod
    def _compactMsg(
        raw_msg: Mapping[str, Any], snapshot_id: str = ""
    ) -> Dict[str, Any]:
        """Drop heavy raw_message copies while preserving Tier-2 fields."""
        out = {k: v for k, v in raw_msg.items() if k != "raw_message"}
        snaps = [str(s) for s in (out.get("snapshot_ids") or ()) if str(s)]
        if snapshot_id and snapshot_id not in snaps:
            snaps.append(snapshot_id)
        out["snapshot_ids"] = sorted(set(snaps))
        return out

    @staticmethod
    def _mergeMsgPair(
        existing: Mapping[str, Any], incoming: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Union-merge two copies of one logical message across snapshots."""
        merged = dict(existing)
        merged.update(incoming)
        snaps = sorted(
            set(str(s) for s in (existing.get("snapshot_ids") or ()) if str(s))
            | set(str(s) for s in (incoming.get("snapshot_ids") or ()) if str(s))
        )
        merged["snapshot_ids"] = snaps
        return merged

    def _writeDayEvents(
        self,
        events_by_day: Mapping[str, Sequence[Mapping[str, Any]]],
        reset: bool,
    ) -> int:
        """Merge and write .pbl.gz or .jsonl daily ledgers for touched dates."""
        written = 0
        for ymd, new_events in sorted(events_by_day.items()):
            if not self.day_ledger.isValidYmd(ymd):
                continue
            by_id: Dict[str, Dict[str, Any]] = {}
            if not reset:
                for prev in self.day_ledger.loadDay(ymd, as_day_record=False):
                    eid = str(prev.get("event_id") or "")
                    if eid:
                        by_id[eid] = dict(prev)
            for ev in new_events:
                eid = str(ev.get("event_id") or "")
                if eid:
                    by_id[eid] = dict(ev)
            ordered = sorted(
                by_id.values(),
                key=lambda e: (
                    int(e.get("start_epoch_ms") or 0),
                    str(e.get("event_id") or ""),
                ),
            )
            self.day_ledger.writeDay(ymd, ordered, fmt=self.day_format)
            written += 1
        return written

    def _writeIndex(self, snapshot_id: str = "") -> Dict[str, Any]:
        """Compute and atomically persist Tier-2 index.json across all threads."""
        prev_idx = self.loadIndex() or {}
        snaps: Set[str] = {
            str(s) for s in (prev_idx.get("ingested_snapshots") or ()) if str(s)
        }
        if snapshot_id:
            snaps.add(snapshot_id)
        g_dir = self.groupsDir()
        group_cnt = 0
        if g_dir.is_dir():
            for gp in sorted(g_dir.glob("*.json")):
                group_cnt += 1
                doc = json.loads(gp.read_text(encoding="utf-8"))
                snaps.update(
                    str(s) for s in (doc.get("snapshot_ids") or ()) if str(s)
                )
        threads = list(self.iterThreads())
        t_sum = ThreadStitcher.summarizeThreads(threads)
        payload = {
            "schema_version": 1,
            "stream": self.STREAM_NAME,
            "account": self.account,
            "group_count": group_cnt,
            "thread_count": t_sum["thread_count"],
            "native_topic_threads": t_sum["native_topic_threads"],
            "gap_heuristic_threads": t_sum["gap_heuristic_threads"],
            "message_count": t_sum["message_count"],
            "day_count": self.day_ledger.countDays(),
            "day_format": self.day_format,
            "gap_minutes": self.gap_minutes,
            "tier_counts": t_sum["tier_counts"],
            "ingested_snapshots": sorted(snaps),
        }
        _AtomicWriter.write_text_atomic(
            self.indexPath(),
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        )
        return payload

    def upsertGroup(
        self,
        group_info: Mapping[str, Any],
        messages: Sequence[Mapping[str, Any]],
        snapshot_id: str = "",
        owner_emails: Optional[Iterable[str]] = None,
        gap_minutes: Optional[float] = None,
        reset: bool = False,
    ) -> Dict[str, Any]:
        """Union-merge one group, re-stitch threads, and update daily ledgers."""
        if reset:
            self._clearTree()
        slug = ChatStreamer.groupSlug(
            str(group_info.get("group_slug") or group_info.get("group_id") or "unknown")
        )
        existing = None if reset else self.loadGroup(slug)
        by_lid: Dict[str, Dict[str, Any]] = {}
        prev_tids: Set[str] = set()
        snaps: Set[str] = set()
        if existing is not None:
            prev_tids.update(str(t) for t in (existing.get("thread_ids") or ()))
            snaps.update(str(s) for s in (existing.get("snapshot_ids") or ()))
            for prev_m in existing.get("messages") or ():
                lid = str(prev_m.get("logical_id") or prev_m.get("content_sha256") or "")
                if lid:
                    by_lid[lid] = dict(prev_m)
        if snapshot_id:
            snaps.add(snapshot_id)

        before_cnt = len(by_lid)
        for raw_m in messages:
            comp = self._compactMsg(raw_m, snapshot_id=snapshot_id)
            lid = str(comp.get("logical_id") or comp.get("content_sha256") or "")
            if not lid:
                continue
            by_lid[lid] = (
                self._mergeMsgPair(by_lid[lid], comp)
                if lid in by_lid
                else comp
            )
        msgs_added = len(by_lid) - before_cnt

        eff_gap = self.gap_minutes if gap_minutes is None else float(gap_minutes)
        threads = ThreadStitcher.stitchGroup(
            list(by_lid.values()),
            group_info=group_info,
            gap_minutes=eff_gap,
            owner_emails=owner_emails,
            account=self.account,
        )
        new_tids = {str(t["thread_id"]) for t in threads}
        for stale_tid in sorted(prev_tids - new_tids):
            stale_p = self.threadPath(stale_tid)
            if stale_p.is_file():
                stale_p.unlink()

        events_by_day: Dict[str, List[Dict[str, Any]]] = {}
        for th in threads:
            tid = str(th["thread_id"])
            _AtomicWriter.write_text_atomic(
                self.threadPath(tid),
                json.dumps(th, indent=2, ensure_ascii=False) + "\n",
            )
            for em in th.get("messages") or ():
                ymd = str(em.get("date_ymd") or "")
                if self.day_ledger.isValidYmd(ymd):
                    ev = self.messageToEvent(
                        em,
                        tid,
                        account=self.account,
                        privacy_tier=self.default_privacy_tier,
                        stitch_mode=str(th.get("stitch_mode") or ThreadStitcher.MODE_GAP),
                        gap_minutes=eff_gap,
                    )
                    events_by_day.setdefault(ymd, []).append(ev)

        group_doc = {
            "schema_version": 1,
            "group_slug": slug,
            "group_info": dict(group_info),
            "snapshot_ids": sorted(snaps),
            "thread_ids": sorted(new_tids),
            "message_count": len(by_lid),
            "messages": sorted(
                by_lid.values(),
                key=lambda m: (
                    int(m.get("timestamp_epoch_ms") or 0),
                    str(m.get("logical_id") or ""),
                ),
            ),
        }
        _AtomicWriter.write_text_atomic(
            self.groupPath(slug),
            json.dumps(group_doc, indent=2, ensure_ascii=False) + "\n",
        )
        days_written = self._writeDayEvents(events_by_day, reset=reset)
        index_doc = self._writeIndex(snapshot_id=snapshot_id)
        return {
            "account": self.account,
            "group_slug": slug,
            "threads_updated": len(threads),
            "messages_added": msgs_added,
            "days_written": days_written,
            "index": index_doc,
        }

    def rebuildIndex(self) -> Dict[str, Any]:
        """Recompute all daily ledgers and index.json from persisted threads."""
        for ymd in self.day_ledger.listDates():
            self.day_ledger.pruneDay(ymd)
        events_by_day: Dict[str, List[Dict[str, Any]]] = {}
        for th in self.iterThreads():
            tid = str(th.get("thread_id") or "")
            mode = str(th.get("stitch_mode") or ThreadStitcher.MODE_GAP)
            gap_m = float(th.get("gap_minutes") or self.gap_minutes)
            for em in th.get("messages") or ():
                ymd = str(em.get("date_ymd") or "")
                if self.day_ledger.isValidYmd(ymd):
                    ev = self.messageToEvent(
                        em,
                        tid,
                        account=self.account,
                        privacy_tier=self.default_privacy_tier,
                        stitch_mode=mode,
                        gap_minutes=gap_m,
                    )
                    events_by_day.setdefault(ymd, []).append(ev)
        self._writeDayEvents(events_by_day, reset=True)
        return self._writeIndex()
