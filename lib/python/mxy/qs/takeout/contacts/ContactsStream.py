"""Concrete qs.Stream plugin for Google Takeout Contacts vCard archives."""

import base64
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .ContactMerger import ContactMerger
from .PersonDirectory import PersonDirectory
from .Tier1Store import Tier1Store
from .VcardParser import VcardParser
from mxy import qs  # Paths, Stream
from mxy.core import archive  # CasArchiveStore
from mxy.qs import takeout  # ProgressReporter
from mxy.qs.takeout import tier1  # SnapshotManifestStore

"""Concrete qs.Stream plugin for Google Takeout Contacts vCard archives."""

"""Concrete qs.Stream plugin for Google Takeout Contacts vCard archives."""

import base64
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .ContactMerger import ContactMerger
from .PersonDirectory import PersonDirectory
from .Tier1Store import Tier1Store
from .VcardParser import VcardParser
from mxy import qs  # Paths, Stream
from mxy.core import archive  # CasArchiveStore
from mxy.qs import takeout  # ProgressReporter
from mxy.qs.takeout import tier1  # SnapshotManifestStore

"""Concrete qs.Stream plugin for Google Takeout Contacts vCard archives."""

"""Concrete qs.Stream plugin for Google Takeout Contacts vCard archives."""

import base64
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from .ContactMerger import ContactMerger
from .PersonDirectory import PersonDirectory
from .Tier1Store import Tier1Store
from .VcardParser import VcardParser
from mxy import qs  # Paths, Stream
from mxy.core import archive  # CasArchiveStore
from mxy.qs import takeout  # ProgressReporter
from mxy.qs.takeout import tier1  # SnapshotManifestStore

"""Concrete qs.Stream plugin for Google Takeout Contacts vCard archives."""

"""Concrete qs.Stream plugin for Google Takeout Contacts vCard archives."""

import base64
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set

from .ContactMerger import ContactMerger
from .PersonDirectory import PersonDirectory
from .Tier1Store import Tier1Store
from .VcardParser import VcardParser
from mxy import qs  # Paths, Stream
from mxy.core import archive  # CasArchiveStore
from mxy.qs import takeout  # ProgressReporter


