"""O(1)-RAM RFC 4155 mboxrd streamer and Gmail header decoder."""

import csv
import datetime
import email.header
import email.parser
import email.policy
import email.utils
import hashlib
import io
from pathlib import Path
import re
from typing import Any, BinaryIO, Dict, Iterable, Iterator, List, Optional, Sequence, Set

from mxy.qs import takeout  # ProgressReporter


class MboxStreamer:
    """Streams RFC 4155 mboxrd files in O(1) RAM with Gmail header parsing."""

    DEFAULT_IGNORED_LABELS = frozenset({
        "[Gmail]/Spam",
        "[Gmail]/Trash",
    })
    _FROM_SEP_RE = re.compile(rb"^From \S+ .+")
    _MBOXRD_UNESC_RE = re.compile(rb"^(>+)From ", re.MULTILINE)
    _MBOXRD_ESC_RE = re.compile(rb"^(>*)From ", re.MULTILINE)
    _HEADER_SPLIT_RE = re.compile(rb"\r?\n\r?\n")
    _MSG_ID_RE = re.compile(r"<[^>]+>")
    _ENVELOPE_DATE_FMTS = (
        "%a %b %d %H:%M:%S %z %Y",
        "%a %b %d %H:%M:%S %Y",
    )

    @classmethod
    def isFromSep(cls, raw_line: bytes) -> bool:
        """Return True when raw_line is an RFC 4155 From separator line."""
        return bool(cls._FROM_SEP_RE.match(raw_line))

    @classmethod
    def unescapeMboxrd(cls, raw_bytes: bytes) -> bytes:
        """Unescape one leading '>' from mboxrd-escaped >+From lines."""
        return cls._MBOXRD_UNESC_RE.sub(
            lambda m: m.group(1)[1:] + b"From ", raw_bytes
        )

    @classmethod
    def escapeMboxrd(cls, raw_bytes: bytes) -> bytes:
        """Escape >*From lines by prepending one '>' for RFC 4155 mboxrd."""
        return cls._MBOXRD_ESC_RE.sub(
            lambda m: b">" + m.group(1) + b"From ", raw_bytes
        )

    @classmethod
    def decodeHeader(cls, raw_value: Any) -> str:
        """Decode RFC 2047 encoded-word header text safely into UTF-8 str."""
        if raw_value is None:
            return ""
        text = str(raw_value).strip()
        if not text:
            return ""
        parts: List[str] = []
        try:
            chunks = email.header.decode_header(text)
        except Exception:
            return text
        for chunk, charset in chunks:
            if isinstance(chunk, bytes):
                enc = (charset or "utf-8").strip()
                try:
                    parts.append(chunk.decode(enc, errors="replace"))
                except LookupError:
                    parts.append(chunk.decode("utf-8", errors="replace"))
            else:
                parts.append(str(chunk))
        return "".join(parts).replace("\r\n", " ").replace("\n", " ").strip()

    @classmethod
    def parseLabels(cls, raw_labels: Any) -> List[str]:
        """Parse Gmail X-GM-LABELS header into deduplicated decoded labels."""
        decoded = cls.decodeHeader(raw_labels)
        if not decoded:
            return []
        try:
            row = next(csv.reader([decoded], skipinitialspace=True), [])
        except csv.Error:
            row = decoded.split(",")
        labels: List[str] = []
        seen: Set[str] = set()
        for item in row:
            cleaned = item.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                labels.append(cleaned)
        return labels

    @classmethod
    def _parseEnvelopeDate(cls, from_line: str) -> Optional[datetime.datetime]:
        """Extract fallback UTC datetime from an RFC 4155 From envelope line."""
        parts = str(from_line or "").strip().split(None, 2)
        if len(parts) < 3:
            return None
        tail = parts[2].strip()
        for fmt in cls._ENVELOPE_DATE_FMTS:
            try:
                dt = datetime.datetime.strptime(tail, fmt)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=datetime.timezone.utc)
                return dt.astimezone(datetime.timezone.utc)
            except ValueError:
                continue
        return None

    @classmethod
    def parseDate(
        cls, date_raw: str, from_line: str = ""
    ) -> Dict[str, Any]:
        """Parse RFC 2822 Date or envelope timestamp into UTC epoch fields."""
        dt: Optional[datetime.datetime] = None
        cleaned = str(date_raw or "").strip()
        if cleaned:
            try:
                parsed = email.utils.parsedate_to_datetime(cleaned)
                if parsed is not None:
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=datetime.timezone.utc)
                    dt = parsed.astimezone(datetime.timezone.utc)
            except (TypeError, ValueError, IndexError, OverflowError):
                dt = None
        if dt is None and from_line:
            dt = cls._parseEnvelopeDate(from_line)
        if dt is None:
            return {
                "timestamp_epoch_ms": 0,
                "timestamp_utc": "",
                "date_ymd": "",
            }
        epoch_ms = int(round(dt.timestamp() * 1000.0))
        return {
            "timestamp_epoch_ms": epoch_ms,
            "timestamp_utc": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "date_ymd": dt.strftime("%Y-%m-%d"),
        }

    @classmethod
    def shouldSkip(
        cls,
        labels: Sequence[str],
        ignored_labels: Optional[Iterable[str]] = None,
    ) -> bool:
        """Return True when any label matches the normalized ignored set."""
        eff_ignored = (
            cls.DEFAULT_IGNORED_LABELS
            if ignored_labels is None
            else frozenset(ignored_labels)
        )
        norm_ignored = {str(lbl).strip().lower() for lbl in eff_ignored if lbl}
        if not norm_ignored:
            return False
        for lbl in labels:
            if str(lbl or "").strip().lower() in norm_ignored:
                return True
        return False

    @classmethod
    def _extractRefs(cls, raw_refs: str) -> List[str]:
        """Extract ordered angle-bracketed Message-IDs from References."""
        found = cls._MSG_ID_RE.findall(str(raw_refs or ""))
        if found:
            return [tok.strip() for tok in found]
        return [tok.strip() for tok in str(raw_refs or "").split() if tok.strip()]

    @classmethod
    def parseHeaders(
        cls, raw_bytes: bytes, from_line: str = ""
    ) -> Dict[str, Any]:
        """Parse RFC 822 header block only without decoding MIME bodies."""
        split_m = cls._HEADER_SPLIT_RE.search(raw_bytes)
        hdr_bytes = raw_bytes[: split_m.start()] if split_m else raw_bytes
        parser = email.parser.BytesHeaderParser(policy=email.policy.compat32)
        msg = parser.parsebytes(hdr_bytes)

        gm_labels = cls.parseLabels(msg.get("X-GM-LABELS", ""))
        date_raw = cls.decodeHeader(msg.get("Date", ""))
        date_info = cls.parseDate(date_raw, from_line=from_line)
        msg_id = cls.decodeHeader(msg.get("Message-ID", ""))
        in_reply = cls.decodeHeader(msg.get("In-Reply-To", ""))
        refs = cls._extractRefs(cls.decodeHeader(msg.get("References", "")))

        decoded_headers: Dict[str, str] = {}
        for key in (
            "From",
            "To",
            "Cc",
            "Bcc",
            "Reply-To",
            "Subject",
            "Date",
            "Message-ID",
            "In-Reply-To",
            "List-Id",
            "List-Unsubscribe",
            "Precedence",
            "Auto-Submitted",
            "Feedback-ID",
            "X-Mailer",
            "X-GM-THRID",
            "X-GM-LABELS",
            "X-Gmail-Labels",
        ):
            val = msg.get(key)
            if val is not None:
                decoded_headers[key.lower()] = cls.decodeHeader(val)

        if not gm_labels and "x-gmail-labels" in decoded_headers:
            gm_labels = cls.parseLabels(decoded_headers["x-gmail-labels"])

        return {
            "message_id": msg_id,
            "in_reply_to": in_reply,
            "references": refs,
            "gm_thrid": cls.decodeHeader(msg.get("X-GM-THRID", "")),
            "gm_labels": gm_labels,
            "subject": decoded_headers.get("subject", ""),
            "from_header": decoded_headers.get("from", ""),
            "to_header": decoded_headers.get("to", ""),
            "cc_header": decoded_headers.get("cc", ""),
            "date_raw": date_raw,
            "timestamp_epoch_ms": date_info["timestamp_epoch_ms"],
            "timestamp_utc": date_info["timestamp_utc"],
            "date_ymd": date_info["date_ymd"],
            "headers": decoded_headers,
        }

    @classmethod
    def _finalizeMessage(
        cls,
        from_line_bytes: bytes,
        body_chunks: List[bytes],
        ignored_labels: Optional[Iterable[str]],
        stats_out: Optional[Dict[str, int]],
    ) -> Optional[Dict[str, Any]]:
        """Assemble one mboxrd message dict or return None if skipped."""
        if body_chunks and body_chunks[-1] in (b"\n", b"\r\n"):
            body_chunks = body_chunks[:-1]
        raw_unescaped = cls.unescapeMboxrd(b"".join(body_chunks))
        from_line = from_line_bytes.decode("utf-8", errors="replace").strip()
        meta = cls.parseHeaders(raw_unescaped, from_line=from_line)
        if stats_out is not None:
            stats_out["scanned"] = stats_out.get("scanned", 0) + 1
        if cls.shouldSkip(meta["gm_labels"], ignored_labels=ignored_labels):
            if stats_out is not None:
                stats_out["skipped_labels"] = (
                    stats_out.get("skipped_labels", 0) + 1
                )
            return None
        if stats_out is not None:
            stats_out["yielded"] = stats_out.get("yielded", 0) + 1
        meta["from_line"] = from_line
        meta["raw_bytes"] = raw_unescaped
        meta["content_sha256"] = hashlib.sha256(raw_unescaped).hexdigest()
        return meta

    @classmethod
    def iterStream(
        cls,
        stream: BinaryIO,
        ignored_labels: Optional[Iterable[str]] = None,
        progress: Any = None,
        stats_out: Optional[Dict[str, int]] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield parsed Gmail message dicts from a binary mboxrd stream."""
        rep = takeout.ProgressReporter.coerce(progress)
        cur_from: Optional[bytes] = None
        chunks: List[bytes] = []
        bytes_read = 0

        for line in stream:
            bytes_read += len(line)
            if cls.isFromSep(line) and (
                cur_from is None or not chunks or chunks[-1] in (b"\n", b"\r\n")
            ):
                if cur_from is not None:
                    rec = cls._finalizeMessage(
                        cur_from, chunks, ignored_labels, stats_out
                    )
                    if rep is not None:
                        rep.recordEntry(1, is_novel=(rec is not None))
                    if rec is not None:
                        yield rec
                cur_from = line
                chunks = []
                continue
            if cur_from is None:
                continue
            chunks.append(line)

        if cur_from is not None:
            rec = cls._finalizeMessage(
                cur_from, chunks, ignored_labels, stats_out
            )
            if rep is not None:
                rep.recordEntry(1, is_novel=(rec is not None))
            if rec is not None:
                yield rec
        if stats_out is not None:
            stats_out["bytes_read"] = bytes_read
        if rep is not None:
            rep.finish()

    @classmethod
    def iterFile(
        cls,
        mbox_path: str | Path,
        ignored_labels: Optional[Iterable[str]] = None,
        progress: Any = None,
        stats_out: Optional[Dict[str, int]] = None,
    ) -> Iterator[Dict[str, Any]]:
        """Stream an RFC 4155 mboxrd file from disk in O(1) RAM."""
        path = Path(mbox_path)
        with path.open("rb") as fh:
            yield from cls.iterStream(
                fh,
                ignored_labels=ignored_labels,
                progress=progress,
                stats_out=stats_out,
            )

    @classmethod
    def formatRecord(cls, raw_bytes: bytes, from_line: str = "") -> bytes:
        """Format raw RFC 822 bytes into an RFC 4155 mboxrd record block."""
        sep = (
            str(from_line).strip()
            if str(from_line or "").strip().startswith("From ")
            else "From MAILER-DAEMON Thu Jan 01 00:00:00 +0000 1970"
        )
        escaped = cls.escapeMboxrd(raw_bytes)
        if escaped and not escaped.endswith(b"\n"):
            escaped += b"\n"
        return sep.encode("utf-8") + b"\n" + escaped + b"\n"
