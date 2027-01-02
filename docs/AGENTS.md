# qs Agent Directives

Agents modifying qs MUST enforce these project-specific invariants:

- **PEP 420 Namespace, Leaf Exports, & 1:1 Test Parity:** Keep one class per
  file under qs/lib/python/mxy/qs/ across root (PathMigrator, Paths,
  ProviderSpec, ShimCleaner, Stream), cli/ (ChatCmd, HelpFormatter, MaintCmd,
  MemoryQuotaCmd, QsCli, ShellRepl, StreamCmd, StreamRegistry, TakeoutCmd),
  daily/ (DailyHtmlRenderer, DailyTimelineCli, DayTimelineLoader), diary/,
  memory/, privacy/ (PrivacyAuditor, SensitivityClassifier), proto/, streams/
  (BaseStreamCli, BaseTier1Store, BaseTimelineStore, HostLayout, HostStream),
  streams/bash/, streams/chrome/, streams/dmarc/, streams/emacs/,
  streams/food/, streams/hostmon/, streams/journal/, streams/vlc/, web/,
  takeout/ (including AcquisitionGuide, ArchiveImporter, ChromeAccountResolver,
  StreamRouter, TakeoutCatalog, TakeoutExtractor, TakeoutRequestPlanner),
  takeout/tier1/, takeout/chrome/ (BookmarksHtmlParser, ChromeHistoryStreamer,
  ChromeMetaParser, ChromeTakeoutCli, ChromeTakeoutStream, Tier1Store,
  TimelineStore, VisitUnifier), takeout/contacts/ (ContactMerger, ContactsCli,
  ContactsStream, PersonDirectory, SidecarArchiver, Tier1Store, TreeStore,
  VcardParser), takeout/gchat/, takeout/gemini_cfg/ (ConfigStore,
  GemSkillParser, GeminiConfigStream, ScheduleParser, Tier1Store),
  takeout/gmail/, takeout/myactivity/ (ActivityNormalizer, MyActivityCli,
  MyActivityStream, ProductSubdirScanner, SidecarArchiver, Tier1Store,
  TimelineStore), and the six 5-to-12-file takeout/gemini/ subpackages (model,
  store including MirrorMerger, catalog including BucketClassifier, digest,
  corpus including HcipRubricPacker, HcipWaveCache, HcipWaveChainer, and
  HcipWaveEmitter, and quota) with PackageExports leaf __init__.py loaders
  only, mirrored 1:1 by Test*.py suites under qs/tests/python/mxy/qs/. Never
  add __init__.py to lib/, lib/python/, wmc/, tests/, tests/python/, or
  tests/python/mxy/.
- **dnd-Style 7-Category CLI, Interactive REPL, & Dynamic Discovery:** Route
  both qs/bin/mqs and qs/bin/qs.py identically through mxy.qs.cli.QsCli across
  the 7 categorized noun/verb families (get|gt, stream|st, daily|dl, chat|ch,
  memory|mm, quota|qt, maint|mt) plus shell|sh (mxy.qs.cli.ShellRepl) while
  preserving takeout {accounts,request,get} routing via TakeoutCmd and hidden
  legacy compatibility in QsCli and qs/bin/qs_takeout.py. Format --help, -h,
  and helpsh via mxy.qs.cli.HelpFormatter with column-28 aligned descriptions
  and zero ASCII tree glyphs, and discover concrete mxy.qs.Stream plugins
  dynamically via mxy.qs.cli.StreamRegistry.
- **Chrome Profile /u/N Resolution & Takeout Requester:** Map Google emails
  and aliases to Chrome profile directories and /u/{slot}/ Takeout URLs via
  mxy.qs.takeout.ChromeAccountResolver (reading Chrome Local State and
  per-profile Preferences merged with optional git-isolated overrides at
  $METAXY_ROOT/local/config/accounts.json), and validate 60-service Takeout
  requests, launch authenticated --profile-directory windows, or drive CDP/DOM
  checkboxes with JS and bookmarklet fallbacks via TakeoutRequestPlanner.
