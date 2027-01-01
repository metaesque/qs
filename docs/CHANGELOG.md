# qs Changelog

## 2027-01-01 (Sprint QS-DMARC-AUDIT)

- **DMARC Aggregate XML Archiver & Bounded Parser (mxy.qs.streams.dmarc):**
  Added the 5-class mxy.qs.streams.dmarc subpackage (DmarcXmlParser,
  DmarcReportArchiver, DmarcStream, DmarcAlignmentAuditor, and DmarcCli) with
  PEP 549/562 leaf PackageExports and 1:1 offline Seatbelt single-SUT unit
  tests honoring qs <= 65L method and <= 645L class caps. DmarcXmlParser parses
  RFC 7489 .xml, .xml.gz/.gz, and .zip reports with a 10 MiB decompression cap
  and pre-parse DOCTYPE/ENTITY XXE rejection.
- **CAS Deduplication, Tier-1 Shards, & Tier-2 Spoof Alerts:** Built
  DmarcReportArchiver composing mxy.core.archive.CasArchiveStore.storeBytes and
  BaseTier1Store to deduplicate raw attachments across local, .eml, .mbox, and
  injected read-only IMAP syncs by (org_name, report_id, domain) under
  qs/data/stream_cas/dmarc/. Built DmarcStream (auto-discovered by
  StreamRegistry) emitting dmarc_report and dmarc_spoof_alert QsEvents into
  .pbl.gz daily ledgers under qs/data/stream/dmarc/<account>/days/.
- **Alignment Auditor, Readiness CLI, Make Targets, & DNS Runbook:** Built
  DmarcAlignmentAuditor detecting SPF/DKIM alignment failures and unauthorized
  header_from addresses (such as billing@ or admin@) with 7-to-14-day staged
  verdicts (HOLD_COLLECT, HOLD_FIX_ALIGNMENT, READY_QUARANTINE, READY_REJECT,
  ENFORCED_REJECT) and human-gated Squarespace DNS, legacy GoDaddy
  secureserver[.]net CNAME pruning, and notify.holst[.]ca isolation checklists.
  Added DmarcCli (qs dmarc {ingest,audit,stats}), zero-variable dmarc-audit,
  dmarc-ingest, and dmarc-stats targets in qs/Makefile, dmarc runtime ignores
  in qs/.gitignore, and runbook updates across
  qs/docs/{STREAMS,DESIGN,CHANGELOG}.md.

## 2026-12-23 (Sprint QS-TKO-MYACT)

- **Multi-Product My Activity Subpackage (wmc.qs.takeout.myactivity):** Added
  the 7-class wmc.qs.takeout.myactivity subpackage (ProductSubdirScanner,
  ActivityNormalizer, SidecarArchiver, Tier1Store, TimelineStore,
  MyActivityStream, and MyActivityCli) with PEP 549/562 leaf PackageExports
  and 1:1 offline single-SUT unit tests honoring qs <= 65L method and <= 645L
  class caps. ProductSubdirScanner enumerates all Takeout/My Activity/<Product>
  subdirectories while excluding Gemini Apps, normalizes product slugs
  deterministically, and prefers MyActivity.json over MyActivity.html.
- **O(1)-RAM Tier-1 Pack Shards, Sidecar CAS, & Parity-Gated Pruning:** Built
  SidecarArchiver to deduplicate loose product media into CasArchiveStore
  relative POSIX symlinks through qs/data/archive, and Tier1Store to stream
  MyActivity.json via JsonReader and MyActivity.html via HtmlReader into
  per-product SeekablePackShard/AtomicUnitStore shards under
  qs/data/stream_cas/gactivity/<slug>/ with MutationDetector and v2
  SnapshotManifestStore manifests, verifying 100% count and SHA-256 parity
  before pruning raw monoliths and delegating O(1)-RAM rebuilds to
  TakeoutReconstructor.
- **1.5s HTML/JSON Twin Dedup, Tier-2 QsEvents, Router, CLI, & Docs:** Built
  ActivityNormalizer and TimelineStore to collapse <= 1.5s HTML/JSON twins
  (preferring JSON millisecond precision and union-merging subtitles, URLs,
  snapshots, and sidecar refs) into zero-residual 25-field QsEvent .pbl.gz
  daily ledgers under qs/data/stream/gactivity/<account>/days/ with atomic
  index.json and filtered search. Wired MyActivityStream (STREAM_NAME
  gactivity) into cli.StreamRegistry and StreamRouter.ingestMyActivity, added
  MyActivityCli (qs gactivity {ingest,stats,products,search,reconstruct}),
  added zero-variable myactivity-* targets in qs/Makefile, added gactivity
  runtime ignores to qs/.gitignore, and updated
  qs/docs/{AGENTS,STREAMS,DESIGN,CHANGELOG}.md.

## 2026-12-23 (Sprint QS-CONTACTS-CAS)

- **Real-Takeout vCard Hardening (VcardParser):** Hardened VcardParser to treat
  0-byte and blank .vcf files as valid empty streams, preserve 8-field
  semicolon-delimited ADR extras, tolerate empty grouped X-ABLabel lines
  without dropping fallback types, separate escaped remote PHOTO URLs
  (http/https or VALUE=URI) into photo_urls without base64 decoding, and apply
  deterministic UTC snapshotRev fallback timestamps when cards omit REV.
- **CAS Sidecar Symlinks, Stem Linking, & Multi-Label Trees (SidecarArchiver,
  TreeStore, Tier1Store):** Added SidecarArchiver to archive loose per-label
  image sidecars into CasArchiveStore via verified 0444 blobs and atomic
  relative POSIX symlinks through qs/data/archive, matching contacts by email,
  FN, N, and Takeout (N) duplicate suffixes while recording orphan sidecars.
  Extracted TreeStore to compact full Takeout/Contacts/{Label}/ trees (including
  0-byte .vcf files and space-containing labels) and restore all label
  subdirectories, .vcf files, and CAS sidecars in O(1) RAM with --verify-only
  parity checks while keeping Tier1Store well under the 750-line OO ceiling.
- **Multi-Label Merging, Directory Stats, CLI, & Prototype Fixtures:** Extended
  ContactMerger and PersonDirectory to merge sidecar SHA-256 refs, remote
  photo_urls, 8-field ADR extras, multi-label memberships, and vcard-over-
  fallback REV precedence while exposing sidecar_photo_count, photo_url_count,
  and label indexes. Wired ContactsStream (default CasArchiveStore, tree
  discovery, per-label manifest hydration, and snapshot fallback clock) and
  ContactsCli (--output-dir tree reconstruct and sidecar/label tables), added
  tracked anonymized prototype fixtures under
  qs/tests/fixtures/takeout/contacts/ with test_flow_proto_tree, and synced
  qs/docs/{STREAMS,DESIGN,AGENTS,CHANGELOG}.md.

## 2026-12-23 (Sprint QS-TKO-CONTACTS)

- **Takeout Contacts vCard 3.0/4.0 Subpackage (wmc.qs.takeout.contacts):**
  Added the 6-class wmc.qs.takeout.contacts subpackage (VcardParser,
  ContactMerger, Tier1Store, PersonDirectory, ContactsStream, and ContactsCli)
  with PEP 549/562 leaf package exports and 1:1 offline single-SUT unit tests.
  VcardParser streams .vcf files in O(1) RAM, unfolds RFC 2426/6350 folded
  lines and quoted-printable soft breaks, decodes QUOTED-PRINTABLE (with
  CHARSET fallback) and BASE64/B payloads, parses group X-ABLABEL metadata and
  structured N/ADR tuples, and extracts inline base64, data-URI, and sidecar
  PHOTO descriptors.
