"""CAS attachment deduplicator and Tier-1 shard archiver for DMARC reports."""

import email
from email.message import Message
import mailbox
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from .DmarcXmlParser import DmarcXmlParser
from mxy.core import archive, mail  # CasArchiveStore, AccountConfig, ImapClient
from mxy.qs import streams  # BaseTier1Store


class DmarcReportArchiver(streams.BaseTier1Store):
    """Archives raw DMARC attachments in CAS and deduplicated reports in Tier-1."""

    STREAM_NAME: str = "dmarc"
    DEFAULT_DOMAINS: Tuple[str, ...] = ("holst.ca", "metaxy.org")
    MAIL_EXTS: Tuple[str, ...] = (".eml", ".mbox")
    DEFAULT_IMAP_QUERY: str = (
        'has:attachment (subject:"Report domain" OR subject:"Report-ID")'
    )
    DEFAULT_IMAP_DAYS: int = 30
    EXTRA_SUM_KEYS: Tuple[str, ...] = (
        "cas_created",
        "cas_deduplicated",
        "filtered_domain",
        "parse_errors",
    )

    def __init__(
        self,
        stream_cas_dir: str | Path,
        cas_store: Optional[Any] = None,
        parser: Optional[DmarcXmlParser] = None,
        domains: Optional[Sequence[str]] = None,
        account: str = "",
        clock_fn: Optional[Callable[[], str]] = None,
    ) -> None:
        """Bind Tier-1 shard root, CasArchiveStore, parser, and domain filter."""
        super().__init__(stream_cas_dir, clock_fn=clock_fn)
        self.cas_store: Any = (
            cas_store
            if cas_store is not None
            else archive.CasArchiveStore(archive_root=self.root_dir / "cas_blobs")
        )
        self.parser: DmarcXmlParser = parser if parser is not None else DmarcXmlParser()
        self.account: str = str(account or "").strip()
        self.domains: Set[str] = self._normDomains(domains)

    @staticmethod
    def _normDomains(domains: Optional[Sequence[str]]) -> Set[str]:
        """Normalize an optional sequence of monitored domain strings."""
        if not domains:
            return set()
        return {
            str(d).strip().lower().rstrip(".")
            for d in domains
            if str(d or "").strip()
        }

    @classmethod
    def _isTargetFile(cls, fp: Path) -> bool:
        """Return True if fp is a supported DMARC, .eml, or .mbox file."""
        low = fp.name.lower()
        return DmarcXmlParser.isSupportedName(low) or low.endswith(cls.MAIL_EXTS)

    def _discoverTargets(
        self, sources: Sequence[str | Path], **kwargs: Any
    ) -> List[Dict[str, Any]]:
        """Discover local .xml, .xml.gz, .zip, .eml, and .mbox source paths."""
        _ = kwargs
        found: List[Dict[str, Any]] = []
        seen: Set[Path] = set()
        for raw_src in sources:
            p = Path(raw_src).expanduser().resolve()
            cands: List[Path] = []
            if p.is_file() and self._isTargetFile(p):
                cands = [p]
            elif p.is_dir():
                cands = [
                    fp.resolve()
                    for fp in sorted(p.rglob("*"))
                    if fp.is_file() and self._isTargetFile(fp)
                ]
            for fp in cands:
                if fp in seen:
                    continue
                seen.add(fp)
                rel = fp.name
                if p.is_dir():
                    try:
                        rel = fp.relative_to(p).as_posix()
                    except ValueError:
                        rel = fp.name
                found.append({"path": fp, "rel_key": rel})
        return found

    @classmethod
    def extractMimeAttachments(
        cls, msg: Message, source_label: str = ""
    ) -> List[Tuple[str, bytes]]:
        """Extract supported DMARC attachment payloads from an email Message."""
        found: List[Tuple[str, bytes]] = []
        for part in msg.walk():
            if part.is_multipart():
                continue
            fname = str(part.get_filename() or "").strip()
            ctype = str(part.get_content_type() or "").lower()
            is_dmarc_type = ctype in (
                "application/gzip",
                "application/x-gzip",
                "application/zip",
                "application/x-zip-compressed",
                "application/xml",
                "text/xml",
            )
            if not (DmarcXmlParser.isSupportedName(fname) or is_dmarc_type):
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            eff_name = fname or cls._fallbackName(ctype, source_label, len(found))
            found.append((eff_name, bytes(payload)))
        return found

    @staticmethod
    def _fallbackName(ctype: str, label: str, idx: int) -> str:
        """Synthesize a fallback attachment filename from MIME content-type."""
        stem = Path(label).stem if label else f"dmarc_{idx}"
        if "zip" in ctype:
            return f"{stem}_{idx}.zip"
        if "gzip" in ctype:
            return f"{stem}_{idx}.xml.gz"
        return f"{stem}_{idx}.xml"

    @classmethod
    def extractPayloads(cls, fp: Path) -> List[Tuple[str, bytes]]:
        """Read raw DMARC attachment (name, bytes) pairs from a local file."""
        low = fp.name.lower()
        if low.endswith(".eml"):
            msg = email.message_from_bytes(fp.read_bytes())
            return cls.extractMimeAttachments(msg, source_label=fp.name)
        if low.endswith(".mbox"):
            out: List[Tuple[str, bytes]] = []
            mbox = mailbox.mbox(str(fp), create=False)
            try:
                for idx, msg in enumerate(mbox):
                    out.extend(
                        cls.extractMimeAttachments(
                            msg, source_label=f"{fp.name}#{idx}"
                        )
                    )
            finally:
                mbox.close()
            return out
        return [(fp.name, fp.read_bytes())]

    def _archiveAttachment(
        self,
        name: str,
        raw_bytes: bytes,
        *,
        source_kind: str,
        rel_path: str,
        account: str,
        dry_run: bool,
    ) -> Dict[str, Any]:
        """Store raw attachment bytes in CasArchiveStore (or preview on dry_run)."""
        sha256, md5, size_bytes = self.cas_store.computeBytesDigests(raw_bytes)
        if dry_run:
            exists = self.cas_store.findExistingBlob(sha256) is not None
            return {
                "created_blob": not exists,
                "sha256": sha256,
                "md5": md5,
                "size_bytes": size_bytes,
                "blob_path": "",
            }
        res = self.cas_store.storeBytes(
            raw_bytes,
            preferred_name=name,
            provenance_meta={
                "source_kind": source_kind,
                "account": account or self.account,
                "rel_path": rel_path,
                "original_name": name,
            },
        )
        return {
            "created_blob": bool(res.get("created_blob")),
            "sha256": str(res["sha256"]),
            "md5": str(res["md5"]),
            "size_bytes": int(res["size_bytes"]),
            "blob_path": str(res["blob_path"]),
        }

    def ingestPayloads(
        self,
        payloads: Sequence[Tuple[str, bytes]],
        *,
        source_kind: str = "dmarc_local",
        rel_path: str = "",
        domains: Optional[Sequence[str]] = None,
        account: str = "",
        dry_run: bool = False,
        collect_records: bool = False,
    ) -> Dict[str, Any]:
        """Archive attachments in CAS, parse RFC 7489 XML, and store in Tier-1."""
        dom_filter = self._normDomains(domains) if domains is not None else self.domains
        eff_acct = str(account or self.account).strip()
        cas_new = 0
        cas_dedup = 0
        filtered = 0
        errors: List[Dict[str, str]] = []
        parsed_recs: List[Dict[str, Any]] = []

        for name, raw_bytes in payloads:
            if not raw_bytes:
                continue
            try:
                reports = self.parser.parseBytes(raw_bytes, filename=name)
            except ValueError as exc:
                errors.append({"name": name, "error": str(exc)})
                continue
            cas_res = self._archiveAttachment(
                name,
                raw_bytes,
                source_kind=source_kind,
                rel_path=rel_path or name,
                account=eff_acct,
                dry_run=dry_run,
            )
            if cas_res["created_blob"]:
                cas_new += 1
            else:
                cas_dedup += 1
            for rep in reports:
                dom = str(rep["policy_published"]["domain"]).lower()
                if dom_filter and dom not in dom_filter:
                    filtered += 1
                    continue
                rec = dict(rep)
                rec["account"] = eff_acct
                rec["attachment_name"] = name
                rec["cas_sha256"] = cas_res["sha256"]
                rec["cas_blob_path"] = cas_res["blob_path"]
                parsed_recs.append(rec)

        novel_n, dedup_n, novel_recs = self._storeBatch(
            parsed_recs, dry_run=dry_run, id_key="logical_id"
        )
        out: Dict[str, Any] = {
            "records_parsed": len(parsed_recs),
            "novel": novel_n,
            "deduplicated": dedup_n,
            "cas_created": cas_new,
            "cas_deduplicated": cas_dedup,
            "filtered_domain": filtered,
            "parse_errors": len(errors),
            "errors": errors,
        }
        if collect_records:
            out["novel_records"] = novel_recs
        return out

    def _ingestTarget(
        self,
        target: Mapping[str, Any],
        *,
        watermarks: Dict[str, Dict[str, Any]],
        force_rescan: bool,
        dry_run: bool,
        collect_records: bool,
        progress: Any,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Ingest one discovered local file with watermark skip detection."""
        _ = progress
        fp = Path(target["path"])
        key = str(target["rel_key"])
        st = fp.stat()
        prev = watermarks.get(key)
        if (
            not force_rescan
            and prev
            and int(prev.get("size_bytes") or -1) == int(st.st_size)
            and int(prev.get("mtime_ns") or -1) == int(st.st_mtime_ns)
        ):
            return {
                "file": key,
                "action": "skip",
                "rotated": False,
                "records_parsed": 0,
                "novel": 0,
                "deduplicated": 0,
                "cas_created": 0,
                "cas_deduplicated": 0,
                "filtered_domain": 0,
                "parse_errors": 0,
                "novel_records": [] if collect_records else None,
            }

        payloads = self.extractPayloads(fp)
        res = self.ingestPayloads(
            payloads,
            source_kind="dmarc_local",
            rel_path=key,
            domains=kwargs.get("domains"),
            account=str(kwargs.get("account") or self.account),
            dry_run=dry_run,
            collect_records=collect_records,
        )
        if not dry_run:
            plan = {"size_bytes": int(st.st_size), "mtime_ns": int(st.st_mtime_ns)}
            watermarks[key] = self._buildWatermark(
                fp, plan, int(st.st_size), len(payloads)
            )
        return {
            "file": key,
            "action": "full",
            "rotated": False,
            **res,
        }

    @classmethod
    def _resolveImapAccount(
        cls,
        imap_account: str = "",
        cred_path: Optional[str | Path] = None,
        home_dir: Optional[str | Path] = None,
        environ: Optional[Mapping[str, str]] = None,
    ) -> Any:
        """Resolve AccountConfig from 0600 credentials by email, slug, or env."""
        raw = str(imap_account or "").strip()
        if "@" in raw:
            cfg, pw = mail.AccountConfig.resolveForEmail(
                raw,
                cred_path=cred_path,
                home_dir=home_dir,
                environ=environ,
            )
            if cfg is not None:
                return cfg
            if pw:
                return mail.AccountConfig(
                    account_id=raw,
                    email=raw,
                    password=pw,
                )
            raise ValueError(
                f"No 0600 mail credentials or env password found for {raw!r}."
            )
        return mail.AccountConfig.loadAccount(
            account_id=raw or None,
            cred_path=cred_path,
            home_dir=home_dir,
            environ=environ,
            fallback_env=True,
        )

    @classmethod
    def _buildImapQuery(
        cls,
        domains: Optional[Sequence[str]] = None,
        imap_query: str = "",
        imap_days: int = DEFAULT_IMAP_DAYS,
    ) -> str:
        """Build Gmail X-GM-RAW query for DMARC aggregate report messages."""
        custom = str(imap_query or "").strip()
        if custom:
            return custom
        parts: List[str] = [cls.DEFAULT_IMAP_QUERY]
        clean_doms = sorted(cls._normDomains(domains))
        if clean_doms:
            dom_expr = " OR ".join(f'"{d}"' for d in clean_doms)
            parts.append(f"({dom_expr})")
        days_n = int(imap_days or 0)
        if days_n > 0:
            parts.append(f"newer_than:{days_n}d")
        return " ".join(parts)

    def _fetchLiveImap(
        self,
        *,
        imap_client: Optional[Any] = None,
        imap_account: str = "",
        imap_mailbox: str = "",
        imap_query: str = "",
        imap_days: int = DEFAULT_IMAP_DAYS,
        domains: Optional[Sequence[str]] = None,
        imap_factory: Optional[Callable[[], Any]] = None,
        cred_path: Optional[str | Path] = None,
        home_dir: Optional[str | Path] = None,
        environ: Optional[Mapping[str, str]] = None,
    ) -> Tuple[List[bytes], Dict[str, Any]]:
        """Connect read-only via mxy.core.mail.ImapClient and PEEK raw mail."""
        if isinstance(imap_client, mail.ImapClient):
            client = imap_client
            cfg = client.account
        else:
            cfg = self._resolveImapAccount(
                imap_account=imap_account,
                cred_path=cred_path,
                home_dir=home_dir,
                environ=environ,
            )
            client = mail.ImapClient(
                account=cfg,
                imap_factory=imap_factory,
                environ=environ,
            )
        query = self._buildImapQuery(
            domains=domains if domains is not None else sorted(self.domains),
            imap_query=imap_query,
            imap_days=imap_days,
        )
        boxes: List[str] = []
        if str(imap_mailbox or "").strip():
            boxes.append(str(imap_mailbox).strip())
        else:
            if cfg is not None and cfg.all_mail_mailbox:
                boxes.append(cfg.all_mail_mailbox)
            boxes.append("INBOX")

        conn = client.connect()
        try:
            selected_box = ""
            for box in boxes:
                ok, _ = mail.ImapClient.selectMailbox(conn, box, readonly=True)
                if ok:
                    selected_box = box
                    break
            if not selected_box:
                raise RuntimeError(
                    f"Unable to select IMAP mailbox read-only: {boxes!r}."
                )
            uids = mail.ImapClient.searchRaw(conn, query)
            ordered_uids = sorted(
                uids,
                key=lambda u: int(u) if u.isdigit() else 0,
            )
            raw_map = mail.ImapClient.fetchRawMessages(conn, ordered_uids)
            ordered_msgs = [
                raw_map[u.decode("ascii", errors="ignore")]
                for u in ordered_uids
                if u.decode("ascii", errors="ignore") in raw_map
            ]
        finally:
            mail.ImapClient.safeLogout(conn)

        meta = {
            "imap_account_email": cfg.email if cfg is not None else imap_account,
            "imap_mailbox": selected_box,
            "imap_query": query,
            "imap_messages_fetched": len(ordered_msgs),
        }
        return ordered_msgs, meta

    def ingestImap(
        self,
        imap_client: Optional[Any] = None,
        *,
        fetch_fn: Optional[Callable[[], Iterable[bytes | Message | Tuple[str, bytes]]]] = None,
        imap_account: str = "",
        imap_mailbox: str = "",
        imap_query: str = "",
        imap_days: int = DEFAULT_IMAP_DAYS,
        imap_factory: Optional[Callable[[], Any]] = None,
        cred_path: Optional[str | Path] = None,
        home_dir: Optional[str | Path] = None,
        environ: Optional[Mapping[str, str]] = None,
        domains: Optional[Sequence[str]] = None,
        account: str = "",
        dry_run: bool = False,
        collect_records: bool = False,
    ) -> Dict[str, Any]:
        """Ingest DMARC attachments from live read-only IMAP or injected seam."""
        raw_items: List[Any] = []
        imap_meta: Dict[str, Any] = {
            "imap_account_email": str(imap_account or account or self.account),
            "imap_mailbox": str(imap_mailbox or ""),
            "imap_query": str(imap_query or ""),
            "imap_messages_fetched": 0,
        }
        if fetch_fn is not None:
            raw_items = list(fetch_fn())
            imap_meta["imap_messages_fetched"] = len(raw_items)
        elif imap_client is not None and not isinstance(imap_client, mail.ImapClient):
            fetcher = getattr(imap_client, "fetchDmarcMessages", None) or getattr(
                imap_client, "fetchRawMessages", None
            )
            if not callable(fetcher):
                raise ValueError(
                    "imap_client must be mail.ImapClient or expose fetchDmarcMessages()."
                )
            raw_items = list(fetcher())
            imap_meta["imap_messages_fetched"] = len(raw_items)
        elif imap_client is not None or imap_account or imap_factory is not None:
            raw_items, imap_meta = self._fetchLiveImap(
                imap_client=imap_client,
                imap_account=imap_account,
                imap_mailbox=imap_mailbox,
                imap_query=imap_query,
                imap_days=imap_days,
                domains=domains,
                imap_factory=imap_factory,
                cred_path=cred_path,
                home_dir=home_dir,
                environ=environ,
            )
        else:
            raise ValueError(
                "Provide imap_client, fetch_fn, imap_factory, or imap_account."
            )

        payloads: List[Tuple[str, bytes]] = []
        for idx, item in enumerate(raw_items):
            if isinstance(item, tuple) and len(item) == 2:
                payloads.append((str(item[0]), bytes(item[1])))
            elif isinstance(item, Message):
                payloads.extend(
                    self.extractMimeAttachments(item, source_label=f"imap_{idx}.eml")
                )
            elif isinstance(item, (bytes, bytearray)):
                msg = email.message_from_bytes(bytes(item))
                payloads.extend(
                    self.extractMimeAttachments(msg, source_label=f"imap_{idx}.eml")
                )
        res = self.ingestPayloads(
            payloads,
            source_kind="dmarc_imap",
            rel_path=f"imap:{imap_meta['imap_account_email'] or 'default'}",
            domains=domains,
            account=account or self.account,
            dry_run=dry_run,
            collect_records=collect_records,
        )
        res.update(imap_meta)
        return res

    def loadReports(
        self, domain: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Load all persisted Tier-1 DMARC reports, optionally by domain."""
        dom_filt = str(domain or "").strip().lower().rstrip(".")
        reports: List[Dict[str, Any]] = []
        for rec in self.iterRecords():
            pol = rec.get("policy_published") or {}
            if dom_filt and str(pol.get("domain") or "").lower() != dom_filt:
                continue
            reports.append(rec)
        reports.sort(
            key=lambda r: (
                int((r.get("report_metadata") or {}).get("begin_epoch") or 0),
                str(r.get("dedup_key") or ""),
            )
        )
        return reports
