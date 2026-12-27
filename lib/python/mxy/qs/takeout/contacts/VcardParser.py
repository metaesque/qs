"""Streaming O(1)-RAM parser for Google Takeout vCard 3.0 and 4.0 files."""

import base64
import hashlib
import io
from pathlib import Path
import quopri
import re
from typing import Any, BinaryIO, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple
import urllib.parse


class VcardParser:
    """Parses vCard 3.0/4.0 streams, folded QP/base64 fields, and photos."""

    BEGIN_MARKER = b"BEGIN:VCARD"
    END_MARKER = b"END:VCARD"
    N_FIELDS = ("family", "given", "middle", "prefix", "suffix")
    ADR_FIELDS = (
        "po_box",
        "extended",
        "street",
        "city",
        "region",
        "postal_code",
        "country",
    )
    MIME_EXT_MAP = {
        "image/jpeg": "jpg",
        "image/jpg": "jpg",
        "image/png": "png",
        "image/gif": "gif",
        "image/webp": "webp",
        "image/bmp": "bmp",
    }
    TYPE_MIME_MAP = {
        "JPEG": ("image/jpeg", "jpg"),
        "JPG": ("image/jpeg", "jpg"),
        "PNG": ("image/png", "png"),
        "GIF": ("image/gif", "gif"),
        "WEBP": ("image/webp", "webp"),
        "BMP": ("image/bmp", "bmp"),
    }
    BARE_ENCODINGS = frozenset({"BASE64", "B", "QUOTED-PRINTABLE", "8BIT"})
    BARE_CHARSETS = frozenset({"UTF-8", "UTF8", "ISO-8859-1", "LATIN-1", "ASCII"})
    DATA_URI_RE = re.compile(r"^data:([^;,]*)(;[^,]*)?,(.*)$", re.IGNORECASE | re.DOTALL)
    TEL_URI_RE = re.compile(r"^tel:", re.IGNORECASE)
    REMOTE_URI_RE = re.compile(r"^(?:https?|file|ftp)://", re.IGNORECASE)
    SNAP_TS_RE = re.compile(
        r"(\d{4})-?(\d{2})-?(\d{2})[T_-](\d{2}):?(\d{2}):?(\d{2})Z?"
    )
    SNAP_DATE_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")

    @classmethod
    def _hasQpHeader(cls, line: str) -> bool:
        """Return True when line header declares QUOTED-PRINTABLE encoding."""
        colon = cls._findHeaderColon(line)
        if colon < 0:
            return False
        return "QUOTED-PRINTABLE" in line[:colon].upper()

    @classmethod
    def unfoldLines(cls, raw_text: str) -> List[str]:
        """Unfold RFC 2426/6350 folded lines and quoted-printable soft breaks."""
        normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
        unfolded: List[str] = []
        for raw_line in normalized.split("\n"):
            if not raw_line and not unfolded:
                continue
            if raw_line.startswith((" ", "\t")) and unfolded:
                prev = unfolded[-1]
                if prev.endswith("=") and cls._hasQpHeader(prev):
                    unfolded[-1] = prev[:-1] + raw_line[1:]
                else:
                    unfolded[-1] = prev + raw_line[1:]
                continue
            if (
                unfolded
                and unfolded[-1].endswith("=")
                and cls._hasQpHeader(unfolded[-1])
                and not raw_line.upper().startswith(("BEGIN:", "END:"))
            ):
                unfolded[-1] = unfolded[-1][:-1] + raw_line
                continue
            if raw_line:
                unfolded.append(raw_line)
        return unfolded

    @classmethod
    def decodeQp(cls, raw_val: str, charset: str = "utf-8") -> str:
        """Decode quoted-printable text using charset with UTF-8 fallback."""
        codec = (charset or "utf-8").strip() or "utf-8"
        raw_bytes = quopri.decodestring(raw_val.encode("latin-1", errors="ignore"))
        for enc in (codec, "utf-8", "latin-1"):
            try:
                return raw_bytes.decode(enc)
            except (LookupError, UnicodeDecodeError):
                continue
        return raw_bytes.decode("utf-8", errors="replace")

    @classmethod
    def _findHeaderColon(cls, line: str) -> int:
        """Locate the first property separator colon outside double quotes."""
        in_quotes = False
        for idx, ch in enumerate(line):
            if ch == '"':
                in_quotes = not in_quotes
            elif ch == ":" and not in_quotes:
                return idx
        return -1

    @classmethod
    def _splitQuoted(cls, text: str, sep: str) -> List[str]:
        """Split text on sep characters outside double-quoted segments."""
        parts: List[str] = []
        buf: List[str] = []
        in_quotes = False
        for ch in text:
            if ch == '"':
                in_quotes = not in_quotes
                buf.append(ch)
            elif ch == sep and not in_quotes:
                parts.append("".join(buf))
                buf = []
            else:
                buf.append(ch)
        parts.append("".join(buf))
        return parts

    @classmethod
    def _splitUnescaped(cls, text: str, sep: str) -> List[str]:
        """Split text on sep while honoring backslash-escaped delimiters."""
        parts: List[str] = []
        buf: List[str] = []
        escaped = False
        for ch in text:
            if escaped:
                buf.append("\\" + ch)
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == sep:
                parts.append("".join(buf))
                buf = []
            else:
                buf.append(ch)
        if escaped:
            buf.append("\\")
        parts.append("".join(buf))
        return parts

    @classmethod
    def _unescapeText(cls, text: str) -> str:
        """Unescape vCard backslash sequences into plain UTF-8 text."""
        out: List[str] = []
        idx = 0
        length = len(text)
        while idx < length:
            ch = text[idx]
            if ch == "\\" and idx + 1 < length:
                nxt = text[idx + 1]
                if nxt in ("n", "N"):
                    out.append("\n")
                elif nxt in (",", ";", "\\", ":"):
                    out.append(nxt)
                else:
                    out.append(nxt)
                idx += 2
                continue
            out.append(ch)
            idx += 1
        return "".join(out)

    @classmethod
    def _parseParams(cls, tokens: Sequence[str]) -> Dict[str, List[str]]:
        """Parse vCard property parameters including bare 2.1/3.0 tokens."""
        params: Dict[str, List[str]] = {}
        for tok in tokens:
            item = tok.strip()
            if not item:
                continue
            if "=" in item:
                key, raw_v = item.split("=", 1)
                k_up = key.strip().upper()
                vals = [
                    v.strip().strip('"')
                    for v in cls._splitQuoted(raw_v, ",")
                    if v.strip().strip('"')
                ]
                params.setdefault(k_up, []).extend(vals)
            else:
                up = item.upper()
                if up in cls.BARE_ENCODINGS:
                    params.setdefault("ENCODING", []).append(up)
                elif up in cls.BARE_CHARSETS:
                    params.setdefault("CHARSET", []).append(up)
                elif up == "PREF":
                    params.setdefault("PREF", []).append("1")
                else:
                    params.setdefault("TYPE", []).append(item)
        return params

    @classmethod
    def parseProp(cls, line: str) -> Optional[Dict[str, Any]]:
        """Parse one unfolded vCard line into group, name, params, and value."""
        colon = cls._findHeaderColon(line)
        if colon <= 0:
            return None
        header = line[:colon]
        raw_val = line[colon + 1 :]
        segments = cls._splitQuoted(header, ";")
        prop_head = segments[0].strip()
        if not prop_head:
            return None
        if "." in prop_head:
            group, name = prop_head.split(".", 1)
            group = group.strip().lower()
            name = name.strip().upper()
        else:
            group = ""
            name = prop_head.upper()
        params = cls._parseParams(segments[1:])
        return {
            "group": group,
            "name": name,
            "params": params,
            "value": raw_val,
        }

    @classmethod
    def _isQp(cls, params: Mapping[str, List[str]]) -> bool:
        """Return True when params request QUOTED-PRINTABLE decoding."""
        encs = [v.upper() for v in params.get("ENCODING", ())]
        return "QUOTED-PRINTABLE" in encs

    @classmethod
    def _isBase64(cls, params: Mapping[str, List[str]]) -> bool:
        """Return True when params declare BASE64 or B binary encoding."""
        encs = [v.upper() for v in params.get("ENCODING", ())]
        return "B" in encs or "BASE64" in encs

    @classmethod
    def _isUriValue(cls, params: Mapping[str, List[str]]) -> bool:
        """Return True when params declare VALUE=URI or VALUE=URL."""
        vals = [v.upper() for v in params.get("VALUE", ())]
        return "URI" in vals or "URL" in vals

    @classmethod
    def _unescapeUri(cls, value: str) -> str:
        """Unescape vCard 3.0 backslash-escaped colons and delimiters in URIs."""
        return (
            value.replace("\\:", ":")
            .replace("\\;", ";")
            .replace("\\,", ",")
            .replace("\\\\", "\\")
        )

    @classmethod
    def _buildUriPhoto(
        cls, uri: str, params: Mapping[str, List[str]], kind: str
    ) -> Dict[str, Any]:
        """Build canonical non-inline PHOTO record with parsed URI extension."""
        parsed_path = urllib.parse.urlparse(uri).path if kind == "uri" else uri
        ext = Path(parsed_path).suffix.lstrip(".").lower()
        mime, param_ext = cls._inferMime(b"", params)
        if mime == "application/octet-stream":
            mime = ""
            if not ext:
                param_ext = ""
        if not ext and param_ext:
            ext = param_ext
        return {
            "kind": kind,
            "uri": uri,
            "mime": mime,
            "ext": ext,
            "sha256": "",
            "size_bytes": 0,
            "bytes": None,
        }

    @classmethod
    def _decodeTextVal(cls, prop: Mapping[str, Any], unescape: bool = True) -> str:
        """Decode optional QUOTED-PRINTABLE and vCard backslash escapes."""
        raw_val = str(prop.get("value", ""))
        params = prop.get("params", {})
        if cls._isQp(params):
            cs_list = params.get("CHARSET", [])
            charset = cs_list[0] if cs_list else "utf-8"
            raw_val = cls.decodeQp(raw_val, charset=charset)
        return cls._unescapeText(raw_val) if unescape else raw_val

    @classmethod
    def _inferMime(
        cls, raw_bytes: bytes, params: Mapping[str, List[str]], hint: str = ""
    ) -> Tuple[str, str]:
        """Infer canonical MIME type and extension from magic bytes or params."""
        if raw_bytes.startswith(b"\xff\xd8\xff"):
            return ("image/jpeg", "jpg")
        if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            return ("image/png", "png")
        if raw_bytes.startswith((b"GIF87a", b"GIF89a")):
            return ("image/gif", "gif")
        if raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
            return ("image/webp", "webp")
        if raw_bytes.startswith(b"BM"):
            return ("image/bmp", "bmp")
        for cand in (hint,) + tuple(params.get("MEDIATYPE", ())):
            low = cand.strip().lower()
            if low in cls.MIME_EXT_MAP:
                return (low, cls.MIME_EXT_MAP[low])
        for t_tok in params.get("TYPE", ()):
            pair = cls.TYPE_MIME_MAP.get(t_tok.strip().upper())
            if pair is not None:
                return pair
        return ("application/octet-stream", "bin")

    @classmethod
    def _decodeBase64Bytes(cls, payload: str) -> bytes:
        """Decode whitespace-tolerant base64 text with automatic padding."""
        cleaned = re.sub(r"\s+", "", payload)
        rem = len(cleaned) % 4
        if rem:
            cleaned += "=" * (4 - rem)
        return base64.b64decode(cleaned.encode("ascii", errors="ignore"))

    @classmethod
    def decodePhoto(
        cls, value: str, params: Mapping[str, List[str]]
    ) -> Optional[Dict[str, Any]]:
        """Decode inline base64/data-URI or extract remote URI/sidecar PHOTO."""
        trimmed = value.strip()
        if not trimmed:
            return None
        match = cls.DATA_URI_RE.match(trimmed)
        if match:
            mime_hint = match.group(1).strip().lower()
            meta = (match.group(2) or "").lower()
            body = match.group(3)
            raw_bytes = (
                cls._decodeBase64Bytes(body)
                if ";base64" in meta
                else urllib.parse.unquote_to_bytes(body)
            )
            mime, ext = cls._inferMime(raw_bytes, params, hint=mime_hint)
            return {
                "kind": "inline",
                "mime": mime,
                "ext": ext,
                "sha256": hashlib.sha256(raw_bytes).hexdigest(),
                "size_bytes": len(raw_bytes),
                "bytes": raw_bytes,
            }
        unescaped = cls._unescapeUri(trimmed)
        if cls._isUriValue(params) or cls.REMOTE_URI_RE.match(unescaped):
            return cls._buildUriPhoto(unescaped, params, kind="uri")
        if cls._isBase64(params):
            raw_bytes = cls._decodeBase64Bytes(trimmed)
            mime, ext = cls._inferMime(raw_bytes, params)
            return {
                "kind": "inline",
                "mime": mime,
                "ext": ext,
                "sha256": hashlib.sha256(raw_bytes).hexdigest(),
                "size_bytes": len(raw_bytes),
                "bytes": raw_bytes,
            }
        return cls._buildUriPhoto(unescaped, params, kind="sidecar")

    @classmethod
    def _extractMeta(cls, prop: Mapping[str, Any]) -> Dict[str, Any]:
        """Build common group, types, and pref metadata for multi-value fields."""
        params = prop.get("params", {})
        types = [t.lower() for t in params.get("TYPE", ()) if t.strip()]
        pref_vals = params.get("PREF", [])
        pref: Optional[int] = None
        if pref_vals and pref_vals[0].isdigit():
            pref = int(pref_vals[0])
        elif "pref" in types:
            pref = 1
            types = [t for t in types if t != "pref"]
        return {
            "group": str(prop.get("group", "")),
            "types": types,
            "pref": pref,
            "label": "",
        }

    @classmethod
    def _extractStructured(
        cls, prop: Mapping[str, Any], fields: Tuple[str, ...]
    ) -> Dict[str, str]:
        """Parse semicolon-delimited N or ADR tuple honoring escapes and QP."""
        raw_val = cls._decodeTextVal(prop, unescape=False)
        parts = cls._splitUnescaped(raw_val, ";")
        out: Dict[str, str] = {}
        for idx, key in enumerate(fields):
            val = cls._unescapeText(parts[idx]).strip() if idx < len(parts) else ""
            out[key] = val
        return out

    @classmethod
    def _extractAdr(cls, prop: Mapping[str, Any]) -> Dict[str, Any]:
        """Parse 7-field or 8-field semicolon-delimited ADR preserving extras."""
        raw_val = cls._decodeTextVal(prop, unescape=False)
        parts = cls._splitUnescaped(raw_val, ";")
        out: Dict[str, Any] = {}
        for idx, key in enumerate(cls.ADR_FIELDS):
            val = cls._unescapeText(parts[idx]).strip() if idx < len(parts) else ""
            out[key] = val
        if len(parts) > len(cls.ADR_FIELDS):
            out["extra"] = [
                cls._unescapeText(p).strip()
                for p in parts[len(cls.ADR_FIELDS) :]
            ]
        return out

    @classmethod
    def _emptyCard(cls, raw_bytes: bytes) -> Dict[str, Any]:
        """Initialize canonical contact dictionary for one raw vCard block."""
        try:
            raw_text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            raw_text = raw_bytes.decode("latin-1", errors="replace")
        return {
            "raw_sha256": hashlib.sha256(raw_bytes).hexdigest(),
            "raw_bytes_len": len(raw_bytes),
            "raw_vcard": raw_text,
            "version": "",
            "uid": "",
            "fn": "",
            "n": {},
            "nicknames": [],
            "org": [],
            "title": "",
            "role": "",
            "bday": "",
            "anniversary": "",
            "emails": [],
            "phones": [],
            "addresses": [],
            "urls": [],
            "impps": [],
            "notes": [],
            "categories": [],
            "rev": "",
            "rev_source": "",
            "social_profiles": [],
            "photos": [],
            "photo_urls": [],
            "x_ablabels": {},
        }

    @classmethod
    def _applyScalarProp(
        cls, card: Dict[str, Any], name: str, prop: Mapping[str, Any]
    ) -> bool:
        """Apply single-valued and list-text properties; return True if handled."""
        if name in ("VERSION", "UID", "FN", "TITLE", "ROLE", "BDAY", "ANNIVERSARY", "REV"):
            card[name.lower()] = cls._decodeTextVal(prop).strip()
            return True
        if name == "N":
            card["n"] = cls._extractStructured(prop, cls.N_FIELDS)
            return True
        if name == "ORG":
            raw_org = cls._decodeTextVal(prop, unescape=False)
            parts = [
                cls._unescapeText(p).strip()
                for p in cls._splitUnescaped(raw_org, ";")
                if cls._unescapeText(p).strip()
            ]
            card["org"] = parts
            return True
        if name == "NICKNAME":
            raw_nk = cls._decodeTextVal(prop, unescape=False)
            card["nicknames"].extend(
                cls._unescapeText(p).strip()
                for p in cls._splitUnescaped(raw_nk, ",")
                if cls._unescapeText(p).strip()
            )
            return True
        if name == "CATEGORIES":
            raw_cat = cls._decodeTextVal(prop, unescape=False)
            card["categories"].extend(
                cls._unescapeText(p).strip()
                for p in cls._splitUnescaped(raw_cat, ",")
                if cls._unescapeText(p).strip()
            )
            return True
        if name == "NOTE":
            note_txt = cls._decodeTextVal(prop).strip()
            if note_txt:
                card["notes"].append(note_txt)
            return True
        return False

    @classmethod
    def _applyProp(cls, card: Dict[str, Any], prop: Mapping[str, Any]) -> None:
        """Dispatch one parsed vCard property into the contact dictionary."""
        name = str(prop.get("name", ""))
        if name in ("BEGIN", "END") or cls._applyScalarProp(card, name, prop):
            return
        if name == "X-ABLABEL":
            grp = str(prop.get("group", ""))
            lbl = cls._decodeTextVal(prop).strip()
            if grp and lbl:
                card["x_ablabels"][grp] = lbl
            return
        if name == "PHOTO":
            photo = cls.decodePhoto(str(prop.get("value", "")), prop.get("params", {}))
            if photo is not None:
                card["photos"].append(photo)
                if photo.get("kind") == "uri":
                    uri = str(photo.get("uri", "")).strip()
                    if uri and uri not in card["photo_urls"]:
                        card["photo_urls"].append(uri)
            return
        meta = cls._extractMeta(prop)
        if name == "EMAIL":
            val = cls._decodeTextVal(prop).strip()
            if val:
                card["emails"].append({**meta, "value": val})
        elif name == "TEL":
            val = cls.TEL_URI_RE.sub("", cls._decodeTextVal(prop).strip()).strip()
            if val:
                card["phones"].append({**meta, "value": val})
        elif name == "ADR":
            adr = cls._extractAdr(prop)
            has_std = any(adr.get(k) for k in cls.ADR_FIELDS)
            has_extra = any(adr.get("extra", ()))
            if has_std or has_extra:
                card["addresses"].append({**meta, **adr})
        elif name == "URL":
            val = cls._decodeTextVal(prop).strip()
            if val:
                card["urls"].append({**meta, "value": val})
        elif name == "IMPP":
            val = cls._decodeTextVal(prop).strip()
            if val:
                card["impps"].append({**meta, "value": val})
        elif name == "X-SOCIALPROFILE":
            val = cls._decodeTextVal(prop).strip()
            if val:
                card["social_profiles"].append({**meta, "value": val})

    @classmethod
    def _applyGroupLabels(cls, card: Dict[str, Any]) -> None:
        """Bind non-empty itemN.X-ABLABEL strings onto matching grouped entries."""
        labels = card.get("x_ablabels", {})
        if not labels:
            return
        for key in ("emails", "phones", "addresses", "urls", "impps", "social_profiles"):
            for entry in card.get(key, ()):
                grp = entry.get("group", "")
                lbl = str(labels.get(grp, "")).strip() if grp else ""
                if lbl:
                    entry["label"] = lbl

    @classmethod
    def snapshotRev(cls, snapshot_id: str) -> str:
        """Convert a Takeout snapshot stamp into a deterministic UTC ISO REV."""
        text = str(snapshot_id or "").strip()
        if not text:
            return ""
        ts_match = cls.SNAP_TS_RE.search(text)
        if ts_match:
            y, mo, d, hh, mm, ss = ts_match.groups()
            return f"{y}-{mo}-{d}T{hh}:{mm}:{ss}Z"
        date_match = cls.SNAP_DATE_RE.search(text)
        if date_match:
            y, mo, d = date_match.groups()
            return f"{y}-{mo}-{d}T00:00:00Z"
        return ""

    @classmethod
    def parseCard(
        cls, raw_bytes: bytes, fallback_rev: str = ""
    ) -> Dict[str, Any]:
        """Parse one raw BEGIN:VCARD..END:VCARD block with optional fallback REV."""
        card = cls._emptyCard(raw_bytes)
        for line in cls.unfoldLines(card["raw_vcard"]):
            prop = cls.parseProp(line)
            if prop is not None:
                cls._applyProp(card, prop)
        cls._applyGroupLabels(card)
        if card["rev"]:
            card["rev_source"] = "vcard"
        elif fallback_rev.strip():
            card["rev"] = fallback_rev.strip()
            card["rev_source"] = "fallback"
        return card

    @classmethod
    def iterStream(
        cls,
        stream: BinaryIO,
        source_path: str = "",
        fallback_rev: str = "",
    ) -> Iterator[Dict[str, Any]]:
        """Stream parsed contact records in O(1) RAM from a binary .vcf stream."""
        in_card = False
        buf: List[bytes] = []
        card_idx = 0
        first_line = True
        for raw_line in stream:
            if first_line:
                first_line = False
                if raw_line.startswith(b"\xef\xbb\xbf"):
                    raw_line = raw_line[3:]
            stripped = raw_line.strip().upper()
            if stripped == cls.BEGIN_MARKER:
                in_card = True
                buf = [raw_line]
                continue
            if not in_card:
                continue
            buf.append(raw_line)
            if stripped == cls.END_MARKER:
                card = cls.parseCard(b"".join(buf), fallback_rev=fallback_rev)
                card["card_index"] = card_idx
                if source_path:
                    card["source_path"] = source_path
                yield card
                card_idx += 1
                in_card = False
                buf = []

    @classmethod
    def iterFile(
        cls, path: str | Path, fallback_rev: str = ""
    ) -> Iterator[Dict[str, Any]]:
        """Stream parsed contact records in O(1) RAM from a .vcf file path."""
        fp = Path(path)
        with fp.open("rb") as fh:
            yield from cls.iterStream(
                fh, source_path=str(fp), fallback_rev=fallback_rev
            )

    @classmethod
    def parseText(
        cls, text: str, fallback_rev: str = ""
    ) -> List[Dict[str, Any]]:
        """Parse all vCard blocks from a UTF-8 string into contact dicts."""
        return list(
            cls.iterStream(
                io.BytesIO(text.encode("utf-8")), fallback_rev=fallback_rev
            )
        )