- **Tier-1 CAS Pack Shards, Photo Archival, & Tier-2 PersonDirectory:** Built
  Tier1Store storing lossless raw vCard units in SeekablePackShard under
  qs/data/stream_cas/contacts/ with SnapshotManifestStore parity verification,
  approximate .vcf reconstruction, and content-addressed photo archival via
  CasArchiveStore or paths.casRoot(). Built ContactMerger for email and E.164
  phone normalization, conflict-safe cross-snapshot union-merging, and stable
  person_id digests, and PersonDirectory persisting atomic persons.json,
  reverse email/E.164/UID/name directory_index.json maps, and private .pbl.gz
  QsEvent day ledgers under qs/data/stream/contacts/{account}/.
- **StreamRouter Wiring, CLI, Make Targets, & Docs:** Extended StreamRouter to
  auto-detect Takeout/Contacts/*.vcf during secondary Takeout imports, verified
  automatic cli.StreamRegistry discovery for ContactsStream and ContactsCli
  (ingest, stats, lookup, search, reconstruct), added zero-variable
  contacts-{ingest,stats,search-%,reconstruct} targets to qs/Makefile, added
  contacts runtime paths to qs/.gitignore, and documented the pipeline across
  qs/docs/{AGENTS,STREAMS,DESIGN,CHANGELOG}.md.

## 2026-12-23 (Sprint QS-HOSTMON-1)

- **Hostmon 3-Tier Episode Stream Subpackage (wmc.qs.streams.hostmon):** Added
  the 5-class wmc.qs.streams.hostmon subpackage (EpisodeReader, Tier1Store,
  TimelineStore, HostmonStream, and HostmonCli) with PEP 549 leaf
  PackageExports and 1:1 single-SUT unit tests importing strictly wmc.qs and
  wmc.common (zero cross-project imports of wmc.hostmon). EpisodeReader
  discovers *.jsonl and *.jsonl.gz episode files across explicit paths,
  WMC_HOSTMON_EPISODES_DIR, qs/data/raw/hostmon/, and sibling
  hostmon/data/episodes/<host>/<YYYY-MM>/episodes.jsonl with byte-offset resume
  and HostLayout.resolveZone timestamps across all five episode kinds
  (app_focus, hid_idle, net_context, compute_burst, security_listener_change).
- **Tier-1 Shards, Zero-Residual Tier-2 Ledgers, & Standalone CLI:** Built
  Tier1Store under qs/data/stream_cas/hostmon/ with host-isolated watermarks
  and rotation detection, TimelineStore under qs/data/stream/hostmon/<host>/
  emitting verified .pbl.gz and .jsonl QsEvents with zero residual payload_json
  keys and atomic index.json rollups (by_kind, top_apps, security_events),
  HostmonStream (SCOPE_KIND='host', zero Gmail account fallback), HostmonCli
  with <= 80-column TextTable output and Output receipts, and zero-CWD
  qs/bin/qs_hostmon.py.
- **Dynamic Registry, Daily HTML Color, Hygiene, & Docs:** Verified dynamic
  StreamRegistry discovery for qs stream {list,build,stats,search} hostmon in
  TestStreamRegistry and TestHostmonCli, updated DailyHtmlRenderer
  STREAM_COLORS['hostmon'] to high-contrast #0369a1 (avoiding #334155
  scope-badge collision) with unit test coverage, added explicit hostmon
  runtime paths to qs/.gitignore, added zero-variable hostmon-{ingest,
  ingest-%,stats,search-%} targets to qs/Makefile, updated
  qs/docs/{AGENTS,STREAMS,CHANGELOG}.md, and confirmed qs/docs/CLI.md is
  auto-regenerated by hodo-serve from qs/Makefile and qs/bin/qs_hostmon.py.

## 2026-12-22 (Sprint QS-HCIP-CHATS)

- **Sub-50ms Zero-Harvest Chat Title Sync (qs chat rename):** Updated
  store.ChatMirrorStore._syncIntermediaryTitle and _updateChatTitle to patch
  mirror chat.json, Tier-2 chats/{shard}/{cid}.json, and IntermediaryStore
  index.json in place without rebuilding the full index or rewriting turns/
  directories while appending prior titles to title_history. Added
  catalog.HeaderCache.patchTitle to update title and mtime/size signatures in
  catalog_headers.json in O(1), and wired qs chat rename <id> <title> (with
  --account, --reason, --no-intermediary, and --json) in cli.ChatCmd with
  elapsed_ms reporting and Output path receipts.
- **Incremental HCIP Strategy Chat Export & <= 80-Col Pilot Readiness Table:**
  Updated corpus.StrategyChatExporter to skip rendering and rewriting unchanged
  transcript.md folders by source mtime_ns, turn_count, and title signature
  (with --force override and written_count / unchanged_count telemetry).
  Updated corpus.WavePreflight to auto-compute summarizeWaves on --pilot runs
  and render an <= 80-column wmc.common.log.TextTable pilot readiness summary
  alongside Output path receipts, backed by 1:1 single-SUT unit tests.

## 2026-12-20 (Sprint QS-CHROME-CHATHTML)

- **Multi-Profile Chrome Form-Feed Log Stream (wmc.qs.streams.chrome):**
  Refactored HistoryReader, UrlScrubber, DwellStitcher, Tier1Store,
  TimelineStore, ChromeStream, and ChromeCli to ingest WMH's 27-profile qchrome
  form-feed dumps at qs/data/raw/chrome/<profile>/log-<YYYYMMDD>T<HHMMSS>Z.txt
  (3-field 0x0c wire format with explicit UTC millisecond timestamps, following
  symlinks and skipping README and 0-byte files). Added Google auth/session
  param scrubbing (rapt, rart, TL, sidt, osidt, dsh, token, access_token,
  id_token, code, state, sig) preserving search queries, sub-second (<= 1000ms)
  accounts.google.com OAuth redirect chain collapsing, idempotent
  (profile, utc_ms, scrubbed_url) overlap deduplication, immutable file
  watermarks by (rel_path, size_bytes, mtime_ns, sha256) in Tier-1 CAS,
  27-profile SensitivityClassifier defaults, and qs get chrome --run invocation
  of qchrome history all.
- **Zero-CDN Collapsible Chat JSON -> HTML Viewer (qs chat html):** Added
  wmc.qs.takeout.gemini.digest.ChatHtmlRenderer (with 1:1 TestChatHtmlRenderer)
  and wired qs chat html <chat_id_or_json_path> [-o OUT.html] [--open] [--json]
  in ChatCmd. Renders any chat.json mirror or selector into a self-contained
  HTML page with recursive <details data-depth="N"> JSON disclosure nodes
  (Collapse All, Expand All, Depth 1/2/3), turn headers with model, 4-phase
  stopwatch, and receipt badges, collapsible thinking traces, and per-turn plus
  global Raw Markdown vs WYSIWYG toggles with strict HTML escaping.
- **VLC Stream Wiring, Canonical health Takeout Naming, & Nutrition Roadmap:**
  Verified dynamic StreamRegistry discovery and qs stream {build,stats,search}
  vlc execution, added explicit DailyHtmlRenderer palette colors for vlc,
  health, and nutrition, added zero-variable vlc-* and chrome-* Make targets in
  qs/Makefile, renamed Google Takeout Google Health (data-id=fitbit) canonical
  stream mapping from fit to health across TakeoutCatalog, AcquisitionGuide,
  TakeoutExtractor, and tests (keeping fitbit distinct for direct device
  exports), and documented the planned USDA gram-weighted macro/micro-nutrient
  and min/max DRI bounds graphing integration (nutrition / metanutri bridge) in
  qs/docs/STREAMS.md alongside updates to CLI.md, CHROME.md, and CHANGELOG.md.

## 2026-12-19 (Sprint QS-CLI-DAILY)

- **Clean 7-Command Noun/Verb CLI & Dynamic Stream Discovery (wmc.qs.cli):**
  Replaced the cluttered 34-command flat CLI surface with 7 clean noun/verb
  command families (get, stream, daily, chat, memory, quota, maint) implemented
  across QsCli, StreamRegistry, StreamCmd, ChatCmd, MemoryQuotaCmd, and
  MaintCmd, fronted by zero-CWD qs/bin/qs.py with qs/bin/qs_takeout.py slimmed
  to a thin backward-compatible wrapper (retaining hidden legacy dispatch so
  zero existing workflows break). StreamRegistry discovers concrete
  wmc.qs.Stream plugins and companion CLIs dynamically via pkgutil/importlib
  with fault-isolated error capture and zero hardcoded stream lists.
- **60-Service Google Takeout Catalog, Guides, & Multi-Service Extractor:**
  Added wmc.qs.takeout.{TakeoutCatalog,AcquisitionGuide,TakeoutExtractor} with
  1:1 unit tests encoding all 60 Google Takeout services and priority tiers
  A..F (including hangouts_chat -> Google Chat, gmail -> Mail, fitbit -> Google
  Health mapped to stream fit alongside distinct device stream fitbit,
  my_activity -> My Activity, location_history -> Timeline, corto -> Gemini in
  Workspace, and gemini -> Gemini), concise and detailed (-V) qs get guides,
  and traversal-safe ~/Downloads/takeout-*.{tgz,tar.gz,zip} unpacking
  preserving Google Chat {Groups,Users} metadata and CAS-deduplicated File-*
  attachments with <= 80-column per-service summaries.
- **Git-Isolated Privacy Overlay & Cross-Stream Daily HTML Timelines:** Added
  Paths.dailyDir and Paths.privacyConfigPath, wmc.qs.privacy
  (SensitivityClassifier and PrivacyAuditor for qs maint audit-privacy), and
  wmc.qs.daily (DayTimelineLoader, DailyHtmlRenderer, DailyTimelineCli for
  qs daily) assigning ordered tiers PUBLIC < PERSONAL < CONFIDENTIAL <
  SENSITIVE strictly at read time from scope defaults plus optional rules at
  ~/.config/wmc/qs/privacy.json (outside Git), rendering zero-CDN chronological
  YYYY-MM-DD.html and index.html pages under gitignored qs/data/daily/
  defaulting safely to --max-tier personal.
- **Makefile, .gitignore, Style Audit, & Governance Docs:** Updated qs/Makefile
  to invoke qs/bin/qs.py with clean noun/verb commands plus zero-variable
  daily, daily-all, stream-list, stream-build, stream-stats, takeout-catalog,
  and audit-privacy targets, added /data/daily/ to qs/.gitignore, extended
  TestQsStyleAudit across wmc.qs.{cli,daily,privacy} and qs/bin/qs.py, and
  updated qs/docs/{CLI,AGENTS,DESIGN,STREAMS,CHANGELOG}.md.

## 2026-12-19 (Sprint QS-CORE-V2)

- **Path-DRY Unification & Atomic On-Disk PathMigrator:** Centralized Tier-2
  storage paths and canonical stream slugs in wmc.qs.Paths (TIER2_DIR='stream',
  STREAM_GEMINI='gemini', streamDir, streamRootDir, streamScopes, rawHostDir)
  and added wmc.qs.PathMigrator (with 1:1 TestPathMigrator, qs_takeout.py
  migrate-paths, and zero-variable make -C qs migrate-paths-dry /
  migrate-paths). DRY-wired all qs/lib/, qs/bin/, and qs/tests/ callers before
  flipping Paths constants atomically, and enforced zero hardcoded legacy
  qs/data/intermediary or gemini_apps literals across qs/lib/ via
  TestQsStyleAudit.test_flow_path_dry.
- **Host-vs-Account Scope Partitioning & OO Stream Base Hierarchy:** Added
  Stream.SCOPE_KIND (account vs. host) and extracted BaseTier1Store,
  BaseTimelineStore, HostStream, and BaseStreamCli into wmc.qs.streams (with
  1:1 unit tests). Refactored wmc.qs.streams.bash and wmc.qs.streams.emacs onto
  these shared bases, eliminating fake Gmail account defaults and partitioning
  Tier-2 ledgers strictly per host under qs/data/stream/{bash,emacs}/<host>/.
- **Standalone Zero-Dependency MetaQS v2 Collectors & Dual v1/v2 Ingestion:**
  Added tracked qs/lib/bash/metaqs.sh (EPOCHREALTIME dur_ms, cwd, inside_emacs,
  ssh, monthly YYYY-MM.jsonl rotation) and qs/lib/emacs/metaqs.el (focus_out/
  focus_in blur, idle_start/idle_end, edit_ticks, org_heading, tramp metadata,
  monthly YYYY-MM.jsonl rotation). Upgraded HostLayout, HistoryParser,
  EmacsLogReader, BufferScrubber, DwellSynthesizer, Tier1Store, and
  TimelineStore for seamless mixed v1+v2 ingestion with zero residual
  payload_json.
- **Sprint Prompt Checklists & 18-Stream Governance Docs:** Added Path/ID
  Single-Source-of-Truth and Cross-Sibling OO Base-Class Extraction gates to
  config/prompts/{sprint_plan,sprint_project_arch_sweep}.md, recorded ADR 16
  with Path-DRY meta-analysis in qs/docs/DECISIONS.md, documented the full
  18-stream roadmap (including explicit fitbit vs. pixel_watch separation) in
  qs/docs/STREAMS.md, and refreshed qs/docs/{DESIGN,AGENTS,CHANGELOG}.md.

## 2026-12-19 (Sprint QS-HOST-LOGS)

- **Symlink-Safe Per-Host Discovery & MetaQS Timestamps (HostLayout):** Added
  wmc.qs.streams.HostLayout (with 1:1 TestHostLayout) resolving the default
  raw root qs/data/raw/host without creating empty legacy raw/emacs or
  raw/bash directories, following symlinks on both the host root and host
  subdirectories while deduplicating intra-root symlink host aliases unless
  explicitly selected via --host, and parsing 15-char and 22-char MetaQS local
  timestamps (plus optional trailing Z) via zoneinfo.ZoneInfo (default
  America/Edmonton) into UTC epoch fields alongside local_ts and tz_assumed.
- **Real metaqs.el 0x0c Emacs Ingestion & Per-Host Dwell Isolation:** Replaced
  the placeholder flat-directory Emacs parser in wmc.qs.streams.emacs with the
  4-field ASCII form-feed (0x0c) metaqs.el format (<ts><0x0c>E<0x0c><buf>
  <0x0c><target>), stripping trailing CRLF/CR, decoding %<cwd> (process_dir),
  ? (non_file), and file targets with BufferScrubber cwd scrubbing, holding
  binary EOF offsets before incomplete trailing lines, scoping DwellSynthesizer
  strictly per host, keying Tier1Store watermarks by <host>/emacs.log, lifting
  host, local_ts, tz_assumed, target_kind, and cwd into QsEvent.attrs, and
  supporting --host, --tz, and ProgressReporter stderr telemetry on EmacsCli.
- **Real metaqs.sh 0x0c Bash Ingestion & Per-(Host, Shell) Sessions:** Replaced
  the placeholder flat-directory Bash parser in wmc.qs.streams.bash with the
  metaqs.sh session-header ('# HOST: ... USER: ... PID: ... SHELL: ... DATE:
  ... PWD: ...') and 0x0c command format (<ts><0x0c>B<0x0c><rc><0x0c><cmd>)
  with multiline continuation stitching, pre-hash SecretRedactor scrubbing,
  EOF-safe binary cursors, <host>/bash/<shell>.log watermarks persisting
  session_meta across resumes, per-(host, shell) gap-stitched bash_session
  synthesis lifting host, shell, exit_code, session_pid, initial_pwd, local_ts,
  and tz_assumed into QsEvent.attrs, and --host, --shell, --tz, and stderr
  progress telemetry on BashCli.
- **Makefile Host Targets, .gitignore, & Governance Docs:** Added zero-variable
  make -C qs bash-ingest-% and emacs-ingest-% per-host targets, documented
  /data/raw/host in qs/.gitignore, and updated qs/docs/{STREAMS,DESIGN,AGENTS,
  CHANGELOG}.md recording why the initial flat-directory placeholder parsers
  were superseded.

## 2026-12-18 (Sprint QS-EMACS-LOG)

- **Emacs Buffer-Switch Reader, Scrubber, & Dwell Synthesizer:** Added the
  7-class wmc.qs.streams.emacs subpackage (BufferScrubber, EmacsLogReader,
  DwellSynthesizer, Tier1Store, TimelineStore, EmacsStream, and EmacsCli) with
  PEP 549 leaf PackageExports loaders and 1:1 single-SUT unit tests.
  BufferScrubber scrubs sensitive credential files, temp/token buffer names,
  TRAMP passwords, and inline secrets before hashing while inferring project
  slugs and major-mode categories; EmacsLogReader streams JSONL, TSV, pipe, and
  bracketed key-value logs (plain and .gz) in O(1) RAM; and DwellSynthesizer
  computes bounded focus dwell intervals (capped at configurable idle_cap_sec,
  default 300.0s) with zero double-counting across Emacs restarts, PID changes,
  idle gaps, or overlapping host sessions.
- **Tier-1 UTC-Month Pack Shards & Tier-2 .pbl.gz Focus Timelines:** Built
  Tier1Store persisting deduplicated scrubbed entries into UTC-Month
  tier1.SeekablePackShards under qs/data/stream_cas/emacs/ with atomic
  watermarks.json cursor/prefix resume, and TimelineStore emitting canonical
  17-field emacs_focus interval and point QsEvents (zero residual payload_json
  keys) onto .pbl.gz daily ledgers via Stream.dayLedger alongside atomic
  index.json dwell rollups and filtered search.
- **StreamRouter Host CLI Dispatch, Make Targets, & Hygiene:** Added
  StreamRouter.registerHostClis and hostCliHandlers to mount bash and emacs
  CLI verbs cleanly in qs/bin/qs_takeout.py without growing the CLI file, added
  zero-variable make -C qs emacs-ingest, emacs-stats, and emacs-search-%
  targets with <= 80-column TextTable summaries and Output receipts, explicitly
  listed /data/raw/ and /data/intermediary/ in qs/.gitignore, and updated
  qs/docs/{STREAMS,AGENTS,CHANGELOG}.md.

## 2026-12-18 (Sprint ARCH-SWEEP-QS / ARCH-SWEEP-QS-C)

- **Suffix-Duplicate Turn-Inflation Repair:** Extended store.DateShadowHealer
  and store.MirrorHygieneRepairer to collapse shifted suffix-duplicate turns
  non-destructively into _ghost_archive/ and heal harvest date shadows across
  local mirrors and IntermediaryStore during sync-audit --fix-hygiene.
- **ShimCleaner & External-Boundary Protection:** Added qs.ShimCleaner (and
  make -C qs clean-shims / clean-shims-dry) to audit and purge unreferenced
  internal compatibility shims, legacy shim tests, and .bak files while
  protecting the 9 retained todo and audiox external-boundary shims.
- **Single-SUT Test Migration & Style Audit Opt-In:** Enabled
  style.single_sut_tests in qs/project.json, accelerated TestQsStyleAudit with
  AST caching, and migrated qs unit tests and retained boundary-shim suites to
  strict single-SUT naming (<= 45-char names, <= 12-char single-word suffixes,
  zero _and_, <= 65L methods, and <= 645L classes).

## 2026-12-17 (Sprint SPRINT-FINISHER)

- **Canonical Sprint Title Sync in ChatMirrorStore:** Updated
  store.ChatMirrorStore.archiveChat to apply incoming force_title and
  canonical_title values via Chat.applyTitle across both mirror chat.json and
  IntermediaryStore, and exposed updateChatTitle for direct disk metadata sync
  while trimming redundant lines to stay within the 645L class cap.
- **Zero-Anomaly Canonical Sprint Title Auditing:** Updated
  catalog.TitleAuditor so canonical '<primary_project>: Sprint <sprint_id>'
  titles pass auditChat cleanly with zero anomalies and zero sprint_id
  truncation, backed by 1:1 regression tests.

## 2026-12-17 (Sprint COMMON-TABLE-QS)

- **Real-Time Eager ProgressTable Streaming in sync-audit:** Forwarded
  eager_header=True in ProgressReporter.startTable, replaced synchronous
  pre-loop IntermediaryStore.iterChats() materialization in
  MirrorHygieneRepairer.repairAccount with on-demand per-chat loadChat() after
  eager header flush, and updated ChatSyncAuditor._loadInterChats and
  auditStore so every multi-chat disk loop flushes its ProgressTable header
  before iteration 1 reads and streams rows per chat in real time.
- **TextTable & Dollar Truncation in qs list:** Refactored
  catalog.ChatCatalog.formatListTable and _formatWideTable to render compact
  <= 80-column, --wide, and --full-id tables through wmc.common.log.TextTable
  with single-char '$' title truncation and zero-backtick sanitization, backed
  by 1:1 regression tests.

## 2026-12-17 (Sprint COMMON-PROG-TBL)

- **ProgressReporter Columnar Table Bridge:** Added ProgressReporter.startTable
  (plus start_table alias) delegating to wmc.common.log.ProgressTable with
  section-local clock injection, stream and custom sink routing, JSON-mode
  stderr forwarding, and quiet suppression while preserving 100% compatibility
  for legacy ProgressReporter and TakeoutProgressReporter callers.
- **QS sync-audit & MirrorHygieneRepairer ProgressTable Cutover:** Replaced
  repetitive PROGRESS loop lines across ChatSyncAuditor (Tier-2 chat loading,
  mirror loading, and chat auditing) and MirrorHygieneRepairer.repairAccount
  (--fix-hygiene dry-run and apply) with aligned columnar ProgressTable
  sections using isolated per-loop elapsed seconds, auto-scaled cadence (or
  explicit --progress-every N), --json stderr routing, and --quiet suppression.

## v0.8.12 (2026-12-17)

- **Content-Hashed Mirror Replay Guard (Sprint QS-MIRROR-DEDUP):** Added
  DateShadowHealer.normTurnHashes and findContentMatch and wired
  ChatMirrorStore._mergePayloadTurns to match normalized (prompt_sha256,
  response_sha256) against existing turns before allocating trailing
  turns/{NNN} folders so virtual-scroll re-reads merge idempotently in place.
  Tightened Turn.backfillFrom so existing positive thought_duration_sec and
  4-phase millisecond stopwatch timestamps are preserved against 0.0s or None
  replay payloads while upgrading 0.0 placeholders.
- **Retroactive Ghost-Turn Hygiene Pruner:** Added
  DateShadowHealer.findGhostDuplicates and archiveGhostSlots and extended
  MirrorHygieneRepairer (inspectChatDir, repairChatDir, repairAccount) and
  ChatSyncAuditor (auditStore, formatAuditReport) so qs_takeout.py sync-audit
  --fix-hygiene (both --dry-run preview and apply) detects trailing or adjacent
  verbatim ghost-replay slots, non-destructively archives duplicates under
  _ghost_archive/, merges richer timings into kept slots, and contiguously
  renumbers surviving turns 1..M.
- **32-Tok/Sec Audio Attachment Token Calibration:** Added AUDIO_EXTS (.m4a,
  .mp3, .wav, .ogg, .opus, .aac), parseAudioSpanSec, and estimateAudioTokens to
  model.ThinkingTokenCalibrator and delegated from QuotaReporter.attTokens so
  audio attachments bill at 32 tokens/sec from _HHhMMmSSs_to_HHhMMmSSs chunk
  spans (or bytes/128 ~32 kbps speech fallback) instead of UTF-8 text bytes/4.

## v0.8.11 (2026-12-17)

- **Ledger-Backed 4-Neon and 4-Carbon Episode Attribution (Sprint
  QS-TIER-TRUTH):** Added TierAuditAnalyzer.inferTurnModel and bumped
  SprintEpisodeLedger to schema v2 (emitting provenance_source on every
  sprint_episodes.jsonl row) so unverified Gemini Web footer turns infer
  effective model_slug with provenance_source='ledger_inferred' from line-1
  /{model} slash headers, active sprint ledger batch_spec model/tier fields,
  and post-v1.13.37 config/model_tiers.json routine_defaults plus 2-strike
  repair_escalation rules. Guarded TierAuditAnalyzer.recommendTiers so healthy
  4-neon MED buckets meeting >= 65% 1-shot rate or <= 0.50 repairs/episode are
  never recommended for promotion to 4-carbon HIGH.
- **Continuation-Aware Velocity Scorecard & Ghost-Replay Deduplication:**
  Added FailureDigestor.stripGhostTurns and chat-executed base-batch (B_chat)
  counting, bumped ForensicPacker cache schema to v2, excluded trailing
  post-sprint Q&A and 0.0s mirror ghost-replay turns from active Actual Turns,
  used B_chat as the velocity denominator on continuation chats, and added
  separate Chat Base, Overhead (Actual vs. Setup_min + B_chat), Post-Sprint
  Q&A, and Ghost Turns columns to FailureDigestor.renderScorecard.

## v0.8.10 (2026-12-17)

- **7-Day 90%-Cap Weekly Quota Glidepath Tracker (Sprint QS-WEEKLY-NEON):**
  Added quota.WeeklyGlidepathCalculator (with 1:1
  TestWeeklyGlidepathCalculator) modeling the 168-hour weekly reset cycle
  (default Tue 22:32 local anchor and 90.0% raw usable cap = 12.86%/day linear
  budget) with live --weekly-pct / --five-hour-pct CLI overrides and read-only
  snapshot fallback across qs/data/quota_snapshot.json,
  todo/data/quota_snapshot.json, and todo/data/.sync_todos_state.json. Wired
  WeeklyGlidepathCalculator into QuotaReporter.analyze and
  QuotaFormatter.renderGlidepath so make -C qs quota prints <= 80-column
  Day 1..7 target vs. actual raw %, carryover surplus/deficit, and remaining
  4-neon MED, 4-neon HIGH, and 4-carbon HIGH batch capacity.
- **Empirical 4-Neon vs. 4-Carbon Worker Velocity & Compliance Scorecard:**
  Added WorkImpactScorer.scoreEpisode for per-episode AST method and active
  hour attribution, upgraded digest.TierAuditAnalyzer (with renderWorkerCard)
  to compare archived episodes across (4-neon MED, 4-neon HIGH, 4-carbon MED,
  4-carbon HIGH, 4-hydrogen LOW) on median TTFT, decode tok/s, 1-shot pass %,
  422/verifier rule-violation rate, net AST methods per active hour, calibrated
  KV USD per method, and calibrated quota burn % per method, and wired the
  scorecard into SprintAuditWaveExporter (make -C qs sprint-audit and
  --tier-audit) with persisted tier_audit_report.md receipts.

## v1.13.40 - 2026-12-16

- **Lockstep @transcript Digest Pairing (Sprint 2C-2C-SLASH-WIN):** Aligned
  qs archive digest and mirror lookups with todo ReadShorthandResolver and
  GeminiChatArchiveService @transcript:<chat_id|alias|latest> expansion,
  symbolic chat_aliases.json resolution, and GemX v1.13.40 Copy Raw MD and
  4-Tick Fence turn workflows.

## v0.8.9 (2026-12-16)

- **In-Memory Post-Hygiene Dry-Run Conflict Simulation:** Upgraded
  store.MirrorHygieneRepairer and store.ChatSyncAuditor so qs_takeout.py
  sync-audit --fix-hygiene --dry-run constructs simulated post-hygiene mirror
  and Tier-2 Chat models in RAM (with shifted virtual-scroll slots, leaked
  attachment-chip lines, and bold-corrupted dunders repaired and zero disk
  writes) before Phase-4 cross-store auditing, reporting both
  pre_hygiene_conflicts and post_hygiene_conflicts instead of stale pre-repair
  slot-shift divergences.
- **Content-Aligned Harvest Date-Shadow Healer:** Added store.DateShadowHealer
  (with 1:1 TestDateShadowHealer) and wired automatic harvest_date_shadow
  healing into sync-audit --fix-hygiene and --repair, restoring zero-epoch
  harvest fallback dates and deterministic turn IDs from content-aligned
  Takeout timestamps in IntermediaryStore and ProvenanceStore without reading
  or mutating Tier-1 CAS streams.
- **Compact Scope-Outcome and Date-Stamped Series Title Auditor:** Added
  catalog.TitleNormalizer (with 1:1 TestTitleNormalizer) and upgraded
  catalog.TitleAuditor (qs_takeout.py audit-titles) to normalize uppercase and
  legacy prefixes (HCIP, GemX, gemx, GemClaw, MetaMedia, MetaComm, MetaAudio,
  Philosophy) to canonical lowercase repo slugs (chelax, hcip, metamedia, qs,
  rfq, audiox, metafin, hays75) and concise life scopes (Tax, Travel, Phil),
  replace opaque part N recurring suffixes with creation-date (MMM D) labels,
  and enforce <= 48-char word-boundary titles.

## v0.8.8 (2026-12-16)

- **O(1) Archived-Turn Lookup and Virtual-Scroll Mirror Hygiene Repairer:**
  Added store.MirrorHygieneRepairer (with 1:1 TestMirrorHygieneRepairer) and
  re-exported store.MirrorStore and catalog.SyncAuditor via leaf PackageExports
  loaders. Exposed stat-signature-cached O(1) archivedTurnNums and
  hudTurnStatus (T{k}/{N} status badges with zero Chat or Turn hydration) on
  ChatMirrorStore, and wired idempotent qs_takeout.py sync-audit --fix-hygiene
  and --dry-run (v0.8.8) into ChatSyncAuditor to heal shifted virtual-scroll
  live turn slots, strip standalone leaked attachment-chip label lines outside
  fenced code blocks in response.md, and restore bold-corrupted dunder
  identifiers without mutating raw Tier-1 CAS streams.
- **Calibrated Thinking-Token and >200k Tiered KV Cost Estimator:** Added
  model.ThinkingTokenCalibrator (re-exported as quota.ThinkingTokenCalibrator
  alongside quota.QuotaWindowReporter with 1:1 TestThinkingTokenCalibrator) and
  upgraded quota.CostCalibrator to estimate billed internal thinking tokens
  from 4-phase stopwatch thought_duration_sec and TTFT, model family (4 Carbon,
  4 Neon, and 4 Hydrogen), thinking gear, and visible thought-summary expansion
  floors while splitting <= 200k (1x) vs. > 200k (2x) tiered AI Studio pricing
  and implicit KV-cache hit discounts.
- **Dual Visible vs. Calibrated API Cost Reporting:** Updated
  quota.QuotaFormatter and quota.WorkImpactScorer (schema v2, lazily
  re-exported as digest.WorkImpactScorer) so make -C qs quota (--days,
  --by-chat, and --chat) and make -C qs sprint-audit report both Verified
  Visible-Token Cost and Calibrated Thinking-Adjusted API Cost within aligned
  <= 80-column zero-backtick tables.

## v0.8.7 (2026-12-15)

- **AST Mode-B Sprint Work-Output and Self-Churn Scorecard:** Added
  quota.WorkImpactScorer and quota.ImpactParser (lazily re-exported as
  digest.WorkImpactScorer with 1:1 TestWorkImpactScorer and TestImpactParser
  suites) correlating settled Mode B FILE (including PART=k/N chunks) and PATCH
  blocks across archived sprints with read-only todo/data/sprints ledgers
  (created_files, external_writes, and batches), SprintEpisodeLedger repair
  counts, and CostCalibrator KV-cached AI Studio USD and token totals to compute
  files created vs. patched, Python and JS classes and methods added or
  modified, gross vs. net lines written, repair-turn Self-Churn Ratio, and
  USD/tokens per net symbol in gitignored sprint_work_impact.jsonl and an
  aligned <= 80-column zero-backtick Impact vs. Self-Repair Churn table.
- **Three-Source Chat Provenance Matrix and CLI Flags:** Added
  catalog.ProvenanceReporter (and 1:1 TestProvenanceReporter), extended
  qs_takeout.py (v0.8.7) with quota --sources across rolling --days N windows
  and list --sources across the full catalog, and added zero-variable make -C qs
  chat-sources reporting <= 80-column Takeout (T), Harvest (H), and Live (L)
  single-source and overlap counts (T-only, H-only, L-only, T+H, T+L, H+L,
  T+H+L), turn-delta mismatches, and per-chat T/H/L/M turn columns.
- **Sprint-Audit Work-Impact Integration:** Wired WorkImpactScorer.runAudit into
  digest.SprintAuditWaveExporter (qs_takeout.py sprint-audit and make -C qs
  sprint-audit), embedding sprint_work_impact.md inside the <= 120 KB Layer-2
  delta pack, ignoring sprint_work_impact* under qs/data/bundles/ in
  qs/.gitignore, and emitting explicit Output path receipts.

## v0.8.6 (2026-12-15)

- **Zero-CDN Interactive SVG Token and Cost Graphs:** Added
  quota.QuotaGraphRenderer and quota.QuotaSeriesBuilder (with 1:1 unit test
  suites) rendering self-contained zero-CDN SVG and HTML5 charts for Per-Chat
  dual-axis timelines (wall-clock timestamp vs. gap-compressing turn-index
  X-axis toggle, Left Y-axis Cached Input vs. Uncached New Input token bars and
  scaled Output plus Calibrated Thinking overlay, Right Y-axis cumulative
  KV-Cached vs. Stateless AI Studio USD curves, and per-turn hover tooltips)
  and Per-Day rolling portfolios plotted against the 6.54 USD/day (199 USD/mo
  Google AI Ultra) break-even reference line with net ROI summary cards.
- **CLI --graph-html and Zero-Variable make quota-graphs:** Extended
  QuotaReporter and qs_takeout.py quota (v0.8.6) with --graph-html across
  rolling --days N windows, --by-chat top-chats timeline galleries, and --chat
  single-chat drilldowns, added zero-variable make -C qs quota-graphs, ignored
  generated HTML bundles under qs/data/bundles/ in qs/.gitignore, and emitted
  explicit Output stdout receipts.
- **Port 7704 QS Web Portal /quota-graphs Route:** Added root-gated
  DataService.quotaGraphsHtml and mounted GET and HEAD /quota-graphs (with
  days, chat, top_chats, provider, model, and session token query selectors) on
  the port 7704 WebServer portal.

## v0.8.5 (2026-12-15)

- **Empirical Per-Tier 5-Hour Quota Burn Calibrator:** Added
  quota.SprintQuotaCalibrator (and 1:1 TestSprintQuotaCalibrator) plus
  zero-variable make -C qs calibrate-quota on qs_takeout.py pre-filtering warm
  sprint headers, streaming bounded [k/N] stdout progress across ledger scans,
  chat hydration, and token-burn replay, and correlating archived sprint batch
  turns, CostCalibrator token volumes, and 5-hour usage deltas across
  (4 Carbon, 4 Neon, 4 Hydrogen) x thinking gear into gitignored
  qs/data/quota_calibration.json and an aligned <= 80-column burn table.
- **Pre- vs. Post-v1.13.33 Era Thrash Scorecard:** Extracted
  digest.ThrashEraScorer (and 1:1 TestThrashEraScorer) and delegated from frozen
  digest.ThrashDetector (upgrading sprint_thrash_ledger.jsonl to schema v2 with
  engine_version and era_bucket metadata) to partition archived sprints across
  the v1.13.33 engine boundary and print a <= 80-column pre- vs. post-v1.13.33
  ghost-draft and duplicate-chip thrash comparison in make -C qs sprint-audit.

## v0.8.4 (2026-12-14)

- **Sprint Ghost-Draft, Duplicate-Chip, and Wasted-Token Thrash Detector:**
  Added digest.ThrashDetector (and 1:1 TestThrashDetector) scanning archived
  sprint turns to detect cross-turn ghost repair prompts after discovery,
  blueprint, or passing turns and stale batch targets, parenthesized (1)/(2)
  duplicate attachment chip retries, and canned platform error or refusal turns,
  persisting warm sub-300ms signature-keyed rows in sprint_thrash_ledger.jsonl
  and surfacing a <= 80-column Pareto report in make -C qs sprint-audit.
- **Strategy-Chat 5-File Exporter:** Added corpus.StrategyChatExporter (and 1:1
  TestStrategyChatExporter) plus zero-variable make -C qs export-hcip-chats on
  qs_takeout.py exporting tagged HCIP design and architecture chats into
  normalized 5-file transcript.md folders with legacy Layer-A promotion,
  preserved synthesis siblings, hcip_strategy_chats.json metadata, and explicit
  Output stdout receipts.

## v0.8.3 (2026-12-14)

- **Suffix and Sprint-ID Chat Selectors:** Added catalog.ChatSelector and wired
  ChatCatalog, ChatSearcher, ChatInspector, TurnExtractor, TranscriptExporter,
  and ForensicPacker to resolve exact 16-hex chat IDs, unique hex prefixes,
  unique 6-or-more-character hex suffixes (such as trailing 8-hex IDs from
  gemx_sprint.py list), /u/N/app/ scopes, #TurnK anchors, and active RUNNING,
  PAUSED, or COMPLETED sprint_id ledgers in todo/data/sprints/.
- **Fast Non-Hydrating Catalog Grep:** Upgraded ChatCatalog.listChats (-g /
  --grep) and ChatSearcher.matchesChat to match warm HeaderCache fields
  (chat_id, shorthand, sprint_id, title, and emitted_files) in O(1) and scan
  transcript.md, mirror turn Markdown files, or raw JSON string payloads
  directly with zero HeaderCache.hydrateChat or ChatMerger.dedupTurns passes.
- **Stage 403 Header Fix and Non-Fatal Dispatch Fallback:** Aligned
  ForensicPacker.dispatchToMc POST headers to localhost:8766 /composer-queue
  with X-WMC-Hodo-Client set to hodo-emacs-cli, and caught HTTPError and
  URLError non-fatally after persisting sprint_pack.txt so qs_takeout.py
  sprint-pack --stage prints an actionable warning alongside the written Output
  path receipt.

## v0.8.2 (2026-12-14)

- **Indented Sub-Phase Progress Heartbeats:** Extended ProgressReporter with
  subphase and emitSubstep (plus emit_substep alias) emitting flushed,
  zero-backtick, <= 80-column indented sub-phase lines that stay silent when a
  sub-phase finishes under 1.5s, emit heartbeats every >= 2.0s or bounded item
  delta during cold HeaderCache and sprint-ledger scans, and suppress output
  under --quiet and --json.
- **Sub-2s Warm Sprint Target Selection & Lazy Digest Hydration:** Routed
  ForensicPacker and SprintEpisodeLedger through single-pass warm HeaderCache
  matching (including /app/ and /u/N/app/ top-level and batch chat scopes in
  ChatCatalog and ForensicPacker), removed upfront full-archive
  TranscriptExporter.exportCatalog scans and double Chat.fromDict hydration,
  and persisted signature-keyed sprint_forensic_cache.json entries so warm
  sprint-pack-unreviewed and sprint-pareto runs perform zero Chat hydration.

## v0.8.1 (2026-12-14)

- **Flushed Stdout Progress Primitives:** Added ProgressReporter.forStdout and
  ProgressReporter.emitStep (plus for_stdout and emit_step aliases) emitting
  flushed, zero-backtick, <= 80-column stdout milestones at bounded [k/N] item
  and wall-clock cadences.
- **Forensic CLI Progress & Quiet Suppression:** Wired immediate flushed stdout
  progress telemetry across make -C qs sprint-pareto (SprintEpisodeLedger
  ledger scans, bounded [k/N] chat mirror hydration, and sprint_episodes.jsonl
  writes), make -C qs sprint-audit (SprintAuditWaveExporter Layer-0 era stats,
  [k/N] uncarded sprint scans, and <= 120 KB Layer-2 reducer bundle assembly),
  and make -C qs sprint-pack / sprint-pack-unreviewed (ForensicPacker [k/N]
  per-sprint digest exports), suppressed automatically under --json and
  -q / --quiet.

## v0.2.0 (2026-11-22)

- **Core Takeout Streaming Infrastructure:** Implemented wmc.qs core
  (WorkspacePaths, abstract Stream) and generic wmc.qs.takeout infrastructure
  (TakeoutAttachment, MyActivityCell, streaming MyActivityHtmlReader with
  .manifest.json.gz cell-CAS compaction, and stdlib HtmlMarkdownConverter).
- **Gemini Domain Models & Attachment Resolution:** Implemented
  wmc.qs.takeout.gemini domain models (Prompt, Response, Turn, Chat) and
  GeminiActivityParser resolving percent-20, colon-to-underscore, and
  MIME-remapped attachments, linking same-16hex-token generated media, and
  excluding non-tokenized human scratch files.
- **Intermediary Store, Bundler, & Zero-CWD CLI:** Added
  GeminiIntermediaryStore (monotonic cross-snapshot union merging across
  chats/, days/, events/, and index.json), GeminiStream, ChatDigestBundler
  (prompts_only, compressed, full), and the Zero-CWD qs/bin/qs_takeout.py CLI
  (archive, parse, ingest, stats, bundle).

## v0.1.0 (2026-11-21)

- **Project Layout Initialization:** Initialized formal MetaClaw qs project
  structure (Makefile, requirements.txt, bin/, data/, docs/, lib/, tests/).
- **Architecture & CAS Specifications:** Authored architectural design, agent
  directives, ADRs, and technical implementation specifications for
  wmc.common.archive CAS deduplication and the wmc.qs.takeout.gemini
  Tier-1/Tier-2 ingestion and meta-analysis engine.

## 2026-12-18 (Sprint QS-T1-ATOMIC)

- **Tier-1 Seekable Pack-Shard & Atomic Unit Engine:** Added the 6-class
  wmc.qs.takeout.tier1 subpackage (SeekablePackShard, AtomicUnitStore,
  SnapshotManifestStore, MutationDetector, TakeoutReconstructor, and
  Tier1Migrator) with 1:1 single-SUT unit tests storing novel Takeout records
  as O(1)-seekable multi-member RFC 1952 gzip frames partitioned by UTC-Month
  (with byte rollover and UTC-Day promotion) or 1-file-per-unit mode, plus
  transparent read fallback to legacy cells.jsonl.gz.
- **Logical-vs-Content Google Mutation Detector:** Separated logical record
  identity (chat_id + 1.5s cross-format UTC bucket with +/-1 boundary check +
  16-hex normalized prompt prefix hash) from content_sha256 in
  logical_index.json so cross-format HTML-to-JSON upgrades deduplicate cleanly
  while genuine retroactive Google edits and citation redactions append
  non-destructive diffs to upstream_mutations.jsonl.
- **O(1) Reconstruction, Incremental Deltas, & Auto Raw Deletion:** Added
  TakeoutReconstructor (qs_takeout.py reconstruct-takeout) and Tier1Migrator
  (qs_takeout.py migrate-tier1 plus make -C qs migrate-tier1-dry,
  migrate-tier1, and reconstruct-takeout), routed HtmlReader and ArchiveImporter
  through wmc.qs.takeout.tier1 with default parity-gated raw monolith deletion
  (--no-remove-original-activity / --keep-raw opt-out), and updated
  ActivityParser and GeminiStream to feed strictly novel/mutated manifest
  deltas into IntermediaryStore.

## 2026-12-18 (Sprint QS-PROTO-T2)

- **Tier-2 Universal QsEvent Schema & Varint Frame Store (wmc.qs.proto):**
  Added the 5-class wmc.qs.proto subpackage (EventSchema, FrameCodec,
  EventFrameStore, DayLedgerAdapter, and ProtoCli) with PEP 549 leaf exports
  and 1:1 single-SUT unit tests. EventSchema dynamically compiles the 17-field
  QsEvent proto3 descriptor via google.protobuf.descriptor_pb2 and
  DescriptorPool alongside a 100% wire-compatible pure-Python proto3 codec and
  textproto bridge, while FrameCodec and EventFrameStore provide unsigned
  LEB128 varint framing for raw .pbl and multi-member RFC 1952 gzipped .pbl.gz
  files with crash-safe truncated-tail recovery.
- **Dual-Read Daily Timelines & Bidirectional pb CLI:** Wired
  DayLedgerAdapter into IntermediaryStore (dual-reading .pbl.gz, .pbl, and
  .jsonl days with multi-format pruning) and Stream.dayLedger, added
  qs_takeout.py pb cat (JSONL and textproto stdout), pb from-jsonl (compiling
  with <= 80-column TextTable size/ratio/speed stats), and pb verify (single
  file or full qs/data/intermediary/ scan), added zero-variable make -C qs
  pb-verify, and registered wmc.qs.proto in TestQsStyleAudit.
- **Concise STREAMS.md Migration & Governance Docs:** Authored zero-backtick
  qs/docs/STREAMS.md replacing STREAMS_AND_TAKEOUT.md (documenting Tier-2
  Protobuf framing alongside all 60 Google Takeout services and 5 host streams)
  and updated qs/docs/{DESIGN,DECISIONS,AGENTS}.md with ADR 15.

## 2026-12-18 (QS-PROTO-T2 Residual Catch-All & TextTable Follow-Up)

- **Residual-Only payload_json Catch-All & Account Fallback:** Fixed raw .pbl
  size bloat observed on 2026-12-18.jsonl (16.66 MB raw .pbl vs. 12.49 MB JSONL
  caused by duplicating ~4.1 MB of prompt.markdown into both text_body and
  payload_json). Updated EventSchema.fromDayRecord and toDayRecord to strip
  lifted prompt.markdown, content_markdown, and text_body from payload_json
  with a lossless __qs_body restore marker, fall back to account_email for the
  canonical account field, and expose EventSchema.residualKeys.
- **Automated Residual Audit CLI & Fixed TextTable Widths:** Added
  qs_takeout.py pb residuals [PATH] [--top N] [--json] (ProtoCli.auditResiduals
  and formatResiduals) to rank unmodeled payload_json keys by byte footprint
  for sweep sprints, and replaced bare header strings in
  ProtoCli.formatStatsTable and formatVerifyTable with explicit 80-column
  wmc.common.log.ProgressColumn specs to eliminate 8-char dollar truncation.

## 2026-12-18 (Sprint QS-GMAIL-TKO)

- **O(1)-RAM Gmail .mbox Streamer, MIME-to-CAS Dedup, & Footer Stripper:**
  Added the 8-class wmc.qs.takeout.gmail subpackage (MboxStreamer,
  MimeExtractor, QuoteStripper, EmailClassifier, Tier1Store, ThreadStore,
  GmailStream, and GmailCli) with PEP 549 leaf exports and 1:1 single-SUT unit
  tests. Streams multi-GB RFC 4155 mboxrd files in O(1) RAM decoding RFC 2047
  headers, X-GM-THRID, and X-GM-LABELS while skipping [Gmail]/Spam and
  [Gmail]/Trash by default; deduplicates >= 4 KB binary MIME attachments into
  CasArchiveStore with reversible X-WMC-CAS-* pointer headers; and strips
  strictly terminal quoted thread footers without altering interleaved inline
  quotes.
- **Four-Tier Significance, Sub-Email Digital Twin Pairs, & Tier-1/Tier-2
  Stores:** Classified messages into Tier S (authored_human, 100), Tier A
  (direct_human_inbound, 80), Tier B (transactional_record, 50), and Tier C
  (bulk_or_automated, 20), emitting sub-email exchange_units pairing inline
  quote/reply blocks and non-inlined parent replies via In-Reply-To and
  X-GM-THRID. Persisted immutable per-email Tier-1 units in UTC-Month
  SeekablePackShards with parity-gated raw .mbox deletion and O(1) approximate
  reconstruction, plus Tier-2 union-merged thread JSON and canonical .pbl.gz
  QsEvent daily ledgers via Stream.dayLedger.
- **ArchiveImporter Auto-Detection, CLI, Make Targets, & Docs:** Wired
  Takeout/Mail/*.mbox auto-detection into ArchiveImporter.importDownloads,
  registered qs_takeout.py gmail {ingest,status,reconstruct,inspect-thread},
  added zero-variable make -C qs gmail-ingest, gmail-status, and
  gmail-reconstruct targets, and updated qs/docs/DESIGN.md and
  qs/docs/STREAMS.md.

## 2026-12-18 (Sprint QS-GCHAT-TKO)

- **O(1)-RAM Google Chat Streamer & Adaptive Per-Group Tier-1 Store:** Added
  the 7-class wmc.qs.takeout.gchat subpackage (ChatStreamer,
  AttachmentArchiver, Tier1Store, ThreadStitcher, ThreadStore, GchatStream, and
  GchatCli) with PEP 549 leaf exports and 1:1 single-SUT unit tests, plus
  optional daily_burst_count UTC-Day auto-promotion on tier1.SeekablePackShard
  and tier1.AtomicUnitStore. Streams Takeout/Google Chat/Groups/*/messages.json
  in O(1) RAM, deduplicates exported media into CasArchiveStore relative POSIX
  symlinks, partitions each contact or Space into immutable compressed
  UTC-Month slices by default while auto-promoting high-volume contacts or
  Spaces into UTC-Day slices, logs cross-Takeout edits and deletions
  non-destructively to upstream_mutations.jsonl, verifies 100% SHA-256 parity
  before auto-deleting raw messages.json monoliths, and supports O(1)-RAM
  approximate messages.json reconstruction.
