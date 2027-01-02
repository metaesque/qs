"""Tier-2 versioned entity, revision-diff, and daily ledger store."""

import datetime
import difflib
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from mxy import qs  # Paths
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import proto  # DayLedgerAdapter


class ConfigStore:
    """Persists Tier-2 gemini_config entities, prompt diffs, and day ledgers."""

    STREAM_NAME = "gemini_config"
    SCHEMA_VERSION = 1
    _SNAP_DATE_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})")
    _ISO_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})")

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
    def _utcNowIso() -> str:
        """Return current UTC timestamp formatted as YYYY-MM-DDTHH:MM:SSZ."""
        return datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    def entitiesPath(self) -> Path:
        """Return Tier-2 entities.json path inside store_root."""
        return self.store_root / "entities.json"

    def revisionsPath(self) -> Path:
        """Return Tier-2 revisions.jsonl path inside store_root."""
        return self.store_root / "revisions.jsonl"

    def daysDir(self) -> Path:
        """Return Tier-2 days/ directory for QsEvent daily ledgers."""
        return self.store_root / "days"

    def indexPath(self) -> Path:
        """Return Tier-2 index.json catalog path inside store_root."""
        return self.store_root / "index.json"

    def _dayAdapter(self) -> Any:
        """Return DayLedgerAdapter bound to daysDir()."""
        return proto.DayLedgerAdapter(
            self.daysDir(), stream=self.STREAM_NAME, account=self.account
        )

    def loadEntities(self) -> Dict[str, Dict[str, Any]]:
        """Load persisted entity map keyed by entity_id from entities.json."""
        ep = self.entitiesPath()
        if not ep.is_file():
            return {}
        raw = json.loads(ep.read_text(encoding="utf-8"))
        if isinstance(raw, Mapping) and isinstance(raw.get("entities"), Mapping):
            return {str(k): dict(v) for k, v in raw["entities"].items()}
        return {}

    def loadRevisions(self) -> List[Dict[str, Any]]:
        """Load chronological entity revision records from revisions.jsonl."""
        rp = self.revisionsPath()
        if not rp.is_file():
            return []
        rows: List[Dict[str, Any]] = []
        for ln in rp.read_text(encoding="utf-8").splitlines():
            s = ln.strip()
            if s:
                rows.append(json.loads(s))
        return rows

    def loadIndex(self) -> Optional[Dict[str, Any]]:
        """Load index.json summary manifest if present, else return None."""
        ip = self.indexPath()
        if not ip.is_file():
            return None
        parsed = json.loads(ip.read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, dict) else None

    @staticmethod
    def diffText(
        old_text: str,
        new_text: str,
        *,
        from_label: str = "prev",
        to_label: str = "curr",
    ) -> str:
        """Compute deterministic unified line diff between two instruction texts."""
        old_lines = (old_text or "").replace("\r\n", "\n").splitlines()
        new_lines = (new_text or "").replace("\r\n", "\n").splitlines()
        diff_lines = list(
            difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile=from_label,
                tofile=to_label,
                lineterm="",
            )
        )
        return "\n".join(diff_lines)

    @classmethod
    def _resolveDate(
        cls, entity: Mapping[str, Any], snapshot_id: str, recorded_at: str
    ) -> Tuple[str, str, float]:
        """Resolve (date_ymd, timestamp_utc, timestamp_epoch) for a revision."""
        for cand in (str(entity.get("updated_at") or ""), recorded_at):
            m = cls._ISO_DATE_RE.match(cand.strip())
            if m:
                ymd = m.group(1)
                ts_iso = cand.strip()
                try:
                    dt = datetime.datetime.fromisoformat(
                        ts_iso.replace("Z", "+00:00")
                    )
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=datetime.timezone.utc)
                    return ymd, dt.strftime("%Y-%m-%dT%H:%M:%SZ"), dt.timestamp()
                except ValueError:
                    pass
        sm = cls._SNAP_DATE_RE.match(str(snapshot_id or "").strip())
        if sm:
            ymd = f"{sm.group(1)}-{sm.group(2)}-{sm.group(3)}"
            dt = datetime.datetime(
                int(sm.group(1)),
                int(sm.group(2)),
                int(sm.group(3)),
                tzinfo=datetime.timezone.utc,
            )
            return ymd, dt.strftime("%Y-%m-%dT%H:%M:%SZ"), dt.timestamp()
        now = datetime.datetime.now(datetime.timezone.utc)
        return now.strftime("%Y-%m-%d"), now.strftime("%Y-%m-%dT%H:%M:%SZ"), now.timestamp()

    @classmethod
    def entityToEvent(
        cls,
        entity: Mapping[str, Any],
        account: str,
        snapshot_id: str,
        action: str,
        recorded_at: str = "",
        memory_ref: str = "",
    ) -> Dict[str, Any]:
        """Convert one config entity revision into a canonical QsEvent record."""
        ymd, ts_utc, ts_epoch = cls._resolveDate(entity, snapshot_id, recorded_at)
        eid = str(entity.get("entity_id") or "")
        sha = str(entity.get("content_sha256") or "")
        ev_seed = f"{account}|{snapshot_id}|{eid}|{action}|{sha}"
        ev_id = "gcfg_" + hashlib.sha256(ev_seed.encode("utf-8")).hexdigest()[:16]
        kind = str(entity.get("kind") or "gem")
        name = str(entity.get("name") or eid)
        body = str(entity.get("instructions") or entity.get("prompt") or "")
        return {
            "event_id": ev_id,
            "stream": cls.STREAM_NAME,
            "account": account,
            "scope": account,
            "date_ymd": ymd,
            "timestamp_utc": ts_utc,
            "timestamp_epoch": ts_epoch,
            "event_type": f"gemini_config_{action}",
            "title": f"{kind}: {name}",
            "text_body": body,
            "entity_ref": eid,
            "privacy_tier": "personal",
            "attrs": {
                "kind": kind,
                "action": action,
                "snapshot_id": snapshot_id,
                "content_sha256": sha,
                "source_rel": str(entity.get("source_rel") or ""),
                "memory_ref": memory_ref,
            },
        }

    def _memoryRef(self, entity_id: str, snapshot_id: str) -> Dict[str, str]:
        """Build qs/data/memory provenance link metadata for one entity revision."""
        return {
            "memories_rel": self.paths.lexicalRel(self.paths.memoriesPath()),
            "source_ref": f"gemini_config:{self.account}:{entity_id}@{snapshot_id}",
        }

    def _writeDayEvents(self, new_events: Sequence[Mapping[str, Any]]) -> int:
        """Merge new QsEvent records into per-day .pbl.gz ledgers."""
        if not new_events:
            return 0
        by_ymd: Dict[str, List[Dict[str, Any]]] = {}
        for ev in new_events:
            ymd = str(ev.get("date_ymd") or "")
            if ymd:
                by_ymd.setdefault(ymd, []).append(dict(ev))
        adapter = self._dayAdapter()
        written = 0
        for ymd, inc in sorted(by_ymd.items()):
            existing = adapter.loadDay(ymd, as_day_record=True)
            merged: Dict[str, Dict[str, Any]] = {
                str(r.get("event_id") or ""): dict(r)
                for r in existing
                if r.get("event_id")
            }
            for ev in inc:
                merged[str(ev["event_id"])] = ev
            ordered = sorted(
                merged.values(),
                key=lambda r: (
                    float(r.get("timestamp_epoch") or 0.0),
                    str(r.get("event_id") or ""),
                ),
            )
            adapter.writeDay(ymd, ordered, fmt="pbl.gz")
            written += 1
        return written

    def _buildRevision(
        self,
        ent: Mapping[str, Any],
        *,
        snapshot_id: str,
        recorded_at: str,
        action: str,
        prev_sha: str,
        old_instr: str,
        from_label: str,
        mem_link: Mapping[str, str],
    ) -> Dict[str, Any]:
        """Construct one revision-diff record for revisions.jsonl."""
        new_instr = str(ent.get("instructions") or ent.get("prompt") or "")
        return {
            "entity_id": str(ent.get("entity_id") or ""),
            "kind": str(ent.get("kind") or "gem"),
            "name": str(ent.get("name") or ent.get("entity_id") or ""),
            "snapshot_id": snapshot_id,
            "recorded_at": recorded_at,
            "action": action,
            "prev_sha256": prev_sha,
            "content_sha256": str(ent.get("content_sha256") or ""),
            "diff_unified": self.diffText(
                old_instr, new_instr, from_label=from_label, to_label=snapshot_id
            ),
            "memory_provenance": dict(mem_link),
        }

    def _applyEntity(
        self,
        raw_ent: Mapping[str, Any],
        cur_entities: Dict[str, Dict[str, Any]],
        revisions: List[Dict[str, Any]],
        new_events: List[Dict[str, Any]],
        snapshot_id: str,
        ts_now: str,
    ) -> str:
        """Merge one entity into cur_entities and record revision/event if changed."""
        ent = dict(raw_ent)
        eid = str(ent.get("entity_id") or "").strip()
        if not eid:
            return "skip"
        mem_link = self._memoryRef(eid, snapshot_id)
        ent["memory_provenance"] = mem_link
        ent["last_snapshot_id"] = snapshot_id
        prev = cur_entities.get(eid)
        new_sha = str(ent.get("content_sha256") or "")
        if prev is None:
            ent["first_snapshot_id"] = snapshot_id
            ent["revision_count"] = 1
            cur_entities[eid] = ent
            revisions.append(
                self._buildRevision(
                    ent,
                    snapshot_id=snapshot_id,
                    recorded_at=ts_now,
                    action="created",
                    prev_sha="",
                    old_instr="",
                    from_label="none",
                    mem_link=mem_link,
                )
            )
            new_events.append(
                self.entityToEvent(
                    ent, self.account, snapshot_id, "created",
                    recorded_at=ts_now, memory_ref=mem_link["source_ref"],
                )
            )
            return "created"
        if str(prev.get("content_sha256") or "") == new_sha:
            return "unchanged"
        ent["first_snapshot_id"] = str(prev.get("first_snapshot_id") or snapshot_id)
        ent["revision_count"] = int(prev.get("revision_count") or 1) + 1
        cur_entities[eid] = ent
        revisions.append(
            self._buildRevision(
                ent,
                snapshot_id=snapshot_id,
                recorded_at=ts_now,
                action="updated",
                prev_sha=str(prev.get("content_sha256") or ""),
                old_instr=str(prev.get("instructions") or prev.get("prompt") or ""),
                from_label=str(prev.get("last_snapshot_id") or "prev"),
                mem_link=mem_link,
            )
        )
        new_events.append(
            self.entityToEvent(
                ent, self.account, snapshot_id, "updated",
                recorded_at=ts_now, memory_ref=mem_link["source_ref"],
            )
        )
        return "updated"

    def _persistSnapshot(
        self,
        cur_entities: Mapping[str, Dict[str, Any]],
        revisions: Sequence[Mapping[str, Any]],
        snaps: Set[str],
        ts_now: str,
    ) -> Dict[str, Any]:
        """Atomically write entities.json, revisions.jsonl, and index.json."""
        writer = workspace.AtomicFileWriter
        writer.write_json_atomic(
            self.entitiesPath(),
            {
                "schema_version": self.SCHEMA_VERSION,
                "stream": self.STREAM_NAME,
                "account": self.account,
                "updated_at": ts_now,
                "entities": dict(sorted(cur_entities.items())),
            },
        )
        rev_lines = [
            json.dumps(r, ensure_ascii=False, separators=(",", ":"))
            for r in revisions
        ]
        writer.write_text_atomic(
            self.revisionsPath(),
            ("\n".join(rev_lines) + "\n") if rev_lines else "",
        )
        by_kind: Dict[str, int] = {}
        for ent in cur_entities.values():
            k = str(ent.get("kind") or "unknown")
            by_kind[k] = by_kind.get(k, 0) + 1
        index_doc = {
            "schema_version": self.SCHEMA_VERSION,
            "stream": self.STREAM_NAME,
            "account": self.account,
            "updated_at": ts_now,
            "ingested_snapshots": sorted(snaps),
            "totals": {
                "entity_count": len(cur_entities),
                "revision_count": len(revisions),
                "day_count": self._dayAdapter().countDays(),
                "by_kind": dict(sorted(by_kind.items())),
            },
        }
        writer.write_json_atomic(self.indexPath(), index_doc)
        return index_doc

    def upsertSnapshot(
        self,
        snapshot_id: str,
        entities: Sequence[Mapping[str, Any]],
        *,
        recorded_at: str = "",
    ) -> Dict[str, Any]:
        """Upsert parsed entities, append unified diffs, and update day ledgers."""
        ts_now = recorded_at or self._utcNowIso()
        self.store_root.mkdir(parents=True, exist_ok=True)
        cur_entities = self.loadEntities()
        revisions = self.loadRevisions()
        prev_idx = self.loadIndex()
        snaps: Set[str] = set((prev_idx or {}).get("ingested_snapshots") or ())
        if snapshot_id:
            snaps.add(str(snapshot_id))

        counts = {"created": 0, "updated": 0, "unchanged": 0}
        new_events: List[Dict[str, Any]] = []
        for raw_ent in entities:
            status = self._applyEntity(
                raw_ent, cur_entities, revisions, new_events, snapshot_id, ts_now
            )
            if status in counts:
                counts[status] += 1

        days_written = self._writeDayEvents(new_events)
        index_doc = self._persistSnapshot(cur_entities, revisions, snaps, ts_now)
        return {
            "account": self.account,
            "snapshot_id": snapshot_id,
            "created": counts["created"],
            "updated": counts["updated"],
            "unchanged": counts["unchanged"],
            "days_written": days_written,
            "totals": index_doc["totals"],
            "output_rel_paths": [
                self.paths.lexicalRel(self.entitiesPath()),
                self.paths.lexicalRel(self.revisionsPath()),
                self.paths.lexicalRel(self.indexPath()),
            ],
        }

    def diffEntity(self, entity_id: str) -> List[Dict[str, Any]]:
        """Return chronological revision records with unified diffs for entity_id."""
        target = str(entity_id or "").strip()
        return [r for r in self.loadRevisions() if r.get("entity_id") == target]

    def stats(self) -> Dict[str, Any]:
        """Return Tier-2 gemini_config summary statistics for this account."""
        idx = self.loadIndex()
        if idx is not None:
            return {
                "account": self.account,
                "ingested_snapshots": list(idx.get("ingested_snapshots") or ()),
                **(idx.get("totals") or {}),
            }
        return {
            "account": self.account,
            "ingested_snapshots": [],
            "entity_count": 0,
            "revision_count": 0,
            "day_count": 0,
            "by_kind": {},
        }