- **HCIP 5-File Synthesis, Wave Cache, & High-Precision Filter:** Filter
  classified hcip chats and chain non-truncated Layer-A and Layer-B 5-file
  synthesis waves via mqs chat hcip-waves (HcipWaveCache, HcipWaveChainer,
  HcipWaveEmitter, and HcipRubricPacker). Persist classification and 5-file
  readiness metadata in gitignored qs/data/bundles/hcip_chat_waves_cache.json
  keyed by chat_id, turn_count, mtime, updated_at, and 5-file stat signatures
  for sub-second warm --status runs, emit live ProgressReporter lines to stderr
  on cold/incremental scans, strip pack and [READ]/[PROBE] boilerplate before
  topic scoring, exclude [X] and /x SENSITIVE chats plus <=1-turn automated
  sprint/discovery stubs unless --include-sprints is passed, and sync
  {transcript,analysis,summary,details,conversation}.md across
  qs/data/analysis/ and qs/data/hcip_chats/.
- **Non-Destructive Privacy Overlay & Daily HTML Timelines:** Never mutate
  verbatim Tier-1 or Tier-2 records for privacy filtering. Classify events at
  read time via mxy.qs.privacy.SensitivityClassifier (PUBLIC < PERSONAL <
  CONFIDENTIAL < SENSITIVE) merging built-in scope defaults with optional
  git-isolated user rules at ~/.config/wmc/qs/privacy.json (via
  Paths.privacyConfigPath()). Default qs daily safely to --max-tier personal
  and write zero-CDN HTML under gitignored qs/data/daily/.
- **Path-DRY Single-Source-of-Truth & Migration:** Never hardcode
  qs/data/intermediary or gemini_apps strings in qs/lib/ (enforced by
  TestQsStyleAudit.test_flow_path_dry, exempting only Paths.py and
  PathMigrator.py constants). Resolve Tier-2 paths strictly via
  qs.Paths.TIER2_DIR ('stream'), qs.Paths.STREAM_GEMINI ('gemini'),
  paths.streamDir(stream, scope), paths.streamRootDir(), paths.dailyDir(),
  and paths.rawHostDir(host).
- **Orwellian Option 1B, Zero Internal Shims, & Single-SUT Tests:**
  qs/project.json enables style.module_imports, style.option_1b, and
  style.single_sut_tests on port 7704. Enforce <= 20-char PascalCase classes
  (exempting ChromeAccountResolver, SensitivityClassifier, and
  TakeoutRequestPlanner), <= 18-char camelCase public methods, <= 650-line
  newly authored classes (750-line verifier ceiling), and <= 65-line newly
  authored methods (110-line verifier ceiling). Reference same-package siblings
  via relative imports and cross-package collaborators strictly via module-only
  subpackage imports (from mxy.qs import cli, daily, memory, privacy, proto,
  streams, takeout, web). Enforce strict single-SUT test naming via
  TestQsStyleAudit.
- **Tier-2 Protobuf Event Store, OO Stream Bases, & MetaQS v2 Collectors:**
  Use mxy.qs.proto for canonical QsEvent .pbl/.pbl.gz daily ledgers under
  qs/data/stream/{stream}/{scope}/days/. New host streams MUST subclass
  mxy.qs.streams.{BaseTier1Store,BaseTimelineStore,HostStream,BaseStreamCli}
  with SCOPE_KIND='host' (partitioning strictly per host with zero Gmail
  account fallback).
- **Zero-CWD Paths, Atomic Writes, & Isolated TempDirs:** Resolve all paths
  via qs.Paths (never Path.cwd()), write files atomically via
  workspace.AtomicFileWriter, canonicalize scratch test roots with
  Path(tmp).resolve() inside tempfile.TemporaryDirectory (never shutil.rmtree),
  and use bounded context-safe assertTrue substring checks on multi-KB strings.
  Wrap qs/docs/ at 80 columns with zero inline backticks and zero em-dashes.
- **Tracked vs. Gitignored Hygiene:** Track qs/project.json, qs/.gitignore,
  qs/Makefile, qs/requirements.txt, library classes and boundary shims under
  qs/lib/python/, standalone collectors under qs/lib/{bash,emacs}/, CLI scripts
  under qs/bin/ (including mqs and qs.py), static portal assets under qs/web/,
  unit tests and anonymized synthetic fixtures under qs/tests/, and governance
  docs under qs/docs/. Keep personal Takeout exports, qs/data/raw/, CAS
  symlinks, qs/data/stream_cas/, qs/data/stream/, generated HTML timelines
  under qs/data/daily/, normalized HCIP 5-file folders under
  qs/data/hcip_chats/, mirrors, provenance ledgers, memory stores, CLI wave,
  cache, and rubric bundles under qs/data/bundles/, and staged portal artifacts
  gitignored under qs/data/, and keep personal privacy rules and account slot
  overrides outside Git at ~/.config/wmc/qs/privacy.json and
  $METAXY_ROOT/local/config/accounts.json.
