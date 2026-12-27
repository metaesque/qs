"""Unified qs stream {build,stats,search,list} CLI backed by StreamRegistry."""

import argparse
import inspect
import json
from pathlib import Path
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .StreamRegistry import StreamRegistry
from mxy import qs  # Paths, Stream
from mxy.core import log  # TextTable
from mxy.qs import proto, streams  # DayLedgerAdapter, EventFrameStore, HostLayout


class StreamCmd:
    """Implements qs stream {build,stats,search,list} across registered plugins."""

    DEFAULT_TZ = streams.HostLayout.DEFAULT_TZ
    _DAY_FMTS: Tuple[str, ...] = (
        proto.DayLedgerAdapter.FMT_PBL_GZ,
        proto.DayLedgerAdapter.FMT_PBL,
        proto.DayLedgerAdapter.FMT_JSONL,
    )

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register the qs stream subcommand family (build/stats/search/list)."""
        p_st = sub.add_parser(
            "stream",
            help="Build, inspect, search, or list dynamically registered QS streams.",
        )
        s_sub = p_st.add_subparsers(dest="stream_action")

        p_build = s_sub.add_parser(
            "build",
            help="Convert raw/Tier-1 inputs into Tier-2 ledgers under qs/data/stream/.",
        )
        p_build.add_argument("streams", nargs="*", metavar="STREAM")
        p_build.add_argument("--host", default="", metavar="HOST")
        p_build.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_build.add_argument("--tz", default=cls.DEFAULT_TZ, metavar="TZ")
        p_build.add_argument("--from-scratch", action="store_true")
        p_build.add_argument("--dry-run", action="store_true")
        p_build.add_argument("--json", action="store_true", dest="as_json")

        p_stats = s_sub.add_parser(
            "stats",
            help="Show Tier-2 day, event, and scope counts across streams.",
        )
        p_stats.add_argument("streams", nargs="*", metavar="STREAM")
        p_stats.add_argument("--host", default="", metavar="HOST")
        p_stats.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_stats.add_argument("--json", action="store_true", dest="as_json")

        p_srch = s_sub.add_parser(
            "search",
            help="Regex search across Tier-2 daily ledgers for one or all streams.",
        )
        p_srch.add_argument("pattern", metavar="REGEX")
        p_srch.add_argument("streams", nargs="*", metavar="STREAM")
        p_srch.add_argument("--scope", default=None, metavar="SCOPE")
        p_srch.add_argument("--since", default=None, metavar="YYYY-MM-DD")
        p_srch.add_argument("--until", default=None, metavar="YYYY-MM-DD")
        p_srch.add_argument("-s", "--case-sensitive", action="store_true")
        p_srch.add_argument("-n", "--limit", type=int, default=50, metavar="N")
        p_srch.add_argument("--json", action="store_true", dest="as_json")

        p_list = s_sub.add_parser(
            "list",
            help="List dynamically discovered Stream plugins and companion CLIs.",
        )
        p_list.add_argument(
            "--scope-kind",
            choices=qs.Stream.SCOPE_KINDS,
            default=None,
            help="Filter registered streams by scope kind (host or account).",
        )
        p_list.add_argument("--json", action="store_true", dest="as_json")
        return p_st

    @staticmethod
    def _filterKwargs(fn: Any, raw_kwargs: Mapping[str, Any]) -> Dict[str, Any]:
        """Filter kwargs to parameters accepted by fn (preserving **kwargs)."""
        sig = inspect.signature(fn)
        has_var = any(
            p.kind == inspect.Parameter.VAR_KEYWORD
            for p in sig.parameters.values()
        )
        if has_var:
            return dict(raw_kwargs)
        return {k: v for k, v in raw_kwargs.items() if k in sig.parameters}

    @classmethod
    def _invokeBuild(cls, inst: Any, raw_kwargs: Mapping[str, Any]) -> Dict[str, Any]:
        """Run inst.ingest(...) when available, else inst.runPipeline(...)."""
        target = getattr(inst, "ingest", None)
        if not callable(target):
            target = inst.runPipeline
        call_kw = cls._filterKwargs(target, raw_kwargs)
        res = target(**call_kw)
        return dict(res) if isinstance(res, Mapping) else {"result": res}

    @staticmethod
    def _extractCounts(payload: Mapping[str, Any]) -> Tuple[int, int, List[str]]:
        """Extract (days_count, items_count, receipts) from an ingest result."""
        receipts = [str(r) for r in (payload.get("output_rel_paths") or ()) if r]
        inter = payload.get("intermediary")
        src = inter if isinstance(inter, Mapping) else payload
        idx = src.get("index") if isinstance(src.get("index"), Mapping) else src
        days = int(
            src.get("days_updated")
            or idx.get("day_count")
            or payload.get("days_updated")
            or 0
        )
        items = int(
            idx.get("event_count")
            or idx.get("command_count")
            or idx.get("message_count")
            or idx.get("turn_count")
            or src.get("events_added")
            or src.get("turns_added")
            or src.get("records_added")
            or payload.get("turns_added")
            or payload.get("events_added")
            or 0
        )
        return days, items, receipts

    @classmethod
    def _buildHostEntry(
        cls,
        reg: StreamRegistry,
        slug: str,
        *,
        host: str,
        tz: str,
        dry_run: bool,
        from_scratch: bool,
    ) -> Dict[str, Any]:
        """Build one host-scoped Stream plugin and summarize counts/receipts."""
        inst = reg.instantiate(slug)
        res = cls._invokeBuild(
            inst,
            {
                "host": host,
                "tz": tz,
                "dry_run": dry_run,
                "from_scratch": from_scratch,
            },
        )
        days, items, receipts = cls._extractCounts(res)
        hosts = list(res.get("hosts") or ())
        if not hosts and host:
            hosts = [host]
        return {
            "stream": slug,
            "scope_kind": qs.Stream.SCOPE_HOST,
            "scopes": hosts,
            "status": "dry-run" if dry_run else "ok",
            "days": days,
            "items": items,
            "receipts": receipts,
            "error": "",
        }

    @classmethod
    def _buildAccountEntry(
        cls,
        paths: Any,
        reg: StreamRegistry,
        slug: str,
        *,
        account: Optional[str],
        dry_run: bool,
        from_scratch: bool,
    ) -> Dict[str, Any]:
        """Build one account-scoped Stream plugin across target accounts."""
        if account and str(account).strip():
            accounts = [str(account).strip()]
        else:
            accounts = sorted(set(paths.accounts()) | set(paths.streamScopes(slug)))
        if not accounts:
            return {
                "stream": slug,
                "scope_kind": qs.Stream.SCOPE_ACCOUNT,
                "scopes": [],
                "status": "skipped",
                "days": 0,
                "items": 0,
                "receipts": [],
                "error": "no accounts discovered",
            }
        tot_days, tot_items = 0, 0
        receipts: List[str] = []
        for acct in accounts:
            inst = reg.instantiate(slug, account=acct)
            res = cls._invokeBuild(
                inst,
                {
                    "account": acct,
                    "dry_run": dry_run,
                    "from_scratch": from_scratch,
                },
            )
            d_n, i_n, recs = cls._extractCounts(res)
            tot_days += d_n
            tot_items += i_n
            receipts.extend(recs)
        return {
            "stream": slug,
            "scope_kind": qs.Stream.SCOPE_ACCOUNT,
            "scopes": accounts,
            "status": "dry-run" if dry_run else "ok",
            "days": tot_days,
            "items": tot_items,
            "receipts": list(dict.fromkeys(receipts)),
            "error": "",
        }

    @classmethod
    def buildStreams(
        cls,
        paths: Any,
        streams_arg: Optional[Sequence[str]] = None,
        *,
        host: str = "",
        account: Optional[str] = None,
        tz: str = DEFAULT_TZ,
        dry_run: bool = False,
        from_scratch: bool = False,
        registry: Optional[StreamRegistry] = None,
    ) -> Dict[str, Any]:
        """Build Tier-2 ledgers for specified or all dynamically registered streams."""
        eff_tz = str(tz or cls.DEFAULT_TZ).strip() or cls.DEFAULT_TZ
        streams.HostLayout.resolveZone(eff_tz)
        reg = registry if registry is not None else StreamRegistry(paths=paths)
        if streams_arg:
            entries = [reg.require(s) for s in streams_arg]
        else:
            entries = reg.listStreams()

        rows: List[Dict[str, Any]] = []
        all_receipts: List[str] = []
        errors = 0
        for entry in entries:
            slug = str(entry["slug"])
            kind = str(entry["scope_kind"])
            try:
                if kind == qs.Stream.SCOPE_HOST:
                    row = cls._buildHostEntry(
                        reg,
                        slug,
                        host=host,
                        tz=eff_tz,
                        dry_run=dry_run,
                        from_scratch=from_scratch,
                    )
                else:
                    row = cls._buildAccountEntry(
                        paths,
                        reg,
                        slug,
                        account=account,
                        dry_run=dry_run,
                        from_scratch=from_scratch,
                    )
            except Exception as exc:
                errors += 1
                row = {
                    "stream": slug,
                    "scope_kind": kind,
                    "scopes": [],
                    "status": "error",
                    "days": 0,
                    "items": 0,
                    "receipts": [],
                    "error": f"{type(exc).__name__}: {exc}",
                }
            rows.append(row)
            all_receipts.extend(row["receipts"])

        return {
            "action": "build",
            "dry_run": bool(dry_run),
            "tz": eff_tz,
            "streams_processed": len(rows),
            "errors": errors,
            "results": rows,
            "output_rel_paths": list(dict.fromkeys(all_receipts)),
        }

    @staticmethod
    def _readScopeStats(paths: Any, slug: str, scope: str) -> Dict[str, Any]:
        """Read day count, item count, and date span for one Tier-2 scope."""
        s_dir = paths.streamDir(slug, scope)
        days_dir = s_dir / "days"
        dates = (
            proto.DayLedgerAdapter(days_dir, stream=slug, account=scope).listDates()
            if days_dir.is_dir()
            else []
        )
        idx_p = s_dir / "index.json"
        events = 0
        first_d = dates[0] if dates else ""
        last_d = dates[-1] if dates else ""
        if idx_p.is_file():
            try:
                idx = json.loads(idx_p.read_text(encoding="utf-8"))
                tot = idx.get("totals") if isinstance(idx.get("totals"), Mapping) else idx
                events = int(
                    tot.get("event_count")
                    or tot.get("command_count")
                    or tot.get("message_count")
                    or tot.get("turn_count")
                    or tot.get("record_count")
                    or 0
                )
                first_d = str(tot.get("first_day_ymd") or tot.get("first_date_ymd") or first_d)
                last_d = str(tot.get("last_day_ymd") or tot.get("last_date_ymd") or last_d)
            except (OSError, ValueError):
                pass
        return {
            "scope": scope,
            "days": len(dates),
            "events": events,
            "first_day": first_d,
            "last_day": last_d,
        }

    @classmethod
    def collectStats(
        cls,
        paths: Any,
        streams_arg: Optional[Sequence[str]] = None,
        *,
        host: str = "",
        account: Optional[str] = None,
        registry: Optional[StreamRegistry] = None,
    ) -> Dict[str, Any]:
        """Aggregate Tier-2 scope, day, and event stats across streams."""
        reg = registry if registry is not None else StreamRegistry(paths=paths)
        if streams_arg:
            entries = [reg.require(s) for s in streams_arg]
        else:
            entries = reg.listStreams()

        rows: List[Dict[str, Any]] = []
        for entry in entries:
            slug = str(entry["slug"])
            kind = str(entry["scope_kind"])
            scopes = paths.streamScopes(slug)
            filt = (host if kind == qs.Stream.SCOPE_HOST else (account or "")).strip().lower()
            if filt:
                scopes = [sc for sc in scopes if sc.lower() == filt]
            per_scope = [cls._readScopeStats(paths, slug, sc) for sc in scopes]
            firsts = [r["first_day"] for r in per_scope if r["first_day"]]
            lasts = [r["last_day"] for r in per_scope if r["last_day"]]
            rows.append(
                {
                    "stream": slug,
                    "scope_kind": kind,
                    "scope_count": len(per_scope),
                    "scopes": [r["scope"] for r in per_scope],
                    "days": sum(r["days"] for r in per_scope),
                    "events": sum(r["events"] for r in per_scope),
                    "first_day": min(firsts) if firsts else "",
                    "last_day": max(lasts) if lasts else "",
                    "per_scope": per_scope,
                }
            )
        return {
            "action": "stats",
            "stream_count": len(rows),
            "total_days": sum(r["days"] for r in rows),
            "total_events": sum(r["events"] for r in rows),
            "streams": rows,
        }

    @classmethod
    def _readDayRecords(
        cls, adapter: Any, days_dir: Path, date_ymd: str
    ) -> List[Dict[str, Any]]:
        """Read day records from nested days/YYYY/ or flat days/ fallback."""
        if adapter.existingPaths(date_ymd):
            return list(adapter.loadDay(date_ymd, as_day_record=False))
        for fmt in cls._DAY_FMTS:
            flat_p = days_dir / f"{date_ymd}.{fmt}"
            if not flat_p.is_file():
                continue
            if fmt == proto.DayLedgerAdapter.FMT_JSONL:
                return [
                    json.loads(ln)
                    for ln in flat_p.read_text(encoding="utf-8").splitlines()
                    if ln.strip()
                ]
            return list(
                proto.EventFrameStore.readEvents(
                    flat_p, recover_tail=True, as_day_record=False
                )
            )
        return []

    @staticmethod
    def _matchRecord(rx: re.Pattern[str], rec: Mapping[str, Any]) -> Optional[str]:
        """Return compact matched snippet if rx matches record fields."""
        fields: List[str] = []
        for key in ("title", "text_body", "entity_ref", "event_kind"):
            val = rec.get(key)
            if isinstance(val, str) and val.strip():
                fields.append(val.strip())
        attrs = rec.get("attrs")
        if isinstance(attrs, Mapping):
            for val in attrs.values():
                if isinstance(val, str) and val.strip():
                    fields.append(val.strip())
        for text in fields:
            if rx.search(text):
                one_line = " ".join(text.split())
                return one_line[:120]
        return None

    @classmethod
    def searchStreams(
        cls,
        paths: Any,
        pattern: str,
        *,
        streams_arg: Optional[Sequence[str]] = None,
        scope: Optional[str] = None,
        since: Optional[str] = None,
        until: Optional[str] = None,
        case_sensitive: bool = False,
        limit: int = 50,
        registry: Optional[StreamRegistry] = None,
    ) -> Dict[str, Any]:
        """Search Tier-2 daily ledgers by regex across specified or all streams."""
        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            rx = re.compile(str(pattern), flags)
        except re.error as exc:
            raise ValueError(f"Invalid search regex {pattern!r}: {exc}") from exc

        reg = registry if registry is not None else StreamRegistry(paths=paths)
        if streams_arg:
            slugs = [reg.require(s)["slug"] for s in streams_arg]
        else:
            on_disk: List[str] = []
            root = paths.streamRootDir()
            if root.is_dir():
                on_disk = [
                    p.name
                    for p in sorted(root.iterdir(), key=lambda p: p.name)
                    if p.is_dir() and not p.name.startswith((".", "_"))
                ]
            slugs = sorted(set(reg.discover().keys()) | set(on_disk))

        sc_filt = str(scope or "").strip().lower()
        max_hits = max(1, int(limit))
        matches: List[Dict[str, Any]] = []
        scanned_days = 0

        for slug in slugs:
            for sc in paths.streamScopes(slug):
                if sc_filt and sc.lower() != sc_filt:
                    continue
                days_dir = paths.streamDir(slug, sc) / "days"
                if not days_dir.is_dir():
                    continue
                adapter = proto.DayLedgerAdapter(days_dir, stream=slug, account=sc)
                for ymd in reversed(adapter.listDates()):
                    if since and ymd < since:
                        continue
                    if until and ymd > until:
                        continue
                    scanned_days += 1
                    for rec in cls._readDayRecords(adapter, days_dir, ymd):
                        snippet = cls._matchRecord(rx, rec)
                        if snippet is None:
                            continue
                        matches.append(
                            {
                                "date_ymd": ymd,
                                "stream": slug,
                                "scope": sc,
                                "event_id": str(rec.get("event_id") or rec.get("record_id") or ""),
                                "snippet": snippet,
                            }
                        )
                        if len(matches) >= max_hits:
                            return {
                                "action": "search",
                                "pattern": pattern,
                                "match_count": len(matches),
                                "truncated": True,
                                "scanned_days": scanned_days,
                                "matches": matches,
                            }
        return {
            "action": "search",
            "pattern": pattern,
            "match_count": len(matches),
            "truncated": False,
            "scanned_days": scanned_days,
            "matches": matches,
        }

    @classmethod
    def listStreams(
        cls,
        paths: Any,
        *,
        scope_kind: Optional[str] = None,
        registry: Optional[StreamRegistry] = None,
    ) -> Dict[str, Any]:
        """List dynamically discovered Stream plugins and on-disk scope counts."""
        reg = registry if registry is not None else StreamRegistry(paths=paths)
        entries = reg.listStreams(scope_kind=scope_kind)
        serial = [
            {
                "slug": e["slug"],
                "scope_kind": e["scope_kind"],
                "class_name": e["class_name"],
                "cli_name": e["cli_name"],
                "doc": e["doc"],
                "scopes": paths.streamScopes(e["slug"]),
            }
            for e in entries
        ]
        return {
            "action": "list",
            "count": len(serial),
            "streams": serial,
            "errors": reg.errors(),
        }

    @classmethod
    def formatBuild(cls, result: Mapping[str, Any], max_width: int = 80) -> str:
        """Render <=80-column TextTable build summary and Output receipts."""
        tag = "[STREAM BUILD DRY-RUN]" if result.get("dry_run") else "[STREAM BUILD]"
        tbl = log.TextTable(
            [
                {"key": "stream", "label": "STREAM", "width": 12, "align": "left"},
                {"key": "scope_kind", "label": "KIND", "width": 8, "align": "left"},
                {"key": "status", "label": "STATUS", "width": 8, "align": "left"},
                {"key": "days", "label": "DAYS", "width": 6, "align": "right"},
                {"key": "items", "label": "ITEMS", "width": 7, "align": "right"},
                {"key": "note", "label": "SCOPES / NOTE", "width": max(14, max_width - 51), "align": "left"},
            ],
            title=f"{tag} streams={result.get('streams_processed', 0)} errors={result.get('errors', 0)}",
            max_width=max_width,
        )
        rows = [
            {
                "stream": str(r["stream"]),
                "scope_kind": str(r["scope_kind"]),
                "status": str(r["status"]),
                "days": int(r["days"]),
                "items": int(r["items"]),
                "note": str(r["error"]) if r["error"] else (",".join(r["scopes"]) or "-"),
            }
            for r in (result.get("results") or ())
        ]
        lines = [tbl.render(rows)]
        rels = list(result.get("output_rel_paths") or ())
        if len(rels) <= 20:
            lines.extend(f"  Output: {rel}" for rel in rels)
        else:
            samples = ", ".join([*rels[:3], rels[-1]])
            lines.append(f"  Output pattern: qs/data/stream/<stream>/<scope>/* ({len(rels)} files; samples: {samples})")
        return "\n".join(lines)

    @classmethod
    def formatStats(cls, result: Mapping[str, Any], max_width: int = 80) -> str:
        """Render <=80-column TextTable summary of Tier-2 stream stats."""
        tbl = log.TextTable(
            [
                {"key": "stream", "label": "STREAM", "width": 12, "align": "left"},
                {"key": "kind", "label": "KIND", "width": 7, "align": "left"},
                {"key": "scopes", "label": "SC", "width": 3, "align": "right"},
                {"key": "days", "label": "DAYS", "width": 6, "align": "right"},
                {"key": "events", "label": "EVENTS", "width": 8, "align": "right"},
                {"key": "span", "label": "DATE SPAN", "width": max(16, max_width - 46), "align": "left"},
            ],
            title=f"[STREAM STATS] streams={result.get('stream_count', 0)} days={result.get('total_days', 0)}",
            max_width=max_width,
        )
        rows = [
            {
                "stream": str(r["stream"]),
                "kind": str(r["scope_kind"]),
                "scopes": int(r["scope_count"]),
                "days": int(r["days"]),
                "events": int(r["events"]),
                "span": f"{r['first_day']}..{r['last_day']}" if r["first_day"] else "-",
            }
            for r in (result.get("streams") or ())
        ]
        return tbl.render(rows)

    @classmethod
    def formatSearch(cls, result: Mapping[str, Any], max_width: int = 80) -> str:
        """Render <=80-column TextTable of cross-stream regex search hits."""
        tbl = log.TextTable(
            [
                {"key": "date_ymd", "label": "DATE", "width": 10, "align": "left"},
                {"key": "stream", "label": "STREAM", "width": 9, "align": "left"},
                {"key": "scope", "label": "SCOPE", "width": 11, "align": "left"},
                {"key": "snippet", "label": "MATCH", "width": max(18, max_width - 38), "align": "left"},
            ],
            title=f"[STREAM SEARCH] hits={result.get('match_count', 0)} days={result.get('scanned_days', 0)}",
            max_width=max_width,
        )
        return tbl.render(list(result.get("matches") or ()))

    @classmethod
    def runCli(
        cls,
        paths: Any,
        args: argparse.Namespace,
        registry: Optional[StreamRegistry] = None,
    ) -> int:
        """Execute qs stream {build,stats,search,list} and emit text or JSON."""
        action = str(getattr(args, "stream_action", "") or "list").strip().lower()
        as_json = bool(getattr(args, "as_json", False))
        if action == "list":
            res = cls.listStreams(
                paths,
                scope_kind=getattr(args, "scope_kind", None),
                registry=registry,
            )
            if as_json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                print(StreamRegistry.formatTable(res["streams"]))
            return 0
        if action == "build":
            res = cls.buildStreams(
                paths,
                streams_arg=getattr(args, "streams", None) or None,
                host=str(getattr(args, "host", "") or ""),
                account=getattr(args, "account", None),
                tz=str(getattr(args, "tz", cls.DEFAULT_TZ) or cls.DEFAULT_TZ),
                dry_run=bool(getattr(args, "dry_run", False)),
                from_scratch=bool(getattr(args, "from_scratch", False)),
                registry=registry,
            )
            if as_json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                print(cls.formatBuild(res))
            return 1 if res["errors"] > 0 else 0
        if action == "stats":
            res = cls.collectStats(
                paths,
                streams_arg=getattr(args, "streams", None) or None,
                host=str(getattr(args, "host", "") or ""),
                account=getattr(args, "account", None),
                registry=registry,
            )
            if as_json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                print(cls.formatStats(res))
            return 0
        if action == "search":
            res = cls.searchStreams(
                paths,
                pattern=str(getattr(args, "pattern", "") or ""),
                streams_arg=getattr(args, "streams", None) or None,
                scope=getattr(args, "scope", None),
                since=getattr(args, "since", None),
                until=getattr(args, "until", None),
                case_sensitive=bool(getattr(args, "case_sensitive", False)),
                limit=int(getattr(args, "limit", 50) or 50),
                registry=registry,
            )
            if as_json:
                print(json.dumps(res, indent=2, ensure_ascii=False))
            else:
                print(cls.formatSearch(res))
            return 0
        raise ValueError(f"Unknown stream action: {action!r}")
