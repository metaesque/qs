"""Zero-CWD CLI subcommands for Gmail Takeout ingestion, status, and rebuild."""

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .GmailStream import GmailStream
from .Tier1Store import Tier1Store
from mxy.qs import takeout  # ProgressReporter
from mxy.qs.takeout.gemini import catalog  # ChatCatalog


class GmailCli:
    """Implements qs_takeout.py gmail {ingest,status,reconstruct,inspect-thread}."""

    @classmethod
    def resolveAccount(
        cls, paths: Any, raw_account: Optional[str] = None
    ) -> str:
        """Resolve explicit account or single discovered local QS account."""
        if raw_account and str(raw_account).strip():
            return str(raw_account).strip()
        accounts = catalog.ChatCatalog.discoverAccounts(paths)
        if len(accounts) == 1:
            return accounts[0]
        if not accounts:
            raise ValueError(
                "No accounts found under qs/data/; pass --account ACCOUNT."
            )
        raise ValueError(
            f"Multiple accounts found ({', '.join(accounts)}); pass --account."
        )

    @staticmethod
    def _latestManifest(stream: GmailStream, account: str, snap: str) -> Path:
        """Resolve latest or snapshot-specific Gmail manifest path."""
        targets = stream.discoverTargets(account=account)
        manifests = [
            (str(t.get("snapshot_id") or ""), Path(t["manifest_path"]))
            for t in targets
            if t.get("manifest_path") is not None
            and Path(t["manifest_path"]).is_file()
        ]
        if not manifests:
            raise FileNotFoundError(
                f"No Gmail snapshot manifests found for {account}."
            )
        if snap and snap != "latest":
            for sid, mp in manifests:
                if sid == snap:
                    return mp
            raise FileNotFoundError(
                f"No Gmail manifest found for snapshot {snap!r}."
            )
        manifests.sort(key=lambda pair: (pair[0], pair[1].name))
        return manifests[-1][1]

    @classmethod
    def formatIngest(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column zero-backtick Gmail ingest summary report."""
        tag = "[GMAIL-INGEST DRY-RUN]" if res.get("dry_run") else "[GMAIL-INGEST]"
        raw = res.get("raw") or {}
        inter = res.get("intermediary") or {}
        idx = inter.get("index") if isinstance(inter.get("index"), Mapping) else inter
        tiers = idx.get("tier_counts") or {}
        lines = [
            f"{tag} Account={res.get('account')} | Targets={res.get('targets_found', 0)}",
            (
                f"  Tier-1 : scanned={raw.get('scanned', 0)} "
                f"skipped={raw.get('skipped_labels', 0)} "
                f"stored={raw.get('stored', 0)} "
                f"novel={raw.get('novel', 0)} dedup={raw.get('dedup', 0)}"
            ),
            (
                f"  CAS    : extracted={raw.get('attachments_extracted', 0)} "
                f"({raw.get('attachments_extracted_bytes', 0)} B) | "
                f"footer_stripped={raw.get('footer_stripped_bytes', 0)} B | "
                f"deleted_mbox={raw.get('deleted_monoliths', 0)}"
            ),
            (
                f"  Tier-2 : threads={idx.get('thread_count', 0)} "
                f"messages={idx.get('message_count', 0)} "
                f"days={idx.get('day_count', 0)}"
            ),
            (
                f"  Tiers  : S={tiers.get('S', 0)} A={tiers.get('A', 0)} "
                f"B={tiers.get('B', 0)} C={tiers.get('C', 0)} | "
                f"exchanges={idx.get('exchange_units_total', 0)} "
                f"(inline={idx.get('inline_exchange_units', 0)} "
                f"parent={idx.get('parent_exchange_units', 0)})"
            ),
        ]
        return "\n".join(lines)

    @classmethod
    def formatStatus(cls, audit: Mapping[str, Any]) -> str:
        """Render <=80-column zero-backtick Gmail Tier-1/Tier-2 status table."""
        t1 = audit.get("tier1") or {}
        t2 = audit.get("tier2") or {}
        tiers = t2.get("tier_counts") or {}
        span = (
            f"{audit.get('first_day_ymd')}..{audit.get('last_day_ymd')}"
            if audit.get("first_day_ymd")
            else "none"
        )
        rows = [
            ("Account", str(audit.get("account") or "")),
            ("Ready", "yes" if audit.get("ready") else "no"),
            (
                "Tier-1 Shards",
                f"{t1.get('pack_records', 0)} units / "
                f"{t1.get('pack_shards', 0)} shards "
                f"({t1.get('pack_compressed_bytes', 0)} B)",
            ),
            (
                "Tier-2 Store",
                f"{t2.get('thread_count', 0)} threads / "
                f"{t2.get('message_count', 0)} msgs / "
                f"{audit.get('day_ledger_count', 0)} days ({span})",
            ),
            (
                "4-Tier Counts",
                f"S={tiers.get('S', 0)} A={tiers.get('A', 0)} "
                f"B={tiers.get('B', 0)} C={tiers.get('C', 0)}",
            ),
            (
                "Exchange Pairs",
                f"{t2.get('exchange_units_total', 0)} total "
                f"(inline={t2.get('inline_exchange_units', 0)}, "
                f"parent={t2.get('parent_exchange_units', 0)})",
            ),
        ]
        lines = ["=== QS Gmail Status ==="]
        for label, val in rows:
            lines.append(f"  {label:<15}: {val}")
        return "\n".join(lines)

    @classmethod
    def formatThread(cls, doc: Mapping[str, Any]) -> str:
        """Render <=80-column zero-backtick single-thread inspection report."""
        subj = str(doc.get("subject") or "(no subject)")[:56]
        lines = [
            f"=== Thread {doc.get('thread_id')} ({doc.get('message_count', 0)} msgs) ===",
            f"  Subject   : {subj}",
            (
                f"  Span      : {doc.get('first_date_ymd') or '?'}.."
                f"{doc.get('last_date_ymd') or '?'} | "
                f"Exchanges={doc.get('exchange_units_total', 0)}"
            ),
            "  Idx Date       Tier Sig  Exch Sender",
            "  --- ---------- ---- ---- ---- ------------------------------",
        ]
        for idx, msg in enumerate(doc.get("messages") or (), start=1):
            ymd = str(msg.get("date_ymd") or "----------")[:10]
            tier = str(msg.get("tier") or "?")[:4]
            sig = int(msg.get("significance") or 0)
            ex_n = len(msg.get("exchange_units") or ())
            sender = str(
                msg.get("sender_email") or msg.get("from_header") or ""
            )[:30]
            lines.append(
                f"  {idx:>3d} {ymd:<10} {tier:<4} {sig:>4d} {ex_n:>4d} {sender}"
            )
        return "\n".join(lines)

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register zero-CWD gmail subcommand on qs_takeout.py."""
        p_gm = sub.add_parser(
            "gmail",
            help="Stream, compact, inspect, and reconstruct Gmail Takeout .mbox.",
        )
        g_sub = p_gm.add_subparsers(dest="gmail_cmd")

        p_ing = g_sub.add_parser(
            "ingest",
            help="Compact Takeout/Mail/*.mbox to Tier-1 shards and Tier-2 ledgers.",
        )
        p_ing.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_ing.add_argument("-s", "--snapshot", action="append", dest="snapshots")
        p_ing.add_argument("--mbox", action="append", dest="mbox_paths")
        p_ing.add_argument("--owner-email", action="append", dest="owner_emails")
        p_ing.add_argument(
            "--ignore-label", action="append", dest="ignored_labels"
        )
        p_ing.add_argument(
            "--keep-raw",
            action="store_true",
            help="Preserve raw .mbox monoliths after verified parity compaction.",
        )
        p_ing.add_argument("--from-scratch", action="store_true")
        p_ing.add_argument("--skip-ingested", action="store_true")
        p_ing.add_argument("-q", "--quiet", action="store_true")
        p_ing.add_argument("--dry-run", action="store_true")
        p_ing.add_argument("--json", action="store_true", dest="as_json")

        p_st = g_sub.add_parser(
            "status", help="Show Gmail Tier-1 pack-shard and Tier-2 status."
        )
        p_st.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_st.add_argument("--json", action="store_true", dest="as_json")

        p_rec = g_sub.add_parser(
            "reconstruct",
            help="Reconstruct approximate RFC 4155 .mbox from Tier-1 shards.",
        )
        p_rec.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_rec.add_argument("-s", "--snapshot", default="latest")
        p_rec.add_argument("-m", "--manifest", default=None, metavar="PATH")
        p_rec.add_argument("-o", "--output", default=None, metavar="PATH")
        p_rec.add_argument("--rehydrate-cas", action="store_true")
        p_rec.add_argument("--strict-cas", action="store_true")
        p_rec.add_argument("--verify-only", action="store_true")
        p_rec.add_argument("--json", action="store_true", dest="as_json")

        p_ins = g_sub.add_parser(
            "inspect-thread",
            help="Inspect messages, tiers, and exchange pairs for one thread.",
        )
        p_ins.add_argument("thread_id", metavar="THREAD_ID")
        p_ins.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_ins.add_argument("--json", action="store_true", dest="as_json")
        return p_gm

    @classmethod
    def _runIngest(
        cls,
        stream: GmailStream,
        account: str,
        args: argparse.Namespace,
        progress: Any,
    ) -> int:
        """Execute qs_takeout.py gmail ingest."""
        as_json = bool(getattr(args, "as_json", False))
        quiet = bool(getattr(args, "quiet", False))
        eff_prog = (
            progress
            if progress is not None
            else (
                None
                if (as_json or quiet)
                else takeout.ProgressReporter.forStderr(
                    stage="gmail-ingest", enabled=True
                )
            )
        )
        res = stream.ingest(
            account=account,
            snapshot_ids=getattr(args, "snapshots", None),
            mbox_paths=getattr(args, "mbox_paths", None),
            owner_emails=getattr(args, "owner_emails", None),
            ignored_labels=getattr(args, "ignored_labels", None),
            remove_original=not bool(getattr(args, "keep_raw", False)),
            from_scratch=bool(getattr(args, "from_scratch", False)),
            skip_ingested=bool(getattr(args, "skip_ingested", False)),
            dry_run=bool(getattr(args, "dry_run", False)),
            progress=eff_prog,
        )
        if as_json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            print(cls.formatIngest(res))
        return 0

    @classmethod
    def _runReconstruct(
        cls, stream: GmailStream, account: str, args: argparse.Namespace
    ) -> int:
        """Execute qs_takeout.py gmail reconstruct."""
        raw_man = getattr(args, "manifest", None)
        m_path = (
            Path(raw_man).expanduser().resolve()
            if raw_man
            else cls._latestManifest(
                stream, account, str(getattr(args, "snapshot", "latest"))
            )
        )
        out_raw = getattr(args, "output", None)
        verify_only = bool(getattr(args, "verify_only", False)) or (
            out_raw is None
        )
        res = stream.tier1Store().reconstructMbox(
            m_path,
            output_path=out_raw,
            rehydrate_cas=bool(getattr(args, "rehydrate_cas", False)),
            strict_cas=bool(getattr(args, "strict_cas", False)),
            verify_only=verify_only,
        )
        if bool(getattr(args, "as_json", False)):
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            mode = "VERIFY" if res["verify_only"] else "WRITE"
            print(
                f"[GMAIL-RECONSTRUCT {mode}] ok={res['ok']} | "
                f"messages={res['message_count']}/{res['expected_count']} | "
                f"bytes={res['bytes_written']} | "
                f"cas_restored={res['cas_restored_count']}"
            )
            if res["output_path"]:
                print(f"  Output: {res['output_path']}")
        return 0 if res["ok"] else 1

    @classmethod
    def runCli(
        cls,
        paths: Any,
        args: argparse.Namespace,
        progress: Any = None,
    ) -> int:
        """Execute qs_takeout.py gmail subcommands."""
        cmd = str(getattr(args, "gmail_cmd", "") or "").strip()
        if not cmd:
            print(
                "Usage: qs_takeout.py gmail {ingest,status,reconstruct,inspect-thread}",
                file=sys.stderr,
            )
            return 0
        account = cls.resolveAccount(paths, getattr(args, "account", None))
        stream = GmailStream(paths=paths, account=account)
        if cmd == "ingest":
            return cls._runIngest(stream, account, args, progress)
        if cmd == "status":
            audit = stream.cleanRaw(account=account)
            if bool(getattr(args, "as_json", False)):
                print(json.dumps(audit, indent=2, ensure_ascii=False))
            else:
                print(cls.formatStatus(audit))
            return 0
        if cmd == "reconstruct":
            return cls._runReconstruct(stream, account, args)
        if cmd == "inspect-thread":
            tid = str(getattr(args, "thread_id", "")).strip()
            doc = stream.threadStore(account).loadThread(tid)
            if doc is None:
                print(f"Thread not found: {tid}", file=sys.stderr)
                return 1
            if bool(getattr(args, "as_json", False)):
                print(json.dumps(doc, indent=2, ensure_ascii=False))
            else:
                print(cls.formatThread(doc))
            return 0
        print(f"Unknown gmail subcommand: {cmd}", file=sys.stderr)
        return 1
