"""CLI subcommands for Chrome /u/N account resolution and Takeout requests."""

import argparse
import json
from typing import Any, List, Mapping, Optional, Sequence

from .HelpFormatter import HelpFormatter
from mxy.qs import takeout  # ChromeAccountResolver, TakeoutRequestPlanner

_ROOT_VALUE_OPTS = frozenset({"--projects-root", "--archive-root"})
_HELP_TOKENS = frozenset({"-h", "--help", "help", "helpsh"})
_ACTION_ALIASES = {
    "accounts": "accounts",
    "ac": "accounts",
    "request": "request",
    "rq": "request",
}


class TakeoutCmd:
    """Dispatches mqs takeout accounts and mqs takeout request commands."""

    @staticmethod
    def _stripGlobalOpts(argv: Sequence[str]) -> List[str]:
        """Return argv tokens following leading --projects-root/--archive-root."""
        tokens = [str(t) for t in argv]
        idx = 0
        n = len(tokens)
        while idx < n:
            tok = tokens[idx]
            if tok in _ROOT_VALUE_OPTS and (idx + 1) < n:
                idx += 2
                continue
            if any(tok.startswith(f"{opt}=") for opt in _ROOT_VALUE_OPTS):
                idx += 1
                continue
            break
        return tokens[idx:]

    @classmethod
    def isHelpOnly(cls, argv: Sequence[str]) -> bool:
        """Return True when argv asks for top-level takeout subcommand help."""
        rest = cls._stripGlobalOpts(argv)
        if not rest or rest[0].lower() != "takeout":
            return False
        if len(rest) == 1:
            return True
        return len(rest) == 2 and rest[1].lower() in _HELP_TOKENS

    @classmethod
    def matchesCleanArgv(cls, argv: Sequence[str]) -> bool:
        """Return True when normalized clean argv targets TakeoutCmd actions."""
        rest = cls._stripGlobalOpts(argv)
        if len(rest) < 2:
            return False
        return rest[0].lower() == "get" and rest[1].lower() in (
            "accounts",
            "request",
        )

    @classmethod
    def renderHelp(cls, max_cols: int = 80) -> str:
        """Render col-28 aligned help for the takeout command family."""
        rows = (
            ("takeout", "Resolve Chrome /u/N slots and request Takeout exports"),
            ("  accounts|ac", "List Chrome profiles and /u/N Takeout slots"),
            ("  request|rq", "Plan or open authenticated /u/N Takeout export"),
            ("  get|tk", "Unpack ~/Downloads Takeout archives"),
        )
        lines = [
            HelpFormatter._formatRow(left, desc, max_cols)
            for left, desc in rows
        ]
        return "\n".join(lines) + "\n"

    @staticmethod
    def _addActionSubparsers(parent: argparse.ArgumentParser) -> None:
        """Attach accounts and request subparsers onto parent parser."""
        sub = parent.add_subparsers(
            dest="takeout_action", metavar="TAKEOUT_ACTION"
        )
        p_acc = sub.add_parser(
            "accounts",
            aliases=["ac"],
            help="List Chrome profiles, display names, and /u/N Takeout URLs.",
        )
        p_acc.add_argument(
            "--chrome-dir",
            default=None,
            metavar="PATH",
            help="Override Chrome User Data directory.",
        )
        p_acc.add_argument(
            "--config",
            default=None,
            metavar="PATH",
            help="Override accounts.json configuration path.",
        )
        p_acc.add_argument(
            "--all",
            action="store_true",
            dest="include_all",
            help="Include secondary duplicate profile bindings per email.",
        )
        p_acc.add_argument("--json", action="store_true", dest="as_json")

        p_req = sub.add_parser(
            "request",
            aliases=["rq"],
            help="Validate services and open or script a /u/N Takeout export.",
        )
        p_req.add_argument(
            "-a",
            "--account",
            required=True,
            metavar="EMAIL",
            help="Google account email or accounts.json alias.",
        )
        p_req.add_argument(
            "-s",
            "--services",
            action="extend",
            nargs="+",
            required=True,
            metavar="SPEC",
            help="Comma or space-separated service slugs, data-ids, or tiers.",
        )
        p_req.add_argument(
            "-f",
            "--format",
            default="tgz",
            dest="archive_format",
            metavar="FMT",
            help="Export archive format: tgz or zip (default: tgz).",
        )
        p_req.add_argument(
            "--max-size-gb",
            type=int,
            default=50,
            metavar="GB",
            help="Archive split size in GB: 1, 2, 4, 10, or 50 (default: 50).",
        )
        p_req.add_argument(
            "--open",
            action="store_true",
            dest="open_browser",
            help="Open authenticated Chrome --profile-directory at /u/N URL.",
        )
        p_req.add_argument(
            "--cdp-port",
            type=int,
            default=None,
            metavar="PORT",
            help="Optional Chrome DevTools Protocol port for DOM selection.",
        )
        p_req.add_argument(
            "--js",
            action="store_true",
            dest="only_js",
            help="Emit copyable DevTools console JS checkbox snippet.",
        )
        p_req.add_argument(
            "--bookmarklet",
            action="store_true",
            dest="only_bookmarklet",
            help="Emit one-click javascript:void(...) checkbox bookmarklet.",
        )
        p_req.add_argument(
            "--chrome-dir",
            default=None,
            metavar="PATH",
            help="Override Chrome User Data directory.",
        )
        p_req.add_argument(
            "--config",
            default=None,
            metavar="PATH",
            help="Override accounts.json configuration path.",
        )
        p_req.add_argument("--json", action="store_true", dest="as_json")

    @classmethod
    def configureParser(cls, sub: Any) -> argparse.ArgumentParser:
        """Register takeout subcommand family on legacy or standalone parsers."""
        p_tko = sub.add_parser(
            "takeout",
            help="Resolve Chrome /u/N Google accounts and request Takeout exports.",
        )
        cls._addActionSubparsers(p_tko)
        return p_tko

    @classmethod
    def buildCleanParser(
        cls, base_parser: argparse.ArgumentParser
    ) -> argparse.ArgumentParser:
        """Attach get -> accounts|request subparsers onto a QsCli base parser."""
        sub = base_parser.add_subparsers(dest="subcommand", metavar="COMMAND")
        p_get = sub.add_parser(
            "get",
            help="Resolve Chrome /u/N Takeout accounts or request exports.",
        )
        cls._addActionSubparsers(p_get)
        return base_parser

    @classmethod
    def _buildResolver(
        cls, paths: Any, args: argparse.Namespace
    ) -> takeout.ChromeAccountResolver:
        """Construct ChromeAccountResolver honoring CLI path overrides."""
        return takeout.ChromeAccountResolver(
            paths=paths,
            chrome_dir=getattr(args, "chrome_dir", None),
            config_path=getattr(args, "config", None),
        )

    @classmethod
    def runAccounts(
        cls,
        paths: Any,
        args: argparse.Namespace,
        resolver: Optional[Any] = None,
    ) -> int:
        """Execute mqs takeout accounts and emit TextTable or JSON."""
        eff_res = (
            resolver if resolver is not None else cls._buildResolver(paths, args)
        )
        include_all = bool(getattr(args, "include_all", False))
        rows = eff_res.listAccounts(include_all=include_all)
        if bool(getattr(args, "as_json", False)):
            payload = {
                "chrome_dir": str(eff_res.chromeDir()),
                "config_path": str(eff_res.configPath()),
                "include_all": include_all,
                "count": len(rows),
                "accounts": rows,
            }
            print(json.dumps(payload, indent=2, ensure_ascii=False))
            return 0
        print(eff_res.formatTable(rows))
        return 0

    @staticmethod
    def _renderRequestText(
        res: Mapping[str, Any], only_js: bool, only_bookmarklet: bool
    ) -> str:
        """Format Takeout request output honoring --js and --bookmarklet flags."""
        if only_js and not only_bookmarklet:
            return takeout.TakeoutRequestPlanner.formatReport(
                res, include_js=True, include_bookmarklet=False
            )
        if only_bookmarklet and not only_js:
            return takeout.TakeoutRequestPlanner.formatReport(
                res, include_js=False, include_bookmarklet=True
            )
        return takeout.TakeoutRequestPlanner.formatReport(
            res, include_js=True, include_bookmarklet=True
        )

    @classmethod
    def runRequest(
        cls,
        paths: Any,
        args: argparse.Namespace,
        planner: Optional[Any] = None,
    ) -> int:
        """Execute mqs takeout request and optionally open Chrome or CDP."""
        eff_planner = (
            planner
            if planner is not None
            else takeout.TakeoutRequestPlanner(
                resolver=cls._buildResolver(paths, args),
                paths=paths,
            )
        )
        res = eff_planner.executeRequest(
            account=str(args.account),
            services=list(args.services or ()),
            fmt=str(getattr(args, "archive_format", "tgz") or "tgz"),
            max_size_gb=int(getattr(args, "max_size_gb", 50)),
            open_browser=bool(getattr(args, "open_browser", False)),
            cdp_port=getattr(args, "cdp_port", None),
        )
        if bool(getattr(args, "as_json", False)):
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        print(
            cls._renderRequestText(
                res,
                only_js=bool(getattr(args, "only_js", False)),
                only_bookmarklet=bool(getattr(args, "only_bookmarklet", False)),
            )
        )
        return 0

    @classmethod
    def runCli(
        cls,
        paths: Any,
        args: argparse.Namespace,
        resolver: Optional[Any] = None,
        planner: Optional[Any] = None,
    ) -> int:
        """Dispatch parsed takeout accounts or request action."""
        raw_act = str(getattr(args, "takeout_action", "") or "").strip().lower()
        action = _ACTION_ALIASES.get(raw_act, "")
        if not action:
            print(cls.renderHelp(), end="")
            return 0
        if action == "accounts":
            return cls.runAccounts(paths, args, resolver=resolver)
        return cls.runRequest(paths, args, planner=planner)
