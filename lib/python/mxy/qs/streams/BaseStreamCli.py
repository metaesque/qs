"""Reusable CLI formatting, argument registration, and scope helpers for streams."""

import argparse
import json
from typing import Any, Callable, List, Mapping, Optional, Sequence

from .BaseTimelineStore import BaseTimelineStore
from .HostLayout import HostLayout
from mxy.core import log  # TextTable


class BaseStreamCli:
    """Shared <=80-col TextTable, JSON emission, and flag builders for stream CLIs."""

    SCOPE_KIND: str = ""
    DEFAULT_TZ: str = HostLayout.DEFAULT_TZ

    @classmethod
    def emitOutput(
        cls,
        payload: Any,
        formatter: Callable[[Any], str],
        as_json: bool = False,
    ) -> None:
        """Print payload as formatted JSON or rendered plain-text table."""
        if as_json:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            print(formatter(payload))

    @classmethod
    def renderKvTable(
        cls,
        title: str,
        rows: Sequence[Mapping[str, Any]],
        receipts: Sequence[str] = (),
        max_width: int = 80,
        label_width: int = 15,
    ) -> str:
        """Render <=80-column METRIC/VALUE TextTable plus up to 20 Output receipts."""
        val_width = max(20, int(max_width) - int(label_width) - 4)
        tbl = log.TextTable(
            [
                {"key": "metric", "label": "METRIC", "width": int(label_width), "align": "left"},
                {"key": "value", "label": "VALUE", "width": val_width, "align": "left"},
            ],
            title=str(title),
            max_width=int(max_width),
        )
        lines: List[str] = [tbl.render(list(rows))]
        for rel in list(receipts)[:20]:
            lines.append(f"  Output: {rel}")
        return "\n".join(lines)

    @classmethod
    def formatDuration(cls, seconds: float) -> str:
        """Format duration seconds compactly as hours, minutes, or seconds."""
        sec = max(0.0, float(seconds or 0.0))
        if sec >= 3600.0:
            return f"{sec / 3600.0:.2f}h ({int(round(sec))}s)"
        if sec >= 60.0:
            return f"{sec / 60.0:.1f}m ({int(round(sec))}s)"
        return f"{sec:.1f}s"

    @classmethod
    def resolveTz(cls, args: Any, default_tz: str = DEFAULT_TZ) -> str:
        """Read and validate IANA timezone from parsed CLI args."""
        raw = str(getattr(args, "tz", default_tz) or default_tz).strip()
        tz = raw or default_tz
        HostLayout.resolveZone(tz)
        return tz

    @classmethod
    def formatHostScope(
        cls, hosts: Sequence[str] = (), host_filter: str = ""
    ) -> str:
        """Format concise host scope suffix for <=80-col CLI table headers."""
        clean_filt = str(host_filter or "").strip()
        if clean_filt:
            return f"host={clean_filt}"
        clean_hosts = [str(h).strip() for h in hosts if str(h).strip()]
        if not clean_hosts:
            return "hosts=none"
        if len(clean_hosts) == 1:
            return f"host={clean_hosts[0]}"
        if len(clean_hosts) <= 3:
            return f"hosts={','.join(clean_hosts)}"
        return f"hosts={len(clean_hosts)}"

    @classmethod
    def addHostIngestArgs(
        cls,
        parser: argparse.ArgumentParser,
        *,
        default_format: str = BaseTimelineStore.FMT_PBL_GZ,
        valid_formats: Sequence[str] = BaseTimelineStore.VALID_FORMATS,
        default_tz: str = DEFAULT_TZ,
    ) -> argparse.ArgumentParser:
        """Attach standard host-scoped ingest flags (zero account default)."""
        parser.add_argument("--source", action="append", dest="sources", metavar="PATH")
        parser.add_argument("--host", default="", metavar="HOST")
        parser.add_argument("--tz", default=default_tz, metavar="TZ")
        parser.add_argument(
            "--day-format",
            choices=tuple(valid_formats),
            default=default_format,
        )
        parser.add_argument("--force-rescan", action="store_true")
        parser.add_argument("--from-scratch", action="store_true")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--json", action="store_true", dest="as_json")
        return parser

    @classmethod
    def addHostStatsArgs(
        cls,
        parser: argparse.ArgumentParser,
        *,
        default_tz: str = DEFAULT_TZ,
    ) -> argparse.ArgumentParser:
        """Attach standard host-scoped stats flags (zero account default)."""
        parser.add_argument("--host", default="", metavar="HOST")
        parser.add_argument("--tz", default=default_tz, metavar="TZ")
        parser.add_argument("--json", action="store_true", dest="as_json")
        return parser

    @classmethod
    def addHostSearchArgs(
        cls,
        parser: argparse.ArgumentParser,
        *,
        default_tz: str = DEFAULT_TZ,
        default_limit: int = 50,
    ) -> argparse.ArgumentParser:
        """Attach standard host-scoped regex and date-window search flags."""
        parser.add_argument("pattern", nargs="?", default=None, metavar="REGEX")
        parser.add_argument("--host", default=None, metavar="HOST")
        parser.add_argument("--tz", default=default_tz, metavar="TZ")
        parser.add_argument("--since", default=None, metavar="YYYY-MM-DD")
        parser.add_argument("--until", default=None, metavar="YYYY-MM-DD")
        parser.add_argument("-s", "--case-sensitive", action="store_true")
        parser.add_argument(
            "-n", "--limit", type=int, default=int(default_limit), metavar="N"
        )
        parser.add_argument("--json", action="store_true", dest="as_json")
        return parser

    @classmethod
    def resolveAccount(
        cls, paths: Any, raw_account: Optional[str] = None
    ) -> str:
        """Resolve explicit or single discovered account for account-scoped CLIs."""
        if cls.SCOPE_KIND == "host":
            raise ValueError(
                "Host-scoped CLI must not resolve an account; partition by --host."
            )
        if raw_account and str(raw_account).strip():
            return str(raw_account).strip()
        from mxy.qs.takeout.gemini import catalog  # ChatCatalog

        accounts = catalog.ChatCatalog.discoverAccounts(paths)
        if len(accounts) == 1:
            return accounts[0]
        if not accounts:
            raise ValueError(
                "No accounts discovered; pass --account ACCOUNT explicitly."
            )
        raise ValueError(
            f"Multiple accounts discovered ({', '.join(accounts)}); pass --account ACCOUNT."
        )
