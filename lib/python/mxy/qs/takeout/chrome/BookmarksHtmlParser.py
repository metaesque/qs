"""O(1)-RAM streaming parser for Chrome Takeout Netscape Bookmarks.html."""

import datetime
import hashlib
from html.parser import HTMLParser
import io
import json
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, TextIO, Tuple

from mxy.qs import takeout  # ProgressReporter
from mxy.qs.streams import chrome  # UrlScrubber


class _NetscapeParser(HTMLParser):
    """Incremental HTMLParser tracking nested DL/H3 folders and A bookmarks."""

    def __init__(self) -> None:
        """Initialize folder stack and incremental bookmark queue."""
        super().__init__(convert_charrefs=True)
        self.dl_depth: int = 0
        self.folder_stack: List[str] = []
        self.folder_depths: List[int] = []
        self.pending_folder: Optional[str] = None
        self.in_h3: bool = False
        self.h3_buf: List[str] = []
        self.in_a: bool = False
        self.a_attrs: Dict[str, str] = {}
        self.a_buf: List[str] = []
        self.queue: List[Dict[str, Any]] = []

    def handle_starttag(
        self, tag: str, attrs: List[Tuple[str, Optional[str]]]
    ) -> None:
        """Track folder headings, nested lists, and bookmark anchor tags."""
        low = tag.lower()
        if low == "h3":
            self.in_h3 = True
            self.h3_buf = []
        elif low == "dl":
            self.dl_depth += 1
            if self.pending_folder is not None:
                self.folder_stack.append(self.pending_folder)
                self.folder_depths.append(self.dl_depth)
                self.pending_folder = None
        elif low == "a":
            self.in_a = True
            self.a_buf = []
            self.a_attrs = {
                str(k).lower(): str(v or "") for k, v in attrs if k
            }

    def handle_endtag(self, tag: str) -> None:
        """Close folder headings, nested lists, and enqueue parsed anchors."""
        low = tag.lower()
        if low == "h3" and self.in_h3:
            self.in_h3 = False
            label = " ".join("".join(self.h3_buf).split())
            self.pending_folder = label if label else None
            self.h3_buf = []
        elif low == "dl":
            if self.folder_depths and self.folder_depths[-1] == self.dl_depth:
                self.folder_depths.pop()
                self.folder_stack.pop()
            self.dl_depth = max(0, self.dl_depth - 1)
            self.pending_folder = None
        elif low == "a" and self.in_a:
            self.in_a = False
            title = " ".join("".join(self.a_buf).split())
            self.queue.append(
                {
                    "url": self.a_attrs.get("href", ""),
                    "title": title,
                    "folder_path": list(self.folder_stack),
                    "add_date": self.a_attrs.get("add_date", ""),
                    "last_modified": self.a_attrs.get("last_modified", ""),
                    "icon_uri": self.a_attrs.get("icon_uri", ""),
                }
            )
            self.a_attrs = {}
            self.a_buf = []

    def handle_data(self, data: str) -> None:
        """Collect text content inside active H3 or A elements."""
        if self.in_h3:
            self.h3_buf.append(data)
        elif self.in_a:
            self.a_buf.append(data)

    def drain(self) -> List[Dict[str, Any]]:
        """Return and clear all queued raw bookmark dicts."""
        items = self.queue
        self.queue = []
        return items


