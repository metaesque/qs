"""Top-level 7-command noun/verb QS CLI router with hidden legacy dispatch."""

import argparse
import contextlib
import re
import sys
from typing import Any, Dict, List, Optional, Sequence, TextIO, Tuple

from .ChatCmd import ChatCmd
from .HelpFormatter import HelpFormatter
from .MaintCmd import MaintCmd
from .MemoryQuotaCmd import MemoryQuotaCmd
from .ShellRepl import ShellRepl
from .StreamCmd import StreamCmd
from .StreamRegistry import StreamRegistry
from .TakeoutCmd import TakeoutCmd
from mxy import qs  # PathMigrator, Paths, ShimCleaner
from mxy.qs import daily, memory, privacy, proto, takeout  # ArchiveImporter, DailyTimelineCli, MemoryHarvester, MemoryStore, PrivacyAuditor, ProgressReporter, ProtoCli, TwinCompiler
from mxy.qs.takeout import tier1  # TakeoutReconstructor, Tier1Migrator
from mxy.qs.takeout.gemini import catalog, corpus, digest, quota, store  # ChatInspector, ChatSyncAuditor, DigestBundler, GeminiStream, HeaderCache, StrategyChatExporter, QuotaReporter, SprintAuditWaveExporter, SprintQuotaCalibrator, TitleAuditor, TurnExtractor, WavePreflight


