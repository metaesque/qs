"""Logical-vs-content Takeout identity tracker and upstream mutation ledger."""

import datetime
import difflib
import hashlib
import html
import json
import math
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from mxy import qs  # Paths
from mxy.core import workspace  # AtomicFileWriter
from mxy.qs import takeout  # HtmlConverter

_LT = "\x3c"
_GT = "\x3e"
_AtomicWriter = getattr(
    workspace.AtomicFileWriter,
    "AtomicFileWriter",
    workspace.AtomicFileWriter,
)


class MutationDetector:
    """Separates logical Takeout record identity from content SHA-256 payloads."""

    INDEX_FILENAME = "logical_index.json"
    MUTATIONS_FILENAME = "upstream_mutations.jsonl"
    BUCKET_SEC = 1.5
    PREFIX_CHARS = 160
    DIFF_MAX_CHARS = 1200
    EXCERPT_MAX_CHARS = 800

    _TZ_OFFSETS = {
        "UTC": 0,
        "GMT": 0,
        "EST": -5 * 60,
        "EDT": -4 * 60,
        "CST": -6 * 60,
        "CDT": -5 * 60,
        "MST": -7 * 60,
        "MDT": -6 * 60,
        "PST": -8 * 60,
        "PDT": -7 * 60,
        "AKST": -9 * 60,
        "AKDT": -8 * 60,
        "HST": -10 * 60,
    }
    _CHAT_ID_RE = re.compile(
        r"gemini\.google\.com/(?:u/\d+/)?app/([A-Za-z0-9_-]+)", re.IGNORECASE
    )
    _HTML_TS_RE = re.compile(
        r"((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2},\s+"
        r"\d{4},\s+\d{1,2}:\d{2}:\d{2}(?:[\s\xa0\u202f]*[AP]M)?\s+"
        r"(?:(?:UTC|GMT)[+-]\d{1,2}(?::?\d{2})?|[A-Z]{2,5}))"
    )
    _OFFSET_TZ_RE = re.compile(
        r"^(?:UTC|GMT)([+-])(\d{1,2})(?::?(\d{2}))?$", re.IGNORECASE
    )
    _BR_RE = re.compile(_LT + r"br\s*/?" + _GT, re.IGNORECASE)
    _TAG_RE = re.compile(_LT + r"[^\x3e]+" + _GT)
    _HREF_RE = re.compile(
        _LT + r'a\b[^\x3e]*?\bhref="([^"]*)"[^\x3e]*' + _GT, re.IGNORECASE
    )
    _PROMPTED_RE = re.compile(r"^Prompted(?:[\s\xa0\u202f]+|$)", re.IGNORECASE)
    _REDACT_LINE_RE = re.compile(r"^\s*(?:[-*+]|\d+\.)?\s*\.\s*$")
    _FENCE_RE = re.compile(r"`{3,}[^\n]*\n.*?\n`{3,}", re.DOTALL)

    def __init__(
        self,
        root_dir: str | Path,
        stream: Optional[str] = None,
        clock_fn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind stream_cas root directory, stream slug, and optional UTC clock."""
        self.root_dir: Path = Path(root_dir).expanduser().resolve()
        self.stream: str = str(stream or qs.Paths.STREAM_GEMINI).strip().lower()
        self._clock_fn: Callable[[], str] = clock_fn or (
            lambda: datetime.datetime.now(datetime.timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            )
        )
        self._entries: Dict[str, Dict[str, Any]] = {}
        self._bucket_map: Dict[Tuple[str, str, int, str], str] = {}
        self._upgrades: int = 0
        self._mutations: int = 0
        self._loadIndex()

    def indexPath(self) -> Path:
        """Return atomic logical_index.json path under root_dir."""
        return self.root_dir / self.INDEX_FILENAME

    def mutationsPath(self) -> Path:
        """Return append-only upstream_mutations.jsonl path under root_dir."""
        return self.root_dir / self.MUTATIONS_FILENAME

    def _loadIndex(self) -> None:
        """Hydrate logical_index.json and bucket lookup map if present."""
        idx_p = self.indexPath()
        if not idx_p.is_file():
            return
        raw = json.loads(idx_p.read_text(encoding="utf-8"))
        entries = raw.get("entries") if isinstance(raw, Mapping) else None
        if not isinstance(entries, Mapping):
            return
        self._upgrades = int(raw.get("format_upgrades") or 0)
        self._mutations = int(raw.get("mutations_recorded") or 0)
        for lid, entry in entries.items():
            if not isinstance(entry, Mapping):
                continue
            item = dict(entry)
            self._entries[str(lid)] = item
            b_key = self._bucketKeyFromEntry(item)
            if b_key is not None:
                self._bucket_map[b_key] = str(lid)

    @staticmethod
    def _bucketKeyFromEntry(
        entry: Mapping[str, Any]
    ) -> Optional[Tuple[str, str, int, str]]:
        """Build adjacent-bucket lookup tuple from an index entry."""
        if entry.get("bucket") is None:
            return None
        return (
            str(entry.get("kind") or "turn"),
            str(entry.get("chat_id") or ""),
            int(entry["bucket"]),
            str(entry.get("prompt_hash16") or ""),
        )

    @classmethod
    def _resolveTz(cls, token: str) -> datetime.timezone:
        """Map a Takeout timezone abbreviation or UTC/GMT offset to tzinfo."""
        up = str(token or "").strip().upper()
        if up in cls._TZ_OFFSETS:
            return datetime.timezone(datetime.timedelta(minutes=cls._TZ_OFFSETS[up]))
        m = cls._OFFSET_TZ_RE.match(up)
        if m:
            sign = 1 if m.group(1) == "+" else -1
            mins = int(m.group(2)) * 60 + int(m.group(3) or 0)
            return datetime.timezone(datetime.timedelta(minutes=sign * mins))
        return datetime.timezone.utc

    @classmethod
    def _parseTs(cls, raw_ts: str) -> Tuple[float, str]:
        """Parse ISO-8601 UTC or localized Takeout timestamp to (epoch, utc_iso)."""
        cleaned = (
            str(raw_ts or "")
            .replace("\u202f", " ")
            .replace("\xa0", " ")
            .strip()
        )
        if not cleaned:
            return 0.0, ""
        if re.match(r"^\d{4}-\d{2}-\d{2}T", cleaned):
            iso_norm = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
            dt = datetime.datetime.fromisoformat(iso_norm).astimezone(
                datetime.timezone.utc
            )
            return dt.timestamp(), dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

        parts = cleaned.rsplit(" ", 1)
        if len(parts) != 2:
            return 0.0, ""
        ts_body, tz_tok = parts[0].strip(), parts[1].strip()
        tzinfo = cls._resolveTz(tz_tok)
        for fmt in ("%b %d, %Y, %I:%M:%S %p", "%b %d, %Y, %H:%M:%S"):
            try:
                naive = datetime.datetime.strptime(ts_body, fmt)
                dt = naive.replace(tzinfo=tzinfo).astimezone(datetime.timezone.utc)
                return dt.timestamp(), dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                continue
        return 0.0, ""

    @classmethod
    def _normText(cls, raw: str, max_chars: Optional[int] = None) -> str:
        """Normalize prose for cross-format identity and semantic comparison."""
        text = (
            html.unescape(str(raw or ""))
            .replace("\r\n", "\n")
            .replace("\xa0", " ")
            .replace("\u202f", " ")
            .replace("\u2003", " ")
        )
        collapsed = " ".join(text.split()).strip().lower()
        return collapsed[:max_chars] if max_chars is not None else collapsed

    @classmethod
    def _hasRedaction(cls, response_md: str) -> bool:
        """Return True when response prose contains standalone-dot redactions."""
        no_code = cls._FENCE_RE.sub("", str(response_md or ""))
        for line in no_code.splitlines():
            if cls._REDACT_LINE_RE.match(line):
                return True
        return False

    @classmethod
    def _extractFields(cls, cell: Any) -> Dict[str, Any]:
        """Normalize HTML or JSON ActivityCell or dict into common comparison fields."""
        if isinstance(cell, Mapping):
            fmt = str(cell.get("source_format") or "html").lower()
            sha = str(cell.get("cell_sha256") or "").strip().lower()
            urls = list(cell.get("details_urls") or ())
            body_html = str(cell.get("body_html") or "")
            j_title = str(cell.get("json_title") or "")
            j_time = str(cell.get("json_time") or "")
            j_safe = list(cell.get("json_safe_html_items") or ())
            j_atts = list(cell.get("json_attached_files") or ())
            header = str(cell.get("header_title") or "")
        else:
            fmt = str(getattr(cell, "source_format", "html") or "html").lower()
            sha = str(getattr(cell, "cell_sha256", "") or "").strip().lower()
            urls = list(getattr(cell, "details_urls", ()) or ())
            body_html = str(getattr(cell, "body_html", "") or "")
            j_title = str(getattr(cell, "json_title", "") or "")
            j_time = str(getattr(cell, "json_time", "") or "")
            j_safe = list(getattr(cell, "json_safe_html_items", ()) or ())
            j_atts = list(getattr(cell, "json_attached_files", ()) or ())
            header = str(getattr(cell, "header_title", "") or "")

        chat_id = ""
        for u in urls:
            m = cls._CHAT_ID_RE.search(str(u))
            if m:
                chat_id = m.group(1).lower()
                break

        if fmt == "json":
            epoch, utc_ts = cls._parseTs(j_time)
            is_prompted = bool(cls._PROMPTED_RE.match(j_title))
            prompt_raw = (
                cls._PROMPTED_RE.sub("", j_title, count=1).strip()
                if is_prompted
                else j_title.strip()
            )
            resp_parts = [
                takeout.HtmlConverter.htmlToMd(seg) for seg in j_safe if seg
            ]
            resp_md = "\n\n".join(p for p in resp_parts if p).strip()
            atts = sorted({str(a).strip() for a in j_atts if str(a).strip()})
            return {
                "sha": sha,
                "fmt": fmt,
                "chat_id": chat_id,
                "epoch": epoch,
                "utc_ts": utc_ts,
                "is_prompted": is_prompted,
                "prompt_text": prompt_raw or header,
                "response_text": resp_md,
                "attachments": atts,
            }

        m_ts = cls._HTML_TS_RE.search(body_html)
        if m_ts:
            epoch, utc_ts = cls._parseTs(m_ts.group(1))
            before_ts = body_html[: m_ts.start()]
            after_ts = body_html[m_ts.end() :]
        else:
            epoch, utc_ts = 0.0, ""
            before_ts, after_ts = body_html, ""

        before_plain = cls._TAG_RE.sub(
            " ", cls._BR_RE.sub("\n", before_ts)
        )
        before_plain = html.unescape(before_plain).strip()
        is_prompted = bool(cls._PROMPTED_RE.match(before_plain))
        prompt_raw = (
            cls._PROMPTED_RE.sub("", before_plain, count=1).strip()
            if is_prompted
            else before_plain
        )
        prompt_lines = [
            ln.strip()
            for ln in prompt_raw.splitlines()
            if ln.strip()
            and not ln.strip().startswith("- ")
            and not re.match(r"^Attached \d+ files?\.$", ln.strip(), re.I)
            and not re.match(r"^\d+ generated ", ln.strip(), re.I)
        ]
        prompt_clean = "\n".join(prompt_lines) if prompt_lines else (prompt_raw or header)
        resp_md = takeout.HtmlConverter.htmlToMd(after_ts).strip()
        atts = sorted(
            {html.unescape(h).strip() for h in cls._HREF_RE.findall(before_ts) if h.strip()}
        )
        return {
            "sha": sha,
            "fmt": fmt,
            "chat_id": chat_id,
            "epoch": epoch,
            "utc_ts": utc_ts,
            "is_prompted": is_prompted,
            "prompt_text": prompt_clean,
            "response_text": resp_md,
            "attachments": atts,
        }

    @classmethod
    def extractIdentity(
        cls, cell: Any, stream: Optional[str] = None
    ) -> Dict[str, Any]:
        """Compute logical_id, 1.5s UTC bucket, and semantic digests for cell."""
        f = cls._extractFields(cell)
        norm_stream = str(stream or qs.Paths.STREAM_GEMINI).strip().lower()
        bucket = math.floor(f["epoch"] / cls.BUCKET_SEC) if f["epoch"] > 0 else 0
        p_norm = cls._normText(f["prompt_text"])
        r_norm = cls._normText(f["response_text"])
        prefix_norm = p_norm[: cls.PREFIX_CHARS]
        p_hash16 = hashlib.sha256(prefix_norm.encode("utf-8")).hexdigest()[:16]
        kind = "turn" if f["is_prompted"] else "event"
        scope = f["chat_id"] or ("nochat" if kind == "turn" else "event")
        logical_id = f"{norm_stream}:{kind}:{scope}:{bucket}:{p_hash16}"

        p_sha = hashlib.sha256(p_norm.encode("utf-8")).hexdigest()
        r_sha = hashlib.sha256(r_norm.encode("utf-8")).hexdigest()
        a_sha = hashlib.sha256(
            "|".join(f["attachments"]).encode("utf-8")
        ).hexdigest()
        sem_sha = hashlib.sha256(
            f"{p_sha}\x1f{r_sha}\x1f{a_sha}".encode("utf-8")
        ).hexdigest()
        return {
            "logical_id": logical_id,
            "content_sha256": f["sha"],
            "source_format": f["fmt"],
            "kind": kind,
            "chat_id": f["chat_id"],
            "utc_epoch": f["epoch"],
            "utc_ts": f["utc_ts"],
            "bucket": bucket,
            "prompt_hash16": p_hash16,
            "prompt_norm_sha": p_sha,
            "response_norm_sha": r_sha,
            "attachments_sha": a_sha,
            "semantic_sha": sem_sha,
            "prompt_text": f["prompt_text"],
            "response_text": f["response_text"],
            "prompt_chars": len(p_norm),
            "response_chars": len(r_norm),
            "has_redaction": cls._hasRedaction(f["response_text"]),
        }

    def _findMatchingLogical(self, ident: Mapping[str, Any]) -> Optional[str]:
        """Resolve exact logical_id or +/-1 adjacent 1.5s bucket match."""
        lid = str(ident["logical_id"])
        if lid in self._entries:
            return lid
        epoch = float(ident["utc_epoch"])
        bucket = int(ident["bucket"])
        for delta in (0, -1, 1):
            key = (
                str(ident["kind"]),
                str(ident["chat_id"]),
                bucket + delta,
                str(ident["prompt_hash16"]),
            )
            cand_lid = self._bucket_map.get(key)
            if cand_lid is None:
                continue
            cand = self._entries.get(cand_lid)
            if cand is None:
                continue
            prev_epoch = float(cand.get("utc_epoch") or 0.0)
            if epoch == 0.0 or prev_epoch == 0.0 or abs(epoch - prev_epoch) <= self.BUCKET_SEC:
                return cand_lid
        return None

    @classmethod
    def _classifyMutation(
        cls, entry: Mapping[str, Any], ident: Mapping[str, Any]
    ) -> str:
        """Classify genuine upstream mutation into redaction or edit kind."""
        if ident["has_redaction"] and not bool(entry.get("has_redaction")):
            return "citation_redaction"
        if ident["response_norm_sha"] != entry.get("response_norm_sha"):
            if (
                int(entry.get("response_chars") or 0) >= 40
                and ident["response_chars"] <= int(entry["response_chars"]) // 2
                and ident["has_redaction"]
            ):
                return "citation_redaction"
            return "response_edit"
        if ident["prompt_norm_sha"] != entry.get("prompt_norm_sha"):
            return "prompt_edit"
        if ident["attachments_sha"] != entry.get("attachments_sha"):
            return "attachment_edit"
        return "content_edit"

    @classmethod
    def _buildDiffExcerpt(
        cls,
        prev_text: str,
        curr_text: str,
        prev_label: str,
        curr_label: str,
    ) -> str:
        """Build a bounded unified diff excerpt between previous and current text."""
        diff_lines = list(
            difflib.unified_diff(
                str(prev_text or "").splitlines(),
                str(curr_text or "").splitlines(),
                fromfile=prev_label,
                tofile=curr_label,
                lineterm="",
                n=2,
            )
        )
        joined = "\n".join(diff_lines)
        if len(joined) > cls.DIFF_MAX_CHARS:
            return joined[: cls.DIFF_MAX_CHARS - 14] + "\n...[truncated]"
        return joined

    def _appendMutation(self, mut_rec: Mapping[str, Any]) -> None:
        """Append one mutation JSONL record to upstream_mutations.jsonl."""
        mut_p = self.mutationsPath()
        mut_p.parent.mkdir(parents=True, exist_ok=True)
        line = (
            json.dumps(dict(mut_rec), ensure_ascii=False, separators=(",", ":"))
            + "\n"
        )
        with mut_p.open("a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()

    def _registerNew(
        self, ident: Mapping[str, Any], snapshot_id: str
    ) -> Dict[str, Any]:
        """Insert a novel logical entry into in-memory index and bucket map."""
        lid = str(ident["logical_id"])
        entry = {
            "logical_id": lid,
            "kind": ident["kind"],
            "chat_id": ident["chat_id"],
            "utc_epoch": ident["utc_epoch"],
            "utc_ts": ident["utc_ts"],
            "bucket": ident["bucket"],
            "prompt_hash16": ident["prompt_hash16"],
            "latest_sha": ident["content_sha256"],
            "latest_format": ident["source_format"],
            "known_shas": [ident["content_sha256"]],
            "first_seen_snapshot": snapshot_id,
            "last_seen_snapshot": snapshot_id,
            "prompt_norm_sha": ident["prompt_norm_sha"],
            "response_norm_sha": ident["response_norm_sha"],
            "attachments_sha": ident["attachments_sha"],
            "semantic_sha": ident["semantic_sha"],
            "prompt_chars": ident["prompt_chars"],
            "response_chars": ident["response_chars"],
            "has_redaction": ident["has_redaction"],
            "prompt_excerpt": str(ident["prompt_text"])[:240],
            "response_excerpt": str(ident["response_text"])[: self.EXCERPT_MAX_CHARS],
            "mutation_count": 0,
        }
        self._entries[lid] = entry
        b_key = self._bucketKeyFromEntry(entry)
        if b_key is not None:
            self._bucket_map[b_key] = lid
        return entry

    def observe(
        self, cell: Any, snapshot_id: str = "", prev_record: Optional[Mapping[str, Any]] = None,
        save: bool = False
    ) -> Dict[str, Any]:
        """Classify cell as novel, unchanged, format_upgrade, or mutated."""
        ident = self.extractIdentity(cell, stream=self.stream)
        sha = str(ident["content_sha256"])
        matched_lid = self._findMatchingLogical(ident)

        if matched_lid is None:
            self._registerNew(ident, snapshot_id)
            if save:
                self.saveIndex()
            return {
                "status": "novel", "logical_id": ident["logical_id"], "content_sha256": sha,
                "mutated": False, "mutation": None
            }

        entry = self._entries[matched_lid]
        known = list(entry.get("known_shas") or [])
        if sha == entry.get("latest_sha") or sha in known:
            entry["last_seen_snapshot"] = snapshot_id or entry.get("last_seen_snapshot", "")
            if save:
                self.saveIndex()
            return {
                "status": "unchanged", "logical_id": matched_lid, "content_sha256": sha,
                "mutated": False, "mutation": None
            }

        same_semantic = (
            ident["semantic_sha"] == entry.get("semantic_sha") or (
            ident["source_format"] != entry.get("latest_format")
            and ident["prompt_norm_sha"] == entry.get("prompt_norm_sha")
            and ident["response_norm_sha"] == entry.get("response_norm_sha") )
        )
        known.append(sha)
        entry["known_shas"] = known
        prev_sha = str(entry.get("latest_sha") or "")
        prev_snap = str(entry.get("last_seen_snapshot") or "")
        prev_fmt = str(entry.get("latest_format") or "")
        entry["last_seen_snapshot"] = snapshot_id or prev_snap

        if same_semantic:
            self._upgrades += 1
            if ident["source_format"] == "json" or prev_fmt != "json":
                entry["latest_sha"] = sha
                entry["latest_format"] = ident["source_format"]
                if ident["utc_ts"]:
                    entry["utc_ts"] = ident["utc_ts"]
                    entry["utc_epoch"] = ident["utc_epoch"]
            if save:
                self.saveIndex()
            return {
                "status": "format_upgrade", "logical_id": matched_lid, "content_sha256": sha,
                "mutated": False, "mutation": None
            }

        mut_kind = self._classifyMutation(entry, ident)
        prev_resp = str(entry.get("response_excerpt") or "")
        if prev_record is not None:
            prev_resp = self._extractFields(prev_record)["response_text"]
        diff_txt = self._buildDiffExcerpt(
            prev_resp, str(ident["response_text"]), f"{prev_snap or 'prev'}:{prev_sha[:10]}",
            f"{snapshot_id or 'curr'}:{sha[:10]}"
        )
        mut_rec = {
            "recorded_at": self._clock_fn(),
            "stream": self.stream,
            "logical_id": matched_lid,
            "chat_id": ident["chat_id"],
            "utc_ts": ident["utc_ts"] or entry.get("utc_ts", ""),
            "prev_sha": prev_sha,
            "curr_sha": sha,
            "prev_snapshot_id": prev_snap,
            "curr_snapshot_id": snapshot_id,
            "prev_format": prev_fmt,
            "curr_format": ident["source_format"],
            "mutation_kind": mut_kind,
            "prompt_char_delta": ident["prompt_chars"]
            - int(entry.get("prompt_chars") or 0),
            "response_char_delta": ident["response_chars"]
            - int(entry.get("response_chars") or 0),
            "diff_excerpt": diff_txt,
        }
        self._appendMutation(mut_rec)
        self._mutations += 1
        entry["latest_sha"] = sha
        entry["latest_format"] = ident["source_format"]
        entry["prompt_norm_sha"] = ident["prompt_norm_sha"]
        entry["response_norm_sha"] = ident["response_norm_sha"]
        entry["attachments_sha"] = ident["attachments_sha"]
        entry["semantic_sha"] = ident["semantic_sha"]
        entry["prompt_chars"] = ident["prompt_chars"]
        entry["response_chars"] = ident["response_chars"]
        entry["has_redaction"] = ident["has_redaction"]
        entry["prompt_excerpt"] = str(ident["prompt_text"])[:240]
        entry["response_excerpt"] = str(ident["response_text"])[
            : self.EXCERPT_MAX_CHARS
        ]
        entry["mutation_count"] = int(entry.get("mutation_count") or 0) + 1
        if save:
            self.saveIndex()
        return {
            "status": "mutated",
            "logical_id": matched_lid,
            "content_sha256": sha,
            "mutated": True,
            "mutation": mut_rec,
        }

    def observeBatch(
        self,
        cells: Sequence[Any],
        snapshot_id: str = "",
        save: bool = True,
    ) -> Dict[str, Any]:
        """Observe a sequence of cells, persisting logical_index.json once."""
        counts = {"novel": 0, "unchanged": 0, "format_upgrade": 0, "mutated": 0}
        ordered_lids: List[str] = []
        mut_records: List[Dict[str, Any]] = []
        for cell in cells:
            res = self.observe(cell, snapshot_id=snapshot_id, save=False)
            counts[res["status"]] += 1
            ordered_lids.append(str(res["logical_id"]))
            if res["mutation"] is not None:
                mut_records.append(res["mutation"])
        if save:
            self.saveIndex()
        return {
            "total": len(cells),
            "novel": counts["novel"],
            "unchanged": counts["unchanged"],
            "format_upgrades": counts["format_upgrade"],
            "mutations": counts["mutated"],
            "ordered_logical_ids": ordered_lids,
            "mutation_records": mut_records,
        }

    def saveIndex(self) -> Path:
        """Persist logical_index.json atomically via AtomicFileWriter."""
        idx_p = self.indexPath()
        idx_p.parent.mkdir(parents=True, exist_ok=True)
        _AtomicWriter.write_json_atomic(
            idx_p,
            {
                "schema_version": 1,
                "stream": self.stream,
                "updated_at": self._clock_fn(),
                "logical_count": len(self._entries),
                "format_upgrades": self._upgrades,
                "mutations_recorded": self._mutations,
                "entries": self._entries,
            },
        )
        return idx_p

    def loadMutations(self) -> List[Dict[str, Any]]:
        """Read all appended mutation diff records from upstream_mutations.jsonl."""
        mut_p = self.mutationsPath()
        if not mut_p.is_file():
            return []
        rows: List[Dict[str, Any]] = []
        with mut_p.open("r", encoding="utf-8") as fh:
            for raw_line in fh:
                stripped = raw_line.strip()
                if stripped:
                    rows.append(json.loads(stripped))
        return rows

    def lookupLogical(self, logical_id: str) -> Optional[Dict[str, Any]]:
        """Return a copy of the stored logical index entry or None."""
        entry = self._entries.get(str(logical_id or ""))
        return dict(entry) if entry is not None else None

    def stats(self) -> Dict[str, Any]:
        """Return logical index size, format-upgrade count, and mutation count."""
        return {
            "stream": self.stream,
            "logical_count": len(self._entries),
            "format_upgrades": self._upgrades,
            "mutations_recorded": self._mutations,
            "mutations_path": str(self.mutationsPath()),
        }
