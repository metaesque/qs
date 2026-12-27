"""Zero-CWD CLI subcommands (ingest, stats, lookup, search, reconstruct)."""

import argparse
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from .ContactMerger import ContactMerger
from .ContactsStream import ContactsStream
from mxy.qs import streams, takeout  # BaseStreamCli, ProgressReporter


class ContactsCli(streams.BaseStreamCli):
    """Implements qs contacts {ingest,stats,lookup,search,reconstruct} CLI."""

    @classmethod
    def formatIngest(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable Contacts ingest summary and receipts."""
        acct = str(res.get("account") or "")
        raw = res.get("raw") or {}
        inter = res.get("intermediary") or {}
        idx = inter.get("index") if isinstance(inter.get("index"), Mapping) else inter
        snaps = list(res.get("snapshots_selected") or ())
        sc_tot = int(raw.get("sidecars_total", 0))
        sc_new = int(raw.get("sidecars_created", 0))
        sc_dup = int(raw.get("sidecars_dedup", 0))
        sc_lnk = int(raw.get("sidecars_linked", 0))
        sc_orp = int(raw.get("sidecars_orphan", 0))
        rows = [
            {"metric": "Account", "value": acct},
            {"metric": "Snapshots", "value": str(len(snaps))},
            {"metric": "Labels / VCFs", "value": f"{int(raw.get('label_count', 0))} / {int(raw.get('vcf_count', 0))}"},
            {"metric": "Cards Stored", "value": str(int(raw.get("stored", 0)))},
            {"metric": "Novel / Dedup", "value": f"{int(raw.get('novel', 0))} / {int(raw.get('dedup', 0))}"},
            {"metric": "Photos CAS", "value": str(int(raw.get("photos_archived", 0)))},
            {"metric": "Sidecars CAS", "value": f"{sc_tot} (new={sc_new} dedup={sc_dup})"},
            {"metric": "Sidecars Link", "value": f"linked={sc_lnk} orphan={sc_orp}"},
            {"metric": "Persons", "value": str(int(idx.get("person_count", 0)))},
            {"metric": "Emails / Phones", "value": f"{int(idx.get('email_index_count', 0))} / {int(idx.get('phone_index_count', 0))}"},
            {"metric": "Deleted Raw", "value": str(int(raw.get("deleted_monoliths", 0)))},
        ]
        return cls.renderKvTable(
            f"[CONTACTS INGEST] {acct}",
            rows,
            receipts=res.get("output_rel_paths") or (),
        )

    @classmethod
    def formatStats(cls, audit: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable status for Contacts Tier-1 and Tier-2."""
        acct = str(audit.get("account") or "")
        t1 = audit.get("tier1") or {}
        t2 = audit.get("tier2") or {}
        snaps = list(t2.get("ingested_snapshots") or ())
        rows = [
            {"metric": "Account", "value": acct},
            {"metric": "Pack Records", "value": str(int(t1.get("pack_records", 0)))},
            {"metric": "Pack Shards", "value": str(int(t1.get("pack_shards", 0)))},
            {"metric": "Persons", "value": str(int(t2.get("person_count", 0)))},
            {"metric": "Email Index", "value": str(int(t2.get("email_index_count", 0)))},
            {"metric": "Phone Index", "value": str(int(t2.get("phone_index_count", 0)))},
            {"metric": "Photos / URLs", "value": f"{int(t2.get('photo_count', 0))} / {int(t2.get('photo_url_count', 0))}"},
            {"metric": "Sidecar Refs", "value": str(int(t2.get("sidecar_photo_count", 0)))},
            {"metric": "Labels", "value": str(int(t2.get("label_count", 0)))},
            {"metric": "Day Ledgers", "value": str(int(audit.get("day_count", 0)))},
            {"metric": "Snapshots", "value": str(len(snaps))},
        ]
        return cls.renderKvTable(f"[CONTACTS STATS] {acct}", rows)

    @classmethod
    def formatLookup(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable for one Contacts lookup result."""
        query = str(res.get("query") or "")
        person = res.get("person")
        if not isinstance(person, Mapping):
            rows = [
                {"metric": "Query", "value": query},
                {"metric": "Match", "value": "Not found"},
            ]
            return cls.renderKvTable("[CONTACTS LOOKUP]", rows)
        emails = [
            str(e.get("email") or "")
            for e in person.get("emails", ())
            if isinstance(e, Mapping) and e.get("email")
        ]
        phones = [
            str(p.get("e164") or p.get("raw") or "")
            for p in person.get("phones", ())
            if isinstance(p, Mapping) and (p.get("e164") or p.get("raw"))
        ]
        rows = [
            {"metric": "Person ID", "value": str(person.get("person_id") or "")},
            {"metric": "Name", "value": str(person.get("fn") or "")},
            {"metric": "Emails", "value": ", ".join(emails) or "(none)"},
            {"metric": "Phones", "value": ", ".join(phones) or "(none)"},
            {"metric": "Org", "value": "; ".join(person.get("org") or ()) or "(none)"},
            {"metric": "Title", "value": str(person.get("title") or "(none)")},
            {"metric": "Photos", "value": str(len(person.get("photo_refs") or ()))},
        ]
        return cls.renderKvTable(f"[CONTACTS LOOKUP] {query}", rows)

    @classmethod
    def formatSearch(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable listing regex Contacts search matches."""
        pattern = str(res.get("pattern") or "")
        hits = list(res.get("matches") or ())
        if not hits:
            return cls.renderKvTable(
                f"[CONTACTS SEARCH] {pattern}",
                [{"metric": "Matches", "value": "0"}],
            )
        rows: List[Dict[str, str]] = []
        for person in hits:
            pid = str(person.get("person_id") or "")
            fn = str(person.get("fn") or "")
            emails = [
                str(e.get("email") or "")
                for e in person.get("emails", ())
                if isinstance(e, Mapping) and e.get("email")
            ]
            phones = [
                str(p.get("e164") or "")
                for p in person.get("phones", ())
                if isinstance(p, Mapping) and p.get("e164")
            ]
            contact_tag = emails[0] if emails else (phones[0] if phones else "")
            val = f"{fn} ({contact_tag})" if contact_tag else fn
            rows.append({"metric": pid, "value": val})
        return cls.renderKvTable(
            f"[CONTACTS SEARCH] {pattern} ({len(hits)})",
            rows,
            label_width=19,
        )

    @classmethod
    def formatReconstruct(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable for Contacts tree or .vcf rebuild."""
        mode = "verify-only" if res.get("verify_only") else "write"
        rows = [
            {"metric": "Status", "value": "OK" if res.get("ok") else "FAILED"},
            {"metric": "Mode", "value": mode},
            {"metric": "Contacts", "value": f"{int(res.get('contact_count', 0))} / {int(res.get('expected_count', 0))}"},
        ]
        if "vcf_count" in res or "sidecars_expected" in res:
            rows.append({
                "metric": "VCFs (Empty)",
                "value": f"{int(res.get('vcf_count', 0))} ({int(res.get('empty_vcf_count', 0))})",
            })
            rows.append({
                "metric": "Sidecars CAS",
                "value": f"{int(res.get('sidecars_restored', 0))} / {int(res.get('sidecars_expected', 0))}",
            })
        rows.append({"metric": "Bytes", "value": str(int(res.get("bytes_written", 0)))})
        receipts: List[str] = []
        for key in ("output_rel_path", "output_dir", "output_path"):
            if res.get(key):
                receipts.append(str(res[key]))
                break
        return cls.renderKvTable(
            "[CONTACTS RECONSTRUCT]", rows, receipts=receipts
        )

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register zero-CWD contacts subcommands on the parent CLI parser."""
        p = sub.add_parser(
            "contacts",
            help="Ingest, query, and reconstruct Google Takeout Contacts.",
        )
        c_sub = p.add_subparsers(dest="contacts_cmd")

        p_in = c_sub.add_parser("ingest", help="Compact Contacts tree and build PersonDirectory.")
        p_in.add_argument("--account", default=None, help="Target Takeout account.")
        p_in.add_argument("--snapshot", action="append", default=None, help="Filter snapshot ID(s).")
        p_in.add_argument("--default-cc", default=ContactMerger.DEFAULT_COUNTRY_CODE, help="Default E.164 country code.")
        p_in.add_argument("--remove-original", action="store_true", help="Unlink raw .vcf after parity check.")
        p_in.add_argument("--no-skip-ingested", action="store_true", help="Re-ingest already recorded snapshots.")
        p_in.add_argument("--no-ledger", action="store_true", help="Skip Tier-2 .pbl.gz day ledger writes.")
        p_in.add_argument("--from-scratch", action="store_true", help="Reset Tier-2 PersonDirectory before ingest.")
        p_in.add_argument("--dry-run", action="store_true", help="Preview compaction without mutating disk.")
        p_in.add_argument("--quiet", action="store_true", help="Suppress progress output.")
        p_in.add_argument("--json", action="store_true", help="Emit JSON output.")

        p_st = c_sub.add_parser("stats", help="Show Tier-1 shard and Tier-2 directory stats.")
        p_st.add_argument("--account", default=None, help="Target Takeout account.")
        p_st.add_argument("--json", action="store_true", help="Emit JSON output.")

        p_lk = c_sub.add_parser("lookup", help="Resolve an email, phone, or person_id.")
        p_lk.add_argument("--account", default=None, help="Target Takeout account.")
        p_lk.add_argument("--email", default="", help="Email address to resolve.")
        p_lk.add_argument("--phone", default="", help="Raw or E.164 phone number to resolve.")
        p_lk.add_argument("--id", dest="person_id", default="", help="Canonical person_id to resolve.")
        p_lk.add_argument("--default-cc", default=ContactMerger.DEFAULT_COUNTRY_CODE, help="Default E.164 country code.")
        p_lk.add_argument("--json", action="store_true", help="Emit JSON output.")

        p_sr = c_sub.add_parser("search", help="Regex search across canonical PersonDirectory.")
        p_sr.add_argument("pattern", help="Regex pattern to match.")
        p_sr.add_argument("--account", default=None, help="Target Takeout account.")
        p_sr.add_argument("--case-sensitive", action="store_true", help="Enable case-sensitive regex matching.")
        p_sr.add_argument("-n", "--limit", type=int, default=50, help="Maximum matches to return.")
        p_sr.add_argument("--json", action="store_true", help="Emit JSON output.")

        p_rc = c_sub.add_parser("reconstruct", help="Verify or rebuild Contacts tree from Tier-1 and CAS.")
        p_rc.add_argument("--account", default=None, help="Target Takeout account.")
        p_rc.add_argument("--snapshot", default="latest", help="Snapshot ID or latest.")
        p_rc.add_argument("-o", "--output", default=None, help="Destination tree directory or .vcf path.")
        p_rc.add_argument("--output-dir", default=None, help="Destination directory for multi-label tree export.")
        p_rc.add_argument("--verify-only", action="store_true", help="Verify parity without writing output.")
        p_rc.add_argument("--json", action="store_true", help="Emit JSON output.")
        return p

    @classmethod
    def _runLookup(cls, stream: ContactsStream, args: argparse.Namespace) -> int:
        """Execute contacts lookup by --email, --phone, or --id."""
        pdir = stream.personDirectory()
        email = str(getattr(args, "email", "") or "").strip()
        phone = str(getattr(args, "phone", "") or "").strip()
        pid = str(getattr(args, "person_id", "") or "").strip()
        if not (email or phone or pid):
            print("Specify one of --email, --phone, or --id for contacts lookup.")
            return 1
        if email:
            person = pdir.lookupEmail(email)
            query = email
        elif phone:
            cc = str(getattr(args, "default_cc", ContactMerger.DEFAULT_COUNTRY_CODE))
            person = pdir.lookupPhone(phone, default_cc=cc)
            query = phone
        else:
            person = pdir.lookupPerson(pid)
            query = pid
        payload = {
            "account": stream.account,
            "query": query,
            "found": person is not None,
            "person": person,
        }
        cls.emitOutput(payload, cls.formatLookup, as_json=bool(getattr(args, "json", False)))
        return 0

    @classmethod
    def _runReconstruct(
        cls, paths: Any, stream: ContactsStream, args: argparse.Namespace, as_json: bool
    ) -> int:
        """Execute contacts reconstruct for --verify-only or tree/vcf export."""
        out_dir_arg = getattr(args, "output_dir", None)
        out_arg = getattr(args, "output", None)
        verify_only = bool(getattr(args, "verify_only", False)) or (
            out_arg is None and out_dir_arg is None
        )
        res = stream.reconstruct(
            snapshot_id=str(getattr(args, "snapshot", "latest") or "latest"),
            output_path=Path(out_arg) if out_arg else None,
            output_dir=Path(out_dir_arg) if out_dir_arg else None,
            verify_only=verify_only,
        )
        dest = res.get("output_dir") or res.get("output_path")
        if dest:
            res["output_rel_path"] = paths.lexicalRel(Path(str(dest)))
        cls.emitOutput(res, cls.formatReconstruct, as_json=as_json)
        return 0 if res.get("ok") else 1

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute parsed contacts {ingest,stats,lookup,search,reconstruct} CLI."""
        cmd = str(getattr(args, "contacts_cmd", "") or "").strip()
        if not cmd:
            print("Specify a contacts subcommand: ingest, stats, lookup, search, reconstruct.")
            return 1
        acct = cls.resolveAccount(paths, getattr(args, "account", None))
        cc = str(getattr(args, "default_cc", ContactMerger.DEFAULT_COUNTRY_CODE))
        stream = ContactsStream(paths=paths, account=acct, default_cc=cc)
        as_json = bool(getattr(args, "json", False))

        if cmd == "ingest":
            quiet = bool(getattr(args, "quiet", False)) or as_json
            rep = takeout.ProgressReporter.forStderr(stage="contacts", enabled=not quiet)
            res = stream.ingest(
                snapshot_ids=getattr(args, "snapshot", None),
                remove_original=bool(getattr(args, "remove_original", False)),
                skip_ingested=not bool(getattr(args, "no_skip_ingested", False)),
                write_ledger=not bool(getattr(args, "no_ledger", False)),
                from_scratch=bool(getattr(args, "from_scratch", False)),
                dry_run=bool(getattr(args, "dry_run", False)),
                progress=rep,
            )
            cls.emitOutput(res, cls.formatIngest, as_json=as_json)
            return 0
        if cmd == "stats":
            cls.emitOutput(stream.cleanRaw(), cls.formatStats, as_json=as_json)
            return 0
        if cmd == "lookup":
            return cls._runLookup(stream, args)
        if cmd == "search":
            pattern = str(getattr(args, "pattern", "") or "")
            hits = stream.personDirectory().search(
                pattern,
                case_sensitive=bool(getattr(args, "case_sensitive", False)),
                limit=int(getattr(args, "limit", 50)),
            )
            payload = {
                "account": acct, "pattern": pattern,
                "count": len(hits), "matches": hits,
            }
            cls.emitOutput(payload, cls.formatSearch, as_json=as_json)
            return 0
        if cmd == "reconstruct":
            return cls._runReconstruct(paths, stream, args, as_json)

        print(f"Unknown contacts subcommand: {cmd}")
        return 1
