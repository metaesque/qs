"""Zero-CWD CLI subcommands for Google Chat Takeout ingestion and inspection."""

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .ChatStreamer import ChatStreamer
from .GchatStream import GchatStream
from .ThreadStitcher import ThreadStitcher
from .Tier1Store import Tier1Store
from mxy.core import log  # TextTable
from mxy.qs import proto, takeout  # DayLedgerAdapter, ProgressReporter
from mxy.qs.takeout.gemini import catalog  # ChatCatalog


class GchatCli:
    """Implements qs_takeout.py gchat {ingest,status,reconstruct,inspect-thread,mutations}."""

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
    def _latestManifest(
        stream: GchatStream, account: str, snap: str, group_slug: Optional[str]
    ) -> Path:
        """Resolve latest or snapshot/group-specific Google Chat manifest path."""
        want_slug = ChatStreamer.groupSlug(group_slug) if group_slug else ""
        targets = stream.discoverTargets(account=account)
        manifests = [
            (
                str(t.get("snapshot_id") or ""),
                str(t.get("group_slug") or ""),
                Path(t["manifest_path"]),
            )
            for t in targets
            if t.get("manifest_path") is not None
            and Path(t["manifest_path"]).is_file()
            and (not want_slug or str(t.get("group_slug") or "") == want_slug)
        ]
        if not manifests:
            raise FileNotFoundError(
                f"No Google Chat manifests found for {account}."
            )
        if snap and snap != "latest":
            for sid, _slug, mp in manifests:
                if sid == snap:
                    return mp
            raise FileNotFoundError(
                f"No Google Chat manifest found for snapshot {snap!r}."
            )
        manifests.sort(key=lambda item: (item[0], item[1]))
        return manifests[-1][2]

    @classmethod
    def formatIngest(cls, res: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable Google Chat ingest summary and receipts."""
        tag = "[GCHAT-INGEST DRY-RUN]" if res.get("dry_run") else "[GCHAT-INGEST]"
        raw = res.get("raw") or {}
        inter = res.get("intermediary") or {}
        idx = inter.get("index") if isinstance(inter.get("index"), Mapping) else inter
        tiers = idx.get("tier_counts") or {}
        prom = ", ".join(raw.get("promoted_groups") or ()) or "none"
        tbl = log.TextTable(
            [
                {"key": "metric", "label": "METRIC", "width": 16, "align": "left"},
                {"key": "value", "label": "VALUE", "width": 60, "align": "left"},
            ],
            title=f"{tag} Account={res.get('account')}",
            max_width=80,
        )
        rows = [
            {"metric": "Groups", "value": f"targets={res.get('targets_found', 0)} promoted_day={prom}"},
            {
                "metric": "Tier-1 Units",
                "value": (
                    f"stored={raw.get('stored', 0)} novel={raw.get('novel', 0)} "
                    f"dedup={raw.get('dedup', 0)} mut={raw.get('mutations', 0)}"
                ),
            },
            {
                "metric": "CAS & Cleanup",
                "value": (
                    f"att={raw.get('attachments_total', 0)} new={raw.get('blobs_created', 0)} "
                    f"dedup={raw.get('blobs_deduplicated', 0)} del_json={raw.get('deleted_monoliths', 0)}"
                ),
            },
            {
                "metric": "Tier-2 Threads",
                "value": (
                    f"total={idx.get('thread_count', 0)} "
                    f"native={idx.get('native_topic_threads', 0)} "
                    f"gap={idx.get('gap_heuristic_threads', 0)} "
                    f"days={idx.get('day_count', 0)}"
                ),
            },
            {
                "metric": "Messages",
                "value": (
                    f"total={idx.get('message_count', 0)} "
                    f"S={tiers.get('S', 0)} A={tiers.get('A', 0)} C={tiers.get('C', 0)}"
                ),
            },
        ]
        lines = [tbl.render(rows)]
        for rel in (res.get("output_rel_paths") or ())[:20]:
            lines.append(f"  Output: {rel}")
        return "\n".join(lines)

    @classmethod
    def formatStatus(cls, audit: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable status for Google Chat Tier-1/Tier-2."""
        t1 = audit.get("tier1") or {}
        t2 = audit.get("tier2") or {}
        tiers = t2.get("tier_counts") or {}
        span = (
            f"{audit.get('first_day_ymd')}..{audit.get('last_day_ymd')}"
            if audit.get("first_day_ymd")
            else "none"
        )
        prom = ", ".join(t1.get("promoted_groups") or ()) or "none"
        tbl = log.TextTable(
            [
                {"key": "field", "label": "FIELD", "width": 16, "align": "left"},
                {"key": "value", "label": "VALUE", "width": 60, "align": "left"},
            ],
            title="=== QS Google Chat Status ===",
            max_width=80,
        )
        rows = [
            {"field": "Account", "value": f"{audit.get('account') or ''} (ready={'yes' if audit.get('ready') else 'no'})"},
            {
                "field": "Tier-1 Shards",
                "value": (
                    f"{t1.get('group_count', 0)} groups / {t1.get('pack_records', 0)} units / "
                    f"{t1.get('pack_shards', 0)} shards ({t1.get('pack_compressed_bytes', 0)} B)"
                ),
            },
            {"field": "UTC-Day Groups", "value": prom},
            {"field": "Mutations", "value": f"{t1.get('mutation_count', 0)} logged ({t1.get('logical_count', 0)} logical)"},
            {
                "field": "Tier-2 Store",
                "value": (
                    f"{t2.get('thread_count', 0)} threads "
                    f"(native={t2.get('native_topic_threads', 0)} gap={t2.get('gap_heuristic_threads', 0)}) / "
                    f"{audit.get('day_ledger_count', 0)} days ({span})"
                ),
            },
            {
                "field": "Tier Counts",
                "value": f"msgs={t2.get('message_count', 0)} S={tiers.get('S', 0)} A={tiers.get('A', 0)} C={tiers.get('C', 0)}",
            },
        ]
        return tbl.render(rows)

    @classmethod
    def formatThread(cls, doc: Mapping[str, Any]) -> str:
        """Render <=80-column TextTable inspection for one stitched thread."""
        tbl = log.TextTable(
            [
                {"key": "idx", "label": "IDX", "width": 3, "align": "right", "fmt": "d"},
                {"key": "date", "label": "DATE", "width": 10, "align": "left"},
                {"key": "tier", "label": "T", "width": 1, "align": "left"},
                {"key": "sender", "label": "SENDER", "width": 22, "align": "left"},
                {"key": "text", "label": "TEXT", "width": 34, "align": "left"},
            ],
            title=(
                f"Thread {doc.get('thread_id')} ({doc.get('stitch_mode')}, "
                f"{doc.get('message_count', 0)} msgs)"
            ),
            max_width=80,
        )
        rows = [
            {
                "idx": idx,
                "date": str(m.get("date_ymd") or "")[:10],
                "tier": str(m.get("tier") or "?")[:1],
                "sender": str(m.get("sender_email") or m.get("sender_name") or ""),
                "text": str(m.get("text") or "").replace("\n", " "),
            }
            for idx, m in enumerate(doc.get("messages") or (), start=1)
        ]
        return tbl.render(rows)

    @classmethod
    def formatMutations(cls, rows: Sequence[Mapping[str, Any]]) -> str:
        """Render <=80-column TextTable for logged cross-Takeout mutations."""
        if not rows:
            return "=== QS Google Chat Mutations (0 logged) ==="
        tbl = log.TextTable(
            [
                {"key": "kind", "label": "KIND", "width": 7, "align": "left"},
                {"key": "group", "label": "GROUP", "width": 14, "align": "left"},
                {"key": "snap", "label": "SNAP", "width": 15, "align": "left"},
                {"key": "reason", "label": "REASON", "width": 20, "align": "left"},
                {"key": "lid", "label": "LOGICAL_ID", "width": 16, "align": "left"},
            ],
            title=f"=== QS Google Chat Mutations ({len(rows)}) ===",
            max_width=80,
        )
        mapped = [
            {
                "kind": str(r.get("kind") or ""),
                "group": str(r.get("group_slug") or ""),
                "snap": str(r.get("snapshot_id") or ""),
                "reason": str(r.get("reason") or ""),
                "lid": str(r.get("logical_id") or ""),
            }
            for r in rows
        ]
        return tbl.render(mapped)

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register zero-CWD gchat subcommand on qs_takeout.py."""
        p_gc = sub.add_parser(
            "gchat",
            help="Stream, compact, stitch, inspect, and rebuild Google Chat Takeout.",
        )
        g_sub = p_gc.add_subparsers(dest="gchat_cmd")

        p_ing = g_sub.add_parser(
            "ingest",
            help="Compact Takeout/Google Chat/Groups/* to Tier-1 and Tier-2.",
        )
        p_ing.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_ing.add_argument("-s", "--snapshot", action="append", dest="snapshots")
        p_ing.add_argument("--group-dir", action="append", dest="group_dirs")
        p_ing.add_argument("--owner-email", action="append", dest="owner_emails")
        p_ing.add_argument(
            "--gap-minutes",
            type=float,
            default=ThreadStitcher.DEFAULT_GAP_MINUTES,
        )
        p_ing.add_argument(
            "--month-promote",
            type=int,
            default=Tier1Store.DEFAULT_MONTH_PROMOTE_COUNT,
        )
        p_ing.add_argument(
            "--day-promote",
            type=int,
            default=Tier1Store.DEFAULT_DAY_PROMOTE_COUNT,
        )
        p_ing.add_argument(
            "--day-format",
            choices=proto.DayLedgerAdapter.VALID_FORMATS,
            default=proto.DayLedgerAdapter.FMT_PBL_GZ,
        )
        p_ing.add_argument("--no-archive", action="store_true")
        p_ing.add_argument("--keep-raw", action="store_true")
        p_ing.add_argument("--from-scratch", action="store_true")
        p_ing.add_argument("--skip-ingested", action="store_true")
        p_ing.add_argument("-q", "--quiet", action="store_true")
        p_ing.add_argument("--dry-run", action="store_true")
        p_ing.add_argument("--json", action="store_true", dest="as_json")

        p_st = g_sub.add_parser("status", help="Show Google Chat Tier-1/Tier-2 status.")
        p_st.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_st.add_argument("--json", action="store_true", dest="as_json")

        p_rec = g_sub.add_parser(
            "reconstruct",
            help="Reconstruct approximate messages.json from Tier-1 shards.",
        )
        p_rec.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_rec.add_argument("-s", "--snapshot", default="latest")
        p_rec.add_argument("-g", "--group", default=None, metavar="GROUP")
        p_rec.add_argument("-m", "--manifest", default=None, metavar="PATH")
        p_rec.add_argument("-o", "--output", default=None, metavar="PATH")
        p_rec.add_argument("--verify-only", action="store_true")
        p_rec.add_argument("--json", action="store_true", dest="as_json")

        p_ins = g_sub.add_parser(
            "inspect-thread",
            help="Inspect one stitched Google Chat thread.",
        )
        p_ins.add_argument("thread_id", metavar="THREAD_ID")
        p_ins.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_ins.add_argument("--json", action="store_true", dest="as_json")

        p_mut = g_sub.add_parser(
            "mutations",
            help="Inspect logged cross-Takeout message edits and deletions.",
        )
        p_mut.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_mut.add_argument("-g", "--group", default=None, metavar="GROUP")
        p_mut.add_argument("-n", "--limit", type=int, default=25, metavar="N")
        p_mut.add_argument("--json", action="store_true", dest="as_json")
        return p_gc

    @classmethod
    def _runIngest(
        cls, paths: Any, account: str, args: argparse.Namespace, progress: Any
    ) -> int:
        """Execute qs_takeout.py gchat ingest."""
        as_json = bool(getattr(args, "as_json", False))
        quiet = bool(getattr(args, "quiet", False))
        eff_prog = (
            progress
            if progress is not None
            else (
                None
                if (as_json or quiet)
                else takeout.ProgressReporter.forStderr(
                    stage="gchat-ingest", enabled=True
                )
            )
        )
        stream = GchatStream(
            paths=paths,
            account=account,
            month_promote_count=int(
                getattr(args, "month_promote", Tier1Store.DEFAULT_MONTH_PROMOTE_COUNT)
            ),
            day_promote_count=int(
                getattr(args, "day_promote", Tier1Store.DEFAULT_DAY_PROMOTE_COUNT)
            ),
            gap_minutes=float(
                getattr(args, "gap_minutes", ThreadStitcher.DEFAULT_GAP_MINUTES)
            ),
            day_format=str(
                getattr(args, "day_format", proto.DayLedgerAdapter.FMT_PBL_GZ)
            ),
        )
        res = stream.ingest(
            account=account,
            snapshot_ids=getattr(args, "snapshots", None),
            group_dirs=getattr(args, "group_dirs", None),
            owner_emails=getattr(args, "owner_emails", None),
            archive_attachments=not bool(getattr(args, "no_archive", False)),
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
        cls, paths: Any, stream: GchatStream, account: str, args: argparse.Namespace
    ) -> int:
        """Execute qs_takeout.py gchat reconstruct."""
        raw_man = getattr(args, "manifest", None)
        m_path = (
            Path(raw_man).expanduser().resolve()
            if raw_man
            else cls._latestManifest(
                stream,
                account,
                str(getattr(args, "snapshot", "latest")),
                getattr(args, "group", None),
            )
        )
        out_raw = getattr(args, "output", None)
        verify_only = bool(getattr(args, "verify_only", False)) or (out_raw is None)
        res = stream.tier1Store().reconstructMessages(
            m_path, output_path=out_raw, verify_only=verify_only
        )
        if bool(getattr(args, "as_json", False)):
            print(json.dumps(res, indent=2, ensure_ascii=False))
        else:
            mode = "VERIFY" if res["verify_only"] else "WRITE"
            print(
                f"[GCHAT-RECONSTRUCT {mode}] ok={res['ok']} | "
                f"group={res['group_slug']} | "
                f"messages={res['message_count']}/{res['expected_count']} | "
                f"bytes={res['bytes_written']}"
            )
            if res["output_path"]:
                print(f"  Output: {paths.lexicalRel(Path(res['output_path']))}")
        return 0 if res["ok"] else 1

    @classmethod
    def runCli(
        cls,
        paths: Any,
        args: argparse.Namespace,
        progress: Any = None,
    ) -> int:
        """Execute qs_takeout.py gchat subcommands."""
        cmd = str(getattr(args, "gchat_cmd", "") or "").strip()
        if not cmd:
            print(
                "Usage: qs_takeout.py gchat {ingest,status,reconstruct,inspect-thread,mutations}",
                file=sys.stderr,
            )
            return 0
        account = cls.resolveAccount(paths, getattr(args, "account", None))
        if cmd == "ingest":
            return cls._runIngest(paths, account, args, progress)
        stream = GchatStream(paths=paths, account=account)
        if cmd == "status":
            audit = stream.cleanRaw(account=account)
            print(
                json.dumps(audit, indent=2, ensure_ascii=False)
                if bool(getattr(args, "as_json", False))
                else cls.formatStatus(audit)
            )
            return 0
        if cmd == "reconstruct":
            return cls._runReconstruct(paths, stream, account, args)
        if cmd == "inspect-thread":
            tid = str(getattr(args, "thread_id", "")).strip()
            doc = stream.threadStore(account).loadThread(tid)
            if doc is None:
                print(f"Thread not found: {tid}", file=sys.stderr)
                return 1
            print(
                json.dumps(doc, indent=2, ensure_ascii=False)
                if bool(getattr(args, "as_json", False))
                else cls.formatThread(doc)
            )
            return 0
        if cmd == "mutations":
            rows = stream.tier1Store().loadMutations()
            grp = getattr(args, "group", None)
            if grp:
                slug = ChatStreamer.groupSlug(grp)
                rows = [r for r in rows if r.get("group_slug") == slug]
            lim = max(0, int(getattr(args, "limit", 25)))
            rows = rows[-lim:] if lim else rows
            print(
                json.dumps(rows, indent=2, ensure_ascii=False)
                if bool(getattr(args, "as_json", False))
                else cls.formatMutations(rows)
            )
            return 0
        print(f"Unknown gchat subcommand: {cmd}", file=sys.stderr)
        return 1