class ContactsStream(qs.Stream):
    """Orchestrates Contacts Tier-1 pack shards, photo CAS, and PersonDirectory."""

    STREAM_NAME = "contacts"
    SCOPE_KIND = "account"
    CONTACTS_DIRNAME = "Contacts"

    def __init__(
        self,
        paths: Optional[Any] = None,
        account: str = "",
        default_privacy_tier: str = "private",
        default_cc: str = ContactMerger.DEFAULT_COUNTRY_CODE,
        cas_store: Optional[Any] = None,
        granularity: str = Tier1Store.DEFAULT_GRANULARITY,
    ) -> None:
        """Bind Paths, optional account scope, country code, and Tier-1 options."""
        super().__init__(
            paths=paths,
            account=account,
            default_privacy_tier=default_privacy_tier,
        )
        self.default_cc: str = str(default_cc or ContactMerger.DEFAULT_COUNTRY_CODE)
        self._cas_store: Optional[Any] = cas_store
        self.granularity: str = str(granularity or Tier1Store.DEFAULT_GRANULARITY)

    def tier1Store(self) -> Tier1Store:
        """Return a Tier1Store bound to stream_cas/contacts and CasArchiveStore."""
        cas_store = (
            self._cas_store
            if self._cas_store is not None
            else archive.CasArchiveStore(self.paths.casRoot())
        )
        return Tier1Store(
            self.streamCasDir(),
            cas_store=cas_store,
            cas_root=self.paths.casRoot(),
            granularity=self.granularity,
        )

    def personDirectory(self, account: Optional[str] = None) -> PersonDirectory:
        """Return a PersonDirectory bound to account and self.dayLedger."""
        eff_acct = self.resolveAccount(account)
        return PersonDirectory(
            self.paths,
            account=eff_acct,
            default_privacy_tier=self.default_privacy_tier,
            day_ledger=self.dayLedger(eff_acct),
            default_cc=self.default_cc,
        )

    @staticmethod
    def _manifestStem(manifest_path: Path) -> str:
        """Strip .manifest.json.gz suffix to recover the original .vcf stem."""
        name = manifest_path.name
        suffix = ".manifest.json.gz"
        return name[: -len(suffix)] if name.endswith(suffix) else manifest_path.stem

    def discoverTargets(
        self,
        account: Optional[str] = None,
        snapshot_ids: Optional[Sequence[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Discover Takeout/Contacts multi-label trees and compacted manifests."""
        eff_acct = self.resolveAccount(account)
        allowed: Optional[Set[str]] = (
            {str(s).strip() for s in snapshot_ids if str(s).strip()}
            if snapshot_ids is not None
            else None
        )
        targets: List[Dict[str, Any]] = []
        for snap in self.paths.snapshots(eff_acct):
            if allowed is not None and snap not in allowed:
                continue
            c_dir = self.paths.takeoutDir(eff_acct, snap) / self.CONTACTS_DIRNAME
            if not c_dir.is_dir():
                continue
            fallback_rev = VcardParser.snapshotRev(snap)
            tree = Tier1Store.discoverTree(c_dir)
            tree_man = Tier1Store.treeManifestPath(c_dir)
            if tree["labels"] or tree_man.is_file():
                label_names = sorted(
                    {e["label"] for e in tree["labels"] if e["label"]}
                )
                vcfs = [vp for e in tree["labels"] for vp in e["vcf_files"]]
                sc_cnt = sum(len(e["sidecar_files"]) for e in tree["labels"])
                targets.append({
                    "account": eff_acct,
                    "snapshot_id": snap,
                    "kind": "tree",
                    "contacts_dir": str(c_dir),
                    "vcf_path": str(vcfs[0]) if vcfs else "",
                    "manifest_path": str(tree_man),
                    "fallback_rev": fallback_rev,
                    "label_count": len(label_names),
                    "label_names": label_names,
                    "vcf_count": len(vcfs),
                    "sidecar_count": sc_cnt,
                    "has_raw": bool(tree["labels"]),
                    "has_manifest": tree_man.is_file(),
                })
                continue
            for man_p in sorted(c_dir.rglob("*.manifest.json.gz")):
                if not man_p.is_file():
                    continue
                stem = self._manifestStem(man_p)
                vcf_cand = man_p.parent / f"{stem}.vcf"
                targets.append({
                    "account": eff_acct,
                    "snapshot_id": snap,
                    "kind": "vcf",
                    "contacts_dir": str(c_dir),
                    "vcf_path": str(vcf_cand) if vcf_cand.is_file() else "",
                    "manifest_path": str(man_p),
                    "fallback_rev": fallback_rev,
                    "has_raw": vcf_cand.is_file(),
                    "has_manifest": True,
                })
        return targets

    def getRaw(
        self,
        account: Optional[str] = None,
        snapshot_ids: Optional[Sequence[str]] = None,
        remove_original: bool = False,
        dry_run: bool = False,
        progress: Any = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Compact Takeout/Contacts trees into Tier-1 shards and sidecar CAS."""
        _ = kwargs
        eff_acct = self.resolveAccount(account)
        targets = self.discoverTargets(eff_acct, snapshot_ids=snapshot_ids)
        rep = takeout.ProgressReporter.coerce(progress)
        t1 = self.tier1Store()
        totals: Dict[str, Any] = {
            "account": eff_acct, "target_count": len(targets),
            "label_count": 0, "vcf_count": 0, "empty_vcf_count": 0,
            "stored": 0, "novel": 0, "dedup": 0,
            "photos_archived": 0, "photo_bytes": 0,
            "sidecars_total": 0, "sidecars_created": 0, "sidecars_dedup": 0,
            "sidecars_already_linked": 0, "sidecars_linked": 0,
            "sidecars_orphan": 0, "sidecar_bytes": 0,
            "deleted_monoliths": 0, "dry_run": dry_run, "results": [],
        }
        for tgt in targets:
            if not tgt["has_raw"]:
                continue
            snap = str(tgt["snapshot_id"])
            fb_rev = str(tgt.get("fallback_rev") or VcardParser.snapshotRev(snap))
            if tgt.get("kind") == "tree" and tgt.get("contacts_dir"):
                res = t1.compactTree(
                    tgt["contacts_dir"], account=eff_acct, snapshot_id=snap,
                    manifest_path=tgt["manifest_path"], paths=self.paths,
                    fallback_rev=fb_rev, remove_original=remove_original,
                    dry_run=dry_run, progress=rep,
                )
            elif tgt.get("vcf_path"):
                res = t1.compactVcf(
                    tgt["vcf_path"], account=eff_acct, snapshot_id=snap,
                    manifest_path=tgt["manifest_path"], fallback_rev=fb_rev,
                    remove_original=remove_original, dry_run=dry_run, progress=rep,
                )
            else:
                continue
            self._accumulateRaw(totals, res, rep)
        if rep is not None:
            rep.finish(stage="contacts")
        return totals

    @staticmethod
    def _accumulateRaw(
        totals: Dict[str, Any], res: Mapping[str, Any], rep: Any
    ) -> None:
        """Merge one compactTree or compactVcf result into getRaw totals."""
        totals["stored"] += int(res.get("stored_count", 0))
        totals["novel"] += int(res.get("novel_count", 0))
        totals["dedup"] += int(res.get("dedup_count", 0))
        totals["photos_archived"] += int(res.get("photos_archived", 0))
        totals["photo_bytes"] += int(res.get("photo_bytes", 0))
        for key in (
            "label_count", "vcf_count", "empty_vcf_count",
            "sidecars_total", "sidecars_created", "sidecars_dedup",
            "sidecars_already_linked", "sidecars_linked",
            "sidecars_orphan", "sidecar_bytes",
        ):
            totals[key] += int(res.get(key, 0))
        if res.get("deleted_raw_monolith"):
            totals["deleted_monoliths"] += 1
        if rep is not None:
            if res.get("novel_count"):
                rep.recordEntry(
                    count=int(res["novel_count"]), is_novel=True, stage="contacts"
                )
            if res.get("dedup_count"):
                rep.recordEntry(
                    count=int(res["dedup_count"]), is_novel=False, stage="contacts"
                )
        totals["results"].append(res)

    def _loadTreeManifest(
        self,
        t1: Tier1Store,
        manifest: Mapping[str, Any],
        snap: str,
        fb_rev: str,
        man_p: Path,
    ) -> List[Dict[str, Any]]:
        """Hydrate per-label ContactMerger persons from a tree manifest."""
        sc_by_key: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
        for sc in manifest.get("sidecars") or ():
            if not isinstance(sc, Mapping) or not sc.get("matched"):
                continue
            key = (
                str(sc.get("label") or ""),
                str(sc.get("card_sha256") or "").strip().lower(),
            )
            if key[1]:
                sc_by_key.setdefault(key, []).append(dict(sc))
        persons: List[Dict[str, Any]] = []
        for vf in manifest.get("vcf_files") or ():
            lbl = str(vf.get("label") or "")
            rel_path = str(vf.get("rel_path") or "")
            for raw_sha in vf.get("ordered_cell_sha256s") or ():
                sha = str(raw_sha).strip().lower()
                unit = t1.unit_store.getUnit(sha)
                if unit is None:
                    raise KeyError(
                        f"Missing Contacts Tier-1 unit {sha} for {man_p}."
                    )
                raw_b = base64.b64decode(str(unit["raw_vcard_b64"]).encode("ascii"))
                card = VcardParser.parseCard(raw_b, fallback_rev=fb_rev)
                card["card_index"] = int(unit.get("card_index") or 0)
                card["source_path"] = rel_path or str(unit.get("source_path") or "")
                refs = list(unit.get("photo_refs") or ()) + sc_by_key.get((lbl, sha), [])
                persons.append(
                    ContactMerger.fromCard(
                        card,
                        default_cc=self.default_cc,
                        seen_at=fb_rev,
                        snapshot_id=snap,
                        photo_refs=refs,
                        label=lbl,
                    )
                )
        return persons

    def _loadTargetPersons(
        self, t1: Tier1Store, tgt: Mapping[str, Any]
    ) -> List[Dict[str, Any]]:
        """Hydrate canonical ContactMerger persons from manifest or raw tree."""
        snap = str(tgt.get("snapshot_id") or "")
        fb_rev = str(tgt.get("fallback_rev") or VcardParser.snapshotRev(snap))
        persons: List[Dict[str, Any]] = []
        man_p = Path(str(tgt.get("manifest_path") or ""))
        if man_p.is_file():
            manifest = tier1.SnapshotManifestStore.readManifest(man_p)
            if manifest.get("vcf_files"):
                return self._loadTreeManifest(t1, manifest, snap, fb_rev, man_p)
            for unit in t1.iterManifest(man_p):
                raw_b = base64.b64decode(str(unit["raw_vcard_b64"]).encode("ascii"))
                card = VcardParser.parseCard(raw_b, fallback_rev=fb_rev)
                card["card_index"] = int(unit.get("card_index") or 0)
                card["source_path"] = str(unit.get("source_path") or "")
                persons.append(
                    ContactMerger.fromCard(
                        card,
                        default_cc=self.default_cc,
                        seen_at=fb_rev,
                        snapshot_id=snap,
                        photo_refs=unit.get("photo_refs") or (),
                        label=str(unit.get("label") or ""),
                    )
                )
            return persons
        c_dir = str(tgt.get("contacts_dir") or "")
        if tgt.get("kind") == "tree" and c_dir and Path(c_dir).is_dir():
            for entry in Tier1Store.discoverTree(c_dir)["labels"]:
                lbl = str(entry["label"])
                for vp in entry["vcf_files"]:
                    for card in VcardParser.iterFile(vp, fallback_rev=fb_rev):
                        persons.append(
                            ContactMerger.fromCard(
                                card, default_cc=self.default_cc,
                                seen_at=fb_rev, snapshot_id=snap, label=lbl,
                            )
                        )
            return persons
        vcf_str = str(tgt.get("vcf_path") or "")
        if vcf_str and Path(vcf_str).is_file():
            for card in VcardParser.iterFile(vcf_str, fallback_rev=fb_rev):
                persons.append(
                    ContactMerger.fromCard(
                        card, default_cc=self.default_cc,
                        seen_at=fb_rev, snapshot_id=snap,
                    )
                )
        return persons

    def splitRaw(
        self,
        account: Optional[str] = None,
        snapshot_ids: Optional[Sequence[str]] = None,
        write_ledger: bool = True,
        reset: bool = False,
        from_scratch: bool = False,
        dry_run: bool = False,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Union-merge Tier-1 contacts into Tier-2 PersonDirectory and days/."""
        _ = kwargs
        eff_acct = self.resolveAccount(account)
        targets = self.discoverTargets(eff_acct, snapshot_ids=snapshot_ids)
        t1 = self.tier1Store()
        pdir = self.personDirectory(eff_acct)
        by_snap: Dict[str, List[Dict[str, Any]]] = {}
        cards_parsed = 0
        for tgt in targets:
            snap = str(tgt["snapshot_id"])
            loaded = self._loadTargetPersons(t1, tgt)
            cards_parsed += len(loaded)
            by_snap.setdefault(snap, []).extend(loaded)
        do_reset = bool(reset or from_scratch)
        last_res: Dict[str, Any] = {
            "account": eff_acct, "person_count": 0,
            "email_index_count": 0, "phone_index_count": 0,
            "days_written": 0, "index": pdir.stats(),
        }
        if not dry_run:
            for idx, snap in enumerate(sorted(by_snap.keys())):
                last_res = pdir.upsertContacts(
                    by_snap[snap],
                    snapshot_id=snap,
                    seen_at=VcardParser.snapshotRev(snap),
                    write_ledger=write_ledger,
                    reset=(do_reset and idx == 0),
                )
        rels: List[str] = []
        if not dry_run:
            for fp in (pdir.personsPath(), pdir.dirIndexPath(), pdir.indexPath()):
                if fp.is_file():
                    rels.append(self.paths.lexicalRel(fp))
        return {
            **last_res,
            "snapshots": sorted(by_snap.keys()),
            "cards_parsed": cards_parsed,
            "dry_run": dry_run,
            "output_rel_paths": rels,
        }

    def cleanRaw(
        self, account: Optional[str] = None, **kwargs: Any
    ) -> Dict[str, Any]:
        """Audit Tier-1 shard health and Tier-2 PersonDirectory readiness."""
        _ = kwargs
        eff_acct = self.resolveAccount(account)
        t1_stats = self.tier1Store().stats()
        dir_stats = self.personDirectory(eff_acct).stats()
        return {
            "stream": self.STREAM_NAME,
            "account": eff_acct,
            "tier1": t1_stats,
            "tier2": dir_stats,
            "day_count": self.dayLedger(eff_acct).countDays(),
        }

    def ingest(
        self,
        account: Optional[str] = None,
        snapshot_ids: Optional[Sequence[str]] = None,
        remove_original: bool = False,
        skip_ingested: bool = True,
        write_ledger: bool = True,
        from_scratch: bool = False,
        dry_run: bool = False,
        progress: Any = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Run single-pass Tier-1 compaction and Tier-2 PersonDirectory merge."""
        _ = kwargs
        eff_acct = self.resolveAccount(account)
        targets = self.discoverTargets(eff_acct, snapshot_ids=snapshot_ids)
        ingested: Set[str] = set()
        if skip_ingested and not from_scratch:
            st = self.personDirectory(eff_acct).stats()
            ingested.update(str(s) for s in (st.get("ingested_snapshots") or ()))
        selected = sorted(
            {
                t["snapshot_id"]
                for t in targets
                if (not skip_ingested)
                or from_scratch
                or (t["snapshot_id"] not in ingested)
            }
        )
        rep = takeout.ProgressReporter.coerce(progress)
        raw_res = self.getRaw(
            account=eff_acct,
            snapshot_ids=selected,
            remove_original=remove_original,
            dry_run=dry_run,
            progress=rep,
        )
        inter_res = self.splitRaw(
            account=eff_acct,
            snapshot_ids=selected,
            write_ledger=write_ledger,
            from_scratch=from_scratch,
            dry_run=dry_run,
        )
        return {
            "stream": self.STREAM_NAME,
            "account": eff_acct,
            "snapshots_selected": selected,
            "raw": raw_res,
            "intermediary": inter_res,
            "output_rel_paths": list(inter_res.get("output_rel_paths") or ()),
        }

    def reconstruct(
        self,
        account: Optional[str] = None,
        snapshot_id: str = "latest",
        output_path: Optional[str | Path] = None,
        output_dir: Optional[str | Path] = None,
        verify_only: bool = False,
    ) -> Dict[str, Any]:
        """Reconstruct or verify a snapshot's Contacts tree or .vcf archive."""
        eff_acct = self.resolveAccount(account)
        targets = [
            t for t in self.discoverTargets(eff_acct) if t.get("has_manifest")
        ]
        if not targets:
            raise FileNotFoundError(
                f"No Contacts Tier-1 manifest found for account {eff_acct!r}."
            )
        if snapshot_id and snapshot_id != "latest":
            matched = [t for t in targets if t["snapshot_id"] == snapshot_id]
            if not matched:
                raise FileNotFoundError(
                    f"No Contacts manifest for snapshot {snapshot_id!r}."
                )
            chosen = matched[-1]
        else:
            chosen = targets[-1]
        t1 = self.tier1Store()
        if chosen.get("kind") == "tree" or output_dir is not None:
            dest_dir = output_dir if output_dir is not None else output_path
            res = t1.reconstructTree(
                chosen["manifest_path"],
                output_dir=dest_dir,
                verify_only=verify_only,
                cas_root=self.paths.casRoot(),
            )
            res["output_path"] = res["output_dir"]
            return res
        return t1.reconstructVcf(
            chosen["manifest_path"],
            output_path=output_path,
            verify_only=verify_only,
        )
