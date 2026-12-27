"""Normalizer and 1.5-second HTML/JSON twin deduplicator for My Activity."""

import datetime
import hashlib
import html as html_lib
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import urlsplit

from .ProductSubdirScanner import ProductSubdirScanner


class ActivityNormalizer:
    """Normalizes ActivityCell HTML/JSON records and collapses 1.5s twins."""

    TWIN_WINDOW_SEC = 1.5
    _LT = "\x3c"
    _GT = "\x3e"
    _BR_RX = re.compile(r"\x3cbr\s*/?\x3e", re.IGNORECASE)
    _TAG_RX = re.compile(r"\x3c[^\x3e]+\x3e")
    _ANCHOR_RX = re.compile(
        r'\x3ca\b[^\x3e]*\bhref\s*=\s*["\']([^"\']+)["\'][^\x3e]*\x3e(.*?)\x3c/a\x3e',
        re.IGNORECASE | re.DOTALL,
    )
    _GMT_OFF_RX = re.compile(
        r"^(?:GMT|UTC)\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?$", re.IGNORECASE
    )
    _HTML_TS_RX = re.compile(
        r"^([A-Za-z]{3,9}\s+\d{1,2},\s+\d{4}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})"
        r",?\s+(\d{1,2}:\d{2}:\d{2}(?:\s*[AP]M)?)\s+([A-Za-z0-9:+-]+)$",
        re.IGNORECASE,
    )
    _TZ_OFFSETS = {
        "UTC": 0, "GMT": 0, "EST": -300, "EDT": -240, "CST": -360, "CDT": -300,
        "MST": -420, "MDT": -360, "PST": -480, "PDT": -420, "AKST": -540,
        "AKDT": -480, "HST": -600, "CET": 60, "CEST": 120, "BST": 60,
        "IST": 330, "JST": 540, "AEST": 600, "AEDT": 660,
    }
    _ACTION_PREFIXES = (
        ("searched for", "searched"),
        ("listened to", "listened"),
        ("interacted with", "interacted"),
        ("directions to", "directions"),
        ("clicked on", "clicked"),
        ("watched", "watched"),
        ("visited", "visited"),
        ("viewed", "viewed"),
        ("used", "used"),
        ("opened", "opened"),
        ("asked", "asked"),
        ("created", "created"),
        ("deleted", "deleted"),
        ("downloaded", "downloaded"),
        ("installed", "installed"),
        ("shared", "shared"),
        ("saved", "saved"),
        ("said", "said"),
        ("played", "played"),
        ("read", "read"),
        ("bought", "bought"),
        ("ordered", "ordered"),
    )

    @classmethod
    def _resolveTz(cls, token: str) -> Optional[datetime.timezone]:
        """Resolve a timezone abbreviation or GMT/UTC numeric offset."""
        cleaned = str(token or "").strip().upper()
        if cleaned in cls._TZ_OFFSETS:
            return datetime.timezone(datetime.timedelta(minutes=cls._TZ_OFFSETS[cleaned]))
        match = cls._GMT_OFF_RX.match(cleaned)
        if not match:
            return None
        sign = 1 if match.group(1) == "+" else -1
        hrs = int(match.group(2))
        mins = int(match.group(3) or "0")
        return datetime.timezone(datetime.timedelta(minutes=sign * (hrs * 60 + mins)))

    @classmethod
    def _emptyTs(cls, raw: str = "") -> Dict[str, Any]:
        """Return a zeroed timestamp metadata dictionary."""
        return {
            "utc_iso": "",
            "epoch_sec": 0.0,
            "epoch_ms": 0,
            "date_ymd": "",
            "has_subsec": False,
            "raw": str(raw or ""),
        }

    @classmethod
    def _formatUtc(cls, dt_utc: datetime.datetime, has_subsec: bool, raw: str) -> Dict[str, Any]:
        """Format a UTC datetime into canonical epoch and ISO fields."""
        epoch_sec = dt_utc.timestamp()
        epoch_ms = int(round(epoch_sec * 1000.0))
        if has_subsec:
            ms = dt_utc.microsecond // 1000
            iso = dt_utc.strftime("%Y-%m-%dT%H:%M:%S") + f".{ms:03d}Z"
        else:
            iso = dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        return {
            "utc_iso": iso,
            "epoch_sec": epoch_sec,
            "epoch_ms": epoch_ms,
            "date_ymd": dt_utc.strftime("%Y-%m-%d"),
            "has_subsec": bool(has_subsec),
            "raw": raw,
        }

    @classmethod
    def parseTimestamp(cls, raw_ts: str) -> Dict[str, Any]:
        """Parse ISO-8601 UTC or localized Takeout HTML timestamps into UTC fields."""
        raw = str(raw_ts or "").replace("\u202f", " ").replace("\u00a0", " ").strip()
        if not raw:
            return cls._emptyTs("")
        iso_cand = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        try:
            dt = datetime.datetime.fromisoformat(iso_cand)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            dt_utc = dt.astimezone(datetime.timezone.utc)
            has_sub = "." in raw or dt_utc.microsecond > 0
            return cls._formatUtc(dt_utc, has_sub, raw)
        except ValueError:
            pass
        match = cls._HTML_TS_RX.match(raw)
        if not match:
            return cls._emptyTs(raw)
        tzinfo = cls._resolveTz(match.group(3))
        if tzinfo is None:
            return cls._emptyTs(raw)
        dt_part = f"{match.group(1)} {re.sub(r'\s+', ' ', match.group(2).strip()).upper()}"
        for fmt in ("%b %d, %Y %I:%M:%S %p", "%B %d, %Y %I:%M:%S %p",
                    "%b %d, %Y %H:%M:%S", "%d %b %Y %H:%M:%S",
                    "%d %b %Y %I:%M:%S %p"):
            try:
                parsed = datetime.datetime.strptime(dt_part, fmt).replace(tzinfo=tzinfo)
                return cls._formatUtc(parsed.astimezone(datetime.timezone.utc), False, raw)
            except ValueError:
                continue
        return cls._emptyTs(raw)

    @classmethod
    def splitAction(cls, title: str) -> Tuple[str, str]:
        """Split a leading Google Takeout action verb phrase from subject text."""
        cleaned = re.sub(r"\s+", " ", str(title or "").strip())
        if not cleaned:
            return ("activity", "")
        lowered = cleaned.lower()
        for prefix, verb in cls._ACTION_PREFIXES:
            if lowered == prefix:
                return (verb, "")
            if lowered.startswith(prefix + " "):
                return (verb, cleaned[len(prefix):].strip())
        return ("activity", cleaned)

    @classmethod
    def extractDomain(cls, url: str) -> str:
        """Extract lowercase hostname stripped of leading www. and port."""
        raw = str(url or "").strip()
        if not raw:
            return ""
        host = (urlsplit(raw).hostname or "").strip().lower()
        if host.startswith("www."):
            host = host[4:]
        return host

    @classmethod
    def _stripHtml(cls, fragment: str) -> str:
        """Strip HTML tags, unescape entities, and collapse whitespace."""
        plain = cls._TAG_RX.sub(" ", str(fragment or ""))
        return re.sub(r"\s+", " ", html_lib.unescape(plain)).strip()

    @classmethod
    def extractHtmlFields(cls, body_html: str) -> Dict[str, Any]:
        """Extract title, URLs, subtitles, and timestamp from HTML body_html."""
        parts = [p.strip() for p in cls._BR_RX.split(str(body_html or "")) if p.strip()]
        urls: List[str] = []
        subtitles: List[Dict[str, str]] = []
        ts_info = cls._emptyTs("")
        title = ""
        for idx, part in enumerate(parts):
            plain = cls._stripHtml(part)
            if idx == len(parts) - 1:
                parsed = cls.parseTimestamp(plain)
                if parsed["epoch_ms"] > 0:
                    ts_info = parsed
                    continue
            anchors = [
                (html_lib.unescape(href).strip(), cls._stripHtml(lbl))
                for href, lbl in cls._ANCHOR_RX.findall(part)
            ]
            for href, _lbl in anchors:
                if href and href not in urls:
                    urls.append(href)
            if not title and plain:
                title = plain
            elif plain:
                sub_url = anchors[0][0] if anchors else ""
                subtitles.append({"name": plain, **({"url": sub_url} if sub_url else {})})
        return {"title": title, "urls": urls, "subtitles": subtitles, "ts_info": ts_info}

    @classmethod
    def twinKey(cls, record: Mapping[str, Any]) -> str:
        """Compute deterministic 24-hex twin signature for 1.5s HTML/JSON dedup."""
        slug = ProductSubdirScanner.slugFor(str(record.get("product_slug") or record.get("product_name") or ""))
        verb = str(record.get("verb") or "activity").strip().lower()
        subj = re.sub(r"\s+", " ", str(record.get("subject") or "").strip().lower())
        url = str(record.get("primary_url") or "").strip().rstrip("/").lower()
        anchor = subj or url or re.sub(r"\s+", " ", str(record.get("title") or "").strip().lower())
        raw_key = f"{slug}|{verb}|{anchor}"
        return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:24]

    @classmethod
    def _cellAttr(cls, cell: Any, name: str, default: Any = "") -> Any:
        """Read attribute or dict key from an ActivityCell or record dict."""
        if isinstance(cell, Mapping):
            return cell.get(name, default)
        return getattr(cell, name, default)

    @classmethod
    def _normSubtitles(cls, raw_subs: Any) -> List[Dict[str, str]]:
        """Normalize subtitles list into clean {name[, url]} dicts."""
        out: List[Dict[str, str]] = []
        if not isinstance(raw_subs, Sequence) or isinstance(raw_subs, (str, bytes)):
            return out
        for item in raw_subs:
            if not isinstance(item, Mapping):
                continue
            name = re.sub(r"\s+", " ", str(item.get("name") or "").strip())
            url = str(item.get("url") or "").strip()
            if not name and not url:
                continue
            entry: Dict[str, str] = {"name": name}
            if url:
                entry["url"] = url
            out.append(entry)
        return out

    @classmethod
    def normalizeCell(
        cls,
        cell: Any,
        *,
        product_name: str = "",
        product_slug: str = "",
        account: str = "",
        snapshot_id: str = "",
        sidecar_refs: Optional[Sequence[Mapping[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Normalize an ActivityCell or Tier-1 record dict into canonical form."""
        src_fmt = str(cls._cellAttr(cell, "source_format", "html") or "html").lower()
        hdr = str(cls._cellAttr(cell, "header_title", "") or "").strip()
        prods = [str(p).strip() for p in (cls._cellAttr(cell, "products", ()) or ()) if str(p).strip()]
        eff_name = str(product_name or hdr or (prods[0] if prods else "unknown")).strip()
        eff_slug = str(product_slug or ProductSubdirScanner.slugFor(eff_name))
        det_urls = [str(u).strip() for u in (cls._cellAttr(cell, "details_urls", ()) or ()) if str(u).strip()]
        if src_fmt == "json":
            title = re.sub(r"\s+", " ", str(cls._cellAttr(cell, "json_title", "") or "").strip())
            ts_info = cls.parseTimestamp(str(cls._cellAttr(cell, "json_time", "") or ""))
            subtitles = cls._normSubtitles(cls._cellAttr(cell, "json_subtitles", ()))
            title_url = str(cls._cellAttr(cell, "title_url", "") or cls._cellAttr(cell, "titleUrl", "") or "").strip()
            sub_urls = [str(s.get("url") or "").strip() for s in subtitles if s.get("url")]
            urls = list(dict.fromkeys(([title_url] if title_url else []) + det_urls + sub_urls))
        else:
            parsed = cls.extractHtmlFields(str(cls._cellAttr(cell, "body_html", "") or ""))
            title, ts_info, subtitles = parsed["title"], parsed["ts_info"], parsed["subtitles"]
            urls = list(dict.fromkeys(parsed["urls"] + det_urls))
        verb, subject = cls.splitAction(title)
        primary_url = urls[0] if urls else ""
        sha = str(cls._cellAttr(cell, "cell_sha256", "") or "")
        attached = [str(a).strip() for a in (cls._cellAttr(cell, "json_attached_files", ()) or ()) if str(a).strip()]
        controls = [str(c).strip() for c in (cls._cellAttr(cell, "activity_controls", ()) or ()) if str(c).strip()]
        rec: Dict[str, Any] = {
            "account": str(account or ""), "product_name": eff_name, "product_slug": eff_slug,
            "header_title": hdr or eff_name, "source_format": src_fmt, "source_formats": [src_fmt],
            "title": title, "verb": verb, "subject": subject,
            "primary_url": primary_url, "urls": urls, "domain": cls.extractDomain(primary_url),
            "subtitles": subtitles, "products": prods or [eff_name],
            "activity_controls": controls, "attached_files": attached,
            "sidecar_refs": [dict(r) for r in (sidecar_refs or ())],
            "timestamp_utc": ts_info["utc_iso"], "epoch_sec": ts_info["epoch_sec"],
            "epoch_ms": ts_info["epoch_ms"], "date_ymd": ts_info["date_ymd"],
            "has_subsec": ts_info["has_subsec"], "timestamp_raw": ts_info["raw"],
            "content_sha256": sha, "cell_sha256s": [sha] if sha else [],
            "snapshot_ids": [snapshot_id] if snapshot_id else [],
        }
        rec["twin_key"] = cls.twinKey(rec)
        rec["logical_id"] = hashlib.sha256(
            f"{rec['twin_key']}|{int(rec['epoch_sec'] // cls.TWIN_WINDOW_SEC)}".encode("utf-8")
        ).hexdigest()[:24]
        return rec

    @classmethod
    def areTwins(
        cls,
        rec_a: Mapping[str, Any],
        rec_b: Mapping[str, Any],
        max_dt_sec: float = TWIN_WINDOW_SEC,
    ) -> bool:
        """Return True when two normalized records are 1.5s HTML/JSON twins."""
        sha_a = str(rec_a.get("content_sha256") or "")
        sha_b = str(rec_b.get("content_sha256") or "")
        if sha_a and sha_a == sha_b:
            return True
        key_a = str(rec_a.get("twin_key") or cls.twinKey(rec_a))
        key_b = str(rec_b.get("twin_key") or cls.twinKey(rec_b))
        if not key_a or key_a != key_b:
            return False
        ep_a = float(rec_a.get("epoch_sec") or 0.0)
        ep_b = float(rec_b.get("epoch_sec") or 0.0)
        if ep_a <= 0.0 or ep_b <= 0.0:
            return ep_a == ep_b
        return abs(ep_a - ep_b) <= float(max_dt_sec)

    @classmethod
    def _preferIncoming(cls, base: Mapping[str, Any], inc: Mapping[str, Any]) -> bool:
        """Return True when incoming has higher format/timestamp precision than base."""
        b_rank = (1 if base.get("source_format") == "json" else 0, 1 if base.get("has_subsec") else 0)
        i_rank = (1 if inc.get("source_format") == "json" else 0, 1 if inc.get("has_subsec") else 0)
        return i_rank > b_rank

    @classmethod
    def _unionSubtitles(
        cls, subs_a: Sequence[Mapping[str, Any]], subs_b: Sequence[Mapping[str, Any]]
    ) -> List[Dict[str, str]]:
        """Union-merge subtitle dicts preserving order and deduplicating by (name, url)."""
        seen = set()
        out: List[Dict[str, str]] = []
        for item in list(subs_a) + list(subs_b):
            key = (str(item.get("name") or ""), str(item.get("url") or ""))
            if key in seen or (not key[0] and not key[1]):
                continue
            seen.add(key)
            entry: Dict[str, str] = {"name": key[0]}
            if key[1]:
                entry["url"] = key[1]
            out.append(entry)
        return out

    @classmethod
    def mergeTwin(cls, base: Mapping[str, Any], incoming: Mapping[str, Any]) -> Dict[str, Any]:
        """Merge two twin records preferring JSON ms precision and richer metadata."""
        pref, other = (incoming, base) if cls._preferIncoming(base, incoming) else (base, incoming)
        merged = dict(pref)
        for field in ("title", "subject", "primary_url", "domain", "account", "header_title"):
            if not merged.get(field) and other.get(field):
                merged[field] = other[field]
        if float(merged.get("epoch_sec") or 0.0) <= 0.0 and float(other.get("epoch_sec") or 0.0) > 0.0:
            for tf in ("timestamp_utc", "epoch_sec", "epoch_ms", "date_ymd", "has_subsec", "timestamp_raw"):
                merged[tf] = other[tf]
        for lf in ("urls", "products", "activity_controls", "attached_files", "source_formats", "cell_sha256s", "snapshot_ids"):
            merged[lf] = list(dict.fromkeys(list(pref.get(lf) or ()) + list(other.get(lf) or ())))
        merged["subtitles"] = cls._unionSubtitles(pref.get("subtitles") or (), other.get("subtitles") or ())
        seen_sc = set()
        sidecars: List[Dict[str, Any]] = []
        for ref in list(pref.get("sidecar_refs") or ()) + list(other.get("sidecar_refs") or ()):
            sk = (str(ref.get("sha256") or ""), str(ref.get("filename") or ""))
            if sk not in seen_sc:
                seen_sc.add(sk)
                sidecars.append(dict(ref))
        merged["sidecar_refs"] = sidecars
        return merged

    @classmethod
    def dedupRecords(
        cls,
        records: Iterable[Mapping[str, Any]],
        max_dt_sec: float = TWIN_WINDOW_SEC,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
        """Collapse 1.5s HTML/JSON twins across records and return (deduped, stats)."""
        items = [dict(r) for r in records]
        items.sort(key=lambda r: (str(r.get("twin_key") or ""), float(r.get("epoch_sec") or 0.0)))
        out: List[Dict[str, Any]] = []
        collapsed, upgrades = 0, 0
        for rec in items:
            if out and cls.areTwins(out[-1], rec, max_dt_sec=max_dt_sec):
                if cls._preferIncoming(out[-1], rec):
                    upgrades += 1
                out[-1] = cls.mergeTwin(out[-1], rec)
                collapsed += 1
            else:
                out.append(rec)
        out.sort(key=lambda r: (float(r.get("epoch_sec") or 0.0), str(r.get("product_slug") or ""), str(r.get("twin_key") or "")))
        return out, {
            "input_count": len(items),
            "output_count": len(out),
            "twins_collapsed": collapsed,
            "json_upgrades": upgrades,
        }
