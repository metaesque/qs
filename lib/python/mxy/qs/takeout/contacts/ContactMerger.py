"""E.164 phone normalizer and lossless cross-snapshot contact union-merger."""

import hashlib
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple


class ContactMerger:
    """Normalizes contact identifiers and union-merges vCards into persons."""

    DEFAULT_COUNTRY_CODE = "1"
    MIN_E164_DIGITS = 7
    MAX_E164_DIGITS = 15
    EXT_RE = re.compile(
        r"(?:;ext=|\s*(?:ext\.?|extension|x|#)\s*)(\d{1,8})\s*$",
        re.IGNORECASE,
    )
    TEL_PREFIX_RE = re.compile(r"^tel:", re.IGNORECASE)
    SPACE_RE = re.compile(r"\s+")
    NON_DIGIT_RE = re.compile(r"\D+")
    N_KEYS = ("family", "given", "middle", "prefix", "suffix")
    ADR_KEYS = (
        "po_box",
        "extended",
        "street",
        "city",
        "region",
        "postal_code",
        "country",
    )

    @classmethod
    def normEmail(cls, raw: str) -> str:
        """Trim, strip mailto prefix, and lowercase an email address."""
        val = str(raw or "").strip()
        if val.lower().startswith("mailto:"):
            val = val[7:].strip()
        val = val.strip("<>").strip()
        if "@" not in val:
            return ""
        return val.lower()

    @classmethod
    def normName(cls, raw: str) -> str:
        """Normalize a display name for case-insensitive equality matching."""
        cleaned = cls.SPACE_RE.sub(" ", str(raw or "").strip())
        return cleaned.casefold()

    @classmethod
    def normPhone(
        cls, raw: str, default_cc: str = DEFAULT_COUNTRY_CODE
    ) -> Dict[str, str]:
        """Normalize a raw phone string to canonical E.164 while keeping raw."""
        raw_str = str(raw or "").strip()
        body = cls.TEL_PREFIX_RE.sub("", raw_str).strip()
        ext = ""
        ext_match = cls.EXT_RE.search(body)
        if ext_match:
            ext = ext_match.group(1)
            body = body[: ext_match.start()].strip()
        has_plus = body.startswith("+")
        digits = cls.NON_DIGIT_RE.sub("", body)
        cc = cls.NON_DIGIT_RE.sub("", str(default_cc or cls.DEFAULT_COUNTRY_CODE))
        e164 = cls._digitsToE164(digits, has_plus=has_plus, cc=cc)
        return {"raw": raw_str, "e164": e164, "ext": ext, "digits": digits}

    @classmethod
    def _digitsToE164(cls, digits: str, *, has_plus: bool, cc: str) -> str:
        """Convert stripped phone digits and prefix hints into E.164 or empty."""
        if len(digits) < cls.MIN_E164_DIGITS:
            return ""
        if has_plus:
            if cls._validE164Digits(digits):
                return f"+{digits}"
            return ""
        if digits.startswith("011") and cls._validE164Digits(digits[3:]):
            return f"+{digits[3:]}"
        if digits.startswith("00") and cls._validE164Digits(digits[2:]):
            return f"+{digits[2:]}"
        if cc == "1":
            if len(digits) == 10 and digits[0] not in ("0", "1"):
                return f"+1{digits}"
            if len(digits) == 11 and digits.startswith("1") and digits[1] not in ("0", "1"):
                return f"+{digits}"
            return ""
        if cc:
            if digits.startswith("0") and cls._validE164Digits(cc + digits[1:]):
                return f"+{cc}{digits[1:]}"
            if digits.startswith(cc) and cls._validE164Digits(digits):
                return f"+{digits}"
            if cls._validE164Digits(cc + digits):
                return f"+{cc}{digits}"
        return ""

    @classmethod
    def _validE164Digits(cls, digits: str) -> bool:
        """Return True when digits satisfy ITU-T E.164 length and leading rules."""
        return (
            cls.MIN_E164_DIGITS <= len(digits) <= cls.MAX_E164_DIGITS
            and not digits.startswith("0")
        )

    @classmethod
    def personId(cls, record: Mapping[str, Any]) -> str:
        """Compute stable canonical person_id anchored to primary identifiers."""
        emails = sorted(
            {
                e["email"]
                for e in record.get("emails", ())
                if isinstance(e, Mapping) and e.get("email")
            }
        )
        if emails:
            anchor = f"email:{emails[0]}"
        else:
            phones = sorted(
                {
                    p["e164"]
                    for p in record.get("phones", ())
                    if isinstance(p, Mapping) and p.get("e164")
                }
            )
            if phones:
                anchor = f"phone:{phones[0]}"
            else:
                uids = sorted(
                    {str(u).strip() for u in record.get("uids", ()) if str(u).strip()}
                )
                if uids:
                    anchor = f"uid:{uids[0]}"
                else:
                    norm_fn = cls.normName(str(record.get("fn", "")))
                    if norm_fn:
                        anchor = f"name:{norm_fn}"
                    else:
                        shas = sorted(
                            {
                                str(p.get("raw_sha256", "")).strip()
                                for p in record.get("provenance", ())
                                if isinstance(p, Mapping) and p.get("raw_sha256")
                            }
                        )
                        anchor = f"card:{shas[0]}" if shas else "unknown:empty"
        digest = hashlib.sha256(anchor.encode("utf-8")).hexdigest()[:12]
        return f"person_{digest}"

    @classmethod
    def _sanitizePhotoRef(cls, item: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        """Strip raw bytes and remote URI entries; keep archived photo refs."""
        kind = str(item.get("kind", "inline")).strip().lower() or "inline"
        if kind == "uri":
            return None
        sha = str(item.get("sha256", "")).strip().lower()
        uri = str(item.get("uri", "")).strip()
        cas_path = str(item.get("cas_path", "")).strip()
        cas_rel = str(item.get("cas_rel_path", "")).strip()
        if not (sha or uri or cas_path or cas_rel):
            return None
        ref: Dict[str, Any] = {
            "kind": kind,
            "sha256": sha,
            "mime": str(item.get("mime", "")),
            "ext": str(item.get("ext", "")),
            "size_bytes": int(item.get("size_bytes", 0) or 0),
            "uri": uri,
            "cas_path": cas_path,
        }
        for key in ("filename", "label", "rel_path", "cas_rel_path", "symlink_target", "match_kind"):
            val = str(item.get(key, "")).strip()
            if val:
                ref[key] = val
        raw_lbls = [*(item.get("labels") or ()), ref.get("label", "")]
        lbls = cls._mergeStrList([], raw_lbls)
        if lbls:
            ref["labels"] = lbls
        return ref

    @classmethod
    def _extractEmails(cls, card: Mapping[str, Any]) -> List[Dict[str, Any]]:
        """Normalize raw vCard EMAIL entries into deduplicated email records."""
        out: List[Dict[str, Any]] = []
        for entry in card.get("emails", ()):
            raw = str(entry.get("value", "")).strip()
            norm = cls.normEmail(raw)
            if not norm:
                continue
            out.append(
                {
                    "email": norm,
                    "raw": raw,
                    "types": sorted({str(t).lower() for t in entry.get("types", ()) if t}),
                    "label": str(entry.get("label", "")).strip(),
                    "pref": entry.get("pref"),
                }
            )
        return cls._mergeEmails([], out)

    @classmethod
    def _extractPhones(
        cls, card: Mapping[str, Any], default_cc: str
    ) -> List[Dict[str, Any]]:
        """Normalize raw vCard TEL entries into deduplicated E.164 records."""
        out: List[Dict[str, Any]] = []
        for entry in card.get("phones", ()):
            raw = str(entry.get("value", "")).strip()
            if not raw:
                continue
            info = cls.normPhone(raw, default_cc=default_cc)
            out.append(
                {
                    "raw": info["raw"],
                    "e164": info["e164"],
                    "ext": info["ext"],
                    "digits": info["digits"],
                    "types": sorted({str(t).lower() for t in entry.get("types", ()) if t}),
                    "label": str(entry.get("label", "")).strip(),
                    "pref": entry.get("pref"),
                }
            )
        return cls._mergePhones([], out)

    @classmethod
    def fromCard(
        cls,
        card: Mapping[str, Any],
        *,
        default_cc: str = DEFAULT_COUNTRY_CODE,
        seen_at: str = "",
        snapshot_id: str = "",
        photo_refs: Optional[Sequence[Mapping[str, Any]]] = None,
        label: str = "",
    ) -> Dict[str, Any]:
        """Convert one parsed VcardParser card into a canonical person record."""
        fn = str(card.get("fn", "")).strip()
        n_raw = card.get("n") if isinstance(card.get("n"), Mapping) else {}
        n_clean = {k: str(n_raw.get(k, "")).strip() for k in cls.N_KEYS}
        if not fn:
            fn = " ".join(
                p for p in (n_clean["given"], n_clean["middle"], n_clean["family"]) if p
            ).strip()
        uid = str(card.get("uid", "")).strip()
        rev = str(card.get("rev", "")).strip()
        rev_source = str(card.get("rev_source", "")).strip()
        ts_vals = sorted(t for t in (seen_at.strip(), rev) if t)
        src_photos = list(
            photo_refs if photo_refs is not None else card.get("photos", ())
        )
        url_cands = list(card.get("photo_urls", ())) + [
            str(p.get("uri", ""))
            for p in src_photos
            if isinstance(p, Mapping)
            and str(p.get("kind", "")).strip().lower() == "uri"
        ]
        cleaned_photos = [
            ref for item in src_photos if (ref := cls._sanitizePhotoRef(item)) is not None
        ]
        labels = cls._mergeStrList(
            [label, card.get("label", "")], card.get("labels", ())
        )
        prov: List[Dict[str, Any]] = []
        if card.get("raw_sha256") or card.get("source_path") or snapshot_id:
            prov_row: Dict[str, Any] = {
                "raw_sha256": str(card.get("raw_sha256", "")),
                "source_path": str(card.get("source_path", "")),
                "card_index": int(card.get("card_index", 0) or 0),
                "snapshot_id": str(snapshot_id or ""),
                "seen_at": seen_at.strip(),
            }
            card_lbl = str(label or card.get("label") or "").strip()
            if card_lbl:
                prov_row["label"] = card_lbl
            prov.append(prov_row)
        person: Dict[str, Any] = {
            "person_id": "",
            "uids": [uid] if uid else [],
            "fn": fn,
            "alt_names": [],
            "n": n_clean,
            "nicknames": cls._mergeStrList([], card.get("nicknames", ())),
            "org": cls._mergeStrList([], card.get("org", ())),
            "title": str(card.get("title", "")).strip(),
            "role": str(card.get("role", "")).strip(),
            "bday": str(card.get("bday", "")).strip(),
            "anniversary": str(card.get("anniversary", "")).strip(),
            "emails": cls._extractEmails(card),
            "phones": cls._extractPhones(card, default_cc),
            "addresses": cls._mergeAddresses([], card.get("addresses", ())),
            "urls": cls._mergeTaggedVal([], card.get("urls", ())),
            "impps": cls._mergeTaggedVal([], card.get("impps", ())),
            "social_profiles": cls._mergeTaggedVal([], card.get("social_profiles", ())),
            "notes": cls._mergeStrList([], card.get("notes", ())),
            "categories": cls._mergeStrList([], card.get("categories", ())),
            "labels": labels,
            "rev": rev,
            "rev_source": rev_source,
            "photo_refs": cls._mergePhotos([], cleaned_photos),
            "photo_urls": cls._mergeStrList([], url_cands),
            "provenance": prov,
            "first_seen": ts_vals[0] if ts_vals else "",
            "last_seen": ts_vals[-1] if ts_vals else "",
        }
        person["person_id"] = cls.personId(person)
        return person

    @classmethod
    def _mergeStrList(
        cls, left: Iterable[Any], right: Iterable[Any]
    ) -> List[str]:
        """Union two string sequences preserving order and case-exact values."""
        seen: Set[str] = set()
        out: List[str] = []
        for val in list(left) + list(right):
            text = str(val or "").strip()
            key = text.casefold()
            if text and key not in seen:
                seen.add(key)
                out.append(text)
        return out

    @classmethod
    def _minPref(cls, a: Any, b: Any) -> Optional[int]:
        """Return the smaller positive integer preference or None."""
        vals = [int(v) for v in (a, b) if isinstance(v, int) or (isinstance(v, str) and v.isdigit())]
        return min(vals) if vals else None

    @classmethod
    def _mergeEmails(
        cls, left: Sequence[Mapping[str, Any]], right: Sequence[Mapping[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Union-merge normalized email records keyed by lowercase address."""
        by_key: Dict[str, Dict[str, Any]] = {}
        order: List[str] = []
        for item in list(left) + list(right):
            addr = cls.normEmail(str(item.get("email") or item.get("raw") or ""))
            if not addr:
                continue
            if addr not in by_key:
                order.append(addr)
                by_key[addr] = {
                    "email": addr,
                    "raw": str(item.get("raw") or addr),
                    "types": sorted({str(t).lower() for t in item.get("types", ()) if t}),
                    "label": str(item.get("label", "")).strip(),
                    "pref": cls._minPref(item.get("pref"), None),
                }
            else:
                cur = by_key[addr]
                cur["types"] = sorted(
                    set(cur["types"]) | {str(t).lower() for t in item.get("types", ()) if t}
                )
                if not cur["label"] and item.get("label"):
                    cur["label"] = str(item["label"]).strip()
                cur["pref"] = cls._minPref(cur["pref"], item.get("pref"))
        return [by_key[k] for k in order]

    @classmethod
    def _mergePhones(
        cls, left: Sequence[Mapping[str, Any]], right: Sequence[Mapping[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Union-merge phone records keyed by canonical E.164 or raw digits."""
        by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
        order: List[Tuple[str, str]] = []
        for item in list(left) + list(right):
            e164 = str(item.get("e164", "")).strip()
            digits = str(item.get("digits", "")).strip()
            raw = str(item.get("raw", "")).strip()
            ext = str(item.get("ext", "")).strip()
            key = (e164 or digits or raw, ext)
            if not key[0]:
                continue
            if key not in by_key:
                order.append(key)
                by_key[key] = {
                    "raw": raw or e164,
                    "e164": e164,
                    "ext": ext,
                    "digits": digits,
                    "types": sorted({str(t).lower() for t in item.get("types", ()) if t}),
                    "label": str(item.get("label", "")).strip(),
                    "pref": cls._minPref(item.get("pref"), None),
                }
            else:
                cur = by_key[key]
                cur["types"] = sorted(
                    set(cur["types"]) | {str(t).lower() for t in item.get("types", ()) if t}
                )
                if not cur["label"] and item.get("label"):
                    cur["label"] = str(item["label"]).strip()
                cur["pref"] = cls._minPref(cur["pref"], item.get("pref"))
        return [by_key[k] for k in order]

    @classmethod
    def _mergeAddresses(
        cls, left: Sequence[Mapping[str, Any]], right: Sequence[Mapping[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Union-merge structured 7-field or 8-field postal addresses."""
        by_key: Dict[Tuple[str, ...], Dict[str, Any]] = {}
        order: List[Tuple[str, ...]] = []
        for item in list(left) + list(right):
            vals = {k: str(item.get(k, "")).strip() for k in cls.ADR_KEYS}
            raw_ext = item.get("extra")
            extra = (
                [str(x).strip() for x in raw_ext]
                if isinstance(raw_ext, (list, tuple))
                else []
            )
            if not any(vals.values()) and not any(extra):
                continue
            key = tuple(vals[k].casefold() for k in cls.ADR_KEYS) + tuple(
                x.casefold() for x in extra
            )
            if key not in by_key:
                order.append(key)
                row: Dict[str, Any] = {
                    **vals,
                    "types": sorted({str(t).lower() for t in item.get("types", ()) if t}),
                    "label": str(item.get("label", "")).strip(),
                    "pref": cls._minPref(item.get("pref"), None),
                }
                if extra:
                    row["extra"] = extra
                by_key[key] = row
            else:
                cur = by_key[key]
                cur["types"] = sorted(
                    set(cur["types"]) | {str(t).lower() for t in item.get("types", ()) if t}
                )
                if not cur["label"] and item.get("label"):
                    cur["label"] = str(item["label"]).strip()
        return [by_key[k] for k in order]

    @classmethod
    def _mergeTaggedVal(
        cls, left: Sequence[Mapping[str, Any]], right: Sequence[Mapping[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Union-merge URL, IMPP, or social_profile entries by value."""
        by_key: Dict[str, Dict[str, Any]] = {}
        order: List[str] = []
        for item in list(left) + list(right):
            val = str(item.get("value", "")).strip()
            if not val:
                continue
            key = val.casefold()
            if key not in by_key:
                order.append(key)
                by_key[key] = {
                    "value": val,
                    "types": sorted({str(t).lower() for t in item.get("types", ()) if t}),
                    "label": str(item.get("label", "")).strip(),
                }
            else:
                cur = by_key[key]
                cur["types"] = sorted(
                    set(cur["types"]) | {str(t).lower() for t in item.get("types", ()) if t}
                )
                if not cur["label"] and item.get("label"):
                    cur["label"] = str(item["label"]).strip()
        return [by_key[k] for k in order]

    @classmethod
    def _mergePhotos(
        cls, left: Sequence[Mapping[str, Any]], right: Sequence[Mapping[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Union-merge contact photo references keyed by SHA-256, CAS, or URI."""
        by_key: Dict[str, Dict[str, Any]] = {}
        order: List[str] = []
        for raw_item in list(left) + list(right):
            ref = cls._sanitizePhotoRef(raw_item)
            if ref is None:
                continue
            key = ref["sha256"] or ref.get("cas_rel_path", "") or ref["cas_path"] or ref["uri"]
            if key not in by_key:
                order.append(key)
                by_key[key] = ref
            else:
                cur = by_key[key]
                for field in (
                    "mime", "ext", "uri", "cas_path", "filename",
                    "label", "rel_path", "cas_rel_path", "symlink_target", "match_kind",
                ):
                    if not cur.get(field) and ref.get(field):
                        cur[field] = ref[field]
                if not cur["size_bytes"] and ref["size_bytes"]:
                    cur["size_bytes"] = ref["size_bytes"]
                lbls = cls._mergeStrList(cur.get("labels", ()), ref.get("labels", ()))
                if lbls:
                    cur["labels"] = lbls
        return [by_key[k] for k in order]

    @classmethod
    def _mergeProvenance(
        cls, left: Sequence[Mapping[str, Any]], right: Sequence[Mapping[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Union-merge card provenance rows keyed by sha256, path, and snap."""
        seen: Set[Tuple[str, str, str, int]] = set()
        out: List[Dict[str, Any]] = []
        for item in list(left) + list(right):
            row = {
                "raw_sha256": str(item.get("raw_sha256", "")),
                "source_path": str(item.get("source_path", "")),
                "card_index": int(item.get("card_index", 0) or 0),
                "snapshot_id": str(item.get("snapshot_id", "")),
                "seen_at": str(item.get("seen_at", "")),
            }
            key = (
                row["raw_sha256"],
                row["source_path"],
                row["snapshot_id"],
                row["card_index"],
            )
            if key not in seen:
                seen.add(key)
                out.append(row)
        return out

    @classmethod
    def _pickDisplayName(
        cls, left: Mapping[str, Any], right: Mapping[str, Any]
    ) -> Tuple[str, List[str]]:
        """Select primary display name and preserve alternate observed names."""
        cands = cls._mergeStrList(
            [left.get("fn", ""), *left.get("alt_names", ())],
            [right.get("fn", ""), *right.get("alt_names", ())],
        )
        if not cands:
            return ("", [])
        ranked = sorted(
            cands, key=lambda s: ("@" in s, -len(s), s.casefold())
        )
        primary = ranked[0]
        alts = [n for n in cands if n.casefold() != primary.casefold()]
        return (primary, alts)

    @staticmethod
    def _pickRev(
        base: Mapping[str, Any], incoming: Mapping[str, Any]
    ) -> Tuple[str, str]:
        """Choose authoritative REV preferring explicit vcard over fallback."""
        b_rev = str(base.get("rev", "")).strip()
        i_rev = str(incoming.get("rev", "")).strip()
        b_src = str(base.get("rev_source", "")).strip()
        i_src = str(incoming.get("rev_source", "")).strip()
        if b_rev and i_rev:
            if b_src == "vcard" and i_src == "fallback":
                return (b_rev, "vcard")
            if i_src == "vcard" and b_src == "fallback":
                return (i_rev, "vcard")
            return (i_rev, i_src) if i_rev >= b_rev else (b_rev, b_src)
        if b_rev:
            return (b_rev, b_src)
        if i_rev:
            return (i_rev, i_src)
        return ("", "")

    @classmethod
    def mergePair(
        cls, base: Mapping[str, Any], incoming: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """Losslessly union-merge two canonical person records into one."""
        primary_fn, alt_names = cls._pickDisplayName(base, incoming)
        base_n = base.get("n") if isinstance(base.get("n"), Mapping) else {}
        inc_n = incoming.get("n") if isinstance(incoming.get("n"), Mapping) else {}
        merged_n = {
            k: str(base_n.get(k, "")).strip() or str(inc_n.get(k, "")).strip()
            for k in cls.N_KEYS
        }
        rev, rev_source = cls._pickRev(base, incoming)
        seen_vals = sorted(
            t
            for t in (
                str(base.get("first_seen", "")).strip(),
                str(base.get("last_seen", "")).strip(),
                str(incoming.get("first_seen", "")).strip(),
                str(incoming.get("last_seen", "")).strip(),
                str(base.get("rev", "")).strip(),
                str(incoming.get("rev", "")).strip(),
            )
            if t
        )
        legacy_urls = [
            str(p.get("uri", ""))
            for p in (*base.get("photo_refs", ()), *incoming.get("photo_refs", ()))
            if isinstance(p, Mapping)
            and str(p.get("kind", "")).strip().lower() == "uri"
        ]
        merged: Dict[str, Any] = {
            "person_id": "",
            "uids": sorted(set(cls._mergeStrList(base.get("uids", ()), incoming.get("uids", ())))),
            "fn": primary_fn,
            "alt_names": alt_names,
            "n": merged_n,
            "nicknames": cls._mergeStrList(base.get("nicknames", ()), incoming.get("nicknames", ())),
            "org": cls._mergeStrList(base.get("org", ()), incoming.get("org", ())),
            "title": str(base.get("title", "")).strip() or str(incoming.get("title", "")).strip(),
            "role": str(base.get("role", "")).strip() or str(incoming.get("role", "")).strip(),
            "bday": str(base.get("bday", "")).strip() or str(incoming.get("bday", "")).strip(),
            "anniversary": (
                str(base.get("anniversary", "")).strip()
                or str(incoming.get("anniversary", "")).strip()
            ),
            "emails": cls._mergeEmails(base.get("emails", ()), incoming.get("emails", ())),
            "phones": cls._mergePhones(base.get("phones", ()), incoming.get("phones", ())),
            "addresses": cls._mergeAddresses(base.get("addresses", ()), incoming.get("addresses", ())),
            "urls": cls._mergeTaggedVal(base.get("urls", ()), incoming.get("urls", ())),
            "impps": cls._mergeTaggedVal(base.get("impps", ()), incoming.get("impps", ())),
            "social_profiles": cls._mergeTaggedVal(
                base.get("social_profiles", ()), incoming.get("social_profiles", ())
            ),
            "notes": cls._mergeStrList(base.get("notes", ()), incoming.get("notes", ())),
            "categories": cls._mergeStrList(base.get("categories", ()), incoming.get("categories", ())),
            "labels": cls._mergeStrList(base.get("labels", ()), incoming.get("labels", ())),
            "rev": rev,
            "rev_source": rev_source,
            "photo_refs": cls._mergePhotos(base.get("photo_refs", ()), incoming.get("photo_refs", ())),
            "photo_urls": cls._mergeStrList(
                [*base.get("photo_urls", ()), *legacy_urls],
                incoming.get("photo_urls", ()),
            ),
            "provenance": cls._mergeProvenance(base.get("provenance", ()), incoming.get("provenance", ())),
            "first_seen": seen_vals[0] if seen_vals else "",
            "last_seen": seen_vals[-1] if seen_vals else "",
        }
        merged["person_id"] = cls.personId(merged)
        return merged

    @classmethod
    def _idSets(
        cls, person: Mapping[str, Any]
    ) -> Tuple[Set[str], Set[str], Set[str], Set[str]]:
        """Extract (uids, emails, e164_phones, norm_names) lookup sets."""
        uids = {str(u).strip() for u in person.get("uids", ()) if str(u).strip()}
        emails = {
            e["email"]
            for e in person.get("emails", ())
            if isinstance(e, Mapping) and e.get("email")
        }
        phones = {
            p["e164"]
            for p in person.get("phones", ())
            if isinstance(p, Mapping) and p.get("e164")
        }
        names = {
            cls.normName(n)
            for n in [person.get("fn", ""), *person.get("alt_names", ())]
            if cls.normName(n)
        }
        return (uids, emails, phones, names)

    @classmethod
    def _hasIdConflict(
        cls, a: Mapping[str, Any], b: Mapping[str, Any]
    ) -> bool:
        """Return True when two persons hold disjoint non-empty unique IDs."""
        u_a, e_a, p_a, _ = cls._idSets(a)
        u_b, e_b, p_b, _ = cls._idSets(b)
        if u_a and u_b and u_a.isdisjoint(u_b):
            return True
        if e_a and e_b and e_a.isdisjoint(e_b):
            return True
        if p_a and p_b and p_a.isdisjoint(p_b):
            return True
        return False

    @classmethod
    def _findMatches(
        cls, clusters: Sequence[Dict[str, Any]], incoming: Mapping[str, Any]
    ) -> List[int]:
        """Find matching cluster indices by UID, email, phone, or safe name."""
        u_in, e_in, p_in, n_in = cls._idSets(incoming)
        strong: List[int] = []
        name_hits: List[int] = []
        for idx, cur in enumerate(clusters):
            u_c, e_c, p_c, n_c = cls._idSets(cur)
            if (u_in and not u_in.isdisjoint(u_c)) or (
                e_in and not e_in.isdisjoint(e_c)
            ) or (p_in and not p_in.isdisjoint(p_c)):
                strong.append(idx)
            elif n_in and not n_in.isdisjoint(n_c) and not cls._hasIdConflict(cur, incoming):
                name_hits.append(idx)
        return strong if strong else name_hits[:1]

    @classmethod
    def mergeAll(
        cls,
        cards: Sequence[Mapping[str, Any]],
        *,
        existing: Optional[Sequence[Mapping[str, Any]]] = None,
        default_cc: str = DEFAULT_COUNTRY_CODE,
        seen_at: str = "",
        snapshot_id: str = "",
    ) -> List[Dict[str, Any]]:
        """Union-merge parsed cards with optional existing persons deterministically."""
        clusters: List[Dict[str, Any]] = [
            dict(p) for p in (existing or ()) if isinstance(p, Mapping)
        ]
        for raw_card in cards:
            inc = (
                dict(raw_card)
                if "person_id" in raw_card and "provenance" in raw_card
                else cls.fromCard(
                    raw_card,
                    default_cc=default_cc,
                    seen_at=seen_at,
                    snapshot_id=snapshot_id,
                )
            )
            hits = cls._findMatches(clusters, inc)
            if not hits:
                clusters.append(inc)
                continue
            target = hits[0]
            merged = cls.mergePair(clusters[target], inc)
            for extra in reversed(hits[1:]):
                merged = cls.mergePair(merged, clusters.pop(extra))
            clusters[target] = merged
        clusters.sort(key=lambda p: (p.get("person_id", ""), cls.normName(p.get("fn", ""))))
        return clusters
