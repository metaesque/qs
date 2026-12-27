"""Tier-2 Gmail thread entity store and canonical QsEvent .pbl.gz day ledgers."""

import hashlib
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Set

from .EmailClassifier import EmailClassifier
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import proto  # DayLedgerAdapter

_AtomicWriter = getattr(
    workspace.AtomicFileWriter,
    "AtomicFileWriter",
    workspace.AtomicFileWriter,
)


class ThreadStore:
    """Manages sharded Tier-2 Gmail threads/, index.json, and .pbl.gz days/."""

    STREAM_NAME = "gmail"
    EVENT_KIND = "gmail_message"
    INDEX_FILENAME = "index.json"
    _SAFE_ID_RE = re.compile(r"[^A-Za-z0-9_.-]+")

    def __init__(
        self,
        paths: Any,
        account: str,
        default_privacy_tier: str = "private",
        day_ledger: Optional[Any] = None,
    ) -> None:
        """Bind Paths, target account, privacy tier, and DayLedgerAdapter."""
        acct = str(account or "").strip()
        if not acct:
            raise ValueError("ThreadStore requires a non-empty account.")
        self.paths = paths
        self.account: str = acct
        self.default_privacy_tier: str = (
            str(default_privacy_tier or "private").strip().lower()
        )
        self.store_root: Path = self.paths.interStreamDir(
            self.STREAM_NAME, self.account
        )
        self.day_ledger: Any = (
            day_ledger
            if day_ledger is not None
            else proto.DayLedgerAdapter(
                self.daysDir(), stream=self.STREAM_NAME, account=self.account
            )
        )

    def threadsDir(self) -> Path:
        """Return sharded threads/ directory under store_root."""
        return self.store_root / "threads"

    def daysDir(self) -> Path:
        """Return Tier-2 days/ directory under store_root."""
        return self.store_root / "days"

    def indexPath(self) -> Path:
        """Return Tier-2 index.json path under store_root."""
        return self.store_root / self.INDEX_FILENAME

    @classmethod
    def _safeStem(cls, thread_id: str) -> str:
        """Sanitize thread_id into a filesystem-safe ASCII stem."""
        cleaned = cls._SAFE_ID_RE.sub("_", str(thread_id or "").strip()).strip(
            "._"
        )
        if not cleaned:
            raise ValueError(f"Invalid empty thread_id: {thread_id!r}")
        return cleaned[:96]

    def threadPath(self, thread_id: str) -> Path:
        """Return threads/{shard}/{thread_id}.json path for thread_id."""
        stem = self._safeStem(thread_id)
        shard = stem[-2:].lower() if len(stem) >= 2 else f"{stem.lower():0>2}"
        return self.threadsDir() / shard / f"{stem}.json"

    @classmethod
    def resolveThreadId(cls, msg: Mapping[str, Any]) -> str:
        """Resolve canonical thread_id from X-GM-THRID or deterministic hash."""
        thrid = str(
            msg.get("gm_thrid") or msg.get("thread_id") or ""
        ).strip()
        if thrid:
            return cls._safeStem(thrid)
        seed = (
            str(msg.get("message_id") or "").strip()
            or str(msg.get("content_sha256") or "").strip()
            or str(msg.get("subject") or "").strip()
        )
        digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]
        return f"thr_{digest}"

    @staticmethod
    def _msgDedupKey(msg: Mapping[str, Any]) -> str:
        """Build deterministic per-message union-merge key."""
        mid = str(msg.get("message_id") or "").strip().lower()
        if mid:
            return f"mid:{mid}"
        sha = str(msg.get("content_sha256") or "").strip().lower()
        if sha:
            return f"sha:{sha}"
        ts = int(msg.get("timestamp_epoch_ms") or 0)
        subj = str(msg.get("subject") or "").strip()
        return f"fallback:{ts}:{subj}"

    @staticmethod
    def _eventId(msg: Mapping[str, Any], thread_id: str) -> str:
        """Build deterministic QsEvent event_id for one Gmail message."""
        sha = str(msg.get("content_sha256") or "").strip().lower()
        if sha:
            return f"gmail_{sha[:24]}"
        raw = f"{thread_id}|{msg.get('message_id') or ''}|{msg.get('timestamp_epoch_ms') or 0}"
        return f"gmail_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:24]}"

    @classmethod
    def messageToEvent(
        cls,
        msg: Mapping[str, Any],
        thread_id: str,
        account: str = "",
        privacy_tier: str = "private",
    ) -> Dict[str, Any]:
        """Project one enriched Gmail message into a canonical 17-field QsEvent."""
        ts_ms = int(msg.get("timestamp_epoch_ms") or 0)
        tier = str(msg.get("tier") or EmailClassifier.TIER_A)
        tier_label = str(
            msg.get("tier_label")
            or EmailClassifier.TIER_META.get(tier, ("direct_human_inbound", 80))[0]
        )
        sig = int(
            msg.get("significance")
            or EmailClassifier.TIER_META.get(tier, ("direct_human_inbound", 80))[1]
        )
        exchanges = list(msg.get("exchange_units") or ())
        attachments = list(msg.get("attachments") or ())
        labels = [str(x) for x in (msg.get("gm_labels") or ()) if str(x)]
        tags = list(dict.fromkeys([f"tier:{tier}", *labels]))
        sender = str(
            msg.get("sender_email") or msg.get("from_header") or ""
        ).strip()
        payload_obj = {
            "content_sha256": str(msg.get("content_sha256") or ""),
            "recipients": list(msg.get("recipient_emails") or ()),
            "attachments": attachments,
            "exchange_units": exchanges,
            "fresh_body": str(msg.get("fresh_body") or ""),
            "has_inline_quotes": bool(msg.get("has_inline_quotes")),
            "snapshot_ids": list(msg.get("snapshot_ids") or ()),
        }
        return {
            "event_id": cls._eventId(msg, thread_id),
            "stream": cls.STREAM_NAME,
            "event_kind": cls.EVENT_KIND,
            "account": str(account or ""),
            "actor": sender,
            "start_epoch_ms": ts_ms,
            "end_epoch_ms": ts_ms,
            "entity_ref": str(thread_id),
            "significance": sig,
            "privacy_tier": str(privacy_tier or "private"),
            "date_ymd": str(msg.get("date_ymd") or ""),
            "title": str(msg.get("subject") or ""),
            "text_body": str(
                msg.get("stripped_body") or msg.get("text_body") or ""
            ),
            "tags": tags,
            "metrics": {
                "attachments_count": float(len(attachments)),
                "attachments_extracted": float(
                    int(msg.get("extracted_count") or 0)
                ),
                "attachments_extracted_bytes": float(
                    int(msg.get("extracted_bytes") or 0)
                ),
                "exchange_count": float(len(exchanges)),
                "footer_stripped_bytes": float(
                    int(msg.get("footer_stripped_bytes") or 0)
                ),
            },
            "attrs": {
                "exchange_count": str(len(exchanges)),
                "in_reply_to": str(msg.get("in_reply_to") or ""),
                "message_id": str(msg.get("message_id") or ""),
                "tier": tier,
                "tier_label": tier_label,
            },
            "payload_json": json.dumps(
                payload_obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True
            ),
        }

    def _clearTree(self) -> None:
        """Delete existing threads/, days/, and index.json without shutil.rmtree."""
        for subdir in (self.threadsDir(), self.daysDir()):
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

    def loadThread(self, thread_id: str) -> Optional[Dict[str, Any]]:
        """Load one persisted Tier-2 thread JSON dictionary or return None."""
        t_path = self.threadPath(thread_id)
        if not t_path.is_file():
            return None
        parsed = json.loads(t_path.read_text(encoding="utf-8"))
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
        """Strip heavy raw RFC 822 blobs while keeping Tier-2 message fields."""
        out = {
            k: v
            for k, v in raw_msg.items()
            if k not in ("raw_bytes", "stripped_rfc822_b64")
        }
        snaps = [str(s) for s in (out.get("snapshot_ids") or ()) if str(s)]
        if snapshot_id and snapshot_id not in snaps:
            snaps.append(snapshot_id)
        out["snapshot_ids"] = sorted(set(snaps))
        return out

    @classmethod
    def _mergeMsgPair(
        cls, existing: Mapping[str, Any], incoming: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Union-merge two copies of the same message across snapshots."""
        merged = dict(existing)
        merged.update(incoming)
        labels = sorted(
            set(str(x) for x in (existing.get("gm_labels") or ()) if str(x))
            | set(str(x) for x in (incoming.get("gm_labels") or ()) if str(x))
        )
        snaps = sorted(
            set(str(x) for x in (existing.get("snapshot_ids") or ()) if str(x))
            | set(str(x) for x in (incoming.get("snapshot_ids") or ()) if str(x))
        )
        merged["gm_labels"] = labels
        merged["snapshot_ids"] = snaps
        return merged

    @classmethod
    def _buildThreadDoc(
        cls,
        thread_id: str,
        account: str,
        enriched_msgs: Sequence[Mapping[str, Any]],
        prior_snaps: Sequence[str] = (),
        snapshot_id: str = "",
    ) -> Dict[str, Any]:
        """Build a canonical Tier-2 thread JSON document from enriched msgs."""
        participants: Set[str] = set()
        labels: Set[str] = set()
        snaps: Set[str] = {str(s) for s in prior_snaps if str(s)}
        if snapshot_id:
            snaps.add(snapshot_id)
        for msg in enriched_msgs:
            if msg.get("sender_email"):
                participants.add(str(msg["sender_email"]))
            participants.update(
                str(r) for r in (msg.get("recipient_emails") or ()) if str(r)
            )
            labels.update(str(l) for l in (msg.get("gm_labels") or ()) if str(l))
            snaps.update(
                str(s) for s in (msg.get("snapshot_ids") or ()) if str(s)
            )
        tier_sum = EmailClassifier.summarizeTiers(enriched_msgs)
        dates = [
            str(m.get("date_ymd") or "")
            for m in enriched_msgs
            if str(m.get("date_ymd") or "")
        ]
        subject = ""
        for msg in enriched_msgs:
            if str(msg.get("subject") or "").strip():
                subject = str(msg["subject"]).strip()
                break
        return {
            "schema_version": 1,
            "thread_id": thread_id,
            "account": account,
            "subject": subject,
            "first_date_ymd": min(dates) if dates else "",
            "last_date_ymd": max(dates) if dates else "",
            "message_count": len(enriched_msgs),
            "participants": sorted(participants),
            "labels": sorted(labels),
            "snapshot_ids": sorted(snaps),
            "tier_counts": tier_sum["tier_counts"],
            "exchange_units_total": tier_sum["exchange_units_total"],
            "messages": list(enriched_msgs),
        }

    def _writeDayEvents(
        self,
        events_by_day: Mapping[str, Sequence[Mapping[str, Any]]],
        reset: bool,
    ) -> int:
        """Merge and write .pbl.gz daily ledgers for each touched YYYY-MM-DD."""
        written_days = 0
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
            self.day_ledger.writeDay(
                ymd, ordered, fmt=proto.DayLedgerAdapter.FMT_PBL_GZ
            )
            written_days += 1
        return written_days

    def _writeIndex(self, snapshot_id: str = "") -> Dict[str, Any]:
        """Compute and atomically persist Tier-2 index.json across all threads."""
        prev_idx = self.loadIndex() or {}
        snaps: Set[str] = {
            str(s) for s in (prev_idx.get("ingested_snapshots") or ()) if str(s)
        }
        if snapshot_id:
            snaps.add(snapshot_id)
        tier_counts: Dict[str, int] = {"S": 0, "A": 0, "B": 0, "C": 0}
        total_msgs = 0
        total_ex = 0
        inline_ex = 0
        parent_ex = 0
        thread_count = 0

        for doc in self.iterThreads():
            thread_count += 1
            snaps.update(
                str(s) for s in (doc.get("snapshot_ids") or ()) if str(s)
            )
            msgs = doc.get("messages") or ()
            t_sum = EmailClassifier.summarizeTiers(msgs)
            total_msgs += t_sum["total_messages"]
            total_ex += t_sum["exchange_units_total"]
            inline_ex += t_sum["inline_exchange_units"]
            parent_ex += t_sum["parent_exchange_units"]
            for tk in tier_counts:
                tier_counts[tk] += int(t_sum["tier_counts"].get(tk, 0))

        payload = {
            "schema_version": 1,
            "stream": self.STREAM_NAME,
            "account": self.account,
            "thread_count": thread_count,
            "message_count": total_msgs,
            "day_count": self.day_ledger.countDays(),
            "tier_counts": tier_counts,
            "exchange_units_total": total_ex,
            "inline_exchange_units": inline_ex,
            "parent_exchange_units": parent_ex,
            "ingested_snapshots": sorted(snaps),
        }
        _AtomicWriter.write_text_atomic(
            self.indexPath(),
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        )
        return payload

    def upsertMessages(
        self,
        messages: Sequence[Mapping[str, Any]],
        snapshot_id: str = "",
        owner_emails: Optional[Iterable[str]] = None,
        reset: bool = False,
    ) -> Dict[str, Any]:
        """Union-merge Gmail messages into threads/, .pbl.gz days/, and index."""
        if reset:
            self._clearTree()
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for raw_msg in messages:
            tid = self.resolveThreadId(raw_msg)
            grouped.setdefault(tid, []).append(
                self._compactMsg(raw_msg, snapshot_id=snapshot_id)
            )

        events_by_day: Dict[str, List[Dict[str, Any]]] = {}
        threads_updated = 0
        msgs_added = 0

        for tid, incoming_list in sorted(grouped.items()):
            existing_doc = None if reset else self.loadThread(tid)
            by_key: Dict[str, Dict[str, Any]] = {}
            if existing_doc is not None:
                for prev in existing_doc.get("messages") or ():
                    by_key[self._msgDedupKey(prev)] = dict(prev)
            before_cnt = len(by_key)
            for inc in incoming_list:
                key = self._msgDedupKey(inc)
                if key in by_key:
                    by_key[key] = self._mergeMsgPair(by_key[key], inc)
                else:
                    by_key[key] = dict(inc)
            msgs_added += len(by_key) - before_cnt

            enriched = EmailClassifier.enrichThread(
                list(by_key.values()),
                owner_emails=owner_emails,
                account=self.account,
            )
            doc = self._buildThreadDoc(
                tid,
                self.account,
                enriched,
                prior_snaps=(
                    existing_doc.get("snapshot_ids", ())
                    if existing_doc is not None
                    else ()
                ),
                snapshot_id=snapshot_id,
            )
            _AtomicWriter.write_text_atomic(
                self.threadPath(tid),
                json.dumps(doc, indent=2, ensure_ascii=False) + "\n",
            )
            threads_updated += 1
            for em in enriched:
                ymd = str(em.get("date_ymd") or "")
                if self.day_ledger.isValidYmd(ymd):
                    ev = self.messageToEvent(
                        em,
                        tid,
                        account=self.account,
                        privacy_tier=self.default_privacy_tier,
                    )
                    events_by_day.setdefault(ymd, []).append(ev)

        days_written = self._writeDayEvents(events_by_day, reset=reset)
        index_doc = self._writeIndex(snapshot_id=snapshot_id)
        return {
            "account": self.account,
            "threads_updated": threads_updated,
            "messages_added": msgs_added,
            "days_written": days_written,
            "index": index_doc,
        }

    def rebuildIndex(self) -> Dict[str, Any]:
        """Recompute all .pbl.gz daily ledgers and index.json from threads/."""
        for ymd in self.day_ledger.listDates():
            self.day_ledger.pruneDay(ymd)
        events_by_day: Dict[str, List[Dict[str, Any]]] = {}
        for doc in self.iterThreads():
            tid = str(doc.get("thread_id") or "")
            for em in doc.get("messages") or ():
                ymd = str(em.get("date_ymd") or "")
                if self.day_ledger.isValidYmd(ymd):
                    ev = self.messageToEvent(
                        em,
                        tid,
                        account=self.account,
                        privacy_tier=self.default_privacy_tier,
                    )
                    events_by_day.setdefault(ymd, []).append(ev)
        self._writeDayEvents(events_by_day, reset=True)
        return self._writeIndex()