- **Instantaneous Duration-0 QsEvents & 90-Minute Heuristic DM Threader:**
  Added ThreadStitcher and ThreadStore to stitch conversational thread entities
  via native Space topic_id when present and a configurable 90-minute
  inactivity-gap heuristic on 1-to-1 and flat DMs, persisting union-merged
  groups/, sharded threads/, index.json, and instantaneous duration-0 QsEvent
  records onto Tier-2 .pbl.gz or .jsonl daily timelines via Stream.dayLedger.
- **StreamRouter Auto-Detection, TextTable CLI, Make Targets, & Docs:**
  Extracted wmc.qs.takeout.StreamRouter to handle secondary Takeout/Mail and
  Takeout/Google Chat auto-detection inside ArchiveImporter.importDownloads,
  wired qs_takeout.py gchat {ingest,status,reconstruct,inspect-thread,mutations}
  with <= 80-column TextTable summaries and Output receipts, registered all new
  exports in TestQsStyleAudit, added zero-variable make -C qs gchat-ingest,
  gchat-status, and gchat-reconstruct targets, and updated qs/docs/
  {STREAMS,DESIGN,AGENTS,CHANGELOG}.md.

## 2026-12-18 (Sprint QS-BASH-HIST)

- **Named-Terminal Bash History Parser & Pre-Hash Secret Redactor:** Added the
  7-class wmc.qs.streams.bash subpackage (SecretRedactor, CommandClassifier,
  HistoryParser, Tier1Store, TimelineStore, BashStream, and BashCli) with PEP
  549 leaf PackageExports loaders and 1:1 single-SUT unit tests. SecretRedactor
  deterministically and idempotently scrubs inline API keys, Authorization
  Bearer/Basic tokens, CLI password and token flags, URL credentials, and
  secret env assignments before hashing or persistence; CommandClassifier
  strips wrappers and extracts primary_verb, subcommand, quote-aware pipeline
  verbs, category, and significance; and HistoryParser streams GNU #<epoch>,
  ISO-8601, PROMPT_COMMAND TSV/pipe/bracket metadata, and JSONL logs in O(1)
  RAM with multiline and heredoc framing plus filename host/terminal inference.
- **Tier-1 UTC-Month SeekablePackShard Watermarks & Tier-2 QsEvent Timelines:**
  Implemented Tier1Store persisting deduplicated redacted commands into
  UTC-Month tier1.SeekablePackShards under qs/data/stream_cas/bash/ with atomic
  watermarks.json cursor/prefix tracking (strictly zero duplicate writes across
  repeat, appended, and rotated imports), and TimelineStore emitting duration-0
  bash_command QsEvents plus gap-stitched per-(host, terminal) interval
  bash_session summaries into both .pbl.gz and .jsonl daily ledgers via
  Stream.dayLedger alongside atomic index.json and regex/metadata search.
- **CLI Subcommands, Zero-Variable Make Targets, & Docs:** Wired
  qs_takeout.py bash {ingest,stats,search} with <= 80-column TextTable
  summaries and Output receipts, added zero-variable make -C qs bash-ingest,
  bash-stats, and bash-search-% targets, and updated qs/docs/
  {AGENTS,STREAMS,DESIGN,CHANGELOG}.md.
