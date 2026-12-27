"""Tier-2 canonical PersonDirectory store, reverse index, and .pbl.gz ledger."""

import datetime
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .ContactMerger import ContactMerger
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import proto  # DayLedgerAdapter


class PersonDirectory:
    """Manages Tier-2 contacts persons, email/E.164 lookup maps, and days/."""

    STREAM_NAME = "contacts"
    EVENT_KIND = "contact_update"
    PERSONS_FILENAME = "persons.json"
    DIR_INDEX_FILENAME = "directory_index.json"
    INDEX_FILENAME = "index.json"
    BASIC_ISO_RE = re.compile(
        r"^(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})(Z)?)?$"
    )
    EXT_ISO_RE = re.compile(
        r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}):(\d{2})(?:[.,]\d+)?"
        r"(Z|[+-]\d{2}:?\d{2})?)?$"
    )

    def __init__(
        self,
        paths: Any,
        account: str,
        default_privacy_tier: str = "private",
        day_ledger: Optional[Any] = None,
        default_cc: str = ContactMerger.DEFAULT_COUNTRY_CODE,
        clock_fn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind Paths, account scope, privacy tier, and DayLedgerAdapter."""
        acct = str(account or "").strip()
        if not acct:
            raise ValueError("PersonDirectory requires a non-empty account.")
        self.paths = paths
        self.account: str = acct
        self.default_privacy_tier: str = (
            str(default_privacy_tier or "private").strip().lower() or "private"
        )
        self.default_cc: str = str(default_cc or ContactMerger.DEFAULT_COUNTRY_CODE)
        self.store_root: Path = self.paths.streamDir(self.STREAM_NAME, self.account)
        self.day_ledger: Any = (
            day_ledger
            if day_ledger is not None
            else proto.DayLedgerAdapter(
                self.store_root / "days",
                stream=self.STREAM_NAME,
                account=self.account,
            )
        )
        self._clock_fn: Callable[[], str] = clock_fn or self._defaultClock

    @staticmethod
    def _defaultClock() -> str:
        """Return current UTC ISO-8601 timestamp string."""
        return datetime.datetime.now(tz=datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    def personsPath(self) -> Path:
        """Return canonical persons.json path under store_root."""
        return self.store_root / self.PERSONS_FILENAME

    def dirIndexPath(self) -> Path:
        """Return canonical directory_index.json path under store_root."""
        return self.store_root / self.DIR_INDEX_FILENAME

    def indexPath(self) -> Path:
        """Return canonical Tier-2 index.json summary path under store_root."""
        return self.store_root / self.INDEX_FILENAME

    @classmethod
    def _parseIsoEpoch(cls, raw_ts: str) -> Tuple[str, int]:
        """Parse basic or extended ISO-8601 timestamp into (YYYY-MM-DD, ms)."""
        text = str(raw_ts or "").strip()
        if not text:
            return ("", 0)
        m_ext = cls.EXT_ISO_RE.match(text)
        if m_ext:
            y, mo, d = int(m_ext.group(1)), int(m_ext.group(2)), int(m_ext.group(3))
            hh = int(m_ext.group(4) or 0)
            mm = int(m_ext.group(5) or 0)
            ss = int(m_ext.group(6) or 0)
            tz_str = m_ext.group(7) or "Z"
            tz = cls._parseTz(tz_str)
            try:
                dt = datetime.datetime(y, mo, d, hh, mm, ss, tzinfo=tz)
            except ValueError:
                return ("", 0)
            utc_dt = dt.astimezone(datetime.timezone.utc)
            return (utc_dt.strftime("%Y-%m-%d"), int(utc_dt.timestamp() * 1000))
        m_bas = cls.BASIC_ISO_RE.match(text)
        if m_bas:
            y, mo, d = int(m_bas.group(1)), int(m_bas.group(2)), int(m_bas.group(3))
            hh = int(m_bas.group(4) or 0)
            mm = int(m_bas.group(5) or 0)
            ss = int(m_bas.group(6) or 0)
            try:
                dt = datetime.datetime(
                    y, mo, d, hh, mm, ss, tzinfo=datetime.timezone.utc
                )
            except ValueError:
                return ("", 0)
            return (dt.strftime("%Y-%m-%d"), int(dt.timestamp() * 1000))
        return ("", 0)

    @staticmethod
    def _parseTz(tz_str: str) -> datetime.timezone:
        """Convert Z or +/-HH[:]MM offset string into a datetime.timezone."""
        if not tz_str or tz_str.upper() == "Z":
            return datetime.timezone.utc
        clean = tz_str.replace(":", "")
        sign = -1 if clean.startswith("-") else 1
        hours = int(clean[1:3])
        mins = int(clean[3:5]) if len(clean) >= 5 else 0
        return datetime.timezone(datetime.timedelta(minutes=sign * (hours * 60 + mins)))

    def loadPersons(self) -> Dict[str, Dict[str, Any]]:
        """Load persisted person_id -> person mapping from persons.json."""
        p_path = self.personsPath()
        if not p_path.is_file():
            return {}
        try:
            parsed = json.loads(p_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        raw_map = parsed.get("persons") if isinstance(parsed, Mapping) else None
        if not isinstance(raw_map, Mapping):
            return {}
        return {str(k): dict(v) for k, v in raw_map.items() if isinstance(v, Mapping)}

    def loadDirIndex(self) -> Dict[str, Any]:
        """Load reverse email, E.164 phone, UID, name, and label lookup maps."""
        d_path = self.dirIndexPath()
        empty: Dict[str, Any] = {
            "schema_version": 1,
            "account": self.account,
            "emails": {},
            "phones": {},
            "uids": {},
            "names": {},
            "labels": {},
        }
        if not d_path.is_file():
            return empty
        try:
            parsed = json.loads(d_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return empty
        if not isinstance(parsed, Mapping):
            return empty
        return {
            "schema_version": int(parsed.get("schema_version") or 1),
            "account": str(parsed.get("account") or self.account),
            "emails": dict(parsed.get("emails") or {}),
            "phones": dict(parsed.get("phones") or {}),
            "uids": dict(parsed.get("uids") or {}),
            "names": {
                str(k): list(v)
                for k, v in (parsed.get("names") or {}).items()
                if isinstance(v, list)
            },
            "labels": {
                str(k): list(v)
                for k, v in (parsed.get("labels") or {}).items()
                if isinstance(v, list)
            },
        }

    def lookupPerson(self, person_id: str) -> Optional[Dict[str, Any]]:
        """Return canonical person record for person_id or None."""
        pid = str(person_id or "").strip()
        if not pid:
            return None
        return self.loadPersons().get(pid)

    def lookupEmail(self, email: str) -> Optional[Dict[str, Any]]:
        """Resolve a raw or normalized email address to its canonical person."""
        norm = ContactMerger.normEmail(email)
        if not norm:
            return None
        pid = self.loadDirIndex()["emails"].get(norm)
        return self.lookupPerson(pid) if pid else None

    def lookupPhone(
        self, phone: str, default_cc: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """Resolve a raw or E.164 phone number to its canonical person."""
        cc = self.default_cc if default_cc is None else default_cc
        e164 = ContactMerger.normPhone(phone, default_cc=cc)["e164"]
        if not e164:
            return None
        pid = self.loadDirIndex()["phones"].get(e164)
        return self.lookupPerson(pid) if pid else None

    @staticmethod
    def _personSearchBlob(person: Mapping[str, Any]) -> str:
        """Flatten searchable fields of one person into a single text string."""
        parts: List[str] = [
            str(person.get("person_id") or ""),
            str(person.get("fn") or ""),
            str(person.get("title") or ""),
            str(person.get("role") or ""),
            *(str(x) for x in person.get("alt_names", ())),
            *(str(x) for x in person.get("nicknames", ())),
            *(str(x) for x in person.get("org", ())),
            *(str(x) for x in person.get("notes", ())),
            *(str(x) for x in person.get("categories", ())),
            *(str(x) for x in person.get("labels", ())),
            *(
                str(e.get("email") or "")
                for e in person.get("emails", ())
                if isinstance(e, Mapping)
            ),
            *(
                f"{p.get('e164') or ''} {p.get('raw') or ''}"
                for p in person.get("phones", ())
                if isinstance(p, Mapping)
            ),
        ]
        return "\n".join(p for p in parts if p)

    def search(
        self,
        pattern: str,
        *,
        case_sensitive: bool = False,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Search canonical persons by regex across names, emails, phones, org."""
        flags = 0 if case_sensitive else re.IGNORECASE
        regex = re.compile(str(pattern or ""), flags)
        cap = max(1, int(limit))
        hits: List[Dict[str, Any]] = []
        persons = self.loadPersons()
        for pid in sorted(persons.keys()):
            person = persons[pid]
            if regex.search(self._personSearchBlob(person)):
                hits.append(person)
                if len(hits) >= cap:
                    break
        return hits

    @classmethod
    def personToEvent(
        cls,
        person: Mapping[str, Any],
        *,
        account: str = "",
        privacy_tier: str = "private",
        fallback_ts: str = "",
    ) -> Optional[Dict[str, Any]]:
        """Project a dated person REV or snapshot milestone into a QsEvent."""
        raw_ts = (
            str(person.get("rev") or "").strip()
            or str(person.get("last_seen") or "").strip()
            or str(fallback_ts or "").strip()
        )
        ymd, ts_ms = cls._parseIsoEpoch(raw_ts)
        if not ymd or not proto.DayLedgerAdapter.isValidYmd(ymd):
            return None
        pid = str(person.get("person_id") or "")
        emails = [
            str(e.get("email") or "")
            for e in person.get("emails", ())
            if isinstance(e, Mapping) and e.get("email")
        ]
        phones = [
            str(p.get("e164") or "")
            for p in person.get("phones", ())
            if isinstance(p, Mapping) and p.get("e164")
        ]
        photo_refs = list(person.get("photo_refs") or ())
        photo_urls = [str(u) for u in (person.get("photo_urls") or ()) if str(u)]
        labels = [str(lbl) for lbl in (person.get("labels") or ()) if str(lbl)]
        sidecar_cnt = sum(
            1
            for ref in photo_refs
            if isinstance(ref, Mapping)
            and ref.get("kind") == "sidecar"
            and ref.get("sha256")
        )
        fn = str(person.get("fn") or pid)
        eid_seed = f"{pid}|{ymd}|{raw_ts}"
        eid = f"contact_{hashlib.sha256(eid_seed.encode('utf-8')).hexdigest()[:20]}"
        payload_obj = {
            "person_id": pid,
            "emails": emails,
            "phones": phones,
            "org": list(person.get("org") or ()),
            "labels": labels,
            "photo_count": len(photo_refs),
            "sidecar_photo_count": sidecar_cnt,
            "photo_urls": photo_urls,
        }
        tags = sorted(
            {
                *(str(c) for c in person.get("categories", ()) if c),
                *labels,
            }
        )
        summary = ", ".join(p for p in [fn, *emails[:2], *phones[:2]] if p)
        return {
            "event_id": eid,
            "stream": cls.STREAM_NAME,
            "event_kind": cls.EVENT_KIND,
            "account": str(account or ""),
            "actor": emails[0] if emails else fn,
            "start_epoch_ms": ts_ms,
            "end_epoch_ms": ts_ms,
            "entity_ref": pid,
            "significance": 40,
            "privacy_tier": str(privacy_tier or "private"),
            "date_ymd": ymd,
            "title": f"Contact: {fn}",
            "text_body": summary,
            "tags": tags,
            "metrics": {
                "email_count": float(len(emails)),
                "phone_count": float(len(phones)),
                "photo_count": float(len(photo_refs)),
                "sidecar_photo_count": float(sidecar_cnt),
                "photo_url_count": float(len(photo_urls)),
            },
            "attrs": {
                "person_id": pid,
                "rev": str(person.get("rev") or ""),
            },
            "payload_json": json.dumps(
                payload_obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True
            ),
        }

    def _buildDirIndex(
        self, persons: Sequence[Mapping[str, Any]]
    ) -> Dict[str, Any]:
        """Build reverse email, E.164 phone, UID, name, and label lookup maps."""
        emails_map: Dict[str, str] = {}
        phones_map: Dict[str, str] = {}
        uids_map: Dict[str, str] = {}
        names_map: Dict[str, List[str]] = {}
        labels_map: Dict[str, List[str]] = {}
        for person in persons:
            pid = str(person.get("person_id") or "")
            if not pid:
                continue
            for entry in person.get("emails", ()):
                addr = str(entry.get("email") or "").strip().lower()
                if addr and addr not in emails_map:
                    emails_map[addr] = pid
            for entry in person.get("phones", ()):
                e164 = str(entry.get("e164") or "").strip()
                if e164 and e164 not in phones_map:
                    phones_map[e164] = pid
            for uid in person.get("uids", ()):
                u_clean = str(uid or "").strip()
                if u_clean and u_clean not in uids_map:
                    uids_map[u_clean] = pid
            for raw_name in [person.get("fn", ""), *person.get("alt_names", ())]:
                norm_n = ContactMerger.normName(str(raw_name or ""))
                if norm_n:
                    bucket = names_map.setdefault(norm_n, [])
                    if pid not in bucket:
                        bucket.append(pid)
            for raw_lbl in person.get("labels", ()):
                lbl = str(raw_lbl or "").strip()
                if lbl:
                    bucket = labels_map.setdefault(lbl, [])
                    if pid not in bucket:
                        bucket.append(pid)
        return {
            "schema_version": 1,
            "account": self.account,
            "emails": dict(sorted(emails_map.items())),
            "phones": dict(sorted(phones_map.items())),
            "uids": dict(sorted(uids_map.items())),
            "names": {k: sorted(v) for k, v in sorted(names_map.items())},
            "labels": {k: sorted(v) for k, v in sorted(labels_map.items())},
        }

    def _writeDayEvents(
        self,
        persons: Sequence[Mapping[str, Any]],
        *,
        fallback_ts: str,
        reset: bool,
    ) -> int:
        """Persist dated contact milestone events into .pbl.gz day ledgers."""
        if reset:
            for ymd in self.day_ledger.listDates():
                self.day_ledger.pruneDay(ymd)
        by_day: Dict[str, List[Dict[str, Any]]] = {}
        for person in persons:
            ev = self.personToEvent(
                person,
                account=self.account,
                privacy_tier=self.default_privacy_tier,
                fallback_ts=fallback_ts,
            )
            if ev is not None:
                by_day.setdefault(ev["date_ymd"], []).append(ev)
        written = 0
        for ymd, new_evs in sorted(by_day.items()):
            merged: Dict[str, Dict[str, Any]] = {}
            if not reset:
                for prev in self.day_ledger.loadDay(ymd, as_day_record=False):
                    eid = str(prev.get("event_id") or "")
                    if eid:
                        merged[eid] = dict(prev)
            for ev in new_evs:
                merged[ev["event_id"]] = ev
            ordered = sorted(
                merged.values(),
                key=lambda e: (int(e.get("start_epoch_ms") or 0), str(e["event_id"])),
            )
            self.day_ledger.writeDay(
                ymd, ordered, fmt=proto.DayLedgerAdapter.FMT_PBL_GZ
            )
            written += 1
        return written

    def _clearFiles(self) -> None:
        """Remove persisted Tier-2 JSON and day ledger files without rmtree."""
        for ymd in self.day_ledger.listDates():
            self.day_ledger.pruneDay(ymd)
        for fp in (self.personsPath(), self.dirIndexPath(), self.indexPath()):
            if fp.is_file():
                fp.unlink()

    def _summarizeDirectory(
        self,
        persons: Sequence[Mapping[str, Any]],
        dir_index: Mapping[str, Any],
        snaps: Sequence[str],
        updated_at: str = "",
    ) -> Dict[str, Any]:
        """Compute canonical Tier-2 summary counts including sidecars and labels."""
        sidecar_cnt = 0
        photo_cnt = 0
        photo_url_cnt = 0
        label_counts: Dict[str, int] = {}
        for p in persons:
            refs = p.get("photo_refs") or ()
            photo_cnt += len(refs)
            for ref in refs:
                if (
                    isinstance(ref, Mapping)
                    and ref.get("kind") == "sidecar"
                    and ref.get("sha256")
                ):
                    sidecar_cnt += 1
            photo_url_cnt += len(p.get("photo_urls") or ())
            for raw_lbl in p.get("labels") or ():
                lbl = str(raw_lbl or "").strip()
                if lbl:
                    label_counts[lbl] = label_counts.get(lbl, 0) + 1
        out: Dict[str, Any] = {
            "schema_version": 1,
            "stream": self.STREAM_NAME,
            "account": self.account,
            "person_count": len(persons),
            "email_index_count": len(dir_index.get("emails") or ()),
            "phone_index_count": len(dir_index.get("phones") or ()),
            "uid_index_count": len(dir_index.get("uids") or ()),
            "photo_count": photo_cnt,
            "sidecar_photo_count": sidecar_cnt,
            "photo_url_count": photo_url_cnt,
            "label_count": len(label_counts),
            "labels": dict(sorted(label_counts.items())),
            "day_count": self.day_ledger.countDays(),
            "ingested_snapshots": list(snaps),
        }
        if updated_at:
            out["updated_at"] = updated_at
        return out

    def upsertContacts(
        self,
        cards: Sequence[Mapping[str, Any]],
        *,
        snapshot_id: str = "",
        seen_at: str = "",
        write_ledger: bool = True,
        reset: bool = False,
    ) -> Dict[str, Any]:
        """Union-merge contacts into persons.json, directory_index.json, and days."""
        if reset:
            self._clearFiles()
        existing = [] if reset else list(self.loadPersons().values())
        eff_seen = str(seen_at or "").strip() or self._clock_fn()
        merged_list = ContactMerger.mergeAll(
            cards,
            existing=existing,
            default_cc=self.default_cc,
            seen_at=eff_seen,
            snapshot_id=snapshot_id,
        )
        persons_map = {p["person_id"]: p for p in merged_list}
        dir_index = self._buildDirIndex(merged_list)
        workspace.AtomicFileWriter.writeJsonAtomic(
            self.personsPath(),
            {
                "schema_version": 1,
                "account": self.account,
                "updated_at": eff_seen,
                "person_count": len(persons_map),
                "persons": persons_map,
            },
            sort_keys=True,
        )
        workspace.AtomicFileWriter.writeJsonAtomic(
            self.dirIndexPath(), dir_index, sort_keys=True
        )
        days_written = (
            self._writeDayEvents(merged_list, fallback_ts=eff_seen, reset=reset)
            if write_ledger
            else 0
        )
        snaps: Set[str] = {str(snapshot_id)} if snapshot_id else set()
        for p in merged_list:
            for prov in p.get("provenance", ()):
                sid = str(prov.get("snapshot_id") or "").strip()
                if sid:
                    snaps.add(sid)
        summary = self._summarizeDirectory(
            merged_list, dir_index, sorted(snaps), updated_at=eff_seen
        )
        workspace.AtomicFileWriter.writeJsonAtomic(
            self.indexPath(), summary, sort_keys=True
        )
        return {
            "account": self.account,
            "person_count": len(persons_map),
            "email_index_count": len(dir_index["emails"]),
            "phone_index_count": len(dir_index["phones"]),
            "sidecar_photo_count": summary["sidecar_photo_count"],
            "photo_url_count": summary["photo_url_count"],
            "label_count": summary["label_count"],
            "days_written": days_written,
            "index": summary,
        }

    def stats(self) -> Dict[str, Any]:
        """Return persisted Tier-2 PersonDirectory counts and snapshot metadata."""
        idx_p = self.indexPath()
        if idx_p.is_file():
            try:
                parsed = json.loads(idx_p.read_text(encoding="utf-8"))
                if isinstance(parsed, Mapping):
                    return dict(parsed)
            except (OSError, ValueError):
                pass
        persons = list(self.loadPersons().values())
        dir_idx = self.loadDirIndex()
        return self._summarizeDirectory(persons, dir_idx, [])
