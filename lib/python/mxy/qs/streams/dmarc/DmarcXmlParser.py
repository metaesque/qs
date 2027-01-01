"""Bounded RFC 7489 DMARC aggregate report parser for .xml, .xml.gz, and .zip."""

import datetime
import gzip
import hashlib
import io
from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple
import xml.etree.ElementTree as ET
import zipfile


class DmarcXmlParser:
    """Parses RFC 7489 DMARC rua reports with size caps and XXE rejection."""

    MAX_XML_BYTES: int = 10 * 1024 * 1024
    CHUNK_BYTES: int = 65536
    MAX_ZIP_ENTRIES: int = 64
    SUPPORTED_EXTS: Tuple[str, ...] = (".xml", ".xml.gz", ".gz", ".zip")
    GZIP_MAGIC: bytes = b"\x1f\x8b"
    ZIP_MAGIC: bytes = b"PK\x03\x04"
    DOCTYPE_RE = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)

    def __init__(self, max_bytes: int = MAX_XML_BYTES) -> None:
        """Configure maximum uncompressed XML payload size in bytes."""
        limit = int(max_bytes)
        if limit <= 0:
            raise ValueError(f"max_bytes must be positive, got {max_bytes!r}.")
        self.max_bytes: int = limit

    @classmethod
    def isSupportedName(cls, filename: str) -> bool:
        """Return True if filename ends with a supported DMARC extension."""
        low = str(filename or "").strip().lower()
        return any(low.endswith(ext) for ext in cls.SUPPORTED_EXTS)

    @classmethod
    def dedupKey(cls, org_name: str, report_id: str, domain: str) -> str:
        """Build canonical lowercase (org_name, report_id, domain) key."""
        org = str(org_name or "").strip().lower()
        rid = str(report_id or "").strip()
        dom = str(domain or "").strip().lower()
        if not (org and rid and dom):
            raise ValueError(
                "DMARC dedupKey requires non-empty org_name, report_id, domain."
            )
        return f"{org}|{rid}|{dom}"

    def _readBounded(self, stream: Any, label: str) -> bytes:
        """Read stream in chunks, raising ValueError if size exceeds max_bytes."""
        chunks: List[bytes] = []
        total = 0
        while True:
            buf = stream.read(self.CHUNK_BYTES)
            if not buf:
                break
            total += len(buf)
            if total > self.max_bytes:
                raise ValueError(
                    f"DMARC payload {label!r} exceeds {self.max_bytes}B cap."
                )
            chunks.append(buf)
        return b"".join(chunks)

    def _unpackGzip(
        self, data: bytes, filename: str
    ) -> List[Tuple[str, bytes]]:
        """Decompress one gzip payload safely under max_bytes."""
        label = filename or "report.xml.gz"
        inner_name = label[:-3] if label.lower().endswith(".gz") else label
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(data), mode="rb") as gz_fh:
                raw_xml = self._readBounded(gz_fh, label)
        except (OSError, EOFError, gzip.BadGzipFile) as exc:
            raise ValueError(f"Invalid gzip DMARC payload {label!r}: {exc}") from exc
        return [(inner_name, raw_xml)]

    def _unpackZip(
        self, data: bytes, filename: str
    ) -> List[Tuple[str, bytes]]:
        """Extract XML entries from a zip archive safely under max_bytes."""
        label = filename or "report.zip"
        extracted: List[Tuple[str, bytes]] = []
        try:
            with zipfile.ZipFile(io.BytesIO(data), mode="r") as zf:
                infos = [i for i in zf.infolist() if not i.is_dir()]
                if len(infos) > self.MAX_ZIP_ENTRIES:
                    raise ValueError(
                        f"Zip {label!r} has {len(infos)} entries (> {self.MAX_ZIP_ENTRIES})."
                    )
                for info in infos:
                    if info.file_size > self.max_bytes:
                        raise ValueError(
                            f"Zip entry {info.filename!r} exceeds {self.max_bytes}B cap."
                        )
                    low = info.filename.lower()
                    if low.endswith(".xml"):
                        with zf.open(info, "r") as member:
                            extracted.append(
                                (info.filename, self._readBounded(member, info.filename))
                            )
                    elif low.endswith(".gz"):
                        with zf.open(info, "r") as member:
                            gz_bytes = self._readBounded(member, info.filename)
                        extracted.extend(self._unpackGzip(gz_bytes, info.filename))
        except zipfile.BadZipFile as exc:
            raise ValueError(f"Invalid zip DMARC payload {label!r}: {exc}") from exc
        if not extracted:
            raise ValueError(f"Zip {label!r} contained no XML DMARC reports.")
        return extracted

    def unpackPayload(
        self, data: bytes, filename: str = ""
    ) -> List[Tuple[str, bytes]]:
        """Unpack raw .xml, .xml.gz/.gz, or .zip bytes into XML payloads."""
        if not isinstance(data, (bytes, bytearray)) or not data:
            raise ValueError("DMARC payload bytes must be non-empty.")
        raw = bytes(data)
        low = str(filename or "").strip().lower()
        if raw.startswith(self.GZIP_MAGIC) or low.endswith(".gz"):
            return self._unpackGzip(raw, filename)
        if raw.startswith(self.ZIP_MAGIC) or low.endswith(".zip"):
            return self._unpackZip(raw, filename)
        if len(raw) > self.max_bytes:
            raise ValueError(
                f"DMARC XML payload {filename!r} exceeds {self.max_bytes}B cap."
            )
        return [(filename or "report.xml", raw)]

    @staticmethod
    def _stripNs(tag: str) -> str:
        """Strip optional Clark-notation XML namespace prefix from tag."""
        if "}" in tag:
            return tag.rsplit("}", 1)[1].strip().lower()
        return tag.strip().lower()

    @classmethod
    def _findChild(
        cls, parent: Optional[ET.Element], name: str
    ) -> Optional[ET.Element]:
        """Return first direct child element matching local tag name."""
        if parent is None:
            return None
        target = name.lower()
        for child in parent:
            if cls._stripNs(child.tag) == target:
                return child
        return None

    @classmethod
    def _findChildren(
        cls, parent: Optional[ET.Element], name: str
    ) -> List[ET.Element]:
        """Return all direct child elements matching local tag name."""
        if parent is None:
            return []
        target = name.lower()
        return [c for c in parent if cls._stripNs(c.tag) == target]

    @classmethod
    def _childText(
        cls, parent: Optional[ET.Element], name: str, default: str = ""
    ) -> str:
        """Return stripped text of direct child element or default."""
        child = cls._findChild(parent, name)
        if child is None or child.text is None:
            return default
        return child.text.strip()

    @staticmethod
    def _toInt(raw: str, default: int = 0) -> int:
        """Parse integer text defensively, returning default on empty/bad."""
        txt = str(raw or "").strip()
        if not txt:
            return default
        try:
            return int(txt)
        except ValueError:
            return default

    @staticmethod
    def _epochToIso(epoch: int) -> str:
        """Format Unix epoch seconds as UTC ISO-8601 timestamp string."""
        if epoch <= 0:
            return ""
        dt = datetime.datetime.fromtimestamp(epoch, tz=datetime.timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    @classmethod
    def _parseMetadata(cls, root: ET.Element) -> Dict[str, Any]:
        """Extract RFC 7489 report_metadata fields and date_range window."""
        meta = cls._findChild(root, "report_metadata")
        if meta is None:
            raise ValueError("Missing required <report_metadata> element.")
        dr = cls._findChild(meta, "date_range")
        begin_ep = cls._toInt(cls._childText(dr, "begin"), 0)
        end_ep = cls._toInt(cls._childText(dr, "end"), 0)
        org_name = cls._childText(meta, "org_name")
        report_id = cls._childText(meta, "report_id")
        if not org_name or not report_id:
            raise ValueError("DMARC report_metadata missing org_name or report_id.")
        return {
            "org_name": org_name,
            "email": cls._childText(meta, "email"),
            "extra_contact_info": cls._childText(meta, "extra_contact_info"),
            "report_id": report_id,
            "begin_epoch": begin_ep,
            "end_epoch": end_ep,
            "begin_utc": cls._epochToIso(begin_ep),
            "end_utc": cls._epochToIso(end_ep),
        }

    @classmethod
    def _parsePolicy(cls, root: ET.Element) -> Dict[str, Any]:
        """Extract RFC 7489 policy_published fields for the audited domain."""
        pol = cls._findChild(root, "policy_published")
        if pol is None:
            raise ValueError("Missing required <policy_published> element.")
        domain = cls._childText(pol, "domain").lower()
        if not domain:
            raise ValueError("DMARC policy_published missing domain.")
        return {
            "domain": domain,
            "adkim": cls._childText(pol, "adkim", "r").lower(),
            "aspf": cls._childText(pol, "aspf", "r").lower(),
            "p": cls._childText(pol, "p", "none").lower(),
            "sp": cls._childText(pol, "sp", "").lower(),
            "pct": cls._toInt(cls._childText(pol, "pct"), 100),
        }

    @classmethod
    def _parseAuthResults(
        cls, auth_el: Optional[ET.Element]
    ) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
        """Extract per-record dkim and spf auth_results lists."""
        dkim_list: List[Dict[str, str]] = []
        for el in cls._findChildren(auth_el, "dkim"):
            dkim_list.append(
                {
                    "domain": cls._childText(el, "domain").lower(),
                    "selector": cls._childText(el, "selector"),
                    "result": cls._childText(el, "result").lower(),
                }
            )
        spf_list: List[Dict[str, str]] = []
        for el in cls._findChildren(auth_el, "spf"):
            spf_list.append(
                {
                    "domain": cls._childText(el, "domain").lower(),
                    "scope": cls._childText(el, "scope", "mfrom").lower(),
                    "result": cls._childText(el, "result").lower(),
                }
            )
        return dkim_list, spf_list

    @classmethod
    def _parseRecord(cls, rec_el: ET.Element) -> Dict[str, Any]:
        """Extract one RFC 7489 record row, identifiers, and auth_results."""
        row = cls._findChild(rec_el, "row")
        pe = cls._findChild(row, "policy_evaluated")
        ids = cls._findChild(rec_el, "identifiers")
        auth = cls._findChild(rec_el, "auth_results")

        dkim_eval = cls._childText(pe, "dkim", "fail").lower()
        spf_eval = cls._childText(pe, "spf", "fail").lower()
        reasons = [
            {
                "type": cls._childText(r_el, "type").lower(),
                "comment": cls._childText(r_el, "comment"),
            }
            for r_el in cls._findChildren(pe, "reason")
        ]
        dkim_res, spf_res = cls._parseAuthResults(auth)
        return {
            "source_ip": cls._childText(row, "source_ip"),
            "count": max(0, cls._toInt(cls._childText(row, "count"), 0)),
            "disposition": cls._childText(pe, "disposition", "none").lower(),
            "dkim_eval": dkim_eval,
            "spf_eval": spf_eval,
            "aligned": (dkim_eval == "pass") or (spf_eval == "pass"),
            "reasons": reasons,
            "header_from": cls._childText(ids, "header_from").lower(),
            "envelope_from": cls._childText(ids, "envelope_from").lower(),
            "envelope_to": cls._childText(ids, "envelope_to").lower(),
            "dkim_results": dkim_res,
            "spf_results": spf_res,
        }

    def parseXml(
        self, xml_bytes: bytes, source_name: str = ""
    ) -> Dict[str, Any]:
        """Validate and parse one uncompressed RFC 7489 XML feedback payload."""
        if not xml_bytes:
            raise ValueError("Empty DMARC XML payload.")
        if len(xml_bytes) > self.max_bytes:
            raise ValueError(
                f"DMARC XML {source_name!r} exceeds {self.max_bytes}B cap."
            )
        if self.DOCTYPE_RE.search(xml_bytes):
            raise ValueError(
                f"Rejected unsafe DOCTYPE/ENTITY declaration in {source_name!r}."
            )
        try:
            root = ET.fromstring(xml_bytes)
        except ET.ParseError as exc:
            raise ValueError(f"Malformed DMARC XML {source_name!r}: {exc}") from exc

        if self._stripNs(root.tag) != "feedback":
            raise ValueError(
                f"Expected <feedback> root element, got <{root.tag}>."
            )

        meta = self._parseMetadata(root)
        policy = self._parsePolicy(root)
        records = [
            self._parseRecord(rec_el)
            for rec_el in self._findChildren(root, "record")
        ]
        d_key = self.dedupKey(meta["org_name"], meta["report_id"], policy["domain"])
        content_sha = hashlib.sha256(d_key.encode("utf-8")).hexdigest()
        xml_sha = hashlib.sha256(xml_bytes).hexdigest()
        total_msgs = sum(r["count"] for r in records)
        aligned_msgs = sum(r["count"] for r in records if r["aligned"])
        unaligned_recs = sum(1 for r in records if not r["aligned"])
        ts_utc = meta["end_utc"] or meta["begin_utc"]

        return {
            "schema_version": 1,
            "source_name": str(source_name or ""),
            "dedup_key": d_key,
            "dedup_tuple": [
                meta["org_name"].lower(),
                meta["report_id"],
                policy["domain"],
            ],
            "logical_id": f"dmarc:{content_sha[:16]}",
            "content_sha256": content_sha,
            "xml_sha256": xml_sha,
            "timestamp_utc": ts_utc,
            "report_metadata": meta,
            "policy_published": policy,
            "records": records,
            "summary": {
                "total_messages": total_msgs,
                "aligned_messages": aligned_msgs,
                "unaligned_messages": total_msgs - aligned_msgs,
                "record_count": len(records),
                "unaligned_records": unaligned_recs,
            },
        }

    def parseBytes(
        self, data: bytes, filename: str = ""
    ) -> List[Dict[str, Any]]:
        """Unpack .xml/.xml.gz/.zip bytes and parse all DMARC reports."""
        entries = self.unpackPayload(data, filename=filename)
        return [
            self.parseXml(xml_bytes, source_name=inner_name)
            for inner_name, xml_bytes in entries
        ]

    def parseFile(self, file_path: str | Path) -> List[Dict[str, Any]]:
        """Read a local .xml, .xml.gz, .gz, or .zip file and parse reports."""
        path = Path(file_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"DMARC report file not found: {path}")
        return self.parseBytes(path.read_bytes(), filename=path.name)
