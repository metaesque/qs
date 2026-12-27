"""Bidirectional CLI subcommands (pb cat, from-jsonl, verify) for mxy.qs."""

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .EventFrameStore import EventFrameStore
from .EventSchema import EventSchema
from mxy.core import log  # TextTable


class ProtoCli:
    """Implements qs_takeout.py pb cat, from-jsonl, and verify subcommands."""

    FORMAT_JSONL = "jsonl"
    FORMAT_TEXTPROTO = "textproto"
    VALID_FORMATS = (FORMAT_JSONL, FORMAT_TEXTPROTO)

    @classmethod
    def defaultOutPath(cls, jsonl_path: str | Path, raw: bool = False) -> Path:
        """Derive default sibling .pbl.gz or .pbl output path from jsonl_path."""
        src = Path(jsonl_path)
        ext = ".pbl" if raw else ".pbl.gz"
        name = src.name
        stem = name[:-6] if name.lower().endswith(".jsonl") else src.stem
        return src.with_name(f"{stem}{ext}")

    @classmethod
    def discoverTargets(
        cls, paths: Any, explicit_path: Optional[str | Path] = None
    ) -> List[Path]:
        """Resolve an explicit frame path or all .pbl/.pbl.gz under stream root."""
        if explicit_path:
            target = Path(explicit_path).expanduser()
            if target.is_dir():
                return sorted(
                    p
                    for p in target.rglob("*")
                    if p.is_file()
                    and not p.name.startswith(".")
                    and (p.name.endswith(".pbl") or p.name.endswith(".pbl.gz"))
                )
            return [target]
        stream_root = paths.streamRootDir()
        if not stream_root.is_dir():
            return []
        return sorted(
            p
            for p in stream_root.rglob("*")
            if p.is_file()
            and not p.name.startswith(".")
            and (p.name.endswith(".pbl") or p.name.endswith(".pbl.gz"))
        )

    @classmethod
    def formatStatsTable(cls, stats: Mapping[str, Any]) -> str:
        """Render <=80-column from-jsonl conversion metrics via TextTable."""
        mode_lbl = "pbl.gz (gzip)" if stats.get("compressed") else "pbl (raw)"
        rows = [
            ["Events", f"{int(stats.get('event_count') or 0):,}"],
            ["Format", mode_lbl],
            ["JSONL Bytes", f"{int(stats.get('jsonl_bytes') or 0):,} B"],
            ["Raw Proto Bytes", f"{int(stats.get('raw_proto_bytes') or 0):,} B"],
            ["Output Bytes", f"{int(stats.get('proto_bytes') or 0):,} B"],
            [
                "Ratio / Saved",
                f"{float(stats.get('ratio') or 0.0):.2f}x ({float(stats.get('savings_pct') or 0.0):.1f}%)",
            ],
            [
                "Elapsed / Rate",
                f"{float(stats.get('elapsed_ms') or 0.0):.2f} ms ({float(stats.get('events_per_sec') or 0.0):,.1f} ev/s)",
            ],
        ]
        cols = [
            log.ProgressColumn("metric", label="Metric", width=18, align="left"),
            log.ProgressColumn("value", label="Value", width=58, align="left"),
        ]
        tbl = log.TextTable(cols, title="QS Protobuf Conversion", max_width=80)
        return tbl.render(rows)

    @classmethod
    def formatVerifyTable(
        cls, results: Sequence[Mapping[str, Any]], paths: Optional[Any] = None
    ) -> str:
        """Render <=80-column verification summary table via TextTable."""
        rows: List[List[str]] = []
        for item in results:
            status = "RECOVERED" if item.get("recovered") else (
                "OK" if item.get("ok") else "FAIL"
            )
            raw_p = str(item.get("path") or "")
            disp_p = (
                paths.lexicalRel(raw_p)
                if paths is not None and raw_p
                else Path(raw_p).name
            )
            rows.append([
                status,
                f"{int(item.get('frame_count') or 0):,}",
                f"{int(item.get('file_bytes') or 0):,} B",
                disp_p,
            ])
        cols = [
            log.ProgressColumn("status", label="Status", width=9, align="left"),
            log.ProgressColumn("frames", label="Frames", width=8, align="right"),
            log.ProgressColumn("bytes", label="Bytes", width=13, align="right"),
            log.ProgressColumn("file", label="File", width=44, align="left"),
        ]
        tbl = log.TextTable(cols, title="QS Protobuf Verification", max_width=80)
        return tbl.render(rows)

    @classmethod
    def auditResiduals(
        cls, targets: Sequence[Path], top_n: int = 15
    ) -> Dict[str, Any]:
        """Aggregate unmodeled payload_json catch-all keys across frame files."""
        key_bytes: Dict[str, int] = {}
        key_events: Dict[str, int] = {}
        key_streams: Dict[str, set] = {}
        events_total = 0
        events_with_res = 0
        res_bytes_total = 0
        for fp in targets:
            if not fp.is_file():
                continue
            for ev in EventFrameStore.iterEvents(fp, recover_tail=True):
                events_total += 1
                sizes = EventSchema.residualKeys(ev)
                if not sizes:
                    continue
                events_with_res += 1
                stream_lbl = str(ev.get("stream") or "unknown")
                for k, sz in sizes.items():
                    key_bytes[k] = key_bytes.get(k, 0) + sz
                    key_events[k] = key_events.get(k, 0) + 1
                    key_streams.setdefault(k, set()).add(stream_lbl)
                    res_bytes_total += sz
        ranked = sorted(
            key_bytes.keys(), key=lambda k: (-key_bytes[k], -key_events[k], k)
        )
        rows: List[Dict[str, Any]] = []
        for k in ranked[: max(1, int(top_n))]:
            pct = (
                (key_bytes[k] / res_bytes_total) * 100.0
                if res_bytes_total > 0
                else 0.0
            )
            rows.append(
                {
                    "key": k,
                    "events": key_events[k],
                    "bytes": key_bytes[k],
                    "share_pct": round(pct, 1),
                    "streams": sorted(key_streams[k]),
                }
            )
        return {
            "files_checked": len(targets),
            "events_total": events_total,
            "events_with_residual": events_with_res,
            "residual_bytes_total": res_bytes_total,
            "keys": rows,
        }

    @classmethod
    def formatResiduals(cls, report: Mapping[str, Any]) -> str:
        """Render <=80-column residual JSON catch-all audit table."""
        rows: List[List[str]] = []
        for item in report.get("keys") or ():
            rows.append(
                [
                    str(item["key"]),
                    f"{int(item['events']):,}",
                    f"{int(item['bytes']):,} B",
                    f"{float(item['share_pct']):.1f}%",
                    ",".join(item.get("streams") or ()),
                ]
            )
        cols = [
            log.ProgressColumn("key", label="Residual Key", width=22, align="left"),
            log.ProgressColumn("events", label="Events", width=8, align="right"),
            log.ProgressColumn("bytes", label="Bytes", width=13, align="right"),
            log.ProgressColumn("share", label="Share", width=7, align="right"),
            log.ProgressColumn("streams", label="Streams", width=22, align="left"),
        ]
        tbl = log.TextTable(cols, title="QS Residual Catch-All Audit", max_width=80)
        return tbl.render(rows)

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register zero-CWD pb subcommand (cat, from-jsonl, verify, residuals)."""
        p_pb = sub.add_parser(
            "pb",
            help="Inspect, convert, verify, and audit Tier-2 .pbl/.pbl.gz ledgers.",
        )
        pb_sub = p_pb.add_subparsers(dest="pb_cmd")

        p_cat = pb_sub.add_parser(
            "cat", help="Stream .pbl or .pbl.gz frames to JSONL or textproto."
        )
        p_cat.add_argument("path", metavar="PATH")
        p_cat.add_argument(
            "--format",
            dest="out_format",
            choices=cls.VALID_FORMATS,
            default=cls.FORMAT_JSONL,
        )
        p_cat.add_argument("-n", "--limit", type=int, default=None, metavar="N")
        p_cat.add_argument("--recover-tail", action="store_true")
        p_cat.add_argument("--day-record", action="store_true")

        p_from = pb_sub.add_parser(
            "from-jsonl", help="Compile a JSONL file into .pbl.gz or .pbl frames."
        )
        p_from.add_argument("jsonl_path", metavar="JSONL")
        p_from.add_argument("-o", "--output", default=None, metavar="OUT")
        p_from.add_argument("--stream", default="", metavar="SLUG")
        p_from.add_argument("-a", "--account", default="", metavar="ACCOUNT")
        p_from.add_argument("--raw", action="store_true")
        p_from.add_argument("--json", action="store_true", dest="as_json")

        p_ver = pb_sub.add_parser(
            "verify", help="Verify framing and protobuf decoding of .pbl/.pbl.gz files."
        )
        p_ver.add_argument("path", nargs="?", default=None, metavar="PATH")
        p_ver.add_argument("--recover-tail", action="store_true")
        p_ver.add_argument("--json", action="store_true", dest="as_json")

        p_res = pb_sub.add_parser(
            "residuals",
            help="Audit unmodeled payload_json catch-all keys for schema promotion.",
        )
        p_res.add_argument("path", nargs="?", default=None, metavar="PATH")
        p_res.add_argument("--top", type=int, default=15, metavar="N")
        p_res.add_argument("--json", action="store_true", dest="as_json")
        return p_pb

    @classmethod
    def _runCat(cls, args: argparse.Namespace) -> int:
        """Stream decoded frames to stdout as JSONL or textproto."""
        target = Path(args.path).expanduser()
        if not target.is_file():
            print(f"Error: Frame file not found: {target}", file=sys.stderr)
            return 1
        out_fmt = str(getattr(args, "out_format", cls.FORMAT_JSONL))
        as_day = bool(getattr(args, "day_record", False)) and out_fmt == cls.FORMAT_JSONL
        limit = getattr(args, "limit", None)
        emitted = 0
        for ev in EventFrameStore.iterEvents(
            target,
            recover_tail=bool(getattr(args, "recover_tail", False)),
            as_day_record=as_day,
        ):
            if limit is not None and emitted >= limit:
                break
            if out_fmt == cls.FORMAT_TEXTPROTO:
                if emitted > 0:
                    print("")
                print(f"# Frame {emitted + 1}")
                print(EventSchema.toTextproto(ev).rstrip())
            else:
                print(json.dumps(ev, ensure_ascii=False, separators=(",", ":")))
            emitted += 1
        return 0

    @classmethod
    def _runFromJsonl(cls, paths: Any, args: argparse.Namespace) -> int:
        """Compile JSONL to .pbl.gz/.pbl and print TextTable or JSON stats."""
        src = Path(args.jsonl_path).expanduser()
        if not src.is_file():
            print(f"Error: JSONL file not found: {src}", file=sys.stderr)
            return 1
        raw = bool(getattr(args, "raw", False))
        out_p = (
            Path(args.output).expanduser()
            if getattr(args, "output", None)
            else cls.defaultOutPath(src, raw=raw)
        )
        compress = (not raw) if getattr(args, "output", None) is None else None
        if raw:
            compress = False
        stats = EventFrameStore.convertJsonl(
            src,
            out_p,
            stream=str(getattr(args, "stream", "") or ""),
            account=str(getattr(args, "account", "") or ""),
            compress=compress,
        )
        if getattr(args, "as_json", False):
            print(json.dumps(stats, indent=2, ensure_ascii=False))
            return 0
        print(cls.formatStatsTable(stats))
        print(f"  Output: {paths.lexicalRel(out_p)}")
        return 0

    @classmethod
    def _runVerify(cls, paths: Any, args: argparse.Namespace) -> int:
        """Verify one or all discovered .pbl/.pbl.gz files and emit report."""
        targets = cls.discoverTargets(paths, getattr(args, "path", None))
        recover = bool(getattr(args, "recover_tail", False))
        results = [
            EventFrameStore.verifyFile(fp, recover_tail=recover) for fp in targets
        ]
        all_ok = all(bool(r["ok"]) for r in results)
        payload = {
            "ok": all_ok,
            "files_checked": len(results),
            "frames_total": sum(int(r["frame_count"]) for r in results),
            "failed_count": sum(1 for r in results if not r["ok"]),
            "results": results,
        }
        if getattr(args, "as_json", False):
            print(json.dumps(payload, indent=2, ensure_ascii=False))
            return 0 if all_ok else 1
        if not results:
            root_rel = paths.lexicalRel(paths.streamRootDir())
            print(
                f"QS Protobuf Verification: 0 .pbl/.pbl.gz files found under {root_rel}/."
            )
            return 0
        print(cls.formatVerifyTable(results, paths=paths))
        for r in results:
            if not r["ok"] and r.get("tail_error"):
                print(f"  FAIL {r['path']}: {r['tail_error']}", file=sys.stderr)
        return 0 if all_ok else 1

    @classmethod
    def _runResiduals(cls, paths: Any, args: argparse.Namespace) -> int:
        """Audit payload_json catch-all keys across one or all frame files."""
        targets = cls.discoverTargets(paths, getattr(args, "path", None))
        report = cls.auditResiduals(targets, top_n=int(getattr(args, "top", 15)))
        if getattr(args, "as_json", False):
            print(json.dumps(report, indent=2, ensure_ascii=False))
            return 0
        if not targets:
            print("QS Residual Catch-All Audit: 0 .pbl/.pbl.gz files found.")
            return 0
        if not report["keys"]:
            print(
                f"QS Residual Catch-All Audit: 0 residual keys across "
                f"{report['events_total']} events."
            )
            return 0
        print(cls.formatResiduals(report))
        print(
            f"  Summary: files={report['files_checked']} | "
            f"events={report['events_total']:,} | "
            f"with_residual={report['events_with_residual']:,} | "
            f"residual_bytes={report['residual_bytes_total']:,} B"
        )
        return 0

    @classmethod
    def runCli(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute qs_takeout.py pb subcommands."""
        pb_cmd = str(getattr(args, "pb_cmd", "") or "")
        if pb_cmd == "cat":
            return cls._runCat(args)
        if pb_cmd == "from-jsonl":
            return cls._runFromJsonl(paths, args)
        if pb_cmd == "verify":
            return cls._runVerify(paths, args)
        if pb_cmd == "residuals":
            return cls._runResiduals(paths, args)
        print(
            "Usage: qs_takeout.py pb {cat,from-jsonl,verify,residuals} ...",
            file=sys.stderr,
        )
        return 1
