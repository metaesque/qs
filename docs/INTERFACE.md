# qs Project Interface Index

Auto-generated interface index. Attach alongside CLI scripts or WORKSPACE_INTERFACE.md
so AI collaborators can pinpoint exact class files before requesting source.

## 1. CLI Entrypoints (bin/)

- See qs/docs/CLI.md and WORKSPACE_CLI.md for CLI flags, subcommands, and Make targets.
- Entrypoints (9): qs.py, qs_chrome.py, qs_diary.py, qs_food.py, qs_hostmon.py, qs_journal.py, qs_takeout.py, qs_vlc.py, qs_web.py

## 2. Python Library Classes (lib/python/mxy/)

### qs/lib/python/mxy/qs/PathMigrator.py (175 lines, 6,767 bytes | Test: OK (qs/tests/python/mxy/qs/TestPathMigrator.py))

- Summary: Non-destructive on-disk directory migrator for QS Tier-1 and Tier-2 paths.
- Class PathMigrator - Safely migrates legacy intermediary/ and gemini_apps/ dirs without data loss.
  - migrate(cls, paths: Any, dry_run: bool = False) -> Dict[str, Any] - Migrate qs/data/intermediary -> stream and gemini_apps -> gemini safely.
  - plan(cls, paths: Any) -> Dict[str, Any] - Preview pending Tier-1 and Tier-2 directory migrations without mutating disk.
  - autoMigrate(cls, paths: Any) -> Dict[str, Any] - Run migrate automatically once active Paths constants target new names.
  - formatReport(cls, result: Mapping[str, Any]) -> str - Render <=80-column plain-text migration summary with Output receipts.

### qs/lib/python/mxy/qs/Paths.py (435 lines, 17,409 bytes | Test: OK (qs/tests/python/mxy/qs/TestPaths.py))

- Summary: Zero-CWD workspace, snapshot, CAS, and Tier-2 path resolver for mxy.qs.
- WMC Imports: mxy.core (workspace)
- Class Paths(_BasePaths) - Resolves qs directories, Takeout snapshots, CAS gateway, and Tier-2 paths.
  - __init__(self, projects_root: Optional[str | Path] = None, explicit_data_dir: Optional[str | Path] = None, archive_root: Optional[str | Path] = None, environ: Optional[Mapping[str, str]] = None, *, projectsRoot: Optional[str | Path] = None, dataDir: Optional[str | Path] = None, archiveRoot: Optional[str | Path] = None) -> None - Anchor qs workspace and external CAS paths without Path.cwd().
  - lexicalRel(self, target: str | Path) -> str - Format target relative to projects_root keeping leaf symlinks.
  - dataDir(self) -> Path - Return active qs/data root directory.
  - docsDir(self) -> Path - Return qs/docs governance directory.
  - binDir(self) -> Path - Return qs/bin executable CLI directory.
  - casRoot(self) -> Path - Resolve physical CAS directory with local fallback when unmounted.
  - accountDir(self, account: str) -> Path - Return qs/data/account/{account} directory.
  - accounts(self) -> List[str] - Return sorted account directory names under qs/data/account/.
  - snapshotDir(self, account: str, snap: str) -> Path - Return qs/data/account/{account}/{snap} directory.
  - snapshots(self, account: str) -> List[str] - Return sorted snapshot IDs under account containing Takeout.
  - takeoutDir(self, account: str, snap: str) -> Path - Return {snapshot_dir}/Takeout root directory.
  - geminiDir(self, account: str, snap: str) -> Path - Return {snapshot_dir}/Takeout/My Activity/Gemini Apps directory.
  - streamCasDir(self, stream: Optional[str] = None) -> Path - Return Tier-1 record-CAS dir (qs/data/stream_cas[/{stream}]).
  - interStreamDir(self, stream: str, account: Optional[str] = None) -> Path - Return Tier-2 stream dir (legacy alias delegating to _streamDir).
  - chatMirrorsDir(self, account: Optional[str] = None) -> Path - Return UTF-8 Markdown chat mirror dir under canonical Gemini stream.
  - chatAnalysisDir(self, chat: str) -> Path - Return qs/data/analysis/{chat} directory for normalized chat ID.

### qs/lib/python/mxy/qs/ProviderSpec.py (224 lines, 8,901 bytes | Test: OK (qs/tests/python/mxy/qs/TestProviderSpec.py))

- Summary: Canonical multi-LLM provider validation, model slugs, filter, and URL helpers.
- Class ProviderSpec - Validates 1-token lowercase LLM provider slugs, model slugs, and URLs.
  - normalize(cls, raw_provider: Optional[str]) -> str - Normalize an optional provider string to a lowercase token.
  - normFilter(cls, raw_filter: Optional[str]) -> str - Normalize an optional CLI filter to 'all' or a valid provider.
  - normModelSlug(cls, raw_model: Optional[str]) -> str - Normalize a raw model label or ID into a canonical model_slug.
  - isLocalFarmModel(cls, raw_model: Optional[str]) -> bool - Return True when raw_model maps to an open-weight local farm model.
  - inferModelFromText(cls, raw_text: Optional[str]) -> str - Extract and normalize a canonical model_slug from header or footer text.
  - inferFromUrl(cls, raw_url: Optional[str]) -> Optional[str] - Infer a canonical provider slug from a conversation URL.
  - defaultChatUrl(cls, chat_id: str, provider: Optional[str] = None) -> str - Build the canonical default web URL for chat_id and provider.
  - shortCode(cls, provider: Optional[str]) -> str - Return a 3-letter uppercase label for compact <=80-column reports.

### qs/lib/python/mxy/qs/ShimCleaner.py (219 lines, 9,003 bytes | Test: OK (qs/tests/python/mxy/qs/TestShimCleaner.py))

- Summary: Idempotent cleaner for unreferenced internal qs shims and *.bak files.
- Class ShimCleaner - Purges unreferenced internal qs shims, shim tests, and *.bak files.
  - isShimFile(cls, py_path: Path) -> bool - Return True when py_path is a tiny legacy compatibility shim.
  - scanExternalImports(cls, projects_root: Path) -> Set[str] - Scan sibling projects read-only for external mxy.qs imports.
  - findTargets(cls, paths: Optional[Any] = None, extra_allow: Optional[Sequence[str]] = None) -> Dict[str, Any] - Classify shims into protected vs purgeable alongside tests and .bak.
  - clean(cls, paths: Optional[Any] = None, apply: bool = False, extra_allow: Optional[Sequence[str]] = None) -> Dict[str, Any] - Dry-run or apply idempotent removal of unreferenced shims and .bak.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register zero-CWD clean-shims subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute clean-shims CLI subcommand and print <=80-col summary.

### qs/lib/python/mxy/qs/Stream.py (207 lines, 8,314 bytes | Test: OK (qs/tests/python/mxy/qs/TestStream.py))

- Summary: Abstract three-tier Quantified Self (QS) data stream lifecycle contract.
- WMC Imports: mxy.qs (proto)
- Class Stream(abc.ABC) - Base interface standardizing Tier-1, Tier-2, and Tier-3 stream stages.
  - __init__(self, paths: Optional[Any] = None, account: str = '', default_privacy_tier: str = 'private', *, defaultTier: Optional[str] = None, scope: str = '') -> None - Bind Paths, optional default account/scope, and privacy tier.
  - validateTier(cls, tier: str) -> str - Normalize and validate a privacy tier label against PRIVACY_TIERS.
  - streamName(self) -> str - Return canonical lowercase stream slug.
  - resolveAccount(self, account: Optional[str] = None) -> str - Resolve explicit account argument or bound default account.
  - resolveScope(self, scope: Optional[str] = None) -> str - Resolve explicit scope or bound default account/host scope.
  - streamDir(self, scope: Optional[str] = None) -> Path - Return Tier-2 stream dir for this stream and optional scope.
  - rawHostDir(self, host: Optional[str] = None) -> Path - Return Tier-0 host raw dir (qs/data/raw/host[/{host}]).
  - interDir(self, account: Optional[str] = None) -> Path - Return Tier-2 stream dir (legacy alias delegating to streamDir).
  - dayLedger(self, account: Optional[str] = None, *, scope: Optional[str] = None) -> Any - Return a Tier-2 DayLedgerAdapter bound to this stream's days/ dir.
  - streamCasDir(self) -> Path - Return Tier-1 record-CAS directory for this stream.
  - getRaw(self, **kwargs: Any) -> Dict[str, Any] - Acquire or deduplicate Tier-1 close-to-original source artifacts.
  - splitRaw(self, **kwargs: Any) -> Dict[str, Any] - Parse Tier-1 inputs into Tier-2 entity and per-day files.
  - cleanRaw(self, **kwargs: Any) -> Dict[str, Any] - Transform Tier-2 intermediary records into Tier-3 DB payloads.
  - runPipeline(self, includeClean: bool = False, **kwargs: Any) -> Dict[str, Any] - Execute getRaw -> splitRaw (and optional cleanRaw).

### qs/lib/python/mxy/qs/WorkspacePaths.py (7 lines, 147 bytes | Test: OK (qs/tests/python/mxy/qs/TestWorkspacePaths.py))

- Summary: Backward-compatible WorkspacePaths alias shim for mxy.qs.Paths.

### qs/lib/python/mxy/qs/cli/ChatCmd.py (599 lines, 26,978 bytes | Test: OK (qs/tests/python/mxy/qs/cli/TestChatCmd.py))

- Summary: Clean qs chat CLI subcommand family.
- WMC Imports: mxy.qs.takeout.gemini (catalog, corpus, digest, quota, store)
- Class _ExplicitLimitAction(argparse.Action) - Record explicit -n/--limit CLI overrides while keeping default=25.
- Class _AliasSubparsers - Proxy argparse subparsers renaming a registered subcommand cleanly.
  - __init__(self, sub: Any, rename_map: Mapping[str, Tuple[str, Sequence[str]]]) -> None - Bind underlying subparsers action and rename mapping.
  - add_parser(self, name: str, **kwargs: Any) -> argparse.ArgumentParser - Rename target subcommand while preserving flags and aliases.
- Class ChatCmd - Implements the qs chat noun/verb command family and shared handlers.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register the qs chat subcommand family on the root CLI parser.
  - runList(cls, paths: Any, args: argparse.Namespace) -> int - Execute chat list/ls or 3-source provenance report.
  - runStats(cls, paths: Any, args: argparse.Namespace) -> int - Print warm cached Tier-2 chat statistics summary or JSON.
  - runSearch(cls, paths: Any, args: argparse.Namespace) -> int - Execute regex search across archived chat transcripts and mirrors.
  - runBundle(cls, paths: Any, args: argparse.Namespace, *, is_digest: bool = False) -> int - Execute chat bundle or single-chat prose digest generation.
  - runTranscript(cls, paths: Any, args: argparse.Namespace, *, tag: str = '[TRANSCRIPT]') -> int - Export lossless qs/data/analysis/{chat_id}/transcript.md files.
  - runIndex(cls, paths: Any, args: argparse.Namespace) -> int - Compile WORKSPACE_CHATS.md and monthly CHATS_TURNS_YYYY_MM.md shards.
  - runRename(cls, paths: Any, args: argparse.Namespace) -> int - Update a chat title in place across mirror, Tier-2, and HeaderCache.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Dispatch parsed qs chat <action> arguments to the matching handler.

### qs/lib/python/mxy/qs/cli/HelpFormatter.py (278 lines, 11,744 bytes | Test: OK (qs/tests/python/mxy/qs/cli/TestHelpFormatter.py))

- Summary: Canonical dnd-style pipe-alias help formatter and alias expander for mqs.
- Class HelpFormatter - Renders col-28 dnd-style mqs help and rewrites pipe aliases.
  - categories(cls) -> Tuple[str, ...] - Return ordered canonical mqs CLI category names.
  - resolveCat(cls, token: str) -> Optional[str] - Resolve a category name or short alias to its canonical name.
  - resolveVerb(cls, category: str, token: str) -> Optional[str] - Resolve a verb or short alias inside category to canonical verb.
  - defaultExecPath(cls) -> str - Resolve canonical qs/bin/mqs or qs/bin/qs.py path without CWD.
  - renderHelpsh(cls, max_cols: int = 80, exec_path: Optional[str] = None) -> str - Render canonical dnd-style pipe-alias help with col-28 alignment.
  - renderCatHelp(cls, category: str, max_cols: int = 80) -> str - Render <=80-col dnd-style pipe-alias help for one category.
  - inspectHelp(cls, argv: Sequence[str]) -> Optional[Tuple[str, str]] - Return ('top', '') or ('category', cat) when argv asks for help.
  - expandArgv(cls, argv: Sequence[str]) -> List[str] - Expand category and verb pipe-aliases into canonical CLI tokens.

### qs/lib/python/mxy/qs/cli/MaintCmd.py (363 lines, 15,726 bytes | Test: OK (qs/tests/python/mxy/qs/cli/TestMaintCmd.py))

- Summary: Clean qs maint and qs get noun/verb subcommand handlers.
- WMC Imports: mxy.qs (privacy, proto, takeout), mxy.qs.takeout (tier1), mxy.qs.takeout.gemini (corpus, digest, store)
- Class _VerbosityAction(argparse.Action) - Parse -V (as 1), -V 2, or --verbosity 2 without eating stream names.
- Class MaintCmd - Implements qs maint {10 tools} and qs get {guide,catalog,takeout}.
  - configMaint(cls, sub: Any) -> argparse.ArgumentParser - Register qs maint subcommands (pb, migrate, audit, pack, shims).
  - configGet(cls, sub: Any) -> argparse.ArgumentParser - Register qs get [<stream_or_takeout>...] acquisition and unpacker CLI.
  - runMigratePaths(cls, paths: Any, args: argparse.Namespace) -> int - Execute migrate-paths via qs.PathMigrator.
  - runSprintPack(cls, paths: Any, args: argparse.Namespace) -> int - Execute sprint-pack or standalone --era-pareto with Output receipts.
  - runMaint(cls, paths: Any, args: argparse.Namespace) -> int - Dispatch parsed qs maint <action> command.
  - runGet(cls, paths: Any, args: argparse.Namespace, *, which_fn: Optional[Callable[[str], Optional[str]]] = None, runner_fn: Optional[Callable[..., Any]] = None) -> int - Execute qs get (unpack takeout, print catalog, or show/run guide).

### qs/lib/python/mxy/qs/cli/MemoryQuotaCmd.py (161 lines, 7,257 bytes | Test: OK (qs/tests/python/mxy/qs/cli/TestMemoryQuotaCmd.py))

- Summary: Clean qs memory {query,add,compile,harvest,story-weaver} and qs quota {status,calibrate} CLI.
- WMC Imports: mxy.qs (memory), mxy.qs.takeout.gemini (quota)
- Class _AliasSubparsers - Proxy argparse subparsers renaming a single subcommand on add_parser.
  - __init__(self, sub: Any, rename_map: Mapping[str, Tuple[str, Sequence[str]]]) -> None - Bind subparsers action and rename mapping.
  - add_parser(self, name: str, **kwargs: Any) -> argparse.ArgumentParser - Rename target subcommand while preserving flags and aliases.
- Class MemoryQuotaCmd - Implements qs memory and qs quota noun/verb command families.
  - configMemory(cls, sub: Any) -> argparse.ArgumentParser - Register qs memory {query,add,compile,harvest,story-weaver}.
  - configQuota(cls, sub: Any) -> argparse.ArgumentParser - Register qs quota {status,calibrate} subcommands.
  - runMemory(cls, paths: Any, args: argparse.Namespace) -> int - Dispatch parsed qs memory <action> command.
  - runQuota(cls, paths: Any, args: argparse.Namespace) -> int - Dispatch parsed qs quota {status,calibrate} command.

### qs/lib/python/mxy/qs/cli/QsCli.py (526 lines, 23,054 bytes | Test: OK (qs/tests/python/mxy/qs/cli/TestQsCli.py))

- Summary: Top-level 7-command noun/verb QS CLI router with hidden legacy dispatch.
- WMC Imports: mxy.qs (daily, memory, privacy, proto, takeout), mxy.qs.takeout (tier1), mxy.qs.takeout.gemini (catalog, corpus, digest, quota, store)
- Class QsCli - Routes clean 7-command noun/verb CLI calls plus hidden legacy aliases.
  - buildParser(cls) -> argparse.ArgumentParser - Build clean 7-command parser (get, stream, daily, chat, memory, quota, maint).
  - buildLegacyParser(cls, registry: Optional[StreamRegistry] = None) -> argparse.ArgumentParser - Build hidden compatibility parser for deprecated flat subcommands.
  - normalizeArgv(cls, argv: Sequence[str]) -> Tuple[str, List[str]] - Classify argv into ('clean', rewritten) or ('legacy', original).
  - runClean(cls, paths: Any, args: argparse.Namespace, registry: Optional[StreamRegistry] = None) -> int - Dispatch one of the 7 clean noun/verb commands.
  - runLegacy(cls, paths: Any, args: argparse.Namespace, registry: Optional[StreamRegistry] = None) -> int - Dispatch deprecated flat commands for backward compatibility.
  - main(cls, argv: Optional[Sequence[str]] = None, *, exec_path: Optional[str] = None, in_stream: Optional[TextIO] = None, out_stream: Optional[TextIO] = None, err_stream: Optional[TextIO] = None) -> int - Parse argv via dnd help, shell REPL, or clean/legacy router.

### qs/lib/python/mxy/qs/cli/ShellRepl.py (94 lines, 3,458 bytes | Test: OK (qs/tests/python/mxy/qs/cli/TestShellRepl.py))

- Summary: Interactive REPL collaborator for the categorized mqs CLI.
- Class ShellRepl - Runs an interactive command loop delegating lines to an executor.
  - __init__(self, executor: ExecutorFn, prompt: str = 'mqs> ', in_stream: Optional[TextIO] = None, out_stream: Optional[TextIO] = None, err_stream: Optional[TextIO] = None) -> None - Initialize REPL with executor callable, prompt, and IO streams.
  - parseLine(cls, raw: str) -> Optional[List[str]] - Parse one raw REPL line into argv tokens, or None if blank.
  - executeLine(self, raw: str) -> Tuple[bool, int] - Execute one REPL line and return (keep_running, exit_code).
  - run(self, initial_args: Optional[Sequence[str]] = None) -> int - Run optional initial_args once or loop interactively until EOF.

### qs/lib/python/mxy/qs/cli/StreamCmd.py (684 lines, 26,960 bytes | Test: OK (qs/tests/python/mxy/qs/cli/TestStreamCmd.py))

- Summary: Unified qs stream {build,stats,search,list} CLI backed by StreamRegistry.
- WMC Imports: mxy.core (log), mxy.qs (proto, streams)
- Class StreamCmd - Implements qs stream {build,stats,search,list} across registered plugins.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register the qs stream subcommand family (build/stats/search/list).
  - buildStreams(cls, paths: Any, streams_arg: Optional[Sequence[str]] = None, *, host: str = '', account: Optional[str] = None, tz: str = DEFAULT_TZ, dry_run: bool = False, from_scratch: bool = False, registry: Optional[StreamRegistry] = None) -> Dict[str, Any] - Build Tier-2 ledgers for specified or all dynamically registered streams.
  - collectStats(cls, paths: Any, streams_arg: Optional[Sequence[str]] = None, *, host: str = '', account: Optional[str] = None, registry: Optional[StreamRegistry] = None) -> Dict[str, Any] - Aggregate Tier-2 scope, day, and event stats across streams.
  - searchStreams(cls, paths: Any, pattern: str, *, streams_arg: Optional[Sequence[str]] = None, scope: Optional[str] = None, since: Optional[str] = None, until: Optional[str] = None, case_sensitive: bool = False, limit: int = 50, registry: Optional[StreamRegistry] = None) -> Dict[str, Any] - Search Tier-2 daily ledgers by regex across specified or all streams.
  - listStreams(cls, paths: Any, *, scope_kind: Optional[str] = None, registry: Optional[StreamRegistry] = None) -> Dict[str, Any] - List dynamically discovered Stream plugins and on-disk scope counts.
  - formatBuild(cls, result: Mapping[str, Any], max_width: int = 80) -> str - Render <=80-column TextTable build summary and Output receipts.
  - formatStats(cls, result: Mapping[str, Any], max_width: int = 80) -> str - Render <=80-column TextTable summary of Tier-2 stream stats.
  - formatSearch(cls, result: Mapping[str, Any], max_width: int = 80) -> str - Render <=80-column TextTable of cross-stream regex search hits.
  - runCli(cls, paths: Any, args: argparse.Namespace, registry: Optional[StreamRegistry] = None) -> int - Execute qs stream {build,stats,search,list} and emit text or JSON.

### qs/lib/python/mxy/qs/cli/StreamRegistry.py (279 lines, 11,187 bytes | Test: OK (qs/tests/python/mxy/qs/cli/TestStreamRegistry.py))

- Summary: Dynamic pkgutil/importlib plugin discovery for concrete mxy.qs.Stream plugins.
- WMC Imports: mxy.core (log), mxy.qs (streams)
- Class StreamRegistry - Discovers concrete Stream subclasses and companion CLIs dynamically.
  - __init__(self, paths: Optional[Any] = None, scan_packages: Optional[Sequence[str]] = None) -> None - Bind qs.Paths and package roots scanned for Stream plugins.
  - discover(self, refresh: bool = False) -> Dict[str, Dict[str, Any]] - Discover all concrete Stream plugins and companion CLIs dynamically.
  - errors(self) -> List[Dict[str, str]] - Return fault-isolated import/discovery errors from the last scan.
  - listStreams(self, scope_kind: Optional[str] = None) -> List[Dict[str, Any]] - Return sorted plugin entries optionally filtered by host/account.
  - get(self, slug: str) -> Optional[Dict[str, Any]] - Return plugin entry for canonical stream slug or None.
  - require(self, slug: str) -> Dict[str, Any] - Return plugin entry for slug or raise ValueError listing plugins.
  - hostCliMap(self) -> Dict[str, Any] - Return {slug: cli_cls} map for discovered host-scoped stream CLIs.
  - allCliMap(self) -> Dict[str, Any] - Return {slug: cli_cls} map for all discovered streams with CLIs.
  - instantiate(self, slug: str, **kwargs: Any) -> Any - Instantiate the concrete Stream subclass for slug bound to paths.
  - formatTable(cls, entries: Sequence[Mapping[str, Any]], max_width: int = 80) -> str - Render <=80-column TextTable listing dynamically discovered streams.

### qs/lib/python/mxy/qs/cli/TakeoutCmd.py (311 lines, 10,856 bytes | Test: OK (qs/tests/python/mxy/qs/cli/TestTakeoutCmd.py))

- Summary: CLI subcommands for Chrome /u/N account resolution and Takeout requests.
- WMC Imports: mxy.qs (takeout)
- Class TakeoutCmd - Dispatches mqs takeout accounts and mqs takeout request commands.
  - isHelpOnly(cls, argv: Sequence[str]) -> bool - Return True when argv asks for top-level takeout subcommand help.
  - matchesCleanArgv(cls, argv: Sequence[str]) -> bool - Return True when normalized clean argv targets TakeoutCmd actions.
  - renderHelp(cls, max_cols: int = 80) -> str - Render col-28 aligned help for the takeout command family.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register takeout subcommand family on legacy or standalone parsers.
  - buildCleanParser(cls, base_parser: argparse.ArgumentParser) -> argparse.ArgumentParser - Attach get -> accounts|request subparsers onto a QsCli base parser.
  - runAccounts(cls, paths: Any, args: argparse.Namespace, resolver: Optional[Any] = None) -> int - Execute mqs takeout accounts and emit TextTable or JSON.
  - runRequest(cls, paths: Any, args: argparse.Namespace, planner: Optional[Any] = None) -> int - Execute mqs takeout request and optionally open Chrome or CDP.
  - runCli(cls, paths: Any, args: argparse.Namespace, resolver: Optional[Any] = None, planner: Optional[Any] = None) -> int - Dispatch parsed takeout accounts or request action.

### qs/lib/python/mxy/qs/daily/DailyHtmlRenderer.py (424 lines, 18,560 bytes | Test: OK (qs/tests/python/mxy/qs/daily/TestDailyHtmlRenderer.py))

- Summary: Zero-CDN interactive HTML renderer for per-day cross-stream QS timelines.
- Class DailyHtmlRenderer - Renders standalone YYYY-MM-DD.html timelines and index.html navigation.
  - streamColor(cls, stream: str) -> str - Return deterministic CSS color for stream with HSL hash fallback.
  - formatTime(cls, epoch_ms: int, tz: str = 'America/Edmonton') -> str - Format UTC epoch milliseconds as HH:MM:SS in the requested timezone.
  - formatDuration(cls, duration_sec: float) -> str - Format positive duration/dwell seconds as a compact badge string.
  - renderDay(cls, day_doc: Mapping[str, Any], *, tz: str = 'America/Edmonton', prev_date: Optional[str] = None, next_date: Optional[str] = None, zero_tombstone: Optional[bool] = None) -> str - Render a complete standalone HTML page for one YYYY-MM-DD timeline.
  - renderIndex(cls, range_doc: Mapping[str, Any], *, tz: str = 'America/Edmonton', zero_tombstone: Optional[bool] = None) -> str - Render standalone index.html linking all generated daily timelines.

### qs/lib/python/mxy/qs/daily/DailyTimelineCli.py (250 lines, 9,641 bytes | Test: OK (qs/tests/python/mxy/qs/daily/TestDailyTimelineCli.py))

- Summary: CLI orchestration for qs daily cross-stream HTML timeline generation.
- WMC Imports: mxy.core (log, workspace), mxy.qs (privacy, streams)
- Class DailyTimelineCli - Implements qs daily [START [END]] with safe-by-default privacy gating.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register the qs daily subcommand parser with safe defaults.
  - buildTimelines(cls, paths: Optional[Any] = None, *, start_date: Optional[str] = None, end_date: Optional[str] = None, max_tier: str = DEFAULT_MAX_TIER, audience: Optional[str] = None, allowed_facets: Optional[Sequence[str]] = None, out_dir: Optional[str | Path] = None, streams_filter: Optional[Sequence[str]] = None, scopes_filter: Optional[Sequence[str]] = None, tz: str = DEFAULT_TZ, config_path: Optional[str | Path] = None) -> Dict[str, Any] - Load filtered daily events and write HTML pages and index atomically.
  - formatReport(cls, result: Mapping[str, Any], max_width: int = 80) -> str - Render <=80-column summary table and workspace-relative Output lines.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute qs daily CLI subcommand and emit TextTable or JSON output.

### qs/lib/python/mxy/qs/daily/DayTimelineLoader.py (353 lines, 13,966 bytes | Test: OK (qs/tests/python/mxy/qs/daily/TestDayTimelineLoader.py))

- Summary: Cross-stream Tier-2 daily ledger loader with read-time privacy gating.
- WMC Imports: mxy.qs (privacy, proto)
- Class DayTimelineLoader - Loads, normalizes, and privacy-filters per-day events across streams.
  - __init__(self, paths: Optional[Any] = None, classifier: Optional[Any] = None, config_path: Optional[str | Path] = None) -> None - Bind qs.Paths and read-only SensitivityClassifier.
  - discoverStreams(self, streams: Optional[Sequence[str]] = None, scopes: Optional[Sequence[str]] = None) -> List[Tuple[str, str, Path]] - Discover (stream, scope, days_dir) entries dynamically on disk.
  - listDates(self, start_date: Optional[str] = None, end_date: Optional[str] = None, streams: Optional[Sequence[str]] = None, scopes: Optional[Sequence[str]] = None) -> List[str] - Return sorted unique YYYY-MM-DD dates present across streams.
  - normalizeEvent(cls, raw: Mapping[str, Any], *, stream: str, scope: str, date_ymd: str) -> Dict[str, Any] - Normalize a QsEvent or legacy day record into a timeline item.
  - loadDay(self, date_ymd: str, *, max_tier: str = privacy.SensitivityClassifier.TIER_PERSONAL, audience: Optional[str] = None, allowed_facets: Optional[Sequence[str]] = None, streams: Optional[Sequence[str]] = None, scopes: Optional[Sequence[str]] = None) -> Dict[str, Any] - Load, classify, and privacy-filter all events for one YYYY-MM-DD.
  - loadRange(self, start_date: Optional[str] = None, end_date: Optional[str] = None, *, max_tier: str = privacy.SensitivityClassifier.TIER_PERSONAL, audience: Optional[str] = None, allowed_facets: Optional[Sequence[str]] = None, streams: Optional[Sequence[str]] = None, scopes: Optional[Sequence[str]] = None) -> Dict[str, Any] - Load filtered timelines across all discovered dates in [start, end].

### qs/lib/python/mxy/qs/diary/DiaryCli.py (280 lines, 12,040 bytes | Test: OK (qs/tests/python/mxy/qs/diary/TestDiaryCli.py))

- Summary: CLI and loopback-only zero-CDN web companion entrypoint for local diary.
- Class DiaryCli - Implements qs_diary.py turn, chat, personas, and loopback web commands.
  - buildParser(cls) -> argparse.ArgumentParser - Build parser for local-farm private diary CLI and web companion.
  - renderWebHtml(cls, session: DiarySession) -> str - Render standalone zero-CDN HTML interface for local diary companion.
  - makeWebServer(cls, session: DiarySession, *, host: str = DEFAULT_WEB_HOST, port: int = 0) -> HTTPServer - Create loopback-only HTTPServer failing closed on non-loopback binds.
  - runPersonas(cls, args: argparse.Namespace, *, environ: Optional[Mapping[str, str]] = None) -> int - List built-in and local overlay persona slugs.
  - runTurn(cls, args: argparse.Namespace, *, environ: Optional[Mapping[str, str]] = None, http_fn: Optional[Callable[..., Dict[str, Any]]] = None) -> int - Send one diary turn and emit JSON or concise text output.
  - runChat(cls, args: argparse.Namespace, *, environ: Optional[Mapping[str, str]] = None, http_fn: Optional[Callable[..., Dict[str, Any]]] = None, input_fn: Callable[[str], str] = input) -> int - Run interactive local-farm diary REPL until /quit or EOF.
  - main(cls, argv: Optional[Sequence[str]] = None, *, environ: Optional[Mapping[str, str]] = None, http_fn: Optional[Callable[..., Dict[str, Any]]] = None, input_fn: Callable[[str], str] = input) -> int - Parse CLI arguments and dispatch local diary subcommands.

### qs/lib/python/mxy/qs/diary/DiaryContextLoader.py (228 lines, 9,186 bytes | Test: OK (qs/tests/python/mxy/qs/diary/TestDiaryContextLoader.py))

- Summary: Local-overlay longitudinal context and persona loader for private diary.
- Class DiaryContextLoader - Loads longitudinal context and coaching personas from local qs overlays.
  - __init__(self, paths: Optional[Any] = None, *, local_qs_dir: Optional[str | Path] = None, environ: Optional[Mapping[str, str]] = None) -> None - Bind qs.Paths and optional explicit local overlay root.
  - localQsDir(self) -> Path - Resolve METAXY_ROOT/local/qs with fallback to qs/data/local.
  - personasDir(self) -> Path - Return directory for user-authored local diary persona prompts.
  - listPersonas(self) -> List[str] - Return sorted available persona slugs (built-in plus custom files).
  - loadPersona(self, name: str = 'supportive') -> Dict[str, Any] - Load one persona prompt preferring custom local overlay overrides.
  - loadContext(self, *, max_chars: int = DEFAULT_MAX_CHARS, max_sessions: int = DEFAULT_MAX_SESSIONS) -> Dict[str, Any] - Assemble bounded longitudinal context strictly from local qs files.
  - buildSystemPrompt(self, persona: str = 'supportive', *, max_chars: int = DEFAULT_MAX_CHARS, max_sessions: int = DEFAULT_MAX_SESSIONS) -> Dict[str, Any] - Combine selected persona prompt and local longitudinal context.

### qs/lib/python/mxy/qs/diary/DiarySession.py (183 lines, 7,508 bytes | Test: OK (qs/tests/python/mxy/qs/diary/TestDiarySession.py))

- Summary: LAN-only local-farm interactive diary companion session client.
- Class DiarySession - Runs fail-closed LAN-only LLM turns and persists them as SENSITIVE.
  - __init__(self, paths: Optional[Any] = None, *, api_base: Optional[str] = None, model: str = DEFAULT_MODEL, persona: str = 'supportive', facets: Optional[Sequence[str]] = None, allow_cloud: bool = False, local_qs_dir: Optional[str | Path] = None, environ: Optional[Mapping[str, str]] = None, http_fn: Optional[Callable[[str, Mapping[str, Any], Mapping[str, str], float], Dict[str, Any]]] = None, clock_fn: Optional[Callable[[], datetime.datetime]] = None, session_id: Optional[str] = None, api_key: Optional[str] = None, timeout_sec: float = DEFAULT_TIMEOUT_SEC) -> None - Validate LAN route, load local persona/context, and bind DiaryStore.
  - routeInfo(self) -> Dict[str, Any] - Return validated LAN route, persona, and active session metadata.
  - systemPrompt(self) -> str - Return assembled Turn-1 system prompt with local longitudinal context.
  - history(self) -> List[Dict[str, str]] - Return shallow copy of active conversation messages.
  - sendTurn(self, prompt: str, *, facets: Optional[Sequence[str]] = None, title: Optional[str] = None) -> Dict[str, Any] - Send one user turn to the local-farm LLM and persist as SENSITIVE.

### qs/lib/python/mxy/qs/diary/DiaryStore.py (249 lines, 9,657 bytes | Test: OK (qs/tests/python/mxy/qs/diary/TestDiaryStore.py))

- Summary: Direct SENSITIVE local-overlay and Tier-2 persistence for private diary.
- WMC Imports: mxy.core (workspace), mxy.qs (privacy, proto)
- Class DiaryStore - Persists local diary sessions and SENSITIVE Tier-2 daily ledger events.
  - __init__(self, paths: Optional[Any] = None, *, local_qs_dir: Optional[str | Path] = None, environ: Optional[Mapping[str, str]] = None, clock_fn: Optional[Callable[[], datetime.datetime]] = None) -> None - Bind qs.Paths, local overlay root, and optional deterministic clock.
  - diaryDir(self) -> Path - Resolve private local diary root under METAXY_ROOT/local/qs/diary.
  - sessionsDir(self) -> Path - Return directory storing per-session JSON transcripts.
  - mintSessionId(self, seed: str = '', *, date_ymd: Optional[str] = None) -> str - Mint deterministic local session ID diary-YYYYMMDD-<hex8>.
  - sessionPath(self, session_id: str) -> Path - Return validated JSON path for one local diary session.
  - loadSession(self, session_id: str) -> Optional[Dict[str, Any]] - Load one persisted diary session JSON or return None if absent.
  - listSessions(self, limit: int = 20) -> List[Dict[str, Any]] - Return newest-first summary dicts for local diary sessions.
  - appendTurn(self, session_id: str, prompt: str, response: str, *, reasoning: str = '', persona: str = 'supportive', model: str = 'complex-model', facets: Optional[Sequence[str]] = None, title: Optional[str] = None) -> Dict[str, Any] - Persist one diary turn atomically as privacy_tier=sensitive.

### qs/lib/python/mxy/qs/diary/LanEndpointGuard.py (167 lines, 5,893 bytes | Test: OK (qs/tests/python/mxy/qs/diary/TestLanEndpointGuard.py))

- Summary: Fail-closed LAN and Tailscale endpoint and model guard for local diary.
- Class LanEndpointGuard - Blocks non-LAN/cloud endpoints and cloud model routes unless overridden.
  - isLocalHost(cls, host: str) -> bool - Return True only when host is loopback, RFC1918 LAN, or Tailscale.
  - isCloudModel(cls, model: str) -> bool - Return True when model slug targets a cloud provider or hosted family.
  - validateEndpoint(cls, url: str, *, allow_cloud: bool = False) -> Dict[str, Any] - Validate endpoint URL scheme and fail closed on non-LAN hosts.
  - validateModel(cls, model: str, *, allow_cloud: bool = False) -> Dict[str, Any] - Validate model slug and fail closed on cloud-routed models.
  - validateRoute(cls, url: str, model: str, *, allow_cloud: bool = False) -> Dict[str, Any] - Validate both endpoint host and model slug atomically.
  - resolveUrl(cls, explicit_url: Optional[str] = None, *, environ: Optional[Mapping[str, str]] = None, allow_cloud: bool = False) -> str - Resolve local-farm OpenAI-compatible base URL and enforce LAN guard.

### qs/lib/python/mxy/qs/memory/MemoryHarvester.py (566 lines, 22,238 bytes | Test: OK (qs/tests/python/mxy/qs/memory/TestMemoryHarvester.py))

- Summary: Fault-tolerant Layer-A RECORDS_JSONL MEM and STORY corpus harvester.
- WMC Imports: mxy.core (workspace), mxy.qs.takeout.gemini (catalog)
- Class MemoryHarvester - Scans QS chat and AudioX summary trees and upserts MEM/STORY records.
  - __init__(self, paths: Optional[Any] = None, store: Optional[Any] = None, clock_fn: Optional[Callable[[], str]] = None, *, clockFn: Optional[Callable[[], str]] = None) -> None - Bind Paths, target MemoryStore, and optional ISO-8601 UTC clock.
  - discoverTargets(self, extra_roots: Optional[Sequence[str | Path]] = None, include_default_audiox: bool = True) -> List[Dict[str, Any]] - Discover QS chat summary files and external AudioX summary paths.
  - inferProvenance(cls, target: Mapping[str, Any], markdown_text: str, chat_dates: Optional[Mapping[str, str]] = None) -> Tuple[str, str] - Resolve default (source_ref, recorded_at) for one summary target.
  - harvestMd(cls, markdown_text: str, default_source_ref: str = '', default_recorded_at: str = '') -> Dict[str, Any] - Parse RECORDS_JSONL blocks tolerantly into validated MEM/STORY rows.
  - dedupRecords(cls, records: Sequence[Mapping[str, Any]]) -> Tuple[List[Dict[str, Any]], int] - Deduplicate MEM by (scope, slug) and STORY by (slug, source_ref).
  - harvestCorpus(self, extra_roots: Optional[Sequence[str | Path]] = None, include_default_audiox: bool = True, dry_run: bool = False, compile_markdown: bool = True, output_path: Optional[Path] = None) -> Dict[str, Any] - Scan QS and AudioX summaries, deduplicate rows, and update store.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register the zero-CWD harvest-memories subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute harvest-memories CLI subcommand and emit Output receipts.

### qs/lib/python/mxy/qs/memory/MemoryRenderer.py (617 lines, 24,387 bytes | Test: OK (qs/tests/python/mxy/qs/memory/TestMemoryRenderer.py))

- Summary: Layer-A summary scanner and zero-backtick Markdown renderer for MemoryStore.
- WMC Imports: mxy.core (workspace), mxy.qs (privacy)
- Class MemoryRenderer - Extracts RECORDS_JSONL rows and renders MEMORY.md and STORIES_INDEX.md.
  - cleanText(cls, raw_text: Any) -> str - Strip inline backticks, em/en-dashes, and normalize founder names.
  - extractSummary(cls, markdown_text: str, default_source_ref: str = '', default_recorded_at: str = '', validator_fn: Optional[Callable[..., Dict[str, Any]]] = None) -> Tuple[List[Dict[str, Any]], int] - Extract MEM and STORY lines from 9-Kind RECORDS_JSONL blocks.
  - scanSummaries(cls, paths: Any, audiox_root: Optional[Path] = None, validator_fn: Optional[Callable[..., Dict[str, Any]]] = None) -> Dict[str, Any] - Read-only scan QS and AudioX analysis.md/summary.md trees for MEM/STORY.
  - renderMemoryMd(cls, records: Sequence[Mapping[str, Any]], *, max_tier: str = privacy.SensitivityClassifier.TIER_CONFIDENTIAL, classifier: Optional[Any] = None) -> str - Render zero-backtick MEMORY.md grouped by scope and category.
  - renderStoriesMd(cls, records: Sequence[Mapping[str, Any]], *, max_tier: str = privacy.SensitivityClassifier.TIER_CONFIDENTIAL, classifier: Optional[Any] = None) -> str - Render chronological STORIES_INDEX.md grouped by story_slug.
  - buildStoreParser(cls, sub: Any, store_cls: Any) -> argparse.ArgumentParser - Register the zero-CWD memory subcommand on qs_takeout.py.
  - runStoreCli(cls, store_cls: Any, paths: Any, args: argparse.Namespace) -> int - Execute qs_takeout.py memory subcommand and emit Output receipts.

### qs/lib/python/mxy/qs/memory/MemoryStore.py (542 lines, 21,029 bytes | Test: OK (qs/tests/python/mxy/qs/memory/TestMemoryStore.py))

- Summary: Durable MEM and Story Weaver JSONL store, Layer-A corpus scanner, and Markdown compiler.
- Class MemoryStore - Manages qs/data/memory/memories.jsonl, MEMORY.md, STORIES_INDEX.md, and corpus scans.
  - __init__(self, paths: Optional[Any] = None, clock_fn: Optional[Callable[[], str]] = None, *, clockFn: Optional[Callable[[], str]] = None) -> None - Bind Paths and optional deterministic ISO-8601 UTC clock callback.
  - cleanText(cls, raw_text: Any) -> str - Strip inline backticks, em/en-dashes, and normalize founder names.
  - validateRecord(cls, raw: Mapping[str, Any], default_recorded_at: str = '', default_source_ref: str = '') -> Dict[str, Any] - Validate a MEM or STORY record while rejecting DO-NOT-INGEST.
  - parsePayload(cls, raw_text: str, default_recorded_at: str = '', default_source_ref: str = '') -> List[Dict[str, Any]] - Parse JSON object, array, or JSONL lines into validated records.
  - loadRecords(self) -> List[Dict[str, Any]] - Load validated MEM and STORY records from memories.jsonl.
  - upsertRecords(self, incoming: Sequence[Mapping[str, Any]], default_source_ref: str = '') -> Dict[str, Any] - Validate and idempotently upsert MEM and STORY records.
  - archiveRecord(self, slug: str, scope: Optional[str] = None, kind: Optional[str] = None, archived: bool = True) -> Dict[str, Any] - Set archived state on matching slug record(s) and persist JSONL.
  - renderMemoryMd(cls, records: Sequence[Mapping[str, Any]]) -> str - Render zero-backtick MEMORY.md via MemoryRenderer.
  - renderStoriesMd(cls, records: Sequence[Mapping[str, Any]]) -> str - Render chronological STORIES_INDEX.md via MemoryRenderer.
  - compileStore(self, scan_corpus: bool = True, audiox_root: Optional[Path] = None, output_path: Optional[Path] = None) -> Dict[str, Any] - Scan optional corpus summaries, upsert JSONL, and write indexes.
  - searchRecords(self, pattern: Optional[str] = None, kind: Optional[str] = None, story_slug: Optional[str] = None, ignore_case: bool = True, privacy_tier: Optional[str] = None, include_archived: bool = False) -> List[Dict[str, Any]] - Filter persisted MEM and STORY records by regex, kind, or tier.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register the zero-CWD memory subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute qs_takeout.py memory subcommand via MemoryRenderer.

### qs/lib/python/mxy/qs/memory/TwinCompiler.py (596 lines, 23,438 bytes | Test: OK (qs/tests/python/mxy/qs/memory/TestTwinCompiler.py))

- Summary: Privacy-tiered Story Weaver Digital Twin compiler for MEM and STORY records.
- WMC Imports: mxy.core (workspace)
- Class TwinCompiler - Compiles privacy-tiered zero-backtick Digital Twin packs and catalogs.
  - __init__(self, paths: Optional[Any] = None, store: Optional[Any] = None, clock_fn: Optional[Callable[[], str]] = None, *, clockFn: Optional[Callable[[], str]] = None) -> None - Bind Paths, MemoryStore, and optional ISO-8601 UTC clock callback.
  - projectTier(cls, records: Sequence[Mapping[str, Any]], target_tier: str) -> List[Dict[str, Any]] - Project active non-archived MEM and STORY records into target_tier.
  - renderTimelineMd(cls, records: Sequence[Mapping[str, Any]], tier: str) -> str - Render chronological TWIN_TIMELINE.md from projected records.
  - renderValuesMd(cls, records: Sequence[Mapping[str, Any]], tier: str) -> str - Render CORE_VALUES_AND_PILLARS.md covering values and pillars.
  - renderModelsMd(cls, records: Sequence[Mapping[str, Any]], tier: str) -> str - Render MENTAL_MODELS_AND_NOTATIONS.md for Meta(X) and architecture.
  - renderStyleMd(cls, records: Sequence[Mapping[str, Any]], tier: str) -> str - Render COMMUNICATION_STYLE.md from projected preference records.
  - renderPersonaMd(cls, records: Sequence[Mapping[str, Any]], tier: str) -> str - Render consolidated LLM_PERSONA_PACK.md bounded to tier records.
  - compileTier(self, records: Sequence[Mapping[str, Any]], tier: str, output_root: Optional[Path] = None, generated_at: str = '') -> Dict[str, Any] - Compile and atomically write all 5 artifacts and manifest for tier.
  - compileAll(self, harvest_first: bool = False, extra_audiox_roots: Optional[Sequence[str | Path]] = None, tiers: Optional[Sequence[str]] = None, output_root: Optional[Path] = None) -> Dict[str, Any] - Optionally harvest memories, compile requested tiers, write catalog.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register the zero-CWD story-weaver subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute story-weaver CLI subcommand and emit Output receipts.

### qs/lib/python/mxy/qs/privacy/PrivacyAuditor.py (298 lines, 12,660 bytes | Test: OK (qs/tests/python/mxy/qs/privacy/TestPrivacyAuditor.py))

- Summary: Cross-stream privacy auditor reporting unclassified scopes, dirs, and domains.
- WMC Imports: mxy.core (log), mxy.qs (proto)
- Class PrivacyAuditor - Scans Tier-2 daily ledgers to surface unclassified scopes, dirs, domains.
  - __init__(self, paths: Optional[Any] = None, classifier: Optional[SensitivityClassifier] = None, config_path: Optional[str | Path] = None) -> None - Bind qs.Paths and a read-only SensitivityClassifier.
  - fromPaths(cls, paths: Optional[Any] = None, config_path: Optional[str | Path] = None) -> 'PrivacyAuditor' - Construct a PrivacyAuditor anchored to Paths.privacyConfigPath().
  - audit(self, streams: Optional[Sequence[str]] = None, scopes: Optional[Sequence[str]] = None, max_days: Optional[int] = None, top_n: int = 20) -> Dict[str, Any] - Scan Tier-2 streams and return unclassified scopes, dirs, domains.
  - formatReport(cls, result: Mapping[str, Any], max_width: int = 80) -> str - Render <=80-col TextTable privacy audit summary and config hint.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register audit-privacy subcommand parser.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute audit-privacy CLI command and emit TextTable or JSON.

### qs/lib/python/mxy/qs/privacy/SensitivityClassifier.py (734 lines, 28,969 bytes | Test: OK (qs/tests/python/mxy/qs/privacy/TestSensitivityClassifier.py))

- Summary: Non-destructive read-time privacy and NSFW tier overlay classifier.
- Class SensitivityClassifier - Assigns PUBLIC < PERSONAL < CONFIDENTIAL < SENSITIVE tiers read-only.
  - __init__(self, config_path: Optional[str | Path] = None, rules: Optional[Mapping[str, Any]] = None) -> None - Load built-in scope defaults merged with optional git-isolated JSON.
  - fromPaths(cls, paths: Optional[Any] = None, config_path: Optional[str | Path] = None) -> 'SensitivityClassifier' - Build a classifier anchored to Paths.privacyConfigPath().
  - normalizeTier(cls, raw_tier: Any) -> str - Normalize a tier or legacy privacy label to a canonical tier.
  - normalizeFilter(cls, raw_filter: Any) -> str - Normalize a --max-tier CLI filter including 'all'.
  - tierRank(cls, tier: str) -> int - Return integer ordering rank for a canonical tier.
  - isAllowed(cls, tier: str, max_tier: str = TIER_PERSONAL, *, facets: Optional[Iterable[str]] = None, allowed_facets: Optional[Iterable[str]] = None) -> bool - Return True when tier and facets satisfy max_tier and allowed_facets.
  - resolveAudience(cls, audience: str) -> Dict[str, Any] - Resolve a named audience preset into max_tier, facets, and tombstone.
  - templateConfig(cls) -> Dict[str, Any] - Return starter JSON template for privacy.json rules.
  - classify(self, event: Mapping[str, Any], *, stream: str = '', scope: str = '') -> Dict[str, Any] - Classify one event read-only and return tier, rank, facets, and reasons.
  - classifyTier(self, event: Mapping[str, Any], *, stream: str = '', scope: str = '') -> str - Return canonical sensitivity tier string for one event read-only.
  - filterEvents(self, events: Iterable[Mapping[str, Any]], *, max_tier: str = TIER_PERSONAL, allowed_facets: Optional[Iterable[str]] = None, audience: Optional[str] = None, stream: str = '', scope: str = '') -> Dict[str, Any] - Partition events by tier and facets without mutating source dicts.
  - filterTurns(self, turns: Iterable[Mapping[str, Any]], *, max_tier: str = TIER_PERSONAL, allowed_facets: Optional[Iterable[str]] = None, audience: Optional[str] = None, stream: str = 'gemini', scope: str = '') -> Dict[str, Any] - Filter chat turns by tier/facets and compute upward taint rollup.
  - classifyChat(self, chat: Mapping[str, Any], *, stream: str = 'gemini', scope: str = '') -> Dict[str, Any] - Classify a chat and propagate max turn tier and union facets upward.
  - isScopeKnown(self, scope: str) -> bool - Return True when scope has an explicit built-in or user tier rule.
  - isDomainKnown(self, domain: str) -> bool - Return True when domain matches a configured domain tier rule.
  - isPathKnown(self, path_str: str) -> bool - Return True when path_str matches a configured path prefix rule.

### qs/lib/python/mxy/qs/proto/DayLedgerAdapter.py (208 lines, 7,884 bytes | Test: OK (qs/tests/python/mxy/qs/proto/TestDayLedgerAdapter.py))

- Summary: Dual-read/write Tier-2 daily ledger adapter for .pbl.gz, .pbl, and .jsonl.
- WMC Imports: mxy.core (workspace)
- Class DayLedgerAdapter - Manages Tier-2 days/{YYYY}/{YYYY-MM-DD}.{pbl.gz,pbl,jsonl} ledgers.
  - __init__(self, days_dir: str | Path, stream: str = '', account: str = '') -> None - Bind Tier-2 days root directory, default stream slug, and account.
  - isValidYmd(cls, date_ymd: str) -> bool - Return True when date_ymd is a non-zero YYYY-MM-DD date string.
  - dayPath(self, date_ymd: str, fmt: str = FMT_JSONL) -> Path - Return days/{YYYY}/{YYYY-MM-DD}.{fmt} path for a validated date.
  - existingPaths(self, date_ymd: str) -> List[Path] - Return existing ledger files for date_ymd in precedence order.
  - loadDay(self, date_ymd: str, as_day_record: bool = True, merge_all: bool = False, recover_tail: bool = True) -> List[Dict[str, Any]] - Load daily records preferring .pbl.gz then .pbl then .jsonl.
  - writeDay(self, date_ymd: str, records: Sequence[Mapping[str, Any]], fmt: str = FMT_JSONL) -> Dict[str, Any] - Atomically write daily records in .pbl.gz, .pbl, or .jsonl format.
  - appendDay(self, date_ymd: str, records: Sequence[Mapping[str, Any]], fmt: str = FMT_PBL_GZ) -> Dict[str, Any] - Append daily records to a .pbl.gz, .pbl, or .jsonl ledger.
  - pruneDay(self, date_ymd: str) -> int - Delete all existing .pbl.gz, .pbl, and .jsonl files for date_ymd.
  - listDates(self) -> List[str] - Return sorted unique YYYY-MM-DD dates across all ledger formats.
  - countDays(self) -> int - Count unique YYYY-MM-DD day ledgers across .pbl.gz, .pbl, and .jsonl.

### qs/lib/python/mxy/qs/proto/EntryCodec.py (310 lines, 10,699 bytes | Test: OK (qs/tests/python/mxy/qs/proto/TestEntryCodec.py))

- Summary: Canonical 12-field Entry codec and CharIndices 0..11 list bridge.
- Class EntryCodec - Converts between 25-field QsEvent dicts and 12-field Entry lists.
  - formatDate(cls, epoch_ms: int, tz: str = DEFAULT_TZ) -> str - Format UTC epoch milliseconds as compact ISO YYYYmmddTHHMMSS[.fff].
  - parseDate(cls, raw: str, tz: str = DEFAULT_TZ) -> int - Parse compact ISO YYYYmmddTHHMMSS[.fff] into UTC epoch ms.
  - escapeText(text: str) -> str - Escape backslashes and line breaks for single-line Entry list form.
  - unescapeText(cls, text: str) -> str - Reverse escapeText back into verbatim multi-line text.
  - joinUrls(urls: Union[str, Sequence[str], None]) -> str - Normalize, deduplicate in order, and semicolon-join URLs.
  - splitUrls(raw: str) -> List[str] - Split a semicolon-joined url field into ordered non-empty URLs.
  - coerceValues(raw: Any) -> List[float] - Coerce None, scalar int/float, or numeric sequence to float list.
  - toEntryDict(cls, event: Mapping[str, Any], tz: str = DEFAULT_TZ) -> Dict[str, Any] - Project a canonical QsEvent mapping into a 12-field Entry dict.
  - fromEntryDict(cls, entry: Mapping[str, Any], tz: str = DEFAULT_TZ, *, event_kind: str = '', event_id: str = '') -> Dict[str, Any] - Build a canonical 25-field QsEvent dict from a 12-field Entry dict.
  - toList(cls, event: Mapping[str, Any], tz: str = DEFAULT_TZ) -> List[Any] - Project a QsEvent dict into a 12-element CharIndices 0..11 list.
  - fromList(cls, items: Sequence[Any], tz: str = DEFAULT_TZ, *, event_kind: str = '', event_id: str = '') -> Dict[str, Any] - Parse a 12-element CharIndices 0..11 list into a canonical QsEvent.

### qs/lib/python/mxy/qs/proto/EventFrameStore.py (240 lines, 8,659 bytes | Test: OK (qs/tests/python/mxy/qs/proto/TestEventFrameStore.py))

- Summary: High-level Tier-2 varint Protobuf event store and JSONL converter.
- WMC Imports: mxy.core (workspace)
- Class EventFrameStore - Persists, streams, verifies, and converts QsEvent .pbl/.pbl.gz files.
  - writeEvents(cls, path: str | Path, events: Sequence[Mapping[str, Any]], stream: str = '', account: str = '', compress: Optional[bool] = None, use_pure: bool = False) -> Dict[str, Any] - Atomically write QsEvent records to a .pbl or .pbl.gz frame file.
  - appendEvents(cls, path: str | Path, events: Sequence[Mapping[str, Any]], stream: str = '', account: str = '', compress: Optional[bool] = None, use_pure: bool = False) -> Dict[str, Any] - Append QsEvent frames to an existing or new .pbl/.pbl.gz file.
  - iterEvents(cls, path: str | Path, recover_tail: bool = False, use_pure: bool = False, as_day_record: bool = False) -> Iterator[Dict[str, Any]] - Stream decoded QsEvent or Tier-2 day-record dicts from path.
  - readEvents(cls, path: str | Path, recover_tail: bool = False, use_pure: bool = False, as_day_record: bool = False) -> List[Dict[str, Any]] - Load all decoded QsEvent or day-record dicts from a frame file.
  - verifyFile(cls, path: str | Path, recover_tail: bool = False, use_pure: bool = False) -> Dict[str, Any] - Verify framing and protobuf decoding of a .pbl or .pbl.gz file.
  - convertJsonl(cls, jsonl_path: str | Path, out_path: str | Path, stream: str = '', account: str = '', compress: Optional[bool] = None, use_pure: bool = False) -> Dict[str, Any] - Compile a JSONL file to .pbl or .pbl.gz and return size/speed stats.
  - exportJsonl(cls, pb_path: str | Path, out_path: Optional[str | Path] = None, recover_tail: bool = False, as_day_record: bool = False, use_pure: bool = False) -> Dict[str, Any] - Export a .pbl or .pbl.gz frame file back to JSONL text or disk.

### qs/lib/python/mxy/qs/proto/EventSchema.py (476 lines, 18,784 bytes | Test: OK (qs/tests/python/mxy/qs/proto/TestEventSchema.py))

- Summary: Canonical Tier-2 QsEvent proto3 schema, wire codec, and textproto bridge.
- Class EventSchema - Defines Tier-2 QsEvent proto3 schema with pure-Python wire parity.
  - messageClass(cls) -> Optional[Any] - Return compiled dynamic QsEvent protobuf class or None.
  - hasProtobuf(cls) -> bool - Return True when dynamic google.protobuf message class is active.
  - normalizeEvent(cls, raw: Mapping[str, Any], default_stream: str = '', default_account: str = '') -> Dict[str, Any] - Normalize a mapping into a canonical 25-field QsEvent dictionary.
  - fromDayRecord(cls, record: Mapping[str, Any], stream: str = '', account: str = '') -> Dict[str, Any] - Convert a Tier-2 daily JSONL ledger row into canonical QsEvent.
  - toDayRecord(cls, event: Mapping[str, Any]) -> Dict[str, Any] - Convert a canonical QsEvent dict back into a Tier-2 day record.
  - residualKeys(cls, event: Mapping[str, Any]) -> Dict[str, int] - Return unmodeled payload_json keys mapped to UTF-8 byte sizes.
  - encodePure(cls, event: Mapping[str, Any]) -> bytes - Serialize a QsEvent dict using the pure-Python proto3 wire codec.
  - decodePure(cls, data: bytes) -> Dict[str, Any] - Decode proto3 wire bytes using the pure-Python wire codec.
  - encodeEvent(cls, event: Mapping[str, Any], use_pure: bool = False) -> bytes - Serialize a QsEvent dict to deterministic proto3 wire bytes.
  - decodeEvent(cls, data: bytes, use_pure: bool = False) -> Dict[str, Any] - Parse proto3 wire bytes into a canonical QsEvent dict.
  - toTextproto(cls, event: Mapping[str, Any], use_pure: bool = False) -> str - Render a QsEvent dict as human-readable textproto.
  - fromTextproto(cls, text: str, use_pure: bool = False) -> Dict[str, Any] - Parse textproto representation into a canonical QsEvent dict.

### qs/lib/python/mxy/qs/proto/EventWireCodec.py (440 lines, 17,255 bytes | Test: OK (qs/tests/python/mxy/qs/proto/TestEventWireCodec.py))

- Summary: Pure-Python proto3 wire and textproto codec for 25-field QsEvent.
- Class EventWireCodec - Encodes and decodes QsEvent proto3 wire bytes and textproto.
  - encodeVarint(value: int) -> bytes - Encode signed or unsigned integer into proto3 LEB128 varint.
  - decodeVarint(buf: bytes, pos: int) -> Tuple[int, int] - Decode one LEB128 varint at pos and return (uval, next_pos).
  - skipField(cls, buf: bytes, pos: int, wire_type: int) -> int - Advance pos past an unknown proto3 field by wire_type.
  - encodeDoubles(cls, field_num: int, values: Sequence[float]) -> bytes - Encode repeated doubles as proto3 packed wire-type 2 bytes.
  - decodeDoubles(payload: bytes) -> List[float] - Decode packed IEEE-754 little-endian double payload into floats.
  - encodeWire(cls, event: Mapping[str, Any], normalize_fn: Optional[Callable[[Mapping[str, Any]], Dict[str, Any]]] = None) -> bytes - Serialize a QsEvent dict to deterministic proto3 wire bytes.
  - decodeWire(cls, data: bytes, normalize_fn: Optional[Callable[[Mapping[str, Any]], Dict[str, Any]]] = None) -> Dict[str, Any] - Decode proto3 wire bytes into a 25-field QsEvent dictionary.
  - renderText(cls, event: Mapping[str, Any], normalize_fn: Optional[Callable[[Mapping[str, Any]], Dict[str, Any]]] = None) -> str - Render QsEvent as human-readable textproto in pure Python.
  - parseText(cls, text: str, normalize_fn: Optional[Callable[[Mapping[str, Any]], Dict[str, Any]]] = None) -> Dict[str, Any] - Parse textproto representation into a 25-field QsEvent dict.

### qs/lib/python/mxy/qs/proto/FrameCodec.py (309 lines, 11,275 bytes | Test: OK (qs/tests/python/mxy/qs/proto/TestFrameCodec.py))

- Summary: Unsigned LEB128 varint length-delimited framing for .pbl and .pbl.gz files.
- Class FrameCodec - Reads, writes, appends, and tail-recovers varint-framed binary files.
  - isGzipPath(cls, path: str | Path) -> bool - Return True when path ends with .gz or .pbl.gz.
  - encodeVarint(cls, value: int) -> bytes - Encode a non-negative integer into unsigned LEB128 varint bytes.
  - decodeVarint(cls, buf: bytes, pos: int = 0) -> Tuple[int, int] - Decode one unsigned LEB128 varint at pos; return (value, next_pos).
  - encodeFrame(cls, payload: bytes) -> bytes - Prefix payload bytes with an unsigned LEB128 length varint.
  - encodeFrames(cls, payloads: Sequence[bytes]) -> bytes - Concatenate a sequence of varint length-delimited frames.
  - iterStream(cls, stream: BinaryIO, recover_tail: bool = False, stats_out: Optional[Dict[str, Any]] = None) -> Iterator[bytes] - Yield framed payloads from stream with optional tail recovery.
  - readFrames(cls, path: str | Path, recover_tail: bool = False) -> Tuple[List[bytes], Dict[str, Any]] - Read all varint-framed payloads from a .pbl or .pbl.gz file.
  - writeFrames(cls, path: str | Path, payloads: Sequence[bytes], compress: Optional[bool] = None, compress_level: int = DEFAULT_COMPRESS_LEVEL) -> Dict[str, Any] - Atomically write varint-framed payloads to .pbl or .pbl.gz.
  - appendFrames(cls, path: str | Path, payloads: Sequence[bytes], compress: Optional[bool] = None, compress_level: int = DEFAULT_COMPRESS_LEVEL) -> Dict[str, Any] - Append framed payloads to .pbl or as a new RFC 1952 gzip member.
  - recoverTail(cls, path: str | Path, compress_level: int = DEFAULT_COMPRESS_LEVEL) -> Dict[str, Any] - Rewrite a truncated .pbl or .pbl.gz file preserving all valid frames.

### qs/lib/python/mxy/qs/proto/ProtoCli.py (371 lines, 15,242 bytes | Test: OK (qs/tests/python/mxy/qs/proto/TestProtoCli.py))

- Summary: Bidirectional CLI subcommands (pb cat, from-jsonl, verify) for mxy.qs.
- WMC Imports: mxy.core (log)
- Class ProtoCli - Implements qs_takeout.py pb cat, from-jsonl, and verify subcommands.
  - defaultOutPath(cls, jsonl_path: str | Path, raw: bool = False) -> Path - Derive default sibling .pbl.gz or .pbl output path from jsonl_path.
  - discoverTargets(cls, paths: Any, explicit_path: Optional[str | Path] = None) -> List[Path] - Resolve an explicit frame path or all .pbl/.pbl.gz under stream root.
  - formatStatsTable(cls, stats: Mapping[str, Any]) -> str - Render <=80-column from-jsonl conversion metrics via TextTable.
  - formatVerifyTable(cls, results: Sequence[Mapping[str, Any]], paths: Optional[Any] = None) -> str - Render <=80-column verification summary table via TextTable.
  - auditResiduals(cls, targets: Sequence[Path], top_n: int = 15) -> Dict[str, Any] - Aggregate unmodeled payload_json catch-all keys across frame files.
  - formatResiduals(cls, report: Mapping[str, Any]) -> str - Render <=80-column residual JSON catch-all audit table.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register zero-CWD pb subcommand (cat, from-jsonl, verify, residuals).
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute qs_takeout.py pb subcommands.

### qs/lib/python/mxy/qs/streams/BaseStreamCli.py (170 lines, 6,530 bytes | Test: OK (qs/tests/python/mxy/qs/streams/TestBaseStreamCli.py))

- Summary: Reusable CLI formatting, argument registration, and scope helpers for streams.
- WMC Imports: mxy.core (log), mxy.qs.takeout.gemini (catalog)
- Class BaseStreamCli - Shared <=80-col TextTable, JSON emission, and flag builders for stream CLIs.
  - emitOutput(cls, payload: Any, formatter: Callable[[Any], str], as_json: bool = False) -> None - Print payload as formatted JSON or rendered plain-text table.
  - renderKvTable(cls, title: str, rows: Sequence[Mapping[str, Any]], receipts: Sequence[str] = (), max_width: int = 80, label_width: int = 15) -> str - Render <=80-column METRIC/VALUE TextTable plus up to 20 Output receipts.
  - formatDuration(cls, seconds: float) -> str - Format duration seconds compactly as hours, minutes, or seconds.
  - resolveTz(cls, args: Any, default_tz: str = DEFAULT_TZ) -> str - Read and validate IANA timezone from parsed CLI args.
  - formatHostScope(cls, hosts: Sequence[str] = (), host_filter: str = '') -> str - Format concise host scope suffix for <=80-col CLI table headers.
  - addHostIngestArgs(cls, parser: argparse.ArgumentParser, *, default_format: str = BaseTimelineStore.FMT_PBL_GZ, valid_formats: Sequence[str] = BaseTimelineStore.VALID_FORMATS, default_tz: str = DEFAULT_TZ) -> argparse.ArgumentParser - Attach standard host-scoped ingest flags (zero account default).
  - addHostStatsArgs(cls, parser: argparse.ArgumentParser, *, default_tz: str = DEFAULT_TZ) -> argparse.ArgumentParser - Attach standard host-scoped stats flags (zero account default).
  - addHostSearchArgs(cls, parser: argparse.ArgumentParser, *, default_tz: str = DEFAULT_TZ, default_limit: int = 50) -> argparse.ArgumentParser - Attach standard host-scoped regex and date-window search flags.
  - resolveAccount(cls, paths: Any, raw_account: Optional[str] = None) -> str - Resolve explicit or single discovered account for account-scoped CLIs.

### qs/lib/python/mxy/qs/streams/BaseTier1Store.py (357 lines, 13,537 bytes | Test: OK (qs/tests/python/mxy/qs/streams/TestBaseTier1Store.py))

- Summary: Reusable Tier-1 SeekablePackShard and cursor-watermark store base class.
- WMC Imports: mxy.core (workspace), mxy.qs (takeout), mxy.qs.takeout (tier1)
- Class BaseTier1Store - Shared UTC-Month SeekablePackShard and atomic watermark store base.
  - __init__(self, stream_cas_dir: str | Path, granularity: str = DEFAULT_GRANULARITY, max_shard_bytes: int = tier1.SeekablePackShard.DEFAULT_MAX_SHARD_BYTES, compress_level: int = 6, clock_fn: Optional[Callable[[], str]] = None) -> None - Bind stream_cas root, SeekablePackShard, and deterministic UTC clock.
  - watermarksPath(self) -> Path - Return canonical watermarks.json path under stream_cas_dir.
  - loadWatermarks(self) -> Dict[str, Dict[str, Any]] - Load per-source ingestion watermarks from watermarks.json.
  - saveWatermarks(self, watermarks: Mapping[str, Mapping[str, Any]]) -> Path - Persist per-source watermarks atomically to watermarks.json.
  - hasSha(self, content_sha256: str) -> bool - Return True when content_sha256 is already stored in Tier-1 shards.
  - readBySha(self, content_sha256: str) -> Optional[Dict[str, Any]] - Read one Tier-1 record by content_sha256 in O(1) seek time.
  - iterRecords(self, wanted_shas: Optional[Set[str]] = None) -> Iterator[Dict[str, Any]] - Yield stored Tier-1 records in shard index order.
  - ingestSources(self, sources: Sequence[str | Path], force_rescan: bool = False, dry_run: bool = False, collect_records: bool = False, progress: Any = None, **kwargs: Any) -> Dict[str, Any] - Discover and incrementally ingest source files with shared progress.
  - stats(self, host: Optional[str] = None) -> Dict[str, Any] - Return pack-shard and watermark telemetry (optionally by host).

### qs/lib/python/mxy/qs/streams/BaseTimelineStore.py (156 lines, 5,915 bytes | Test: OK (qs/tests/python/mxy/qs/streams/TestBaseTimelineStore.py))

- Summary: Reusable Tier-2 daily QsEvent ledger and index.json store base class.
- WMC Imports: mxy.core (workspace), mxy.qs (proto)
- Class BaseTimelineStore - Shared Tier-2 DayLedgerAdapter, multi-format write, and index.json base.
  - __init__(self, paths: Any, scope: str = '', default_privacy_tier: str = 'private', day_ledger: Optional[Any] = None, day_format: Optional[str] = None, clock_fn: Optional[Callable[[], str]] = None, *, account: str = '') -> None - Bind Paths, host/account scope, DayLedgerAdapter, and ledger format.
  - daysDir(self) -> Path - Return Tier-2 days/ directory bound to day_ledger.
  - indexPath(self) -> Path - Return canonical Tier-2 index.json path under store_root.
  - loadIndex(self) -> Optional[Dict[str, Any]] - Load persisted Tier-2 index.json summary manifest or return None.
  - writeIndex(self, payload: Mapping[str, Any]) -> Dict[str, Any] - Persist Tier-2 index.json summary atomically and return dict copy.
  - resetLedgers(self) -> int - Prune all existing daily ledgers for this scope and return day count.

### qs/lib/python/mxy/qs/streams/HostLayout.py (599 lines, 22,373 bytes | Test: OK (qs/tests/python/mxy/qs/streams/TestHostLayout.py))

- Summary: Symlink-safe per-host MetaQS log discovery and local timestamp parser.
- Class HostLayout - Resolves qs/data/raw/host layouts and MetaQS local/UTC timestamps.
  - defaultHostRoot(cls, paths: Any) -> Path - Return qs/data/raw/host path via paths.rawHostDir without mkdir.
  - resolveZone(cls, tz_name: str = DEFAULT_TZ) -> ZoneInfo - Resolve an IANA timezone name or raise ValueError when unknown.
  - parseMetaTs(cls, raw_ts: Any, tz_name: str = DEFAULT_TZ) -> Dict[str, Any] - Parse 15- or 22-char MetaQS timestamp (optional Z) into UTC fields.
  - parseV2Ts(cls, ts_val: Any = None, iso_val: Any = '') -> Dict[str, Any] - Parse v2 float UTC epoch ts and local iso numeric UTC offset.
  - emacsWatermarkKey(cls, host: str, filename: str = EMACS_LOG_NAME, *, subdir: str = '') -> str - Return canonical <host>/emacs.log or <host>/emacs/<file> key.
  - bashWatermarkKey(cls, host: str, shell: str, filename: str = '') -> str - Return canonical v1 <host>/bash/<shell>.log or v2 monthly key.
  - inferEmacsHost(cls, path: str | Path, default_host: str = '') -> str - Infer host from <host>/emacs.log or <host>/emacs/YYYY-MM.jsonl.
  - inferBashMeta(cls, path: str | Path, default_host: str = '', default_shell: str = '') -> Dict[str, str] - Infer host and exact-case shell from v1 or v2 monthly Bash path.
  - discoverEmacs(cls, sources: Sequence[str | Path], host_filter: str = '') -> List[Dict[str, Any]] - Discover v1 emacs.log[.gz] and v2 emacs/YYYY-MM.jsonl[.gz] files.
  - discoverBash(cls, sources: Sequence[str | Path], host_filter: str = '', shell_filter: str = '') -> List[Dict[str, Any]] - Discover v1 <shell>.log[.gz] and v2 <shell>/YYYY-MM.jsonl[.gz] logs.

### qs/lib/python/mxy/qs/streams/HostStream.py (340 lines, 13,785 bytes | Test: OK (qs/tests/python/mxy/qs/streams/TestHostStream.py))

- Summary: Abstract host-scoped mxy.qs.Stream base partitioning Tier-2 ledgers by host.
- Class HostStream(qs.Stream) - Shared base for host-scoped streams under qs/data/stream/<stream>/<host>/.
  - __init__(self, paths: Optional[Any] = None, host: str = '', default_privacy_tier: str = 'private', day_format: Optional[str] = None, tz: str = DEFAULT_TZ, environ: Optional[Mapping[str, str]] = None, clock_fn: Optional[Callable[[], str]] = None, *, scope: str = '') -> None - Bind Paths, optional host scope, day format, timezone, env, and clock.
  - tier1Store(self) -> Any - Return stream Tier-1 store; subclasses must override.
  - timelineStore(self, host: str, **kwargs: Any) -> Any - Return Tier-2 TimelineStore bound to one host scope; subclasses override.
  - defaultSources(self) -> List[Path] - Resolve default raw sources from ENV_LOG_DIR or paths.rawHostDir().
  - resolveSources(self, sources: Optional[Sequence[str | Path]] = None) -> List[Path] - Return explicit source paths or fall back to defaultSources().
  - discoverHosts(self, host_filter: str = '') -> List[str] - List discovered Tier-2 host scopes filtered by optional host name.
  - getRaw(self, **kwargs: Any) -> Dict[str, Any] - Discover and ingest per-host raw logs into Tier-1 pack shards.
  - splitRaw(self, **kwargs: Any) -> Dict[str, Any] - Partition Tier-1 records strictly by host under stream/<stream>/<host>/.
  - cleanRaw(self, **kwargs: Any) -> Dict[str, Any] - Audit Tier-1 shards and aggregate Tier-2 stats across host scopes.
  - ingest(self, sources: Optional[Sequence[str | Path]] = None, host: str = '', tz: Optional[str] = None, day_format: Optional[str] = None, force_rescan: bool = False, from_scratch: bool = False, dry_run: bool = False, progress: Any = None, **kwargs: Any) -> Dict[str, Any] - Run single-pass Tier-1 ingest and per-host Tier-2 timeline update.

### qs/lib/python/mxy/qs/streams/bash/BashCli.py (269 lines, 11,025 bytes | Test: OK (qs/tests/python/mxy/qs/streams/bash/TestBashCli.py))

- Summary: Zero-CWD CLI subcommands (ingest, stats, search) for Bash command history.
- WMC Imports: mxy.core (log), mxy.qs (streams, takeout)
- Class BashCli(streams.BaseStreamCli) - Implements qs_takeout.py bash {ingest,stats,search} with TextTable output.
  - formatIngest(cls, res: Mapping[str, Any]) -> str - Render <=80-column TextTable Bash ingest summary and Output receipts.
  - formatStats(cls, audit: Mapping[str, Any]) -> str - Render <=80-column TextTable status for Bash Tier-1 and Tier-2.
  - formatSearch(cls, res: Mapping[str, Any]) -> str - Render <=80-column TextTable for Bash timeline search hits.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register zero-CWD bash subcommand (ingest, stats, search) on CLI.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute qs_takeout.py bash {ingest,stats,search} subcommands.

### qs/lib/python/mxy/qs/streams/bash/BashStream.py (220 lines, 8,452 bytes | Test: OK (qs/tests/python/mxy/qs/streams/bash/TestBashStream.py))

- Summary: Concrete HostStream implementation for per-host MetaQS v1/v2 Bash logs.
- WMC Imports: mxy.qs (streams)
- Class BashStream(streams.HostStream) - Orchestrates per-host Bash Tier-1 pack shards and Tier-2 QsEvent timelines.
  - __init__(self, paths: Optional[Any] = None, host: str = '', default_privacy_tier: str = 'private', gap_minutes: float = TimelineStore.DEFAULT_GAP_MINUTES, day_format: str = TimelineStore.DEFAULT_DAY_FORMAT, tz: str = streams.HostLayout.DEFAULT_TZ, environ: Optional[Mapping[str, str]] = None, clock_fn: Optional[Callable[[], str]] = None, *, scope: str = '') -> None - Bind Paths, optional host scope, gap, day format, timezone, and env.
  - tier1Store(self) -> Tier1Store - Return a Tier1Store bound to qs/data/stream_cas/bash.
  - timelineStore(self, host: str = '', gap_minutes: Optional[float] = None, day_format: Optional[str] = None) -> TimelineStore - Return a TimelineStore bound to qs/data/stream/bash/<host>/.
  - cleanRaw(self, **kwargs: Any) -> Dict[str, Any] - Audit Tier-1 pack shards and aggregate Tier-2 stats across hosts.
  - search(self, pattern: Optional[str] = None, shell: Optional[str] = None, terminal: Optional[str] = None, host: Optional[str] = None, verb: Optional[str] = None, category: Optional[str] = None, failed_only: bool = False, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, ignore_case: bool = True, limit: int = 50) -> Dict[str, Any] - Search bash_command events newest-first across discovered host scopes.
  - ingest(self, sources: Optional[Sequence[Any]] = None, host: str = '', shell: str = '', terminal: str = '', tz: Optional[str] = None, gap_minutes: Optional[float] = None, day_format: Optional[str] = None, force_rescan: bool = False, from_scratch: bool = False, dry_run: bool = False, progress: Any = None) -> Dict[str, Any] - Run single-pass Tier-1 pack-shard ingest and per-host Tier-2 update.

### qs/lib/python/mxy/qs/streams/bash/CommandClassifier.py (310 lines, 11,306 bytes | Test: OK (qs/tests/python/mxy/qs/streams/bash/TestCommandClassifier.py))

- Summary: Quote-aware Bash command verb, pipeline, category, and significance classifier.
- Class CommandClassifier - Extracts primary verb, subcommand, pipeline verbs, category, and score.
  - splitPipeline(cls, command: str) -> List[str] - Split command into quote-aware pipeline and compound chain segments.
  - stripWrappers(cls, tokens: Sequence[str]) -> Tuple[List[str], Dict[str, Any]] - Strip leading env assignments and wrapper prefixes from tokens.
  - extractVerbs(cls, command: str) -> List[str] - Extract normalized top-level verbs across all pipeline segments.
  - classify(cls, command: str) -> Dict[str, Any] - Classify a Bash command into verb, subcommand, pipeline, category, and score.

### qs/lib/python/mxy/qs/streams/bash/HistoryParser.py (650 lines, 24,545 bytes | Test: OK (qs/tests/python/mxy/qs/streams/bash/TestHistoryParser.py))

- Summary: O(1)-RAM named-terminal Bash history parser with pre-hash redaction.
- WMC Imports: mxy.qs (streams)
- Class HistoryParser - Streams multi-format named-terminal Bash logs into redacted records.
  - parseTimestamp(cls, raw_ts: Any, tz: str = DEFAULT_TZ) -> Dict[str, Any] - Parse MetaQS 15/22-char timestamp (optional Z) into UTC fields.
  - inferMeta(cls, path: str | Path, default_host: str = '', default_terminal: str = '', default_shell: str = '') -> Dict[str, str] - Infer host and exact-case shell from <host>/bash/<shell>.log.
  - parseSessionHeader(cls, line: str) -> Optional[Dict[str, Any]] - Parse metaqs.sh '# HOST: ... USER: ... PID: ... SHELL: ... DATE: ... PWD: ...' header.
  - parseMetaCommand(cls, line: str) -> Optional[Dict[str, Any]] - Parse one metaqs.sh '<ts>\x0cB\x0c<rc>\x0c<cmd>' command record header.
  - parseV2Line(cls, line: str) -> Optional[Dict[str, Any]] - Parse one MetaQS v2 JSONL line into a cmd or session event dict.
  - buildRecord(cls, command: str, timestamp_raw: Any = None, terminal: str = '', host: str = '', cwd: str = '', exit_code: Optional[int] = None, pid: Optional[int] = None, user: str = '', source_file: str = '', line_number: int = 0, format_kind: str = 'metaqs', shell: str = '', session_pid: Optional[int] = None, initial_pwd: str = '', tz: str = DEFAULT_TZ, dur_ms: Optional[int] = None, inside_emacs: str = '', ssh: str = '', ts_override: Optional[Mapping[str, Any]] = None) -> Dict[str, Any] - Redact command and pwd, classify verbs, and compute post-redaction SHA.
  - iterStream(cls, stream: TextIO, terminal: str = '', host: str = '', source_file: str = '', start_line: int = 1, default_ts: Any = None, shell: str = '', tz: str = DEFAULT_TZ, initial_session: Optional[Mapping[str, Any]] = None, stats_out: Optional[Dict[str, Any]] = None) -> Iterator[Dict[str, Any]] - Yield redacted metaqs.sh command records from a text stream in O(1) RAM.
  - iterFile(cls, file_path: str | Path, terminal: str = '', host: str = '', start_offset: int = 0, start_line: int = 1, shell: str = '', tz: str = DEFAULT_TZ, source_file: str = '', initial_session: Optional[Mapping[str, Any]] = None, stats_out: Optional[Dict[str, Any]] = None) -> Iterator[Dict[str, Any]] - Stream a plain or gzipped v1/v2 Bash log from start_offset in O(1) RAM.
  - iterText(cls, text: str, terminal: str = '', host: str = '', source_file: str = '<memory>', shell: str = '', tz: str = DEFAULT_TZ, initial_session: Optional[Mapping[str, Any]] = None) -> Iterator[Dict[str, Any]] - Yield redacted Bash command records from an in-memory log string.
  - discoverFiles(cls, sources: Sequence[str | Path], host_filter: str = '', shell_filter: str = '') -> List[Path] - Discover symlink-safe <host>/bash/<shell>.log files via HostLayout.

### qs/lib/python/mxy/qs/streams/bash/SecretRedactor.py (249 lines, 8,366 bytes | Test: OK (qs/tests/python/mxy/qs/streams/bash/TestSecretRedactor.py))

- Summary: Deterministic pre-persistence secret scrubber for Bash command history.
- Class SecretRedactor - Scrubs inline API keys, tokens, passwords, and secret env assignments.
  - redact(cls, text: str) -> Dict[str, Any] - Scrub inline secrets from text and return redacted text plus stats.
  - redactText(cls, text: str) -> str - Return deterministically redacted command text.
  - hasSecrets(cls, text: str) -> bool - Return True when text contains at least one scrubbable secret.
  - redactEnvMap(cls, env_map: Mapping[str, Any]) -> Dict[str, str] - Return a copy of env_map with sensitive keys or values redacted.

### qs/lib/python/mxy/qs/streams/bash/Tier1Store.py (243 lines, 9,164 bytes | Test: OK (qs/tests/python/mxy/qs/streams/bash/TestTier1Store.py))

- Summary: Tier-1 UTC-Month SeekablePackShard store and cursor watermarks for Bash.
- WMC Imports: mxy.qs (streams, takeout)
- Class Tier1Store(streams.BaseTier1Store) - Persists deduplicated redacted v1/v2 Bash records into UTC-Month shards.
  - ingestFile(self, file_path: str | Path, host: str = '', terminal: str = '', shell: str = '', tz: str = streams.HostLayout.DEFAULT_TZ, rel_key: str = '', force_rescan: bool = False, dry_run: bool = False, collect_records: bool = False, watermarks: Optional[Dict[str, Dict[str, Any]]] = None, progress: Any = None) -> Dict[str, Any] - Ingest one v1 or v2 Bash log with per-file cursor watermarks.
  - ingestSources(self, sources: Sequence[str | Path], host: str = '', terminal: str = '', shell: str = '', tz: str = streams.HostLayout.DEFAULT_TZ, force_rescan: bool = False, dry_run: bool = False, collect_records: bool = False, progress: Any = None) -> Dict[str, Any] - Discover and incrementally ingest per-host v1/v2 Bash logs.
  - stats(self, host: Optional[str] = None, shell: Optional[str] = None) -> Dict[str, Any] - Return pack-shard and watermark telemetry filtered by host/shell.

### qs/lib/python/mxy/qs/streams/bash/TimelineStore.py (601 lines, 24,778 bytes | Test: OK (qs/tests/python/mxy/qs/streams/bash/TestTimelineStore.py))

- Summary: Tier-2 Bash QsEvent (.pbl.gz and .jsonl) timeline, session, and search store.
- WMC Imports: mxy.qs (proto, streams)
- Class TimelineStore(streams.BaseTimelineStore) - Persists bash_command and bash_session QsEvents into Tier-2 daily ledgers.
  - __init__(self, paths: Any, scope: str = '', default_privacy_tier: str = 'private', day_ledger: Optional[Any] = None, gap_minutes: float = DEFAULT_GAP_MINUTES, day_format: str = streams.BaseTimelineStore.FMT_BOTH, clock_fn: Optional[Callable[[], str]] = None, *, host: str = '', account: str = '') -> None - Bind Paths, host/scope, DayLedgerAdapter, session gap, and format.
  - recordToEvent(cls, record: Mapping[str, Any], account: str = '', privacy_tier: str = 'private') -> Dict[str, Any] - Project one redacted Tier-1 v1/v2 Bash record into a QsEvent.
  - buildSessions(cls, events: Sequence[Mapping[str, Any]], gap_minutes: float = DEFAULT_GAP_MINUTES, account: str = '', privacy_tier: str = 'private') -> List[Dict[str, Any]] - Group bash_command events strictly per (host, shell) into sessions.
  - upsertRecords(self, records: Iterable[Mapping[str, Any]], gap_minutes: Optional[float] = None, day_format: Optional[str] = None, reset: bool = False) -> Dict[str, Any] - Deduplicate bash_command events, rebuild day sessions, and update index.
  - rebuildIndex(self) -> Dict[str, Any] - Scan all Tier-2 daily ledgers and atomically write index.json.
  - search(self, pattern: Optional[str] = None, terminal: Optional[str] = None, host: Optional[str] = None, verb: Optional[str] = None, category: Optional[str] = None, failed_only: bool = False, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, ignore_case: bool = True, limit: int = 50, shell: Optional[str] = None) -> Dict[str, Any] - Search bash_command events newest-first with regex and metadata filters.
  - stats(self, host: Optional[str] = None, shell: Optional[str] = None, terminal: Optional[str] = None) -> Dict[str, Any] - Return persisted index.json summary or host/shell-filtered stats.

### qs/lib/python/mxy/qs/streams/chrome/ChromeCli.py (382 lines, 16,442 bytes | Test: OK (qs/tests/python/mxy/qs/streams/chrome/TestChromeCli.py))

- Summary: Zero-CWD CLI (ingest, stats, search) for local Chrome History streams.
- WMC Imports: mxy.core (log), mxy.qs (takeout)
- Class ChromeCli - Implements qs_chrome.py {ingest,stats,search} with TextTable output.
  - formatIngest(cls, res: Mapping[str, Any]) -> str - Render <=80-column TextTable Chrome ingest summary and receipts.
  - formatStats(cls, audit: Mapping[str, Any]) -> str - Render <=80-column TextTable status for Chrome Tier-1 and Tier-2.
  - formatSearch(cls, res: Mapping[str, Any]) -> str - Render <=80-column TextTable for Chrome timeline search matches.
  - buildParser(cls) -> argparse.ArgumentParser - Build standalone ArgumentParser for qs/bin/qs_chrome.py.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register a nested chrome subcommand on a parent CLI parser.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute ChromeCli ingest, stats, or search subcommand.
  - main(cls, argv: Optional[Sequence[str]] = None, paths: Optional[Any] = None) -> int - Parse CLI arguments and dispatch ChromeCli with zero-CWD Paths.

### qs/lib/python/mxy/qs/streams/chrome/ChromeStream.py (395 lines, 16,584 bytes | Test: OK (qs/tests/python/mxy/qs/streams/chrome/TestChromeStream.py))

- Summary: Concrete mxy.qs.Stream for multi-profile qchrome form-feed history logs.
- Class ChromeStream(qs.Stream) - Orchestrates multi-profile Chrome Tier-1 shards and Tier-2 ledgers.
  - __init__(self, paths: Optional[Any] = None, profile: str = '', default_privacy_tier: str = 'private', idle_cap_sec: float = TimelineStore.DEFAULT_IDLE_CAP_SEC, gap_minutes: float = TimelineStore.DEFAULT_GAP_MINUTES, day_format: str = TimelineStore.FMT_BOTH, clock_fn: Optional[Callable[[], str]] = None, *, host: str = '', scope: str = '') -> None - Bind Paths, optional profile filter, dwell settings, and clock.
  - resolveProfile(self, profile: Optional[str] = None) -> str - Resolve explicit profile argument or bound default profile.
  - chromeRoot(self, explicit_root: Optional[str | Path] = None) -> Path - Return Tier-0 qs/data/raw/chrome root without creating directories.
  - discoverProfiles(self, profile_filter: Optional[str] = None, chrome_root: Optional[str | Path] = None) -> List[str] - Return sorted discovered raw and Tier-2 Chrome profile names.
  - interDir(self, account: Optional[str] = None) -> Path - Return Tier-2 qs/data/stream/chrome/<profile> root directory.
  - tier1Store(self) -> Tier1Store - Return a Tier1Store bound to qs/data/stream_cas/chrome.
  - timelineStore(self, profile: Optional[str] = None, idle_cap_sec: Optional[float] = None, gap_minutes: Optional[float] = None, day_format: Optional[str] = None) -> TimelineStore - Return a TimelineStore bound to profile and self.dayLedger(profile).
  - getRaw(self, **kwargs: Any) -> Dict[str, Any] - Discover and ingest symlinked qchrome log-*.txt dumps into Tier-1.
  - splitRaw(self, **kwargs: Any) -> Dict[str, Any] - Partition Tier-1 Chrome visits per profile into Tier-2 daily ledgers.
  - cleanRaw(self, **kwargs: Any) -> Dict[str, Any] - Audit Tier-1 pack shards and Tier-2 stats across Chrome profiles.
  - ingest(self, profile: Optional[str] = None, history_path: Optional[str | Path] = None, chrome_root: Optional[str | Path] = None, host: str = '', idle_cap_sec: Optional[float] = None, gap_minutes: Optional[float] = None, day_format: Optional[str] = None, force_rescan: bool = False, from_scratch: bool = False, dry_run: bool = False, progress: Any = None) -> Dict[str, Any] - Run single-pass multi-profile Tier-1 ingest and Tier-2 ledger build.

### qs/lib/python/mxy/qs/streams/chrome/DwellStitcher.py (604 lines, 23,421 bytes | Test: OK (qs/tests/python/mxy/qs/streams/chrome/TestDwellStitcher.py))

- Summary: Chrome visit dwell estimator, search extractor, and session stitcher.
- Class DwellStitcher - Computes native-first visit dwell, search rows, and browsing sessions.
  - dedupVisits(cls, records: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]] - Deduplicate by (profile, utc_ms, scrubbed_url) and sort per profile.
  - collapseAuthChains(cls, records: Iterable[Mapping[str, Any]], max_gap_ms: int = AUTH_CHAIN_WINDOW_MS) -> List[Dict[str, Any]] - Collapse identical-timestamp or sub-second Google auth redirect chains.
  - synthesizeVisits(cls, records: Iterable[Mapping[str, Any]], idle_cap_sec: float = DEFAULT_IDLE_CAP_SEC, auth_window_ms: int = AUTH_CHAIN_WINDOW_MS) -> List[Dict[str, Any]] - Synthesize per-profile chrome_visit events after dedup and auth collapse.
  - extractSearches(cls, visits: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]] - Extract normalized chrome_search rows from visits with query terms.
  - buildSessions(cls, visits: Sequence[Mapping[str, Any]], gap_minutes: float = DEFAULT_GAP_MINUTES) -> List[Dict[str, Any]] - Group chrome_visit records per profile into gap-stitched sessions.
  - stitchAll(cls, records: Iterable[Mapping[str, Any]], idle_cap_sec: float = DEFAULT_IDLE_CAP_SEC, gap_minutes: float = DEFAULT_GAP_MINUTES) -> Dict[str, List[Dict[str, Any]]] - Synthesize visits, searches, and gap-stitched sessions in one pass.
  - summarize(cls, visits: Sequence[Mapping[str, Any]], searches: Sequence[Mapping[str, Any]] = (), sessions: Sequence[Mapping[str, Any]] = (), top_n: int = 10) -> Dict[str, Any] - Aggregate dwell seconds, domain, query, auth-collapse, and profile stats.

### qs/lib/python/mxy/qs/streams/chrome/HistoryReader.py (748 lines, 29,920 bytes | Test: OK (qs/tests/python/mxy/qs/streams/chrome/TestHistoryReader.py))

- Summary: Safe temp-snapshot SQLite reader for local Chrome History profiles.
- Class HistoryReader - Reads Chrome profile History SQLite DBs via isolated temp snapshots.
  - validateProfile(cls, profile: Optional[str] = None) -> str - Validate a non-traversing Chrome profile name (default primary).
  - defaultChromeRoot(cls, paths: Any) -> Path - Return qs/data/raw/chrome path without creating directories.
  - discoverProfiles(cls, chrome_root: str | Path) -> List[str] - Return sorted profile directory names under chrome_root following symlinks.
  - discoverLogs(cls, chrome_root: str | Path, profile: Optional[str] = None) -> List[Dict[str, Any]] - Discover non-empty log-*.txt files across symlinked profile subdirs.
  - parseTimestamp(cls, raw_ts: Any) -> Dict[str, Any] - Parse explicit UTC <YYYYMMDDTHHMMSS.mmmZ> timestamp into ms fields.
  - dedupKey(cls, profile: Optional[str], utc_ms: int, scrubbed_url: str) -> Tuple[str, int, str] - Return canonical idempotent (profile, utc_ms, scrubbed_url) tuple.
  - parseLine(cls, raw_line: str, profile: Optional[str] = None, *, source_file: str = '') -> Optional[Dict[str, Any]] - Parse one 3-field form-feed (0x0c) qchrome history line into a visit.
  - iterLogFile(cls, log_path: str | Path, profile: Optional[str] = None, *, stats_out: Optional[Dict[str, Any]] = None, seen_keys: Optional[Set[Tuple[str, int, str]]] = None) -> Iterator[Dict[str, Any]] - Stream scrubbed visits from one qchrome form-feed log-*.txt file.
  - resolveHistoryPath(cls, paths: Any, profile: Optional[str] = None, explicit_history: Optional[str | Path] = None) -> Path - Resolve literal Chrome History file path following symlinks safely.
  - webkitToUtc(cls, webkit_us: Any) -> Dict[str, Any] - Convert Chrome WebKit microseconds since 1601-01-01 to UTC fields.
  - decodeTransition(cls, raw_transition: Any) -> Dict[str, Any] - Decode Chromium core transition mask and qualifier bitflags.
  - inspectSchema(cls, conn: sqlite3.Connection) -> Dict[str, Set[str]] - Inspect available Chromium History tables and columns via PRAGMA.
  - probeHistory(cls, history_path: str | Path) -> Dict[str, Any] - Snapshot and return max_visit_id, last_visit_time_us, and row count.
  - iterVisits(cls, history_path: str | Path, profile: Optional[str] = None, min_visit_id: int = 0, min_visit_time_us: int = 0, stats_out: Optional[Dict[str, Any]] = None) -> Iterator[Dict[str, Any]] - Yield scrubbed Chrome visits from qchrome form-feed logs or legacy DB.
  - readVisits(cls, history_path: str | Path, profile: Optional[str] = None, min_visit_id: int = 0, min_visit_time_us: int = 0, stats_out: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]] - Read all matching scrubbed Chrome visits into a list.

### qs/lib/python/mxy/qs/streams/chrome/Tier1Store.py (589 lines, 22,609 bytes | Test: OK (qs/tests/python/mxy/qs/streams/chrome/TestTier1Store.py))

- Summary: Tier-1 UTC-month SeekablePackShard store and profile watermarks for Chrome.
- WMC Imports: mxy.core (workspace), mxy.qs (takeout), mxy.qs.takeout (tier1)
- Class Tier1Store - Persists deduplicated scrubbed Chrome visits into UTC-month pack shards.
  - __init__(self, stream_cas_dir: str | Path, granularity: str = DEFAULT_GRANULARITY, max_shard_bytes: int = tier1.SeekablePackShard.DEFAULT_MAX_SHARD_BYTES, compress_level: int = 6, clock_fn: Optional[Callable[[], str]] = None) -> None - Bind stream_cas root, UTC-month SeekablePackShard, and UTC clock.
  - watermarksPath(self) -> Path - Return canonical watermarks.json path under stream_cas_dir.
  - fileSha256(cls, file_path: str | Path) -> str - Compute streaming SHA-256 hex digest of an immutable log file.
  - loadWatermarks(self) -> Dict[str, Dict[str, Any]] - Load legacy per-profile SQLite watermarks from watermarks.json.
  - saveWatermarks(self, watermarks: Mapping[str, Mapping[str, Any]]) -> Path - Persist per-profile watermarks atomically while keeping file watermarks.
  - loadFileWatermarks(self) -> Dict[str, Dict[str, Any]] - Load immutable log-*.txt file watermarks keyed by rel_path.
  - saveFileWatermarks(self, file_wm: Mapping[str, Mapping[str, Any]]) -> Path - Persist immutable log-*.txt file watermarks atomically.
  - ingestLogs(self, chrome_root: str | Path, profile: Optional[str] = None, force_rescan: bool = False, dry_run: bool = False, collect_records: bool = False, progress: Any = None) -> Dict[str, Any] - Discover and incrementally ingest qchrome log-*.txt files into Tier-1.
  - hasSha(self, content_sha256: str) -> bool - Return True when content_sha256 is already stored in Tier-1 shards.
  - readBySha(self, content_sha256: str) -> Optional[Dict[str, Any]] - Read one scrubbed Chrome visit by content_sha256 in O(1) seek time.
  - iterRecords(self, wanted_shas: Optional[Set[str]] = None, profile: Optional[str] = None) -> Iterator[Dict[str, Any]] - Yield stored Tier-1 Chrome visits optionally filtered by profile.
  - ingestProfile(self, history_path: str | Path, profile: Optional[str] = None, force_rescan: bool = False, dry_run: bool = False, collect_records: bool = False, progress: Any = None) -> Dict[str, Any] - Incrementally ingest one Chrome profile History DB into Tier-1 CAS.
  - stats(self, profile: Optional[str] = None) -> Dict[str, Any] - Return UTC-month pack-shard and file/profile watermark stats.

### qs/lib/python/mxy/qs/streams/chrome/TimelineStore.py (678 lines, 28,037 bytes | Test: OK (qs/tests/python/mxy/qs/streams/chrome/TestTimelineStore.py))

- Summary: Tier-2 Chrome QsEvent (.pbl.gz and .jsonl) timeline, search, and index store.
- WMC Imports: mxy.core (workspace), mxy.qs (proto)
- Class TimelineStore - Persists Chrome visit, search, and session QsEvents under stream/chrome.
  - __init__(self, paths: Any, profile: str = HistoryReader.DEFAULT_PROFILE, default_privacy_tier: str = 'private', day_ledger: Optional[Any] = None, idle_cap_sec: float = DEFAULT_IDLE_CAP_SEC, gap_minutes: float = DEFAULT_GAP_MINUTES, day_format: str = FMT_BOTH, clock_fn: Optional[Callable[[], str]] = None) -> None - Bind Paths, validated profile, DayLedgerAdapter, and dwell settings.
  - daysDir(self) -> Path - Return Tier-2 days/ directory under store_root.
  - indexPath(self) -> Path - Return canonical Tier-2 index.json path under store_root.
  - visitToEvent(cls, visit: Mapping[str, Any], profile: str = HistoryReader.DEFAULT_PROFILE, privacy_tier: str = 'private') -> Dict[str, Any] - Project one stitched chrome_visit dict into a 17-field QsEvent.
  - searchToEvent(cls, search: Mapping[str, Any], profile: str = HistoryReader.DEFAULT_PROFILE, privacy_tier: str = 'private') -> Dict[str, Any] - Project one chrome_search dict into a duration-0 17-field QsEvent.
  - sessionToEvent(cls, sess: Mapping[str, Any], profile: str = HistoryReader.DEFAULT_PROFILE, privacy_tier: str = 'private') -> Dict[str, Any] - Project one gap-stitched chrome_session dict into a QsEvent.
  - loadIndex(self) -> Optional[Dict[str, Any]] - Load persisted Tier-2 index.json summary manifest or return None.
  - upsertRecords(self, records: Iterable[Mapping[str, Any]], idle_cap_sec: Optional[float] = None, gap_minutes: Optional[float] = None, day_format: Optional[str] = None, reset: bool = False) -> Dict[str, Any] - Stitch visits/searches/sessions, deduplicate by day, and update index.
  - rebuildIndex(self) -> Dict[str, Any] - Scan all Tier-2 daily ledgers and atomically write index.json.
  - search(self, pattern: Optional[str] = None, domain: Optional[str] = None, query: Optional[str] = None, kind: Optional[str] = None, transition: Optional[str] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, ignore_case: bool = True, limit: int = 50) -> Dict[str, Any] - Search Chrome Tier-2 events newest-first by domain, query, or regex.
  - stats(self) -> Dict[str, Any] - Return persisted index.json summary or rebuild from daily ledgers.

### qs/lib/python/mxy/qs/streams/chrome/UrlScrubber.py (270 lines, 8,764 bytes | Test: OK (qs/tests/python/mxy/qs/streams/chrome/TestUrlScrubber.py))

- Summary: Pre-hash URL credential, OAuth parameter, and search-query scrubber.
- Class UrlScrubber - Strips sensitive URL credentials and tokens while keeping search terms.
  - isSensitiveParam(cls, name: str) -> bool - Return True when query or fragment param name is sensitive.
  - isAuthRedirect(cls, url: str) -> bool - Return True when url is a Google accounts.google.com auth step.
  - normalizeDomain(cls, raw_url_or_host: str) -> str - Extract lowercase domain stripped of leading www. and ports.
  - extractSearch(cls, raw_url: str, keyword_term: str = '') -> Dict[str, str] - Extract genuine search query from keyword term or URL search params.
  - scrubUrl(cls, raw_url: str, keyword_term: str = '') -> Dict[str, Any] - Scrub credentials, sensitive params, and OAuth fragments from URL.

### qs/lib/python/mxy/qs/streams/dmarc/DmarcAlignmentAuditor.py (262 lines, 10,223 bytes | Test: OK (qs/tests/python/mxy/qs/streams/dmarc/TestDmarcAlignmentAuditor.py))

- Summary: DMARC SPF/DKIM spoof detector, readiness scorer, and DNS transition runbook.
- Class DmarcAlignmentAuditor - Scores 7-to-14-day DMARC alignment health and staged DNS readiness.
  - __init__(self, window_days: int = 14, min_quarantine_days: int = MIN_QUARANTINE_DAYS, min_reject_days: int = MIN_REJECT_DAYS, pass_threshold: float = PASS_RATE_THRESHOLD, allowed_senders: Optional[Sequence[str]] = None) -> None - Configure audit window, readiness day floors, and allowed senders.
  - dnsChecklist(cls, domain: str, verdict: str, current_policy: str = 'none') -> List[str] - Build human-gated Squarespace DNS and subdomain isolation checklist.
  - auditDomain(self, domain: str, reports: Sequence[Mapping[str, Any]], now_epoch: Optional[int] = None) -> Dict[str, Any] - Audit one domain's DMARC reports for spoofs and policy readiness.
  - auditReports(self, reports: Sequence[Mapping[str, Any]], domains: Optional[Sequence[str]] = None, now_epoch: Optional[int] = None) -> Dict[str, Any] - Group reports by domain and return multi-domain audit summary.

### qs/lib/python/mxy/qs/streams/dmarc/DmarcCli.py (390 lines, 15,792 bytes | Test: OK (qs/tests/python/mxy/qs/streams/dmarc/TestDmarcCli.py))

- Summary: Companion CLI for DMARC aggregate ingestion, spoof audit, and stats.
- WMC Imports: mxy.core (log), mxy.qs (streams)
- Class DmarcCli(streams.BaseStreamCli) - CLI handler for ingesting DMARC reports, auditing spoofs, and stats.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register the dmarc subcommand and its ingest/audit/stats actions.
  - formatIngest(cls, payload: Mapping[str, Any]) -> str - Render <=80-column DMARC ingest summary table with Output receipts.
  - formatAudit(cls, payload: Mapping[str, Any]) -> str - Render <=80-column DMARC audit table, spoof alerts, and DNS checklist.
  - formatStats(cls, payload: Mapping[str, Any]) -> str - Render <=80-column DMARC Tier-1 and Tier-2 telemetry summary.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Dispatch dmarc ingest, audit, or stats sub-action.
  - main(cls, argv: Optional[Sequence[str]] = None) -> int - Run standalone DmarcCli parser for direct script invocation.

### qs/lib/python/mxy/qs/streams/dmarc/DmarcReportArchiver.py (559 lines, 20,534 bytes | Test: OK (qs/tests/python/mxy/qs/streams/dmarc/TestDmarcReportArchiver.py))

- Summary: CAS attachment deduplicator and Tier-1 shard archiver for DMARC reports.
- WMC Imports: mxy.core (archive, mail), mxy.qs (streams)
- Class DmarcReportArchiver(streams.BaseTier1Store) - Archives raw DMARC attachments in CAS and deduplicated reports in Tier-1.
  - __init__(self, stream_cas_dir: str | Path, cas_store: Optional[Any] = None, parser: Optional[DmarcXmlParser] = None, domains: Optional[Sequence[str]] = None, account: str = '', clock_fn: Optional[Callable[[], str]] = None) -> None - Bind Tier-1 shard root, CasArchiveStore, parser, and domain filter.
  - extractMimeAttachments(cls, msg: Message, source_label: str = '') -> List[Tuple[str, bytes]] - Extract supported DMARC attachment payloads from an email Message.
  - extractPayloads(cls, fp: Path) -> List[Tuple[str, bytes]] - Read raw DMARC attachment (name, bytes) pairs from a local file.
  - ingestPayloads(self, payloads: Sequence[Tuple[str, bytes]], *, source_kind: str = 'dmarc_local', rel_path: str = '', domains: Optional[Sequence[str]] = None, account: str = '', dry_run: bool = False, collect_records: bool = False) -> Dict[str, Any] - Archive attachments in CAS, parse RFC 7489 XML, and store in Tier-1.
  - ingestImap(self, imap_client: Optional[Any] = None, *, fetch_fn: Optional[Callable[[], Iterable[bytes | Message | Tuple[str, bytes]]]] = None, imap_account: str = '', imap_mailbox: str = '', imap_query: str = '', imap_days: int = DEFAULT_IMAP_DAYS, imap_factory: Optional[Callable[[], Any]] = None, cred_path: Optional[str | Path] = None, home_dir: Optional[str | Path] = None, environ: Optional[Mapping[str, str]] = None, domains: Optional[Sequence[str]] = None, account: str = '', dry_run: bool = False, collect_records: bool = False) -> Dict[str, Any] - Ingest DMARC attachments from live read-only IMAP or injected seam.
  - loadReports(self, domain: Optional[str] = None) -> List[Dict[str, Any]] - Load all persisted Tier-1 DMARC reports, optionally by domain.

### qs/lib/python/mxy/qs/streams/dmarc/DmarcStream.py (331 lines, 13,081 bytes | Test: OK (qs/tests/python/mxy/qs/streams/dmarc/TestDmarcStream.py))

- Summary: Three-tier QS stream plugin for RFC 7489 DMARC aggregate reports.
- WMC Imports: mxy.core (archive, workspace), mxy.qs (proto)
- Class DmarcStream(qs.Stream) - Ingests DMARC rua reports into CAS, Tier-1 shards, and Tier-2 ledgers.
  - __init__(self, paths: Optional[Any] = None, account: str = DEFAULT_ACCOUNT, default_privacy_tier: str = 'private', *, defaultTier: Optional[str] = None, domains: Optional[Sequence[str]] = None, cas_store: Optional[Any] = None, clock_fn: Optional[Callable[[], str]] = None) -> None - Bind Paths, account scope, monitored domains, and optional CAS.
  - archiver(self, domains: Optional[Sequence[str]] = None) -> DmarcReportArchiver - Build a DmarcReportArchiver bound to this stream's CAS and shards.
  - getRaw(self, sources: Optional[Sequence[str | Path]] = None, imap_client: Optional[Any] = None, fetch_fn: Optional[Callable[[], Any]] = None, imap_account: str = '', imap_mailbox: str = '', imap_query: str = '', imap_days: int = DmarcReportArchiver.DEFAULT_IMAP_DAYS, imap_factory: Optional[Callable[[], Any]] = None, cred_path: Optional[str | Path] = None, domains: Optional[Sequence[str]] = None, force_rescan: bool = False, dry_run: bool = False, progress: Any = None, **kwargs: Any) -> Dict[str, Any] - Archive local and/or read-only IMAP DMARC attachments into CAS/T1.
  - splitRaw(self, account: Optional[str] = None, domains: Optional[Sequence[str]] = None, day_format: str = DEFAULT_DAY_FORMAT, from_scratch: bool = False, dry_run: bool = False, **kwargs: Any) -> Dict[str, Any] - Materialize Tier-1 DMARC reports into Tier-2 .pbl.gz daily ledgers.
  - cleanRaw(self, days: int = 14, domains: Optional[Sequence[str]] = None, allowed_senders: Optional[Sequence[str]] = None, now_epoch: Optional[int] = None, **kwargs: Any) -> Dict[str, Any] - Compute Tier-3 DMARC alignment and policy readiness rollups.

### qs/lib/python/mxy/qs/streams/dmarc/DmarcXmlParser.py (368 lines, 15,188 bytes | Test: OK (qs/tests/python/mxy/qs/streams/dmarc/TestDmarcXmlParser.py))

- Summary: Bounded RFC 7489 DMARC aggregate report parser for .xml, .xml.gz, and .zip.
- Class DmarcXmlParser - Parses RFC 7489 DMARC rua reports with size caps and XXE rejection.
  - __init__(self, max_bytes: int = MAX_XML_BYTES) -> None - Configure maximum uncompressed XML payload size in bytes.
  - isSupportedName(cls, filename: str) -> bool - Return True if filename ends with a supported DMARC extension.
  - dedupKey(cls, org_name: str, report_id: str, domain: str) -> str - Build canonical lowercase (org_name, report_id, domain) key.
  - unpackPayload(self, data: bytes, filename: str = '') -> List[Tuple[str, bytes]] - Unpack raw .xml, .xml.gz/.gz, or .zip bytes into XML payloads.
  - parseXml(self, xml_bytes: bytes, source_name: str = '') -> Dict[str, Any] - Validate and parse one uncompressed RFC 7489 XML feedback payload.
  - parseBytes(self, data: bytes, filename: str = '') -> List[Dict[str, Any]] - Unpack .xml/.xml.gz/.zip bytes and parse all DMARC reports.
  - parseFile(self, file_path: str | Path) -> List[Dict[str, Any]] - Read a local .xml, .xml.gz, .gz, or .zip file and parse reports.

### qs/lib/python/mxy/qs/streams/emacs/BufferScrubber.py (463 lines, 18,027 bytes | Test: OK (qs/tests/python/mxy/qs/streams/emacs/TestBufferScrubber.py))

- Summary: Pre-hash buffer/path scrubber and mode/project classifier for Emacs logs.
- WMC Imports: mxy.qs.streams (bash)
- Class BufferScrubber - Scrubs sensitive Emacs buffers/paths and classifies modes and projects.
  - scrubBuffer(cls, buffer_name: str) -> Dict[str, Any] - Scrub sensitive, temp-token, or secret-bearing Emacs buffer names.
  - scrubPath(cls, file_path: str) -> Dict[str, Any] - Scrub credential files, TRAMP passwords, and tokens from paths.
  - scrubCommand(cls, command: str) -> Dict[str, Any] - Scrub inline secrets and TRAMP credentials from Emacs commands.
  - scrubHeading(cls, heading: str, sensitive_context: bool = False) -> Dict[str, Any] - Scrub secrets from Org headings and mask headings of secret buffers.
  - scrubTramp(cls, tramp: Any) -> Dict[str, Any] - Scrub credentials and sensitive paths inside a v2 TRAMP metadata dict.
  - inferProject(cls, file_path: str = '', explicit_project: str = '', buffer_name: str = '', cwd: str = '') -> str - Infer a concise lowercase project slug from metadata, file, or cwd.
  - classifyMode(cls, major_mode: str = '', buffer_name: str = '', file_path: str = '', target_kind: str = '') -> Dict[str, Any] - Classify Emacs major_mode, target_kind, and buffer into category.
  - scrubEntry(cls, entry: Mapping[str, Any]) -> Dict[str, Any] - Scrub buffer, paths, command, TRAMP dict, and org_heading pre-hash.

### qs/lib/python/mxy/qs/streams/emacs/DwellSynthesizer.py (608 lines, 24,685 bytes | Test: OK (qs/tests/python/mxy/qs/streams/emacs/TestDwellSynthesizer.py))

- Summary: Bounded Emacs buffer-switch and command focus dwell state machine.
- Class DwellSynthesizer - Synthesizes non-overlapping bounded emacs_focus intervals and points.
  - dedupRecords(cls, records: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]] - Deduplicate and chronologically sort scrubbed Emacs log records.
  - clampIntervals(cls, events: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]] - Clamp overlapping same-host intervals monotonically per host.
  - synthesize(cls, records: Iterable[Mapping[str, Any]], idle_cap_sec: float = DEFAULT_IDLE_CAP_SEC) -> List[Dict[str, Any]] - Synthesize bounded, non-overlapping emacs_focus intervals and points.
  - summarizeDwell(cls, events: Sequence[Mapping[str, Any]], top_n: int = 10) -> Dict[str, Any] - Aggregate dwell seconds, edit_ticks, and host/project/mode rollups.

### qs/lib/python/mxy/qs/streams/emacs/EmacsCli.py (267 lines, 11,013 bytes | Test: OK (qs/tests/python/mxy/qs/streams/emacs/TestEmacsCli.py))

- Summary: Zero-CWD CLI subcommands (ingest, stats, search) for Emacs dwell logs.
- WMC Imports: mxy.core (log), mxy.qs (streams, takeout)
- Class EmacsCli(streams.BaseStreamCli) - Implements qs_takeout.py emacs {ingest,stats,search} with TextTable output.
  - formatIngest(cls, res: Mapping[str, Any]) -> str - Render <=80-column TextTable Emacs ingest summary and Output receipts.
  - formatStats(cls, audit: Mapping[str, Any]) -> str - Render <=80-column TextTable status for Emacs Tier-1 and Tier-2.
  - formatSearch(cls, res: Mapping[str, Any]) -> str - Render <=80-column TextTable for Emacs focus timeline search hits.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register zero-CWD emacs subcommand (ingest, stats, search) on CLI.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute qs_takeout.py emacs {ingest,stats,search} subcommands.

### qs/lib/python/mxy/qs/streams/emacs/EmacsLogReader.py (526 lines, 19,496 bytes | Test: OK (qs/tests/python/mxy/qs/streams/emacs/TestEmacsLogReader.py))

- Summary: O(1)-RAM multi-format Emacs buffer-switch and command log reader.
- WMC Imports: mxy.qs (streams)
- Class EmacsLogReader - Streams JSONL, TSV, pipe, and bracketed Emacs telemetry logs in O(1) RAM.
  - normEvent(cls, raw_event: Any) -> str - Normalize raw Emacs event labels into canonical event types.
  - parseTimestamp(cls, raw_ts: Any, tz: str = DEFAULT_TZ) -> Dict[str, Any] - Parse MetaQS local/UTC timestamp (with temp epoch/ISO fallback).
  - inferMeta(cls, path: str | Path, default_host: str = '', default_session: str = '') -> Dict[str, str] - Infer host from v1 emacs.log or v2 emacs/YYYY-MM.jsonl path.
  - parseV2Line(cls, line: str) -> Optional[Dict[str, Any]] - Parse one MetaQS v2 Emacs JSONL line into a raw entry dictionary.
  - parseLine(cls, line: str) -> Optional[Dict[str, Any]] - Auto-detect and parse one v2 JSONL or v1 0x0c Emacs telemetry line.
  - buildRecord(cls, raw: Mapping[str, Any], host: str = '', session_id: str = '', source_file: str = '', line_number: int = 0, tz: str = DEFAULT_TZ) -> Optional[Dict[str, Any]] - Scrub one parsed v1/v2 entry pre-hash and compute deterministic ID.
  - iterStream(cls, stream: TextIO, host: str = '', session_id: str = '', source_file: str = '', start_line: int = 1, tz: str = DEFAULT_TZ, stats_out: Optional[Dict[str, Any]] = None) -> Iterator[Dict[str, Any]] - Yield scrubbed Emacs log records from a text stream in O(1) RAM.
  - iterFile(cls, file_path: str | Path, host: str = '', session_id: str = '', start_offset: int = 0, start_line: int = 1, tz: str = DEFAULT_TZ, source_file: str = '', stats_out: Optional[Dict[str, Any]] = None) -> Iterator[Dict[str, Any]] - Stream a plain or gzipped v1/v2 Emacs log from start_offset in O(1) RAM.
  - iterText(cls, text: str, host: str = 'local', session_id: str = 'default', source_file: str = '<memory>', tz: str = DEFAULT_TZ) -> Iterator[Dict[str, Any]] - Yield scrubbed Emacs log records from an in-memory log string.
  - discoverFiles(cls, sources: Sequence[str | Path], host_filter: str = '') -> List[Path] - Discover symlink-safe <host>/emacs.log files via HostLayout.

### qs/lib/python/mxy/qs/streams/emacs/EmacsStream.py (200 lines, 7,421 bytes | Test: OK (qs/tests/python/mxy/qs/streams/emacs/TestEmacsStream.py))

- Summary: Concrete HostStream implementation for per-host MetaQS v1/v2 Emacs logs.
- WMC Imports: mxy.qs (streams)
- Class EmacsStream(streams.HostStream) - Orchestrates per-host Emacs Tier-1 pack shards and Tier-2 dwell timelines.
  - __init__(self, paths: Optional[Any] = None, host: str = '', default_privacy_tier: str = 'private', idle_cap_sec: float = TimelineStore.DEFAULT_IDLE_CAP_SEC, day_format: str = TimelineStore.DEFAULT_DAY_FORMAT, tz: str = streams.HostLayout.DEFAULT_TZ, environ: Optional[Mapping[str, str]] = None, clock_fn: Optional[Callable[[], str]] = None, *, scope: str = '') -> None - Bind Paths, optional host scope, idle cap, format, tz, and env.
  - tier1Store(self) -> Tier1Store - Return a Tier1Store bound to qs/data/stream_cas/emacs.
  - timelineStore(self, host: str = '', idle_cap_sec: Optional[float] = None, day_format: Optional[str] = None) -> TimelineStore - Return a TimelineStore bound to qs/data/stream/emacs/<host>/.
  - search(self, pattern: Optional[str] = None, project: Optional[str] = None, major_mode: Optional[str] = None, host: Optional[str] = None, category: Optional[str] = None, intervals_only: bool = False, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, ignore_case: bool = True, limit: int = 50) -> Dict[str, Any] - Search emacs_focus events newest-first across discovered host scopes.
  - ingest(self, sources: Optional[Sequence[Any]] = None, host: str = '', session_id: str = '', tz: Optional[str] = None, idle_cap_sec: Optional[float] = None, day_format: Optional[str] = None, force_rescan: bool = False, from_scratch: bool = False, dry_run: bool = False, progress: Any = None) -> Dict[str, Any] - Run single-pass Tier-1 pack-shard ingest and per-host Tier-2 update.

### qs/lib/python/mxy/qs/streams/emacs/Tier1Store.py (183 lines, 6,711 bytes | Test: OK (qs/tests/python/mxy/qs/streams/emacs/TestTier1Store.py))

- Summary: Tier-1 UTC-Month SeekablePackShard store and cursor watermarks for Emacs.
- WMC Imports: mxy.qs (streams, takeout)
- Class Tier1Store(streams.BaseTier1Store) - Persists deduplicated scrubbed v1/v2 Emacs records into UTC-Month shards.
  - ingestFile(self, file_path: str | Path, host: str = '', session_id: str = '', tz: str = streams.HostLayout.DEFAULT_TZ, rel_key: str = '', force_rescan: bool = False, dry_run: bool = False, collect_records: bool = False, watermarks: Optional[Dict[str, Dict[str, Any]]] = None, progress: Any = None) -> Dict[str, Any] - Ingest one v1 or v2 Emacs log with per-file cursor watermarks.
  - ingestSources(self, sources: Sequence[str | Path], host: str = '', session_id: str = '', tz: str = streams.HostLayout.DEFAULT_TZ, force_rescan: bool = False, dry_run: bool = False, collect_records: bool = False, progress: Any = None) -> Dict[str, Any] - Discover and incrementally ingest per-host v1/v2 Emacs logs.

### qs/lib/python/mxy/qs/streams/emacs/TimelineStore.py (385 lines, 16,377 bytes | Test: OK (qs/tests/python/mxy/qs/streams/emacs/TestTimelineStore.py))

- Summary: Tier-2 Emacs QsEvent (.pbl.gz and .jsonl) timeline, dwell, and search store.
- WMC Imports: mxy.qs (proto, streams)
- Class TimelineStore(streams.BaseTimelineStore) - Persists emacs_focus interval and point QsEvents into Tier-2 ledgers.
  - __init__(self, paths: Any, scope: str = '', default_privacy_tier: str = 'private', day_ledger: Optional[Any] = None, idle_cap_sec: float = DEFAULT_IDLE_CAP_SEC, day_format: str = streams.BaseTimelineStore.FMT_PBL_GZ, clock_fn: Optional[Callable[[], str]] = None, *, host: str = '', account: str = '') -> None - Bind Paths, host/scope, DayLedgerAdapter, idle cap, and ledger format.
  - focusToEvent(cls, focus: Mapping[str, Any], account: str = '', privacy_tier: str = 'private') -> Dict[str, Any] - Project one synthesized emacs_focus dict into a 17-field QsEvent.
  - upsertRecords(self, records: Iterable[Mapping[str, Any]], idle_cap_sec: Optional[float] = None, day_format: Optional[str] = None, reset: bool = False) -> Dict[str, Any] - Synthesize emacs_focus QsEvents, deduplicate by day, and update index.
  - rebuildIndex(self) -> Dict[str, Any] - Scan all Tier-2 daily ledgers and atomically write index.json.
  - search(self, pattern: Optional[str] = None, project: Optional[str] = None, major_mode: Optional[str] = None, host: Optional[str] = None, category: Optional[str] = None, intervals_only: bool = False, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, ignore_case: bool = True, limit: int = 50) -> Dict[str, Any] - Search emacs_focus events newest-first with regex and metadata filters.
  - stats(self, host: Optional[str] = None) -> Dict[str, Any] - Return persisted index.json summary or host-filtered ledger stats.

### qs/lib/python/mxy/qs/streams/food/FoodCli.py (264 lines, 10,840 bytes | Test: OK (qs/tests/python/mxy/qs/streams/food/TestFoodCli.py))

- Summary: Companion QS CLI for the decoupled MetaFood stream (ingest/stats/search).
- WMC Imports: mxy.core (log), mxy.qs (streams)
- Class FoodCli(streams.BaseStreamCli) - CLI handler for MetaFood JSONL ingest, Tier-1/2 stats, and search.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register the food subcommand family on a parent QS CLI parser.
  - buildParser(cls) -> argparse.ArgumentParser - Build standalone parser for qs/bin/qs_food.py.
  - formatIngest(cls, payload: Mapping[str, Any]) -> str - Render <=80-column summary table and receipts for food ingest.
  - formatStats(cls, payload: Mapping[str, Any]) -> str - Render <=80-column Tier-1 and per-scope Tier-2 food statistics.
  - formatSearch(cls, payload: Mapping[str, Any]) -> str - Render <=80-column TextTable of food Tier-2 regex search hits.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute parsed food ingest, stats, or search CLI subcommand.
  - main(cls, argv: Optional[Sequence[str]] = None, paths: Optional[Any] = None) -> int - Parse standalone qs_food arguments and execute the food CLI.

### qs/lib/python/mxy/qs/streams/food/FoodExportReader.py (270 lines, 10,061 bytes | Test: OK (qs/tests/python/mxy/qs/streams/food/TestFoodExportReader.py))

- Summary: Zero-coupling reader and validator for MetaFood JSONL export streams.
- Class FoodExportReader - Parses plain or gzipped MetaFood JSONL exports into normalized dicts.
  - normScope(cls, raw_scope: Optional[str]) -> str - Normalize an optional scope/account token into a safe slug.
  - toUtcIso(cls, date_ymd: str, time_hm: Optional[str] = None, tz: str = DEFAULT_TZ) -> Tuple[str, int] - Convert local date_ymd and HH:MM to UTC ISO-8601 and epoch ms.
  - parseLine(cls, raw_line: str, *, tz: str = DEFAULT_TZ, default_scope: str = DEFAULT_SCOPE, source_file: str = '', line_no: int = 0) -> Optional[Dict[str, Any]] - Validate and normalize one MetaFood JSONL export line.
  - readFromOffset(cls, file_path: str | Path, *, start_offset: int = 0, start_line: int = 1, tz: str = DEFAULT_TZ, scope_filter: str = '') -> Dict[str, Any] - Read JSONL or JSONL.GZ records from byte offset skipping bad lines.
  - readFile(cls, file_path: str | Path, *, tz: str = DEFAULT_TZ, scope_filter: str = '') -> List[Dict[str, Any]] - Read all validated MetaFood export records from file_path.
  - discoverFiles(cls, sources: Sequence[str | Path]) -> List[Path] - Discover sorted unique *.jsonl and *.jsonl.gz files across sources.

### qs/lib/python/mxy/qs/streams/food/FoodStream.py (207 lines, 7,614 bytes | Test: OK (qs/tests/python/mxy/qs/streams/food/TestFoodStream.py))

- Summary: Auto-discovered QS Stream plugin ingesting MetaFood JSONL exports.
- Class FoodStream(qs.Stream) - Three-tier QS Stream ingesting decoupled MetaFood JSONL exports.
  - __init__(self, paths: Optional[Any] = None, account: str = '', default_privacy_tier: str = 'private', *, scope: str = '', environ: Optional[Mapping[str, str]] = None, clock_fn: Optional[Callable[[], str]] = None) -> None - Bind Paths, default scope, env override, and optional UTC clock.
  - discoverSources(self, sources: Optional[Sequence[str | Path]] = None) -> List[Path] - Resolve explicit, env, qs/data/raw/food, or metafood export dirs.
  - tier1Store(self) -> Tier1Store - Return Tier1Store bound to qs/data/stream_cas/food/.
  - timelineStore(self, scope: Optional[str] = None, *, day_format: Optional[str] = None) -> TimelineStore - Return TimelineStore bound to qs/data/stream/food/{scope}/.
  - getRaw(self, **kwargs: Any) -> Dict[str, Any] - Ingest MetaFood JSONL exports into Tier-1 SeekablePackShard store.
  - splitRaw(self, **kwargs: Any) -> Dict[str, Any] - Project Tier-1 food records into per-scope Tier-2 QsEvent ledgers.
  - cleanRaw(self, **kwargs: Any) -> Dict[str, Any] - Report Tier-3 readiness summary across projected food scopes.
  - stats(self, scope: Optional[str] = None) -> Dict[str, Any] - Return combined Tier-1 shard and Tier-2 timeline stats for food.
  - search(self, pattern: str, *, scope: Optional[str] = None, since: Optional[str] = None, until: Optional[str] = None, case_sensitive: bool = False, limit: int = 50) -> List[Dict[str, Any]] - Search Tier-2 food daily ledgers across one or all scopes.

### qs/lib/python/mxy/qs/streams/food/Tier1Store.py (172 lines, 6,387 bytes | Test: OK (qs/tests/python/mxy/qs/streams/food/TestTier1Store.py))

- Summary: Tier-1 SeekablePackShard and cursor-watermark store for MetaFood exports.
- WMC Imports: mxy.qs (streams)
- Class Tier1Store(streams.BaseTier1Store) - Stores deduplicated MetaFood JSONL records in UTC-Month pack shards.
  - recordsByScope(self, scope: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]] - Group stored Tier-1 food records by normalized scope slug.
  - discoveredScopes(self) -> List[str] - Return sorted unique scope slugs present in Tier-1 shards.
  - stats(self, host: Optional[str] = None, scope: Optional[str] = None) -> Dict[str, Any] - Return pack-shard, scope, meal/day, and date-span telemetry.

### qs/lib/python/mxy/qs/streams/food/TimelineStore.py (230 lines, 9,175 bytes | Test: OK (qs/tests/python/mxy/qs/streams/food/TestTimelineStore.py))

- Summary: Tier-2 daily QsEvent ledger and index.json store for the QS food stream.
- WMC Imports: mxy.qs (proto, streams)
- Class TimelineStore(streams.BaseTimelineStore) - Projects Tier-1 MetaFood records into daily QsEvent ledgers and index.
  - recordToEvent(self, rec: Mapping[str, Any]) -> Dict[str, Any] - Convert one normalized Tier-1 food record into a canonical QsEvent.
  - upsertRecords(self, records: Sequence[Mapping[str, Any]], *, day_format: Optional[str] = None, rebuild_index: bool = True) -> Dict[str, Any] - Merge Tier-1 food records into daily QsEvent ledgers idempotently.
  - rebuildIndex(self) -> Dict[str, Any] - Scan Tier-2 daily ledgers and atomically persist index.json.
  - stats(self) -> Dict[str, Any] - Return cached index.json summary or rebuild from daily ledgers.
  - search(self, pattern: str, *, since: Optional[str] = None, until: Optional[str] = None, case_sensitive: bool = False, limit: int = 50) -> List[Dict[str, Any]] - Search food Tier-2 daily ledgers by regex across title and body.

### qs/lib/python/mxy/qs/streams/hostmon/EpisodeReader.py (387 lines, 14,434 bytes | Test: OK (qs/tests/python/mxy/qs/streams/hostmon/TestEpisodeReader.py))

- Summary: Decoupled JSONL/JSONL.GZ reader for distilled hostmon episode files.
- WMC Imports: mxy.qs (streams)
- Class EpisodeReader - Discovers and parses distilled hostmon episode JSONL files safely.
  - normHost(cls, raw_host: Any, fallback: str = DEFAULT_HOST) -> str - Normalize a raw host token into a safe lowercase slug.
  - inferHost(cls, file_path: str | Path, explicit_host: str = '') -> str - Infer host slug from explicit override or <host>/<YYYY-MM>/ path.
  - discoverFiles(cls, sources: Sequence[str | Path], host_filter: str = '') -> List[Path] - Discover sorted unique *.jsonl and *.jsonl.gz files across sources.
  - episodeId(cls, host: str, kind: str, ts: float, end_ts: float, title: str) -> str - Compute deterministic 24-hex episode_id matching hostmon schema.
  - contentSha(cls, record: Mapping[str, Any]) -> str - Compute canonical SHA-256 content digest for Tier-1 deduplication.
  - parseRecord(cls, raw: Mapping[str, Any], *, default_host: str = DEFAULT_HOST, tz: str = DEFAULT_TZ, source_file: str = '') -> Optional[Dict[str, Any]] - Validate and normalize one raw hostmon episode JSON object.
  - readFromOffset(cls, file_path: str | Path, *, start_offset: int = 0, start_line: int = 1, tz: str = DEFAULT_TZ, host: str = '', host_filter: str = '') -> Dict[str, Any] - Read and normalize episode JSONL lines from byte offset or gzip file.

### qs/lib/python/mxy/qs/streams/hostmon/HostmonCli.py (260 lines, 9,930 bytes | Test: OK (qs/tests/python/mxy/qs/streams/hostmon/TestHostmonCli.py))

- Summary: Companion QS CLI for the host-scoped hostmon episode stream.
- WMC Imports: mxy.core (log), mxy.qs (streams)
- Class HostmonCli(streams.BaseStreamCli) - CLI handler for hostmon episode ingest, Tier-1/2 stats, and search.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register the hostmon subcommand family on a parent QS CLI parser.
  - buildParser(cls) -> argparse.ArgumentParser - Build standalone parser for qs/bin/qs_hostmon.py.
  - formatIngest(cls, payload: Mapping[str, Any]) -> str - Render <=80-column summary table and receipts for hostmon ingest.
  - formatStats(cls, payload: Mapping[str, Any]) -> str - Render <=80-column Tier-1/Tier-2 telemetry table for hostmon.
  - formatSearch(cls, payload: Mapping[str, Any]) -> str - Render <=80-column TextTable of matching hostmon episodes.
  - runCli(cls, paths: Any, args: Any) -> int - Execute parsed hostmon ingest, stats, or search command.
  - main(cls, argv: Optional[Sequence[str]] = None, paths: Optional[qs.Paths] = None) -> int - Parse CLI arguments and run hostmon subcommand returning exit code.

### qs/lib/python/mxy/qs/streams/hostmon/HostmonStream.py (181 lines, 6,515 bytes | Test: OK (qs/tests/python/mxy/qs/streams/hostmon/TestHostmonStream.py))

- Summary: Concrete HostStream implementation for distilled hostmon episode JSONL files.
- WMC Imports: mxy.qs (streams)
- Class HostmonStream(streams.HostStream) - Orchestrates hostmon Tier-1 pack shards and Tier-2 QsEvent timelines.
  - __init__(self, paths: Optional[Any] = None, host: str = '', default_privacy_tier: str = 'private', day_format: str = DEFAULT_DAY_FORMAT, tz: str = DEFAULT_TZ, environ: Optional[Mapping[str, str]] = None, clock_fn: Optional[Callable[[], str]] = None, *, scope: str = '') -> None - Bind Paths, optional host scope, day format, timezone, env, and clock.
  - defaultSources(self) -> List[Path] - Resolve env override, raw/hostmon, or sibling node/data/episodes.
  - tier1Store(self) -> Tier1Store - Return Tier1Store bound to qs/data/stream_cas/hostmon.
  - timelineStore(self, host: str = '', day_format: Optional[str] = None) -> TimelineStore - Return TimelineStore bound to qs/data/stream/hostmon/<host>/.
  - search(self, pattern: Optional[str] = None, kind: Optional[str] = None, host: Optional[str] = None, min_duration: Optional[float] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, ignore_case: bool = True, limit: int = 50) -> Dict[str, Any] - Search hostmon QsEvents newest-first across discovered host scopes.

### qs/lib/python/mxy/qs/streams/hostmon/Tier1Store.py (166 lines, 6,248 bytes | Test: OK (qs/tests/python/mxy/qs/streams/hostmon/TestTier1Store.py))

- Summary: Tier-1 SeekablePackShard and cursor-watermark store for hostmon episodes.
- WMC Imports: mxy.qs (streams)
- Class Tier1Store(streams.BaseTier1Store) - Stores deduplicated hostmon episode JSONL rows in UTC-Month shards.
  - recordsByHost(self, host: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]] - Group stored Tier-1 hostmon episodes chronologically by host.
  - discoveredHosts(self) -> List[str] - Return sorted unique host slugs present in Tier-1 shards.
  - stats(self, host: Optional[str] = None) -> Dict[str, Any] - Return pack-shard, host, episode-kind, and date-span telemetry.

### qs/lib/python/mxy/qs/streams/hostmon/TimelineStore.py (423 lines, 17,126 bytes | Test: OK (qs/tests/python/mxy/qs/streams/hostmon/TestTimelineStore.py))

- Summary: Tier-2 hostmon QsEvent (.pbl.gz + .jsonl) timeline, index, and search store.
- WMC Imports: mxy.qs (proto, streams)
- Class TimelineStore(streams.BaseTimelineStore) - Persists hostmon episode QsEvents into per-host Tier-2 daily ledgers.
  - __init__(self, paths: Any, scope: str = '', default_privacy_tier: str = 'private', day_ledger: Optional[Any] = None, day_format: Optional[str] = None, clock_fn: Optional[Callable[[], str]] = None, *, host: str = '', account: str = '') -> None - Bind Paths, normalized host scope, DayLedgerAdapter, and format.
  - recordToEvent(cls, rec: Mapping[str, Any], account: str = '', privacy_tier: str = 'private') -> Dict[str, Any] - Project one hostmon episode record into a zero-residual QsEvent.
  - upsertRecords(self, records: Iterable[Mapping[str, Any]], day_format: Optional[str] = None, reset: bool = False) -> Dict[str, Any] - Project hostmon episodes into daily ledgers and atomic index.json.
  - rebuildIndex(self) -> Dict[str, Any] - Scan all Tier-2 daily ledgers and atomically persist index.json.
  - stats(self, host: Optional[str] = None) -> Dict[str, Any] - Return persisted index.json summary or host-filtered ledger stats.
  - search(self, pattern: Optional[str] = None, kind: Optional[str] = None, host: Optional[str] = None, min_duration: Optional[float] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, ignore_case: bool = True, limit: int = 50) -> Dict[str, Any] - Search hostmon Tier-2 ledgers newest-first with kind/duration filters.

### qs/lib/python/mxy/qs/streams/journal/JournalCli.py (229 lines, 9,923 bytes | Test: OK (qs/tests/python/mxy/qs/streams/journal/TestJournalCli.py))

- Summary: CLI handler for ingesting, inspecting, and searching Org journal streams.
- WMC Imports: mxy.core (log), mxy.qs (streams)
- Class JournalCli(streams.BaseStreamCli) - Subcommand CLI for mxy.qs.streams.journal with <=80-col output.
  - configureParser(cls, subparsers: Any) -> argparse.ArgumentParser - Attach journal subcommand tree onto parent QsCli subparsers.
  - buildParser(cls) -> argparse.ArgumentParser - Build standalone ArgumentParser for qs/bin/qs_journal.py.
  - formatIngest(cls, payload: Mapping[str, Any]) -> str - Format journal ingest pipeline result as <=80-col TextTable.
  - formatStats(cls, payload: Mapping[str, Any]) -> str - Format journal Tier-1 and Tier-2 summary stats as <=80-col table.
  - formatSearch(cls, payload: Mapping[str, Any]) -> str - Format journal search hits as <=80-column TextTable.
  - runCli(cls, paths: Any, args: Any) -> int - Execute parsed journal ingest, stats, or search command.
  - main(cls, argv: Optional[Sequence[str]] = None, paths: Optional[Any] = None) -> int - Standalone CLI entrypoint invoked by qs/bin/qs_journal.py.

### qs/lib/python/mxy/qs/streams/journal/JournalStream.py (212 lines, 7,602 bytes | Test: OK (qs/tests/python/mxy/qs/streams/journal/TestJournalStream.py))

- Summary: Auto-discovered QS Stream plugin ingesting Org-mode daily journals.
- Class JournalStream(qs.Stream) - Three-tier QS Stream ingesting daily-<year>.org journal files.
  - __init__(self, paths: Optional[Any] = None, account: str = '', default_privacy_tier: str = 'private', *, scope: str = '', environ: Optional[Mapping[str, str]] = None, clock_fn: Optional[Callable[[], str]] = None) -> None - Bind Paths, default account scope, env override, and optional clock.
  - discoverSources(self, sources: Optional[Sequence[str | Path]] = None) -> List[Path] - Resolve explicit paths, WMC_JOURNAL_DIR, or qs/data/raw/journal/.
  - tier1Store(self) -> Tier1Store - Return Tier1Store bound to qs/data/stream_cas/journal/.
  - timelineStore(self, scope: Optional[str] = None, *, day_format: Optional[str] = None) -> TimelineStore - Return TimelineStore bound to qs/data/stream/journal/{scope}/.
  - getRaw(self, **kwargs: Any) -> Dict[str, Any] - Ingest daily-*.org files into Tier-1 SeekablePackShard store.
  - splitRaw(self, **kwargs: Any) -> Dict[str, Any] - Project Tier-1 journal records into per-account Tier-2 ledgers.
  - cleanRaw(self, **kwargs: Any) -> Dict[str, Any] - Report Tier-3 readiness summary across projected journal accounts.
  - stats(self, scope: Optional[str] = None) -> Dict[str, Any] - Return combined Tier-1 shard and Tier-2 timeline stats for journal.
  - search(self, pattern: Optional[str] = None, *, scope: Optional[str] = None, since: Optional[str] = None, until: Optional[str] = None, case_sensitive: bool = False, limit: int = 50) -> List[Dict[str, Any]] - Search Tier-2 journal daily ledgers across one or all accounts.

### qs/lib/python/mxy/qs/streams/journal/OrgDayParser.py (339 lines, 12,211 bytes | Test: OK (qs/tests/python/mxy/qs/streams/journal/TestOrgDayParser.py))

- Summary: Parser converting Org-mode daily-<year>.org journals into QS records.
- WMC Imports: mxy.qs (proto, streams)
- Class OrgDayParser - Parses '* Days' sections of Org daily journals into structured records.
  - normScope(cls, raw: Optional[str]) -> str - Normalize an account/scope label to a safe non-empty token.
  - extractUrls(cls, *texts: str) -> List[str] - Extract deduplicated http(s) URLs in order across text fragments.
  - parseClockTime(cls, text: str) -> Tuple[Optional[Tuple[int, int]], int] - Parse optional leading clock time or range into ((h, m), dur_sec).
  - buildTimestamp(cls, date_ymd: str, clock_hm: Optional[Tuple[int, int]] = None, tz: str = DEFAULT_TZ) -> Tuple[int, str] - Resolve local date and optional (h, m) to (epoch_ms, utc_iso).
  - parseText(cls, text: str, *, account: str = '', subaccount: str = '', source_file: str = '', tz: str = DEFAULT_TZ) -> List[Dict[str, Any]] - Parse Org journal text starting at '* Days' into Tier-1 records.
  - parseFile(cls, file_path: str | Path, *, account: str = '', tz: str = DEFAULT_TZ) -> List[Dict[str, Any]] - Read and parse one daily-<year>.org file into Tier-1 records.

### qs/lib/python/mxy/qs/streams/journal/Tier1Store.py (170 lines, 6,281 bytes | Test: OK (qs/tests/python/mxy/qs/streams/journal/TestTier1Store.py))

- Summary: Tier-1 SeekablePackShard store for Org-mode daily journal files.
- WMC Imports: mxy.qs (streams)
- Class Tier1Store(streams.BaseTier1Store) - Ingests daily-<year>.org files into UTC-Month Tier-1 pack shards.
  - recordsByScope(self, scope: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]] - Group stored Tier-1 journal records by normalized account scope.
  - stats(self, scope: Optional[str] = None, host: Optional[str] = None) -> Dict[str, Any] - Return pack-shard, watermark, and account-scope telemetry.

### qs/lib/python/mxy/qs/streams/journal/TimelineStore.py (201 lines, 7,943 bytes | Test: OK (qs/tests/python/mxy/qs/streams/journal/TestTimelineStore.py))

- Summary: Tier-2 daily QsEvent ledger and index store for Org journal entries.
- WMC Imports: mxy.qs (proto, streams)
- Class TimelineStore(streams.BaseTimelineStore) - Projects journal Tier-1 records into per-day canonical QsEvent ledgers.
  - toQsEvent(self, record: Mapping[str, Any]) -> Dict[str, Any] - Convert one Tier-1 journal record into a 25-field canonical QsEvent.
  - upsertRecords(self, records: Sequence[Mapping[str, Any]], *, day_format: Optional[str] = None) -> Dict[str, Any] - Project and merge Tier-1 journal records into per-day QsEvent ledgers.
  - stats(self) -> Dict[str, Any] - Return Tier-2 journal ledger summary stats from index.json.
  - search(self, pattern: Optional[str] = None, *, since: Optional[str] = None, until: Optional[str] = None, case_sensitive: bool = False, limit: int = 50) -> List[Dict[str, Any]] - Search Tier-2 journal daily ledgers by optional regex and date window.

### qs/lib/python/mxy/qs/streams/vlc/PlaybackSynthesizer.py (515 lines, 20,501 bytes | Test: OK (qs/tests/python/mxy/qs/streams/vlc/TestPlaybackSynthesizer.py))

- Summary: Per-pid VLC playhead state machine and Tier-2 watch session synthesizer.
- Class PlaybackSynthesizer - Synthesizes vlc_watch_session intervals and vlc_action events per pid.
  - mergeIntervals(intervals: Sequence[Tuple[float, float]]) -> Tuple[List[Tuple[float, float]], float] - Merge overlapping [start, end] spans and return (merged, total_sec).
  - synthesize(cls, records: Iterable[Mapping[str, Any]], idle_cap_sec: float = DEFAULT_IDLE_CAP_SEC) -> List[Dict[str, Any]] - Synthesize vlc_watch_session and vlc_action dicts from Tier-1 records.
  - summarizeSessions(cls, events: Sequence[Mapping[str, Any]], top_n: int = 10) -> Dict[str, Any] - Compute dwell, coverage, seek, and top media/directory rollups.

### qs/lib/python/mxy/qs/streams/vlc/Tier1Store.py (255 lines, 9,280 bytes | Test: OK (qs/tests/python/mxy/qs/streams/vlc/TestTier1Store.py))

- Summary: Tier-1 UTC-Month SeekablePackShard store and cursor watermarks for VLC.
- WMC Imports: mxy.qs (streams, takeout)
- Class Tier1Store(streams.BaseTier1Store) - Persists deduplicated vlc.log records into UTC-Month pack shards.
  - watermarkKey(cls, host: str, filename: str = 'vlc.log') -> str - Return canonical <host>/<filename> Tier-1 watermark key.
  - ingestFile(self, file_path: str | Path, host: str = '', legacy_tz: str = DEFAULT_TZ, tz_overrides: Optional[Mapping[str, str]] = None, rel_key: str = '', force_rescan: bool = False, dry_run: bool = False, collect_records: bool = False, watermarks: Optional[Dict[str, Dict[str, Any]]] = None, progress: Any = None) -> Dict[str, Any] - Ingest one vlc.log[.gz] file with EOF-safe byte-offset watermarks.
  - ingestSources(self, sources: Sequence[str | Path], host: str = '', tz: str = '', legacy_tz: str = '', tz_overrides: Optional[Mapping[str, str]] = None, force_rescan: bool = False, dry_run: bool = False, collect_records: bool = False, progress: Any = None) -> Dict[str, Any] - Discover and incrementally ingest vlc.log[.gz] source paths.

### qs/lib/python/mxy/qs/streams/vlc/TimelineStore.py (480 lines, 19,744 bytes | Test: OK (qs/tests/python/mxy/qs/streams/vlc/TestTimelineStore.py))

- Summary: Tier-2 VLC QsEvent (.pbl.gz + .jsonl) timeline, session, and search store.
- WMC Imports: mxy.qs (proto, streams)
- Class TimelineStore(streams.BaseTimelineStore) - Persists vlc_watch_session and vlc_action QsEvents into Tier-2 days.
  - __init__(self, paths: Any, scope: str = '', default_privacy_tier: str = 'private', day_ledger: Optional[Any] = None, idle_cap_sec: float = DEFAULT_IDLE_CAP_SEC, day_format: str = DEFAULT_DAY_FORMAT, clock_fn: Optional[Callable[[], str]] = None, *, host: str = '', account: str = '') -> None - Bind Paths, default scope, DayLedgerAdapter, idle cap, and format.
  - recordToEvent(cls, rec: Mapping[str, Any], account: str = '', privacy_tier: str = 'private') -> Dict[str, Any] - Project one synthesized VLC session or action into a QsEvent.
  - upsertRecords(self, records: Iterable[Mapping[str, Any]], idle_cap_sec: Optional[float] = None, day_format: Optional[str] = None, reset: bool = False) -> Dict[str, Any] - Synthesize VLC QsEvents, update extended sessions, and write ledgers.
  - rebuildIndex(self) -> Dict[str, Any] - Scan all Tier-2 daily ledgers and atomically write index.json.
  - search(self, pattern: Optional[str] = None, media: Optional[str] = None, min_dwell: Optional[float] = None, event_kind: Optional[str] = None, host: Optional[str] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, ignore_case: bool = True, limit: int = 50) -> Dict[str, Any] - Search VLC sessions and actions newest-first with media/dwell filters.
  - stats(self, host: Optional[str] = None) -> Dict[str, Any] - Return persisted index.json summary or host-filtered ledger stats.

### qs/lib/python/mxy/qs/streams/vlc/VlcCli.py (364 lines, 15,081 bytes | Test: OK (qs/tests/python/mxy/qs/streams/vlc/TestVlcCli.py))

- Summary: Zero-CWD CLI subcommands (ingest, stats, search) for VLC playback logs.
- WMC Imports: mxy.core (log), mxy.qs (streams, takeout)
- Class VlcCli(streams.BaseStreamCli) - Implements qs_vlc.py {ingest,stats,search} with <=80-col TextTables.
  - parseTzOverrides(cls, raw_items: Optional[Sequence[str]]) -> Dict[str, str] - Parse repeatable YYYY-MM-DD=TZ CLI flags into a validated dict.
  - formatIngest(cls, res: Mapping[str, Any]) -> str - Render <=80-col TextTable VLC ingest summary and Output receipts.
  - formatStats(cls, audit: Mapping[str, Any]) -> str - Render <=80-col TextTable status for VLC Tier-1 and Tier-2.
  - formatSearch(cls, res: Mapping[str, Any]) -> str - Render <=80-col TextTable for VLC watch session and action hits.
  - buildParser(cls) -> argparse.ArgumentParser - Build standalone ArgumentParser for qs/bin/qs_vlc.py.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register nested vlc subcommand (ingest, stats, search) on a CLI.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute VLC CLI ingest, stats, or search subcommands.

### qs/lib/python/mxy/qs/streams/vlc/VlcLogReader.py (497 lines, 16,852 bytes | Test: OK (qs/tests/python/mxy/qs/streams/vlc/TestVlcLogReader.py))

- Summary: Wire-exact streaming parser for WMH Python VLC wrapper vlc.log files.
- WMC Imports: mxy.qs (streams)
- Class VlcLogReader - Parses vlc.log envelopes, dual UTC/local timestamps, and 5 templates.
  - parseTs(cls, raw_ts: Any, legacy_tz: str = DEFAULT_LEGACY_TZ, tz_overrides: Optional[Mapping[str, str]] = None) -> Dict[str, Any] - Parse YYYYMMDD.HHMMSS[Z] using UTC for Z or legacy_tz/overrides.
  - decodeMedia(cls, raw_url: str) -> Dict[str, Any] - Keep verbatim media_url while decoding file:/// path and media_dir.
  - parseAction(cls, raw_action: str) -> Dict[str, Any] - Classify and parse one action payload across all 5 wrapper forms.
  - parseLine(cls, line: str, host: str = DEFAULT_HOST, legacy_tz: str = DEFAULT_LEGACY_TZ, tz_overrides: Optional[Mapping[str, str]] = None, source_file: str = '', line_number: int = 0, seq: int = 0) -> Optional[Dict[str, Any]] - Parse one vlc.log line into a canonical Tier-1 record or None.
  - iterText(cls, text: str, host: str = DEFAULT_HOST, legacy_tz: str = DEFAULT_LEGACY_TZ, tz_overrides: Optional[Mapping[str, str]] = None, source_file: str = '', start_line: int = 1, stats_out: Optional[Dict[str, Any]] = None) -> Iterator[Dict[str, Any]] - Yield parsed Tier-1 records from in-memory vlc.log text.
  - iterFile(cls, file_path: str | Path, host: str = DEFAULT_HOST, start_offset: int = 0, start_line: int = 1, legacy_tz: str = DEFAULT_LEGACY_TZ, tz_overrides: Optional[Mapping[str, str]] = None, source_file: str = '', stats_out: Optional[Dict[str, Any]] = None) -> Iterator[Dict[str, Any]] - Stream vlc.log[.gz] from byte offset without advancing past partial EOF.
  - inferHost(cls, path: str | Path, default_host: str = '') -> str - Infer host scope from path or fall back to default_host/'default'.

### qs/lib/python/mxy/qs/streams/vlc/VlcStream.py (304 lines, 11,400 bytes | Test: OK (qs/tests/python/mxy/qs/streams/vlc/TestVlcStream.py))

- Summary: Concrete HostStream implementation for WMH Python VLC wrapper logs.
- WMC Imports: mxy.qs (streams)
- Class VlcStream(streams.HostStream) - Orchestrates VLC Tier-1 pack shards and Tier-2 watch session ledgers.
  - __init__(self, paths: Optional[Any] = None, host: str = '', default_privacy_tier: str = 'private', idle_cap_sec: float = TimelineStore.DEFAULT_IDLE_CAP_SEC, day_format: str = DEFAULT_DAY_FORMAT, tz: str = DEFAULT_TZ, environ: Optional[Mapping[str, str]] = None, clock_fn: Optional[Callable[[], str]] = None, *, scope: str = '', legacy_tz: str = '') -> None - Bind Paths, optional host scope, idle cap, format, legacy_tz, env.
  - defaultSources(self) -> List[Path] - Resolve ENV_LOG_DIR or qs/data/raw/vlc without creating directories.
  - tier1Store(self) -> Tier1Store - Return a Tier1Store bound to qs/data/stream_cas/vlc.
  - timelineStore(self, host: str = '', idle_cap_sec: Optional[float] = None, day_format: Optional[str] = None) -> TimelineStore - Return a TimelineStore bound to qs/data/stream/vlc/<host>/.
  - getRaw(self, **kwargs: Any) -> Dict[str, Any] - Ingest vlc.log[.gz] into Tier-1 shards honoring legacy_tz override.
  - search(self, pattern: Optional[str] = None, media: Optional[str] = None, min_dwell: Optional[float] = None, event_kind: Optional[str] = None, host: Optional[str] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, ignore_case: bool = True, limit: int = 50) -> Dict[str, Any] - Search VLC watch sessions and actions newest-first across scopes.
  - ingest(self, sources: Optional[Sequence[Any]] = None, host: str = '', tz: Optional[str] = None, legacy_tz: Optional[str] = None, tz_overrides: Optional[Mapping[str, str]] = None, idle_cap_sec: Optional[float] = None, day_format: Optional[str] = None, force_rescan: bool = False, from_scratch: bool = False, dry_run: bool = False, progress: Any = None) -> Dict[str, Any] - Run Tier-1 ingest and full-state Tier-2 re-synthesis on novel lines.

### qs/lib/python/mxy/qs/takeout/AcquisitionGuide.py (280 lines, 11,996 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/TestAcquisitionGuide.py))

- Summary: Concise and detailed (-V) acquisition checklists for qs get <stream>...
- Class AcquisitionGuide - Renders step-by-step data acquisition guides for Takeout and host streams.
  - renderOverview(cls, verbosity: int = 0) -> str - Render top-level qs get overview when no stream argument is passed.
  - renderGuide(cls, targets: Sequence[str] = (), *, verbosity: int = 0, account: Optional[str] = None) -> str - Render acquisition instructions for one or more stream or service names.

### qs/lib/python/mxy/qs/takeout/ActivityCell.py (536 lines, 19,626 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/TestActivityCell.py))

- Summary: Generic 4-child MDL outer-cell and structured JSON model for Takeout.
- Class _CellShimMeta(type) - Metaclass preserving bidirectional isinstance parity on shim classes.
- Class ActivityCell - Represents one parsed activity card across Takeout HTML and JSON.
  - __init__(self, header_title: str, body_html: str, right_cell_html: str = '', caption_html: str = '', products: Optional[Sequence[str]] = None, details_urls: Optional[Sequence[str]] = None, right_image_srcs: Optional[Sequence[str]] = None, cell_sha256: str = '', cell_index: int = 0, source_format: str = 'html', json_title: str = '', json_time: str = '', json_subtitles: Optional[Sequence[Mapping[str, Any]]] = None, json_attached_files: Optional[Sequence[str]] = None, json_safe_html_items: Optional[Sequence[str]] = None, activity_controls: Optional[Sequence[str]] = None) -> None - Initialize ActivityCell fields and deterministic cell_sha256.
  - htmlDigest(header_title: str, body_html: str, right_cell_html: str, caption_html: str) -> str - Compute 64-hex SHA-256 over the 4 canonical HTML cell payloads.
  - jsonDigest(header_title: str, json_title: str, json_time: str, json_subtitles: Sequence[Mapping[str, str]], json_attached_files: Sequence[str], json_safe_html_items: Sequence[str], products: Sequence[str], details_urls: Sequence[str], activity_controls: Sequence[str]) -> str - Compute deterministic 64-hex SHA-256 over MyActivity.json fields.
  - primaryUrl(self) -> Optional[str] - Return the primary Details URL or None when absent.
  - rightImgSrcs(self) -> List[str] - Return non-placeholder local image src paths from Child 3.
  - fromHtmlFragment(cls, fragment_html: str, cell_index: int = 0) -> 'ActivityCell' - Parse inner HTML following an outer-cell tag into ActivityCell.
  - fromJsonItem(cls, item: Mapping[str, Any], cell_index: int = 0) -> 'ActivityCell' - Hydrate ActivityCell directly from one MyActivity.json object.
  - toRecordDict(self) -> Dict[str, Any] - Serialize ActivityCell for deduplicated Tier-1 stream-CAS storage.
  - fromRecordDict(cls, raw: Mapping[str, Any], cell_index: int = 0) -> 'ActivityCell' - Hydrate ActivityCell from a serialized Tier-1 stream-CAS dict.

### qs/lib/python/mxy/qs/takeout/ArchiveImporter.py (675 lines, 26,464 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/TestArchiveImporter.py))

- Summary: Traversal-safe Google Takeout Downloads scanner, unpacker, and importer.
- WMC Imports: mxy.core (workspace), mxy.qs.takeout.gemini (catalog, store)
- Class ArchiveImporter - Scans Downloads for Takeout archives, extracts safely, and ingests.
  - __init__(self, paths: Optional[Any] = None, clock_fn: Optional[Callable[[], str]] = None, *, clockFn: Optional[Callable[[], str]] = None) -> None - Bind Paths and optional deterministic ISO-8601 UTC clock.
  - parseArchiveName(cls, filename: str) -> Optional[Dict[str, Any]] - Parse a takeout-YYYYMMDDTHHMMSSZ-*.tgz|.tar.gz|.zip leaf name.
  - discoverGroups(cls, downloads_dir: str | Path) -> List[Dict[str, Any]] - Scan downloads_dir for Takeout archives grouped by snapshot_id.
  - validateMemberPath(cls, dest_root: Path, raw_member_name: str) -> Path - Validate archive member path inside dest_root without traversal.
  - extractSafely(cls, archive_path: str | Path, dest_dir: str | Path, dry_run: bool = False) -> Dict[str, int] - Extract one .tgz, .tar.gz, or .zip archive into dest_dir safely.
  - resolveAccount(self, explicit_account: Optional[str] = None) -> str - Resolve explicit account or single discovered local QS account.
  - importDownloads(self, account: Optional[str] = None, downloads_dir: Optional[str | Path] = None, compact_activity: bool = True, remove_original_activity: Optional[bool] = None, remove_archives: bool = False, skip_ingested: bool = True, dry_run: bool = False, progress: Any = None) -> Dict[str, Any] - Unpack Downloads Takeout archives and run CAS + Tier-2 merge.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register zero-CWD import-downloads subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace, progress: Any = None) -> int - Execute import-downloads CLI subcommand and emit Output paths.

### qs/lib/python/mxy/qs/takeout/Attachment.py (319 lines, 11,420 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/TestAttachment.py))

- Summary: Google Takeout attachment model, -16hex token parser, and 4-step resolver.
- Class Attachment - Represents a file attached to or generated by a Takeout activity turn.
  - __init__(self, href: str, display_name: str = '', resolved_filename: str = '', logical_name: str = '', turn_token: str = '', dup_index: Optional[int] = None, role: str = 'prompt_attachment', sha256: str = '', md5: str = '', size_bytes: Optional[int] = None, canonical_ext: str = '', cas_rel_path: str = '') -> None - Initialize Attachment metadata and infer token or logical_name.
  - parseFilename(cls, raw_name: str) -> Dict[str, Any] - Extract stem, normalized stem, 16-hex token, dup index, and ext.
  - isArtifactName(cls, filename: str) -> bool - Return True iff filename carries a Takeout -16hex activity suffix.
  - buildNameIndex(cls, filenames: Iterable[str]) -> Dict[str, Any] - Index snapshot filenames for O(1) 4-step attachment resolution.
  - indexSnapshotDir(cls, snapshot_dir: Path) -> Dict[str, Any] - Scan snapshot_dir files and CAS symlinks into a lookup index.
  - resolveHref(cls, raw_href: str, dir_index: Mapping[str, Any], claimed_filenames: Optional[Set[str]] = None) -> Optional[str] - Resolve an HTML href/src to an on-disk filename via 4-step match.
  - applyCasResult(self, cas_result: Mapping[str, Any]) -> None - Populate sha256, md5, size_bytes, canonical_ext, and cas_rel_path.
  - toDict(self) -> Dict[str, Any] - Serialize attachment metadata to a JSON-compatible dictionary.
  - fromDict(cls, raw: Mapping[str, Any]) -> 'Attachment' - Hydrate Attachment from a parsed JSON dictionary.

### qs/lib/python/mxy/qs/takeout/ChromeAccountResolver.py (506 lines, 20,245 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/TestChromeAccountResolver.py))

- Summary: Resolves Google emails to Chrome profile directories and /u/N Takeout slots.
- WMC Imports: mxy.core (log)
- Class ChromeAccountResolver - Maps Google accounts across Chrome Local State, Preferences, and overrides.
  - __init__(self, paths: Optional[Any] = None, chrome_dir: Optional[str | Path] = None, config_path: Optional[str | Path] = None, environ: Optional[Mapping[str, str]] = None, platform_name: Optional[str] = None) -> None - Bind Paths, Chrome User Data root, and optional accounts.json seam.
  - takeoutUrl(cls, slot: int) -> str - Build canonical Google Takeout /u/{slot}/ URL for integer slot.
  - defaultChromeDir(cls, environ: Optional[Mapping[str, str]] = None, platform_name: Optional[str] = None) -> Path - Resolve OS-default Chrome User Data directory without Path.cwd().
  - defaultConfigPath(self) -> Path - Resolve git-isolated accounts.json path via env or METAXY_ROOT.
  - chromeDir(self) -> Path - Return resolved Chrome User Data directory.
  - configPath(self) -> Path - Return resolved optional accounts.json override path.
  - loadOverrides(self) -> Dict[str, Dict[str, Any]] - Load optional email-keyed account overrides from accounts.json.
  - discoverProfiles(self) -> List[Dict[str, Any]] - Inspect Local State and per-profile Preferences across Chrome.
  - listAccounts(self, include_all: bool = False) -> List[Dict[str, Any]] - List resolved Google accounts with Chrome profile and /u/{slot}/ URL.
  - resolveEmail(self, account: str) -> Dict[str, Any] - Resolve an email address or configured alias to its Chrome /u/N slot.
  - formatTable(cls, rows: Sequence[Mapping[str, Any]], max_width: int = 80, title: str = '[CHROME GOOGLE TAKEOUT ACCOUNTS]') -> str - Render <=80-column TextTable of Chrome profiles and /u/N slots.

### qs/lib/python/mxy/qs/takeout/HtmlConverter.py (425 lines, 15,650 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/TestHtmlConverter.py))

- Summary: Stdlib HTMLParser-backed HTML-to-Markdown converter for Google Takeout.
- Class _DomBuilder(html.parser.HTMLParser) - Lightweight HTML5-tolerant DOM tree builder for HTML fragments.
  - __init__(self) -> None - Initialize root container and parser element stack.
  - handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None - Push non-void opening HTML element onto active DOM stack.
  - handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None - Append self-closing HTML element to current parent children.
  - handle_endtag(self, tag: str) -> None - Unwind parser stack up to the nearest matching open tag.
  - handle_data(self, data: str) -> None - Coalesce consecutive character data into active parent children.
- Class HtmlConverter - Converts Google Takeout HTML fragments into CommonMark/GFM Markdown.
  - chooseCodeFence(cls, code_text: str) -> str - Return a backtick fence strictly longer than any inner run.
  - formatInlineCode(cls, text: str) -> str - Wrap inline code in single or multi-backtick spans safely.
  - htmlToMd(cls, raw_html: str) -> str - Convert a Takeout HTML fragment into normalized CommonMark/GFM.

### qs/lib/python/mxy/qs/takeout/HtmlReader.py (475 lines, 17,944 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/TestHtmlReader.py))

- Summary: O(1)-RAM streaming MyActivity.html parser and cell-CAS manifest compactor.
- WMC Imports: mxy.qs.takeout (tier1)
- Class HtmlReader - Streams 100MB+ MyActivity.html files and compacts cells to .jsonl.gz.
  - iterHtmlText(cls, html_text: str) -> Iterator[Any] - Yield ActivityCell records from an in-memory MyActivity HTML string.
  - iterHtmlFile(cls, html_path: str | Path, chunk_chars: int = DEFAULT_CHUNK_CHARS, progress: Any = None) -> Iterator[Any] - Stream MyActivity.html in O(1) RAM with optional progress updates.
  - loadCellMap(cls, cell_store_path: str | Path, wanted_hashes: Optional[Set[str]] = None) -> Dict[str, Dict[str, Any]] - Read unique cell dicts from Tier-1 pack shards or legacy cells.jsonl.gz.
  - readManifest(cls, manifest_path: str | Path) -> Dict[str, Any] - Load and validate a gzipped v1 or v2 MyActivity manifest payload.
  - iterManifest(cls, manifest_path: str | Path, stream_cas_dir: str | Path, progress: Any = None) -> Iterator[Any] - Replay ActivityCell instances in O(1) RAM via Tier-1 unit seeks.
  - iterActivityDir(cls, activity_dir: str | Path, stream_cas_dir: Optional[str | Path] = None, progress: Any = None) -> Iterator[Any] - Yield cells from MyActivity.json, MyActivity.html, or manifest.
  - compactToCas(cls, source_path: str | Path, stream_cas_dir: str | Path, manifest_path: Optional[str | Path] = None, account: str = '', snapshot_id: str = '', remove_original: bool = False, progress: Any = None, storage_mode: str = 'pack_shard', stream: str = qs.Paths.STREAM_GEMINI) -> Dict[str, Any] - Deduplicate MyActivity JSON or HTML cells into Tier-1 pack shards.
  - compactHtmlToCas(cls, html_path: str | Path, stream_cas_dir: str | Path, manifest_path: Optional[str | Path] = None, account: str = '', snapshot_id: str = '', remove_original: bool = False, progress: Any = None) -> Dict[str, Any] - Delegate HTML compaction to compactToCas for backward parity.

### qs/lib/python/mxy/qs/takeout/JsonReader.py (245 lines, 8,442 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/TestJsonReader.py))

- Summary: O(1)-RAM streaming MyActivity.json reader using quote-aware brace framing.
- Class JsonReader - Streams multi-hundred-MB MyActivity.json exports without json.load.
  - iterStream(cls, stream: TextIO, chunk_chars: int = DEFAULT_CHUNK_CHARS, progress: Any = None, stage_label: str = 'MyActivity.json') -> Iterator[Any] - Yield ActivityCell records from a UTF-8 stream in O(1) RAM.
  - iterFile(cls, json_path: str | Path, chunk_chars: int = DEFAULT_CHUNK_CHARS, progress: Any = None) -> Iterator[Any] - Stream MyActivity.json from disk in O(1) RAM.
  - iterText(cls, json_text: str, chunk_chars: int = DEFAULT_CHUNK_CHARS, progress: Any = None) -> Iterator[Any] - Yield ActivityCell records from an in-memory JSON array string.

### qs/lib/python/mxy/qs/takeout/ProgressReporter.py (506 lines, 18,116 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/TestProgressReporter.py))

- Summary: Bounded periodic progress telemetry for streaming Google Takeout imports.
- WMC Imports: mxy.core (log)
- Class ProgressReporter - Emits bounded entry-count or wall-clock progress updates during scans.
  - __init__(self, sink_fn: Optional[ProgressSink] = None, event_fn: Optional[ProgressEventCallback] = None, clock_fn: Optional[Callable[[], float]] = None, every_entries: int = DEFAULT_EVERY_ENTRIES, min_interval_sec: float = DEFAULT_MIN_INTERVAL_SEC, stage: str = 'scan') -> None - Bind line/event sinks, monotonic clock, and reporting thresholds.
  - forStderr(cls, stage: str = 'takeout', every_entries: int = DEFAULT_EVERY_ENTRIES, min_interval_sec: float = DEFAULT_MIN_INTERVAL_SEC, enabled: bool = True, stream: Optional[TextIO] = None, clock_fn: Optional[Callable[[], float]] = None) -> 'ProgressReporter' - Construct a flushed stderr or TextIO reporter when enabled.
  - forStdout(cls, stage: str = 'qs', every_entries: int = DEFAULT_EVERY_ENTRIES, min_interval_sec: float = DEFAULT_MIN_INTERVAL_SEC, enabled: bool = True, stream: Optional[TextIO] = None, clock_fn: Optional[Callable[[], float]] = None) -> 'ProgressReporter' - Construct a flushed stdout or TextIO reporter when enabled.
  - coerce(cls, progress: ProgressArg = None, use_scoped_default: bool = True) -> Optional['ProgressReporter'] - Resolve an explicit reporter, bool flag, callback, or scoped default.
  - scoped(cls, reporter: Optional['ProgressReporter']) -> Iterator[Optional['ProgressReporter']] - Bind reporter or None in a ContextVar scope for nested readers.
  - isEnabled(self) -> bool - Return True when a text sink or structured event callback is set.
  - reset(self, stage: Optional[str] = None) -> None - Reset counters and anchor start/last-emit timestamps for a pass.
  - snapshot(self, final: bool = False, stage: Optional[str] = None) -> Dict[str, Any] - Build a structured telemetry snapshot with rate and elapsed time.
  - formatLine(snap: Mapping[str, Any]) -> str - Format one concise zero-backtick progress line from a snapshot.
  - emitMessage(self, stage: str, detail: str) -> None - Emit an immediate milestone line when a text sink is active.
  - emitStep(self, stage: str, detail: str, current: Optional[int] = None, total: Optional[int] = None, every: int = 1) -> bool - Emit a <=80-column zero-backtick milestone at bounded [k/N] cadence.
  - subphase(self, label: str = '', silence_sec: float = DEFAULT_SUBPHASE_SILENCE_SEC) -> Iterator['ProgressReporter'] - Anchor a sub-phase timer that stays silent below silence_sec.
  - emitSubstep(self, detail: str = '', current: Optional[int] = None, total: Optional[int] = None, every: Optional[int] = None, silence_sec: Optional[float] = None) -> bool - Emit an indented <=80-col sub-phase heartbeat once >= silence_sec.
  - recordEntry(self, count: int = 1, is_novel: Optional[bool] = None, stage: Optional[str] = None) -> Optional[Dict[str, Any]] - Advance counters and emit progress when entry or time cadence hits.
  - finish(self, stage: Optional[str] = None) -> Optional[Dict[str, Any]] - Emit final summary update if unemitted entries remain active.
  - startTable(self, title: str, total: int, columns: Optional[Sequence[Any]] = None, every: Optional[int] = None, heartbeat_sec: float = 5.0, repeat_header_every: int = 40, json_mode: bool = False, eager_header: bool = True) -> Any - Create a section-local mxy.core.log.ProgressTable bound to this reporter.

### qs/lib/python/mxy/qs/takeout/StreamRouter.py (480 lines, 18,977 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/TestStreamRouter.py))

- Summary: Auto-detection and ingestion router for secondary Takeout and host streams.
- WMC Imports: mxy.qs.streams (bash, emacs), mxy.qs.takeout (chrome, contacts, gchat, gemini_cfg, gmail, myactivity)
- Class StreamRouter - Routes secondary Takeout snapshots and host stream CLI subcommands.
  - __init__(self, paths: Any) -> None - Bind qs.Paths resolver for secondary Takeout stream discovery.
  - registerHostClis(cls, sub: Any) -> List[Any] - Register host stream CLI subcommands (bash, emacs) on subparsers.
  - hostCliHandlers(cls) -> Dict[str, Any] - Return CLI subcommand name to runCli handler map for host streams.
  - ingestGmail(self, account: str, newly_unpacked: Set[str], remove_original: bool = True, skip_ingested: bool = True, dry_run: bool = False, progress: Any = None) -> Optional[Dict[str, Any]] - Auto-detect and ingest Takeout/Mail/*.mbox snapshots when present.
  - ingestGchat(self, account: str, newly_unpacked: Set[str], remove_original: bool = True, skip_ingested: bool = True, dry_run: bool = False, progress: Any = None) -> Optional[Dict[str, Any]] - Auto-detect and ingest Takeout/Google Chat/Groups/* when present.
  - ingestContacts(self, account: str, newly_unpacked: Set[str], remove_original: bool = True, skip_ingested: bool = True, dry_run: bool = False, progress: Any = None) -> Optional[Dict[str, Any]] - Auto-detect and ingest Takeout/Contacts/*.vcf snapshots when present.
  - ingestMyActivity(self, account: str, newly_unpacked: Set[str], remove_original: bool = True, skip_ingested: bool = True, dry_run: bool = False, progress: Any = None) -> Optional[Dict[str, Any]] - Auto-detect and ingest non-Gemini Takeout/My Activity sub-streams.
  - ingestChrome(self, account: str, newly_unpacked: Set[str], remove_original: bool = True, skip_ingested: bool = True, dry_run: bool = False, progress: Any = None) -> Optional[Dict[str, Any]] - Auto-detect and ingest Takeout/Chrome snapshots when present.
  - ingestGeminiConfig(self, account: str, newly_unpacked: Set[str], remove_original: bool = True, skip_ingested: bool = True, dry_run: bool = False, progress: Any = None) -> Optional[Dict[str, Any]] - Auto-detect and ingest Takeout/Gemini config snapshots when present.
  - ingestSecondary(self, account: str, newly_unpacked: Set[str], remove_original: bool = True, skip_ingested: bool = True, dry_run: bool = False, progress: Any = None) -> Dict[str, Any] - Run auto-detected Gmail, Gchat, Contacts, MyActivity, Chrome, GeminiCfg.
  - formatLines(cls, res: Mapping[str, Any]) -> List[str] - Render concise <=80-col summary lines for secondary Takeout streams.

### qs/lib/python/mxy/qs/takeout/TakeoutCatalog.py (239 lines, 15,302 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/TestTakeoutCatalog.py))

- Summary: Authoritative 60-service Google Takeout catalog and WMH priority tiers.
- WMC Imports: mxy.core (log)
- Class TakeoutCatalog - Encodes Google Takeout's 60 services, data-ids, folders, and tiers A..F.
  - allServices(cls) -> List[Dict[str, Any]] - Return copies of all 60 canonical Google Takeout service records.
  - byDataId(cls, data_id: str) -> Optional[Dict[str, Any]] - Lookup one Takeout service by exact case-insensitive data-id.
  - byFolder(cls, folder: str) -> Optional[Dict[str, Any]] - Match a Takeout/<Service> folder name (including alt_folders).
  - byStream(cls, stream: str) -> List[Dict[str, Any]] - Return all Takeout services mapped to a canonical QS stream slug.
  - byTier(cls, tier: str) -> List[Dict[str, Any]] - Return all Takeout services belonging to priority tier A..F.
  - activeServices(cls) -> List[Dict[str, Any]] - Return all 26 active sprint services across priority tiers A, B, C.
  - resolve(cls, token: str) -> List[Dict[str, Any]] - Resolve a data-id, stream slug, alias, folder, or service name.
  - tierSummary(cls) -> List[Dict[str, Any]] - Return per-tier service counts across priority tiers A..F.
  - formatTable(cls, services: Optional[Sequence[Mapping[str, Any]]] = None, max_width: int = 80, title: str = '[GOOGLE TAKEOUT CATALOG]') -> str - Render <=80-column TextTable listing services, data-ids, and tiers.

### qs/lib/python/mxy/qs/takeout/TakeoutExtractor.py (600 lines, 24,631 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/TestTakeoutExtractor.py))

- Summary: Multi-service Google Takeout Downloads unpacker and Tier-1 depositor.
- WMC Imports: mxy.core (archive, log, workspace), mxy.qs.takeout.gemini (catalog, store)
- Class TakeoutExtractor - Unpacks ~/Downloads Takeout archives across all 60 cataloged services.
  - __init__(self, paths: Optional[Any] = None, clock_fn: Optional[Callable[[], str]] = None, cas_store: Optional[Any] = None) -> None - Bind Paths, deterministic UTC clock, and CasArchiveStore.
  - resolveAccount(self, account: Optional[str] = None) -> str - Resolve explicit --account or single discovered local account.
  - classifyServices(cls, takeout_dir: Path) -> List[Dict[str, Any]] - Inspect Takeout/<Service>/ folders and match against TakeoutCatalog.
  - extractDownloads(self, account: Optional[str] = None, downloads_dir: Optional[str | Path] = None, *, services_filter: Optional[Sequence[str]] = None, ingest_active: bool = True, compact_activity: bool = True, remove_original: bool = True, remove_archives: bool = False, skip_ingested: bool = True, dry_run: bool = False, progress: Any = None) -> Dict[str, Any] - Unpack ~/Downloads Takeout archives and deposit Tier-1 artifacts.
  - formatSummary(cls, result: Mapping[str, Any], max_width: int = 80) -> str - Render <=80-column per-service TextTable summary and Output lines.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register standalone takeout-extract parser flags.
  - runCli(cls, paths: Any, args: argparse.Namespace, progress: Any = None) -> int - Execute TakeoutExtractor from CLI args and print summary or JSON.

### qs/lib/python/mxy/qs/takeout/TakeoutRequestPlanner.py (613 lines, 23,848 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/TestTakeoutRequestPlanner.py))

- Summary: Plans and launches authenticated Chrome /u/N Google Takeout requests.
- Class TakeoutRequestPlanner - Validates Takeout services, launches Chrome profiles, and drives DOM/CDP.
  - __init__(self, resolver: Optional[ChromeAccountResolver] = None, paths: Optional[Any] = None, popen_fn: Optional[Callable[..., Any]] = None, http_fn: Optional[Callable[[str, str, float], Any]] = None, ws_eval_fn: Optional[Callable[[str, str, float], Any]] = None, platform_name: Optional[str] = None, environ: Optional[Mapping[str, str]] = None) -> None - Bind ChromeAccountResolver and injectable browser/CDP seams.
  - parseServices(cls, specs: Sequence[str] | str) -> List[Dict[str, Any]] - Validate service slugs or tiers against TakeoutCatalog's 60 data-ids.
  - validateOptions(cls, fmt: str = 'tgz', max_size_gb: int = 50) -> Tuple[str, int] - Validate Takeout archive format (tgz|zip) and split size in GB.
  - buildSelectionJs(cls, data_ids: Sequence[str], fmt: str = 'tgz', max_size_gb: int = 50) -> str - Synthesize browser JS toggling Takeout checkboxes by data-id.
  - buildBookmarklet(cls, data_ids: Sequence[str], fmt: str = 'tgz', max_size_gb: int = 50) -> str - Build a one-click javascript:void(...) Takeout checkbox bookmarklet.
  - chromeCommand(self, profile_dir: str, url: str, cdp_port: Optional[int] = None) -> List[str] - Construct Chrome CLI argv targeting --profile-directory and url.
  - planRequest(self, account: str, services: Sequence[str] | str, fmt: str = 'tgz', max_size_gb: int = 50) -> Dict[str, Any] - Resolve Chrome /u/N account binding and build Takeout request plan.
  - openBrowser(self, plan: Mapping[str, Any], cdp_port: Optional[int] = None) -> Dict[str, Any] - Launch authenticated Chrome --profile-directory at takeout_url.
  - driveCdp(self, plan: Mapping[str, Any], cdp_port: int, timeout_sec: float = 5.0) -> Dict[str, Any] - Drive Takeout DOM checkbox selection via Chrome DevTools Protocol.
  - executeRequest(self, account: str, services: Sequence[str] | str, fmt: str = 'tgz', max_size_gb: int = 50, open_browser: bool = False, cdp_port: Optional[int] = None) -> Dict[str, Any] - Plan Takeout request and optionally launch Chrome and/or drive CDP.
  - formatReport(cls, result: Mapping[str, Any], include_js: bool = True, include_bookmarklet: bool = True) -> str - Render plain-text Takeout request summary and JS/bookmarklet steps.

### qs/lib/python/mxy/qs/takeout/chrome/BookmarksHtmlParser.py (301 lines, 10,595 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/chrome/TestBookmarksHtmlParser.py))

- Summary: O(1)-RAM streaming parser for Chrome Takeout Netscape Bookmarks.html.
- WMC Imports: mxy.qs (takeout), mxy.qs.streams (chrome)
- Class _NetscapeParser(HTMLParser) - Incremental HTMLParser tracking nested DL/H3 folders and A bookmarks.
  - __init__(self) -> None - Initialize folder stack and incremental bookmark queue.
  - handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None - Track folder headings, nested lists, and bookmark anchor tags.
  - handle_endtag(self, tag: str) -> None - Close folder headings, nested lists, and enqueue parsed anchors.
  - handle_data(self, data: str) -> None - Collect text content inside active H3 or A elements.
  - drain(self) -> List[Dict[str, Any]] - Return and clear all queued raw bookmark dicts.
- Class BookmarksHtmlParser - Streams Takeout/Chrome/Bookmarks.html in O(1) RAM with URL scrubbing.
  - findBookmarksFile(cls, chrome_dir: Path) -> Optional[Path] - Locate Bookmarks.html inside chrome_dir when present.
  - normTimestamp(cls, raw_sec: Any) -> Dict[str, Any] - Convert Netscape ADD_DATE Unix seconds into UTC timestamp fields.
  - normalizeItem(cls, raw: Mapping[str, Any], *, account: str = '', source_file: str = BOOKMARKS_FILE) -> Optional[Dict[str, Any]] - Scrub OAuth params and normalize one parsed bookmark dict.
  - iterStream(cls, stream: TextIO, *, account: str = '', source_file: str = BOOKMARKS_FILE, chunk_chars: int = DEFAULT_CHUNK_CHARS, progress: Any = None) -> Iterator[Dict[str, Any]] - Yield scrubbed bookmark records from a UTF-8 HTML stream in O(1) RAM.
  - iterText(cls, text: str, *, account: str = '', source_file: str = BOOKMARKS_FILE, chunk_chars: int = DEFAULT_CHUNK_CHARS, progress: Any = None) -> Iterator[Dict[str, Any]] - Yield scrubbed bookmark records from an in-memory HTML string.
  - iterFile(cls, bookmarks_path: str | Path, *, account: str = '', chunk_chars: int = DEFAULT_CHUNK_CHARS, progress: Any = None) -> Iterator[Dict[str, Any]] - Yield scrubbed bookmark records from Bookmarks.html on disk.

### qs/lib/python/mxy/qs/takeout/chrome/ChromeHistoryStreamer.py (404 lines, 14,118 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/chrome/TestChromeHistoryStreamer.py))

- Summary: O(1)-RAM streaming parser for Google Takeout Chrome History.json files.
- WMC Imports: mxy.qs (takeout), mxy.qs.streams (chrome)
- Class ChromeHistoryStreamer - Streams Takeout/Chrome/History.json in O(1) RAM with pre-hash scrubbing.
  - findHistoryFile(cls, chrome_dir: Path) -> Optional[Path] - Locate History.json or BrowserHistory.json inside chrome_dir.
  - normTimestamp(cls, raw_usec: Any) -> Dict[str, Any] - Convert Unix or WebKit microsecond timestamp into UTC fields.
  - normTransition(cls, raw_trans: Any) -> str - Normalize Chrome Takeout page_transition to a lowercase slug.
  - normalizeItem(cls, raw: Mapping[str, Any], *, account: str = '', source_file: str = 'History.json') -> Optional[Dict[str, Any]] - Scrub OAuth tokens and normalize one Takeout history dict.
  - iterStream(cls, stream: TextIO, *, account: str = '', source_file: str = 'History.json', chunk_chars: int = DEFAULT_CHUNK_CHARS, progress: Any = None) -> Iterator[Dict[str, Any]] - Yield scrubbed visit records from a UTF-8 History.json stream.
  - iterText(cls, text: str, *, account: str = '', source_file: str = 'History.json', chunk_chars: int = DEFAULT_CHUNK_CHARS, progress: Any = None) -> Iterator[Dict[str, Any]] - Yield scrubbed visit records from an in-memory JSON string.
  - iterFile(cls, history_path: str | Path, *, account: str = '', chunk_chars: int = DEFAULT_CHUNK_CHARS, progress: Any = None) -> Iterator[Dict[str, Any]] - Yield scrubbed visit records from History.json on disk in O(1) RAM.

### qs/lib/python/mxy/qs/takeout/chrome/ChromeMetaParser.py (366 lines, 12,606 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/chrome/TestChromeMetaParser.py))

- Summary: Bounded-memory parser and redactor for Chrome Takeout metadata JSON.
- WMC Imports: mxy.qs.streams (chrome)
- Class ChromeMetaParser - Parses Extensions.json and SyncSettings.json with pre-hash scrubbing.
  - findMetaFiles(cls, chrome_dir: Path) -> Dict[str, Optional[Path]] - Locate Extensions.json and SyncSettings.json inside chrome_dir.
  - isSensitiveKey(cls, key: str) -> bool - Return True when a preference or setting key may hold secrets.
  - scrubValue(cls, value: Any, key: str = '') -> Tuple[Any, int] - Recursively redact sensitive keys and scrub embedded URL values.
  - normExtension(cls, raw: Mapping[str, Any], *, account: str = '', source_file: str = EXTENSIONS_FILE) -> Optional[Dict[str, Any]] - Normalize one Extensions.json entry and scrub update_url.
  - normSetting(cls, section: str, raw: Any, *, account: str = '', source_file: str = SYNC_SETTINGS_FILE, setting_key: str = '') -> Optional[Dict[str, Any]] - Normalize and redact one SyncSettings.json entry before hashing.
  - iterExtensions(cls, stream: TextIO, *, account: str = '', source_file: str = EXTENSIONS_FILE) -> Iterator[Dict[str, Any]] - Yield normalized extension records from a JSON text stream.
  - iterSyncSettings(cls, stream: TextIO, *, account: str = '', source_file: str = SYNC_SETTINGS_FILE) -> Iterator[Dict[str, Any]] - Yield redacted SyncSettings records from a JSON text stream.
  - parseExtensions(cls, path: str | Path, *, account: str = '', max_bytes: int = DEFAULT_MAX_BYTES) -> List[Dict[str, Any]] - Parse Extensions.json on disk into normalized extension records.
  - parseSyncSettings(cls, path: str | Path, *, account: str = '', max_bytes: int = DEFAULT_MAX_BYTES) -> List[Dict[str, Any]] - Parse SyncSettings.json on disk into redacted setting records.

### qs/lib/python/mxy/qs/takeout/chrome/ChromeTakeoutCli.py (273 lines, 12,637 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/chrome/TestChromeTakeoutCli.py))

- Summary: Zero-CWD CLI for Google Takeout Chrome streaming ingest and inspection.
- Class ChromeTakeoutCli - Implements ingest, stats, search, bookmarks, and reconstruct commands.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register the chrome_takeout subcommand family on a parent parser.
  - buildParser(cls) -> argparse.ArgumentParser - Build a standalone zero-CWD parser for ChromeTakeoutCli.
  - formatIngest(cls, res: Mapping[str, Any]) -> str - Render <=80-column ingest summary and workspace-relative receipts.
  - formatStats(cls, audit: Mapping[str, Any]) -> str - Render <=80-column Tier-1 and Tier-2 Chrome Takeout statistics.
  - formatSearch(cls, res: Mapping[str, Any]) -> str - Render <=80-column search hits across web_visit and bookmark events.
  - formatBookmarks(cls, res: Mapping[str, Any]) -> str - Render <=80-column bookmark query table.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute a parsed ChromeTakeoutCli action and print text or JSON.
  - main(cls, argv: Optional[Sequence[str]] = None) -> int - Parse CLI arguments and dispatch ChromeTakeoutCli against qs.Paths.

### qs/lib/python/mxy/qs/takeout/chrome/ChromeTakeoutStream.py (365 lines, 14,700 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/chrome/TestChromeTakeoutStream.py))

- Summary: Concrete mxy.qs.Stream for Google Takeout Chrome history and bookmarks.
- Class ChromeTakeoutStream(qs.Stream) - Orchestrates Chrome Takeout Tier-1 shards, unification, and Tier-2.
  - __init__(self, paths: Optional[Any] = None, account: str = '', default_privacy_tier: str = 'private', day_format: str = TimelineStore.FMT_BOTH, tolerance_ms: int = VisitUnifier.DEFAULT_TOLERANCE_MS, clock_fn: Optional[Callable[[], str]] = None, *, scope: str = '') -> None - Bind Paths, optional account filter, unification tolerance, and clock.
  - tier1Store(self) -> Tier1Store - Return a Tier1Store bound to qs/data/stream_cas/chrome_takeout.
  - timelineStore(self, account: Optional[str] = None, day_format: Optional[str] = None) -> TimelineStore - Return a TimelineStore bound to account and its Tier-2 day ledger.
  - discoverSnapshots(self, account: Optional[str] = None, snapshot: Optional[str] = None) -> List[Dict[str, Any]] - Discover Takeout/Chrome directories across account snapshots.
  - getRaw(self, **kwargs: Any) -> Dict[str, Any] - Stream Takeout/Chrome monoliths into Tier-1 shards with optional prune.
  - splitRaw(self, **kwargs: Any) -> Dict[str, Any] - Unify Tier-1 Chrome visits with local Chrome and write Tier-2 ledgers.
  - cleanRaw(self, **kwargs: Any) -> Dict[str, Any] - Audit Tier-1 shard health and Tier-2 readiness across accounts.
  - ingest(self, **kwargs: Any) -> Dict[str, Any] - Execute full Takeout/Chrome getRaw -> splitRaw pipeline with receipts.
  - reconstruct(self, *, account: Optional[str] = None, snapshot: str = 'latest', output_dir: Optional[str | Path] = None, verify_only: bool = False) -> Dict[str, Any] - Verify or reconstruct Chrome Takeout files from a snapshot manifest.

### qs/lib/python/mxy/qs/takeout/chrome/Tier1Store.py (593 lines, 24,388 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/chrome/TestTier1Store.py))

- Summary: Tier-1 UTC-Month SeekablePackShard store and verified raw monolith pruner.
- WMC Imports: mxy.core (workspace), mxy.qs (takeout), mxy.qs.takeout (tier1)
- Class Tier1Store - Compacts Takeout/Chrome monoliths into UTC-Month shards with verification.
  - __init__(self, stream_cas_dir: str | Path, *, granularity: str = DEFAULT_GRANULARITY, max_shard_bytes: int = tier1.SeekablePackShard.DEFAULT_MAX_SHARD_BYTES, clock_fn: Optional[Callable[[], str]] = None) -> None - Bind stream_cas root, UTC-Month SeekablePackShard, and UTC clock.
  - manifestPathFor(cls, chrome_dir: str | Path) -> Path - Return canonical chrome.manifest.json.gz path inside chrome_dir.
  - discoverSources(cls, chrome_dir: str | Path) -> Dict[str, Optional[Path]] - Discover Takeout/Chrome history, bookmarks, extensions, and settings.
  - verifyManifest(self, manifest_path: str | Path, expected_count: Optional[int] = None) -> Dict[str, Any] - Read back every ordered SHA from pack shards and verify digests.
  - compactDir(self, chrome_dir: str | Path, *, account: str = '', snapshot_id: str = '', prune_raw: bool = False, dry_run: bool = False, progress: Any = None) -> Dict[str, Any] - Stream Takeout/Chrome monoliths to Tier-1 shards and prune if verified.
  - iterManifest(self, manifest_path: str | Path, *, record_kind: Optional[str] = None) -> Iterator[Dict[str, Any]] - Yield stored Tier-1 Chrome records in snapshot manifest order.
  - iterRecords(self, *, record_kind: Optional[str] = None, wanted_shas: Optional[Set[str]] = None) -> Iterator[Dict[str, Any]] - Yield stored Tier-1 records from pack shards with optional filters.
  - readBySha(self, content_sha256: str) -> Optional[Dict[str, Any]] - Return one stored Chrome Takeout record in O(1) seek time.
  - stats(self) -> Dict[str, Any] - Return SeekablePackShard record, shard, and compressed byte stats.
  - reconstructDir(self, manifest_path: str | Path, *, output_dir: Optional[str | Path] = None, verify_only: bool = False) -> Dict[str, Any] - Verify manifest parity and optionally rebuild Chrome Takeout files.

### qs/lib/python/mxy/qs/takeout/chrome/TimelineStore.py (695 lines, 28,554 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/chrome/TestTimelineStore.py))

- Summary: Tier-2 Chrome Takeout web_visit/bookmark QsEvent ledgers and rollups.
- WMC Imports: mxy.core (workspace), mxy.qs (proto)
- Class TimelineStore - Persists Chrome Takeout web_visit and bookmark QsEvents and metadata.
  - __init__(self, paths: Any, account: str = 'default', default_privacy_tier: str = 'private', day_ledger: Optional[Any] = None, day_format: str = FMT_BOTH, clock_fn: Optional[Callable[[], str]] = None) -> None - Bind Paths, account scope, DayLedgerAdapter, and UTC clock.
  - daysDir(self) -> Path - Return Tier-2 days/ directory under store_root.
  - indexPath(self) -> Path - Return canonical Tier-2 index.json path under store_root.
  - visitToEvent(cls, visit: Mapping[str, Any], account: str = 'default', privacy_tier: str = 'private') -> Dict[str, Any] - Project one unified Takeout visit dict into a 17-field QsEvent.
  - bookmarkToEvent(cls, bmk: Mapping[str, Any], account: str = 'default', privacy_tier: str = 'private') -> Dict[str, Any] - Project one normalized bookmark dict into a 17-field QsEvent.
  - buildFolderTree(cls, bookmarks: Sequence[Mapping[str, Any]]) -> Dict[str, Any] - Build deterministic nested folder tree from normalized bookmarks.
  - loadMeta(self, kind: str = 'bookmarks') -> Dict[str, Any] - Load bookmarks.json, extensions.json, or sync_settings.json if present.
  - upsertRecords(self, records: Iterable[Mapping[str, Any]], *, bookmarks: Optional[Iterable[Mapping[str, Any]]] = None, extensions: Optional[Iterable[Mapping[str, Any]]] = None, settings: Optional[Iterable[Mapping[str, Any]]] = None, day_format: Optional[str] = None, reset: bool = False) -> Dict[str, Any] - Upsert unified visits, bookmarks, extensions, and sync settings.
  - rebuildIndex(self) -> Dict[str, Any] - Scan Tier-2 daily ledgers and metadata stores to rebuild index.json.
  - stats(self) -> Dict[str, Any] - Return cached index.json rollup or rebuild it when absent.
  - search(self, *, pattern: str = '', domain: str = '', query: str = '', folder: str = '', kind: str = '', since: str = '', until: str = '', limit: int = 50) -> Dict[str, Any] - Search Tier-2 web_visit and bookmark ledgers by regex and facets.
  - searchBookmarks(self, *, folder: str = '', pattern: str = '', domain: str = '', limit: int = 100) -> Dict[str, Any] - Search structured bookmarks.json across dated and undated entries.

### qs/lib/python/mxy/qs/takeout/chrome/VisitUnifier.py (226 lines, 8,504 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/chrome/TestVisitUnifier.py))

- Summary: Unifies Takeout Chrome history visits with local Chrome SQLite and Tier-2.
- WMC Imports: mxy.qs (proto), mxy.qs.streams (chrome)
- Class VisitUnifier - Indexes local Chrome visits to deduplicate overlapping Takeout visits.
  - __init__(self, tolerance_ms: int = DEFAULT_TOLERANCE_MS) -> None - Initialize exact and bucketed local Chrome visit signature indexes.
  - count(self) -> int - Return number of unique indexed local (utc_ms, url) signatures.
  - addLocalVisit(self, utc_ms: int, url: str, source: str = 'local') -> bool - Scrub url and register one local Chrome visit signature.
  - loadTier2(self, paths: Any, profiles: Optional[Sequence[str]] = None) -> Dict[str, Any] - Index local chrome_visit events from qs/data/stream/chrome/*/days.
  - loadSqlite(self, history_path: str | Path, profile: str = 'sqlite') -> Dict[str, Any] - Copy local Chrome History SQLite DB to TempDir and index visits.
  - matchVisit(self, visit: Mapping[str, Any]) -> Optional[Dict[str, Any]] - Match one Takeout visit against indexed local Chrome signatures.
  - unifyVisits(self, visits: Iterable[Mapping[str, Any]], *, drop_duplicates: bool = False) -> Dict[str, Any] - Unify Takeout visits against local Chrome signatures without doubles.

### qs/lib/python/mxy/qs/takeout/contacts/ContactMerger.py (717 lines, 30,039 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/contacts/TestContactMerger.py))

- Summary: E.164 phone normalizer and lossless cross-snapshot contact union-merger.
- Class ContactMerger - Normalizes contact identifiers and union-merges vCards into persons.
  - normEmail(cls, raw: str) -> str - Trim, strip mailto prefix, and lowercase an email address.
  - normName(cls, raw: str) -> str - Normalize a display name for case-insensitive equality matching.
  - normPhone(cls, raw: str, default_cc: str = DEFAULT_COUNTRY_CODE) -> Dict[str, str] - Normalize a raw phone string to canonical E.164 while keeping raw.
  - personId(cls, record: Mapping[str, Any]) -> str - Compute stable canonical person_id anchored to primary identifiers.
  - fromCard(cls, card: Mapping[str, Any], *, default_cc: str = DEFAULT_COUNTRY_CODE, seen_at: str = '', snapshot_id: str = '', photo_refs: Optional[Sequence[Mapping[str, Any]]] = None, label: str = '') -> Dict[str, Any] - Convert one parsed VcardParser card into a canonical person record.
  - mergePair(cls, base: Mapping[str, Any], incoming: Mapping[str, Any]) -> Dict[str, Any] - Losslessly union-merge two canonical person records into one.
  - mergeAll(cls, cards: Sequence[Mapping[str, Any]], *, existing: Optional[Sequence[Mapping[str, Any]]] = None, default_cc: str = DEFAULT_COUNTRY_CODE, seen_at: str = '', snapshot_id: str = '') -> List[Dict[str, Any]] - Union-merge parsed cards with optional existing persons deterministically.

### qs/lib/python/mxy/qs/takeout/contacts/ContactsCli.py (310 lines, 16,088 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/contacts/TestContactsCli.py))

- Summary: Zero-CWD CLI subcommands (ingest, stats, lookup, search, reconstruct).
- WMC Imports: mxy.qs (streams, takeout)
- Class ContactsCli(streams.BaseStreamCli) - Implements qs contacts {ingest,stats,lookup,search,reconstruct} CLI.
  - formatIngest(cls, res: Mapping[str, Any]) -> str - Render <=80-column TextTable Contacts ingest summary and receipts.
  - formatStats(cls, audit: Mapping[str, Any]) -> str - Render <=80-column TextTable status for Contacts Tier-1 and Tier-2.
  - formatLookup(cls, res: Mapping[str, Any]) -> str - Render <=80-column TextTable for one Contacts lookup result.
  - formatSearch(cls, res: Mapping[str, Any]) -> str - Render <=80-column TextTable listing regex Contacts search matches.
  - formatReconstruct(cls, res: Mapping[str, Any]) -> str - Render <=80-column TextTable for Contacts tree or .vcf rebuild.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register zero-CWD contacts subcommands on the parent CLI parser.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute parsed contacts {ingest,stats,lookup,search,reconstruct} CLI.

### qs/lib/python/mxy/qs/takeout/contacts/ContactsStream.py (527 lines, 21,500 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/contacts/TestContactsStream.py))

- Summary: Concrete qs.Stream plugin for Google Takeout Contacts vCard archives.
- WMC Imports: mxy.core (archive), mxy.qs (takeout), mxy.qs.takeout (tier1)
- Class ContactsStream(qs.Stream) - Orchestrates Contacts Tier-1 pack shards, photo CAS, and PersonDirectory.
  - __init__(self, paths: Optional[Any] = None, account: str = '', default_privacy_tier: str = 'private', default_cc: str = ContactMerger.DEFAULT_COUNTRY_CODE, cas_store: Optional[Any] = None, granularity: str = Tier1Store.DEFAULT_GRANULARITY) -> None - Bind Paths, optional account scope, country code, and Tier-1 options.
  - tier1Store(self) -> Tier1Store - Return a Tier1Store bound to stream_cas/contacts and CasArchiveStore.
  - personDirectory(self, account: Optional[str] = None) -> PersonDirectory - Return a PersonDirectory bound to account and self.dayLedger.
  - discoverTargets(self, account: Optional[str] = None, snapshot_ids: Optional[Sequence[str]] = None) -> List[Dict[str, Any]] - Discover Takeout/Contacts multi-label trees and compacted manifests.
  - getRaw(self, account: Optional[str] = None, snapshot_ids: Optional[Sequence[str]] = None, remove_original: bool = False, dry_run: bool = False, progress: Any = None, **kwargs: Any) -> Dict[str, Any] - Compact Takeout/Contacts trees into Tier-1 shards and sidecar CAS.
  - splitRaw(self, account: Optional[str] = None, snapshot_ids: Optional[Sequence[str]] = None, write_ledger: bool = True, reset: bool = False, from_scratch: bool = False, dry_run: bool = False, **kwargs: Any) -> Dict[str, Any] - Union-merge Tier-1 contacts into Tier-2 PersonDirectory and days/.
  - cleanRaw(self, account: Optional[str] = None, **kwargs: Any) -> Dict[str, Any] - Audit Tier-1 shard health and Tier-2 PersonDirectory readiness.
  - ingest(self, account: Optional[str] = None, snapshot_ids: Optional[Sequence[str]] = None, remove_original: bool = False, skip_ingested: bool = True, write_ledger: bool = True, from_scratch: bool = False, dry_run: bool = False, progress: Any = None, **kwargs: Any) -> Dict[str, Any] - Run single-pass Tier-1 compaction and Tier-2 PersonDirectory merge.
  - reconstruct(self, account: Optional[str] = None, snapshot_id: str = 'latest', output_path: Optional[str | Path] = None, output_dir: Optional[str | Path] = None, verify_only: bool = False) -> Dict[str, Any] - Reconstruct or verify a snapshot's Contacts tree or .vcf archive.

### qs/lib/python/mxy/qs/takeout/contacts/PersonDirectory.py (564 lines, 21,948 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/contacts/TestPersonDirectory.py))

- Summary: Tier-2 canonical PersonDirectory store, reverse index, and .pbl.gz ledger.
- WMC Imports: mxy.core (workspace), mxy.qs (proto)
- Class PersonDirectory - Manages Tier-2 contacts persons, email/E.164 lookup maps, and days/.
  - __init__(self, paths: Any, account: str, default_privacy_tier: str = 'private', day_ledger: Optional[Any] = None, default_cc: str = ContactMerger.DEFAULT_COUNTRY_CODE, clock_fn: Optional[Callable[[], str]] = None) -> None - Bind Paths, account scope, privacy tier, and DayLedgerAdapter.
  - personsPath(self) -> Path - Return canonical persons.json path under store_root.
  - dirIndexPath(self) -> Path - Return canonical directory_index.json path under store_root.
  - indexPath(self) -> Path - Return canonical Tier-2 index.json summary path under store_root.
  - loadPersons(self) -> Dict[str, Dict[str, Any]] - Load persisted person_id -> person mapping from persons.json.
  - loadDirIndex(self) -> Dict[str, Any] - Load reverse email, E.164 phone, UID, name, and label lookup maps.
  - lookupPerson(self, person_id: str) -> Optional[Dict[str, Any]] - Return canonical person record for person_id or None.
  - lookupEmail(self, email: str) -> Optional[Dict[str, Any]] - Resolve a raw or normalized email address to its canonical person.
  - lookupPhone(self, phone: str, default_cc: Optional[str] = None) -> Optional[Dict[str, Any]] - Resolve a raw or E.164 phone number to its canonical person.
  - search(self, pattern: str, *, case_sensitive: bool = False, limit: int = 50) -> List[Dict[str, Any]] - Search canonical persons by regex across names, emails, phones, org.
  - personToEvent(cls, person: Mapping[str, Any], *, account: str = '', privacy_tier: str = 'private', fallback_ts: str = '') -> Optional[Dict[str, Any]] - Project a dated person REV or snapshot milestone into a QsEvent.
  - upsertContacts(self, cards: Sequence[Mapping[str, Any]], *, snapshot_id: str = '', seen_at: str = '', write_ledger: bool = True, reset: bool = False) -> Dict[str, Any] - Union-merge contacts into persons.json, directory_index.json, and days.
  - stats(self) -> Dict[str, Any] - Return persisted Tier-2 PersonDirectory counts and snapshot metadata.

### qs/lib/python/mxy/qs/takeout/contacts/SidecarArchiver.py (525 lines, 20,371 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/contacts/TestSidecarArchiver.py))

- Summary: CAS sidecar archiver, relative symlink manager, and stem linker.
- Class SidecarArchiver - Archives loose Takeout Contacts sidecar photos into CAS symlinks.
  - isSidecar(cls, path: Path) -> bool - Return True when path is a non-hidden loose image sidecar file.
  - listSidecars(cls, label_dir: str | Path) -> List[Path] - List sorted loose image sidecar files and symlinks in label_dir.
  - ensureGateway(cls, paths: Any, cas_root: Path, dry_run: bool = False) -> Path - Ensure qs/data/archive symlink points to cas_root unless dry_run.
  - parseStem(cls, filename: str) -> Dict[str, Any] - Extract base stem, normalized key, and Takeout (N) duplicate index.
  - archiveFile(cls, file_path: str | Path, cas_store: Any, paths: Optional[Any] = None, account: str = '', snapshot_id: str = '', label: str = '', dry_run: bool = False) -> Dict[str, Any] - Archive one sidecar into CAS and replace with a relative symlink.
  - archiveLabelDir(cls, label_dir: str | Path, cas_store: Any, paths: Optional[Any] = None, account: str = '', snapshot_id: str = '', label: Optional[str] = None, dry_run: bool = False) -> Dict[str, Any] - Archive all loose sidecars in label_dir into CAS relative symlinks.
  - linkCards(cls, cards: Sequence[Mapping[str, Any]], archived_items: Sequence[Mapping[str, Any]] | Mapping[str, Mapping[str, Any]], label: str = '') -> Dict[str, Any] - Link archived per-label sidecar SHA-256 refs to parsed contacts.
  - resolveBlob(cls, cas_root: str | Path, sha256: str, cas_rel_path: str = '', ext: str = '') -> Optional[Path] - Resolve an archived sidecar blob path inside cas_root if present.

### qs/lib/python/mxy/qs/takeout/contacts/Tier1Store.py (537 lines, 21,865 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/contacts/TestTier1Store.py))

- Summary: Tier-1 pack-shard store, photo CAS archiver, and tree reconstructor.
- WMC Imports: mxy.qs.takeout (tier1)
- Class Tier1Store - Compacts Takeout Contacts .vcf files into Tier-1 shards and photo CAS.
  - __init__(self, stream_cas_dir: str | Path, cas_store: Optional[Any] = None, cas_root: Optional[str | Path] = None, granularity: str = DEFAULT_GRANULARITY) -> None - Bind Tier-1 stream_cas dir, optional CasArchiveStore, and cas_root.
  - manifestPathFor(cls, vcf_path: str | Path) -> Path - Return canonical {stem}.manifest.json.gz path beside vcf_path.
  - treeManifestPath(cls, contacts_dir: str | Path) -> Path - Return canonical contacts.manifest.json.gz path for a tree root.
  - unitSha256(cls, unit: Mapping[str, Any]) -> str - Recompute 64-hex SHA-256 over the unit's raw vCard bytes.
  - buildUnit(cls, card: Mapping[str, Any], photo_refs: Optional[Sequence[Mapping[str, Any]]] = None, label: str = '', source_rel: str = '') -> Dict[str, Any] - Assemble an immutable Tier-1 per-contact JSON unit dictionary.
  - archivePhoto(self, photo: Mapping[str, Any], *, source_dir: Optional[str | Path] = None, account: str = '', snapshot_id: str = '', dry_run: bool = False) -> Dict[str, Any] - Archive inline or sidecar photo bytes into CAS and return ref dict.
  - compactVcf(self, vcf_path: str | Path, account: str = '', snapshot_id: str = '', manifest_path: Optional[str | Path] = None, remove_original: bool = False, dry_run: bool = False, progress: Any = None, fallback_rev: str = '') -> Dict[str, Any] - Stream .vcf into Tier-1 shards, archive photos, and write manifest.
  - discoverTree(cls, contacts_dir: str | Path) -> Dict[str, Any] - Discover per-label .vcf files and loose sidecars under contacts_dir.
  - compactTree(self, contacts_dir: str | Path, account: str = '', snapshot_id: str = '', manifest_path: Optional[str | Path] = None, paths: Optional[Any] = None, fallback_rev: str = '', remove_original: bool = False, dry_run: bool = False, progress: Any = None) -> Dict[str, Any] - Compact a multi-label Takeout/Contacts tree via TreeStore.
  - verifyParity(self, manifest_path: str | Path, expected_count: Optional[int] = None) -> Dict[str, Any] - Verify manifest count, unit presence, and recomputed vCard SHA-256.
  - iterManifest(self, manifest_path: str | Path) -> Iterator[Dict[str, Any]] - Stream immutable per-contact unit dicts in manifest order.
  - iterUnits(self, wanted_shas: Optional[Set[str]] = None) -> Iterator[Dict[str, Any]] - Yield stored Tier-1 contact units from pack shards in index order.
  - reconstructVcf(self, manifest_path: str | Path, output_path: Optional[str | Path] = None, verify_only: bool = False) -> Dict[str, Any] - Stream approximate .vcf reconstruction from Tier-1 pack shards.
  - reconstructTree(self, manifest_path: str | Path, output_dir: Optional[str | Path] = None, verify_only: bool = False, cas_root: Optional[str | Path] = None) -> Dict[str, Any] - Restore multi-label .vcf files and CAS sidecars via TreeStore.
  - stats(self) -> Dict[str, Any] - Return underlying Tier-1 AtomicUnitStore pack-shard telemetry.

### qs/lib/python/mxy/qs/takeout/contacts/TreeStore.py (431 lines, 17,431 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/contacts/TestTreeStore.py))

- Summary: Multi-label Takeout Contacts tree compaction and O(1)-RAM reconstructor.
- WMC Imports: mxy.qs.takeout (tier1)
- Class TreeStore - Compacts and reconstructs multi-label Takeout/Contacts directory trees.
  - manifestPath(cls, contacts_dir: str | Path) -> Path - Return canonical contacts.manifest.json.gz path for a tree root.
  - discover(cls, contacts_dir: str | Path) -> Dict[str, Any] - Discover per-label .vcf files and loose sidecars under contacts_dir.
  - compact(cls, store: Any, contacts_dir: str | Path, account: str = '', snapshot_id: str = '', manifest_path: Optional[str | Path] = None, paths: Optional[Any] = None, fallback_rev: str = '', remove_original: bool = False, dry_run: bool = False, progress: Any = None) -> Dict[str, Any] - Compact a multi-label Takeout/Contacts tree into Tier-1 and CAS.
  - reconstruct(cls, store: Any, manifest_path: str | Path, output_dir: Optional[str | Path] = None, verify_only: bool = False, cas_root: Optional[str | Path] = None) -> Dict[str, Any] - Restore multi-label .vcf files and CAS sidecars in O(1) RAM.

### qs/lib/python/mxy/qs/takeout/contacts/VcardParser.py (648 lines, 24,133 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/contacts/TestVcardParser.py))

- Summary: Streaming O(1)-RAM parser for Google Takeout vCard 3.0 and 4.0 files.
- Class VcardParser - Parses vCard 3.0/4.0 streams, folded QP/base64 fields, and photos.
  - unfoldLines(cls, raw_text: str) -> List[str] - Unfold RFC 2426/6350 folded lines and quoted-printable soft breaks.
  - decodeQp(cls, raw_val: str, charset: str = 'utf-8') -> str - Decode quoted-printable text using charset with UTF-8 fallback.
  - parseProp(cls, line: str) -> Optional[Dict[str, Any]] - Parse one unfolded vCard line into group, name, params, and value.
  - decodePhoto(cls, value: str, params: Mapping[str, List[str]]) -> Optional[Dict[str, Any]] - Decode inline base64/data-URI or extract remote URI/sidecar PHOTO.
  - snapshotRev(cls, snapshot_id: str) -> str - Convert a Takeout snapshot stamp into a deterministic UTC ISO REV.
  - parseCard(cls, raw_bytes: bytes, fallback_rev: str = '') -> Dict[str, Any] - Parse one raw BEGIN:VCARD..END:VCARD block with optional fallback REV.
  - iterStream(cls, stream: BinaryIO, source_path: str = '', fallback_rev: str = '') -> Iterator[Dict[str, Any]] - Stream parsed contact records in O(1) RAM from a binary .vcf stream.
  - iterFile(cls, path: str | Path, fallback_rev: str = '') -> Iterator[Dict[str, Any]] - Stream parsed contact records in O(1) RAM from a .vcf file path.
  - parseText(cls, text: str, fallback_rev: str = '') -> List[Dict[str, Any]] - Parse all vCard blocks from a UTF-8 string into contact dicts.

### qs/lib/python/mxy/qs/takeout/gchat/AttachmentArchiver.py (232 lines, 8,290 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gchat/TestAttachmentArchiver.py))

- Summary: CAS attachment deduplicator and relative symlink manager for Google Chat.
- Class AttachmentArchiver - Deduplicates Google Chat Takeout attachments into CAS relative symlinks.
  - isCoreFile(cls, path: Path) -> bool - Return True when path is a core group JSON/manifest or hidden file.
  - listAttachments(cls, group_dir: str | Path) -> List[Path] - List sorted non-core attachment files and symlinks in group_dir.
  - ensureGateway(cls, paths: Any, cas_root: Path, dry_run: bool = False) -> Path - Ensure qs/data/archive symlink points to cas_root unless dry_run.
  - archiveFile(cls, file_path: str | Path, cas_store: Any, paths: Optional[Any] = None, account: str = '', snapshot_id: str = '', group_id: str = '', dry_run: bool = False) -> Dict[str, Any] - Deduplicate one attachment into CAS and replace with relative symlink.
  - archiveGroupDir(cls, group_dir: str | Path, cas_store: Any, paths: Optional[Any] = None, account: str = '', snapshot_id: str = '', dry_run: bool = False) -> Dict[str, Any] - Deduplicate all attachments in group_dir into CAS relative symlinks.
  - bindMessageMeta(cls, msg: Mapping[str, Any], archived_by_name: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any] - Enrich one message's attached_files entries with CAS sha256 and paths.

### qs/lib/python/mxy/qs/takeout/gchat/ChatStreamer.py (564 lines, 21,046 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gchat/TestChatStreamer.py))

- Summary: O(1)-RAM streaming reader for Google Chat Takeout group_info and messages.
- WMC Imports: mxy.qs (takeout)
- Class ChatStreamer - Streams Takeout/Google Chat/Groups/<group_id>/messages.json in O(1) RAM.
  - groupSlug(cls, group_id: str) -> str - Sanitize a Google Chat group directory name into a safe ASCII slug.
  - parseTimestamp(cls, raw_ts: Any) -> Dict[str, Any] - Parse localized Google Chat or ISO-8601 UTC dates into epoch ms.
  - readGroupInfo(cls, group_dir: str | Path) -> Dict[str, Any] - Read group_info.json if present and normalize group metadata.
  - normalizeMessage(cls, raw_msg: Mapping[str, Any], group_info: Optional[Mapping[str, Any]] = None, msg_index: int = 0) -> Dict[str, Any] - Normalize one raw Google Chat message dict with SHA-256 and logical_id.
  - iterStream(cls, stream: TextIO, group_info: Optional[Mapping[str, Any]] = None, chunk_chars: int = DEFAULT_CHUNK_CHARS, progress: Any = None, stage_label: str = 'messages.json') -> Iterator[Dict[str, Any]] - Yield normalized Google Chat messages from a UTF-8 stream in O(1) RAM.
  - iterFile(cls, messages_path: str | Path, group_info: Optional[Mapping[str, Any]] = None, chunk_chars: int = DEFAULT_CHUNK_CHARS, progress: Any = None) -> Iterator[Dict[str, Any]] - Stream messages.json from disk in O(1) RAM with optional group_info.
  - iterText(cls, json_text: str, group_info: Optional[Mapping[str, Any]] = None, chunk_chars: int = DEFAULT_CHUNK_CHARS, progress: Any = None) -> Iterator[Dict[str, Any]] - Yield normalized Google Chat messages from an in-memory JSON string.
  - iterGroupDir(cls, group_dir: str | Path, chunk_chars: int = DEFAULT_CHUNK_CHARS, progress: Any = None) -> Iterator[Dict[str, Any]] - Read group_info.json and stream messages.json from a group directory.

### qs/lib/python/mxy/qs/takeout/gchat/GchatCli.py (451 lines, 18,863 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gchat/TestGchatCli.py))

- Summary: Zero-CWD CLI subcommands for Google Chat Takeout ingestion and inspection.
- WMC Imports: mxy.core (log), mxy.qs (proto, takeout), mxy.qs.takeout.gemini (catalog)
- Class GchatCli - Implements qs_takeout.py gchat {ingest,status,reconstruct,inspect-thread,mutations}.
  - resolveAccount(cls, paths: Any, raw_account: Optional[str] = None) -> str - Resolve explicit account or single discovered local QS account.
  - formatIngest(cls, res: Mapping[str, Any]) -> str - Render <=80-column TextTable Google Chat ingest summary and receipts.
  - formatStatus(cls, audit: Mapping[str, Any]) -> str - Render <=80-column TextTable status for Google Chat Tier-1/Tier-2.
  - formatThread(cls, doc: Mapping[str, Any]) -> str - Render <=80-column TextTable inspection for one stitched thread.
  - formatMutations(cls, rows: Sequence[Mapping[str, Any]]) -> str - Render <=80-column TextTable for logged cross-Takeout mutations.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register zero-CWD gchat subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace, progress: Any = None) -> int - Execute qs_takeout.py gchat subcommands.

### qs/lib/python/mxy/qs/takeout/gchat/GchatStream.py (436 lines, 17,117 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gchat/TestGchatStream.py))

- Summary: Concrete mxy.qs.Stream implementation for Google Chat Takeout archives.
- WMC Imports: mxy.core (archive), mxy.qs (proto, takeout)
- Class GchatStream(qs.Stream) - Orchestrates Google Chat Tier-1 adaptive compaction and Tier-2 stitching.
  - __init__(self, paths: Optional[Any] = None, account: str = '', cas_store: Optional[Any] = None, default_privacy_tier: str = 'private', month_promote_count: int = Tier1Store.DEFAULT_MONTH_PROMOTE_COUNT, day_promote_count: int = Tier1Store.DEFAULT_DAY_PROMOTE_COUNT, gap_minutes: float = ThreadStitcher.DEFAULT_GAP_MINUTES, day_format: str = proto.DayLedgerAdapter.FMT_PBL_GZ) -> None - Bind Paths, account, CasArchiveStore, adaptive caps, and threader.
  - tier1Store(self) -> Tier1Store - Return a Tier1Store bound to stream_cas/gchat and CasArchiveStore.
  - threadStore(self, account: Optional[str] = None, gap_minutes: Optional[float] = None, day_format: Optional[str] = None) -> ThreadStore - Return a ThreadStore bound to account and self.dayLedger(account).
  - groupsDir(self, account: str, snap: str) -> Path - Return {snapshot_dir}/Takeout/Google Chat/Groups directory.
  - discoverTargets(self, account: Optional[str] = None, snapshot_ids: Optional[Sequence[str]] = None, group_dirs: Optional[Sequence[str | Path]] = None) -> List[Dict[str, Any]] - Discover Google Chat group directories across snapshots or paths.
  - getRaw(self, **kwargs: Any) -> Dict[str, Any] - Compact discovered Google Chat groups into Tier-1 slices and CAS.
  - splitRaw(self, **kwargs: Any) -> Dict[str, Any] - Build Tier-2 stitched threads and duration-0 QsEvent daily ledgers.
  - cleanRaw(self, **kwargs: Any) -> Dict[str, Any] - Audit Tier-1 adaptive shards, mutations, and Tier-2 readiness.
  - ingest(self, account: Optional[str] = None, snapshot_ids: Optional[Sequence[str]] = None, group_dirs: Optional[Sequence[str | Path]] = None, owner_emails: Optional[Iterable[str]] = None, archive_attachments: bool = True, remove_original: bool = True, gap_minutes: Optional[float] = None, day_format: Optional[str] = None, from_scratch: bool = False, skip_ingested: bool = False, dry_run: bool = False, progress: Any = None) -> Dict[str, Any] - Run single-pass Tier-1 compaction and Tier-2 thread/day ingestion.

### qs/lib/python/mxy/qs/takeout/gchat/ThreadStitcher.py (279 lines, 10,201 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gchat/TestThreadStitcher.py))

- Summary: Native Space topic_id and 90-minute inactivity-gap DM thread stitcher.
- Class ThreadStitcher - Stitches Google Chat messages into native-topic or gap-heuristic threads.
  - normOwnerEmails(cls, owner_emails: Optional[Iterable[str]] = None, account: str = '') -> Set[str] - Normalize owner email addresses and optional account email into a set.
  - scoreMessage(cls, msg: Mapping[str, Any], owner_emails: Optional[Iterable[str]] = None, account: str = '') -> Dict[str, Any] - Classify one Google Chat message into S/A/C tier and significance.
  - nativeThreadId(cls, group_slug: str, topic_id: str) -> str - Build deterministic thread_id for a native Space topic_id.
  - gapThreadId(cls, group_slug: str, first_msg: Mapping[str, Any]) -> str - Build deterministic thread_id anchored on first message of a DM burst.
  - stitchGroup(cls, messages: Sequence[Mapping[str, Any]], group_info: Optional[Mapping[str, Any]] = None, gap_minutes: float = DEFAULT_GAP_MINUTES, owner_emails: Optional[Iterable[str]] = None, account: str = '') -> List[Dict[str, Any]] - Stitch one group's messages by native topic_id or inactivity gap.
  - summarizeThreads(cls, threads: Sequence[Mapping[str, Any]]) -> Dict[str, Any] - Aggregate thread counts, stitch modes, message totals, and tiers.

### qs/lib/python/mxy/qs/takeout/gchat/ThreadStore.py (451 lines, 17,862 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gchat/TestThreadStore.py))

- Summary: Tier-2 Google Chat group/thread store and instantaneous QsEvent daily ledgers.
- WMC Imports: mxy.core (workspace), mxy.qs (proto)
- Class ThreadStore - Persists union-merged Google Chat groups, stitched threads, and days.
  - __init__(self, paths: Any, account: str, default_privacy_tier: str = 'private', day_ledger: Optional[Any] = None, gap_minutes: float = ThreadStitcher.DEFAULT_GAP_MINUTES, day_format: str = proto.DayLedgerAdapter.FMT_PBL_GZ) -> None - Bind Paths, account, privacy tier, DayLedgerAdapter, and gap config.
  - groupsDir(self) -> Path - Return groups/ directory under store_root.
  - threadsDir(self) -> Path - Return sharded threads/ directory under store_root.
  - indexPath(self) -> Path - Return Tier-2 index.json path under store_root.
  - groupPath(self, group_slug: str) -> Path - Return groups/{group_slug}.json path for group_slug.
  - threadPath(self, thread_id: str) -> Path - Return threads/{shard}/{thread_id}.json path for thread_id.
  - messageToEvent(cls, msg: Mapping[str, Any], thread_id: str, account: str = '', privacy_tier: str = 'private', stitch_mode: str = ThreadStitcher.MODE_GAP, gap_minutes: float = ThreadStitcher.DEFAULT_GAP_MINUTES) -> Dict[str, Any] - Project one Google Chat message into a duration-0 17-field QsEvent.
  - loadGroup(self, group_slug: str) -> Optional[Dict[str, Any]] - Load one persisted Tier-2 group JSON document or return None.
  - loadThread(self, thread_id: str) -> Optional[Dict[str, Any]] - Load one persisted Tier-2 stitched thread JSON document or None.
  - iterThreads(self) -> Iterator[Dict[str, Any]] - Yield all persisted Tier-2 thread dicts sorted by thread_id.
  - loadIndex(self) -> Optional[Dict[str, Any]] - Load persisted Tier-2 index.json summary manifest or return None.
  - upsertGroup(self, group_info: Mapping[str, Any], messages: Sequence[Mapping[str, Any]], snapshot_id: str = '', owner_emails: Optional[Iterable[str]] = None, gap_minutes: Optional[float] = None, reset: bool = False) -> Dict[str, Any] - Union-merge one group, re-stitch threads, and update daily ledgers.
  - rebuildIndex(self) -> Dict[str, Any] - Recompute all daily ledgers and index.json from persisted threads.

### qs/lib/python/mxy/qs/takeout/gchat/Tier1Store.py (648 lines, 25,169 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gchat/TestTier1Store.py))

- Summary: Adaptive per-group Tier-1 store, mutation ledger, and messages.json rebuild.
- WMC Imports: mxy.core (workspace), mxy.qs.takeout (tier1)
- Class Tier1Store - Compacts Google Chat messages.json into adaptive UTC-Month/UTC-Day shards.
  - __init__(self, stream_cas_dir: str | Path, cas_store: Optional[Any] = None, paths: Optional[Any] = None, month_promote_count: int = DEFAULT_MONTH_PROMOTE_COUNT, day_promote_count: int = DEFAULT_DAY_PROMOTE_COUNT, granularity: str = 'auto', clock_fn: Optional[Callable[[], str]] = None) -> None - Bind stream_cas root, CAS store, adaptive thresholds, and clock.
  - groupStore(self, group_slug: str) -> Any - Return cached per-group AtomicUnitStore with adaptive day promotion.
  - manifestPathFor(cls, group_dir: str | Path) -> Path - Return canonical messages.manifest.json.gz path inside group_dir.
  - logicalIndexPath(self) -> Path - Return logical_index.json path under stream_cas_dir.
  - mutationsPath(self) -> Path - Return append-only upstream_mutations.jsonl path under stream_cas_dir.
  - unitSha256(cls, unit: Mapping[str, Any]) -> str - Recompute canonical 64-hex SHA-256 over the unit's raw_message dict.
  - loadMutations(self) -> List[Dict[str, Any]] - Read all appended edit and deletion mutation records from disk.
  - compactGroup(self, group_dir: str | Path, account: str = '', snapshot_id: str = '', manifest_path: Optional[str | Path] = None, archive_attachments: bool = True, remove_original: bool = True, dry_run: bool = False, progress: Any = None) -> Dict[str, Any] - Compact one Google Chat group into adaptive Tier-1 shards and manifest.
  - verifyParity(self, manifest_path: str | Path, group_slug: str = '', expected_count: Optional[int] = None) -> Dict[str, Any] - Verify manifest count, unit presence, and recomputed message SHA-256.
  - iterManifest(self, manifest_path: str | Path, group_slug: str = '') -> Iterator[Dict[str, Any]] - Stream stored per-message units in manifest order in O(1) RAM.
  - reconstructMessages(self, manifest_path: str | Path, output_path: Optional[str | Path] = None, group_slug: str = '', verify_only: bool = False) -> Dict[str, Any] - Reconstruct approximate messages.json from Tier-1 shards in O(1) RAM.
  - stats(self) -> Dict[str, Any] - Aggregate per-group pack-shard, UTC-Day promotion, and mutation stats.

### qs/lib/python/mxy/qs/takeout/gemini/Chat.py (13 lines, 295 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/TestChat.py))

- Summary: Chronologically stitched Gemini Chat model and conversation-level telemetry.
- WMC Imports: mxy.qs.takeout.gemini (model)

### qs/lib/python/mxy/qs/takeout/gemini/ChatCatalogHeaderCache.py (7 lines, 280 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/TestChatCatalogHeaderCache.py))

- Summary: Atomic mtime and size-keyed header cache for fast GeminiChatCatalog listing and stats.
- WMC Imports: mxy.qs.takeout.gemini (catalog)
- Class ChatCatalogHeaderCache(catalog.HeaderCache) - Backward-compatible subclass shim for gemini.catalog.HeaderCache.

### qs/lib/python/mxy/qs/takeout/gemini/ChatDigestBundler.py (7 lines, 265 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/TestChatDigestBundler.py))

- Summary: Meta-analysis & compaction-safe Markdown digest bundler for Gemini chats.
- WMC Imports: mxy.qs.takeout.gemini (digest)
- Class ChatDigestBundler(digest.DigestBundler) - Backward-compatible subclass shim for gemini.digest.DigestBundler.

### qs/lib/python/mxy/qs/takeout/gemini/CorpusBatchManifestBuilder.py (7 lines, 287 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/TestCorpusBatchManifestBuilder.py))

- Summary: Builder for 2-turn meta-chat queues, audiox batch manifests, and family digests.
- WMC Imports: mxy.qs.takeout.gemini (corpus)
- Class CorpusBatchManifestBuilder(corpus.ManifestBuilder) - Backward-compatible subclass shim for gemini.corpus.ManifestBuilder.

### qs/lib/python/mxy/qs/takeout/gemini/CorpusSprintPacker.py (7 lines, 256 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/TestCorpusSprintPacker.py))

- Summary: Packs QS chat and AudioX queues into autonomous GemX SPRINT waves.
- WMC Imports: mxy.qs.takeout.gemini (corpus)
- Class CorpusSprintPacker(corpus.SprintPacker) - Backward-compatible subclass shim for gemini.corpus.SprintPacker.

### qs/lib/python/mxy/qs/takeout/gemini/CorpusWavePreflight.py (7 lines, 261 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/TestCorpusWavePreflight.py))

- Summary: Wave naming, Section-6 schema validation, and induced-KB preflight.
- WMC Imports: mxy.qs.takeout.gemini (corpus)
- Class CorpusWavePreflight(corpus.WavePreflight) - Backward-compatible subclass shim for gemini.corpus.WavePreflight.

### qs/lib/python/mxy/qs/takeout/gemini/GeminiChatMirrorStore.py (7 lines, 280 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/TestGeminiChatMirrorStore.py))

- Summary: Non-destructive Write-If-Missing Markdown and JSON mirror store for Gemini chats.
- WMC Imports: mxy.qs.takeout.gemini (store)
- Class GeminiChatMirrorStore(store.ChatMirrorStore) - Backward-compatible subclass shim for gemini.store.ChatMirrorStore.

### qs/lib/python/mxy/qs/takeout/gemini/Prompt.py (7 lines, 252 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/TestPrompt.py))

- Summary: Backward-compatible Prompt re-export shim for mxy.qs.takeout.gemini.
- WMC Imports: mxy.core (workspace), mxy.qs.takeout.gemini (model)

### qs/lib/python/mxy/qs/takeout/gemini/catalog/ArchetypeClassifier.py (230 lines, 9,135 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/catalog/TestArchetypeClassifier.py))

- Summary: Deterministic 5-archetype pre-filter for archived Gemini chats.
- WMC Imports: mxy.qs.takeout.gemini (model)
- Class ArchetypeClassifier - Classifies chats into rd, sprint, worker, dud, or other archetypes.
  - classifyChat(cls, chat: Any) -> Dict[str, Any] - Return structured archetype classification and routing flags.
  - classifyArchetype(cls, chat: Any) -> str - Return canonical archetype slug ('rd', 'sprint', 'worker', 'dud', 'other').
  - summarizeCatalog(cls, chats: Sequence[Any]) -> Dict[str, Any] - Classify chats and aggregate counts and chat_ids per archetype.

### qs/lib/python/mxy/qs/takeout/gemini/catalog/BucketClassifier.py (550 lines, 22,783 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/catalog/TestBucketClassifier.py))

- Summary: 4-bucket archived chat classifier honoring sensitivity taint floors.
- WMC Imports: mxy.core (log), mxy.qs (privacy), mxy.qs.takeout.gemini (digest)
- Class BucketClassifier - Tags archived chats into hcip, metaxy:<project>, personal, or sensitive.
  - stripBoilerplate(cls, prompt_md: str) -> str - Strip attached packs, discovery blocks, and code fences from prompt.
  - isSprintStub(cls, chat: Any) -> bool - Return True for <=1-turn automated sprint or discovery stubs.
  - classifyChat(cls, chat: Any, paths: Optional[Any] = None) -> Dict[str, Any] - Classify one Chat into sensitive, hcip, metaxy:<project>, or personal.
  - classifyBucket(cls, chat: Any, paths: Optional[Any] = None) -> str - Return canonical 4-bucket tag string for one Chat.
  - classifyCatalog(cls, paths: Any, account: Optional[str] = None, *, bucket: Optional[str] = None, limit: Optional[int] = None) -> Dict[str, Any] - Classify all archived chats for account and tally 4-bucket counts.
  - formatReport(cls, result: Mapping[str, Any], max_width: int = 80) -> str - Render <=80-column 4-bucket summary and TextTable with zero backticks.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register qs chat classify audit subcommand parser.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute qs chat classify audit and print TextTable or JSON.

### qs/lib/python/mxy/qs/takeout/gemini/catalog/ChatCatalog.py (647 lines, 31,260 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/catalog/TestChatCatalog.py))

- Summary: Multi-account Gemini chat discovery, listing, and digest resolution.
- WMC Imports: mxy.core (log, workspace), mxy.qs.takeout.gemini (digest, model, store)
- Class ChatCatalog - Discovers, filters, formats, and bundles chats across local accounts.
  - discoverAccounts(cls, paths: Any, account: Optional[str] = None) -> List[str] - Discover sorted account slugs across Takeout, Tier-2, and mirrors.
  - normSelector(cls, raw_selector: str) -> str - Normalize a CLI selector by stripping @chat:, URLs, and #Turn anchors.
  - resolveChat(cls, paths: Any, selector: str = 'latest', account: Optional[str] = None, allow_latest: bool = True) -> Tuple[str, str] - Resolve latest, exact, prefix, >=6-hex suffix, or sprint_id.
  - canonicalDigestRel(cls, paths: Any, chat_id: str) -> Optional[str] - Return workspace-relative canonical digest path if present.
  - listChats(cls, paths: Any, account: Optional[str] = None, source: str = 'all', recent_hours: Optional[float] = None, query_regex: Optional[str] = None, limit: Optional[int] = 25, now_epoch: Optional[float] = None, title_regex: Optional[str] = None, archetype: Optional[str] = None, sprints_only: bool = False, provider: Optional[str] = None) -> Dict[str, Any] - List and filter archived chats newest-first across accounts.
  - loadSprintIndex(cls, paths: Any) -> Dict[str, Dict[str, Any]] - Read tasks/data/sprints/*.json read-only into sprint/chat maps.
  - formatListTable(cls, list_result: Mapping[str, Any], max_title_chars: int = 50, wide: bool = False, full_id: bool = False) -> str - Render a <=80-col compact table via TextTable, or wide/full_id.
  - bundleChats(cls, paths: Any, is_digest: bool = False, account: Optional[str] = None, output_dir_or_file: Optional[str | Path] = None, mode: str = MODE_PROSE, chat_ids: Optional[Sequence[str]] = None, start_ymd: Optional[str] = None, end_ymd: Optional[str] = None, query_regex: Optional[str] = None, min_turns: int = 1, exclude_auto_sprint: bool = False, limit_chats: Optional[int] = None, reverse: bool = False, collapse_probe_results: bool = True, max_pack_kb: Optional[int] = None, include_thoughts: bool = False, turns_spec: Optional[str] = None, max_tokens: Optional[int] = -1, provider: Optional[str] = None) -> Dict[str, Any] - Resolve chats across accounts/providers and write digest/bundle(s).
  - formatBundleReport(cls, meta: Mapping[str, Any], is_digest: bool = False) -> str - Format concise stdout summary and per-chat breakdown for bundles.

### qs/lib/python/mxy/qs/takeout/gemini/catalog/ChatSearcher.py (583 lines, 26,456 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/catalog/TestChatSearcher.py))

- Summary: Fast regex search across transcripts, mirror turns, thoughts, and sidecars.
- WMC Imports: mxy.qs.takeout.gemini (digest, model, store)
- Class ChatSearcher - Searches archived chats by regex and resolves 1-based grep locations.
  - compileQuery(cls, pattern: str, ignore_case: bool = False) -> Pattern[str] - Compile a non-empty regex pattern with optional IGNORECASE.
  - matchesHeader(cls, hdr: Mapping[str, Any], rx: Pattern[str]) -> bool - Match warm cached header metadata fields in O(1).
  - matchesChat(cls, paths: Any, hdr: Mapping[str, Any], rx: Pattern[str]) -> bool - Match warm header fields or raw turn files without hydration.
  - extractSnippet(cls, line_text: str, match: Match[str], max_chars: int = 48) -> str - Build a single-line snippet centered around match within max_chars.
  - scanTranscriptFile(cls, transcript_path: Path, rel_path: str, header: Mapping[str, Any], rx: Pattern[str], role_filter: str = 'all', archetype_filter: Optional[str] = None, limit: Optional[int] = None) -> Tuple[List[Dict[str, Any]], Optional[str]] - Scan 6-tick transcript.md for 1-based line matches and archetype.
  - scanChatFallback(cls, paths: Any, header: Mapping[str, Any], rx: Pattern[str], role_filter: str = 'all', include_prose: bool = True, include_thoughts: bool = False, limit: Optional[int] = None) -> List[Dict[str, Any]] - Scan mirror turn files or hydrated JSON for prose and thoughts.
  - scanSidecars(cls, paths: Any, header: Mapping[str, Any], rx: Pattern[str], include_summaries: bool = False, include_details: bool = False, limit: Optional[int] = None) -> List[Dict[str, Any]] - Scan summary.md, analysis.md, and details sidecars with 1-based lines.
  - search(cls, paths: Any, pattern: str, ignore_case: bool = False, account: Optional[str] = None, chat_ids: Optional[Sequence[str]] = None, role: Optional[str] = None, archetype: Optional[str] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, include_thoughts: bool = False, include_summaries: bool = False, include_details: bool = False, max_matches: int = 100) -> Dict[str, Any] - Search archived chats newest-first and return 1-based line hits.
  - formatGrepLines(cls, result: Mapping[str, Any], max_cols: int = 80) -> str - Render Emacs grep-mode 'path:line: [YYYY-MM-DD id8#Tk role] snip'.
  - formatCompactLines(cls, result: Mapping[str, Any], max_cols: int = 80) -> str - Render <=80-col compact '[YYYY-MM-DD id8#Tk role Lline] snippet'.

### qs/lib/python/mxy/qs/takeout/gemini/catalog/ChatSelector.py (392 lines, 15,828 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/catalog/TestChatSelector.py))

- Summary: Centralized chat ID, prefix, hex-suffix, and sprint-ID selector resolver.
- Class ChatSelector - Resolves exact IDs, prefixes, >=6-char hex suffixes, and sprint IDs.
  - discoverAccounts(cls, paths: Any, account: Optional[str] = None, reserved_dirs: Optional[Set[str] | frozenset[str]] = None) -> List[str] - Discover sorted account slugs across Takeout, Tier-2, and mirrors.
  - normSelector(cls, raw_selector: Any) -> str - Normalize URL, /app/ scope, @chat: prefix, and #TurnK anchor.
  - extractScopeId(cls, raw_val: Any) -> Optional[str] - Extract normalized chat token from URL, /u/N/app/ scope, or ID.
  - parseSelectors(cls, raw_tokens: Optional[Sequence[Any]]) -> List[str] - Split space- and comma-delimited selectors into unique tokens.
  - headerRankKey(hdr: Mapping[str, Any]) -> Tuple[bool, float, int, float, str] - Rank headers preferring primary named accounts, epoch, and turns.
  - groupHeaders(cls, raw_headers: Sequence[Mapping[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, List[Dict[str, Any]]]] - Group headers by chat_id and return (newest_leads, groups_map).
  - loadSprintMap(cls, paths: Any) -> Dict[str, Any] - Load active and completed sprint ledgers sorted newest-first.
  - resolveChat(cls, paths: Any, selector: str = 'latest', account: Optional[str] = None, headers: Optional[Sequence[Mapping[str, Any]]] = None, sprint_map: Optional[Mapping[str, Any]] = None, allow_latest: bool = True) -> Tuple[str, str] - Resolve one selector to (account, chat_id) across local stores.
  - resolveIds(cls, paths: Any, selectors: Optional[Sequence[Any]], account: Optional[str] = None, headers: Optional[Sequence[Mapping[str, Any]]] = None, sprint_map: Optional[Mapping[str, Any]] = None, allow_latest: bool = True, strict: bool = True) -> List[str] - Resolve a list of selectors into unique canonical chat_ids.

### qs/lib/python/mxy/qs/takeout/gemini/catalog/HeaderCache.py (611 lines, 24,343 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/catalog/TestHeaderCache.py))

- Summary: Atomic mtime/size-keyed header cache for fast catalog listing and stats.
- WMC Imports: mxy.core (workspace), mxy.qs (takeout), mxy.qs.takeout.gemini (model, store)
- Class HeaderCache - Persists mtime/size-keyed chat headers across Tier-2 and mirror stores.
  - cachePath(cls, paths: Any) -> Path - Return canonical catalog_headers.json path under Gemini stream dir.
  - sourceFlag(cls, capture_source: str) -> str - Map a normalized capture_source string to its 1-char H/L/T flag.
  - assignAccountCodes(cls, accounts: Sequence[str]) -> Dict[str, str] - Assign deterministic collision-free 1-char codes for account slugs.
  - scanArtifactMaps(cls, paths: Any) -> Tuple[Dict[str, Tuple[str, List[int]]], Dict[str, Tuple[str, List[int]]]] - Scan bundles/ and analysis/ into chat_id -> (rel_path, sig) maps.
  - buildHeaderFromRaw(cls, paths: Any, account: str, fallback_cid: str, raw: Mapping[str, Any], inter_mt: float, mirror_mt: float, digest_info: Optional[Tuple[str, List[int]]] = None, transcript_info: Optional[Tuple[str, List[int]]] = None) -> Dict[str, Any] - Extract canonical chat header from raw JSON without Turn hydration.
  - buildHeaderChat(cls, paths: Any, account: str, chat: Any, inter_mt: float, mirror_mt: float, digest_info: Optional[Tuple[str, List[int]]] = None, transcript_info: Optional[Tuple[str, List[int]]] = None) -> Dict[str, Any] - Compute canonical sortable header for one hydrated Chat object.
  - hydrateChat(cls, paths: Any, account: str, chat_id: str) -> Optional[Any] - Hydrate and merge a single Chat across Tier-2 and mirror stores.
  - loadHeadersStats(cls, paths: Any, accounts: Sequence[str], dedup_cross_account: bool = False, progress: Any = None) -> Tuple[List[Dict[str, Any]], Dict[str, int]] - Load warm cached chat headers, refreshing changed entries cleanly.
  - loadHeaders(cls, paths: Any, accounts: Sequence[str], dedup_cross_account: bool = False, progress: Any = None) -> List[Dict[str, Any]] - Return warm cached chat header dicts across accounts.
  - patchTitle(cls, paths: Any, account: str, chat_id: str, new_title: str) -> Dict[str, Any] - Patch one chat's title and file signatures in catalog_headers.json in O(1).
  - buildStatsSummary(cls, paths: Any, account: str) -> Optional[Dict[str, Any]] - Synthesize fast account stats summary with per-provider counts.

### qs/lib/python/mxy/qs/takeout/gemini/catalog/IndexCompiler.py (584 lines, 26,080 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/catalog/TestIndexCompiler.py))

- Summary: Two-Tier WORKSPACE_CHATS.md router and monthly shard compiler.
- WMC Imports: mxy.core (workspace), mxy.qs (privacy), mxy.qs.takeout.gemini (model)
- Class IndexCompiler - Compiles WORKSPACE_CHATS.md (<=85 KB) and monthly turn shards.
  - cleanPlainLine(raw_text: str, max_chars: int = 240) -> str - Sanitize text into one zero-backtick line with clean names.
  - extractFirstSent(cls, markdown_text: str, max_chars: int = 160) -> str - Extract a concise 1-sentence plain summary from Markdown.
  - parseSummaryMd(cls, summary_md: str, section1_only: bool = False) -> Dict[str, Any] - Extract 1-sentence summary, pivotal turns, and Section-1 rows.
  - readChatSynthesis(cls, chat_dir: Path) -> Dict[str, Any] - Read 5-file brief from summary.md and turn rows from analysis.md.
  - buildFallbackRows(cls, chat: Any, projects_root: Path) -> List[Dict[str, Any]] - Build 1-sentence-per-turn rows directly from unanalyzed Chat turns.
  - resolveMonthSlug(cls, first_ymd: Optional[str], last_ymd: Optional[str]) -> str - Resolve YYYY_MM shard suffix from last_ymd or first_ymd.
  - renderRootMd(cls, items: Sequence[Mapping[str, Any]], skipped_counts: Mapping[str, int], max_bytes: int = MAX_ROOT_BYTES) -> Tuple[str, Dict[str, Any]] - Render zero-backtick WORKSPACE_CHATS.md bounded to <= max_bytes.
  - renderShardMd(cls, shard_slug: str, shard_items: Sequence[Mapping[str, Any]]) -> str - Render a 1-sentence-per-turn monthly shard with zero inline backticks.
  - compileIndexes(cls, paths: Any, account: Optional[str] = None, root_out_path: Optional[Path] = None, docs_out_dir: Optional[Path] = None, max_root_bytes: int = MAX_ROOT_BYTES, max_tier: str = privacy.SensitivityClassifier.TIER_CONFIDENTIAL) -> Dict[str, Any] - Compile WORKSPACE_CHATS.md and monthly turn shards atomically.

### qs/lib/python/mxy/qs/takeout/gemini/catalog/ProvenanceReporter.py (558 lines, 25,050 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/catalog/TestProvenanceReporter.py))

- Summary: Three-source Takeout, Harvest, and Live chat provenance matrix reporter.
- WMC Imports: mxy.core (workspace), mxy.qs.takeout.gemini (model, store)
- Class ProvenanceReporter - Computes T/H/L chat provenance aggregates and <=80-col turn tables.
  - normSource(cls, raw_source: Optional[str]) -> Optional[str] - Normalize a raw capture_source token to canonical T, H, or L slug.
  - comboLabel(cls, t_cnt: int, h_cnt: int, l_cnt: int) -> str - Return canonical 3-source overlap label for (T, H, L) counts.
  - inspectGroup(cls, paths: Any, chat_id: str, headers: Sequence[Mapping[str, Any]]) -> Dict[str, Any] - Inspect T/H/L turn counts and mismatch flags across header copies.
  - summarizeRows(cls, rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any] - Aggregate 7-way T/H/L overlap counts and turn-delta mismatches.
  - analyzeCatalog(cls, paths: Any, account: Optional[str] = None, source: str = 'all', recent_hours: Optional[float] = None, query_regex: Optional[str] = None, limit: Optional[int] = None, now_epoch: Optional[float] = None, title_regex: Optional[str] = None, archetype: Optional[str] = None, sprints_only: bool = False, provider: Optional[str] = None) -> Dict[str, Any] - Inspect 3-source chat provenance across the full filtered catalog.
  - analyzeWindow(cls, paths: Any, bounds: Mapping[str, Any], account: Optional[str] = None, provider: Optional[str] = None, model_filter: Optional[str] = None, limit: Optional[int] = None) -> Dict[str, Any] - Inspect 3-source chat provenance across a rolling quota time window.
  - formatReport(cls, report: Mapping[str, Any]) -> str - Render <=80-column zero-backtick 3-source provenance matrix.
  - runQuotaCli(cls, paths: Any, args: argparse.Namespace, clock_fn: Optional[Callable[[], float]], bounds_fn: Callable[..., Dict[str, Any]]) -> int - Execute qs_takeout.py quota --sources across rolling window bounds.

### qs/lib/python/mxy/qs/takeout/gemini/catalog/RawHeaderExtractor.py (480 lines, 23,570 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/catalog/TestRawHeaderExtractor.py))

- Summary: Zero-hydration raw JSON chat header, provider, and archetype extractor.
- WMC Imports: mxy.qs.takeout.gemini (model, store)
- Class RawHeaderExtractor - Extracts sortable chat catalog headers directly from raw JSON payloads.
  - matchSprintBlobs(cls, explicit_ids: Iterable[Optional[str]], title_str: str, text_blobs: Iterable[str]) -> Optional[str] - Match sprint_id across explicit fields, title, and early turn text.
  - inferSprintId(cls, chat: Any) -> Optional[str] - Infer canonical sprint_id from an in-memory Chat and early turns.
  - resolveArtifacts(cls, paths: Any, chat_id: str, digest_info: Optional[Tuple[str, List[int]]], transcript_info: Optional[Tuple[str, List[int]]]) -> Tuple[Optional[Tuple[str, List[int]]], Optional[Tuple[str, List[int]]]] - Resolve digest and transcript (rel_path, [mtime_ns, size]) tuples.
  - readJsonMapping(path: Path) -> Optional[Dict[str, Any]] - Read a JSON dict from path safely, returning None on error.
  - extractRawProvider(cls, raw: Mapping[str, Any], turns_raw: Sequence[Mapping[str, Any]]) -> str - Resolve validated lowercase provider from raw chat or turn dicts.
  - loadRawPayload(cls, paths: Any, account: str, chat_id: str, i_sig: Sequence[int], m_sig: Sequence[int]) -> Optional[Dict[str, Any]] - Load and lightweight-merge raw chat JSON across both stores.
  - inferRawTitle(cls, raw: Mapping[str, Any], turns_raw: Sequence[Mapping[str, Any]]) -> str - Derive normalized chat title from raw metadata or Turn 1 prompt.
  - classifyRawArch(cls, raw: Mapping[str, Any], turns_raw: Sequence[Mapping[str, Any]], title_str: str) -> str - Classify archetype ('rd', 'sprint', 'worker', 'dud', 'other') raw.
  - summarizeRawTurns(turns_raw: Sequence[Mapping[str, Any]], base_snaps: Sequence[str]) -> Dict[str, Any] - Aggregate chars, attachments, tokens, snapshots, and emitted files.
  - buildHeaderFromRaw(cls, paths: Any, account: str, fallback_cid: str, raw: Mapping[str, Any], inter_mt: float, mirror_mt: float, digest_info: Optional[Tuple[str, List[int]]] = None, transcript_info: Optional[Tuple[str, List[int]]] = None) -> Dict[str, Any] - Extract canonical chat header from raw JSON without Turn hydration.
  - chatToRawView(chat: Any) -> Dict[str, Any] - Project an in-memory Chat into a zero-copy raw header view.

### qs/lib/python/mxy/qs/takeout/gemini/catalog/TitleAuditor.py (653 lines, 30,826 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/catalog/TestTitleAuditor.py))

- Summary: Compact '<scope>: <outcome>' chat title auditor and metadata updater.
- WMC Imports: mxy.core (workspace), mxy.qs.takeout.gemini (model, store)
- Class TitleAuditor - Audits and repairs chat titles into <=48-char '<scope>: <outcome>'.
  - __init__(self, paths: Optional[Any] = None, max_chars: int = DEFAULT_MAX_CHARS, clock_fn: Optional[Callable[[], str]] = None) -> None - Bind Paths, target title length cap, and deterministic UTC clock.
  - loadSprintLedgers(cls, paths: Any) -> Dict[str, Dict[str, Any]] - Read todo/data/sprints/*.json read-only into sprint and chat maps.
  - readSummarySignals(cls, paths: Any, chat_id: str) -> Dict[str, Any] - Read 1-sentence brief from summary.md and scopes from analysis.md.
  - inferScopeSprint(cls, chat: Any, ledgers: Mapping[str, Any], summary_sig: Mapping[str, Any]) -> Dict[str, Any] - Infer canonical scope, sprint metadata, and raw outcome phrase.
  - buildCompactTitle(cls, scope: str, raw_outcome: str, sprint_id: Optional[str] = None, max_chars: int = DEFAULT_MAX_CHARS, date_label: Optional[str] = None) -> str - Build a <=max_chars '{scope}: {outcome}' title without word cuts.
  - auditChat(self, chat: Any, ledgers: Optional[Mapping[str, Any]] = None) -> Dict[str, Any] - Audit a single Chat and return anomalies plus a compact title.
  - auditCatalog(self, account: Optional[str] = None, chat_ids: Optional[Sequence[str]] = None, apply: bool = False) -> Dict[str, Any] - Audit archived chats newest-first and optionally apply updates.
  - formatReport(cls, report: Mapping[str, Any], limit: int = 50) -> str - Render a <=80-col, zero-backtick, zero-em-dash title audit table.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register the zero-CWD audit-titles subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace, clock_fn: Optional[Callable[[], str]] = None) -> int - Execute audit-titles CLI subcommand and emit Output path receipts.

### qs/lib/python/mxy/qs/takeout/gemini/catalog/TitleNormalizer.py (224 lines, 9,179 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/catalog/TestTitleNormalizer.py))

- Summary: Canonical scope mapper, date-series rewriter, and <=48-char title fitter.
- Class TitleNormalizer - Normalizes '<scope>: <outcome>' slugs, '(MMM D)' labels, and bounds.
  - isCanonicalScope(cls, raw_scope: str) -> bool - Return True iff raw_scope matches a canonical repo or life scope.
  - normScope(cls, raw_scope: Optional[str]) -> Optional[str] - Map a raw, uppercase, or legacy prefix token to canonical scope.
  - mapSprintPrefix(cls, sprint_id: str) -> Optional[str] - Map a sprint_id prefix to its canonical lowercase repo slug.
  - extractSprint(cls, text: Optional[str]) -> Tuple[Optional[str], Optional[str]] - Extract verified (sprint_id, headline) while skipping prose nouns.
  - splitSeries(cls, raw_text: Optional[str]) -> Tuple[str, bool, Optional[str]] - Strip trailing 'part N' or '(MMM D)' and return (base, had_part, lbl).
  - formatDateLabel(cls, chat_or_ymd: Any) -> Optional[str] - Format earliest chat creation date into a '(MMM D)' series label.
  - fitTitle(cls, scope: str, words: Sequence[str], sprint_id: Optional[str] = None, date_label: Optional[str] = None, max_chars: int = DEFAULT_MAX_CHARS) -> str - Assemble a <=max_chars '<scope>: <outcome> [(MMM D)]' title.

### qs/lib/python/mxy/qs/takeout/gemini/corpus/EpochArchiver.py (559 lines, 24,039 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/corpus/TestEpochArchiver.py))

- Summary: Epoch header parser, non-destructive archiver, and baseline path resolver.
- WMC Imports: mxy.core (workspace)
- Class EpochArchiver - Manages Layer-A/Layer-B epoch headers, archival rotation, and baselines.
  - normEpoch(cls, raw_epoch: Optional[int]) -> int - Normalize and validate a positive integer epoch (default 1).
  - normReanalyzeMin(cls, raw_threshold: Optional[int]) -> Optional[int] - Validate an optional --reanalyze-below-epoch N threshold or None.
  - promptSha12(cls, prompt_text: str) -> str - Compute 12-hex SHA-256 prefix over LF-normalized prompt text.
  - promptSha12File(cls, projects_root: Path, rel_path: str) -> str - Compute 12-hex SHA-256 from a prompt file when present on disk.
  - parseSummaryEpoch(cls, markdown_text: str) -> Dict[str, Any] - Extract layer_a_epoch (0 when absent) and prompt_sha12 from summary.
  - parseDetailsEpoch(cls, markdown_text: str) -> Dict[str, Any] - Extract project_version, layer_b_epoch, and prompt_sha12 from details.
  - formatEpochLines(cls, layer_a_epoch: int = DEFAULT_LAYER_A_EPOCH, prompt_sha12: str = '') -> List[str] - Render canonical zero-backtick metadata bullets for summary files.
  - formatEpochPrompt(cls, layer_a_epoch: int = DEFAULT_LAYER_A_EPOCH, prompt_sha12: str = '', projects_root: Optional[Path] = None) -> str - Render a zero-backtick Turn-1 prompt instruction from corpus_layer_a_charter.
  - promoteSummary(cls, item_dir: Path, dry_run: bool = False, projects_root: Optional[Path] = None) -> Optional[Dict[str, Any]] - Atomically promote legacy Layer-A summary.md to analysis.md.
  - archiveOldSummary(cls, analysis_dir: Path, min_epoch: int, dry_run: bool = False, projects_root: Optional[Path] = None, promote_first: bool = False) -> Optional[Dict[str, Any]] - Move analysis.md or legacy summary.md below min_epoch to archive.
  - archiveOldDetails(cls, item_dir: Path, target_version: int, min_epoch: int = DEFAULT_LAYER_B_EPOCH, dry_run: bool = False, projects_root: Optional[Path] = None, promote_legacy: bool = False) -> Optional[Dict[str, Any]] - Rotate superseded details.md and paired Layer-B1 summary.md.
  - hasRecordsSummary(sum_p: Path) -> bool - Return True when summary.md exists and contains [RECORDS_JSONL].
  - hasTargetDetails(cls, item_dir: Path, ver_int: int, min_epoch: int = DEFAULT_LAYER_B_EPOCH) -> bool - Return True when details.md (or legacy _vN) satisfies ver_int.
  - evalCandidateNeeds(cls, a_dir: Path, ver_int: int, eligible_hcip: bool, force_reanalyze: bool, mode: str, reanalyze_below_epoch: Optional[int] = None, dry_run: bool = False, projects_root: Optional[Path] = None, archived_details_out: Optional[List[Dict[str, Any]]] = None) -> Tuple[Optional[Tuple[bool, bool]], Optional[Dict[str, Any]]] - Evaluate (needs_turn1, needs_turn2) and rotate stale artifacts.
  - selectPilotItems(cls, candidates: Sequence[Mapping[str, Any]], limit: int = 1) -> List[Dict[str, Any]] - Select bounded limit (default 1) newest eligible pilot candidates.
  - resolveBaseFiles(cls, projects_root: Path, project_id: str = 'hcip', version: Optional[int] = None) -> List[str] - Resolve categorized project.json and audiox_project.json baselines.

### qs/lib/python/mxy/qs/takeout/gemini/corpus/HcipRubricPacker.py (384 lines, 15,097 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/corpus/TestHcipRubricPacker.py))

- Summary: Compiles synthesis schema rubrics, conversation.md, and 5-file HCIP sync.
- WMC Imports: mxy.core (workspace), mxy.qs.takeout.gemini (digest)
- Class HcipRubricPacker - Packs full 5-file synthesis rubrics and syncs conversation.md views.
  - rubricPaths(cls, paths: Any) -> Dict[str, Path] - Return canonical Layer-A and Layer-B rubric bundle paths.
  - buildRubricText(cls, projects_root: Path, layer: str, fallback_root: Optional[Path] = _ANCHOR_PROJECTS_ROOT) -> Tuple[str, List[str]] - Assemble non-truncated Layer-A or Layer-B synthesis schema rubric.
  - compileRubrics(cls, paths: Any, *, dry_run: bool = False, fallback_root: Optional[Path] = _ANCHOR_PROJECTS_ROOT) -> Dict[str, Any] - Compile and optionally persist Layer-A and Layer-B rubric packs.
  - cleanPromptMd(cls, raw_prompt: str) -> str - Strip stamps, discovery dumps, and attached packs from user prompt.
  - cleanResponseMd(cls, raw_response: str) -> str - Preserve full assistant prose/tables while stripping Mode-B fences.
  - renderConversation(cls, chat: Any) -> str - Render non-truncated reader-friendly conversation.md for one Chat.
  - ensureConversation(cls, chat: Any, paths: Any, *, dest_dir: Optional[Path] = None, dry_run: bool = False, force: bool = False) -> Dict[str, Any] - Write missing conversation.md to analysis and optional HCIP folder.
  - syncFiveFiles(cls, paths: Any, chat_id: str, *, dest_dir: Optional[Path] = None, dry_run: bool = False) -> Dict[str, Any] - Synchronize 5-file artifacts across analysis and HCIP chat folders.

### qs/lib/python/mxy/qs/takeout/gemini/corpus/HcipWaveCache.py (619 lines, 24,580 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/corpus/TestHcipWaveCache.py))

- Summary: Gitignored classification and 5-file readiness cache for hcip-waves.
- WMC Imports: mxy.core (workspace), mxy.qs (privacy, takeout), mxy.qs.takeout.gemini (catalog, digest, store)
- Class HcipWaveCache - Caches HCIP chat verdicts and 5-file readiness for sub-second status.
  - cachePath(cls, paths: Any) -> Path - Return gitignored qs/data/bundles/hcip_chat_waves_cache.json path.
  - envFingerprint(cls, paths: Any) -> Dict[str, Any] - Compute schema, classifier, privacy config, and ledger signatures.
  - loadCache(cls, paths: Any) -> Dict[str, Any] - Load persisted cache if envFingerprint matches, else empty structure.
  - saveCache(cls, paths: Any, doc: Mapping[str, Any]) -> Path - Persist cache dictionary atomically to gitignored bundles directory.
  - chatSourceKey(cls, paths: Any, hdr: Mapping[str, Any]) -> Dict[str, Any] - Build lightweight (chat_id, turn_count, src_mtime_ns, updated_at) key.
  - filesSignature(cls, ana_dir: Path, dest_dir: Path) -> Dict[str, Optional[List[int]]] - Collect lightweight stat() signatures for the 5 files in both roots.
  - inspectFiles(cls, ana_dir: Path, dest_dir: Path, ver_int: int) -> Dict[str, Any] - Inspect 5-file readiness on disk and bundle its stat() signature.
  - classifyChat(cls, chat: Any, paths: Any, ledgers: Mapping[str, Any]) -> Dict[str, Any] - Run single-pass taint, archetype, stub, and bucket classification.
  - scanCatalog(cls, paths: Any, *, account: Optional[str] = None, chat_ids: Optional[Sequence[str]] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, version: int = 12, include_sprints: bool = False, include_duds: bool = False, progress: Any = None, load_chats_fn: Optional[Callable[..., Sequence[Any]]] = None, err_stream: Optional[TextIO] = None) -> Dict[str, Any] - Scan catalog using persistent cache, hydrating only missed chats.

### qs/lib/python/mxy/qs/takeout/gemini/corpus/HcipWaveChainer.py (671 lines, 29,277 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/corpus/TestHcipWaveChainer.py))

- Summary: End-to-end HCIP chat 5-file synthesis wave builder and stage-next chainer.
- WMC Imports: mxy.core (workspace), mxy.qs (privacy, takeout), mxy.qs.takeout.gemini (catalog, digest)
- Class HcipWaveChainer - Filters clean HCIP chats and chains non-truncated 5-file waves.
  - manifestPath(cls, paths: Any) -> Path - Return canonical hcip_chat_waves_manifest.json path.
  - statePath(cls, paths: Any) -> Path - Return canonical hcip_chat_waves_state.json cursor path.
  - isTainted(cls, chat: Any, paths: Optional[Any] = None) -> Tuple[bool, List[str]] - Return (is_sensitive, reasons) enforcing [X] and /x quarantine.
  - filterHcipChats(cls, paths: Any, *, account: Optional[str] = None, chat_ids: Optional[Sequence[str]] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, include_sprints: bool = False, include_duds: bool = False, progress: Any = None) -> Dict[str, Any] - Scan catalog via HcipWaveCache and hydrate only selected HCIP chats.
  - buildWaves(cls, paths: Any, *, account: Optional[str] = None, chat_ids: Optional[Sequence[str]] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, version: Optional[int] = None, include_sprints: bool = False, include_duds: bool = False, force: bool = False, materialize: bool = True, dry_run: bool = False, progress: Any = None, load_chats_fn: Optional[Callable[..., Sequence[Any]]] = None) -> Dict[str, Any] - Filter clean HCIP chats via cache, export transcripts, and build waves.
  - stageNext(cls, paths: Any, *, account: Optional[str] = None, chat_ids: Optional[Sequence[str]] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, version: Optional[int] = None, include_sprints: bool = False, include_duds: bool = False, force: bool = False, reset_state: bool = False, send: bool = False, chat_scope: Optional[str] = None, bridge_url: str = digest.ForensicPacker.DEFAULT_BRIDGE_URL, dry_run: bool = False, progress: Any = None, urlopen_fn: Optional[Callable[..., Any]] = None) -> Dict[str, Any] - Build missing transcripts/waves and stage the next pending HCIP wave.
  - formatStatus(cls, report: Mapping[str, Any], max_width: int = 80) -> str - Render <=80-col zero-backtick HCIP 5-file synthesis status report.
  - formatPreflight(cls, report: Mapping[str, Any], max_width: int = 80) -> str - Render <=80-col zero-backtick wave preflight table and receipts.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register the mqs chat hcip-waves subcommand parser.
  - runCli(cls, paths: Any, args: argparse.Namespace, *, urlopen_fn: Optional[Callable[..., Any]] = None) -> int - Execute mqs chat hcip-waves across status, preflight, and stage-next.

### qs/lib/python/mxy/qs/takeout/gemini/corpus/HcipWaveEmitter.py (394 lines, 18,776 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/corpus/TestHcipWaveEmitter.py))

- Summary: Expands non-truncated HCIP Layer-A/B entries, SPRINT waves, and CLI tables.
- WMC Imports: mxy.core (log, workspace), mxy.qs.takeout.gemini (digest)
- Class HcipWaveEmitter - Packs non-truncated HCIP Layer-A/Layer-B waves and renders tables.
  - expandLayerA(cls, items: Sequence[Mapping[str, Any]], paths: Any, force: bool = False) -> List[Dict[str, Any]] - Expand Layer-A items into non-truncated whole or turn-part entries.
  - expandLayerB(cls, items: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]] - Expand ready Layer-B items verbatim with zero _clipUtf8Lines cuts.
  - buildBatchSpec(cls, b_idx: int, entry: Mapping[str, Any], *, rubric_rel: str, pack_rel: str, ver_int: int, epoch: int, sha12: str) -> Dict[str, Any] - Build a <=800-char zero-backtick Section-6 BatchSpec for one entry.
  - resolveCtxFiles(cls, root: Path, layer: str, ver_int: int, rubric_rel: str, pack_rel: str) -> List[str] - Assemble <=10 existing context_files attaching full rubric bundle.
  - emitLayerWaves(cls, paths: Any, layer: str, entries: Sequence[Mapping[str, Any]], *, rubric_rel: str, ver_int: int, epoch: int, sha12: str, dry_run: bool) -> List[Dict[str, Any]] - Partition entries without truncation, validate schema, and emit waves.
  - formatStatus(cls, report: Mapping[str, Any], max_width: int = 80) -> str - Render <=80-col zero-backtick HCIP 5-file synthesis status report.
  - formatPreflight(cls, report: Mapping[str, Any], max_width: int = 80) -> str - Render <=80-col zero-backtick wave preflight table and receipts.

### qs/lib/python/mxy/qs/takeout/gemini/corpus/LegacyMigrator.py (416 lines, 16,203 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/corpus/TestLegacyMigrator.py))

- Summary: Idempotent legacy Layer-A summary.md migrator and paired epoch rotator.
- Class LegacyMigrator - Promotes legacy Layer-A summaries and rotates 5-file epoch artifacts.
  - parseLayerA(cls, markdown_text: str) -> Dict[str, Any] - Extract layer_a_epoch and prompt_sha12 from top header lines.
  - parseLayerB(cls, markdown_text: str) -> Dict[str, Any] - Extract project_version, layer_b_epoch, and prompt_sha12 from header.
  - isLegacyText(cls, markdown_text: str) -> bool - Return True if text carries [RECORDS_JSONL] or layer_a_epoch header.
  - isLegacySummary(cls, item_dir: Path) -> bool - Return True if summary.md is legacy Layer-A and analysis.md is absent.
  - nextFreeDest(legacy_dir: Path, base_stem: str) -> Path - Choose a collision-free archive filename inside _legacy_archive/.
  - formatRelPair(src_p: Path, dst_p: Path, projects_root: Optional[Path] = None) -> Tuple[str, str] - Format source and destination paths relative to projects_root.
  - promoteSummary(cls, item_dir: Path, dry_run: bool = False, projects_root: Optional[Path] = None) -> Optional[Dict[str, Any]] - Atomically promote legacy Layer-A summary.md to analysis.md.
  - promoteTree(cls, root_dir: Path, dry_run: bool = False, projects_root: Optional[Path] = None) -> List[Dict[str, Any]] - Scan item subdirectories under root_dir and promote legacy summaries.
  - rotateAnalysis(cls, item_dir: Path, min_epoch: int, dry_run: bool = False, projects_root: Optional[Path] = None, promote_first: bool = True) -> Optional[Dict[str, Any]] - Rotate analysis.md (or legacy summary.md) below min_epoch to archive.
  - rotateLayerBPair(cls, item_dir: Path, target_version: int, min_epoch: int = 1, dry_run: bool = False, projects_root: Optional[Path] = None, promote_legacy: bool = True) -> Optional[Dict[str, Any]] - Rotate superseded details.md and paired Layer-B1 summary.md.
  - hasRecordsLayerA(cls, item_dir: Path) -> bool - Return True when analysis.md (or legacy summary.md) has RECORDS_JSONL.
  - hasValidLayerA(cls, item_dir: Path) -> bool - Return True when item_dir has >=200B or RECORDS_JSONL Layer-A output.

### qs/lib/python/mxy/qs/takeout/gemini/corpus/ManifestBuilder.py (626 lines, 33,871 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/corpus/TestManifestBuilder.py))

- Summary: Builder for 2-turn meta-chat queues, AudioX manifests, and family digests.
- WMC Imports: mxy.core (workspace), mxy.qs.takeout.gemini (catalog, digest, model)
- Class ManifestBuilder - Exports meta-chat manifests, AudioX queues, and OPSEC-safe digests.
  - normWaveMode(cls, wave_mode: Optional[str] = None, summaries_only: bool = False, details_only: bool = False) -> str - Resolve and validate wave_mode across both, summaries_only, details_only.
  - loadTemplate(cls, projects_root: Path, rel_path: str) -> str - Load a canonical zero-backtick prompt template from config/prompts/.
  - renderTemplate(cls, template_text: str, variables: Mapping[str, Any]) -> str - Hydrate {{KEY}} placeholders while enforcing zero backticks.
  - resolveHcipFiles(cls, projects_root: Path, version: Optional[int] = None) -> List[str] - Resolve categorized HCIP baseline files via EpochArchiver.
  - classifySizing(cls, turn_count: int, transcript_bytes: int) -> str - Classify a chat as solo_substantive, solo_medium, or groupable_tiny.
  - buildChatManifest(cls, paths: Any, version: Optional[int] = None, account: Optional[str] = None, start_ymd: Optional[str] = None, end_ymd: Optional[str] = None, include_other: bool = False, force_reanalyze: bool = False, out_path: Optional[Path] = None, show_progress: bool = False, wave_mode: str = WAVE_MODE_BOTH, summaries_only: bool = False, details_only: bool = False, dry_run: bool = False, layer_a_epoch: int = DEFAULT_LAYER_A_EPOCH, reanalyze_below_epoch: Optional[int] = None, pilot: bool = False) -> Dict[str, Any] - Compile 2-turn, layer-separated, or 1-item pilot queue manifest.
  - buildAudioxQueue(cls, projects_root: Path, audiox_root: Path, project_label: str = 'Campus Innovation Park (HCIP)', version: Optional[int] = None, collections: Optional[Sequence[str]] = None, force_reanalyze: bool = False, out_path: Optional[Path] = None, wave_mode: str = WAVE_MODE_BOTH, summaries_only: bool = False, details_only: bool = False, dry_run: bool = False) -> Dict[str, Any] - Build synthesis queue across AudioX items targeting details.md.
  - renderFamilyDigest(cls, raw_lines_or_markdown: str, title: str = 'Campus Innovation Park — Co-Founder and Family Progress Digest') -> str - Render an OPSEC-filtered, zero-backtick family progress digest.

### qs/lib/python/mxy/qs/takeout/gemini/corpus/MegaChatSplitter.py (426 lines, 19,961 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/corpus/TestMegaChatSplitter.py))

- Summary: Splits >200 KB QS chat and AudioX transcripts into <=180 KB bounded parts.
- WMC Imports: mxy.core (workspace)
- Class MegaChatSplitter - Partitions oversized chat and AudioX transcripts into <=180 KB sprint parts.
  - splitParts(cls, transcript_md: str, context_md: str = '', max_part_bytes: Optional[int] = None) -> List[str] - Split an oversized transcript on turn boundaries with line fallback.
  - hasPartSummaries(part_paths: Sequence[Path], transcript_mtime: float) -> bool - Return True when every expected summary_part_XX_of_YY.md is fresh.
  - expandSession(cls, paths: Any, sess: Mapping[str, Any], max_single_bytes: Optional[int] = None, max_part_bytes: Optional[int] = None) -> Tuple[List[Tuple[Mapping[str, Any], str, int]], List[Tuple[Mapping[str, Any], str, int]]] - Return (normal_or_consolidated_entries, pass1_part_entries) <=200 KB.
  - expandAudioxItem(cls, projects_root: Path, audiox_root: Path, item: Mapping[str, Any], max_single_bytes: Optional[int] = None, max_part_bytes: Optional[int] = None) -> Tuple[List[Tuple[Mapping[str, Any], str, int]], List[Tuple[Mapping[str, Any], str, int]]] - Return (normal_or_consolidated_entries, pass1_part_entries) for AudioX.
  - buildPartBatch(cls, b_idx: int, sess: Mapping[str, Any], wave_pack_rel: str, projects_root: Optional[Path] = None) -> Dict[str, Any] - Build a <=800-char Section-6 BatchSpec for one Pass-1 mega-chat part.
  - buildAudioxBatch(cls, b_idx: int, item: Mapping[str, Any], wave_pack_rel: str, projects_root: Optional[Path] = None) -> Dict[str, Any] - Build a <=800-char Section-6 BatchSpec for one Pass-1 AudioX part.

### qs/lib/python/mxy/qs/takeout/gemini/corpus/SprintPacker.py (591 lines, 27,164 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/corpus/TestSprintPacker.py))

- Summary: Packs QS chat and AudioX queues into autonomous GemX SPRINT waves.
- WMC Imports: mxy.core (workspace)
- Class SprintPacker - Compiles GREEN-bounded wave bundles and Mode B SPRINT manifests.
  - validateSchema(cls, sprint_obj: Mapping[str, Any], projects_root: Path, virtual_files: Sequence[str] = ()) -> Dict[str, Any] - Validate a SPRINT dict against <=16-char ID and Section 6 rules.
  - resolveWaveCtx(cls, projects_root: Path, version: int, wave_pack_rel: str, stream: str = 'chat', wave_mode: str = ManifestBuilder.WAVE_MODE_BOTH) -> List[str] - Return <=10 existing context files ending with wave_pack_rel.
  - renderCaptureText(cls, sprint_obj: Mapping[str, Any]) -> str - Wrap a validated SPRINT JSON manifest in a 5-backtick text fence.
  - archivePreV29(cls, audiox_root: Path, version: int = 11, collections: Optional[Sequence[str]] = None) -> Dict[str, Any] - Move pre-v2.9 AudioX artifacts lacking RECORDS_JSONL to archive.
  - buildChatWaves(cls, paths: Any, manifest: Mapping[str, Any], version: int = 11, wave_mode: Optional[str] = None, dry_run: bool = False) -> List[Dict[str, Any]] - Write <=200 KB newest-first wave packs and SPRINT files for chats.
  - buildAudioxWaves(cls, projects_root: Path, audiox_root: Path, manifest: Mapping[str, Any], version: int = 11, wave_mode: Optional[str] = None, dry_run: bool = False) -> List[Dict[str, Any]] - Write <=200 KB AudioX wave packs and SPRINT files across modes.

### qs/lib/python/mxy/qs/takeout/gemini/corpus/StrategyChatExporter.py (611 lines, 26,268 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/corpus/TestStrategyChatExporter.py))

- WMC Imports: mxy.core (workspace), mxy.qs (privacy, takeout), mxy.qs.takeout.gemini (catalog, digest, store), mxy.qs (takeout)
- Class StrategyChatExporter - Exports tagged HCIP strategy chats into normalized 5-file folders.
  - defaultOutDir(cls, paths: Any) -> Path - Return default qs/data/hcip_chats root for normalized 5-file folders.
  - manifestPath(cls, paths: Any) -> Path - Return canonical qs/data/bundles/hcip_strategy_chats.json path.
  - stripBoilerplate(cls, prompt_md: str) -> str - Strip attached packs, discovery blocks, and code fences from prompt.
  - buildFolderSlug(cls, chat: Any) -> str - Build deterministic YYYYMMDD-slug-id8 folder name for one Chat.
  - classifyChat(cls, chat: Any, paths: Optional[Any] = None, sprint_ledgers: Optional[Mapping[str, Any]] = None, include_sprints: bool = False, max_tier: str = privacy.SensitivityClassifier.TIER_CONFIDENTIAL) -> Dict[str, Any] - Classify whether chat is an eligible HCIP strategy/architecture chat.
  - exportChatFolder(cls, chat: Any, paths: Any, match_info: Mapping[str, Any], output_dir: Optional[Path] = None, dry_run: bool = False, force: bool = False) -> Dict[str, Any] - Export one HCIP chat into its normalized 5-file transcript.md folder.
  - exportChats(cls, paths: Any, account: Optional[str] = None, chat_ids: Optional[Sequence[str]] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, include_sprints: bool = False, output_dir: Optional[str | Path] = None, manifest_path: Optional[str | Path] = None, dry_run: bool = False, progress: Any = None, force: bool = False, max_tier: str = privacy.SensitivityClassifier.TIER_CONFIDENTIAL) -> Dict[str, Any] - Filter HCIP strategy chats and incrementally export 5-file folders.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register zero-CWD export-hcip-chats subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute export-hcip-chats CLI subcommand and emit Output receipts.

### qs/lib/python/mxy/qs/takeout/gemini/corpus/WavePreflight.py (643 lines, 31,511 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/corpus/TestWavePreflight.py))

- Summary: Wave naming, Section-6 schema validation, Layer-B expansion, and preflight.
- WMC Imports: mxy.core (log), mxy.qs.takeout.gemini (catalog, digest)
- Class WavePreflight - Validates <=16-char wave schemas, expands Layer-B, and renders tables.
  - formatKb(byte_count: int) -> str - Format an integer byte count as a 1-decimal KB string.
  - isSafeRelPath(cls, rel_path: Any) -> bool - Return True when rel_path is a safe workspace-relative POSIX path.
  - validateSchema(cls, sprint_obj: Mapping[str, Any], projects_root: Path, virtual_files: Sequence[str] = ()) -> Dict[str, Any] - Validate a SPRINT dict against <=16-char ID and Section 6 rules.
  - formatWaveNaming(stream: str, mode: str, ver_int: int, w_idx: int, total_waves: int, item_count: int) -> Dict[str, str] - Return <=16-char sprint_id, pack/sprint filenames, title, banner.
  - expandDetails(cls, stream: str, base_root: Path, items: Sequence[Mapping[str, Any]], max_wave_bytes: int, reserve_bytes: int, paths: Optional[Any] = None) -> List[Tuple[Mapping[str, Any], str, int]] - Build newest-first Layer-B wave entries from analysis.md or legacy summary.md.
  - expandDrySession(cls, paths: Any, sess: Mapping[str, Any], max_single_bytes: int = MegaChatSplitter.MAX_SINGLE_ENTRY_BYTES, max_part_bytes: int = MegaChatSplitter.MAX_PART_CHUNK_BYTES) -> Tuple[List[Tuple[Mapping[str, Any], str, int]], List[Tuple[Mapping[str, Any], str, int]]] - Expand a QS chat session in memory for dry-run preflight.
  - measureStaticCtx(cls, projects_root: Path, context_files: Sequence[str], wave_pack_rel: str) -> Tuple[int, List[Dict[str, Any]]] - Sum on-disk UTF-8 byte sizes of static context_files.
  - summarizeWaves(cls, projects_root: Path, waves: Sequence[Mapping[str, Any]], stream: str = 'chat', wave_mode: str = ManifestBuilder.WAVE_MODE_BOTH) -> Dict[str, Any] - Compute static KB, wave KB, max entry KB, and induced Turn-1 KB.
  - renderTable(cls, report: Mapping[str, Any]) -> str - Render a zero-backtick ASCII induced-KB preflight table for stdout.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register the zero-CWD export-queue subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace, show_progress: Optional[bool] = None) -> int - Execute export-queue across 2-turn, layer, preflight, and pilot.

### qs/lib/python/mxy/qs/takeout/gemini/digest/ChatHtmlRenderer.py (652 lines, 32,061 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/digest/TestChatHtmlRenderer.py))

- Summary: Zero-CDN collapsible JSON and Raw/WYSIWYG Markdown HTML viewer for chats.
- WMC Imports: mxy.core (workspace), mxy.qs.takeout.gemini (catalog)
- Class ChatHtmlRenderer - Renders any chat.json mirror into a self-contained interactive HTML page.
  - renderMarkdown(cls, text: str) -> str - Safely render CommonMark subset to HTML with zero external CDNs.
  - renderJsonNode(cls, value: Any, *, key: str = 'chat', depth: int = 1, open_depth: int = 1) -> str - Recursively render JSON data as per-level collapsible details nodes.
  - loadChatDict(cls, source_path: str | Path) -> Dict[str, Any] - Load chat.json dictionary, dereferencing direct JSON pointers if needed.
  - resolveSource(cls, paths: Any, selector: str, account: Optional[str] = None) -> Dict[str, Any] - Resolve a chat.json file path, latest, @chat:id, exact ID, or prefix.
  - renderHtml(cls, chat_doc: Mapping[str, Any], *, source_label: str = '') -> str - Render a complete standalone HTML page for a chat.json dictionary.
  - openBrowser(html_path: Path, opener_fn: Optional[Callable[[str], Any]] = None) -> bool - Open rendered HTML path in the user's browser via injectable opener.
  - renderToFile(cls, paths: Any, selector: str, *, output_path: Optional[str | Path] = None, account: Optional[str] = None, open_browser: bool = False, opener_fn: Optional[Callable[[str], Any]] = None) -> Dict[str, Any] - Resolve chat JSON, render self-contained HTML, and write atomically.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register the qs chat html subcommand on a subparsers group.
  - runCli(cls, paths: Any, args: argparse.Namespace, *, opener_fn: Optional[Callable[[str], Any]] = None) -> int - Execute qs chat html and print JSON or concise Output receipt.

### qs/lib/python/mxy/qs/takeout/gemini/digest/DigestBundler.py (535 lines, 26,359 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/digest/TestDigestBundler.py))

- Summary: Compaction-safe Markdown digest bundler for archived multi-LLM chats.
- WMC Imports: mxy.core (workspace)
- Class DigestBundler - Renders prompts_only, compressed, prose, and full Markdown chat digests.
  - validateMode(cls, mode: str) -> str - Normalize and validate bundling mode.
  - normYmdBound(cls, raw_ymd: Optional[str]) -> Optional[str] - Normalize YYYY-MM-DD or YYYYMMDD into YYYY-MM-DD, or None.
  - parseTurnsFilter(cls, turns_spec: Optional[str]) -> Optional[List[Tuple[int, Optional[int]]]] - Parse 1-indexed turn range string (e.g. '1-5,12,18-') into spans.
  - estimateTokens(cls, text: str) -> int - Count or estimate Gemini tokens via workspace.GeminiTokenCounter.
  - formatBytes(byte_count: int) -> str - Format byte size concisely as B, KB, or MB.
  - formatTurnFiles(cls, turn: Any) -> str - Format Turn-k attachments as a zero-backtick 1-line metadata bullet.
  - collapseProbeMd(cls, prompt_markdown: str) -> str - Collapse pasted [PROBE] stdout dumps while keeping human notes.
  - collapseReadMd(cls, prompt_markdown: str) -> str - Collapse pasted [READ] file dumps while keeping human notes.
  - compressRespMd(cls, response: Any, max_prose_lines: int = 28, max_line_chars: int = 260) -> str - Distill a Response into headings, key bullets, and block receipts.
  - proseRespMd(cls, response: Any, max_code_lines: int = DEFAULT_MAX_PROSE_CODE_LINES) -> str - Preserve prose and tables while stubbing Mode B and long code.
  - selectChats(cls, chats: Sequence[Any], chat_ids: Optional[Sequence[str]] = None, start_ymd: Optional[str] = None, end_ymd: Optional[str] = None, query_regex: Optional[str] = None, min_turns: int = 1, exclude_auto_sprint: bool = False, limit_chats: Optional[int] = None, reverse: bool = False, turns_spec: Optional[str] = None) -> List[Tuple[Any, List[Any]]] - Filter and order (Chat, matching_turns) pairs for digest bundling.
  - renderChatSection(cls, chat: Any, turns: Sequence[Any], ordinal: int, total_chats: int, mode: str = MODE_COMPRESSED, collapse_probe_results: bool = True, include_thoughts: bool = True) -> str - Render a single Chat and its scoped Turns into Markdown.
  - defaultFilename(cls, mode: str, scope_slug: str, start_ymd: str, end_ymd: str, part_idx: Optional[int] = None, total_parts: Optional[int] = None) -> str - Build canonical gemini_{mode}_{scope}_{start}_to_{end} filename.
  - renderDigestParts(cls, selected: Sequence[Tuple[Any, List[Any]]], account: str, mode: str = MODE_COMPRESSED, collapse_probe_results: bool = True, scope_label: str = 'all', max_pack_kb: Optional[int] = None, include_thoughts: bool = True, max_tokens: Optional[int] = DEFAULT_MAX_TOKENS) -> Tuple[List[str], Dict[str, Any]] - Render selected chats into 1..N token-bounded Markdown digest parts.
  - bundleFromStore(cls, store: Any, output_dir_or_file: Optional[str | Path] = None, mode: str = MODE_COMPRESSED, chat_ids: Optional[Sequence[str]] = None, start_ymd: Optional[str] = None, end_ymd: Optional[str] = None, query_regex: Optional[str] = None, min_turns: int = 1, exclude_auto_sprint: bool = False, limit_chats: Optional[int] = None, reverse: bool = False, collapse_probe_results: bool = True, max_pack_kb: Optional[int] = None, include_thoughts: bool = True, turns_spec: Optional[str] = None, max_tokens: Optional[int] = DEFAULT_MAX_TOKENS) -> Dict[str, Any] - Select chats from IntermediaryStore and atomically write digests.

### qs/lib/python/mxy/qs/takeout/gemini/digest/FailureDigestor.py (739 lines, 50,860 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/digest/TestFailureDigestor.py))

- Summary: Compact failure-mode forensic digestor and velocity scorecard renderer.
- WMC Imports: mxy.core (workspace)
- Class FailureDigestor - Renders sprint forensic digests, 1-shot receipts, and velocity tables.
  - extractManifest(cls, response_md: str) -> Tuple[List[str], List[Dict[str, Any]]] - Extract Blueprint bullets before fence and batch roster from SPRINT.
  - summarizeModeB(cls, response: Any) -> str - Keep root-cause bullets and READ/PROBE blocks with 1-line receipts.
  - cleanDiagPrompt(cls, raw_prompt: str, seen_logs: Dict[str, int], turn_idx: int) -> str - Strip sprint boilerplate and slices while keeping failure signals.
  - stripGhostTurns(cls, turns: Sequence[Any]) -> Tuple[List[Any], List[Tuple[int, Any]]] - Exclude deduplicated 0.0s mirror ghost-replay turns from turns.
  - splitPostSprintTurns(cls, turns: Sequence[Any], setup_turns: int, batch_specs: Sequence[Mapping[str, Any]] = (), completed_at: Any = None) -> Tuple[List[Any], List[Tuple[int, Any]]] - Split turns into (active_sprint_turns, trailing_post_sprint_qa_turns).
  - computeActiveExec(cls, turns: Sequence[Any], started_at: Any = None, completed_at: Any = None, max_idle_gap_sec: float = MAX_IDLE_GAP_SEC) -> Optional[float] - Sum turn stopwatches or cap uninstrumented inter-turn idle gaps <=15m.
  - partitionEpisodes(cls, turns: Sequence[Any], setup_turns: int, batch_specs: Sequence[Mapping[str, Any]], completed_at: Any = None, ledger: Optional[Mapping[str, Any]] = None, engine_version: str = '', tier_cfg: Optional[Mapping[str, Any]] = None, sprint_kind: str = '') -> List[Dict[str, Any]] - Group active post-setup sprint turns into enriched batch episodes.
  - formatOneShot(cls, episode: Mapping[str, Any]) -> str - Render a single-line [PASS 1-SHOT] receipt for a clean 1-turn batch.
  - renderChatDigest(cls, chat: Any, metrics: Mapping[str, Any], raw_transcript_bytes: int = 0) -> Tuple[str, Dict[str, Any]] - Render a compact failure-mode forensic digest for one sprint chat.
  - exportChatDigest(cls, chat: Any, paths: Any, metrics: Mapping[str, Any], raw_transcript_bytes: int = 0, output_path: Optional[Path] = None) -> Dict[str, Any] - Render and atomically write qs/data/analysis/{chat_id}/failure_digest.md.
  - summarizeStopwatches(turns: Sequence[Any]) -> Dict[str, Any] - Aggregate 4-phase millisecond stopwatch metrics across turns.
  - renderScorecard(cls, metrics_rows: Sequence[Mapping[str, Any]]) -> str - Render a zero-backtick Sprint Velocity Scorecard Markdown table.

### qs/lib/python/mxy/qs/takeout/gemini/digest/ForensicPacker.py (743 lines, 41,626 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/digest/TestForensicPacker.py))

- Summary: One-command sprint forensic bundler, velocity scorecard, and dispatcher.
- WMC Imports: mxy.core (workspace), mxy.qs (takeout), mxy.qs.takeout.gemini (catalog, model)
- Class ForensicPacker - Bundles sprint digests with velocity scorecards and dispatches to MC.
  - parseSelectors(cls, raw_tokens: Optional[Sequence[str]]) -> List[str] - Parse space- and comma-separated chat selectors into unique tokens.
  - loadAuditState(cls, paths: Any, state_path: Optional[Path] = None) -> Dict[str, Any] - Load reviewed chat and sprint IDs from sprint_audit_state.json.
  - saveAuditState(cls, paths: Any, chat_ids: Sequence[str], sprint_ids: Sequence[str], state_path: Optional[Path] = None) -> Path - Merge and persist reviewed chat and sprint IDs atomically.
  - selectTargetIds(cls, paths: Any, chat_selectors: Optional[Sequence[str]] = None, last_n: Optional[int] = None, unreviewed: bool = False, account: Optional[str] = None, state_path: Optional[Path] = None, progress: Any = None) -> Tuple[List[str], Dict[str, Dict[str, Any]]] - Resolve selectors, --last N completed, and --unreviewed into IDs.
  - computeMetrics(cls, chat: Any, ledger: Optional[Mapping[str, Any]] = None) -> Dict[str, Any] - Compute active-exec vs wall-clock, B_chat continuation, ghost, and Q&A metrics.
  - renderScorecard(cls, metrics_rows: Sequence[Mapping[str, Any]]) -> str - Render a zero-backtick Sprint Velocity Scorecard Markdown table.
  - renderMultiPack(cls, scorecard_md: str, transcript_entries: Sequence[Tuple[str, str]], generated_at: Optional[str] = None) -> str - Render a # METACLAW MULTI-FILE PACK bundle with scorecard and files.
  - resolveMcScope(cls, paths: Any, account: Optional[str] = None) -> Optional[str] - Resolve the newest archived Sprint Mission Control chat pathname.
  - buildAuditPrompt(cls, pack_rel: str, sprint_count: int, projects_root: Optional[Path] = None) -> str - Build a zero-backtick forensic audit prompt for Mission Control.
  - dispatchToMc(cls, pack_rel: str, mode: str, prompt: str, chat_scope: Optional[str] = None, bridge_url: str = DEFAULT_BRIDGE_URL, urlopen_fn: Optional[Callable[..., Any]] = None) -> Dict[str, Any] - POST an enqueue stage or send request to /composer-queue.
  - packSprints(cls, paths: Any, chat_selectors: Optional[Sequence[str]] = None, last_n: Optional[int] = None, unreviewed: bool = False, account: Optional[str] = None, output_path: Optional[str | Path] = None, dispatch_mode: Optional[str] = None, chat_scope: Optional[str] = None, bridge_url: str = DEFAULT_BRIDGE_URL, state_path: Optional[Path] = None, urlopen_fn: Optional[Callable[..., Any]] = None, compact: bool = True, tier_audit: bool = False, progress: Any = None) -> Dict[str, Any] - Export digests, compute scorecard, write sprint_pack.txt, dispatch.

### qs/lib/python/mxy/qs/takeout/gemini/digest/ProseStubber.py (483 lines, 18,226 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/digest/TestProseStubber.py))

- Summary: Mode B block, READ/PROBE dump, and response compressor for chat digests.
- WMC Imports: mxy.qs.takeout.gemini (model)
- Class ProseStubber - Collapses READ/PROBE prompt dumps and stubs Mode B or long code blocks.
  - formatBytes(byte_count: int) -> str - Format byte size concisely as B, KB, or MB.
  - collapseProbeMd(cls, prompt_markdown: str) -> str - Collapse pasted [PROBE] stdout dumps while keeping human notes.
  - collapseReadMd(cls, prompt_markdown: str) -> str - Collapse pasted [READ] file dumps while keeping human notes.
  - compressRespMd(cls, response: Any, max_prose_lines: int = 28, max_line_chars: int = 260) -> str - Distill a Response into headings, key bullets, and block receipts.
  - stubMd(cls, raw_markdown: str, max_code_lines: int = DEFAULT_MAX_PROSE_CODE_LINES) -> str - Render response Markdown into MODE_PROSE with 1-line block stubs.
  - stubResponse(cls, response: Any, max_code_lines: int = DEFAULT_MAX_PROSE_CODE_LINES) -> str - Render a Response model into MODE_PROSE Markdown.

### qs/lib/python/mxy/qs/takeout/gemini/digest/SprintAuditWaveExporter.py (615 lines, 29,428 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/digest/TestSprintAuditWaveExporter.py))

- Summary: Layer-1 kind='audit' wave exporter and <=120 KB Layer-2 sprint reducer.
- WMC Imports: mxy.core (workspace), mxy.qs (takeout), mxy.qs.takeout.gemini (quota)
- Class SprintAuditWaveExporter - Exports Layer-1 kind='audit' waves and <=120 KB Layer-2 delta packs.
  - deltaPackPath(cls, paths: Any) -> Path - Return canonical qs/data/bundles/sprint_audit_delta_pack.txt path.
  - engineAuditPath(cls, paths: Any) -> Path - Return canonical qs/data/sprints/SPRINT_ENGINE_AUDIT.md path.
  - ensureEngineAuditDoc(cls, paths: Any) -> Path - Bootstrap qs/data/sprints/SPRINT_ENGINE_AUDIT.md when absent.
  - loadReducerTemplate(cls, projects_root: Optional[Path] = None) -> str - Load zero-backtick sprint_forensic_reducer.md strictly from root config.
  - renderReducerPrompt(cls, paths: Any, delta_rel: str, candidate_count: int) -> str - Hydrate zero-backtick Layer-2 reducer prompt for Seed or CLI dispatch.
  - exportAuditWaves(cls, paths: Any, account: Optional[str] = None, max_wave_bytes: int = MAX_WAVE_PACK_BYTES, force: bool = False, progress: Any = None) -> Dict[str, Any] - Export pre-seeded kind='audit' waves for uncarded non-1-shot sprints.
  - buildDeltaPack(cls, paths: Any, account: Optional[str] = None, output_path: Optional[str | Path] = None, max_bytes: int = MAX_DELTA_PACK_BYTES, export_waves: bool = True, mark_reviewed: bool = False, force_waves: bool = False, progress: Any = None) -> Dict[str, Any] - Compile <=120 KB Layer-2 incremental delta pack and optional waves.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register zero-CWD sprint-audit subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute qs_takeout.py sprint-audit and emit Output path receipts.

### qs/lib/python/mxy/qs/takeout/gemini/digest/SprintEpisodeLedger.py (692 lines, 32,147 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/digest/TestSprintEpisodeLedger.py))

- Summary: Incremental sub-300ms Layer-0 sprint episode JSONL ledger and Era Pareto.
- WMC Imports: mxy.core (workspace), mxy.qs (takeout), mxy.qs.takeout.gemini (catalog)
- Class SprintEpisodeLedger - Scans archived sprints into sprint_episodes.jsonl and Era Pareto tables.
  - ledgerPath(cls, paths: Any) -> Path - Return canonical qs/data/bundles/sprint_episodes.jsonl path.
  - paretoPath(cls, paths: Any) -> Path - Return canonical qs/data/bundles/sprint_era_pareto.md path.
  - inferEngineVersion(cls, chat: Any, ledger: Optional[Mapping[str, Any]] = None) -> str - Infer compact engine era or version slug from ledger and turns.
  - extractFailureSignals(cls, episode_turns: Sequence[Tuple[int, Any]]) -> Dict[str, Any] - Extract exact 422 tags, HTTP 409 count, failing verifiers, and tests.
  - buildChatEpisodes(cls, chat: Any, ledger: Optional[Mapping[str, Any]] = None, source_sig: str = '', tier_cfg: Optional[Mapping[str, Any]] = None, projects_root: Optional[Path] = None) -> List[Dict[str, Any]] - Extract enriched JSONL-ready episode rows for one sprint Chat.
  - loadEpisodes(cls, paths: Any, ledger_path: Optional[Path] = None) -> List[Dict[str, Any]] - Load persisted episode dictionaries from sprint_episodes.jsonl.
  - syncLedger(cls, paths: Any, account: Optional[str] = None, ledger_path: Optional[Path] = None, force: bool = False, clock_fn: Callable[[], float] = time.perf_counter, progress: Any = None) -> Dict[str, Any] - Scan archived sprints 1..N incrementally and upsert JSONL ledger.
  - summarizeEras(cls, episodes: Sequence[Mapping[str, Any]]) -> Dict[str, Any] - Aggregate Era velocity, model/gear buckets, and failure Pareto rows.
  - renderEraPareto(cls, summary: Mapping[str, Any], elapsed_ms: Optional[float] = None) -> str - Render strictly <=80-column, zero-backtick Era Pareto ASCII tables.
  - runEraPareto(cls, paths: Any, account: Optional[str] = None, output_path: Optional[str | Path] = None, force: bool = False, progress: Any = None) -> Dict[str, Any] - Upsert sprint_episodes.jsonl, compile Era Pareto report, and persist.

### qs/lib/python/mxy/qs/takeout/gemini/digest/ThrashDetector.py (605 lines, 27,196 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/digest/TestThrashDetector.py))

- Summary: Incremental sprint ghost-draft, duplicate-chip, and wasted-token detector.
- WMC Imports: mxy.core (workspace), mxy.qs (takeout)
- Class ThrashDetector - Detects sprint ghost repairs, duplicate chips, errors, and token waste.
  - ledgerPath(cls, paths: Any) -> Path - Return canonical qs/data/bundles/sprint_thrash_ledger.jsonl path.
  - paretoPath(cls, paths: Any) -> Path - Return canonical qs/data/bundles/sprint_thrash_pareto.md path.
  - detectDupChips(cls, turn: Any) -> List[str] - Return deduplicated '(1)'/'(2)' duplicate attachment chip labels.
  - detectCannedError(cls, turn: Any) -> Optional[str] - Classify empty, halt, platform-error, or refusal turns.
  - detectGhostRepair(cls, prev_turn: Optional[Any], cur_turn: Any, active_batch_id: Optional[str] = None, completed_epoch: Optional[float] = None, saw_post_gate: bool = False) -> Optional[str] - Return ghost-repair subtype when a repair prompt is spurious.
  - analyzeChat(cls, chat: Any, ledger: Optional[Mapping[str, Any]] = None, source_sig: str = '') -> Dict[str, Any] - Analyze one sprint Chat for ghost repairs, chips, era, and waste.
  - loadLedger(cls, paths: Any, ledger_path: Optional[Path] = None) -> List[Dict[str, Any]] - Load persisted per-sprint thrash dictionaries from JSONL ledger.
  - syncLedger(cls, paths: Any, account: Optional[str] = None, ledger_path: Optional[Path] = None, force: bool = False, clock_fn: Callable[[], float] = time.perf_counter, progress: Any = None) -> Dict[str, Any] - Incrementally scan sprint chats and upsert sprint_thrash_ledger.jsonl.
  - summarizeThrash(cls, rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any] - Aggregate sprint thrash counts, era scorecard, and Pareto rows.
  - renderPareto(cls, summary: Mapping[str, Any], top_n: int = 8, elapsed_ms: Optional[float] = None) -> str - Render <=80-column zero-backtick Sprint Thrash Pareto tables.
  - runAudit(cls, paths: Any, account: Optional[str] = None, output_path: Optional[str | Path] = None, force: bool = False, progress: Any = None) -> Dict[str, Any] - Sync sprint thrash ledger, compile <=80-col Pareto report, and save.

### qs/lib/python/mxy/qs/takeout/gemini/digest/ThrashEraScorer.py (403 lines, 19,349 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/digest/TestThrashEraScorer.py))

- Summary: Pre- vs. post-v1.13.33 sprint thrash era classifier and scorecard renderer.
- Class ThrashEraScorer - Computes pre- vs. post-v1.13.33 ghost-draft and dup-chip scorecards.
  - fmtTok(count: int) -> str - Format an integer token count into a compact <=8-char ASCII label.
  - parseSemver(cls, raw_ver: Optional[str]) -> Optional[Tuple[int, int, int]] - Extract (major, minor, patch) tuple from a version string or None.
  - classifyEra(cls, raw_ver: Optional[str], cutoff: Tuple[int, int, int] = CUTOFF_VERSION) -> str - Classify engine_version into pre-v1.13.33 or post-v1.13.33 cohort.
  - resolveVersion(cls, chat: Any, ledger: Optional[Mapping[str, Any]] = None) -> str - Resolve engine_version from sprint ledger metadata or chat turns.
  - enrichTargets(cls, paths: Any, ledger_by_cid: Dict[str, Dict[str, Any]], sigs: Dict[str, str]) -> None - Backfill explicit ledger engine_version onto target dicts and sigs.
  - scoreCohort(cls, era: str, rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any] - Aggregate ghost-repair, duplicate-chip, and waste metrics for era.
  - compareEras(cls, rows: Sequence[Mapping[str, Any]], cutoff: Tuple[int, int, int] = CUTOFF_VERSION) -> Dict[str, Any] - Compare pre- vs. post-v1.13.33 ghost-draft and dup-chip thrash.
  - buildCauseRows(causes: Mapping[Tuple[str, str], Dict[str, int]], total_tokens: int) -> List[Dict[str, Any]] - Rank thrash and repair causes by descending wasted tokens.
  - summarizeThrash(cls, rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any] - Aggregate sprint thrash counts, era scorecard, and Pareto rows.
  - renderEraScorecard(cls, era_comp: Mapping[str, Any]) -> List[str] - Render <=80-col pre- vs. post-v1.13.33 thrash comparison subtable.
  - renderTopSprints(cls, top_rows: Sequence[Mapping[str, Any]]) -> List[str] - Render <=80-column top offending sprints subtable lines.
  - renderPareto(cls, summary: Mapping[str, Any], top_n: int = 8, elapsed_ms: Optional[float] = None) -> str - Render <=80-col zero-backtick Thrash Pareto and Era Scorecard.

### qs/lib/python/mxy/qs/takeout/gemini/digest/TierAuditAnalyzer.py (681 lines, 32,581 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/digest/TestTierAuditAnalyzer.py))

- Summary: Empirical batch tier-efficiency, repair-tax, and model_tiers.json analyzer.
- WMC Imports: mxy.qs.takeout.gemini (quota)
- Class TierAuditAnalyzer - Groups sprint batch episodes by model, gear, file bucket, and edit mode.
  - fileCountBucket(file_count: int) -> str - Bucket expected or emitted file count into 1-2, 3-4, or 5+.
  - classifyPatchVsFile(channels: Sequence[str]) -> str - Classify episode write channels into PATCH, FILE, MIXED, or NONE.
  - inferTurnModel(cls, turn: Any, batch_spec: Optional[Mapping[str, Any]] = None, tier_cfg: Optional[Mapping[str, Any]] = None, engine_version: str = '', sprint_kind: str = 'impl', consecutive_strikes: int = 0) -> Tuple[str, str] - Resolve (model_slug, provenance_source) from turn, slash, and ledger.
  - enrichEpisode(cls, episode: Mapping[str, Any], batch_spec: Optional[Mapping[str, Any]] = None, tier_cfg: Optional[Mapping[str, Any]] = None, engine_version: str = '', sprint_kind: str = 'impl', ledger: Optional[Mapping[str, Any]] = None) -> Dict[str, Any] - Attach model_slug, provenance, AST impact, TTFT, tok/s, 422, and USD.
  - loadTierConfig(cls, projects_root: Optional[Path] = None) -> Dict[str, Any] - Read config/model_tiers.json read-only when present on disk.
  - recommendTiers(cls, bucket_rows: Sequence[Mapping[str, Any]], current_config: Optional[Mapping[str, Any]] = None) -> List[str] - Generate zero-backtick config/model_tiers.json tuning recommendations.
  - auditEpisodes(cls, episodes: Sequence[Mapping[str, Any]], projects_root: Optional[Path] = None) -> Dict[str, Any] - Group enriched episodes by bucket and 5 canonical worker cohorts.
  - renderWorkerCard(cls, audit_report: Mapping[str, Any]) -> str - Render <=80-col 4-Neon vs. 4-Carbon Worker Velocity Scorecard.
  - renderAuditTable(cls, audit_report: Mapping[str, Any]) -> str - Render <=80-column zero-backtick empirical tier-audit Markdown report.

### qs/lib/python/mxy/qs/takeout/gemini/digest/TranscriptExporter.py (584 lines, 27,326 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/digest/TestTranscriptExporter.py))

- Summary: Lossless per-chat transcript.md exporter with 6-tick turn isolation and disk receipts.
- WMC Imports: mxy.core (workspace), mxy.qs.takeout.gemini (catalog, model)
- Class TranscriptExporter - Exports qs/data/analysis/{chat_id}/transcript.md with prose, tables, and disk receipts.
  - normSha256(text: str) -> str - Compute 64-hex SHA-256 over LF-normalized text with trailing LF.
  - resolveSafePath(projects_root: Path, raw_rel_path: str) -> Optional[Path] - Resolve a relative Mode B path inside projects_root safely.
  - verifyFileBlock(cls, projects_root: Path, raw_arg: str, body_lines: Sequence[str]) -> Dict[str, Any] - Compare an emitted [FILE:...] payload against live disk.
  - verifyPatchBlock(cls, projects_root: Path, raw_arg: str, body_lines: Sequence[str]) -> Dict[str, Any] - Verify whether surgical [PATCH:...] hunks match live disk.
  - formatReceiptLine(cls, receipt: Mapping[str, Any]) -> str - Render a zero-backtick 1-line receipt for an elided FILE or PATCH.
  - debloatPromptMd(cls, raw_prompt: str) -> str - Strip stamps, normalize NBSP/ZWSP, and collapse READ/PROBE dumps.
  - debloatResponseMd(cls, raw_response: str, projects_root: Path) -> Tuple[str, List[Dict[str, Any]]] - Keep assistant prose/tables while stubbing Mode B and bulk fences.
  - renderTranscript(cls, chat: Any, projects_root: Path) -> Tuple[str, Dict[str, Any]] - Render lossless 6-tick-isolated transcript.md and metadata dict.
  - exportChat(cls, chat: Any, paths: Any, output_path: Optional[Path] = None) -> Dict[str, Any] - Render and atomically write qs/data/analysis/{chat_id}/transcript.md.
  - exportCatalog(cls, paths: Any, account: Optional[str] = None, chat_ids: Optional[Sequence[str]] = None, start_ymd: Optional[str] = None, end_ymd: Optional[str] = None, include_workers: bool = False, include_duds: bool = False, show_progress: bool = False) -> Dict[str, Any] - Export transcript.md across archived chats matching filters.

### qs/lib/python/mxy/qs/takeout/gemini/model/Chat.py (542 lines, 20,771 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/model/TestChat.py))

- Summary: Chronologically stitched Gemini Chat model and conversation telemetry.
- Class Chat - Represents a multi-turn Gemini conversation stitched by chat_id.
  - __init__(self, chat_id: str, account: str = '', url: str = '', turns: Optional[Sequence[Any]] = None, title: str = '', snapshot_ids: Optional[Sequence[str]] = None, capture_source: str = CAPTURE_TAKEOUT, sprint_id: Optional[str] = None, parent_chat_id: Optional[str] = None, account_email: Optional[str] = None, gaia_user_id: Optional[str] = None, url_user_slot: Optional[str] = None, title_history: Optional[Sequence[Mapping[str, Any]]] = None, provider: Optional[str] = None) -> None - Initialize Chat with provider, provenance metadata, and turns.
  - upsertTurn(self, turn: Any) -> bool - Insert a new turn or merge an existing turn; return mutated flag.
  - backfillMeta(self, other: 'Chat') -> bool - Backfill missing optional chat-level fields non-destructively.
  - dedupTurns(self) -> Dict[str, Any] - Collapse duplicate twin turns in place and restore prompts.
  - mergeChat(self, other: 'Chat') -> Dict[str, Any] - Union-merge turns and missing optional fields from other Chat.
  - alignTurns(self, other: 'Chat') -> Dict[str, Any] - Align deduplicated copies of self and other turns read-only.
  - auditConflicts(self, other: 'Chat') -> List[Dict[str, Any]] - Compare turns against other by content alignment read-only.
  - inferTitle(cls, turns: Sequence[Any], max_chars: int = 96) -> str - Derive concise human-readable title from Turn-1 prompt or files.
  - title(self) -> str - Return explicit chat title if set, else inferred Turn-1 title.
  - applyTitle(self, new_title: str, reason: str = 'audit', updated_at: str = '', source: str = 'ChatTitleAuditor') -> bool - Update explicit chat title and append lineage to title_history.
  - firstTurnAt(self) -> Optional[str] - Return earliest turn local ISO timestamp, or None.
  - lastTurnAt(self) -> Optional[str] - Return latest turn local ISO timestamp, or None.
  - dateSpanYmd(self) -> Tuple[Optional[str], Optional[str]] - Return (earliest_ymd, latest_ymd), preferring epoch>0 dates.
  - summaryStats(self) -> Dict[str, Any] - Compute aggregate prompt, thinking, response, and token stats.
  - toDict(self) -> Dict[str, Any] - Serialize Chat to its canonical Tier-2 JSON dictionary.
  - fromDict(cls, raw: Mapping[str, Any]) -> 'Chat' - Hydrate Chat from its serialized Tier-2 JSON dictionary.

### qs/lib/python/mxy/qs/takeout/gemini/model/ChatMerger.py (384 lines, 15,135 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/model/TestChatMerger.py))

- Summary: Turn deduplication, content alignment, and stats collaborator for Chat.
- WMC Imports: mxy.core (workspace)
- Class ChatMerger - Executes cross-source turn dedup, DP alignment, audits, and stats.
  - dedupTurns(cls, turns: Sequence[Any], prefix_chars: int = CROSS_SOURCE_PREFIX_CHARS) -> Dict[str, Any] - Collapse duplicate twin turns and restore unclipped prompts.
  - dpAlignAnchors(cls, seq_a: Sequence[Any], seq_b: Sequence[Any], prefix_chars: int = CROSS_SOURCE_PREFIX_CHARS) -> List[Tuple[int, int, Dict[str, Any]]] - Compute order-preserving content-matched anchor turn pairs.
  - alignTurns(cls, self_chat: Any, other_chat: Any) -> Dict[str, Any] - Align deduplicated copies of two Chats without mutating either.
  - auditConflicts(cls, self_chat: Any, other_chat: Any) -> List[Dict[str, Any]] - Compare turns across two Chats by content alignment read-only.
  - inferTitle(cls, turns: Sequence[Any], max_chars: int = 96) -> str - Derive concise human-readable title from Turn-1 prompt or files.
  - summaryStats(cls, chat: Any) -> Dict[str, Any] - Compute aggregate prompt, thinking, response, file, and tok stats.

### qs/lib/python/mxy/qs/takeout/gemini/model/Prompt.py (169 lines, 6,155 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/model/TestPrompt.py))

- Summary: User prompt model for a Google Takeout Gemini Apps conversational turn.
- WMC Imports: mxy.core (workspace), mxy.qs (takeout)
- Class Prompt - Represents user prompt Markdown, attachments, and workflow flags.
  - __init__(self, markdown: str, attachments: Optional[Sequence[Any]] = None, declared_attachment_count: Optional[int] = None, declared_generated_media_count: int = 0, prompt_gear: Optional[str] = None, sha256: str = '', token_count: Optional[int] = None, token_count_source: Optional[str] = None, token_counter: Optional[Any] = None) -> None - Normalize prompt Markdown and compute digest, tokens, and flags.
  - normGear(cls, raw_gear: Optional[str]) -> Optional[str] - Normalize a gear token to XHIGH, HIGH, MED, LOW, or NONE.
  - leadingGear(cls, markdown: str) -> Optional[str] - Extract leading XHIGH, HIGH, MED, LOW, or NONE gear tag if present.
  - attachmentNames(self) -> List[str] - Return logical filenames of all prompt attachments in order.
  - toDict(self) -> Dict[str, Any] - Serialize Prompt to a JSON-compatible dictionary.
  - fromDict(cls, raw: Mapping[str, Any], token_counter: Optional[Any] = None) -> 'Prompt' - Hydrate Prompt from a parsed JSON dictionary.

### qs/lib/python/mxy/qs/takeout/gemini/model/Response.py (287 lines, 10,503 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/model/TestResponse.py))

- Summary: Model response representation and structural metadata extractor.
- WMC Imports: mxy.core (workspace), mxy.qs (takeout)
- Class Response - Represents response Markdown, generated media, and telemetry.
  - __init__(self, markdown: str, media_attachments: Optional[Sequence[Any]] = None, code_block_count: Optional[int] = None, capture_channels: Optional[Sequence[str]] = None, emitted_files: Optional[Sequence[str]] = None, telemetry: Optional[Mapping[str, Any]] = None, sha256: str = '', token_count: Optional[int] = None, token_count_source: Optional[str] = None, token_counter: Optional[Any] = None) -> None - Normalize response Markdown and extract tokens and telemetry.
  - countCodeBlocks(cls, markdown: str) -> int - Count top-level CommonMark backtick-fenced code blocks accurately.
  - parseTelemetry(cls, markdown: str) -> Optional[Dict[str, Any]] - Extract Context Telemetry metrics from trailing 2048 chars first.
  - extractMeta(cls, markdown: str) -> Dict[str, Any] - Extract code block count, Mode B channels, files, and telemetry.
  - toDict(self) -> Dict[str, Any] - Serialize Response to a JSON-compatible dictionary.
  - fromDict(cls, raw: Mapping[str, Any], token_counter: Optional[Any] = None) -> 'Response' - Hydrate Response from a parsed JSON dictionary.

### qs/lib/python/mxy/qs/takeout/gemini/model/ThinkingTokenCalibrator.py (303 lines, 13,512 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/model/TestThinkingTokenCalibrator.py))

- Summary: Model-family thinking-token and >200k tiered KV-discount calibrator.
- Class ThinkingTokenCalibrator - Calibrates internal thinking tokens and <=200k vs >200k KV API costs.
  - resolveFamily(cls, raw_model: Optional[str] = None) -> str - Map raw model label or slug to 4-carbon, 4-neon, 4-hydrogen, or fallback.
  - normGear(cls, raw_gear: Optional[str]) -> str - Normalize thinking gear string into XHIGH, HIGH, MED, LOW, or NONE.
  - extractThoughtSec(cls, turn: Any, gear: str, cumulative_input_tokens: int) -> Dict[str, Any] - Derive effective reasoning seconds from thought_duration_sec or 4-phase TTFT.
  - summaryFloorTokens(cls, visible_thinking_tokens: int, thinking_markdown: Optional[str], family: str, gear: str) -> int - Estimate minimum internal thinking tokens from visible summary length.
  - calibrateTurn(cls, turn: Any, gear: str, cumulative_input_tokens: int, tok_per_sec: float = 75.0, model_slug: Optional[str] = None) -> Dict[str, Any] - Calibrate billed internal thinking tokens across stopwatch, model, and summary.
  - splitTierCosts(cls, gt_200k: bool, uncached_input_usd: float, kv_cached_input_usd: float, visible_output_usd: float, calibrated_output_usd: float) -> Dict[str, float] - Split <=200k vs >200k tiered USD and implicit KV-cache hit discount.
  - attachmentExt(cls, attachment: Any) -> str - Resolve normalized lowercase extension across attachment fields.
  - parseAudioSpanSec(cls, raw_name: Optional[str]) -> Optional[float] - Parse _HHhMMmSSs_to_HHhMMmSSs chunk duration in seconds or None.
  - estimateAudioTokens(cls, attachment: Any) -> Optional[int] - Estimate 32-tok/sec audio tokens or return None for non-audio.

### qs/lib/python/mxy/qs/takeout/gemini/model/Turn.py (594 lines, 26,482 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/model/TestTurn.py))

- Summary: Single prompt-response-thinking Turn model within a Gemini Chat.
- WMC Imports: mxy.core (workspace), mxy.qs (takeout)
- Class Turn - Represents one timestamped prompt, thinking trace, and response turn.
  - __init__(self, chat_id: str, timestamp_iso: str, timestamp_utc: str, timestamp_epoch: float, date_ymd: str, prompt: Any, response: Any, timestamp_raw: str = '', turn_id: str = '', turn_index: Optional[int] = None, details_url: str = '', cell_sha256: str = '', snapshot_ids: Optional[Sequence[str]] = None, thinking_markdown: Optional[str] = None, thought_duration_sec: Optional[float] = None, step_headings: Optional[Sequence[str]] = None, capture_source: str = CAPTURE_TAKEOUT, sprint_id: Optional[str] = None, account_email: Optional[str] = None, gaia_user_id: Optional[str] = None, url_user_slot: Optional[str] = None, prompt_tokens: Optional[int] = None, thinking_tokens: Optional[int] = None, response_tokens: Optional[int] = None, total_tokens: Optional[int] = None, token_count_source: Optional[str] = None, token_counter: Optional[Any] = None, staged_at_ms: Optional[int] = None, sent_at_ms: Optional[int] = None, first_chunk_at_ms: Optional[int] = None, completed_at_ms: Optional[int] = None, provider: Optional[str] = None, model_slug: Optional[str] = None) -> None - Initialize Turn with provider, model_slug, thinking, and tokens.
  - normProvider(cls, raw_provider: Optional[str]) -> str - Normalize provider to gemini, claude, chatgpt, or grok.
  - normSource(cls, raw_source: Optional[str]) -> str - Normalize capture_source to live, harvest, or google_takeout.
  - computeId(chat_id: str, timestamp_utc: str, prompt_sha256: str) -> str - Compute deterministic 24-hex turn_id from chat, UTC ts, and hash.
  - normPrompt(cls, raw_markdown: str, max_chars: Optional[int] = None) -> str - Normalize prompt Markdown across Takeout HTML and GemX DOM.
  - matchPrompts(cls, raw_a: str, raw_b: str, max_clipped_chars: int = 20, min_anchor_chars: int = 28, prefix_chars: int = 160) -> Dict[str, Any] - Match normalized prompts allowing clipped leading characters.
  - detectDivergence(cls, turn_a: 'Turn', turn_b: 'Turn', prefix_chars: int = 160) -> Optional[Dict[str, Any]] - Return conflict dict when same-slot turns diverge materially.
  - allAttachments(self) -> List[Any] - Return combined prompt attachments and response media items.
  - upgradePrompt(self, other: 'Turn') -> bool - Restore unclipped prompt Markdown while keeping DOM response.
  - upgradeResponse(self, other: 'Turn') -> bool - Upgrade response when cleaner GemX DOM or fuller prose arrives.
  - backfillFrom(self, other: 'Turn') -> bool - Backfill missing optional fields, provider, model_slug, and epoch.
  - mergeFrom(self, other: 'Turn') -> bool - Idempotently union-merge provenance, prompts, and responses.
  - ttftMs(self) -> Optional[int] - Return millisecond latency from sent_at_ms to first_chunk_at_ms.
  - streamMs(self) -> Optional[int] - Return millisecond duration from first_chunk_at_ms to completed.
  - turnWallMs(self) -> Optional[int] - Return end-to-end millisecond wall duration for this turn.
  - toDict(self) -> Dict[str, Any] - Serialize Turn to a JSON-compatible dictionary.
  - fromDict(cls, raw: Mapping[str, Any]) -> 'Turn' - Hydrate Turn from a parsed JSON dictionary with provider default.

### qs/lib/python/mxy/qs/takeout/gemini/model/TurnMergePolicy.py (730 lines, 26,471 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/model/TestTurnMergePolicy.py))

- Summary: Cross-format turn deduplication, ms epoch upgrade, and redaction guards.
- Class TurnMergePolicy - Evaluates HTML/JSON twin turns, ms epoch upgrades, and redactions.
  - hasSubsecPrecision(cls, turn_or_utc: Any, timestamp_epoch: Optional[float] = None) -> bool - Return True when a Turn or (utc_str, epoch) has sub-second time.
  - tsMatchCrossFmt(cls, epoch_a: float, epoch_b: float, max_dt_sec: float = CROSS_FORMAT_MAX_DT_SEC) -> bool - Return True when two positive UTC epochs fall within max_dt_sec.
  - upgradeTsPrecision(cls, target: 'Turn', incoming: 'Turn', max_dt_sec: float = CROSS_FORMAT_MAX_DT_SEC) -> bool - Backfill missing epochs or upgrade 1s timestamps to float ms.
  - stripFencedCode(cls, markdown: str) -> str - Remove fenced code blocks so prose redaction checks skip code.
  - hasCitationRedact(cls, text: str) -> bool - Return True when text contains Takeout standalone-dot redactions.
  - isRedactedPair(cls, turn_a: 'Turn', turn_b: 'Turn') -> bool - Return True when exactly one turn carries citation redactions.
  - shouldUpgradeResp(cls, existing: 'Turn', incoming: 'Turn') -> bool - Return True iff incoming.response should replace existing safely.
  - normPromptMatch(cls, raw_markdown: str, max_chars: Optional[int] = None) -> str - Normalize prompt Markdown across Takeout HTML and GemX DOM.
  - stripStamps(cls, raw_markdown: str) -> str - Strip leading gear tags, protocol KV stamps, and telemetry.
  - canPairAsTwins(cls, cand: 'Turn', inc: 'Turn', allow_index_shift: bool = False, prefix_chars: int = 160) -> Optional[Dict[str, Any]] - Return prompt match metadata when cand and inc are logical twins.
  - matchClippedPrompt(cls, raw_a: str, raw_b: str, max_clipped_chars: int = 20, min_anchor_chars: int = 28, prefix_chars: int = 160) -> Dict[str, Any] - Match normalized prompts allowing dropped leading characters.
  - selectBestTwin(cls, candidates: Iterable['Turn'], turn: 'Turn', allow_index_shift: bool = True, prefix_chars: int = 160) -> Tuple[Optional['Turn'], Optional[Dict[str, Any]]] - Return (best_candidate, match_meta) across candidates or None.
  - detectDivergence(cls, turn_a: 'Turn', turn_b: 'Turn', prefix_chars: int = 160) -> Optional[Dict[str, Any]] - Return conflict dict when same-slot turns diverge materially.

### qs/lib/python/mxy/qs/takeout/gemini/quota/ChatInspector.py (574 lines, 28,510 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/quota/TestChatInspector.py))

- Summary: Single-chat 4-way per-turn provenance and AI Studio cost inspector.
- WMC Imports: mxy.core (workspace), mxy.qs.takeout.gemini (catalog, model, store)
- Class ChatInspector - Compares Takeout, GemX Live, Harvest, Merged turns, and API costs.
  - __init__(self, paths: Optional[Any] = None, clock_fn: Optional[Callable[[], float]] = None) -> None - Bind Paths and optional deterministic epoch clock callback.
  - resolveChat(self, selector: str = 'latest', account: Optional[str] = None) -> Tuple[str, str] - Resolve latest, exact, prefix, >=6-hex suffix, or sprint_id.
  - loadCanonical(self, account: str, chat_id: str) -> Optional[Any] - Hydrate union-merged canonical Chat from mirror and Tier-2 stores.
  - sourceMatrix(self, account: str, chat_id: str, canonical: Any) -> Tuple[List[Dict[str, Any]], Dict[str, Any]] - Align canonical Turn 1..N with 3-source provenance and fallbacks.
  - inspectChat(self, selector: str = 'latest', account: Optional[str] = None, turn_index: Optional[int] = None, diff_only: bool = False) -> Dict[str, Any] - Build 4-way turn comparison and per-turn AI Studio cost report.
  - formatReport(cls, report: Mapping[str, Any]) -> str - Render <=80-column zero-backtick 4-way chat inspection report.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register zero-CWD inspect-chat subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace, clock_fn: Optional[Callable[[], float]] = None) -> int - Execute inspect-chat subcommand and emit <=80-col output or JSON.

### qs/lib/python/mxy/qs/takeout/gemini/quota/CostCalibrator.py (587 lines, 28,326 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/quota/TestCostCalibrator.py))

- Summary: Cumulative multi-turn Gemini API cost, KV-cache, and thinking calibrator.
- WMC Imports: mxy.qs.takeout.gemini (model)
- Class CostCalibrator - Calibrates hidden reasoning tokens and models uncached vs KV API USD.
  - __init__(self, input_usd_per_mtok: float = DEFAULT_INPUT_USD_PER_MTOK, output_usd_per_mtok: float = DEFAULT_OUTPUT_USD_PER_MTOK, kv_storage_usd_per_mtok_hr: float = DEFAULT_KV_STORAGE_USD_PER_MTOK_HR, default_tok_per_sec: float = DEFAULT_STREAM_TOK_PER_SEC) -> None - Bind base <=200k API token rates, KV hold rate, and stream speed.
  - rateCardFor(cls, model_slug: Optional[str] = None) -> Dict[str, Any] - Return normalized pricing and decode-speed card for model_slug.
  - calibrateRate(cls, turns: Sequence[Any], default_rate: float = DEFAULT_STREAM_TOK_PER_SEC) -> Dict[str, Any] - Estimate median output decode tok/sec from streamMs samples.
  - estimateThinking(cls, turn: Any, gear: str, cumulative_input_tokens: int, tok_per_sec: float = DEFAULT_STREAM_TOK_PER_SEC, model_slug: Optional[str] = None) -> Dict[str, Any] - Calibrate hidden reasoning tokens from stopwatch, model, trace, or gear.
  - priceTurn(cls, delta_input_tokens: int, cached_prefix_tokens: int, visible_output_tokens: int, calibrated_output_tokens: int, gap_sec: Optional[float] = None, input_usd_per_mtok: float = DEFAULT_INPUT_USD_PER_MTOK, output_usd_per_mtok: float = DEFAULT_OUTPUT_USD_PER_MTOK, kv_storage_usd_per_mtok_hr: float = DEFAULT_KV_STORAGE_USD_PER_MTOK_HR, model_slug: Optional[str] = None) -> Dict[str, Any] - Compute <=200k vs >200k uncached and optimal KV-cached turn USD.
  - enrichTurns(self, chat: Any, base_rows: Sequence[Mapping[str, Any]], tok_per_sec: Optional[float] = None) -> List[Dict[str, Any]] - Replay Turn 1..N history to attach cumulative tokens and costs.
  - emptySummary(cls) -> Dict[str, Any] - Construct zeroed cumulative token, tier-split, and API USD dict.
  - addCostRow(cls, summary: Dict[str, Any], row: Mapping[str, Any]) -> None - Add one enriched turn row into a mutable cumulative cost summary.
  - summarizeRows(cls, rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any] - Aggregate enriched turn rows and round USD totals to 4 decimals.
  - normPlanSpecs(cls, plan_specs: Sequence[PlanSpecInput] = DEFAULT_SUBSCRIPTION_PLANS) -> List[Tuple[str, float]] - Normalize float tiers or (label, monthly_usd) pairs into tuples.
  - planRoiMatrix(cls, cost_summary: Mapping[str, Any], span_days: float, plan_specs: Sequence[PlanSpecInput] = DEFAULT_SUBSCRIPTION_PLANS, fallback_total_tokens: int = 0) -> List[Dict[str, Any]] - Compute pro-rated and 30-day ROI across AI Pro and AI Ultra plans.
  - chatSubShares(cls, cost_summary: Mapping[str, Any], plan_specs: Sequence[PlanSpecInput] = CHAT_SUB_PLANS) -> List[Dict[str, Any]] - Compute chat API USD percentage of 20, 100, and 200 USD plans.
  - columnLegend(cls) -> List[str] - Return <=80-col zero-backtick glossary lines for quota reports.

### qs/lib/python/mxy/qs/takeout/gemini/quota/ImpactParser.py (429 lines, 18,764 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/quota/TestImpactParser.py))

- Summary: Mode-B block, AST/regex symbol, and hunk parser for WorkImpactScorer.
- Class ImpactParser - Parses Mode-B FILE/PATCH blocks, Python/JS symbols, and ledger sets.
  - normRelPath(raw_path: Any) -> str - Normalize a workspace-relative POSIX path token.
  - isClassSymbol(sym: str) -> bool - Return True when symbol names a class rather than a method or fn.
  - extractBlocks(cls, markdown: str) -> List[Dict[str, Any]] - Extract settled closed Mode B FILE (with PARTs) and PATCH blocks.
  - parseSymbols(cls, rel_path: str, body: str, parent_cls: str = '') -> Dict[str, int] - Parse Python or JS classes and methods into symbol -> line_span.
  - parsePatchUnits(cls, rel_path: str, body: str) -> List[Dict[str, Any]] - Split a Mode B PATCH payload into symbol-attributed hunk units.
  - extractLedgerSets(cls, raw_ledger: Optional[Mapping[str, Any]]) -> Tuple[Set[str], Set[str], bool] - Extract (created_files, external_writes, has_created_meta) read-only.
  - applyFileBlock(cls, rel: str, blk: Mapping[str, Any], is_rep: bool, state: Dict[str, Any]) -> int - Record one settled FILE block into state and return churn LOC.
  - applyPatchBlock(cls, rel: str, blk: Mapping[str, Any], is_rep: bool, state: Dict[str, Any]) -> Tuple[int, int] - Record one settled PATCH block and return (gross_lines, churn_lines).
  - tallyImpact(cls, state: Mapping[str, Any], l_created: Set[str], l_writes: Set[str], has_c_meta: bool) -> Dict[str, Any] - Reconcile created vs. patched files, net LOC, and symbol tallies.

### qs/lib/python/mxy/qs/takeout/gemini/quota/QuotaFormatter.py (539 lines, 27,854 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/quota/TestQuotaFormatter.py))

- Summary: Compact <=80-column zero-backtick ASCII formatter for QuotaReporter.
- Class QuotaFormatter - Renders <=80-column quota, per-chat, single-chat, and ROI tables.
  - fmtTok(count: int) -> str - Format an integer token count into a compact <=6-char ASCII label.
  - renderProviders(cls, report: Mapping[str, Any]) -> List[str] - Render <=80-column per-provider chat, turn, token, and USD rows.
  - renderByModel(cls, report: Mapping[str, Any]) -> List[str] - Render <=80-column per-model turn, token, tok/s, and USD table.
  - renderWindows(cls, report: Mapping[str, Any]) -> List[str] - Render <=80-column peak rolling window and daily rollup tables.
  - renderCostRoi(cls, report: Mapping[str, Any]) -> Tuple[List[str], List[str]] - Render <=80-col Cumulative API Cost Matrix and Tier ROI tables.
  - renderByChat(cls, report: Mapping[str, Any]) -> List[str] - Render <=80-col ranked per-chat AI Studio cost rollup table.
  - renderChatTurns(cls, report: Mapping[str, Any], verbose: bool = False) -> str - Render <=80-col single- or multi-chat turn-by-turn cost report.
  - renderGlidepath(cls, report: Mapping[str, Any]) -> List[str] - Render <=80-col 7-day 90%-cap weekly glidepath and batch capacity.
  - formatReport(cls, report: Mapping[str, Any], verbose: bool = False) -> str - Render strictly <=80-column, zero-backtick quota and cost report.

### qs/lib/python/mxy/qs/takeout/gemini/quota/QuotaGraphRenderer.py (624 lines, 35,388 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/quota/TestQuotaGraphRenderer.py))

- Summary: Pure-Python zero-CDN interactive SVG token and AI Studio cost renderer.
- WMC Imports: mxy.core (workspace)
- Class QuotaGraphRenderer - Renders zero-CDN interactive SVG token and AI Studio cost charts.
  - ultraBreakEvenUsd(cls, monthly_usd: float = ULTRA_MONTHLY_USD) -> float - Compute daily break-even USD for a monthly subscription plan.
  - defaultOutPath(cls, paths: Any, report: Mapping[str, Any], explicit_out: Optional[str | Path] = None) -> Path - Resolve explicit output HTML path or canonical bundles filename.
  - buildChatSeries(cls, chat_detail: Mapping[str, Any]) -> Dict[str, Any] - Build dual-axis per-turn token and cumulative USD time series.
  - buildDailySeries(cls, report: Mapping[str, Any], ultra_monthly_usd: float = ULTRA_MONTHLY_USD) -> Dict[str, Any] - Build rolling daily token, AI Studio USD, and Ultra ROI series.
  - renderChatSvg(cls, series: Mapping[str, Any], chart_id: str = 'chat-0') -> str - Render interactive dual-axis Per-Chat SVG with X-axis toggle data.
  - renderDailySvg(cls, daily_series: Mapping[str, Any], chart_id: str = 'daily-0') -> str - Render dual-axis Per-Day SVG with $6.54/day AI Ultra break-even.
  - renderRoiBanner(cls, daily_series: Mapping[str, Any]) -> str - Render Net ROI summary cards against $199/mo Google AI Ultra.
  - renderHtml(cls, report: Mapping[str, Any], title: Optional[str] = None, portal_nav_html: str = '') -> str - Render complete self-contained zero-CDN HTML5 quota graphs page.
  - exportHtml(cls, paths: Any, report: Mapping[str, Any], output_path: Optional[str | Path] = None, title: Optional[str] = None) -> Dict[str, Any] - Atomically write rendered zero-CDN HTML bundle and return receipt.

### qs/lib/python/mxy/qs/takeout/gemini/quota/QuotaReporter.py (683 lines, 42,548 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/quota/TestQuotaReporter.py))

- Summary: Offline 5-hour rolling quota, per-chat AI Studio cost, and ROI analyzer.
- WMC Imports: mxy.core (workspace), mxy.qs.takeout.gemini (catalog, digest, model, store)
- Class QuotaReporter - Computes rolling windows, per-chat and per-turn API USD, and tier ROI.
  - __init__(self, paths: Optional[Any] = None, clock_fn: Optional[Callable[[], float]] = None, input_usd_per_mtok: float = DEFAULT_INPUT_USD_PER_MTOK, output_usd_per_mtok: float = DEFAULT_OUTPUT_USD_PER_MTOK, tier_usd_list: Sequence[float] = DEFAULT_TIER_USD_LIST) -> None - Bind Paths, injectable epoch clock, and API/subscription pricing.
  - timeBounds(cls, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, days: float = DEFAULT_DAYS, now_epoch: Optional[float] = None) -> Dict[str, Any] - Resolve canonical UTC epoch and YYYY-MM-DD bounds for queries.
  - turnGear(cls, turn: Any) -> str - Resolve normalized thinking gear (HIGH, MED, LOW, or NONE).
  - attTokens(cls, attachment: Any) -> int - Estimate deterministic Gemini input tokens for an Attachment.
  - turnTelemetry(cls, turn: Any, account: str = '', provider: Optional[str] = None) -> Dict[str, Any] - Decompose provider, model_slug, tokens, and stream tok/sec.
  - peakWindows(cls, turn_rows: Sequence[Mapping[str, Any]], window_hours: float = DEFAULT_WINDOW_HOURS, top_windows: int = DEFAULT_TOP_WINDOWS, input_usd_per_mtok: float = DEFAULT_INPUT_USD_PER_MTOK, output_usd_per_mtok: float = DEFAULT_OUTPUT_USD_PER_MTOK) -> List[Dict[str, Any]] - Select up to top_windows non-overlapping peak sliding windows.
  - dailyRollups(cls, turn_rows: Sequence[Mapping[str, Any]], input_usd_per_mtok: float = DEFAULT_INPUT_USD_PER_MTOK, output_usd_per_mtok: float = DEFAULT_OUTPUT_USD_PER_MTOK) -> List[Dict[str, Any]] - Group verified turn rows into ascending YYYY-MM-DD daily rollups.
  - subRoi(cls, total_tokens: int, total_api_usd: float, span_days: float, tier_usd_list: Sequence[float] = DEFAULT_TIER_USD_LIST, cost_summary: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]] - Compute pro-rated and 30-day ROI across AI Pro and AI Ultra tiers.
  - chatCosts(self, chat_selector: Any, account: Optional[str] = None, provider: Optional[str] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None) -> Dict[str, Any] - Compute Turn 1..N AI Studio costs for explicit chat selector(s).
  - analyze(self, account: Optional[str] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, days: float = DEFAULT_DAYS, window_hours: float = DEFAULT_WINDOW_HOURS, top_windows: int = DEFAULT_TOP_WINDOWS, provider: Optional[str] = None, by_chat: bool = False, top_chats: Optional[int] = None, chat_selector: Any = None, model_filter: Optional[str] = None, by_model: bool = False, include_turns: bool = False, weekly_pct: Optional[float] = None, five_hour_pct: Optional[float] = None, weekly_cap_pct: float = 90.0, reset_anchor: Optional[str] = None) -> Dict[str, Any] - Analyze rolling quota windows, per-chat/model costs, and ROI.
  - formatReport(cls, report: Mapping[str, Any], verbose: bool = False) -> str - Render strictly <=80-column, zero-backtick quota and cost report.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register zero-CWD quota subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace, clock_fn: Optional[Callable[[], float]] = None) -> int - Execute qs_takeout.py quota and emit <=80-col output and receipts.

### qs/lib/python/mxy/qs/takeout/gemini/quota/QuotaSeriesBuilder.py (289 lines, 13,573 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/quota/TestQuotaSeriesBuilder.py))

- Summary: Time-series data projection and Ultra ROI math for QuotaGraphRenderer.
- Class QuotaSeriesBuilder - Projects per-chat turns and daily rollups into dual-axis chart series.
  - ultraBreakEvenUsd(cls, monthly_usd: float = ULTRA_MONTHLY_USD) -> float - Compute daily break-even USD for a monthly subscription plan.
  - niceCeil(raw_max: float, fallback: float = 1.0) -> float - Round positive axis maxima up to clean 1/1.5/2/2.5/5/10 grid steps.
  - chooseOutScale(cls, peak_in: int, peak_out: int) -> int - Select a clean visual multiplier for Output+Thinking overlays.
  - buildChatSeries(cls, chat_detail: Mapping[str, Any]) -> Dict[str, Any] - Build dual-axis per-turn token and cumulative USD time series.
  - buildDailySeries(cls, report: Mapping[str, Any], ultra_monthly_usd: float = ULTRA_MONTHLY_USD) -> Dict[str, Any] - Build rolling daily token, AI Studio USD, and Ultra ROI series.

### qs/lib/python/mxy/qs/takeout/gemini/quota/SprintQuotaCalibrator.py (684 lines, 38,713 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/quota/TestSprintQuotaCalibrator.py))

- Summary: Empirical per-tier 5-hour Gemini quota burn calibrator for sprint queues.
- WMC Imports: mxy.core (workspace), mxy.qs (takeout), mxy.qs.takeout.gemini (catalog, digest, store)
- Class SprintQuotaCalibrator - Correlates sprint batch turns, token burn, and 5-hour usage deltas.
  - __init__(self, paths: Optional[Any] = None, clock_fn: Optional[Callable[[], float]] = None) -> None - Bind Paths and injectable UTC epoch clock.
  - calibrationPath(cls, paths: Any) -> Path - Return canonical gitignored qs/data/quota_calibration.json path.
  - loadTierConfig(cls, projects_root: Optional[Path] = None) -> Dict[str, Any] - Read tracked config/model_tiers.json with built-in tier defaults.
  - normModelGear(cls, raw_model: Optional[str] = None, raw_gear: Optional[str] = None, raw_tier: Optional[str] = None, tier_cfg: Optional[Mapping[str, Any]] = None) -> Dict[str, str] - Normalize raw model, gear, and tier to canonical 3-model x 4-gear.
  - extractUsageObs(cls, turn: Any, extra_meta: Optional[Mapping[str, Any]] = None) -> Dict[str, Optional[float]] - Extract 5-hour usage percentage snapshots or deltas from metadata.
  - correlateDeltas(cls, turn_records: Sequence[Mapping[str, Any]], window_hours: float = DEFAULT_WINDOW_HOURS) -> List[Dict[str, Any]] - Correlate consecutive within-window 5h usage readings into turn burn.
  - calibrate(self, account: Optional[str] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, days: float = DEFAULT_DAYS, window_hours: float = DEFAULT_WINDOW_HOURS, cap_pct: float = DEFAULT_DRAIN_CAP_PCT, output_path: Optional[str | Path] = None, write_output: bool = True, progress: Any = None) -> Dict[str, Any] - Calibrate per-tier 5-hour quota burn and persist calibration JSON.
  - estimateDrain(cls, report: Mapping[str, Any], batches: Any, tier: str = 'mechanical', model: Optional[str] = None, gear: Optional[str] = None, current_usage_pct: float = 0.0, cap_pct: Optional[float] = None, include_setup: bool = False) -> Dict[str, Any] - Estimate 5-hour quota burn and 80%-cap drain readiness for batches.
  - formatTable(cls, report: Mapping[str, Any]) -> str - Render aligned <=80-col zero-backtick per-tier 5-hour burn tables.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register zero-CWD calibrate-quota subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace, clock_fn: Optional[Callable[[], float]] = None) -> int - Execute qs_takeout.py calibrate-quota and emit <=80-col receipts.

### qs/lib/python/mxy/qs/takeout/gemini/quota/TurnExtractor.py (287 lines, 11,690 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/quota/TestTurnExtractor.py))

- Summary: Raw turn CommonMark extractor across Gemini mirrors and Tier-2 JSON.
- WMC Imports: mxy.core (workspace), mxy.qs.takeout.gemini (catalog, store)
- Class TurnExtractor - Resolves one chat turn and renders raw prompt, thinking, or response.
  - __init__(self, paths: Optional[Any] = None, clock_fn: Optional[Callable[[], float]] = None) -> None - Bind Paths and optional deterministic epoch clock callback.
  - splitAnchor(cls, raw_selector: str) -> Tuple[str, Optional[str]] - Split optional trailing #TurnK anchor from a raw chat selector.
  - parseTurnSpec(cls, turn_spec: Optional[str | int], total_turns: int) -> int - Resolve 1-based turn index, 'last', or negative offset in 1..N.
  - chooseFence(cls, text: str, min_ticks: int = 3) -> str - Return a backtick fence strictly longer than any inner run.
  - wrapFence(cls, text: str, info_tag: str = 'markdown') -> str - Wrap raw Markdown text inside a collision-safe N+1 backtick fence.
  - resolveChat(self, selector: str = 'latest', account: Optional[str] = None) -> Tuple[str, str] - Resolve latest, exact, prefix, >=6-hex suffix, or sprint_id.
  - extractTurn(self, selector: str = 'latest', turn_spec: Optional[str | int] = None, account: Optional[str] = None) -> Dict[str, Any] - Resolve chat turn reading mirror Markdown first and JSON fallback.
  - formatOutput(cls, extracted: Mapping[str, Any], include_prompt: bool = False, include_thinking: bool = False, all_parts: bool = False, fence: bool = False) -> str - Render selected turn part(s) as raw CommonMark or N+1 fenced block.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register zero-CWD turn subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace, clock_fn: Optional[Callable[[], float]] = None) -> int - Execute qs_takeout.py turn subcommand and emit raw Markdown.

### qs/lib/python/mxy/qs/takeout/gemini/quota/WeeklyGlidepathCalculator.py (480 lines, 19,006 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/quota/TestWeeklyGlidepathCalculator.py))

- Summary: 7-day 90%-cap weekly quota glidepath, carryover, and batch capacity model.
- Class WeeklyGlidepathCalculator - Models 168-hour weekly quota glidepath, carryover, and batch capacity.
  - __init__(self, paths: Optional[Any] = None, clock_fn: Optional[Callable[[], float]] = None, tzinfo: Optional[datetime.tzinfo] = None) -> None - Bind Paths, injectable epoch clock, and optional local timezone.
  - parseAnchor(cls, raw_anchor: Optional[str] = None) -> Dict[str, Any] - Parse a weekly reset anchor like 'Tue 22:32' into weekday and time.
  - cycleWindow(cls, now_epoch: Optional[float] = None, reset_anchor: Optional[str] = None, tzinfo: Optional[datetime.tzinfo] = None) -> Dict[str, Any] - Resolve active 168-hour cycle start, end, elapsed hours, and day.
  - loadSnapshot(cls, paths: Optional[Any] = None) -> Dict[str, Any] - Load latest read-only scraped quota snapshot if present on disk.
  - loadBurnRates(cls, paths: Optional[Any] = None) -> Dict[str, Any] - Load per-batch 5h and weekly burn rates from calibration or priors.
  - buildSchedule(cls, window: Mapping[str, Any], cap_pct: float = DEFAULT_CAP_PCT, actual_weekly_pct: Optional[float] = None, daily_rollups: Optional[Sequence[Mapping[str, Any]]] = None) -> List[Dict[str, Any]] - Build Day 1..7 target vs. actual raw % and carryover schedule.
  - batchCapacity(cls, remaining_weekly_pct: Optional[float], burn_rates: Mapping[str, Any], five_hour_pct: Optional[float] = None, five_hour_cap_pct: float = DEFAULT_5H_CAP_PCT) -> List[Dict[str, Any]] - Estimate remaining Neon MED, Neon HIGH, and Carbon HIGH batches.
  - calculate(self, weekly_pct: Optional[float] = None, five_hour_pct: Optional[float] = None, cap_pct: float = DEFAULT_CAP_PCT, reset_anchor: Optional[str] = None, daily_rollups: Optional[Sequence[Mapping[str, Any]]] = None, five_hour_cap_pct: float = DEFAULT_5H_CAP_PCT) -> Dict[str, Any] - Compute full 7-day weekly glidepath, carryover, and batch capacity.

### qs/lib/python/mxy/qs/takeout/gemini/quota/WorkImpactScorer.py (666 lines, 33,155 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/quota/TestWorkImpactScorer.py))

- Summary: AST and Mode-B sprint work-output, self-churn, and KV-USD impact scorer.
- WMC Imports: mxy.core (workspace), mxy.qs (takeout), mxy.qs.takeout.gemini (digest)
- Class WorkImpactScorer - Correlates Mode-B AST symbols, self-repair churn, and KV-cached USD.
  - ledgerPath(cls, paths: Any) -> Path - Return canonical qs/data/bundles/sprint_work_impact.jsonl path.
  - reportPath(cls, paths: Any) -> Path - Return canonical qs/data/bundles/sprint_work_impact.md path.
  - extractBlocks(cls, markdown: str) -> List[Dict[str, Any]] - Extract settled closed Mode B FILE (with PARTs) and PATCH blocks.
  - parseSymbols(cls, rel_path: str, body: str, parent_cls: str = '') -> Dict[str, int] - Parse Python or JS classes and methods into symbol -> line_span.
  - parsePatchUnits(cls, rel_path: str, body: str) -> List[Dict[str, Any]] - Split a Mode B PATCH payload into symbol-attributed hunk units.
  - scoreChat(cls, chat: Any, ledger: Optional[Mapping[str, Any]] = None, source_sig: str = '') -> Dict[str, Any] - Compute AST/Mode-B work output, self-churn, and dual USD/symbol.
  - scoreEpisode(cls, episode: Mapping[str, Any]) -> Dict[str, Any] - Compute per-episode net AST methods, classes, LOC, and active hours.
  - loadLedger(cls, paths: Any, ledger_path: Optional[Path] = None) -> List[Dict[str, Any]] - Load persisted sprint work-impact rows from sprint_work_impact.jsonl.
  - syncLedger(cls, paths: Any, account: Optional[str] = None, ledger_path: Optional[Path] = None, force: bool = False, clock_fn: Callable[[], float] = time.perf_counter, progress: Any = None) -> Dict[str, Any] - Incrementally score sprints into sprint_work_impact.jsonl.
  - summarizeImpact(cls, rows: Sequence[Mapping[str, Any]]) -> Dict[str, Any] - Aggregate work-output, self-churn, and dual visible/calibrated USD.
  - renderTable(cls, summary: Mapping[str, Any], top_n: int = 20, elapsed_ms: Optional[float] = None) -> str - Render <=80-column zero-backtick Sprint Impact vs. Busy-Work table.
  - runAudit(cls, paths: Any, account: Optional[str] = None, output_path: Optional[str | Path] = None, force: bool = False, progress: Any = None) -> Dict[str, Any] - Sync sprint work-impact ledger, render <=80-col report, and persist.

### qs/lib/python/mxy/qs/takeout/gemini/store/ActivityParser.py (589 lines, 24,013 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/store/TestActivityParser.py))

- Summary: Parser for Google Takeout My Activity/Gemini Apps HTML and JSON snapshots.
- WMC Imports: mxy.qs (takeout), mxy.qs.takeout.gemini (model)
- Class ActivityParser - Splits Gemini Apps MyActivity cells into Chats, Turns, and Events.
  - resolveTzinfo(cls, tz_token: str) -> datetime.timezone - Resolve a Takeout timezone abbreviation or UTC/GMT offset.
  - parseTimestamp(cls, raw_ts: str) -> Dict[str, Any] - Parse localized HTML or ISO-8601 UTC timestamps into epoch fields.
  - extractChatId(cls, details_url: Optional[str]) -> Optional[str] - Extract lowercase chat_id from a Gemini web conversation URL.
  - splitPromptedHtml(cls, body_html: str) -> Dict[str, Any] - Split a Prompted HTML cell into prompt, attachments, ts, and body.
  - parseEventCell(cls, cell: Any, snapshot_id: str = '') -> Dict[str, Any] - Parse Canvas creation, feedback, draft selection, and tool cells.
  - parseCell(cls, cell: Any, dir_index: Optional[Mapping[str, Any]] = None, claimed_filenames: Optional[Set[str]] = None, snapshot_id: str = '') -> Tuple[Optional[Any], Optional[Dict[str, Any]]] - Parse one ActivityCell into (Turn, None) or (None, event_dict).
  - parseCellsToChats(cls, cells: Iterable[Any], account: str = '', snapshot_id: str = '', dir_index: Optional[Mapping[str, Any]] = None) -> Dict[str, Any] - Stream ActivityCells into chronological Chat objects and Events.
  - parseSnapshotDir(cls, activity_dir: str | Path, account: str, snapshot_id: str, cas_store: Optional[Any] = None, archive_files: bool = False, archive_unlinked_tokens: bool = True, compact_html: bool = False, remove_original_html: bool = False, stream_cas_dir: Optional[str | Path] = None, dry_run: bool = False, delta_shas: Optional[Set[str]] = None) -> Dict[str, Any] - Parse a Takeout Gemini Apps folder and archive CAS links.

### qs/lib/python/mxy/qs/takeout/gemini/store/ChatMirrorStore.py (656 lines, 40,776 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/store/TestChatMirrorStore.py))

- Summary: Non-destructive Write-If-Missing Markdown and JSON mirror store for chats.
- WMC Imports: mxy.core (archive, workspace), mxy.qs (takeout), mxy.qs.takeout.gemini (model)
- Class ChatMirrorStore - Persists Write-If-Missing UTF-8 Markdown mirrors and syncs Tier-2 store.
  - __init__(self, paths: Optional[Any] = None, account: str = '', cas_store: Optional[Any] = None) -> None - Bind Paths, target account slug, and fallback-safe CasArchiveStore.
  - resolveAccountSlug(cls, paths: Any, account: str = '', account_email: str = '', gaia_user_id: str = '', url_user_slot: str = '') -> str - Resolve a safe account directory slug from account or identity.
  - ensureGitignored(self, account: Optional[str] = None) -> Path - Ensure qs/data/.gitignore exists outside tracked source trees.
  - sanitizeChatUid(cls, raw_chat_id: str) -> str - Validate and normalize chat_id into a lowercase safe stem.
  - chatMirrorDir(self, chat_id: str) -> Path - Return {mirror_root}/{chat_uid} directory path.
  - turnMirrorDir(self, chat_id: str, turn_index: int) -> Path - Return {mirror_root}/{chat_uid}/turns/{NNN} directory path.
  - abortedAttemptDir(self, chat_id: str, attempt_index: int) -> Path - Return {mirror_root}/{chat_uid}/attempts/{MM}_aborted path.
  - directMirrorPath(self, chat_id: str) -> Path - Return account-agnostic qs/data/gemini/mirrors/{uid}/chat.json.
  - syncDirectLink(self, chat_id: str, canonical_chat_json: Optional[Path] = None) -> Path - Maintain lexical relative symlink at directMirrorPath(chat_id).
  - buildTurnPayload(cls, chat_id: str, raw_turn: Mapping[str, Any], default_index: int = 1, default_source: str = model.Turn.CAPTURE_GEMX_LIVE, chat_meta: Optional[Mapping[str, Any]] = None) -> Any - Hydrate a Turn model from a GemX payload or serialized Turn dict.
  - archiveChat(self, payload: Mapping[str, Any], sync_intermediary: bool = True) -> Dict[str, Any] - Persist a multi-turn chat with Write-If-Missing and symlink sync.
  - recordAbortedTurn(self, chat_id: str, payload: Mapping[str, Any]) -> Dict[str, Any] - Snapshot an aborted streaming turn into attempts/{MM}_aborted/.
  - archiveTurn(self, payload: Mapping[str, Any], sync_intermediary: bool = True) -> Dict[str, Any] - Archive one settled live turn or snapshot an aborted attempt.
  - loadMirroredChat(self, chat_id: str) -> Optional[Any] - Load Chat from account mirror, direct link, or IntermediaryStore.
  - archivedTurnNums(self, chat_id: str) -> List[int] - Return sorted 1-based archived turn numbers in O(1).
  - hudTurnStatus(self, chat_id: str, expected_total: Optional[int] = None) -> Dict[str, Any] - Return O(1) HUD T{k}/{N} archived-turn status metadata.
  - listArchivedChats(self) -> List[Dict[str, Any]] - List metadata summaries across mirrored and intermediary chats.

### qs/lib/python/mxy/qs/takeout/gemini/store/ChatSyncAuditor.py (638 lines, 33,709 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/store/TestChatSyncAuditor.py))

- Summary: Content-aligned cross-source Gemini chat auditor and repair coordinator.
- WMC Imports: mxy.core (log, workspace), mxy.qs (takeout), mxy.qs.takeout.gemini (catalog, model)
- Class ChatSyncAuditor - Audits and repairs cross-source Gemini chat divergences cleanly.
  - hydrateMirrorTurns(cls, mirror_dir: Path, m_chat: Any) -> bool - Backfill missing thinking traces from turns/{NNN}/thinking.md.
  - findOrphanTurnDirs(cls, mirror_dir: Path, valid_turn_count: int) -> List[Path] - Return sorted turns/{NNN} subdirectories outside 1..valid_turn_count.
  - pruneOrphanDirs(cls, mirror_dir: Path, valid_turn_count: int) -> int - Delete orphan trailing turns/{NNN} folders and return pruned count.
  - syncMirrorDir(cls, mirror_dir: Path, chat: Any) -> Dict[str, int] - Write deduplicated chat.json and turns/001..N files atomically.
  - inspectSingleChat(cls, chat: Any, store_side: str, mirror_dir: Optional[Path] = None) -> List[Dict[str, Any]] - Inspect a standalone mirror or intermediary Chat for twins/orphans.
  - compareChatPair(cls, m_chat: Any, i_chat: Any, mirror_dir: Optional[Path] = None) -> List[Dict[str, Any]] - Compare mirror and intermediary Chats by content alignment.
  - reconcileChatPair(cls, account: str, mirror_dir: Path, m_chat: Any, i_chat: Optional[Any]) -> Tuple[Any, Dict[str, int]] - Deduplicate, heal date shadows, collapse suffixes, and reconcile stores.
  - findStaleDayRows(cls, store: 'IntermediaryStore', chats_by_id: Mapping[str, Any]) -> List[Dict[str, Any]] - Find stale gemini_turn records in days/*.jsonl absent from chats.
  - auditStore(cls, store: 'IntermediaryStore', mirror_root: Optional[Path] = None, repair: bool = False, fix_hygiene: bool = False, dry_run: bool = False, progress: Any = None, progress_every: Optional[int] = None) -> Dict[str, Any] - Audit and optionally repair cross-source conflicts and mirror hygiene.
  - formatAuditReport(cls, audit: Mapping[str, Any]) -> str - Render a zero-backtick human-readable summary of auditStore().
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register the zero-CWD sync-audit subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute qs_takeout.py sync-audit across discovered local accounts.

### qs/lib/python/mxy/qs/takeout/gemini/store/DateShadowHealer.py (659 lines, 31,292 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/store/TestDateShadowHealer.py))

- Summary: Content-aligned harvest date-shadow healer and dry-run state builder.
- WMC Imports: mxy.core (workspace), mxy.qs.takeout.gemini (model)
- Class DateShadowHealer - Heals harvest fallback dates from Takeout timestamps and builds sims.
  - loadSlotRecords(cls, mirror_dir: Path) -> List[Dict[str, Any]] - Load raw turns/{NNN} folder records with on-disk Markdown text.
  - assembleChat(cls, mirror_dir: Path, report: Mapping[str, Any], inter_chat: Optional[Any], prov_doc: Optional[Mapping[str, Any]], clean_turn_fn: Callable[[Any], Tuple[Any, List[str], List[str]]], hint_slot_fn: Callable[[Any], Optional[int]]) -> Tuple[Any, Set[int]] - Build healed, cleaned, slot-ordered Chat in memory without disk I/O.
  - findShadows(cls, turns: Sequence[Any], inter_chat: Optional[Any] = None, prov_doc: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]] - Detect content-aligned harvest_date_shadow turns read-only.
  - healTurns(cls, turns: Sequence[Any], inter_chat: Optional[Any] = None, prov_doc: Optional[Mapping[str, Any]] = None) -> Tuple[List[Any], List[Dict[str, Any]]] - Return turns copy with harvest_date_shadow timestamps healed.
  - healChatPair(cls, mirror_chat: Any, inter_chat: Optional[Any], prov_doc: Optional[Mapping[str, Any]] = None) -> int - Heal harvest_date_shadow turns across mirror and inter Chats.
  - syncInterChat(cls, account: str, repaired_mirror: Any, inter_chat: Optional[Any], clean_turn_fn: Optional[Callable[[Any], Tuple[Any, Any, Any]]] = None) -> Any - Merge a repaired mirror Chat into an IntermediaryStore Chat copy.
  - buildSimState(cls, inter_by_id: Mapping[str, Any], mirror_by_id: Mapping[str, Tuple[Path, Any]], sim_chats: Optional[Mapping[str, Mapping[str, Any]]] = None) -> Tuple[Dict[str, Any], Dict[str, Tuple[Path, Any]]] - Overlay simulated post-hygiene Chats onto store lookup maps.
  - normTurnHashes(cls, turn: Any) -> Tuple[str, str] - Compute normalized (prompt_sha256, response_sha256) digests for a Turn.
  - findContentMatch(cls, existing_turns: Sequence[Any], incoming_turn: Any) -> Optional[Any] - Return an existing Turn matching normalized (prompt_sha256, response_sha256).
  - collapseTurns(cls, turns: Sequence[Any]) -> Tuple[List[Any], List[Dict[str, Any]]] - Collapse shifted suffix-duplicate and ghost turns preserving fields.
  - findGhostDuplicates(cls, slots: Sequence[Mapping[str, Any]], prov_doc: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]] - Detect shifted suffix-duplicate runs, verbatim ghosts, and stale prov.
  - archiveGhostSlots(cls, mirror_dir: Path, ghost_records: Sequence[Mapping[str, Any]], dry_run: bool = False, valid_turn_count: Optional[int] = None) -> List[Dict[str, Any]] - Non-destructively move duplicate turns/{NNN} folders to _ghost_archive/.

### qs/lib/python/mxy/qs/takeout/gemini/store/GeminiStream.py (522 lines, 21,099 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/store/TestGeminiStream.py))

- Summary: Concrete mxy.qs.Stream implementation for Takeout Gemini Apps activity.
- WMC Imports: mxy.core (archive), mxy.qs (takeout), mxy.qs.takeout (tier1)
- Class GeminiStream(qs.Stream) - Orchestrates Tier-1 CAS archival and Tier-2 chat/day merging.
  - __init__(self, paths: Optional[Any] = None, account: str = '', cas_store: Optional[Any] = None, default_privacy_tier: str = 'private') -> None - Initialize GeminiStream with Paths and shared CasArchiveStore.
  - listSnapshotFiles(cls, activity_dir: Path) -> List[str] - List non-core files and symlinks inside a Takeout activity dir.
  - archiveAttachments(cls, act_path: Path, chats: Sequence[Any], all_disk_filenames: Sequence[str], account: str, snapshot_id: str, cas_store: Optional[Any], archive_files: bool, archive_unlinked_tokens: bool = True, dry_run: bool = False) -> Dict[str, Any] - Archive linked and unlinked -16hex Takeout files into CAS.
  - intermediaryStore(self, account: Optional[str] = None) -> IntermediaryStore - Return IntermediaryStore bound to the effective account.
  - resolveSnapshots(self, account: Optional[str] = None, snapshot_ids: Optional[Sequence[str]] = None) -> List[str] - Resolve explicit snapshot_ids or discover snapshots on disk.
  - getRaw(self, **kwargs: Any) -> Dict[str, Any] - Execute Tier-1 CAS attachment deduplication and cell compaction.
  - splitRaw(self, **kwargs: Any) -> Dict[str, Any] - Parse Tier-1 snapshots into Tier-2 chats, days, events, and index.
  - ingest(self, account: Optional[str] = None, snapshot_ids: Optional[Sequence[str]] = None, archive_files: bool = True, compact_html: bool = False, remove_original_html: Optional[bool] = None, from_scratch: bool = False, skip_ingested: bool = False, dry_run: bool = False, compact_activity: Optional[bool] = None, remove_original_activity: Optional[bool] = None, progress: Any = None) -> Dict[str, Any] - Single-pass Tier-1 pack-shard compaction, delta parse, and merge.
  - cleanRaw(self, **kwargs: Any) -> Dict[str, Any] - Audit Tier-2 readiness for Phase-3 VictoriaLogs/pgvector export.

### qs/lib/python/mxy/qs/takeout/gemini/store/IntermediaryStore.py (700 lines, 28,172 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/store/TestIntermediaryStore.py))

- Summary: Tier-2 intermediary store with cross-snapshot union merging for Gemini.
- WMC Imports: mxy.core (workspace), mxy.qs (proto), mxy.qs.takeout.gemini (model)
- Class IntermediaryStore - Manages sharded chats/, per-day days/ JSONL ledgers, events/, and index.
  - __init__(self, paths: Any, account: str) -> None - Bind Paths and target Google account identifier.
  - isValidYmd(cls, date_ymd: str) -> bool - Return True if date_ymd is a non-zero YYYY-MM-DD date string.
  - chatsDir(self) -> Path - Return chats root directory inside store_root.
  - daysDir(self) -> Path - Return days root directory inside store_root.
  - indexPath(self) -> Path - Return index.json catalog path inside store_root.
  - clearStore(self) -> None - Delete Tier-2 chats/, days/, events/, and index.json.
  - loadChat(self, chat_id: str) -> Optional[Any] - Load a single Chat from disk if present, else return None.
  - iterChats(self) -> Iterator[Any] - Yield all persisted Chat objects sorted by first turn and chat_id.
  - loadEvents(self) -> List[Dict[str, Any]] - Load non-Prompted Gemini activity events from events JSONL.
  - loadDayRecords(self, date_ymd: str) -> List[Dict[str, Any]] - Load chronological turn and event records for a YYYY-MM-DD day.
  - loadIndex(self) -> Optional[Dict[str, Any]] - Load index.json summary manifest if present, else return None.
  - upsertChats(self, chats: Sequence[Any], events: Sequence[Mapping[str, Any]] = (), snapshot_id: str = '', reset: bool = False, record_provenance: bool = True) -> Dict[str, Any] - Idempotently union-merge Chats and Events into Tier-2 store.
  - upsertSnapshot(self, parsed_snapshot: Mapping[str, Any], reset: bool = False) -> Dict[str, Any] - Persist a parsed snapshot dictionary of chats and events.
  - rebuildIndex(self) -> Dict[str, Any] - Recompute all daily JSONL ledgers and index.json from disk.
  - auditConflicts(self, mirror_root: Optional[Path] = None, repair: bool = False) -> Dict[str, Any] - Audit cross-source divergences between chats/ and mirror files.
  - formatAuditReport(cls, audit: Mapping[str, Any]) -> str - Render a zero-backtick summary of auditConflicts().

### qs/lib/python/mxy/qs/takeout/gemini/store/JsonTurnBuilder.py (444 lines, 17,180 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/store/TestJsonTurnBuilder.py))

- Summary: Structured MyActivity.json Turn and Event builder for Takeout Gemini Apps.
- WMC Imports: mxy.qs (takeout), mxy.qs.takeout.gemini (model)
- Class JsonTurnBuilder - Converts structured ActivityCell JSON records into Turn and event rows.
  - isIsoTs(cls, raw_ts: str) -> bool - Return True when raw_ts begins with an ISO-8601 timestamp prefix.
  - parseIsoUtcTs(cls, raw_ts: str) -> Dict[str, Any] - Parse millisecond ISO-8601 UTC timestamps into float epoch dicts.
  - extractChatUrl(cls, details_urls: Sequence[str]) -> Tuple[Optional[str], str] - Extract normalized (chat_id, canonical_url) from details URLs.
  - extractPromptSubs(cls, cell: Any) -> Dict[str, Any] - Extract unescaped prompt text, subtitle attachments, and counts.
  - convertSafeHtml(cls, safe_html_items: Sequence[str]) -> Tuple[str, Optional[str], List[str]] - Convert safeHtmlItem fragments into response, thoughts, and srcs.
  - parseEventJsonCell(cls, cell: Any, snapshot_id: str = '') -> Dict[str, Any] - Parse non-Prompted MyActivity.json items into gemini_event dicts.
  - parseJsonCell(cls, cell: Any, dir_index: Optional[Mapping[str, Any]] = None, claimed_filenames: Optional[Set[str]] = None, snapshot_id: str = '') -> Tuple[Optional[Any], Optional[Dict[str, Any]]] - Parse one MyActivity.json cell into (Turn, None) or (None, event).

### qs/lib/python/mxy/qs/takeout/gemini/store/MirrorHygieneRepairer.py (647 lines, 31,579 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/store/TestMirrorHygieneRepairer.py))

- Summary: O(1) archived-turn lookup and idempotent virtual-scroll mirror repairer.
- WMC Imports: mxy.core (log, workspace), mxy.qs (takeout), mxy.qs.takeout.gemini (model)
- Class MirrorHygieneRepairer - Provides O(1) turn lookups and repairs virtual-scroll mirror hygiene.
  - clearTurnCache(cls) -> None - Clear in-memory stat-signature archived-turn lookup entries.
  - captureSlotMap(cls, turns_or_raw: Sequence[Any]) -> Dict[Tuple[str, str], int] - Snapshot unique (turn_id, prompt_sha256) -> turn_index before Chat init.
  - dedupKeepSlots(cls, chat_obj: Any, slot_map: Optional[Mapping[Tuple[str, str], int]] = None) -> Dict[str, Any] - Deduplicate twin turns while keeping explicit sparse slots.
  - archivedTurnNums(cls, paths: Any, chat_id: str, account: str = '') -> List[int] - Return sorted 1-based archived turn numbers in O(1) via stat cache.
  - hudTurnStatus(cls, paths: Any, chat_id: str, expected_total: Optional[int] = None, account: str = '') -> Dict[str, Any] - Build O(1) HUD T{k}/{N} status badge dictionary for chat_id.
  - stripChipLines(cls, response_md: str, chip_names: Sequence[str] = ()) -> Tuple[str, List[str]] - Strip standalone leaked attachment-chip lines outside fences.
  - restoreDunders(cls, markdown_text: str) -> Tuple[str, List[str]] - Restore bold-corrupted dunder identifiers (**init** -> __init__).
  - detectSlotShifts(cls, mirror_dir: Path, inter_chat: Optional[Any] = None, prov_doc: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]] - Detect virtual-scroll shifted live turn slots in mirror_dir.
  - inspectChatDir(cls, mirror_dir: Path, inter_chat: Optional[Any] = None, prov_doc: Optional[Mapping[str, Any]] = None) -> Dict[str, Any] - Audit one mirror directory for shifts, chips, dunders, shadows, and ghosts.
  - repairChatDir(cls, mirror_dir: Path, inter_chat: Optional[Any] = None, prov_doc: Optional[Mapping[str, Any]] = None, dry_run: bool = False) -> Dict[str, Any] - Repair or dry-run simulate slot shifts, chips, dunders, dates, and ghosts.
  - repairAccount(cls, paths: Any, account: str, mirror_root: Optional[Path] = None, dry_run: bool = False, sync_intermediary: bool = True, inter_by_id: Optional[Dict[str, Any]] = None, progress: Any = None, progress_every: Optional[int] = None, simulated_out: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any] - Audit, dry-run simulate, or repair mirrors without touching CAS.

### qs/lib/python/mxy/qs/takeout/gemini/store/MirrorMerger.py (233 lines, 9,316 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/store/TestMirrorMerger.py))

- Summary: Lossless union-merger between Takeout chats and local ChatX mirror captures.
- WMC Imports: mxy.qs.takeout.gemini (model)
- Class MirrorMerger - Hydrates local ChatX mirrors and union-merges missing Takeout turns.
  - mirrorChatDir(cls, paths: Any, account: str, chat_id: str) -> Optional[Path] - Return safe mirror directory for chat_id under chatMirrorsDir.
  - loadMirrorChat(cls, mirror_dir: str | Path, account: str = '') -> Optional[Any] - Load a local ChatX mirror directory into a model.Chat, or None.
  - mergeWithMirror(cls, takeout_chat: Any, mirror_chat: Any) -> Tuple[Any, Dict[str, Any]] - Union-merge Takeout chat onto mirror chat preserving richer ChatX data.
  - mergeBatch(cls, paths: Any, account: str, chats: Sequence[Any], *, sync_mirror: bool = False, dry_run: bool = False) -> Tuple[List[Any], Dict[str, Any]] - Hydrate matching local ChatX mirrors for a batch of Takeout chats.

### qs/lib/python/mxy/qs/takeout/gemini/store/ProvenanceStore.py (703 lines, 26,815 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini/store/TestProvenanceStore.py))

- Summary: Non-destructive 3-source per-turn provenance ledger for Gemini chats.
- WMC Imports: mxy.core (workspace), mxy.qs.takeout.gemini (model)
- Class ProvenanceStore - Persists zero-blob takeout, gemx_live, and gemx_harvest snapshots.
  - __init__(self, paths: Optional[Any] = None, account: str = '', clock_fn: Optional[Callable[[], str]] = None) -> None - Bind Paths, target account slug, and optional ISO-8601 UTC clock.
  - cleanChatId(cls, raw_chat_id: str) -> str - Validate and normalize chat_id into a lowercase safe path stem.
  - provPath(self, chat_id: str) -> Path - Return mirrors/{chat_id}/provenance/turns.json path for account.
  - intrinsicFlags(cls, turn: Any, source: str) -> List[str] - Compute single-source cleanliness anomaly flags for a raw Turn.
  - buildSnapshot(cls, turn: Any, source: Optional[str] = None, recorded_at: str = '', snapshot_id: str = '') -> Dict[str, Any] - Build a compact zero-blob per-source turn provenance dictionary.
  - recomputeSlot(cls, slot_entry: Dict[str, Any]) -> List[str] - Recompute cross-source divergence and clipping flags on one slot.
  - loadProv(self, chat_id: str) -> Optional[Dict[str, Any]] - Load persisted mirrors/{chat_id}/provenance/turns.json or None.
  - recordTurns(self, chat_id: str, turns: Sequence[Any], default_source: Optional[str] = None, snapshot_id: str = '', provider: Optional[str] = None, only_missing_sources: bool = False) -> Dict[str, Any] - Persist non-destructive per-turn snapshots into provenance ledger.
  - recordChat(self, chat: Any, snapshot_id: str = '', only_missing_sources: bool = False) -> Dict[str, Any] - Record all turns of a Chat under each turn's capture_source.
  - recordBatch(self, chats: Sequence[Any], snapshot_id: str = '', only_missing_sources: bool = False) -> int - Record turn provenance across a batch of Chats and return count.
  - accountCoverage(self) -> Dict[str, Any] - Aggregate 3-source provenance coverage across mirrors for account.

### qs/lib/python/mxy/qs/takeout/gemini_cfg/ConfigStore.py (436 lines, 16,435 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini_cfg/TestConfigStore.py))

- Summary: Tier-2 versioned entity, revision-diff, and daily ledger store.
- WMC Imports: mxy.core (workspace), mxy.qs (proto)
- Class ConfigStore - Persists Tier-2 gemini_config entities, prompt diffs, and day ledgers.
  - __init__(self, paths: Any, account: str) -> None - Bind Paths and target Google account identifier.
  - entitiesPath(self) -> Path - Return Tier-2 entities.json path inside store_root.
  - revisionsPath(self) -> Path - Return Tier-2 revisions.jsonl path inside store_root.
  - daysDir(self) -> Path - Return Tier-2 days/ directory for QsEvent daily ledgers.
  - indexPath(self) -> Path - Return Tier-2 index.json catalog path inside store_root.
  - loadEntities(self) -> Dict[str, Dict[str, Any]] - Load persisted entity map keyed by entity_id from entities.json.
  - loadRevisions(self) -> List[Dict[str, Any]] - Load chronological entity revision records from revisions.jsonl.
  - loadIndex(self) -> Optional[Dict[str, Any]] - Load index.json summary manifest if present, else return None.
  - diffText(old_text: str, new_text: str, *, from_label: str = 'prev', to_label: str = 'curr') -> str - Compute deterministic unified line diff between two instruction texts.
  - entityToEvent(cls, entity: Mapping[str, Any], account: str, snapshot_id: str, action: str, recorded_at: str = '', memory_ref: str = '') -> Dict[str, Any] - Convert one config entity revision into a canonical QsEvent record.
  - upsertSnapshot(self, snapshot_id: str, entities: Sequence[Mapping[str, Any]], *, recorded_at: str = '') -> Dict[str, Any] - Upsert parsed entities, append unified diffs, and update day ledgers.
  - diffEntity(self, entity_id: str) -> List[Dict[str, Any]] - Return chronological revision records with unified diffs for entity_id.
  - stats(self) -> Dict[str, Any] - Return Tier-2 gemini_config summary statistics for this account.

### qs/lib/python/mxy/qs/takeout/gemini_cfg/GemSkillParser.py (413 lines, 16,621 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini_cfg/TestGemSkillParser.py))

- Summary: Parser for Takeout/Gemini Gems, Skills, and Saved Info directives.
- Class GemSkillParser - Parses Takeout/Gemini Gems, Skills, and Saved Info into canonical dicts.
  - contentHash(cls, text: str) -> str - Return lowercase SHA-256 hex digest for normalized UTF-8 text.
  - normId(cls, raw_id: Any, kind: str, name: str) -> str - Build a deterministic lowercase entity_id for a Gem, Skill, or rule.
  - inferKind(cls, rel_path: str = '', payload: Optional[Mapping[str, Any]] = None) -> str - Infer canonical entity kind ('gem', 'skill', or 'saved_info').
  - parseGem(cls, raw: Mapping[str, Any], source_rel: str = '') -> Dict[str, Any] - Normalize one raw Gem mapping into a canonical gem entity dict.
  - parseSkill(cls, raw: Mapping[str, Any], source_rel: str = '') -> Dict[str, Any] - Normalize one raw Skill mapping into a canonical skill entity dict.
  - parseSavedInfo(cls, raw: Any, source_rel: str = '') -> List[Dict[str, Any]] - Normalize Saved Info payload (string, list, or dict) into entity list.
  - parseFile(cls, file_path: str | Path, rel_path: str = '') -> List[Dict[str, Any]] - Parse one Takeout/Gemini Gem, Skill, or Saved Info file.
  - parseDir(cls, gemini_dir: str | Path) -> List[Dict[str, Any]] - Recursively parse all Gems, Skills, and Saved Info under Takeout/Gemini.

### qs/lib/python/mxy/qs/takeout/gemini_cfg/GeminiConfigStream.py (274 lines, 10,643 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini_cfg/TestGeminiConfigStream.py))

- Summary: Concrete mxy.qs.Stream for Takeout/Gemini Gems, Skills, and Schedules.
- WMC Imports: mxy.qs (takeout)
- Class GeminiConfigStream(qs.Stream) - Ingests Takeout/Gemini into Tier-1 pack shards and Tier-2 config store.
  - __init__(self, paths: Optional[Any] = None, account: str = '', default_privacy_tier: str = 'private') -> None - Initialize GeminiConfigStream bound to Paths and account scope.
  - tier1Store(self) -> Tier1Store - Return Tier1Store bound to active qs.Paths.
  - configStore(self, account: Optional[str] = None) -> ConfigStore - Return Tier-2 ConfigStore bound to the effective account.
  - discoverTargets(self, account: Optional[str] = None, snapshot_ids: Optional[Sequence[str]] = None) -> List[Dict[str, Any]] - Discover Takeout/Gemini snapshot directories for the target account.
  - getRaw(self, **kwargs: Any) -> Dict[str, Any] - Compact Takeout/Gemini snapshots into Tier-1 seekable pack shards.
  - splitRaw(self, **kwargs: Any) -> Dict[str, Any] - Parse Takeout/Gemini snapshots and upsert versioned Tier-2 entities.
  - ingest(self, account: Optional[str] = None, snapshot_ids: Optional[Sequence[str]] = None, *, remove_original: bool = True, skip_ingested: bool = False, dry_run: bool = False, progress: Any = None) -> Dict[str, Any] - Run end-to-end Tier-1 compaction and Tier-2 entity/diff ingestion.
  - diffRevisions(self, entity_id: Optional[str] = None, account: Optional[str] = None) -> List[Dict[str, Any]] - Return chronological prompt/config revision diffs for account.
  - stats(self, account: Optional[str] = None) -> Dict[str, Any] - Return combined Tier-1 pack-shard and Tier-2 config store stats.
  - cleanRaw(self, **kwargs: Any) -> Dict[str, Any] - Audit Tier-2 gemini_config readiness for downstream indexing.

### qs/lib/python/mxy/qs/takeout/gemini_cfg/ScheduleParser.py (260 lines, 10,363 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini_cfg/TestScheduleParser.py))

- Summary: Parser for Takeout/Gemini Scheduled Actions exports.
- Class ScheduleParser - Parses Takeout/Gemini Scheduled Actions into canonical schedule dicts.
  - contentHash(cls, text: str) -> str - Return lowercase SHA-256 hex digest for normalized UTF-8 text.
  - isScheduleFile(cls, rel_path: str) -> bool - Return True when rel_path identifies a Scheduled Actions artifact.
  - normCadence(cls, raw_cadence: Any) -> str - Normalize cadence label or cron expression to a compact string.
  - parseAction(cls, raw: Mapping[str, Any], source_rel: str = '') -> Dict[str, Any] - Normalize one Scheduled Action mapping into canonical schema dict.
  - parseFile(cls, file_path: str | Path, rel_path: str = '') -> List[Dict[str, Any]] - Parse one Scheduled Actions JSON, HTML, Markdown, or text file.
  - parseDir(cls, gemini_dir: str | Path) -> List[Dict[str, Any]] - Recursively parse Scheduled Action files under Takeout/Gemini.

### qs/lib/python/mxy/qs/takeout/gemini_cfg/Tier1Store.py (278 lines, 10,629 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gemini_cfg/TestTier1Store.py))

- Summary: Tier-1 seekable pack-shard store for Takeout/Gemini config snapshots.
- WMC Imports: mxy.qs (takeout), mxy.qs.takeout (tier1)
- Class Tier1Store - Compacts Takeout/Gemini files into seekable Tier-1 pack shards.
  - __init__(self, paths: Optional[Any] = None) -> None - Bind Paths, SeekablePackShard, and MutationDetector for gemini_config.
  - manifestPathFor(cls, gemini_dir: str | Path) -> Path - Return per-snapshot Tier-1 manifest path inside Takeout/Gemini.
  - discoverFiles(cls, gemini_dir: str | Path) -> List[Path] - Return sorted non-hidden raw files inside Takeout/Gemini.
  - buildUnit(cls, rel_path: str, raw_bytes: bytes, *, account: str = '', snapshot_id: str = '') -> Tuple[str, bytes] - Encode one Takeout/Gemini file into a deterministic Tier-1 unit.
  - readBySha(self, sha256: str) -> Optional[Dict[str, Any]] - Read one Tier-1 unit dict from the seekable pack shard by SHA-256.
  - verifyParity(self, gemini_dir: str | Path) -> Dict[str, Any] - Verify every unit SHA listed in the snapshot manifest exists in CAS.
  - compactDir(self, gemini_dir: str | Path, account: str, snapshot_id: str, *, remove_original: bool = False, dry_run: bool = False) -> Dict[str, Any] - Compact Takeout/Gemini files into pack shards with parity-gated prune.
  - iterManifest(self, manifest_path: str | Path) -> Iterator[Dict[str, Any]] - Yield decoded Tier-1 unit dicts referenced by a snapshot manifest.
  - stats(self) -> Dict[str, Any] - Return Tier-1 pack-shard and mutation statistics for gemini_config.

### qs/lib/python/mxy/qs/takeout/gmail/EmailClassifier.py (414 lines, 15,723 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gmail/TestEmailClassifier.py))

- Summary: Four-tier Gmail significance classifier and sub-email discourse pairer.
- Class EmailClassifier - Classifies emails into S/A/B/C tiers and builds sub-email exchange pairs.
  - extractAddrs(cls, raw_header: Any) -> List[str] - Extract deduplicated lowercase email addresses from a header string.
  - normOwnerEmails(cls, owner_emails: Optional[Iterable[str]] = None, account: str = '') -> Set[str] - Resolve normalized lowercase owner email set from args and account.
  - isBulk(cls, headers: Optional[Mapping[str, Any]]) -> Tuple[bool, List[str]] - Detect bulk/automated mail via List-Id, Unsubscribe, Precedence, etc.
  - isTransactional(cls, from_header: str, subject: str, headers: Optional[Mapping[str, Any]] = None) -> Tuple[bool, List[str]] - Detect transactional receipts, invoices, orders, alerts, or noreply.
  - classify(cls, message: Mapping[str, Any], owner_emails: Optional[Iterable[str]] = None, account: str = '') -> Dict[str, Any] - Classify one parsed Gmail message into Tier S, A, B, or C.
  - buildExchanges(cls, message: Mapping[str, Any], parent_map: Optional[Mapping[str, Mapping[str, Any]]] = None, prev_msg: Optional[Mapping[str, Any]] = None, owner_emails: Optional[Iterable[str]] = None, account: str = '') -> List[Dict[str, Any]] - Build sub-email inline-quote or parent-reply exchange_units.
  - enrichThread(cls, messages: Sequence[Mapping[str, Any]], owner_emails: Optional[Iterable[str]] = None, account: str = '') -> List[Dict[str, Any]] - Sort a thread chronologically, classify each email, and pair replies.
  - summarizeTiers(cls, messages: Sequence[Mapping[str, Any]]) -> Dict[str, Any] - Aggregate 4-tier counts and sub-email exchange_unit totals.

### qs/lib/python/mxy/qs/takeout/gmail/GmailCli.py (345 lines, 14,248 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gmail/TestGmailCli.py))

- Summary: Zero-CWD CLI subcommands for Gmail Takeout ingestion, status, and rebuild.
- WMC Imports: mxy.qs (takeout), mxy.qs.takeout.gemini (catalog)
- Class GmailCli - Implements qs_takeout.py gmail {ingest,status,reconstruct,inspect-thread}.
  - resolveAccount(cls, paths: Any, raw_account: Optional[str] = None) -> str - Resolve explicit account or single discovered local QS account.
  - formatIngest(cls, res: Mapping[str, Any]) -> str - Render <=80-column zero-backtick Gmail ingest summary report.
  - formatStatus(cls, audit: Mapping[str, Any]) -> str - Render <=80-column zero-backtick Gmail Tier-1/Tier-2 status table.
  - formatThread(cls, doc: Mapping[str, Any]) -> str - Render <=80-column zero-backtick single-thread inspection report.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register zero-CWD gmail subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace, progress: Any = None) -> int - Execute qs_takeout.py gmail subcommands.

### qs/lib/python/mxy/qs/takeout/gmail/GmailStream.py (427 lines, 16,460 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gmail/TestGmailStream.py))

- Summary: Concrete mxy.qs.Stream implementation for Google Takeout Gmail archives.
- WMC Imports: mxy.core (archive), mxy.qs (takeout)
- Class GmailStream(qs.Stream) - Orchestrates Tier-1 mbox compaction and Tier-2 Gmail thread/day merges.
  - __init__(self, paths: Optional[Any] = None, account: str = '', cas_store: Optional[Any] = None, default_privacy_tier: str = 'private', min_att_bytes: int = MimeExtractor.DEFAULT_MIN_BYTES) -> None - Bind Paths, account, CasArchiveStore, privacy tier, and CAS threshold.
  - tier1Store(self) -> Tier1Store - Return a Tier1Store bound to stream_cas/gmail and CasArchiveStore.
  - threadStore(self, account: Optional[str] = None) -> ThreadStore - Return a ThreadStore bound to account and self.dayLedger(account).
  - mailDir(self, account: str, snap: str) -> Path - Return {snapshot_dir}/Takeout/Mail directory for account and snap.
  - discoverTargets(self, account: Optional[str] = None, snapshot_ids: Optional[Sequence[str]] = None, mbox_paths: Optional[Sequence[str | Path]] = None) -> List[Dict[str, Any]] - Discover Gmail .mbox and manifest targets across snapshots or paths.
  - getRaw(self, **kwargs: Any) -> Dict[str, Any] - Compact discovered .mbox files into Tier-1 shards and unlink raw.
  - splitRaw(self, **kwargs: Any) -> Dict[str, Any] - Build Tier-2 union-merged thread JSON and .pbl.gz QsEvent ledgers.
  - cleanRaw(self, **kwargs: Any) -> Dict[str, Any] - Audit Tier-2 thread and .pbl.gz day ledger readiness for Tier-3.
  - ingest(self, account: Optional[str] = None, snapshot_ids: Optional[Sequence[str]] = None, mbox_paths: Optional[Sequence[str | Path]] = None, owner_emails: Optional[Iterable[str]] = None, ignored_labels: Optional[Iterable[str]] = None, remove_original: bool = True, from_scratch: bool = False, skip_ingested: bool = False, dry_run: bool = False, progress: Any = None) -> Dict[str, Any] - Run single-pass Tier-1 compaction and Tier-2 thread/day ingestion.

### qs/lib/python/mxy/qs/takeout/gmail/MboxStreamer.py (340 lines, 12,522 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gmail/TestMboxStreamer.py))

- Summary: O(1)-RAM RFC 4155 mboxrd streamer and Gmail header decoder.
- WMC Imports: mxy.qs (takeout)
- Class MboxStreamer - Streams RFC 4155 mboxrd files in O(1) RAM with Gmail header parsing.
  - isFromSep(cls, raw_line: bytes) -> bool - Return True when raw_line is an RFC 4155 From separator line.
  - unescapeMboxrd(cls, raw_bytes: bytes) -> bytes - Unescape one leading '>' from mboxrd-escaped >+From lines.
  - escapeMboxrd(cls, raw_bytes: bytes) -> bytes - Escape >*From lines by prepending one '>' for RFC 4155 mboxrd.
  - decodeHeader(cls, raw_value: Any) -> str - Decode RFC 2047 encoded-word header text safely into UTF-8 str.
  - parseLabels(cls, raw_labels: Any) -> List[str] - Parse Gmail X-GM-LABELS header into deduplicated decoded labels.
  - parseDate(cls, date_raw: str, from_line: str = '') -> Dict[str, Any] - Parse RFC 2822 Date or envelope timestamp into UTC epoch fields.
  - shouldSkip(cls, labels: Sequence[str], ignored_labels: Optional[Iterable[str]] = None) -> bool - Return True when any label matches the normalized ignored set.
  - parseHeaders(cls, raw_bytes: bytes, from_line: str = '') -> Dict[str, Any] - Parse RFC 822 header block only without decoding MIME bodies.
  - iterStream(cls, stream: BinaryIO, ignored_labels: Optional[Iterable[str]] = None, progress: Any = None, stats_out: Optional[Dict[str, int]] = None) -> Iterator[Dict[str, Any]] - Yield parsed Gmail message dicts from a binary mboxrd stream.
  - iterFile(cls, mbox_path: str | Path, ignored_labels: Optional[Iterable[str]] = None, progress: Any = None, stats_out: Optional[Dict[str, int]] = None) -> Iterator[Dict[str, Any]] - Stream an RFC 4155 mboxrd file from disk in O(1) RAM.
  - formatRecord(cls, raw_bytes: bytes, from_line: str = '') -> bytes - Format raw RFC 822 bytes into an RFC 4155 mboxrd record block.

### qs/lib/python/mxy/qs/takeout/gmail/MimeExtractor.py (417 lines, 16,556 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gmail/TestMimeExtractor.py))

- Summary: MIME tree walker, >=4 KB CAS attachment extractor, and reversible rehydrator.
- WMC Imports: mxy.qs (takeout)
- Class MimeExtractor - Extracts >=4 KB MIME attachments to CAS with reversible stub headers.
  - hasCasStub(cls, part: email.message.Message) -> bool - Return True when part already carries an X-WMC-CAS-SHA256 header.
  - isExtractable(cls, part: email.message.Message, payload: bytes, min_bytes: int = DEFAULT_MIN_BYTES) -> bool - Return True when leaf part qualifies for >=min_bytes CAS extraction.
  - collectParts(cls, raw_bytes: bytes) -> Dict[str, Any] - Inspect MIME leaf parts read-only and return text body + attachments.
  - extractText(cls, raw_bytes: bytes) -> Dict[str, Any] - Extract inline text/plain or HtmlConverter fallback Markdown text.
  - extractMessage(cls, raw_bytes: bytes, cas_store: Optional[Any] = None, min_bytes: int = DEFAULT_MIN_BYTES, account: str = '', snapshot_id: str = '', message_id: str = '', dry_run: bool = False) -> Dict[str, Any] - Extract >=min_bytes MIME attachments to CAS and return stubbed bytes.
  - restoreMessage(cls, stripped_bytes: bytes, cas_store: Optional[Any] = None, strict: bool = False) -> Dict[str, Any] - Rehydrate CAS-stubbed MIME parts back into an RFC 822 message.

### qs/lib/python/mxy/qs/takeout/gmail/QuoteStripper.py (321 lines, 11,271 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gmail/TestQuoteStripper.py))

- Summary: Deterministic terminal quoted-footer stripper and inline discourse splitter.
- Class QuoteStripper - Strips strictly terminal quoted footers while preserving inline quotes.
  - isQuoteLine(cls, line: str) -> bool - Return True when line starts with an email quote marker '>'.
  - isMobileSig(cls, line: str) -> bool - Return True when line matches a standard trailing mobile signature.
  - isAttribution(cls, lines: Sequence[str], idx: int) -> int - Return 1 or 2 when lines[idx:] is an 'On ... wrote:' header, else 0.
  - isFooterMarker(cls, lines: Sequence[str], idx: int) -> bool - Return True when lines[idx:] opens an Original/Outlook thread block.
  - stripFooter(cls, text: str) -> Dict[str, Any] - Strip strictly terminal quoted footers while preserving inline quotes.
  - splitDiscourse(cls, text: str) -> Dict[str, Any] - Strip terminal footer and extract inline (quote, reply) pairs + fresh.

### qs/lib/python/mxy/qs/takeout/gmail/ThreadStore.py (507 lines, 19,617 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gmail/TestThreadStore.py))

- Summary: Tier-2 Gmail thread entity store and canonical QsEvent .pbl.gz day ledgers.
- WMC Imports: mxy.core (workspace), mxy.qs (proto)
- Class ThreadStore - Manages sharded Tier-2 Gmail threads/, index.json, and .pbl.gz days/.
  - __init__(self, paths: Any, account: str, default_privacy_tier: str = 'private', day_ledger: Optional[Any] = None) -> None - Bind Paths, target account, privacy tier, and DayLedgerAdapter.
  - threadsDir(self) -> Path - Return sharded threads/ directory under store_root.
  - daysDir(self) -> Path - Return Tier-2 days/ directory under store_root.
  - indexPath(self) -> Path - Return Tier-2 index.json path under store_root.
  - threadPath(self, thread_id: str) -> Path - Return threads/{shard}/{thread_id}.json path for thread_id.
  - resolveThreadId(cls, msg: Mapping[str, Any]) -> str - Resolve canonical thread_id from X-GM-THRID or deterministic hash.
  - messageToEvent(cls, msg: Mapping[str, Any], thread_id: str, account: str = '', privacy_tier: str = 'private') -> Dict[str, Any] - Project one enriched Gmail message into a canonical 17-field QsEvent.
  - loadThread(self, thread_id: str) -> Optional[Dict[str, Any]] - Load one persisted Tier-2 thread JSON dictionary or return None.
  - iterThreads(self) -> Iterator[Dict[str, Any]] - Yield all persisted Tier-2 thread dicts sorted by thread_id.
  - loadIndex(self) -> Optional[Dict[str, Any]] - Load persisted Tier-2 index.json summary manifest or return None.
  - upsertMessages(self, messages: Sequence[Mapping[str, Any]], snapshot_id: str = '', owner_emails: Optional[Iterable[str]] = None, reset: bool = False) -> Dict[str, Any] - Union-merge Gmail messages into threads/, .pbl.gz days/, and index.
  - rebuildIndex(self) -> Dict[str, Any] - Recompute all .pbl.gz daily ledgers and index.json from threads/.

### qs/lib/python/mxy/qs/takeout/gmail/Tier1Store.py (394 lines, 15,505 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/gmail/TestTier1Store.py))

- Summary: Tier-1 UTC-Month pack-shard store, parity gate, and mboxrd reconstructor.
- WMC Imports: mxy.qs.takeout (tier1)
- Class Tier1Store - Compacts Gmail .mbox monoliths into Tier-1 pack shards and manifests.
  - __init__(self, stream_cas_dir: str | Path, cas_store: Optional[Any] = None, min_att_bytes: int = MimeExtractor.DEFAULT_MIN_BYTES, granularity: str = DEFAULT_GRANULARITY) -> None - Bind Tier-1 stream_cas root, optional CasArchiveStore, and caps.
  - manifestPathFor(cls, mbox_path: str | Path) -> Path - Return canonical {stem}.manifest.json.gz path beside mbox_path.
  - unitSha256(cls, unit: Mapping[str, Any]) -> str - Recompute 64-hex SHA-256 over the unit's CAS-stripped RFC 822 bytes.
  - buildUnit(cls, msg: Mapping[str, Any], ext_res: Mapping[str, Any], disc_res: Mapping[str, Any]) -> Dict[str, Any] - Assemble an immutable Tier-1 per-email JSON unit dictionary.
  - compactMbox(self, mbox_path: str | Path, account: str = '', snapshot_id: str = '', manifest_path: Optional[str | Path] = None, ignored_labels: Optional[Iterable[str]] = None, remove_original: bool = True, dry_run: bool = False, progress: Any = None) -> Dict[str, Any] - Stream .mbox into UTC-Month pack shards, manifest, and unlink raw.
  - verifyParity(self, manifest_path: str | Path, expected_count: Optional[int] = None) -> Dict[str, Any] - Verify manifest count, unit presence, and recomputed RFC 822 SHA-256.
  - iterManifest(self, manifest_path: str | Path) -> Iterator[Dict[str, Any]] - Stream immutable per-email unit dicts in manifest order in O(1) RAM.
  - reconstructMbox(self, manifest_path: str | Path, output_path: Optional[str | Path] = None, rehydrate_cas: bool = False, strict_cas: bool = False, verify_only: bool = False) -> Dict[str, Any] - Stream approximate RFC 4155 mboxrd reconstruction from Tier-1 shards.
  - stats(self) -> Dict[str, Any] - Return underlying Tier-1 AtomicUnitStore pack-shard telemetry.

### qs/lib/python/mxy/qs/takeout/myactivity/ActivityNormalizer.py (389 lines, 17,715 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/myactivity/TestActivityNormalizer.py))

- Summary: Normalizer and 1.5-second HTML/JSON twin deduplicator for My Activity.
- Class ActivityNormalizer - Normalizes ActivityCell HTML/JSON records and collapses 1.5s twins.
  - parseTimestamp(cls, raw_ts: str) -> Dict[str, Any] - Parse ISO-8601 UTC or localized Takeout HTML timestamps into UTC fields.
  - splitAction(cls, title: str) -> Tuple[str, str] - Split a leading Google Takeout action verb phrase from subject text.
  - extractDomain(cls, url: str) -> str - Extract lowercase hostname stripped of leading www. and port.
  - extractHtmlFields(cls, body_html: str) -> Dict[str, Any] - Extract title, URLs, subtitles, and timestamp from HTML body_html.
  - twinKey(cls, record: Mapping[str, Any]) -> str - Compute deterministic 24-hex twin signature for 1.5s HTML/JSON dedup.
  - normalizeCell(cls, cell: Any, *, product_name: str = '', product_slug: str = '', account: str = '', snapshot_id: str = '', sidecar_refs: Optional[Sequence[Mapping[str, Any]]] = None) -> Dict[str, Any] - Normalize an ActivityCell or Tier-1 record dict into canonical form.
  - areTwins(cls, rec_a: Mapping[str, Any], rec_b: Mapping[str, Any], max_dt_sec: float = TWIN_WINDOW_SEC) -> bool - Return True when two normalized records are 1.5s HTML/JSON twins.
  - mergeTwin(cls, base: Mapping[str, Any], incoming: Mapping[str, Any]) -> Dict[str, Any] - Merge two twin records preferring JSON ms precision and richer metadata.
  - dedupRecords(cls, records: Iterable[Mapping[str, Any]], max_dt_sec: float = TWIN_WINDOW_SEC) -> Tuple[List[Dict[str, Any]], Dict[str, int]] - Collapse 1.5s HTML/JSON twins across records and return (deduped, stats).

### qs/lib/python/mxy/qs/takeout/myactivity/MyActivityCli.py (216 lines, 11,791 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/myactivity/TestMyActivityCli.py))

- Summary: Zero-CWD CLI subcommands (ingest, stats, products, search, reconstruct).
- WMC Imports: mxy.qs (streams, takeout)
- Class MyActivityCli(streams.BaseStreamCli) - Implements qs gactivity {ingest,stats,products,search,reconstruct} CLI.
  - formatIngest(cls, res: Mapping[str, Any]) -> str - Render <=80-column TextTable My Activity ingest summary and receipts.
  - formatStats(cls, audit: Mapping[str, Any]) -> str - Render <=80-column TextTable status for My Activity Tier-1 and Tier-2.
  - formatProducts(cls, res: Mapping[str, Any]) -> str - Render <=80-column per-product breakdown table for My Activity.
  - formatSearch(cls, res: Mapping[str, Any]) -> str - Render <=80-column search hits for My Activity Tier-2 ledgers.
  - formatReconstruct(cls, res: Mapping[str, Any]) -> str - Render <=80-column summary for My Activity verify/reconstruct.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register zero-CWD gactivity subcommands on the parent CLI parser.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute parsed gactivity {ingest,stats,products,search,reconstruct}.

### qs/lib/python/mxy/qs/takeout/myactivity/MyActivityStream.py (365 lines, 13,274 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/myactivity/TestMyActivityStream.py))

- Summary: Concrete qs.Stream plugin for non-Gemini Google Takeout My Activity logs.
- WMC Imports: mxy.core (archive), mxy.qs (takeout)
- Class MyActivityStream(qs.Stream) - Orchestrates My Activity Tier-1 shards, sidecar CAS, and Tier-2 ledgers.
  - __init__(self, paths: Optional[Any] = None, account: str = '', cas_store: Optional[Any] = None, default_privacy_tier: str = 'private', day_format: str = TimelineStore.DEFAULT_DAY_FORMAT, granularity: str = Tier1Store.DEFAULT_GRANULARITY, clock_fn: Optional[Callable[[], str]] = None) -> None - Bind Paths, account scope, CasArchiveStore, format, and clock.
  - tier1Store(self) -> Tier1Store - Return a Tier1Store bound to stream_cas/gactivity and CAS.
  - timelineStore(self, account: Optional[str] = None, day_format: Optional[str] = None) -> TimelineStore - Return a TimelineStore bound to account and self.dayLedger.
  - discoverTargets(self, account: Optional[str] = None, snapshot_ids: Optional[Sequence[str]] = None, products: Optional[Sequence[str]] = None) -> List[Dict[str, Any]] - Discover non-Gemini Takeout/My Activity/<Product>/ targets.
  - getRaw(self, **kwargs: Any) -> Dict[str, Any] - Compact discovered My Activity product folders into Tier-1 shards.
  - splitRaw(self, **kwargs: Any) -> Dict[str, Any] - Deduplicate 1.5s twins from Tier-1 into Tier-2 daily QsEvents.
  - cleanRaw(self, **kwargs: Any) -> Dict[str, Any] - Audit Tier-1 pack-shard health and Tier-2 ledger summary stats.
  - ingest(self, account: Optional[str] = None, snapshot_ids: Optional[Sequence[str]] = None, products: Optional[Sequence[str]] = None, archive_sidecars: bool = True, remove_original: bool = True, day_format: Optional[str] = None, from_scratch: bool = False, skip_ingested: bool = False, dry_run: bool = False, progress: Any = None) -> Dict[str, Any] - Run single-pass Tier-1 compaction and Tier-2 twin-dedup merge.
  - search(self, pattern: Optional[str] = None, *, account: Optional[str] = None, product: Optional[str] = None, verb: Optional[str] = None, domain: Optional[str] = None, since: Optional[str] = None, until: Optional[str] = None, case_sensitive: bool = False, limit: int = 50) -> Dict[str, Any] - Search Tier-2 My Activity events newest-first with filters.
  - reconstruct(self, account: Optional[str] = None, snapshot_id: str = 'latest', product: str = '', output_path: Optional[str | Path] = None, target_format: str = 'auto', verify_only: bool = False) -> Dict[str, Any] - Verify or reconstruct MyActivity.{json,html} from Tier-1 shards.

### qs/lib/python/mxy/qs/takeout/myactivity/ProductSubdirScanner.py (226 lines, 7,875 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/myactivity/TestProductSubdirScanner.py))

- Summary: Scanner for Google Takeout My Activity/<Product>/ subdirectories.
- Class ProductSubdirScanner - Discovers non-Gemini My Activity product folders, formats, and sidecars.
  - isExcluded(cls, product_name: str) -> bool - Return True when product_name matches excluded Gemini Apps folder.
  - slugFor(cls, product_name: str) -> str - Normalize a product folder name into a deterministic ASCII slug.
  - isSidecar(cls, path: Path) -> bool - Return True when path is a non-hidden loose sidecar file or symlink.
  - scanProductDir(cls, product_dir: str | Path, *, account: str = '', snapshot_id: str = '') -> Optional[Dict[str, Any]] - Inspect one My Activity/<Product> dir for streams and sidecars.
  - scanMyActivity(cls, my_activity_dir: str | Path, *, account: str = '', snapshot_id: str = '', products: Optional[Sequence[str]] = None) -> List[Dict[str, Any]] - Scan My Activity/<Product>/ folders excluding Gemini Apps.
  - scanSnapshot(cls, takeout_dir: str | Path, *, account: str = '', snapshot_id: str = '', products: Optional[Sequence[str]] = None) -> List[Dict[str, Any]] - Scan Takeout/My Activity inside one snapshot Takeout root.
  - scanAccount(cls, paths: Any, account: str, *, snapshot_ids: Optional[Sequence[str]] = None, products: Optional[Sequence[str]] = None) -> List[Dict[str, Any]] - Discover non-Gemini My Activity targets across account snapshots.

### qs/lib/python/mxy/qs/takeout/myactivity/SidecarArchiver.py (240 lines, 8,623 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/myactivity/TestSidecarArchiver.py))

- Summary: CAS sidecar archiver and relative symlink manager for My Activity folders.
- Class SidecarArchiver - Archives loose My Activity product sidecars into CAS relative symlinks.
  - listSidecars(cls, product_dir: str | Path) -> List[Path] - List sorted non-core loose sidecar files and symlinks in product_dir.
  - ensureGateway(cls, paths: Any, cas_root: Path, dry_run: bool = False) -> Path - Ensure qs/data/archive symlink points to cas_root unless dry_run.
  - archiveFile(cls, file_path: str | Path, cas_store: Any, paths: Optional[Any] = None, account: str = '', snapshot_id: str = '', product_slug: str = '', dry_run: bool = False) -> Dict[str, Any] - Archive one sidecar into CAS and swap it with a relative symlink.
  - archiveProductDir(cls, product_dir: str | Path, cas_store: Any, paths: Optional[Any] = None, account: str = '', snapshot_id: str = '', product_slug: str = '', dry_run: bool = False) -> Dict[str, Any] - Archive all loose sidecars in product_dir into CAS relative symlinks.
  - resolveBlob(cls, cas_root: str | Path, sha256: str, cas_rel_path: str = '', ext: str = '') -> Optional[Path] - Resolve an archived sidecar blob path inside cas_root if present.

### qs/lib/python/mxy/qs/takeout/myactivity/Tier1Store.py (405 lines, 16,883 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/myactivity/TestTier1Store.py))

- Summary: O(1)-RAM Tier-1 pack-shard store, parity pruner, and reconstructor.
- WMC Imports: mxy.qs (takeout), mxy.qs.takeout (tier1)
- Class Tier1Store - Compacts non-Gemini My Activity monoliths into per-product pack shards.
  - __init__(self, stream_cas_dir: str | Path, cas_store: Optional[Any] = None, paths: Optional[Any] = None, granularity: str = DEFAULT_GRANULARITY, storage_mode: str = tier1.AtomicUnitStore.MODE_PACK_SHARD, clock_fn: Optional[Callable[[], str]] = None) -> None - Bind stream_cas root, optional CasArchiveStore, Paths, and mode.
  - productCasDir(self, product_slug: str) -> Path - Return per-product Tier-1 CAS directory under stream_cas_dir.
  - productStore(self, product_slug: str) -> Any - Return cached per-product AtomicUnitStore backed by SeekablePackShard.
  - productDetector(self, product_slug: str) -> Any - Return cached per-product MutationDetector under stream_cas_dir.
  - manifestPathFor(cls, product_dir: str | Path) -> Path - Return canonical MyActivity.manifest.json.gz path inside product_dir.
  - compactProduct(self, product_dir: str | Path, account: str = '', snapshot_id: str = '', manifest_path: Optional[str | Path] = None, archive_sidecars: bool = True, remove_original: bool = True, dry_run: bool = False, progress: Any = None) -> Dict[str, Any] - Compact one non-Gemini My Activity/<Product> dir into Tier-1 shards.
  - verifyParity(self, manifest_path: str | Path, product_slug: str, expected_count: Optional[int] = None) -> Dict[str, Any] - Verify 100% count and SHA-256 parity for one product manifest.
  - iterManifest(self, manifest_path: str | Path, product_slug: str) -> Iterator[Any] - Stream ActivityCell instances in manifest order in O(1) RAM.
  - iterProductUnits(self, product_slug: str, wanted_shas: Optional[Set[str]] = None) -> Iterator[Dict[str, Any]] - Yield stored Tier-1 cell dicts for product_slug in shard order.
  - reconstructProduct(self, manifest_path: str | Path, product_slug: str, output_path: Optional[str | Path] = None, target_format: str = 'auto', verify_only: bool = False) -> Dict[str, Any] - Reconstruct approximate MyActivity.{json,html} in O(1) RAM.
  - listProducts(self) -> List[str] - Return sorted product slugs initialized under stream_cas_dir.
  - stats(self, product_slug: Optional[str] = None) -> Dict[str, Any] - Return aggregated per-product pack-shard and mutation telemetry.

### qs/lib/python/mxy/qs/takeout/myactivity/TimelineStore.py (380 lines, 16,688 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/myactivity/TestTimelineStore.py))

- Summary: Tier-2 daily QsEvent ledger and 1.5s twin-dedup store for My Activity.
- WMC Imports: mxy.qs (proto, streams)
- Class TimelineStore(streams.BaseTimelineStore) - Persists deduplicated My Activity QsEvents in per-day Tier-2 ledgers.
  - recordToEvent(self, rec: Mapping[str, Any]) -> Dict[str, Any] - Project one normalized My Activity record into a 25-field QsEvent.
  - eventToRecord(cls, ev: Mapping[str, Any]) -> Dict[str, Any] - Reconstruct a normalized My Activity record from a stored QsEvent.
  - upsertRecords(self, records: Iterable[Any], *, day_format: Optional[str] = None, reset: bool = False, rebuild_index: bool = True, max_dt_sec: float = ActivityNormalizer.TWIN_WINDOW_SEC) -> Dict[str, Any] - Deduplicate 1.5s HTML/JSON twins, merge daily ledgers, and update index.
  - rebuildIndex(self, *, twins_collapsed: Optional[int] = None, json_upgrades: Optional[int] = None) -> Dict[str, Any] - Scan Tier-2 daily ledgers and atomically persist index.json.
  - stats(self) -> Dict[str, Any] - Return persisted index.json summary or rebuild from daily ledgers.
  - listProducts(self) -> List[Dict[str, Any]] - Return per-product Tier-2 summaries sorted by descending count.
  - search(self, pattern: Optional[str] = None, *, product: Optional[str] = None, verb: Optional[str] = None, domain: Optional[str] = None, since: Optional[str] = None, until: Optional[str] = None, case_sensitive: bool = False, limit: int = 50) -> List[Dict[str, Any]] - Search Tier-2 My Activity ledgers newest-first with metadata filters.

### qs/lib/python/mxy/qs/takeout/tier1/AtomicUnitStore.py (282 lines, 10,726 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/tier1/TestAtomicUnitStore.py))

- Summary: Dual-mode Tier-1 atomic unit and seekable pack-shard storage adapter.
- Class AtomicUnitStore - Stores deduplicated Tier-1 records in pack_shard or unit_file mode.
  - __init__(self, root_dir: str | Path, mode: str = MODE_PACK_SHARD, max_shard_bytes: int = SeekablePackShard.DEFAULT_MAX_SHARD_BYTES, day_promote_bytes: int = SeekablePackShard.DEFAULT_DAY_PROMOTE_BYTES, day_promote_count: int = SeekablePackShard.DEFAULT_DAY_PROMOTE_COUNT, granularity: str = 'auto', compress_level: int = 6, daily_burst_count: Optional[int] = None) -> None - Bind storage root, active mode, and SeekablePackShard settings.
  - unitsDir(self) -> Path - Return canonical 1-file-per-unit directory under root_dir.
  - legacyPath(self) -> Path - Return legacy monolithic cells.jsonl.gz path under root_dir.
  - unitPath(self, content_sha256: str) -> Path - Return 2-hex-sharded path units/{sha[:2]}/{sha}.json.gz.
  - loadLegacyMap(self, wanted_shas: Optional[Set[str]] = None) -> Dict[str, Dict[str, Any]] - Read legacy cells.jsonl.gz records keyed by cell_sha256.
  - hasUnit(self, content_sha256: str) -> bool - Return True when content_sha256 exists in pack, unit, or legacy.
  - putUnit(self, content_sha256: str, record: Mapping[str, Any], utc_ts: str = '', logical_id: str = '') -> Dict[str, Any] - Store one novel record in the active mode or deduplicate.
  - putBatch(self, items: Sequence[Mapping[str, Any]]) -> Dict[str, Any] - Store a sequence of records in the active mode with dedup counts.
  - getUnit(self, content_sha256: str) -> Optional[Dict[str, Any]] - Retrieve one record by content_sha256 across active and fallback stores.
  - iterUnits(self, wanted_shas: Optional[Set[str]] = None) -> Iterator[Dict[str, Any]] - Yield stored records from pack shards, unit files, and legacy store.
  - stats(self) -> Dict[str, Any] - Return combined pack-shard, unit-file, and legacy store telemetry.

### qs/lib/python/mxy/qs/takeout/tier1/MutationDetector.py (644 lines, 25,583 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/tier1/TestMutationDetector.py))

- Summary: Logical-vs-content Takeout identity tracker and upstream mutation ledger.
- WMC Imports: mxy.core (workspace), mxy.qs (takeout)
- Class MutationDetector - Separates logical Takeout record identity from content SHA-256 payloads.
  - __init__(self, root_dir: str | Path, stream: Optional[str] = None, clock_fn: Optional[Callable[[], str]] = None) -> None - Bind stream_cas root directory, stream slug, and optional UTC clock.
  - indexPath(self) -> Path - Return atomic logical_index.json path under root_dir.
  - mutationsPath(self) -> Path - Return append-only upstream_mutations.jsonl path under root_dir.
  - extractIdentity(cls, cell: Any, stream: Optional[str] = None) -> Dict[str, Any] - Compute logical_id, 1.5s UTC bucket, and semantic digests for cell.
  - observe(self, cell: Any, snapshot_id: str = '', prev_record: Optional[Mapping[str, Any]] = None, save: bool = False) -> Dict[str, Any] - Classify cell as novel, unchanged, format_upgrade, or mutated.
  - observeBatch(self, cells: Sequence[Any], snapshot_id: str = '', save: bool = True) -> Dict[str, Any] - Observe a sequence of cells, persisting logical_index.json once.
  - saveIndex(self) -> Path - Persist logical_index.json atomically via AtomicFileWriter.
  - loadMutations(self) -> List[Dict[str, Any]] - Read all appended mutation diff records from upstream_mutations.jsonl.
  - lookupLogical(self, logical_id: str) -> Optional[Dict[str, Any]] - Return a copy of the stored logical index entry or None.
  - stats(self) -> Dict[str, Any] - Return logical index size, format-upgrade count, and mutation count.

### qs/lib/python/mxy/qs/takeout/tier1/SeekablePackShard.py (385 lines, 15,733 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/tier1/TestSeekablePackShard.py))

- Summary: O(1) seekable multi-member gzip pack-shard store partitioned by UTC time.
- Class SeekablePackShard - Stores deduplicated JSON records in seekable UTC-partitioned gzip shards.
  - __init__(self, root_dir: str | Path, max_shard_bytes: int = DEFAULT_MAX_SHARD_BYTES, day_promote_bytes: int = DEFAULT_DAY_PROMOTE_BYTES, day_promote_count: int = DEFAULT_DAY_PROMOTE_COUNT, granularity: str = 'auto', compress_level: int = 6, daily_burst_count: Optional[int] = None) -> None - Bind shard root directory, rollover caps, and UTC granularity.
  - indexPath(self) -> Path - Return canonical append-only index.jsonl path under root_dir.
  - packsDir(self) -> Path - Return canonical packs/ directory path under root_dir.
  - hasSha(self, content_sha256: str) -> bool - Return True iff content_sha256 is already indexed in this store.
  - lookupSha(self, content_sha256: str) -> Optional[Dict[str, Any]] - Return a copy of the offset index entry for content_sha256 or None.
  - putRecord(self, content_sha256: str, record: Mapping[str, Any], utc_ts: str = '', logical_id: str = '') -> Dict[str, Any] - Store one novel record as a seekable gzip frame or deduplicate.
  - putBatch(self, items: Sequence[Mapping[str, Any]]) -> Dict[str, Any] - Store a batch of records with single-flush index appends and dedup.
  - readFrame(self, shard_rel: str, offset: int, length: int) -> Dict[str, Any] - Seek to exact byte offset in shard_rel and decompress one JSON row.
  - readBySha(self, content_sha256: str) -> Optional[Dict[str, Any]] - Read one record in O(1) seek time by content_sha256, or None.
  - iterRecords(self, wanted_shas: Optional[Set[str]] = None) -> Iterator[Dict[str, Any]] - Yield stored records in index order, optionally filtered by SHA set.
  - stats(self) -> Dict[str, Any] - Return shard count, total records, compressed bytes, and promotion info.

### qs/lib/python/mxy/qs/takeout/tier1/SnapshotManifestStore.py (261 lines, 9,630 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/tier1/TestSnapshotManifestStore.py))

- Summary: v2 snapshot manifest persistence, parity verifier, and incremental delta engine.
- WMC Imports: mxy.qs (takeout)
- Class SnapshotManifestStore - Reads/writes gzipped v2 Takeout manifests and verifies count+digest parity.
  - buildPayload(cls, account: str, snapshot_id: str, source_filename: str, source_format: str, source_size_bytes: int, source_sha256: str, ordered_shas: Sequence[str], ordered_logical_ids: Optional[Sequence[str]] = None, storage_mode: str = AtomicUnitStore.MODE_PACK_SHARD, novel_count: int = 0, dedup_count: int = 0, mutation_count: int = 0, deleted_raw_monolith: bool = False) -> Dict[str, Any] - Build a v2 manifest dict preserving v1 ordered_cell_sha256s keys.
  - writeManifest(cls, manifest_path: str | Path, payload: Mapping[str, Any]) -> Path - Write a gzipped manifest JSON file atomically via os.replace.
  - readManifest(cls, manifest_path: str | Path) -> Dict[str, Any] - Load and validate a v1 or v2 gzipped MyActivity manifest.
  - verifyParity(cls, manifest_path: str | Path, unit_store: AtomicUnitStore, expected_count: Optional[int] = None, recompute_digest: bool = True) -> Dict[str, Any] - Verify 100% count and re-hashed SHA-256 parity across unit_store.
  - markRawDeleted(cls, manifest_path: str | Path, deleted: bool = True) -> Dict[str, Any] - Update deleted_raw_monolith flag on an existing manifest atomically.
  - computeDelta(cls, current_manifest: Mapping[str, Any], prior_manifests: Sequence[Mapping[str, Any]]) -> Dict[str, Any] - Compute strictly novel and mutated SHAs relative to prior manifests.
  - iterCells(cls, manifest_path: str | Path, unit_store: AtomicUnitStore) -> Iterator[Any] - Yield hydrated ActivityCell instances in snapshot manifest order.

### qs/lib/python/mxy/qs/takeout/tier1/TakeoutReconstructor.py (408 lines, 15,283 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/tier1/TestTakeoutReconstructor.py))

- Summary: O(1)-RAM approximate MyActivity.json and MyActivity.html reconstructor.
- WMC Imports: mxy.qs (takeout)
- Class TakeoutReconstructor - Streams approximate MyActivity.{json,html} from a snapshot manifest.
  - cellToJsonItem(cls, cell: Any) -> Dict[str, Any] - Project one ActivityCell into a Takeout MyActivity.json object.
  - cellToHtmlCard(cls, cell: Any) -> str - Render one ActivityCell into an MDL outer-cell HTML card string.
  - streamToWriter(cls, manifest_path: str | Path, unit_store: AtomicUnitStore, writer: Optional[TextIO], target_format: str = 'auto') -> Dict[str, Any] - Stream reconstructed Takeout records to writer in O(1) RAM.
  - reconstruct(cls, manifest_path: str | Path, stream_cas_dir: str | Path, output_path: Optional[str | Path] = None, target_format: str = 'auto', verify_only: bool = False) -> Dict[str, Any] - Reconstruct MyActivity.{json,html} atomically or verify in O(1) RAM.
  - resolveManifest(cls, paths: Any, account: Optional[str] = None, snapshot: str = 'latest', stream: Optional[str] = None) -> Tuple[str, str, Path] - Resolve (account, snapshot_id, manifest_path) from qs.Paths.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register zero-CWD reconstruct-takeout subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace) -> int - Execute reconstruct-takeout CLI subcommand and emit Output receipts.

### qs/lib/python/mxy/qs/takeout/tier1/Tier1Migrator.py (541 lines, 21,036 bytes | Test: OK (qs/tests/python/mxy/qs/takeout/tier1/TestTier1Migrator.py))

- Summary: Chronological Tier-1 pack-shard migrator with parity-gated monolith cleanup.
- WMC Imports: mxy.qs (takeout)
- Class Tier1Migrator - Migrates existing Takeout snapshots and legacy cells into Tier-1 shards.
  - __init__(self, paths: Optional[Any] = None, stream: Optional[str] = None, storage_mode: str = AtomicUnitStore.MODE_PACK_SHARD, clock_fn: Optional[Callable[[], str]] = None) -> None - Bind Paths, target stream slug, storage mode, and optional clock.
  - discoverTargets(self, account: Optional[str] = None, snapshots: Optional[Sequence[str]] = None) -> List[Dict[str, Any]] - Discover chronological snapshot targets containing raw or manifest files.
  - migrateLegacy(self, dry_run: bool = False, unit_store: Optional[AtomicUnitStore] = None) -> Dict[str, Any] - Migrate legacy cells.jsonl.gz records into the active AtomicUnitStore.
  - migrateSnapshot(self, account: str, snapshot_id: str, delete_raw: bool = True, dry_run: bool = False, unit_store: Optional[AtomicUnitStore] = None, detector: Optional[MutationDetector] = None, seen_shas: Optional[Set[str]] = None, progress: Any = None) -> Dict[str, Any] - Migrate one snapshot into Tier-1 shards and verify parity before unlink.
  - migrateAll(self, account: Optional[str] = None, snapshots: Optional[Sequence[str]] = None, delete_raw: bool = True, dry_run: bool = False, migrate_legacy: bool = True, progress: Any = None) -> Dict[str, Any] - Migrate legacy cells and all discovered snapshots chronologically.
  - configureParser(cls, sub: Any) -> argparse.ArgumentParser - Register zero-CWD migrate-tier1 subcommand on qs_takeout.py.
  - runCli(cls, paths: Any, args: argparse.Namespace, progress: Any = None) -> int - Execute migrate-tier1 CLI subcommand and print <=80-col summary.

### qs/lib/python/mxy/qs/web/ActionRunner.py (257 lines, 10,073 bytes | Test: OK (qs/tests/python/mxy/qs/web/TestActionRunner.py))

- Summary: Declarative root /actionz registration and execution runner for WebServer.
- WMC Imports: mxy.qs (memory), mxy.qs.takeout.gemini (catalog)
- Class ActionRunner - Registers and executes root-only /actionz portal actions for qs/web.
  - __init__(self, paths: Any, data_service: Any, borg: Any, cli_runner: Optional[Callable[[List[str], float], Tuple[int, str, str]]] = None) -> None - Bind Paths, DataService, BorgWebServer, and optional CLI runner.
  - defaultSpecs(cls) -> Tuple[Dict[str, Any], ...] - Return declarative Borg /actionz descriptors for qs_takeout.py.
  - registerDefaults(self) -> int - Register default root-only QS action descriptors on BorgWebServer.
  - normPrincipal(self, principal: Mapping[str, Any]) -> Dict[str, Any] - Backfill RolePolicyEngine read/write scopes on principals.
  - listActions(self, principal: Mapping[str, Any]) -> Dict[str, Any] - List declarative /actionz descriptors permitted for principal.
  - runInProcess(self, action_id: str, params: Mapping[str, Any]) -> Dict[str, Any] - Execute validated root action in-process and re-stage bundle.
  - execute(self, principal: Mapping[str, Any], action_id: str, payload: Optional[Mapping[str, Any]] = None) -> Tuple[int, Dict[str, Any]] - Authorize root action via BorgWebServer.list_actions and execute.

### qs/lib/python/mxy/qs/web/DataService.py (688 lines, 26,865 bytes | Test: OK (qs/tests/python/mxy/qs/web/TestDataService.py))

- Summary: Role-aware data, artifact staging, chat search, and quota ROI service.
- WMC Imports: mxy.core (web), mxy.qs (memory), mxy.qs.takeout.gemini (catalog, quota)
- Class DataService - Coordinates RBAC memory/twin views, staging, chat search, and quota ROI.
  - __init__(self, paths: Optional[Any] = None, blob_store: Optional[Any] = None, policy: Optional[Any] = None, clock_fn: Callable[[], float] = time.time, *, blobStore: Optional[Any] = None, clockFn: Optional[Callable[[], float]] = None) -> None - Bind Paths, BlobStoreAdapter, RolePolicyEngine, and epoch clock.
  - isAuthRoot(cls, principal: Optional[Mapping[str, Any]]) -> bool - Return True iff principal is an authenticated non-preview root.
  - requireRoot(cls, principal: Optional[Mapping[str, Any]]) -> None - Raise PermissionError when principal is unauthenticated or non-root.
  - allowedTiers(self, principal: Optional[Mapping[str, Any]]) -> List[str] - Return ordered Story Weaver tiers readable by principal roles.
  - stageArtifacts(self, compile_missing: bool = True) -> Dict[str, Any] - Stage MEMORY.md, STORIES_INDEX.md, and twin packs into BlobStore.
  - queryMemories(self, principal: Optional[Mapping[str, Any]], pattern: Optional[str] = None, kind: Optional[str] = None, category: Optional[str] = None, scope: Optional[str] = None, story_slug: Optional[str] = None, privacy_tier: Optional[str] = None, include_archived: bool = False) -> Dict[str, Any] - Query MEM and STORY records filtered by principal permitted tiers.
  - upsertMemory(self, principal: Optional[Mapping[str, Any]], payload: Mapping[str, Any]) -> Dict[str, Any] - Authorize root, upsert MEM/STORY record(s), and refresh twin packs.
  - archiveMemory(self, principal: Optional[Mapping[str, Any]], slug: str, scope: Optional[str] = None, kind: Optional[str] = None, archived: bool = True) -> Dict[str, Any] - Authorize root, toggle archived state on slug, and recompile packs.
  - twinView(self, principal: Optional[Mapping[str, Any]], tier: Optional[str] = None, artifact: Optional[str] = None) -> Dict[str, Any] - Return Story Weaver Digital Twin manifest and docs for tier.
  - listChats(self, principal: Optional[Mapping[str, Any]], account: Optional[str] = None, source: str = 'all', archetype: Optional[str] = None, title_regex: Optional[str] = None, sprints_only: bool = False, limit: int = 50, provider: Optional[str] = None) -> Dict[str, Any] - List archived chat headers strictly gated to authenticated root.
  - chatsOverview(self, principal: Optional[Mapping[str, Any]], account: Optional[str] = None, provider: Optional[str] = None, max_days: int = 30, recent_limit: int = 20) -> Dict[str, Any] - Return aggregate chat database summary, coverage, and costs for root.
  - inspectChat(self, principal: Optional[Mapping[str, Any]], chat_selector: str = 'latest', account: Optional[str] = None, turn_index: Optional[int] = None, diff_only: bool = False) -> Dict[str, Any] - Return 4-way per-turn provenance and cost inspection for root.
  - searchChats(self, principal: Optional[Mapping[str, Any]], pattern: str, ignore_case: bool = True, account: Optional[str] = None, role: Optional[str] = None, archetype: Optional[str] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, include_thoughts: bool = False, include_summaries: bool = False, max_matches: int = 100) -> Dict[str, Any] - Execute regex search across archived chats gated to root.
  - quotaDashboard(self, principal: Optional[Mapping[str, Any]], account: Optional[str] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, days: float = quota.QuotaReporter.DEFAULT_DAYS, window_hours: float = quota.QuotaReporter.DEFAULT_WINDOW_HOURS, top_windows: int = quota.QuotaReporter.DEFAULT_TOP_WINDOWS, provider: Optional[str] = None, model: Optional[str] = None, by_model: bool = False) -> Dict[str, Any] - Return cumulative tiered API cost, KV-cache, and ROI report for root.
  - quotaChats(self, principal: Optional[Mapping[str, Any]], account: Optional[str] = None, provider: Optional[str] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, days: float = quota.QuotaReporter.DEFAULT_DAYS, top_chats: int = quota.QuotaReporter.DEFAULT_TOP_CHATS, chat_selector: Optional[str] = None, model: Optional[str] = None) -> Dict[str, Any] - Return ranked per-chat or single-chat Turn 1..N AI Studio costs.
  - quotaGraphsHtml(self, principal: Optional[Mapping[str, Any]], account: Optional[str] = None, provider: Optional[str] = None, since_ymd: Optional[str] = None, until_ymd: Optional[str] = None, days: float = quota.QuotaReporter.DEFAULT_DAYS, top_chats: int = 10, chat_selector: Optional[str] = None, model: Optional[str] = None, session_token: Optional[str] = None) -> str - Render root-gated zero-CDN SVG token and AI Studio cost HTML page.

### qs/lib/python/mxy/qs/web/OverviewBuilder.py (532 lines, 19,543 bytes | Test: OK (qs/tests/python/mxy/qs/web/TestOverviewBuilder.py))

- Summary: Aggregates multi-account chat database, provenance, and thinking metrics.
- WMC Imports: mxy.qs.takeout.gemini (catalog, model, store)
- Class OverviewBuilder - Builds aggregate database totals, source coverage, and daily volume.
  - __init__(self, paths: Optional[Any] = None, clock_fn: Callable[[], float] = time.time, *, clockFn: Optional[Callable[[], float]] = None) -> None - Bind Paths and deterministic epoch clock.
  - resolveSources(cls, header: Mapping[str, Any], prov_doc: Optional[Mapping[str, Any]] = None) -> List[str] - Resolve verified upstream capture sources for one chat header.
  - loadProvMap(self, account: str) -> Dict[str, Dict[str, Any]] - Load mirrors/*/provenance/turns.json ledgers keyed by chat_id.
  - loadThinkingMap(self, account: str) -> Dict[str, int] - Load chat_id -> thinking_turn_count from Tier-2 index.json.
  - collectDailyVol(self, accounts: Sequence[str], provider_filter: str = qs.ProviderSpec.FILTER_ALL, max_days: int = 30) -> List[Dict[str, Any]] - Aggregate chronological daily chat, turn, thinking, and tokens.
  - buildOverview(self, account: Optional[str] = None, provider: Optional[str] = None, max_days: int = 30, recent_limit: int = 20) -> Dict[str, Any] - Compile database overview across accounts, providers, and sources.

### qs/lib/python/mxy/qs/web/WebCli.py (284 lines, 9,850 bytes | Test: OK (qs/tests/python/mxy/qs/web/TestWebCli.py))

- Summary: Zero-CWD CLI parser and subcommand runner for the QS Borg web portal.
- WMC Imports: mxy.core (web), mxy.core (workspace), mxy.qs (memory)
- Class WebCli - Builds and executes qs_web.py serve, stage-bundle, and mint-token CLIs.
  - defaultPort(cls, environ: Optional[Mapping[str, str]] = None, fallback: int = DEFAULT_PORT) -> int - Return valid PORT env override in 1..65535 or fallback 7704.
  - buildParser(cls, default_port: Optional[int] = None) -> argparse.ArgumentParser - Build zero-CWD CLI parser for serve, stage-bundle, and mint-token.
  - createHttpServer(qs_srv: Any, host: str = '127.0.0.1', port: int = DEFAULT_PORT, bind_and_activate: bool = True) -> http.server.ThreadingHTTPServer - Create a ThreadingHTTPServer bound to qs_srv.dispatch.
  - runCli(cls, argv: Optional[Sequence[str]] = None, server_cls: Optional[Any] = None) -> int - Execute zero-CWD qs_web CLI subcommand and emit receipts.

### qs/lib/python/mxy/qs/web/WebServer.py (690 lines, 29,832 bytes | Test: OK (qs/tests/python/mxy/qs/web/TestWebServer.py))

- Summary: QS Borg web portal server mounting Story Weaver, Memories, Chats, and Quota.
- WMC Imports: mxy.core (web)
- Class WebServer - Serves qs/web SPA assets, Borg RBAC routes, and root-gated QS APIs.
  - __init__(self, paths: Optional[Any] = None, data_service: Optional[Any] = None, blob_store: Optional[Any] = None, policy: Optional[Any] = None, auth: Optional[Any] = None, secret_key: Optional[str] = None, root_emails: Sequence[str] = ('operator@example.com',), web_root: Optional[str | Path] = None, cli_runner: Optional[Callable[[List[str], float], Tuple[int, str, str]]] = None, clock_fn: Callable[[], float] = time.time, stage_on_init: bool = False, local_root: bool = False, bind_host: str = '127.0.0.1', environ: Optional[Mapping[str, str]] = None) -> None - Bind Paths, RBAC auth, DataService, and BorgWebServer.
  - defaultPolicy(cls, root_emails: Sequence[str] = ('operator@example.com',)) -> Any - Build default QS RolePolicyEngine with root operator bindings.
  - validateLocalBind(cls, host: str, environ: Optional[Mapping[str, str]] = None) -> str - Enforce loopback-only bind host and reject Cloud Run fail-closed.
  - issueToken(self, sub: str, roles: Sequence[str] = ('root',), ttl_sec: int = 86400, preview: bool = False) -> str - Mint a signed session JWT or read-only preview token.
  - authRequest(self, headers: Optional[Mapping[str, str]] = None, query_params: Optional[Mapping[str, Any]] = None, client_host: Optional[str] = '127.0.0.1') -> Dict[str, Any] - Authenticate HTTP headers/tokens or synthesize loopback root.
  - execAction(self, principal: Mapping[str, Any], action_id: str, payload: Optional[Mapping[str, Any]] = None) -> Tuple[int, Dict[str, Any]] - Delegate root /actionz execution to ActionRunner.
  - dispatch(self, method: str, raw_target: str, headers: Optional[Mapping[str, str]] = None, body: bytes = b'', client_host: Optional[str] = '127.0.0.1') -> Tuple[int, Dict[str, str], Iterator[bytes]] - Route HTTP requests across QS /api/*, /actionz/*, and Borg.
  - defaultPort(cls, environ: Optional[Mapping[str, str]] = None) -> int - Return valid PORT env override in 1..65535 or DEFAULT_PORT 7704.
  - createHttpServer(self, host: str = '127.0.0.1', port: Optional[int] = None, bind_and_activate: bool = True) -> http.server.ThreadingHTTPServer - Create a ThreadingHTTPServer bound to WebServer.dispatch.
  - buildParser(cls) -> argparse.ArgumentParser - Build zero-CWD CLI parser for qs_web.py subcommands.
  - runCli(cls, argv: Optional[Sequence[str]] = None) -> int - Execute zero-CWD qs_web CLI subcommand via WebCli.