class QsCli:
    """Routes clean 7-command noun/verb CLI calls plus hidden legacy aliases."""

    VERSION = "qs 0.9.0"
    CLEAN_COMMANDS: Tuple[str, ...] = (
        "get",
        "stream",
        "daily",
        "chat",
        "memory",
        "quota",
        "maint",
    )
    MEMORY_ACTIONS = frozenset(
        {"query", "add", "compile", "harvest", "harvest-memories", "story-weaver"}
    )
    QUOTA_ACTIONS = frozenset({"status", "report", "calibrate"})
    _ROOT_VALUE_OPTS = frozenset({"--projects-root", "--archive-root"})

    @classmethod
    def _baseParser(cls, *, description: str) -> argparse.ArgumentParser:
        """Create root parser carrying global workspace and CAS root flags."""
        parser = argparse.ArgumentParser(prog="qs", description=description)
        parser.add_argument("--version", action="version", version=cls.VERSION)
        parser.add_argument("--projects-root", default=None, metavar="PATH")
        parser.add_argument("--archive-root", default=None, metavar="PATH")
        return parser

    @classmethod
    def buildParser(cls) -> argparse.ArgumentParser:
        """Build clean 7-command parser (get, stream, daily, chat, memory, quota, maint)."""
        parser = cls._baseParser(
            description="MetaClaw Quantified Self (qs) unified stream, Takeout, chat, and timeline CLI."
        )
        sub = parser.add_subparsers(dest="subcommand", metavar="COMMAND")
        MaintCmd.configGet(sub)
        StreamCmd.configureParser(sub)
        daily.DailyTimelineCli.configureParser(sub)
        ChatCmd.configureParser(sub)
        MemoryQuotaCmd.configMemory(sub)
        MemoryQuotaCmd.configQuota(sub)
        MaintCmd.configMaint(sub)
        return parser

    @staticmethod
    def _addLegacyStreamParsers(sub: Any) -> None:
        """Register deprecated archive, parse, and ingest Takeout subparsers."""
        p_arch = sub.add_parser("archive", help="Deduplicate Takeout attachments into CAS symlinks.")
        p_arch.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_arch.add_argument("-s", "--snapshot", action="append", dest="snapshots", default=None, metavar="ID")
        p_arch.add_argument("--compact", "--compact-html", dest="compact_html", action="store_true")
        p_arch.add_argument(
            "--remove-original-activity",
            "--remove-original-html",
            dest="remove_original_html",
            action=argparse.BooleanOptionalAction,
            default=None,
        )
        p_arch.add_argument("-q", "--quiet", action="store_true")
        p_arch.add_argument("--dry-run", action="store_true")

        p_parse = sub.add_parser("parse", help="Parse MyActivity into Tier-2 chats/ and days/.")
        p_parse.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_parse.add_argument("-s", "--snapshot", action="append", dest="snapshots", default=None, metavar="ID")
        p_parse.add_argument("--from-scratch", action="store_true")
        p_parse.add_argument("--skip-ingested", action="store_true")
        p_parse.add_argument("-q", "--quiet", action="store_true")
        p_parse.add_argument("--dry-run", action="store_true")

        p_ing = sub.add_parser("ingest", help="Single-pass Tier-1 CAS archival + Tier-2 merge.")
        p_ing.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_ing.add_argument("-s", "--snapshot", action="append", dest="snapshots", default=None, metavar="ID")
        p_ing.add_argument("--no-archive", action="store_true")
        p_ing.add_argument("--compact", "--compact-html", dest="compact_html", action="store_true")
        p_ing.add_argument(
            "--remove-original-activity",
            "--remove-original-html",
            dest="remove_original_html",
            action=argparse.BooleanOptionalAction,
            default=None,
        )
        p_ing.add_argument("--from-scratch", action="store_true")
        p_ing.add_argument("--skip-ingested", action="store_true")
        p_ing.add_argument("-q", "--quiet", action="store_true")
        p_ing.add_argument("--dry-run", action="store_true")

    @staticmethod
    def _addLegacyChatParsers(sub: Any) -> None:
        """Register deprecated flat chat subcommands sharing ChatCmd flags."""
        p_tr = sub.add_parser("transcript", help="Export lossless transcript.md files.")
        ChatCmd._addTranscriptArgs(p_tr)
        p_deb = sub.add_parser("debloat", help="Deprecated alias for transcript.")
        ChatCmd._addTranscriptArgs(p_deb)

        p_idx = sub.add_parser("index-chats", help="Compile WORKSPACE_CHATS.md and shards.")
        p_idx.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_idx.add_argument("-o", "--output", default=None, metavar="PATH")
        p_idx.add_argument("--json", action="store_true", dest="as_json")

        p_stats = sub.add_parser("stats", help="Print Tier-2 chat and turn summary.")
        p_stats.add_argument("-a", "--account", default=None, metavar="ACCOUNT")
        p_stats.add_argument("--top", type=int, default=10, metavar="N")
        p_stats.add_argument("--json", action="store_true", dest="as_json")

        ChatCmd._addListArgs(sub.add_parser("list", aliases=["ls"]))
        ChatCmd._addSearchArgs(sub.add_parser("search"))
        ChatCmd._addBundleArgs(
            sub.add_parser("bundle"),
            digest.DigestBundler.MODE_COMPRESSED,
            default_include_thoughts=True,
        )
        p_dig = sub.add_parser("digest")
        p_dig.add_argument("positional_chat_id", nargs="?", default=None, metavar="CHAT_ID")
        ChatCmd._addBundleArgs(
            p_dig, digest.DigestBundler.MODE_PROSE, default_include_thoughts=False
        )

    @classmethod
    def buildLegacyParser(
        cls, registry: Optional[StreamRegistry] = None
    ) -> argparse.ArgumentParser:
        """Build hidden compatibility parser for deprecated flat subcommands."""
        parser = cls._baseParser(
            description="MetaClaw Quantified Self (qs) backward-compatible CLI."
        )
        sub = parser.add_subparsers(dest="subcommand")
        cls._addLegacyStreamParsers(sub)
        cls._addLegacyChatParsers(sub)
        MaintCmd._addSprintPackParser(sub)
        corpus.WavePreflight.configureParser(sub)
        for target_cls in (
            TakeoutCmd,
            qs.ShimCleaner,
            proto.ProtoCli,
            store.ChatSyncAuditor,
            takeout.ArchiveImporter,
            tier1.Tier1Migrator,
            tier1.TakeoutReconstructor,
            memory.MemoryStore,
            memory.MemoryHarvester,
            memory.TwinCompiler,
            quota.QuotaReporter,
            quota.SprintQuotaCalibrator,
            catalog.TitleAuditor,
            quota.ChatInspector,
            quota.TurnExtractor,
            digest.SprintAuditWaveExporter,
            corpus.StrategyChatExporter,
            privacy.PrivacyAuditor,
        ):
            target_cls.configureParser(sub)

        p_mig = sub.add_parser("migrate-paths")
        p_mig.add_argument("--dry-run", action="store_true")
        p_mig.add_argument("--json", action="store_true", dest="as_json")

        reg = registry if registry is not None else StreamRegistry()
        for _slug, cli_cls in sorted(reg.allCliMap().items()):
            try:
                cli_cls.configureParser(sub)
            except argparse.ArgumentError:
                pass
        return parser

    @classmethod
    def _findCommandIndex(cls, argv: Sequence[str]) -> Optional[int]:
        """Locate the first subcommand token after leading global options."""
        idx = 0
        n = len(argv)
        while idx < n:
            tok = str(argv[idx])
            if tok in cls._ROOT_VALUE_OPTS:
                idx += 2
                continue
            if any(tok.startswith(f"{opt}=") for opt in cls._ROOT_VALUE_OPTS):
                idx += 1
                continue
            if tok.startswith("-"):
                return None
            return idx
        return None

    @classmethod
    def _splitGlobalOpts(
        cls, argv: Sequence[str]
    ) -> Tuple[List[str], List[str]]:
        """Split leading global --projects-root and --archive-root options."""
        tokens = [str(t) for t in argv]
        idx = 0
        n = len(tokens)
        while idx < n:
            tok = tokens[idx]
            if tok in cls._ROOT_VALUE_OPTS and (idx + 1) < n:
                idx += 2
                continue
            if any(tok.startswith(f"{opt}=") for opt in cls._ROOT_VALUE_OPTS):
                idx += 1
                continue
            break
        return tokens[:idx], tokens[idx:]

    @classmethod
    def normalizeArgv(cls, argv: Sequence[str]) -> Tuple[str, List[str]]:
        """Classify argv into ('clean', rewritten) or ('legacy', original)."""
        tokens = HelpFormatter.expandArgv([str(t) for t in argv])
        cmd_idx = cls._findCommandIndex(tokens)
        if cmd_idx is None:
            return "clean", tokens
        cmd = tokens[cmd_idx]
        nxt = tokens[cmd_idx + 1] if (cmd_idx + 1) < len(tokens) else ""
        nxt_low = nxt.lower()

        if cmd == "takeout":
            if nxt_low in ("get", "tk"):
                return (
                    "clean",
                    [*tokens[:cmd_idx], "get", "takeout", *tokens[cmd_idx + 2 :]],
                )
            if nxt_low in ("accounts", "ac"):
                return (
                    "clean",
                    [*tokens[:cmd_idx], "get", "accounts", *tokens[cmd_idx + 2 :]],
                )
            if nxt_low in ("request", "rq"):
                return (
                    "clean",
                    [*tokens[:cmd_idx], "get", "request", *tokens[cmd_idx + 2 :]],
                )
        if cmd == "memory":
            if nxt in ("-h", "--help") or nxt in cls.MEMORY_ACTIONS:
                return "clean", tokens
            if not nxt:
                return "clean", [*tokens[:cmd_idx], "memory", "compile"]
            return "legacy", tokens
        if cmd == "quota":
            if nxt in ("-h", "--help") or nxt in cls.QUOTA_ACTIONS:
                return "clean", tokens
            rewritten = [*tokens[:cmd_idx], "quota", "status", *tokens[cmd_idx + 1 :]]
            return "clean", rewritten
        if cmd in cls.CLEAN_COMMANDS:
            return "clean", tokens
        return "legacy", tokens

    @staticmethod
    def _collectStoreOutputs(
        paths: Any, istore: Any, include_gateway: bool, dry_run: bool
    ) -> List[str]:
        """Collect workspace-relative output receipts for legacy parse/ingest."""
        rels: List[str] = []
        if include_gateway:
            rels.append(paths.lexicalRel(paths.archiveGateway()))
        rels.append(paths.lexicalRel(istore.indexPath()))
        if dry_run:
            return rels
        if istore.eventsPath().is_file():
            rels.append(paths.lexicalRel(istore.eventsPath()))
        if istore.chatsDir().is_dir():
            rels.extend(paths.lexicalRel(p) for p in sorted(istore.chatsDir().glob("*/*.json")))
        if istore.daysDir().is_dir():
            rels.extend(paths.lexicalRel(p) for p in sorted(istore.daysDir().glob("*/*.jsonl")))
        return rels

    @classmethod
    def _runLegacyStream(cls, paths: Any, args: argparse.Namespace) -> int:
        """Execute deprecated archive, parse, or ingest Gemini stream commands."""
        account = ChatCmd._resolveAccount(paths, getattr(args, "account", None))
        g_stream = store.GeminiStream(paths=paths, account=account)
        show_prog = not bool(getattr(args, "as_json", False)) and not bool(getattr(args, "quiet", False))
        prog = takeout.ProgressReporter.forStderr(stage=str(args.subcommand), enabled=show_prog)

        if args.subcommand == "archive":
            res = g_stream.getRaw(
                account=account,
                snapshot_ids=args.snapshots,
                archive_files=True,
                compact_html=args.compact_html,
                remove_original_html=args.remove_original_html,
                dry_run=args.dry_run,
                progress=prog,
            )
            tag = "[DRY-RUN]" if args.dry_run else "[ARCHIVE]"
            print(
                f"{tag} Processed {len(res['snapshots_processed'])} snapshot(s) for {account}: "
                f"blobs_created={res['blobs_created']}, deduplicated={res['blobs_deduplicated']}."
            )
            return 0

        do_archive = False if args.subcommand == "parse" else (not args.no_archive)
        res = g_stream.ingest(
            account=account,
            snapshot_ids=args.snapshots,
            archive_files=do_archive,
            compact_html=getattr(args, "compact_html", False),
            remove_original_html=getattr(args, "remove_original_html", False),
            from_scratch=args.from_scratch,
            skip_ingested=args.skip_ingested,
            dry_run=args.dry_run,
            progress=prog,
        )
        tag = "[DRY-RUN]" if args.dry_run else f"[{str(args.subcommand).upper()}]"
        print(
            f"{tag} Account={account} | Snapshots={len(res['snapshots_processed'])} "
            f"(skipped={len(res['snapshots_skipped'])}) | Chats +{res['chats_created']} "
            f"(updated={res['chats_updated']}) | Turns +{res['turns_added']} | "
            f"Events +{res['events_added']} | CAS new={res['blobs_created']} dedup={res['blobs_deduplicated']}"
        )
        istore = g_stream.intermediaryStore(account)
        if not args.dry_run:
            catalog.HeaderCache.loadHeaders(paths, [account])
        store_rels = cls._collectStoreOutputs(paths, istore, do_archive, args.dry_run)
        for ln in ChatCmd._formatOutputs(
            store_rels, f"{paths.lexicalRel(istore.chatsDir())}/<shard>/<chat_id>.json"
        ):
            print(ln)
        return 0

    @classmethod
    def runClean(
        cls,
        paths: Any,
        args: argparse.Namespace,
        registry: Optional[StreamRegistry] = None,
    ) -> int:
        """Dispatch one of the 7 clean noun/verb commands."""
        cmd = str(getattr(args, "subcommand", "") or "").strip().lower()
        if cmd == "get":
            if getattr(args, "takeout_action", None):
                return TakeoutCmd.runCli(paths, args)
            return MaintCmd.runGet(paths, args)
        if cmd == "stream":
            if not getattr(args, "stream_action", None):
                sys.stdout.write(HelpFormatter.renderCatHelp("stream"))
                return 0
            return StreamCmd.runCli(paths, args, registry=registry)
        if cmd == "daily":
            return daily.DailyTimelineCli.runCli(paths, args)
        if cmd == "chat":
            return ChatCmd.runCli(paths, args)
        if cmd == "memory":
            return MemoryQuotaCmd.runMemory(paths, args)
        if cmd == "quota":
            return MemoryQuotaCmd.runQuota(paths, args)
        if cmd == "maint":
            if not getattr(args, "maint_action", None):
                sys.stdout.write(HelpFormatter.renderCatHelp("maint"))
                return 0
            return MaintCmd.runMaint(paths, args)
        raise ValueError(f"Unknown command: {cmd!r}")

    @classmethod
    def runLegacy(
        cls,
        paths: Any,
        args: argparse.Namespace,
        registry: Optional[StreamRegistry] = None,
    ) -> int:
        """Dispatch deprecated flat commands for backward compatibility."""
        cmd = str(getattr(args, "subcommand", "") or "").strip().lower()
        reg = registry if registry is not None else StreamRegistry(paths=paths)
        runners: Dict[str, Any] = {
            "takeout": TakeoutCmd.runCli,
            "clean-shims": qs.ShimCleaner.runCli,
            "pb": proto.ProtoCli.runCli,
            "sync-audit": store.ChatSyncAuditor.runCli,
            "import-downloads": takeout.ArchiveImporter.runCli,
            "migrate-tier1": tier1.Tier1Migrator.runCli,
            "migrate-paths": MaintCmd.runMigratePaths,
            "reconstruct-takeout": tier1.TakeoutReconstructor.runCli,
            "memory": memory.MemoryStore.runCli,
            "harvest-memories": memory.MemoryHarvester.runCli,
            "story-weaver": memory.TwinCompiler.runCli,
            "quota": quota.QuotaReporter.runCli,
            "calibrate-quota": quota.SprintQuotaCalibrator.runCli,
            "audit-titles": catalog.TitleAuditor.runCli,
            "inspect-chat": quota.ChatInspector.runCli,
            "turn": quota.TurnExtractor.runCli,
            "sprint-pack": MaintCmd.runSprintPack,
            "sprint-audit": digest.SprintAuditWaveExporter.runCli,
            "export-hcip-chats": corpus.StrategyChatExporter.runCli,
            "audit-privacy": privacy.PrivacyAuditor.runCli,
            "list": ChatCmd.runList,
            "ls": ChatCmd.runList,
            "stats": ChatCmd.runStats,
            "search": ChatCmd.runSearch,
            "index-chats": ChatCmd.runIndex,
            **{slug: cli_cls.runCli for slug, cli_cls in reg.allCliMap().items()},
        }
        if cmd == "transcript":
            return ChatCmd.runTranscript(paths, args, tag="[TRANSCRIPT]")
        if cmd == "debloat":
            return ChatCmd.runTranscript(paths, args, tag="[DEBLOAT]")
        if cmd == "bundle":
            return ChatCmd.runBundle(paths, args, is_digest=False)
        if cmd == "digest":
            return ChatCmd.runBundle(paths, args, is_digest=True)
        if cmd == "export-queue":
            show_prog = not bool(getattr(args, "as_json", False))
            return int(corpus.WavePreflight.runCli(paths, args, show_progress=show_prog))
        if cmd in runners:
            return int(runners[cmd](paths, args))
        if cmd in ("archive", "parse", "ingest"):
            return cls._runLegacyStream(paths, args)
        raise ValueError(f"Unknown legacy command: {cmd!r}")

    @classmethod
    def _buildModeParser(
        cls, mode: str, eff_argv: Sequence[str], reg: StreamRegistry
    ) -> argparse.ArgumentParser:
        """Select clean, takeout-clean, or legacy parser for normalized argv."""
        if mode == "clean" and TakeoutCmd.matchesCleanArgv(eff_argv):
            return TakeoutCmd.buildCleanParser(
                cls._baseParser(
                    description="Google Takeout Chrome /u/N resolver and export requester."
                )
            )
        if mode == "clean":
            return cls.buildParser()
        return cls.buildLegacyParser(registry=reg)

    @classmethod
    def _dispatchParsed(
        cls,
        raw_argv: Sequence[str],
        *,
        exec_path: Optional[str] = None,
        in_stream: Optional[TextIO] = None,
        out_stream: Optional[TextIO] = None,
        err_stream: Optional[TextIO] = None,
    ) -> int:
        """Handle dnd help, shell REPL, or clean/legacy command execution."""
        out = out_stream if out_stream is not None else sys.stdout
        err = err_stream if err_stream is not None else sys.stderr
        if TakeoutCmd.isHelpOnly(raw_argv):
            out.write(TakeoutCmd.renderHelp())
            return 0
        help_hit = HelpFormatter.inspectHelp(raw_argv)
        if help_hit is not None:
            kind, cat = help_hit
            if kind == "category":
                out.write(HelpFormatter.renderCatHelp(cat))
            else:
                out.write(HelpFormatter.renderHelpsh(exec_path=exec_path))
            return 0

        lead_opts, rest = cls._splitGlobalOpts(raw_argv)
        if rest and rest[0].lower() in ("shell", "sh"):
            repl = ShellRepl(
                executor=lambda toks: cls.main(
                    [*lead_opts, *toks],
                    exec_path=exec_path,
                    in_stream=in_stream,
                    out_stream=out_stream,
                    err_stream=err_stream,
                ),
                in_stream=in_stream,
                out_stream=out,
                err_stream=err,
            )
            return int(repl.run(rest[1:]))

        mode, eff_argv = cls.normalizeArgv(raw_argv)
        reg = StreamRegistry()
        parser = cls._buildModeParser(mode, eff_argv, reg)
        args = parser.parse_args(eff_argv)
        if not args.subcommand:
            out.write(HelpFormatter.renderHelpsh(exec_path=exec_path))
            return 0

        paths = qs.Paths(projectsRoot=args.projects_root, archiveRoot=args.archive_root)
        reg.paths = paths
        is_mig_paths = (
            args.subcommand == "migrate-paths"
            or (args.subcommand == "maint" and getattr(args, "maint_action", "") == "migrate-paths")
        )
        if not is_mig_paths:
            qs.PathMigrator.autoMigrate(paths)

        try:
            if mode == "clean":
                return int(cls.runClean(paths, args, registry=reg))
            return int(cls.runLegacy(paths, args, registry=reg))
        except (ValueError, re.error) as exc:
            print(f"Error: {exc}", file=err)
            return 1

    @classmethod
    def main(
        cls,
        argv: Optional[Sequence[str]] = None,
        *,
        exec_path: Optional[str] = None,
        in_stream: Optional[TextIO] = None,
        out_stream: Optional[TextIO] = None,
        err_stream: Optional[TextIO] = None,
    ) -> int:
        """Parse argv via dnd help, shell REPL, or clean/legacy router."""
        raw_argv = list(sys.argv[1:] if argv is None else argv)
        with contextlib.ExitStack() as stack:
            if out_stream is not None:
                stack.enter_context(contextlib.redirect_stdout(out_stream))
            if err_stream is not None:
                stack.enter_context(contextlib.redirect_stderr(err_stream))
            return cls._dispatchParsed(
                raw_argv,
                exec_path=exec_path,
                in_stream=in_stream,
                out_stream=out_stream,
                err_stream=err_stream,
            )
