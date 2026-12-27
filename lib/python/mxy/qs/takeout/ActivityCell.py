"""Generic 4-child MDL outer-cell and structured JSON model for Takeout."""

import hashlib
import html
import json
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

_LT = "\x3c"
_GT = "\x3e"


class _CellShimMeta(type):
    """Metaclass preserving bidirectional isinstance parity on shim classes."""

    def __instancecheck__(cls, instance: Any) -> bool:
        """Return True for direct instances or base ActivityCell instances."""
        return super().__instancecheck__(instance) or isinstance(
            instance, ActivityCell
        )


class ActivityCell:
    """Represents one parsed activity card across Takeout HTML and JSON."""

    _ShimMeta = _CellShimMeta
    FORMAT_HTML = "html"
    FORMAT_JSON = "json"
    HEADER_CELL_MARKER = (
        _LT + 'div class="header-cell mdl-cell mdl-cell--12-col"' + _GT
    )
    BODY_CELL_MARKER = (
        _LT
        + 'div class="content-cell mdl-cell mdl-cell--6-col'
        ' mdl-typography--body-1"'
        + _GT
    )
    RIGHT_CELL_MARKER = (
        _LT
        + "/div"
        + _GT
        + _LT
        + 'div class="content-cell mdl-cell mdl-cell--6-col'
        ' mdl-typography--body-1 mdl-typography--text-right"'
        + _GT
    )
    CAPTION_CELL_MARKER = (
        _LT
        + "/div"
        + _GT
        + _LT
        + 'div class="content-cell mdl-cell mdl-cell--12-col'
        ' mdl-typography--caption"'
        + _GT
    )
    CELL_CLOSE_TRIPLE = (
        _LT + "/div" + _GT + _LT + "/div" + _GT + _LT + "/div" + _GT
    )

    TAG_STRIP_RE = re.compile(_LT + r"[^\x3e]+" + _GT)
    IMG_SRC_RE = re.compile(
        _LT + r'img\b[^\x3e]*?\bsrc="([^"]*)"[^\x3e]*' + _GT, re.IGNORECASE
    )
    HREF_RE = re.compile(
        _LT + r'a\b[^\x3e]*?\bhref="([^"]*)"[^\x3e]*' + _GT, re.IGNORECASE
    )
    PRODUCTS_SECTION_RE = re.compile(
        _LT
        + r"b"
        + _GT
        + r"Products:"
        + _LT
        + r"/b"
        + _GT
        + r"(.*?)(?="
        + _LT
        + r"b"
        + _GT
        + r"|$)",
        re.IGNORECASE | re.DOTALL,
    )
    DETAILS_SECTION_RE = re.compile(
        _LT
        + r"b"
        + _GT
        + r"Details:"
        + _LT
        + r"/b"
        + _GT
        + r"(.*?)(?="
        + _LT
        + r"b"
        + _GT
        + r"|$)",
        re.IGNORECASE | re.DOTALL,
    )

    def __init__(
        self,
        header_title: str,
        body_html: str,
        right_cell_html: str = "",
        caption_html: str = "",
        products: Optional[Sequence[str]] = None,
        details_urls: Optional[Sequence[str]] = None,
        right_image_srcs: Optional[Sequence[str]] = None,
        cell_sha256: str = "",
        cell_index: int = 0,
        source_format: str = "html",
        json_title: str = "",
        json_time: str = "",
        json_subtitles: Optional[Sequence[Mapping[str, Any]]] = None,
        json_attached_files: Optional[Sequence[str]] = None,
        json_safe_html_items: Optional[Sequence[str]] = None,
        activity_controls: Optional[Sequence[str]] = None,
    ) -> None:
        """Initialize ActivityCell fields and deterministic cell_sha256."""
        norm_fmt = str(source_format or self.FORMAT_HTML).strip().lower()
        self.source_format: str = (
            self.FORMAT_JSON
            if norm_fmt == self.FORMAT_JSON
            else self.FORMAT_HTML
        )
        self.header_title: str = str(header_title or "").strip()
        self.body_html: str = str(body_html or "")
        self.right_cell_html: str = str(right_cell_html or "")
        self.caption_html: str = str(caption_html or "")
        self.products: List[str] = (
            [str(p).strip() for p in products if str(p).strip()]
            if products is not None
            else self._extractProducts(self.caption_html)
        )
        self.details_urls: List[str] = (
            [str(u).strip() for u in details_urls if str(u).strip()]
            if details_urls is not None
            else self._extractUrls(self.caption_html)
        )
        self.right_image_srcs: List[str] = (
            [str(s).strip() for s in right_image_srcs if str(s).strip()]
            if right_image_srcs is not None
            else self.IMG_SRC_RE.findall(self.right_cell_html)
        )
        self.json_title: str = str(json_title or "")
        self.json_time: str = str(json_time or "").strip()
        self.json_subtitles: List[Dict[str, str]] = self._normSubtitles(
            json_subtitles
        )
        self.json_attached_files: List[str] = [
            str(f).strip()
            for f in (json_attached_files or ())
            if str(f).strip()
        ]
        self.json_safe_html_items: List[str] = [
            str(h) for h in (json_safe_html_items or ()) if h is not None
        ]
        self.activity_controls: List[str] = [
            str(c).strip()
            for c in (activity_controls or ())
            if str(c).strip()
        ]
        self.cell_index: int = int(cell_index)
        self.cell_sha256: str = self._resolveDigest(cell_sha256)

    def _resolveDigest(self, explicit_sha: str) -> str:
        """Compute canonical HTML or JSON SHA-256 when explicit_sha is empty."""
        if explicit_sha:
            return str(explicit_sha).strip().lower()
        if self.source_format == self.FORMAT_JSON:
            return self.jsonDigest(
                header_title=self.header_title,
                json_title=self.json_title,
                json_time=self.json_time,
                json_subtitles=self.json_subtitles,
                json_attached_files=self.json_attached_files,
                json_safe_html_items=self.json_safe_html_items,
                products=self.products,
                details_urls=self.details_urls,
                activity_controls=self.activity_controls,
            )
        return self.htmlDigest(
            self.header_title,
            self.body_html,
            self.right_cell_html,
            self.caption_html,
        )

    @staticmethod
    def htmlDigest(
        header_title: str,
        body_html: str,
        right_cell_html: str,
        caption_html: str,
    ) -> str:
        """Compute 64-hex SHA-256 over the 4 canonical HTML cell payloads."""
        joined = "\x1f".join(
            (header_title, body_html, right_cell_html, caption_html)
        )
        return hashlib.sha256(joined.encode("utf-8")).hexdigest()

    @staticmethod
    def jsonDigest(
        header_title: str,
        json_title: str,
        json_time: str,
        json_subtitles: Sequence[Mapping[str, str]],
        json_attached_files: Sequence[str],
        json_safe_html_items: Sequence[str],
        products: Sequence[str],
        details_urls: Sequence[str],
        activity_controls: Sequence[str],
    ) -> str:
        """Compute deterministic 64-hex SHA-256 over MyActivity.json fields."""
        payload = {
            "header": header_title,
            "title": json_title,
            "time": json_time,
            "subtitles": [
                {
                    "name": str(s.get("name") or ""),
                    "url": str(s.get("url") or ""),
                }
                for s in json_subtitles
            ],
            "attachedFiles": list(json_attached_files),
            "safeHtmlItem": list(json_safe_html_items),
            "products": list(products),
            "details": list(details_urls),
            "activityControls": list(activity_controls),
        }
        encoded = (
            "myactivity_json_v1\x1f"
            + json.dumps(
                payload,
                sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _normSubtitles(
        raw_subtitles: Optional[Sequence[Any]],
    ) -> List[Dict[str, str]]:
        """Normalize JSON subtitles into ordered {name, url} dictionaries."""
        if not raw_subtitles:
            return []
        normalized: List[Dict[str, str]] = []
        for entry in raw_subtitles:
            if isinstance(entry, Mapping):
                name_val = str(entry.get("name") or "")
                url_val = str(entry.get("url") or "").strip()
                if name_val or url_val:
                    normalized.append({"name": name_val, "url": url_val})
            elif isinstance(entry, str) and entry.strip():
                normalized.append({"name": entry, "url": ""})
        return normalized

    @staticmethod
    def _extractJsonUrls(raw_details: Any) -> List[str]:
        """Extract deduplicated chat or activity URLs from JSON details."""
        if not isinstance(raw_details, Sequence) or isinstance(
            raw_details, (str, bytes)
        ):
            return []
        urls: List[str] = []
        seen = set()
        for entry in raw_details:
            candidates: List[str] = []
            if isinstance(entry, Mapping):
                url_val = str(entry.get("url") or "").strip()
                name_val = str(entry.get("name") or "").strip()
                if url_val:
                    candidates.append(url_val)
                if name_val and (
                    name_val.startswith(
                        ("http://", "https://", "/app/", "/u/")
                    )
                    or "gemini.google.com/" in name_val
                ):
                    candidates.append(name_val)
            elif isinstance(entry, str) and entry.strip():
                candidates.append(entry.strip())
            for cand in candidates:
                if cand not in seen:
                    seen.add(cand)
                    urls.append(cand)
        return urls

    @classmethod
    def _stripTags(cls, raw_html: str) -> str:
        """Strip HTML tags and unescape entities into trimmed plain text."""
        no_tags = cls.TAG_STRIP_RE.sub(" ", raw_html)
        unescaped = (
            html.unescape(no_tags).replace("\xa0", " ").replace("\u2003", " ")
        )
        return " ".join(unescaped.split())

    @classmethod
    def _extractProducts(cls, caption_html: str) -> List[str]:
        """Extract product names listed under Child 4 Products section."""
        m = cls.PRODUCTS_SECTION_RE.search(caption_html)
        if not m:
            return []
        br_split = re.split(
            _LT + r"br\s*/?" + _GT, m.group(1), flags=re.IGNORECASE
        )
        items: List[str] = []
        for seg in br_split:
            cleaned = cls._stripTags(seg)
            if cleaned:
                items.append(cleaned)
        return items

    @classmethod
    def _extractUrls(cls, caption_html: str) -> List[str]:
        """Extract deduplicated href URLs under Child 4 Details section."""
        m = cls.DETAILS_SECTION_RE.search(caption_html)
        if not m:
            return []
        urls: List[str] = []
        seen = set()
        for raw_href in cls.HREF_RE.findall(m.group(1)):
            url = html.unescape(raw_href).strip()
            if url and url not in seen:
                seen.add(url)
                urls.append(url)
        return urls

    def primaryUrl(self) -> Optional[str]:
        """Return the primary Details URL or None when absent."""
        return self.details_urls[0] if self.details_urls else None

    def rightImgSrcs(self) -> List[str]:
        """Return non-placeholder local image src paths from Child 3."""
        return [
            s
            for s in self.right_image_srcs
            if s
            and not s.startswith(
                ("about:", "data:", "javascript:", "http://", "https://")
            )
        ]

    @classmethod
    def fromHtmlFragment(
        cls, fragment_html: str, cell_index: int = 0
    ) -> "ActivityCell":
        """Parse inner HTML following an outer-cell tag into ActivityCell."""
        if cls.BODY_CELL_MARKER not in fragment_html:
            raise ValueError(
                f"Cell #{cell_index} is missing content-cell body marker."
            )
        before_body, after_body_open = fragment_html.split(
            cls.BODY_CELL_MARKER, 1
        )

        header_title = ""
        if cls.HEADER_CELL_MARKER in before_body:
            hdr_part = before_body.split(cls.HEADER_CELL_MARKER, 1)[1]
            hdr_inner = hdr_part.split(_LT + "/div" + _GT, 1)[0]
            header_title = cls._stripTags(hdr_inner)

        if cls.RIGHT_CELL_MARKER not in after_body_open:
            raise ValueError(
                f"Cell #{cell_index} is missing right content-cell marker."
            )
        body_html, after_right_open = after_body_open.split(
            cls.RIGHT_CELL_MARKER, 1
        )

        if cls.CAPTION_CELL_MARKER not in after_right_open:
            raise ValueError(
                f"Cell #{cell_index} is missing caption content-cell marker."
            )
        right_cell_html, caption_and_tail = after_right_open.split(
            cls.CAPTION_CELL_MARKER, 1
        )

        close_idx = caption_and_tail.rfind(cls.CELL_CLOSE_TRIPLE)
        if close_idx != -1:
            caption_html = caption_and_tail[ : close_idx]
        else:
            div_close = caption_and_tail.find(_LT + "/div" + _GT)
            caption_html = (
                caption_and_tail[ : div_close]
                if div_close != -1
                else caption_and_tail
            )

        return cls(
            header_title=header_title,
            body_html=body_html,
            right_cell_html=right_cell_html,
            caption_html=caption_html,
            cell_index=cell_index,
        )

    @staticmethod
    def _extractJsonArrays(
        item: Mapping[str, Any],
    ) -> Tuple[List[str], List[str], List[str], List[str]]:
        """Extract attachedFiles, safeHtmlItem, products, and controls lists."""
        raw_att = item.get("attachedFiles") or ()
        attached: List[str] = []
        if isinstance(raw_att, Sequence) and not isinstance(
            raw_att, (str, bytes)
        ):
            for entry in raw_att:
                val = (
                    str(entry.get("url") or entry.get("name") or "").strip()
                    if isinstance(entry, Mapping)
                    else str(entry or "").strip()
                )
                if val:
                    attached.append(val)

        raw_safe = item.get("safeHtmlItem") or ()
        safe_items: List[str] = []
        if isinstance(raw_safe, Sequence) and not isinstance(
            raw_safe, (str, bytes)
        ):
            for entry in raw_safe:
                if isinstance(entry, Mapping):
                    if "html" in entry and entry.get("html") is not None:
                        safe_items.append(str(entry["html"]))
                elif isinstance(entry, str):
                    safe_items.append(entry)

        raw_prod = item.get("products") or ()
        products = (
            [str(p).strip() for p in raw_prod if str(p).strip()]
            if isinstance(raw_prod, Sequence)
            and not isinstance(raw_prod, (str, bytes))
            else []
        )
        raw_ctrl = item.get("activityControls") or ()
        controls = (
            [str(c).strip() for c in raw_ctrl if str(c).strip()]
            if isinstance(raw_ctrl, Sequence)
            and not isinstance(raw_ctrl, (str, bytes))
            else []
        )
        return attached, safe_items, products, controls

    @classmethod
    def fromJsonItem(
        cls, item: Mapping[str, Any], cell_index: int = 0
    ) -> "ActivityCell":
        """Hydrate ActivityCell directly from one MyActivity.json object."""
        if not isinstance(item, Mapping):
            raise ValueError(
                f"JSON cell #{cell_index} must be a dict, got {type(item).__name__}."
            )
        attached, safe_items, products, controls = cls._extractJsonArrays(item)
        return cls(
            header_title=str(item.get("header") or "").strip(),
            body_html="",
            right_cell_html="",
            caption_html="",
            products=products,
            details_urls=cls._extractJsonUrls(item.get("details")),
            right_image_srcs=[],
            cell_index=cell_index,
            source_format=cls.FORMAT_JSON,
            json_title=str(item.get("title") or "").replace("\r\n", "\n"),
            json_time=str(item.get("time") or "").strip(),
            json_subtitles=cls._normSubtitles(item.get("subtitles")),
            json_attached_files=attached,
            json_safe_html_items=safe_items,
            activity_controls=controls,
        )

    def toRecordDict(self) -> Dict[str, Any]:
        """Serialize ActivityCell for deduplicated Tier-1 stream-CAS storage."""
        record: Dict[str, Any] = {
            "cell_sha256": self.cell_sha256,
            "header_title": self.header_title,
            "body_html": self.body_html,
            "right_cell_html": self.right_cell_html,
            "caption_html": self.caption_html,
            "products": list(self.products),
            "details_urls": list(self.details_urls),
            "right_image_srcs": list(self.right_image_srcs),
        }
        if self.source_format == self.FORMAT_JSON:
            record["source_format"] = self.FORMAT_JSON
            record["json_title"] = self.json_title
            record["json_time"] = self.json_time
            record["json_subtitles"] = [dict(s) for s in self.json_subtitles]
            record["json_attached_files"] = list(self.json_attached_files)
            record["json_safe_html_items"] = list(self.json_safe_html_items)
            record["activity_controls"] = list(self.activity_controls)
        return record

    @classmethod
    def fromRecordDict(
        cls, raw: Mapping[str, Any], cell_index: int = 0
    ) -> "ActivityCell":
        """Hydrate ActivityCell from a serialized Tier-1 stream-CAS dict."""
        return cls(
            header_title=str(raw.get("header_title") or ""),
            body_html=str(raw.get("body_html") or ""),
            right_cell_html=str(raw.get("right_cell_html") or ""),
            caption_html=str(raw.get("caption_html") or ""),
            products=raw.get("products"),
            details_urls=raw.get("details_urls"),
            right_image_srcs=raw.get("right_image_srcs"),
            cell_sha256=str(raw.get("cell_sha256") or ""),
            cell_index=cell_index,
            source_format=str(raw.get("source_format") or cls.FORMAT_HTML),
            json_title=str(raw.get("json_title") or ""),
            json_time=str(raw.get("json_time") or ""),
            json_subtitles=raw.get("json_subtitles"),
            json_attached_files=raw.get("json_attached_files"),
            json_safe_html_items=raw.get("json_safe_html_items"),
            activity_controls=raw.get("activity_controls"),
        )


for _ac_alias, _ac_target in (
    ("compute_canonical_digest", "htmlDigest"),
    ("compute_json_canonical_digest", "jsonDigest"),
    ("primary_details_url", "primaryUrl"),
    ("valid_right_image_srcs", "rightImgSrcs"),
    ("from_outer_cell_fragment", "fromHtmlFragment"),
    ("from_json_item", "fromJsonItem"),
    ("to_record_dict", "toRecordDict"),
    ("from_record_dict", "fromRecordDict"),
    ("_normalize_json_subtitles", "_normSubtitles"),
    ("_extract_json_details_urls", "_extractJsonUrls"),
    ("_strip_tags_clean", "_stripTags"),
    ("_extract_products", "_extractProducts"),
    ("_extract_details_urls", "_extractUrls"),
):
    setattr(ActivityCell, _ac_alias, getattr(ActivityCell, _ac_target))
