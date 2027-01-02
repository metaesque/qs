"""Auto-detection and ingestion router for secondary Takeout and host streams."""

from typing import Any, Dict, List, Mapping, Optional, Sequence, Set

from mxy.qs.streams import bash, emacs  # BashCli, EmacsCli
from mxy.qs.takeout import chrome, contacts, gchat, gemini_cfg, gmail, myactivity  # ChromeTakeoutStream, ContactsStream, GchatStream, GeminiConfigStream, GmailStream, MyActivityStream


class StreamRouter:
    """Routes secondary Takeout snapshots and host stream CLI subcommands."""

    def __init__(self, paths: Any) -> None:
        """Bind qs.Paths resolver for secondary Takeout stream discovery."""
        self.paths = paths

    @classmethod
    def registerHostClis(cls, sub: Any) -> List[Any]:
        """Register host stream CLI subcommands (bash, emacs) on subparsers."""
        return [
            bash.BashCli.configureParser(sub),
            emacs.EmacsCli.configureParser(sub),
        ]

    @classmethod
    def hostCliHandlers(cls) -> Dict[str, Any]:
        """Return CLI subcommand name to runCli handler map for host streams."""
        return {
            "bash": bash.BashCli.runCli,
            "emacs": emacs.EmacsCli.runCli,
        }

    @staticmethod
    def _pendingSnaps(
        targets: Sequence[Mapping[str, Any]],
        ingested: Set[str],
        newly_unpacked: Set[str],
        skip_ingested: bool,
    ) -> List[str]:
        """Select sorted snapshot IDs needing ingestion for a secondary stream."""
        return sorted(
            {
                str(t.get("snapshot_id") or "")
                for t in targets
                if str(t.get("snapshot_id") or "")
                and (
                    (not skip_ingested)
                    or (str(t.get("snapshot_id") or "") not in ingested)
                    or (str(t.get("snapshot_id") or "") in newly_unpacked)
                )
            }
        )

    def ingestGmail(
        self,
        account: str,
        newly_unpacked: Set[str],
        remove_original: bool = True,
        skip_ingested: bool = True,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Optional[Dict[str, Any]]:
        """Auto-detect and ingest Takeout/Mail/*.mbox snapshots when present."""
        g_stream = gmail.GmailStream(paths=self.paths, account=account)
        all_targets = g_stream.discoverTargets(account=account)
        if not all_targets:
            return None
        ingested: Set[str] = set()
        if skip_ingested:
            idx = g_stream.threadStore(account).loadIndex()
            if idx is not None:
                ingested.update(
                    str(s) for s in (idx.get("ingested_snapshots") or ())
                )
        snaps = self._pendingSnaps(
            all_targets, ingested, newly_unpacked, skip_ingested
        )
        if not snaps:
            return None
        res = g_stream.ingest(
            account=account,
            snapshot_ids=snaps,
            remove_original=remove_original,
            skip_ingested=False,
            dry_run=dry_run,
            progress=progress,
        )
        inter = res.get("intermediary") or {}
        idx_doc = (
            inter.get("index")
            if isinstance(inter.get("index"), Mapping)
            else inter
        )
        raw = res.get("raw") or {}
        return {
            "snapshots_ingested": snaps,
            "stored": int(raw.get("stored", 0)),
            "deleted_monoliths": int(raw.get("deleted_monoliths", 0)),
            "thread_count": int(idx_doc.get("thread_count", 0)),
            "message_count": int(idx_doc.get("message_count", 0)),
            "exchange_units_total": int(idx_doc.get("exchange_units_total", 0)),
        }

    def ingestGchat(
        self,
        account: str,
        newly_unpacked: Set[str],
        remove_original: bool = True,
        skip_ingested: bool = True,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Optional[Dict[str, Any]]:
        """Auto-detect and ingest Takeout/Google Chat/Groups/* when present."""
        c_stream = gchat.GchatStream(paths=self.paths, account=account)
        all_targets = c_stream.discoverTargets(account=account)
        if not all_targets:
            return None
        ingested: Set[str] = set()
        if skip_ingested:
            idx = c_stream.threadStore(account).loadIndex()
            if idx is not None:
                ingested.update(
                    str(s) for s in (idx.get("ingested_snapshots") or ())
                )
        snaps = self._pendingSnaps(
            all_targets, ingested, newly_unpacked, skip_ingested
        )
        if not snaps:
            return None
        res = c_stream.ingest(
            account=account,
            snapshot_ids=snaps,
            remove_original=remove_original,
            skip_ingested=False,
            dry_run=dry_run,
            progress=progress,
        )
        inter = res.get("intermediary") or {}
        idx_doc = (
            inter.get("index")
            if isinstance(inter.get("index"), Mapping)
            else inter
        )
        raw = res.get("raw") or {}
        return {
            "snapshots_ingested": snaps,
            "stored": int(raw.get("stored", 0)),
            "deleted_monoliths": int(raw.get("deleted_monoliths", 0)),
            "mutations": int(raw.get("mutations", 0)),
            "promoted_groups": list(raw.get("promoted_groups") or ()),
            "group_count": int(idx_doc.get("group_count", 0)),
            "thread_count": int(idx_doc.get("thread_count", 0)),
            "native_topic_threads": int(idx_doc.get("native_topic_threads", 0)),
            "gap_heuristic_threads": int(
                idx_doc.get("gap_heuristic_threads", 0)
            ),
            "message_count": int(idx_doc.get("message_count", 0)),
            "output_rel_paths": list(res.get("output_rel_paths") or ()),
        }

    def ingestContacts(
        self,
        account: str,
        newly_unpacked: Set[str],
        remove_original: bool = True,
        skip_ingested: bool = True,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Optional[Dict[str, Any]]:
        """Auto-detect and ingest Takeout/Contacts/*.vcf snapshots when present."""
        k_stream = contacts.ContactsStream(paths=self.paths, account=account)
        all_targets = k_stream.discoverTargets(account=account)
        if not all_targets:
            return None
        ingested: Set[str] = set()
        if skip_ingested:
            st = k_stream.personDirectory(account).stats()
            ingested.update(
                str(s) for s in (st.get("ingested_snapshots") or ())
            )
        snaps = self._pendingSnaps(
            all_targets, ingested, newly_unpacked, skip_ingested
        )
        if not snaps:
            return None
        res = k_stream.ingest(
            account=account,
            snapshot_ids=snaps,
            remove_original=remove_original,
            skip_ingested=False,
            dry_run=dry_run,
            progress=progress,
        )
        inter = res.get("intermediary") or {}
        idx_doc = (
            inter.get("index")
            if isinstance(inter.get("index"), Mapping)
            else inter
        )
        raw = res.get("raw") or {}
        return {
            "snapshots_ingested": snaps,
            "stored": int(raw.get("stored", 0)),
            "photos_archived": int(raw.get("photos_archived", 0)),
            "deleted_monoliths": int(raw.get("deleted_monoliths", 0)),
            "person_count": int(idx_doc.get("person_count", 0)),
            "email_index_count": int(idx_doc.get("email_index_count", 0)),
            "phone_index_count": int(idx_doc.get("phone_index_count", 0)),
            "output_rel_paths": list(res.get("output_rel_paths") or ()),
        }

    def ingestMyActivity(
        self,
        account: str,
        newly_unpacked: Set[str],
        remove_original: bool = True,
        skip_ingested: bool = True,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Optional[Dict[str, Any]]:
        """Auto-detect and ingest non-Gemini Takeout/My Activity sub-streams."""
        m_stream = myactivity.MyActivityStream(paths=self.paths, account=account)
        all_targets = m_stream.discoverTargets(account=account)
        if not all_targets:
            return None
        ingested: Set[str] = set()
        if skip_ingested:
            by_snap: Dict[str, List[str]] = {}
            for tgt in all_targets:
                sid = str(tgt.get("snapshot_id") or "")
                if sid:
                    by_snap.setdefault(sid, []).append(
                        str(tgt.get("primary_format") or "")
                    )
            for sid, fmts in by_snap.items():
                if fmts and all(f == "manifest" for f in fmts):
                    ingested.add(sid)
        snaps = self._pendingSnaps(
            all_targets, ingested, newly_unpacked, skip_ingested
        )
        if not snaps:
            return None
        res = m_stream.ingest(
            account=account,
            snapshot_ids=snaps,
            remove_original=remove_original,
            skip_ingested=False,
            dry_run=dry_run,
            progress=progress,
        )
        raw = res.get("raw") or {}
        t2 = res.get("tier2") or {}
        return {
            "snapshots_ingested": snaps,
            "products_compacted": int(raw.get("products_compacted", 0)),
            "total_cells": int(raw.get("total_cells", 0)),
            "novel_cells": int(raw.get("novel_cells", 0)),
            "deleted_monoliths": int(raw.get("deleted_monoliths", 0)),
            "sidecars_archived": int(raw.get("sidecars_archived", 0)),
            "total_events": int(t2.get("total_events", 0)),
            "twins_collapsed": int(t2.get("twins_collapsed", 0)),
            "json_upgrades": int(t2.get("json_upgrades", 0)),
            "output_rel_paths": list(t2.get("written_paths") or ()),
        }

    def ingestChrome(
        self,
        account: str,
        newly_unpacked: Set[str],
        remove_original: bool = True,
        skip_ingested: bool = True,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Optional[Dict[str, Any]]:
        """Auto-detect and ingest Takeout/Chrome snapshots when present."""
        ch_stream = chrome.ChromeTakeoutStream(paths=self.paths, account=account)
        all_targets = ch_stream.discoverSnapshots(account=account)
        if not all_targets:
            return None
        ingested: Set[str] = set()
        if skip_ingested:
            for tgt in all_targets:
                sid = str(tgt.get("snapshot_id") or "")
                sources = chrome.Tier1Store.discoverSources(tgt["chrome_dir"])
                if sid and tgt.get("has_manifest") and not any(sources.values()):
                    ingested.add(sid)
        snaps = self._pendingSnaps(
            all_targets, ingested, newly_unpacked, skip_ingested
        )
        if not snaps:
            return None
        tot_rec = nov_rec = del_mon = v_add = b_add = ov_tot = 0
        rels: List[str] = []
        for sid in snaps:
            res = ch_stream.ingest(
                account=account,
                snapshot=sid,
                prune_raw=remove_original,
                dry_run=dry_run,
                progress=progress,
            )
            raw = res.get("raw") or {}
            t2 = res.get("tier2") or {}
            tot_rec += int(raw.get("total_records", 0))
            nov_rec += int(raw.get("novel_records", 0))
            del_mon += len(raw.get("pruned_files") or ())
            v_add += int(t2.get("visits_added", 0))
            b_add += int(t2.get("bookmarks_added", 0))
            ov_tot += int(t2.get("local_overlaps", 0))
            rels.extend(str(p) for p in (res.get("output_rel_paths") or ()))
        return {
            "snapshots_ingested": snaps,
            "total_records": tot_rec,
            "novel_records": nov_rec,
            "deleted_monoliths": del_mon,
            "visits_added": v_add,
            "bookmarks_added": b_add,
            "local_overlaps": ov_tot,
            "output_rel_paths": list(dict.fromkeys(rels)),
        }

    def ingestGeminiConfig(
        self,
        account: str,
        newly_unpacked: Set[str],
        remove_original: bool = True,
        skip_ingested: bool = True,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Optional[Dict[str, Any]]:
        """Auto-detect and ingest Takeout/Gemini config snapshots when present."""
        gc_stream = gemini_cfg.GeminiConfigStream(
            paths=self.paths, account=account
        )
        all_targets = gc_stream.discoverTargets(account=account)
        if not all_targets:
            return None
        ingested: Set[str] = set()
        if skip_ingested:
            idx = gc_stream.configStore(account).loadIndex()
            if idx is not None:
                ingested.update(
                    str(s) for s in (idx.get("ingested_snapshots") or ())
                )
        snaps = self._pendingSnaps(
            all_targets, ingested, newly_unpacked, skip_ingested
        )
        if not snaps:
            return None
        res = gc_stream.ingest(
            account=account,
            snapshot_ids=snaps,
            remove_original=remove_original,
            skip_ingested=False,
            dry_run=dry_run,
            progress=progress,
        )
        raw = res.get("raw") or {}
        t2 = res.get("tier2") or {}
        totals = t2.get("totals") or {}
        return {
            "snapshots_ingested": snaps,
            "novel_units": int(raw.get("novel_units", 0)),
            "deleted_monoliths": int(raw.get("deleted_raw_files", 0)),
            "mutations": int(raw.get("mutations_detected", 0)),
            "entity_count": int(totals.get("entity_count", 0)),
            "revision_count": int(totals.get("revision_count", 0)),
            "created": int(t2.get("created", 0)),
            "updated": int(t2.get("updated", 0)),
            "output_rel_paths": list(res.get("output_rel_paths") or ()),
        }

    @staticmethod
    def _stripReceipts(
        raw_sum: Optional[Dict[str, Any]], rels: List[str]
    ) -> Optional[Dict[str, Any]]:
        """Collect output_rel_paths from raw_sum and return summary without it."""
        if raw_sum is None:
            return None
        rels.extend(raw_sum.get("output_rel_paths") or ())
        return {k: v for k, v in raw_sum.items() if k != "output_rel_paths"}

    def ingestSecondary(
        self,
        account: str,
        newly_unpacked: Set[str],
        remove_original: bool = True,
        skip_ingested: bool = True,
        dry_run: bool = False,
        progress: Any = None,
    ) -> Dict[str, Any]:
        """Run auto-detected Gmail, Gchat, Contacts, MyActivity, Chrome, GeminiCfg."""
        kw = {
            "remove_original": remove_original,
            "skip_ingested": skip_ingested,
            "dry_run": dry_run,
            "progress": progress,
        }
        gmail_sum = self.ingestGmail(account, newly_unpacked, **kw)
        gchat_raw = self.ingestGchat(account, newly_unpacked, **kw)
        contacts_raw = self.ingestContacts(account, newly_unpacked, **kw)
        myact_raw = self.ingestMyActivity(account, newly_unpacked, **kw)
        chrome_raw = self.ingestChrome(account, newly_unpacked, **kw)
        gemcfg_raw = self.ingestGeminiConfig(account, newly_unpacked, **kw)
        rels: List[str] = []
        if gmail_sum is not None and not dry_run:
            gm_idx = (
                gmail.GmailStream(paths=self.paths, account=account)
                .threadStore(account)
                .indexPath()
            )
            if gm_idx.is_file():
                rels.append(self.paths.lexicalRel(gm_idx))
        gchat_sum = self._stripReceipts(gchat_raw, rels)
        contacts_sum = self._stripReceipts(contacts_raw, rels)
        myact_sum = self._stripReceipts(myact_raw, rels)
        chrome_sum = self._stripReceipts(chrome_raw, rels)
        gemcfg_sum = self._stripReceipts(gemcfg_raw, rels)
        return {
            "gmail_summary": gmail_sum,
            "gchat_summary": gchat_sum,
            "contacts_summary": contacts_sum,
            "myactivity_summary": myact_sum,
            "chrome_summary": chrome_sum,
            "gemini_config_summary": gemcfg_sum,
            "output_rel_paths": list(dict.fromkeys(rels)),
        }

    @classmethod
    def formatLines(cls, res: Mapping[str, Any]) -> List[str]:
        """Render concise <=80-col summary lines for secondary Takeout streams."""
        lines: List[str] = []
        gm = res.get("gmail_summary")
        if isinstance(gm, Mapping):
            lines.append(
                f"  Gmail: Threads={gm.get('thread_count', 0)} | "
                f"Msgs={gm.get('message_count', 0)} | "
                f"Exchanges={gm.get('exchange_units_total', 0)} | "
                f"DeletedMbox={gm.get('deleted_monoliths', 0)}"
            )
        gc = res.get("gchat_summary")
        if isinstance(gc, Mapping):
            lines.append(
                f"  Gchat: Groups={gc.get('group_count', 0)} | "
                f"Threads={gc.get('thread_count', 0)} | "
                f"Msgs={gc.get('message_count', 0)} | "
                f"DeletedJson={gc.get('deleted_monoliths', 0)}"
            )
        ct = res.get("contacts_summary")
        if isinstance(ct, Mapping):
            lines.append(
                f"  Contacts: Persons={ct.get('person_count', 0)} | "
                f"Emails={ct.get('email_index_count', 0)} | "
                f"Phones={ct.get('phone_index_count', 0)} | "
                f"Photos={ct.get('photos_archived', 0)}"
            )
        ma = res.get("myactivity_summary")
        if isinstance(ma, Mapping):
            lines.append(
                f"  MyActivity: Products={ma.get('products_compacted', 0)} | "
                f"Events={ma.get('total_events', 0)} | "
                f"Twins={ma.get('twins_collapsed', 0)} | "
                f"DeletedRaw={ma.get('deleted_monoliths', 0)}"
            )
        ch = res.get("chrome_summary")
        if isinstance(ch, Mapping):
            lines.append(
                f"  Chrome: Records={ch.get('total_records', 0)} | "
                f"Visits={ch.get('visits_added', 0)} | "
                f"Bmks={ch.get('bookmarks_added', 0)} | "
                f"DeletedRaw={ch.get('deleted_monoliths', 0)}"
            )
        gcfg = res.get("gemini_config_summary")
        if isinstance(gcfg, Mapping):
            lines.append(
                f"  GeminiConfig: Entities={gcfg.get('entity_count', 0)} | "
                f"Revs={gcfg.get('revision_count', 0)} | "
                f"Muts={gcfg.get('mutations', 0)} | "
                f"DeletedRaw={gcfg.get('deleted_monoliths', 0)}"
            )
        return lines