class BookmarksHtmlParser:
    """Streams Takeout/Chrome/Bookmarks.html in O(1) RAM with URL scrubbing."""

    BOOKMARKS_FILE = "Bookmarks.html"
    RECORD_KIND = "bookmark"
    DEFAULT_CHUNK_CHARS = 65536

    @classmethod
    def findBookmarksFile(cls, chrome_dir: Path) -> Optional[Path]:
        """Locate Bookmarks.html inside chrome_dir when present."""
        cand = Path(chrome_dir) / cls.BOOKMARKS_FILE
        return cand if cand.is_file() else None

    @classmethod
    def normTimestamp(cls, raw_sec: Any) -> Dict[str, Any]:
        """Convert Netscape ADD_DATE Unix seconds into UTC timestamp fields."""
        try:
            val = int(str(raw_sec).strip())
        except (TypeError, ValueError):
            val = 0
        if val <= 0:
            return {
                "utc_ms": 0,
                "timestamp_epoch": 0.0,
                "timestamp_utc": "",
                "date_ymd": "",
                "utc_month": "",
            }
        utc_ms = val if val > 10**12 else val * 1000
        epoch_sec = utc_ms / 1000.0
        dt = datetime.datetime.fromtimestamp(
            epoch_sec, tz=datetime.timezone.utc
        )
        return {
            "utc_ms": utc_ms,
            "timestamp_epoch": round(epoch_sec, 3),
            "timestamp_utc": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "date_ymd": dt.strftime("%Y-%m-%d"),
            "utc_month": dt.strftime("%Y-%m"),
        }

    @classmethod
    def _buildDigest(
        cls,
        url: str,
        title: str,
        folder_path: List[str],
        utc_ms: int,
    ) -> str:
        """Compute deterministic SHA-256 hex digest for one scrubbed bookmark."""
        canonical = json.dumps(
            {
                "folder_path": folder_path,
                "title": title,
                "url": url,
                "utc_ms": utc_ms,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @classmethod
    def normalizeItem(
        cls,
        raw: Mapping[str, Any],
        *,
        account: str = "",
        source_file: str = BOOKMARKS_FILE,
    ) -> Optional[Dict[str, Any]]:
        """Scrub OAuth params and normalize one parsed bookmark dict."""
        if not isinstance(raw, Mapping):
            return None
        raw_url = str(raw.get("url") or "").strip()
        if not raw_url:
            return None
        sc = chrome.UrlScrubber.scrubUrl(raw_url)
        clean_url = sc["url"]
        if not clean_url:
            return None
        folders = [
            " ".join(str(seg).split())
            for seg in (raw.get("folder_path") or ())
            if str(seg).strip()
        ]
        title = " ".join(str(raw.get("title") or "").split())
        ts = cls.normTimestamp(raw.get("add_date"))
        mod_ts = cls.normTimestamp(raw.get("last_modified"))
        raw_icon = str(raw.get("icon_uri") or "").strip()
        icon_uri = chrome.UrlScrubber.scrubUrl(raw_icon)["url"] if raw_icon else ""
        digest = cls._buildDigest(clean_url, title, folders, ts["utc_ms"])
        return {
            "record_kind": cls.RECORD_KIND,
            "account": str(account or "").strip(),
            "source_file": str(source_file or cls.BOOKMARKS_FILE).strip(),
            "bookmark_id": f"bmk_{digest[:16]}",
            "event_id": f"tko_chb_{digest[:16]}",
            "url": clean_url,
            "scheme": sc["scheme"],
            "domain": sc["domain"],
            "path": sc["path"],
            "title": title,
            "folder_path": folders,
            "folder": "/".join(folders),
            "utc_ms": ts["utc_ms"],
            "timestamp_epoch": ts["timestamp_epoch"],
            "timestamp_utc": ts["timestamp_utc"],
            "date_ymd": ts["date_ymd"],
            "utc_month": ts["utc_month"],
            "last_modified_utc": mod_ts["timestamp_utc"],
            "icon_uri": icon_uri,
            "redacted_count": sc["redacted_count"],
            "redacted_params": sc["redacted_params"],
            "content_sha256": digest,
        }

    @classmethod
    def iterStream(
        cls,
        stream: TextIO,
        *,
        account: str = "",
        source_file: str = BOOKMARKS_FILE,
        chunk_chars: int = DEFAULT_CHUNK_CHARS,
        progress: Any = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield scrubbed bookmark records from a UTF-8 HTML stream in O(1) RAM."""
        step = max(1, int(chunk_chars))
        rep = takeout.ProgressReporter.coerce(progress)
        if rep is not None and rep.scanned_entries > 0:
            rep.reset(stage=source_file)
        parser = _NetscapeParser()
        first_chunk = True
        while True:
            chunk = stream.read(step)
            if not chunk:
                break
            if first_chunk:
                if chunk.startswith("\ufeff"):
                    chunk = chunk[1:]
                first_chunk = False
                if not chunk:
                    continue
            parser.feed(chunk)
            for raw_item in parser.drain():
                norm = cls.normalizeItem(
                    raw_item, account=account, source_file=source_file
                )
                if rep is not None:
                    rep.recordEntry(stage=source_file)
                if norm is not None:
                    yield norm
        parser.close()
        for raw_item in parser.drain():
            norm = cls.normalizeItem(
                raw_item, account=account, source_file=source_file
            )
            if rep is not None:
                rep.recordEntry(stage=source_file)
            if norm is not None:
                yield norm
        if rep is not None:
            rep.finish(stage=source_file)

    @classmethod
    def iterText(
        cls,
        text: str,
        *,
        account: str = "",
        source_file: str = BOOKMARKS_FILE,
        chunk_chars: int = DEFAULT_CHUNK_CHARS,
        progress: Any = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield scrubbed bookmark records from an in-memory HTML string."""
        yield from cls.iterStream(
            io.StringIO(text),
            account=account,
            source_file=source_file,
            chunk_chars=chunk_chars,
            progress=progress,
        )

    @classmethod
    def iterFile(
        cls,
        bookmarks_path: str | Path,
        *,
        account: str = "",
        chunk_chars: int = DEFAULT_CHUNK_CHARS,
        progress: Any = None,
    ) -> Iterator[Dict[str, Any]]:
        """Yield scrubbed bookmark records from Bookmarks.html on disk."""
        path = Path(bookmarks_path)
        if not path.is_file():
            raise FileNotFoundError(f"Chrome bookmarks file not found: {path}")
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            yield from cls.iterStream(
                fh,
                account=account,
                source_file=path.name,
                chunk_chars=chunk_chars,
                progress=progress,
            )
