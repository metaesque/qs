"""MIME tree walker, >=4 KB CAS attachment extractor, and reversible rehydrator."""

import base64
import email
import email.message
import email.policy
import hashlib
import inspect
import mimetypes
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .MboxStreamer import MboxStreamer
from mxy.qs import takeout  # HtmlConverter


class MimeExtractor:
    """Extracts >=4 KB MIME attachments to CAS with reversible stub headers."""

    DEFAULT_MIN_BYTES = 4096
    HDR_SHA256 = "X-WMC-CAS-SHA256"
    HDR_SIZE = "X-WMC-CAS-Size"
    HDR_EXT = "X-WMC-CAS-Ext"
    HDR_FILENAME = "X-WMC-CAS-Filename"
    HDR_ORIG_CT = "X-WMC-CAS-Orig-CT"
    CAS_HEADERS: Tuple[str, ...] = (
        HDR_SHA256,
        HDR_SIZE,
        HDR_EXT,
        HDR_FILENAME,
        HDR_ORIG_CT,
    )
    INLINE_TEXT_TYPES = frozenset({"text/plain", "text/html"})

    @classmethod
    def _partFilename(cls, part: email.message.Message) -> str:
        """Return RFC 2047 decoded attachment filename for part, or empty str."""
        raw_name = part.get_filename() or ""
        return MboxStreamer.decodeHeader(raw_name)

    @classmethod
    def _inferExt(cls, filename: str, content_type: str) -> str:
        """Infer normalized lowercase extension without leading dot."""
        if filename:
            suffix = Path(filename).suffix.lstrip(".").lower()
            if suffix and suffix.isalnum() and len(suffix) <= 12:
                return suffix
        guessed = mimetypes.guess_extension(str(content_type or "").lower())
        if guessed:
            cleaned = guessed.lstrip(".").lower()
            if cleaned == "jpe":
                return "jpg"
            return cleaned
        return "bin"

    @classmethod
    def _decodeTextPart(cls, part: email.message.Message) -> str:
        """Decode a text/plain or text/html MIME leaf part into str."""
        raw = part.get_payload(decode=True)
        if raw is None:
            text_val = part.get_payload()
            return str(text_val) if isinstance(text_val, str) else ""
        charset = (part.get_content_charset() or "utf-8").strip()
        try:
            return raw.decode(charset, errors="replace")
        except LookupError:
            return raw.decode("utf-8", errors="replace")

    @classmethod
    def _resolveBody(
        cls, plain_parts: List[str], html_parts: List[str]
    ) -> Dict[str, Any]:
        """Resolve primary text_body from inline text/plain or HtmlConverter."""
        plain_joined = "\n\n".join(p.strip() for p in plain_parts if p.strip())
        html_joined = "\n\n".join(h.strip() for h in html_parts if h.strip())
        if plain_joined:
            return {
                "text_body": plain_joined,
                "body_source": "text/plain",
                "html_fallback": False,
                "plain_chars": len(plain_joined),
                "html_chars": len(html_joined),
            }
        if html_joined:
            converted = takeout.HtmlConverter.htmlToMd(html_joined).strip()
            return {
                "text_body": converted,
                "body_source": "text/html",
                "html_fallback": True,
                "plain_chars": 0,
                "html_chars": len(html_joined),
            }
        return {
            "text_body": "",
            "body_source": "empty",
            "html_fallback": False,
            "plain_chars": 0,
            "html_chars": 0,
        }

    @classmethod
    def hasCasStub(cls, part: email.message.Message) -> bool:
        """Return True when part already carries an X-WMC-CAS-SHA256 header."""
        return bool(str(part.get(cls.HDR_SHA256) or "").strip())

    @classmethod
    def isExtractable(
        cls,
        part: email.message.Message,
        payload: bytes,
        min_bytes: int = DEFAULT_MIN_BYTES,
    ) -> bool:
        """Return True when leaf part qualifies for >=min_bytes CAS extraction."""
        if part.is_multipart() or cls.hasCasStub(part):
            return False
        if len(payload) < max(0, int(min_bytes)):
            return False
        disp = str(part.get_content_disposition() or "").strip().lower()
        ctype = str(part.get_content_type() or "").strip().lower()
        if disp == "attachment":
            return True
        return ctype not in cls.INLINE_TEXT_TYPES

    @classmethod
    def _callStoreBytes(
        cls,
        cas_store: Any,
        payload: bytes,
        filename: str,
        ext: str,
        account: str,
        snapshot_id: str,
        message_id: str,
        dry_run: bool,
    ) -> Dict[str, Any]:
        """Store payload bytes in CasArchiveStore honoring its declared kwargs."""
        sha = hashlib.sha256(payload).hexdigest()
        size = len(payload)
        if cas_store is None or dry_run:
            return {
                "sha256": sha,
                "size_bytes": size,
                "canonical_ext": ext,
                "cas_rel_path": f"{sha[:2]}/{sha}.{ext}",
                "status": "dry_run" if dry_run else "computed",
            }
        fn = getattr(cas_store, "storeBytes", None) or getattr(
            cas_store, "store_bytes", None
        )
        if not callable(fn):
            raise TypeError("cas_store must implement storeBytes().")
        sig = inspect.signature(fn)
        cand: Dict[str, Any] = {
            "filename": filename or f"attachment.{ext}",
            "original_filename": filename or f"attachment.{ext}",
            "logical_name": filename or f"attachment.{ext}",
            "canonical_ext": ext,
            "ext": ext,
            "source_stream": "gmail",
            "stream": "gmail",
            "account": account,
            "snapshot_id": snapshot_id,
            "source_rel_path": f"gmail/{message_id or sha[:12]}/{filename or ext}",
            "original_rel_path": f"gmail/{message_id or sha[:12]}/{filename or ext}",
            "dry_run": dry_run,
        }
        kwargs: Dict[str, Any] = {}
        for pname, param in sig.parameters.items():
            if pname in ("self", "data", "raw_bytes", "payload"):
                continue
            if pname in cand and param.kind in (
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                inspect.Parameter.KEYWORD_ONLY,
            ):
                kwargs[pname] = cand[pname]
        res = fn(payload, **kwargs)
        if isinstance(res, Mapping):
            out_sha = str(res.get("sha256") or sha).lower()
            out_ext = str(res.get("canonical_ext") or ext).lstrip(".").lower()
            rel = str(res.get("cas_rel_path") or f"{out_sha[:2]}/{out_sha}.{out_ext}")
            return {
                "sha256": out_sha,
                "size_bytes": int(res.get("size_bytes") or size),
                "canonical_ext": out_ext,
                "cas_rel_path": rel,
                "status": str(res.get("status") or "stored"),
            }
        return {
            "sha256": sha,
            "size_bytes": size,
            "canonical_ext": ext,
            "cas_rel_path": f"{sha[:2]}/{sha}.{ext}",
            "status": "stored",
        }

    @classmethod
    def _replaceWithStub(
        cls,
        part: email.message.Message,
        cas_meta: Mapping[str, Any],
        filename: str,
        orig_ct: str,
    ) -> None:
        """Replace a binary MIME part body with a reversible CAS pointer stub."""
        sha = str(cas_meta["sha256"])
        size = int(cas_meta["size_bytes"])
        ext = str(cas_meta["canonical_ext"])
        for hdr in ("Content-Type", "Content-Transfer-Encoding", *cls.CAS_HEADERS):
            if hdr in part:
                del part[hdr]
        part["Content-Type"] = 'text/plain; charset="utf-8"'
        part["Content-Transfer-Encoding"] = "7bit"
        part[cls.HDR_SHA256] = sha
        part[cls.HDR_SIZE] = str(size)
        part[cls.HDR_EXT] = ext
        part[cls.HDR_FILENAME] = filename
        part[cls.HDR_ORIG_CT] = orig_ct
        stub_body = (
            f"[WMC-CAS-STUB sha256={sha} size={size} "
            f"ext={ext} filename={filename}]\n"
        )
        part.set_payload(stub_body)

    @classmethod
    def collectParts(cls, raw_bytes: bytes) -> Dict[str, Any]:
        """Inspect MIME leaf parts read-only and return text body + attachments."""
        msg = email.message_from_bytes(raw_bytes, policy=email.policy.compat32)
        plain_parts: List[str] = []
        html_parts: List[str] = []
        attachments: List[Dict[str, Any]] = []
        for part in msg.walk():
            if part.is_multipart():
                continue
            disp = str(part.get_content_disposition() or "").strip().lower()
            ctype = str(part.get_content_type() or "").strip().lower()
            if cls.hasCasStub(part):
                attachments.append({
                    "filename": MboxStreamer.decodeHeader(
                        part.get(cls.HDR_FILENAME, "")
                    ),
                    "content_type": str(part.get(cls.HDR_ORIG_CT) or ctype),
                    "size_bytes": int(part.get(cls.HDR_SIZE) or 0),
                    "sha256": str(part.get(cls.HDR_SHA256) or "").lower(),
                    "canonical_ext": str(part.get(cls.HDR_EXT) or ""),
                    "stored_in_cas": True,
                    "content_id": str(part.get("Content-ID") or "").strip("<>"),
                })
                continue
            if disp != "attachment" and ctype == "text/plain":
                plain_parts.append(cls._decodeTextPart(part))
                continue
            if disp != "attachment" and ctype == "text/html":
                html_parts.append(cls._decodeTextPart(part))
                continue
            payload = part.get_payload(decode=True) or b""
            fname = cls._partFilename(part)
            attachments.append({
                "filename": fname,
                "content_type": ctype,
                "size_bytes": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
                "canonical_ext": cls._inferExt(fname, ctype),
                "stored_in_cas": False,
                "content_id": str(part.get("Content-ID") or "").strip("<>"),
            })
        body = cls._resolveBody(plain_parts, html_parts)
        body["attachments"] = attachments
        return body

    @classmethod
    def extractText(cls, raw_bytes: bytes) -> Dict[str, Any]:
        """Extract inline text/plain or HtmlConverter fallback Markdown text."""
        collected = cls.collectParts(raw_bytes)
        collected.pop("attachments", None)
        return collected

    @classmethod
    def extractMessage(
        cls,
        raw_bytes: bytes,
        cas_store: Optional[Any] = None,
        min_bytes: int = DEFAULT_MIN_BYTES,
        account: str = "",
        snapshot_id: str = "",
        message_id: str = "",
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Extract >=min_bytes MIME attachments to CAS and return stubbed bytes."""
        msg = email.message_from_bytes(raw_bytes, policy=email.policy.compat32)
        plain_parts: List[str] = []
        html_parts: List[str] = []
        attachments: List[Dict[str, Any]] = []
        extracted_count = 0
        extracted_bytes = 0
        inline_att_count = 0

        for part in msg.walk():
            if part.is_multipart():
                continue
            disp = str(part.get_content_disposition() or "").strip().lower()
            ctype = str(part.get_content_type() or "").strip().lower()
            if cls.hasCasStub(part):
                attachments.append({
                    "filename": MboxStreamer.decodeHeader(
                        part.get(cls.HDR_FILENAME, "")
                    ),
                    "content_type": str(part.get(cls.HDR_ORIG_CT) or ctype),
                    "size_bytes": int(part.get(cls.HDR_SIZE) or 0),
                    "sha256": str(part.get(cls.HDR_SHA256) or "").lower(),
                    "canonical_ext": str(part.get(cls.HDR_EXT) or ""),
                    "stored_in_cas": True,
                    "content_id": str(part.get("Content-ID") or "").strip("<>"),
                })
                continue
            if disp != "attachment" and ctype == "text/plain":
                plain_parts.append(cls._decodeTextPart(part))
                continue
            if disp != "attachment" and ctype == "text/html":
                html_parts.append(cls._decodeTextPart(part))
                continue
            payload = part.get_payload(decode=True) or b""
            fname = cls._partFilename(part)
            ext = cls._inferExt(fname, ctype)
            cid = str(part.get("Content-ID") or "").strip("<>")
            if cls.isExtractable(part, payload, min_bytes=min_bytes):
                orig_ct = str(part.get("Content-Type") or ctype)
                cas_meta = cls._callStoreBytes(
                    cas_store, payload, fname, ext,
                    account, snapshot_id, message_id, dry_run,
                )
                cls._replaceWithStub(part, cas_meta, fname, orig_ct)
                extracted_count += 1
                extracted_bytes += len(payload)
                attachments.append({
                    "filename": fname,
                    "content_type": ctype,
                    "size_bytes": int(cas_meta["size_bytes"]),
                    "sha256": str(cas_meta["sha256"]),
                    "canonical_ext": str(cas_meta["canonical_ext"]),
                    "cas_rel_path": str(cas_meta["cas_rel_path"]),
                    "stored_in_cas": True,
                    "content_id": cid,
                })
            else:
                inline_att_count += 1
                attachments.append({
                    "filename": fname,
                    "content_type": ctype,
                    "size_bytes": len(payload),
                    "sha256": hashlib.sha256(payload).hexdigest(),
                    "canonical_ext": ext,
                    "cas_rel_path": "",
                    "stored_in_cas": False,
                    "content_id": cid,
                })

        body = cls._resolveBody(plain_parts, html_parts)
        return {
            "stripped_bytes": msg.as_bytes(),
            "text_body": body["text_body"],
            "body_source": body["body_source"],
            "html_fallback": body["html_fallback"],
            "attachments": attachments,
            "extracted_count": extracted_count,
            "extracted_bytes": extracted_bytes,
            "inline_attachment_count": inline_att_count,
        }

    @classmethod
    def restoreMessage(
        cls,
        stripped_bytes: bytes,
        cas_store: Optional[Any] = None,
        strict: bool = False,
    ) -> Dict[str, Any]:
        """Rehydrate CAS-stubbed MIME parts back into an RFC 822 message."""
        msg = email.message_from_bytes(
            stripped_bytes, policy=email.policy.compat32
        )
        restored_count = 0
        restored_total = 0
        missing_shas: List[str] = []

        for part in msg.walk():
            if part.is_multipart() or not cls.hasCasStub(part):
                continue
            sha = str(part.get(cls.HDR_SHA256) or "").strip().lower()
            blob_path = (
                cas_store.findExistingBlob(sha)
                if cas_store is not None and hasattr(cas_store, "findExistingBlob")
                else None
            )
            if blob_path is None or not Path(blob_path).is_file():
                if strict:
                    raise FileNotFoundError(
                        f"Missing CAS blob for stub sha256={sha}"
                    )
                missing_shas.append(sha)
                continue
            raw_blob = Path(blob_path).read_bytes()
            orig_ct = str(part.get(cls.HDR_ORIG_CT) or "application/octet-stream")
            for hdr in ("Content-Type", "Content-Transfer-Encoding", *cls.CAS_HEADERS):
                if hdr in part:
                    del part[hdr]
            part["Content-Type"] = orig_ct
            part["Content-Transfer-Encoding"] = "base64"
            part.set_payload(base64.encodebytes(raw_blob).decode("ascii"))
            restored_count += 1
            restored_total += len(raw_blob)

        return {
            "restored_bytes": msg.as_bytes(),
            "restored_count": restored_count,
            "restored_bytes_total": restored_total,
            "missing_count": len(missing_shas),
            "missing_shas": missing_shas,
        }
