# qs Architecture Decision Records (ADRs)

## ADR 1: Shared SHA-256 Full-Blob CAS With Single-Gateway Relative Symlinks

**Context:**

Google Takeout snapshots duplicate gigabytes of attachments across chats and
recurring monthly exports (1,007 files = 1,190 MB in a single Gemini Apps
export, with 224 MB duplicated inside Snapshot 1 alone). Meanwhile, text
attachments like compaction_prompts.json evolve across turns.

**Alternatives Considered:**

1. **Keep Raw .tgz Archives Only:** Preserves provenance but duplicates 1+ GB
   per Takeout export and prevents fast random file access.
2. **Delta-Compressed Chains for Tier-1 Symlinks:** Saves minor text space, but
   POSIX symlinks in Tier 1 cannot resolve into a patch chain without a custom
   FUSE filesystem, and >85% of Takeout bytes are non-diffable media and PDFs.
3. **MD5 Content Addressing With Absolute Symlinks:** Matches legacy metamedia
   hashes, but MD5 runs 3x-5x slower than hardware SHA-256 on Apple M4 silicon,
   is vulnerable to published HashClash PoC PDFs, and breaks 100,000+ symlinks
   whenever EXTERNAL_DRIVE_PATH changes mount points.

**Decision:**

Implement CasArchiveStore in wmc.common.archive storing full read-only (0444)
blobs keyed by SHA-256 ({sha_prefix}/{sha}{ext}) with append-only
.{sha}{ext}.jsonl provenance sidecars (recording md5 and logical filenames),
accessed via a single gateway symlink at qs/data/archive so all snapshot
symlinks remain relative.

**Justification:**

Full blobs keep Tier-1 POSIX symlinks 100% native to every OS tool, SHA-256 is
faster and collision-safe while recording md5 plus logical_name metadata for
downstream version-history diffing, and single-gateway relative symlinks make
archive relocation O(1).

## ADR 2: Semantic Markdown + Cell-Level Compaction Over Byte-Equal HTML

**Context:**

Google exports MyActivity.html (107.78 MB) with irregular formatting (40 blank
newlines before tables, stripped code-fence languages, mixed CRLF/LF endings,
and mixed Unicode spacing). Storing raw HTML in Tier 2 bloats LLM analysis,
whereas discarding Tier-1 data sacrifices green-field rebuildability.

**Alternatives Considered:**

1. **Bijective HTML-to-Markdown With Opcode Residual Patches:** Enables SHA-256
   byte-equal HTML reconstruction, at the cost of maintaining a fragile
   reverse-HTML serializer coupled to Google MDL quirks.
2. **Keep Uncompressed MyActivity.html in Every Monthly Snapshot:** Duplicates
   100+ MB every month (1.2+ GB/yr for Gemini alone; 24+ GB/yr for Gmail).
3. **Semantic Markdown in Tier 2 + Gzipped Cell-CAS Manifest in Tier 1:**
   Convert responses one-way into clean Markdown for Tier 2, and optionally
   compact Tier-1 MyActivity.html into unique cell_sha256 records in a shared
   .jsonl.gz store plus a per-snapshot MyActivity.manifest.json.gz.

**Decision:**

Adopt Alternative 3 (one-way HtmlMarkdownConverter for Tier 2, paired with
optional Tier-1 cell-level .jsonl.gz plus manifest compaction).

**Justification:**

Semantic fidelity is 100% preserved for Tier-2 analysis, Tier 1 retains raw
unparsed cells independently of Tier 2 so HtmlMarkdownConverter upgrades can
always be re-run from scratch, and recurring snapshots store only new cells.

## ADR 3: Dual Chat-Sharded & Per-Day Intermediary Layout With Union Merging

**Context:**

A single Gemini conversation can span multiple days, out-of-order historical
snapshots may prepend earlier turns to an existing chat, and Google may purge
older activity records between snapshots.

**Decision:**

Persist Tier-2 gemini_apps data in two synchronized structures under
qs/data/intermediary/gemini_apps/{account}/:

1. **chats/{shard}/{chat_id}.json:** Complete chronological Chat objects whose
   file path depends strictly on chat_id (never shifting on backfill), merged
   monotonically by turn_id.
2. **days/{YYYY}/{YYYY-MM-DD}.jsonl:** Chronological per-day Turn and Canvas
   records satisfying the universal wmc.qs.Stream daily timeline contract.

**Justification:**

Path-invariant per-chat JSON files support conversational digital-twin context
and O(1) lookup, per-day JSONL ledgers unify Gemini activity with non-chat QS
streams (Fitbit, Location, Search), and monotonic union merging guarantees zero
data loss when upstream Takeout windows roll forward.

## ADR 4: Algorithmic Response Compression for Meta-Analysis Bundles

**Context:**

Analyzing a month of intense engineering work (3,836 Gemini turns) inside an LLM
fails if multi-file Mode B code captures and 50 KB tables consume the entire
context window, yet stripping responses completely (prompts_only) hides what the
model actually built or proposed.

**Decision:**

Implement ChatDigestBundler supporting prompts_only, compressed (verbatim human
prompts plus headings, summary and decision bullets, telemetry badges, and
1-line Code/Capture and Table structural receipts), prose, and full modes.

**Justification:**

Algorithmic structural compression shrinks ~35 MB of raw chat Markdown by
~40x-60x with zero LLM cost, fitting a full month of human-AI co-design into a
single 1M-token Gemini turn for timeline synthesis and unpursued-idea mining.

## ADR 5: Cumulative Prefix Replay, KV Eviction, and Stopwatch Calibration

**Context:**

Pricing archived Gemini chats purely on single-turn prompt and response deltas
severely underestimates real AI Studio or OpenClaw API spend: Turn k re-sends
the cumulative prefix of Turns 1..k-1 (prompts, attachments, and visible
assistant responses), frequently crossing the 200,000-token 2.0x long-context
pricing cliff. Simultaneously, Gemini Web exposes only terse outline bullets in
thinking_markdown while billing internal reasoning tokens on API endpoints.

**Alternatives Considered:**

1. **Single-Turn Delta Token Pricing Only:** Simple O(1) per-turn arithmetic,
   rejected because it ignores quadratic multi-turn context growth and misses
   2.0x >200k tier transitions.
2. **Unconditional Multi-Hour KV-Cache Retention:** Assumes every turn hits
   cached prefix pricing while paying 4.50 USD per 1M token-hour storage across
   overnight pauses, rejected because idle storage charges exceed full uncached
   re-send cost once inter-turn gaps exceed 20 minutes (at <= 200k, where 1.50
   USD/1M read savings / 4.50 USD/1M-hr = 1/3 hr) or 40 minutes (at > 200k,
   where 3.00 USD/1M read savings / 4.50 USD/1M-hr = 2/3 hr).
3. **Full-Chat Prefix Replay + Break-Even Optimal KV Eviction + Stopwatch
   Calibration:** Replay Turn 1..N history before window slicing, evict KV
   caches past break-even idle gaps, and calibrate hidden reasoning from
   4-phase stopwatch durations alongside visible token baselines.

**Decision:**

Extract ApiThinkingCalibrator to replay chronological conversation prefixes
(clamped at 1,048,576 tokens), split <= 200k (1.0x) and > 200k (2.0x) tiers,
model both Stateless Uncached and Optimal KV-Cached (0.25x prefix read plus
bounded 4.50 USD/1M-hr storage) costs, fit median stream_ms decode tok/sec to
calibrate thought_duration_sec and ttft_ms hidden reasoning tokens, and report
both Verified Visible-Token and Calibrated Thinking-Adjusted ROI against 20 USD
AI Pro and 99 / 199 USD AI Ultra subscriptions.

**Justification:**

Separating Verified Visible-Token and Calibrated Thinking-Adjusted columns
across Stateless and Optimal KV-Cached modes bounds true API replacement cost
from below and above without conflating observed text with latency-inferred
reasoning, while keeping QuotaWindowReporter within deep-module OO line limits.

## ADR 6: Deterministic 48-Char Scope-Outcome Titles With Title History

**Context:**

Inferred Turn-1 titles and ad-hoc manual prefixes across archived chats produced
verbose Code/{proj}: labels, > 80-character truncated prompt lines, or
mislabeled HCIP: Sprint P2.9 titles on gemx/todo sprints, degrading scannability
in <= 80-column CLI tables and WORKSPACE_CHATS.md indexes.

**Alternatives Considered:**

1. **LLM Batch Re-Titling Over All Archived Chats:** Generates fluent titles,
   rejected because it is non-deterministic, consumes live quota, and can still
   hallucinate project ownership when Turn 1 attaches shared governance files.
2. **Destructive Title Overwrite Without Lineage:** Mutates Chat.title in place
   without recording prior values, rejected because original Takeout and GemX
   title provenance would be permanently lost across merges.
3. **Deterministic Multi-Signal Scope-Outcome Auditor + Chat.title_history:**
   Infer authoritative scopes from read-only todo/data/sprints ledgers, turn
   emitted and referenced workspace paths, and Layer-A summaries, synthesize
   word-bounded <= 48-char '{scope}: {outcome}' titles, and append provenance
   records to Chat.title_history on --apply.

**Decision:**

Adopt Alternative 3 via ChatTitleAuditor wired into qs_takeout.py audit-titles
and make -C qs audit-titles (read-only preview by default; atomic mirror,
intermediary, days, index, and header-cache updates under --apply).

**Justification:**

Deterministic ledger and file-path weighting resolves cross-project sprint
ownership in milliseconds with zero token spend, guarantees idempotence on
repeat runs, and preserves 100% of prior title lineage in Chat.title_history.

## ADR 7: Dual-Format MyActivity.json Streaming, 1.5s Dedup, and Redaction Guard

**Context:**

Exporting Google Takeout My Activity in JSON format produces a 250 MB+ UTF-8
array (MyActivity.json) with unescaped prompt newlines, structured subtitle
attachment mappings, leaked ###thought paragraphs inside safeHtmlItem, and
millisecond UTC timestamps (such as 2026-12-06T21:58:18.994Z). However, calling
json.load on 259 MB spikes memory, historical snapshots on the same account use
1-second localized MyActivity.html timestamps that differ from JSON cell hashes,
and Google redacts attachment-grounded sentences in Takeout safeHtmlItem output
down to standalone-dot list items or paragraphs.

**Alternatives Considered:**

1. **Full-File json.load + Synthetic HTML Serialization:** Load MyActivity.json
   into RAM and re-escape fields into fake HTML strings so legacy regex splitters
   can run unchanged. Rejected because json.load allocates hundreds of megabytes
   of Python dicts at once, and synthetic HTML round-tripping risks entity and
   line-break corruption.
2. **Separate Tier-2 Stores per Export Format:** Keep HTML and JSON snapshots
   isolated. Rejected because overlapping snapshots would duplicate 1,200+
   historical turns across chats and daily ledgers.
3. **Unconditional Longest-String Takeout Overwrite:** Allow newer Takeout JSON
   turns to overwrite older responses whenever total character count is larger.
   rejected because Takeout trailing boilerplate can out-measure a concise GemX
   DOM response while replacing attachment-cited bullets with standalone dots.

**Decision:**

Stream MyActivity.json in O(1) RAM via chunked quote- and escape-aware brace
framing + json.JSONDecoder.raw_decode in MyActivityJsonReader; preserve HTML
compute_canonical_digest byte-identically while domain-separating JSON digests
in shared cells.jsonl.gz; deduplicate cross-format HTML and JSON turns within
abs(dt) <= 1.5 seconds + normalized prompt matching in TurnMergePolicy (upgrading
timestamp_epoch to float milliseconds in place); block standalone-dot redacted
Takeout responses from overwriting GemX DOM or unredacted prose; and automate
traversal-safe multi-part unpacking via TakeoutArchiveImporter and the
zero-variable make -C qs takeout-import target.

**Justification:**

Chunked brace framing bounds peak memory regardless of export size, domain-split
cell hashes protect existing compacted manifests from digest drift, 1.5-second
cross-format pairing unifies historical HTML and new JSON exports with zero
duplicate turns, and the citation-redaction guard preserves ground-truth GemX
DOM prose permanently.

## ADR 8: Epoch-Stamped Layer-A Summaries, Rename Archival, and Pilot Waves

**Context:**

Upgrading Master Prompt B (such as expanding MEM, STORY, or PROJECTS_ROOT ISSUE
extractions) requires selectively regenerating older Layer-A summary.md files
without losing prior forensic artifacts or launching full multi-wave SPRINT runs
before verifying end-to-end prompt behavior on a single conversation.

**Alternatives Considered:**

1. **All-or-Nothing --force Overwrites:** Re-runs every chat and overwrites
   existing summary.md files in place. Rejected because already-upgraded
   summaries waste Carbon High quota and prior summary lineage is destroyed.
2. **Directory Deletion Before Re-Analysis:** Purges analysis/{chat_id}/ via
   recursive removal. Rejected because deleting directories risks destroying
   human-authored context.md notes, transcript.md receipts, and prior epochs.
3. **Epoch + Prompt SHA-12 Headers, Path.rename Archival, and 1-Item Pilot:**
   Stamp integer layer_a_epoch and prompt_sha12 headers into summary.md, move
   summaries below threshold N via collision-safe Path.rename into
   analysis/{chat_id}/_legacy_archive/ under --reanalyze-below-epoch N, and
   expose --pilot (make -C qs pilot-chat) selecting 1 newest eligible chat.

**Decision:**

Adopt Alternative 3 via LayerAEpochArchiver integrated into
CorpusBatchManifestBuilder, CorpusSprintPacker, and CorpusWavePreflight.

**Justification:**

Header-level epoch and prompt hashes make partial wave resumption idempotent,
collision-safe Path.rename preserves 100% of superseded summaries and sibling
context.md files with zero recursive-delete hazards, and 1-item pilot waves
validate full Layer-A and Layer-B pipelines in two turns before corpus scale-out.

## ADR 9: Multi-LLM Provider Schema and Injectable Import Progress Telemetry

**Context:**

Preparing wmc.qs for multi-LLM adapters (Claude, ChatGPT, Grok alongside Gemini)
and 5-minute 259 MB+ Takeout imports created two pressures: adding provider
fields and CLI tables directly onto Turn.py, ChatCatalogHeaderCache.py (749L),
and QuotaWindowReporter.py (727L) would breach the 750-line Single-Mandate Class
ceiling, while unconditional stderr prints inside MyActivity readers would
pollute unit tests and --json CLI pipelines.

**Alternatives Considered:**

1. **Separate Per-Provider Chat Classes and Stores:** Duplicates Turn, Chat, and
   quota math per vendor. Rejected because cross-provider search, timeline
   compilation, and cumulative API ROI comparisons require a unified schema.
2. **Inline Unconditional stderr Prints Every N Lines:** Simple print calls in
   readers. Rejected because raw line counts do not align with JSON objects,
   fast tests spam stderr, and --json stdout/stderr contracts become noisy.
3. **Collaborator Extractions + ProviderSpec + Scoped TakeoutProgressReporter:**
   Centralize 1-token provider validation in ProviderSpec (defaulting legacy
   JSON to gemini), split ChatRawHeaderExtractor and QuotaReportFormatter to
   keep all classes well below 720 lines, and drive progress via an injectable,
   ContextVar-scoped TakeoutProgressReporter (silent by default in tests, every
   500 entries or >= 2.0s on interactive CLI runs).

**Decision:**

Adopt Alternative 3 across ProviderSpec, Turn, Chat, ChatRawHeaderExtractor,
ChatCatalogHeaderCache, GeminiChatCatalog, QuotaWindowReporter,
QuotaReportFormatter, and TakeoutProgressReporter.

**Justification:**

Defaulting omitted provider fields to gemini preserves 100% backward
compatibility with existing Tier-2 and mirror stores, collaborator splits
restore healthy OO headroom across every formerly near-ceiling module, and
injectable wall-clock + entry-cadence telemetry gives operators live visibility
during multi-hundred-MB Takeout imports without coupling parsers to terminal IO.

## ADR 10: Zero-Blob 3-Source Provenance, 4-Way Inspector, and Loopback Root

**Context:**

GemX live turn archiving (POST /archive-turn) and GemX DOM harvest (POST
/archive-chat) both write into mirrors/{chat_id}/turns/{NNN}/ while Google
Takeout merges into sharded intermediary chats. Overwriting capture_source and
upgrading clipped prompts or redacted responses in place preserved the best
merged turn, but prevented operators from comparing what each upstream source
actually captured on Turn k or browsing 4-way provenance interactively on local
port 7704 without pasting ephemeral JWTs on every browser launch.

**Alternatives Considered:**

1. **Duplicate Full Raw Markdown Trees per Capture Source:** Write separate
   prompt.md, thinking.md, and response.md copies under takeout/, live/, and
   harvest/ subfolders for every turn. Rejected because multi-hundred-KB
   attached packs and long responses would triple mirror disk footprint across
   thousands of turns when digests, byte/token counts, stopwatch marks, and
   320-character prompt alignment heads suffice for provenance forensics.
2. **Unconditional Global Auth Disable Flag on QsWebServer:** Add a --no-auth
   flag disabling RolePolicyEngine checks regardless of bind interface.
   Rejected because accidental invocation on 0.0.0.0, Tailscale/LAN interfaces,
   reverse proxies, or Cloud Run containers would expose private Tier-2 chat
   archives and durable memories without OIDC/JWT verification.
3. **Zero-Blob TurnProvenanceStore + 4-Way Inspector + Fail-Closed Loopback
   --local-root:** Persist compact 3-source metadata ledgers in
   mirrors/{chat_id}/provenance/turns.json, align them with the merged
   canonical Chat (plus legacy disk fallback) in ChatFourWayInspector for <= 80
   column CLI and Port 7704 HTML drilldowns, extract QsChatOverviewBuilder and
   QsPortalActionRunner so web classes stay under 700 lines, and enforce
   startup + per-request loopback/env/proxy/Host checks on --local-root.

**Decision:**

Adopt Alternative 3 across TurnProvenanceStore, GeminiChatMirrorStore,
GeminiIntermediaryStore, ChatFourWayInspector, QsChatOverviewBuilder,
QsPortalActionRunner, QsWebDataService, QsWebServer, qs/web/chat_inspector.js,
and the zero-variable inspect-latest and web-local targets in qs/Makefile.

**Justification:**

Digest-and-telemetry provenance snapshots capture 100% of cross-source timing,
token, attachment, clipping, and Takeout redaction evidence with negligible
disk overhead, legacy fallback makes pre-ledger chats immediately inspectable,
collaborator splits keep QsWebServer and QsWebDataService modular, and
fail-closed loopback validation delivers zero-friction local port 7704 browsing
while keeping non-loopback and Cloud Run RBAC 100% enforced.

## ADR 11: PEP 549 Package Exports and Phased Orwellian Option 1B Migration

**Context:**

Migrating wmc.qs (38 library classes across root, memory, web, takeout, and
takeout/gemini) to Orwellian Option 1B identifiers (<= 20-char PascalCase
classes, <= 18-char camelCase methods with TitleCase acronyms, <= 650-line
classes) and module-only subpackage imports introduces three operational risks:
Python binds imported submodules onto parent package namespaces and can shadow
PEP 562 class exports when legacy callers execute direct submodule imports;
monoliths like MemoryStore (750 lines) and QsWebServer (718 lines) sit near the
750-line ceiling; and migrating all 38 classes plus cross-project callers in a
single sprint would create massive batch payloads and lock contention with
concurrent sprints in common, todo, gemx, and rfq.

**Alternatives Considered:**

1. **Flag-Day Rename Across All 38 qs Classes and Sibling Callers:** Rename
   every class and method across wmc.qs and update todo and audiox callers in
   one multi-project sprint. Rejected because touching todo or common violates
   project-level lock isolation during parallel workspace sprints and risks
   oversized multi-turn churn.
2. **PEP 562 __getattr__ Only Without PEP 549 Module Guard:** Rely solely on
   module-level __getattr__ in __init__.py. Rejected because once any caller
   executes a direct submodule import (such as importing
   wmc.qs.memory.MemoryStore), Python sets the MemoryStore attribute in
   wmc.qs.memory.__dict__ to the module object, bypassing __getattr__ on all
   subsequent memory.MemoryStore lookups and raising TypeError when called.
3. **PEP 549 Module Guard + Two-Sprint Boundary (STYLE-QS-1 / STYLE-QS-2) +
   Collaborator Splits and Alias Shims:** Install a PEP 549 types.ModuleType
   __setattr__ guard across all five wmc.qs packages, split MemoryRenderer from
   MemoryStore and WebCli from WebServer so all touched classes stay well below
   650 lines, migrate root, memory, web, and takeout core in STYLE-QS-1 with
   legacy class shims and snake_case wrappers, enforce AST import hygiene via
   TestQsStyleAudit, and scope the 20-class takeout/gemini subpackage and
   qs_takeout.py to STYLE-QS-2.

**Decision:**

Adopt Alternative 3 strictly inside qs/ during Sprint STYLE-QS-1, touching zero
files outside qs/. All new and modified Python modules under qs/lib/,
qs/bin/qs_web.py, 1:1 Test*.py mirrors under qs/tests/, and qs/docs/ updates
are classified as Tracked in Git, while runtime stores under qs/data/ and
bytecode caches remain Gitignored under existing .gitignore rules.

**Justification:**

PEP 549 __setattr__ unwrapping guarantees deterministic class resolution
regardless of import order across mixed legacy and module-only callers,
extracting MemoryRenderer and WebCli restores over 200 lines of OO headroom on
formerly ceiling-bound classes, AST auditing prevents direct-class-import
regressions automatically, and phasing takeout/gemini into STYLE-QS-2 preserves
100% cross-workspace test stability with zero lock contention.

## ADR 12: Per-Chat Cost Rollups, Raw Turn CLI, and Part-A Gemini Option 1B

**Context:**

Operators inspecting AI Studio replacement spend and harvesting verbatim turn
responses hit three gaps after STYLE-QS-1: QuotaWindowReporter aggregated 5-hour
windows and daily totals without exposing per-chat rankings or single-chat
Turn 1..N >200k cliff transitions across CLI and Port 7704 web views; copying a
raw CommonMark turn response required manually hunting account-sharded mirror
paths or jq-filtering Tier-2 JSON; and migrating all 24+ classes in
wmc.qs.takeout.gemini in one sprint risked oversized batches and Chat.py (705
lines) breaching the 650-line Option 1B class ceiling.

**Alternatives Considered:**

1. **Flat Per-Chat Token Multiplication Without Prefix Replay:** Estimate chat
   cost from summary_stats total_tokens times a single blended rate. Rejected
   because it misses quadratic Turn 1..N prefix growth, 2.0x >200k tier cliffs,
   inter-turn KV cache eviction, and stopwatch hidden-thinking calibration.
2. **Transcript-Only Turn Extraction:** Slice turn responses out of 6-tick
   de-bloated transcript.md files. Rejected because transcript.md stubs Mode B
   FILE and PATCH payloads into 1-line disk receipts, whereas operators running
   qs_takeout.py turn need 100% verbatim raw CommonMark from mirror response.md
   files or hydrated Chat JSON.
3. **Full Prefix-Replayed Per-Chat & Turn Tables + Mirror-First TurnExtractor +
   Two-Part takeout/gemini Option 1B Split (Part A / STYLE-QS-2B):** Extend
   CostCalibrator, QuotaReporter, QuotaReportFormatter, ChatInspector,
   DataService, WebServer (/api/quota/chats), and qs/web/chat_inspector.js with
   ranked --by-chat and single-chat --chat Turn 1..N cost tables; build
   mirror-first TurnExtractor with N+1 --fence wrapping; extract ChatMerger from
   Chat; migrate the 11 core model, cost, provenance, and inspector classes in
   Part A with 7-line subclass shims and descriptor-preserving snake_case
   aliases; and queue the remaining catalog, store, parser, and corpus-packer
   classes for STYLE-QS-2B.

**Decision:**

Adopt Alternative 3 strictly inside qs/ during Sprint QS-COST-STYLE2A, touching
zero files outside qs/. Classify all new and modified library modules, 7-line
shims, qs/bin/qs_takeout.py, qs/Makefile, qs/web/chat_inspector.js, 1:1
Test*.py suites, and qs/docs/ updates as Tracked in Git while keeping runtime
stores and optional -o output files under qs/data/ Gitignored.

**Justification:**

Reusing CostCalibrator prefix replay guarantees identical KV-Cached and
Stateless USD math across CLI quota tables, 4-way chat inspection, and Port
7704 dashboards; mirror-first TurnExtractor with N+1 backtick fencing delivers
lossless one-command turn inspection; extracting ChatMerger drops Chat well
below 650 lines; and descriptor-preserving aliases plus 7-line shims keep all
untouched STYLE-QS-2B and sibling-project callers green with zero lock
contention.

## ADR 13: Six 5-to-10-File Gemini Subpackages and OrwStyleVerifier Opt-In

**Context:**

After STYLE-QS-1 and QS-COST-STYLE2A migrated root, memory, web, takeout, and
11 Part-A Gemini classes, wmc.qs.takeout.gemini had grown to 40 class and shim
files in a single flat directory, exceeding the workspace 5-to-10-file
subpackage rule while leaving 24 Part-B parsers, stores, catalog indexers,
digest bundlers, corpus wave packers, and qs/bin/qs_takeout.py outside
OrwStyleVerifier enforcement. At the same time, sibling projects (such as todo,
gemx, and audiox) and existing unit tests import legacy symbols from
wmc.qs.takeout.gemini.

**Alternatives Considered:**

1. **In-Place Option 1B Rename Inside a Flat 40-File gemini Directory:** Rename
   the remaining 24 classes in place without creating subpackages. Rejected
   because a 40-file flat package violates the 5-to-10-file subpackage law,
   obscures domain boundaries across models, stores, catalog search, digests,
   corpus wave builders, and quota calculators, and complicates targeted
   context loading.
2. **Hard Cutover Deleting Root wmc.qs.takeout.gemini Legacy Modules:** Move
   classes into subpackages and delete the flat root modules immediately.
   Rejected because external callers in sibling projects and historical CLI
   integrations reference wmc.qs.takeout.gemini symbols and would break without
   cross-project lock coordination.
3. **Six Cohesive 5-to-7-Class Subpackages + Lightweight Root Shims +
   qs/project.json OrwStyleVerifier Opt-In:** Partition all 35 canonical Gemini
   classes across six domain subpackages under wmc.qs.takeout.gemini -- model
   (6 classes), store (7), catalog (7), digest (5), corpus (5), and quota (5)
   -- wired via workspace.PackageExports leaf __init__.py loaders, same-package
   relative sibling imports, and module-only cross-package imports; retain
   lightweight backward-compatible subclass/re-export shims at the root
   wmc.qs.takeout.gemini namespace; cut over qs/bin/qs_takeout.py and all
   legacy test suites to module-only imports; and opt qs into automated
   workspace verification via qs/project.json (style.module_imports and
   style.option_1b) plus project-wide AST checks in TestQsStyleAudit.

**Decision:**

Adopt Alternative 3 in Sprint CLEAN-QS strictly inside qs/. Classify
qs/project.json, all six subpackage __init__.py and class files under
qs/lib/python/wmc/qs/takeout/gemini/{model,store,catalog,digest,corpus,quota}/,
the root compatibility shims, qs/bin/qs_takeout.py, all 1:1 Test*.py mirrors
under qs/tests/, and qs/docs/{AGENTS,DESIGN,DECISIONS}.md as Tracked in Git,
while keeping all runtime data, caches, analysis sidecars, and bundles under
qs/data/ plus Python bytecode caches Gitignored under existing qs/.gitignore
and qs/data/.gitignore rules.

**Justification:**

Every subpackage lands squarely inside the 5-to-10-file sweet spot with zero
circular imports, relative sibling imports keep intra-domain code concise while
module-only imports make cross-domain dependencies explicit, lightweight root
shims preserve 100% backward compatibility and isinstance/issubclass parity for
external callers, and enabling style.module_imports and style.option_1b in
qs/project.json locks in permanent automated enforcement via OrwStyleVerifier,
OoGranularityVerifier, GitignoreHygieneVerifier, and TestQsStyleAudit.

## ADR 14: Seekable Pack-Shards, Logical Mutation Diffs, and Auto Monolith Cleanup

**Context:**

Recurring monthly Google Takeout exports re-emit cumulative 100-260+ MB
MyActivity.html and MyActivity.json monoliths containing 90%+ duplicate
historical records alongside rare retroactive Google edits and
attachment-citation redactions. The earlier v1 cells.jsonl.gz store appended
records into a single ever-growing gzip stream requiring O(N) full-file scans
to replay any snapshot, lacked logical-vs-content identity separation to
distinguish cross-format HTML-to-JSON upgrades from genuine upstream edits, and
left raw MyActivity monoliths on disk by default.

**Alternatives Considered:**

1. **Keep Single Monolithic cells.jsonl.gz Store:** Simple append-only archive,
   rejected because reading a single historical cell or replaying one snapshot
   requires linear decompression of the entire multi-year archive, and file size
   grows without time-based partitioning or rollover bounds.
2. **Retain Uncompressed Raw MyActivity Monoliths Per Snapshot:** Preserves
   byte-identical raw files on disk, rejected because 260+ MB per export
   duplicates gigabytes per year across Gemini and future Takeout streams when
   compacted pack shards plus v2 manifests already preserve 100% semantic
   records and O(1) approximate reconstruction.
3. **Bijective Byte-Exact HTML Patch Chains:** Store reverse-HTML opcodes to
   reproduce raw MyActivity.html SHA-256 byte-for-byte, rejected because Google
   MDL whitespace and escaping quirks shift across exports and approximate
   O(1)-RAM JSON/HTML reconstruction satisfies all audit and rebuild needs
   without fragile reverse-serializer maintenance.
4. **Seekable Multi-Member Gzip Pack-Shards + Logical Mutation Ledger +
   Parity-Gated Raw Deletion:** Partition records into UTC-Month (and promoted
   UTC-Day) multi-member RFC 1952 gzip pack shards indexed by exact byte offset
   and length in index.jsonl, separate logical identity (1.5s UTC bucket +
   chat_id + normalized prompt prefix hash) from content_sha256 to log genuine
   edits/redactions in upstream_mutations.jsonl, stream approximate
   MyActivity.{json,html} on demand via TakeoutReconstructor, and automatically
   unlink raw monoliths only after 100% count and re-hashed SHA-256 parity
   passes.

**Decision:**

Adopt Alternative 4 in Sprint QS-T1-ATOMIC via the new 6-class
wmc.qs.takeout.tier1 subpackage (SeekablePackShard, AtomicUnitStore,
SnapshotManifestStore, MutationDetector, TakeoutReconstructor, and
Tier1Migrator), wired into HtmlReader, ArchiveImporter, ActivityParser,
GeminiStream, qs/bin/qs_takeout.py, and qs/Makefile. Track all source, test,
CLI, Makefile, and doc files in Git while keeping packs/, units/, index.jsonl,
logical_index.json, upstream_mutations.jsonl, and snapshot manifests Gitignored
under /data/stream_cas/ and /data/account/ in qs/.gitignore.

**Justification:**

Per-record RFC 1952 gzip frames deliver O(1) disk-seek random reads and O(1)
RAM streaming while remaining 100% compatible with standard gzip tools; logical
identity separation eliminates false mutation alarms on HTML-to-JSON upgrades
while capturing non-destructive diffs of retroactive Google redactions;
incremental manifest deltas avoid re-parsing unchanged historical turns in
GeminiStream; and parity-gated raw monolith deletion reclaims hundreds of
megabytes per Takeout cycle safely.

## ADR 15: Dynamic Proto3 Tier-2 Varint Frame Store and Dual-Read Timelines

**Context:**

Expanding qs from Gemini Apps to 60 Google Takeout services and 5 local host
timeseries streams (bash history, Emacs logs, daily journals, VLC viewing, and
multi-profile Chrome history) multiplies daily Tier-2 event volume across
days/{YYYY}/{YYYY-MM-DD} ledgers. Uncompressed JSONL repeats field names on
every row, lacks typed int64 epoch and numeric metric contracts, and offers no
crash-safe binary framing, while requiring a system protoc compiler or external
zstandard wheel breaks zero-dependency Seatbelt execution.

During initial live validation on 2026-12-18.jsonl (379 gemini_turn rows,
12.49 MB JSONL), the first full-record snapshot mapping produced 16.66 MB raw
.pbl (+33% larger than JSONL) and 3.62 MB .pbl.gz (3.45x via gzip). Root-cause
analysis identified two separate effects: (1) EventSchema.fromDayRecord copied
prompt.markdown (~4.1 MB) into QsEvent.text_body while also duplicating the
entire unmodified row inside payload_json; and (2) ~60-65% of a legacy
gemini_turn row consists of stream-specific nested fields (primarily
response.markdown, telemetry, and thinking_markdown) stored in payload_json.

**Alternatives Considered:**

1. **JSONL-Only Tier-2 Daily Ledgers:** Human-readable with standard Unix
   tools, rejected as the sole high-volume format because repeated JSON keys
   inflate disk footprint and parsing latency across tens of thousands of daily
   host and sensor events without enforcing canonical field types.
2. **Static protoc-Generated *_pb2.py Modules:** Standard Protobuf workflow,
   rejected because protoc is absent from the active Seatbelt environment and
   checked-in generated *_pb2.py code introduces drift, lint noise, and build
   friction whenever fields evolve.
3. **Mandatory zstandard (.pbl.zst) Compression:** High compression speed,
   rejected as a hard requirement because the zstandard Python wheel is absent
   in the active Python 3.14 environment, whereas stdlib gzip multi-member RFC
   1952 streams work everywhere with zero external wheels.
4. **Full Typed Per-Stream Protobuf Submessages Upfront:** Replace payload_json
   immediately with typed oneof submessages for all 60 Takeout services and 5
   host streams. Deferred because upfront per-stream schemas create high
   maintenance overhead and risk silently dropping novel upstream Google Takeout
   fields unless paired with a residual catch-all.
5. **Dynamic Proto3 Descriptors + Pure-Python Wire Parity + Residual-Only
   Catch-All + .pbl/.pbl.gz Framing + Dual-Read Adapter:** Build the 17-field
   QsEvent proto3 FileDescriptorProto programmatically via
   google.protobuf.descriptor_pb2 and DescriptorPool paired with a 100%
   byte-identical pure-Python proto3 wire codec fallback; strip already-lifted
   body fields (prompt.markdown, content_markdown, text_body) from payload_json
   using a lossless __qs_body reconstruction marker so payload_json acts strictly
   as a residual catch-all; expose pb residuals to quantify heavy unmodeled keys
   for periodic sweep-sprint schema promotion; frame records with unsigned
   LEB128 varints inside raw .pbl or multi-member .pbl.gz files with atomic tail
   recovery; and dual-read both binary and JSONL ledgers via DayLedgerAdapter.

**Decision:**

Adopt Alternative 5 in Sprint QS-PROTO-T2 via the 5-class wmc.qs.proto
subpackage (EventSchema, FrameCodec, EventFrameStore, DayLedgerAdapter, and
ProtoCli), wired into IntermediaryStore, Stream.dayLedger, qs/bin/qs_takeout.py,
qs/Makefile (pb-verify), and concise qs/docs/STREAMS.md (retiring
STREAMS_AND_TAKEOUT.md). Track all library modules, 1:1 Test*.py mirrors, CLI,
Makefile, and documentation updates in Git; all runtime .pbl and .pbl.gz files
under qs/data/intermediary/ remain Gitignored under /data/ in qs/.gitignore.

**Justification:**

Dynamic descriptor compilation delivers genuine google.protobuf wire and
textproto compatibility with zero protoc toolchain dependency; stripping lifted
body text eliminates the ~33% raw .pbl duplication bloat immediately while
keeping IntermediaryStore round-trips 100% lossless; preserving a residual-only
payload_json catch-all audited by qs_takeout.py pb residuals prevents silent
upstream field loss while giving sweep sprints objective byte-ranked metrics
for promoting high-volume stream fields into first-class typed Protobuf fields
over time; multi-member RFC 1952 .pbl.gz framing enables crash-safe append-only
writes with stdlib gzip alone; and dual-read DayLedgerAdapter preserves 100%
backward compatibility with existing JSONL ledgers.

## ADR 16: Path-DRY Cutover, Host-vs-Account Scopes, OO Bases, & MetaQS v2

**Context:**

Before Sprint QS-CORE-V2, two structural liabilities slowed new stream
onboarding in qs: (1) Tier-2 paths (qs/data/intermediary/) and the Gemini
stream slug (gemini_apps) were duplicated as hardcoded string literals across
dozens of production and test modules; (2) host-scoped streams (bash and emacs)
inherited an account-scoped default that silently fell back to Gmail account
directories (such as operator@example.com) while repeating watermark, ledger, and
CLI boilerplate across sibling packages; and (3) legacy v1 0x0c MetaQS logs
lacked command duration, per-command cwd, Emacs focus blur, edit tick counts,
and monthly rotation.

**Quantitative Path-DRY Meta-Analysis (intermediary->stream,
gemini_apps->gemini):**

- **Hardcoded Remediation Blast Radius:** Removing scattered literal strings
  and wiring callers to centralized Paths constants required 35+ file edits
  across 7 batches (b1-paths-stream-core: 6 files; b2-dry-gemini-store: 6
  files; b3-dry-catalog-tier1: 6 files; b4-dry-tier1-proto-cli: 6 files;
  b5a-test-dry-prep: 6 files; b5c-test-gemini-clean: 4 files; plus 2 tier1
  tests and qs/Makefile in b11).
- **Centralized Atomic Cutover Cost:** Once callers consumed Paths.TIER2_DIR,
  Paths.STREAM_GEMINI, and Paths.streamDir(), flipping the entire workspace
  from qs/data/intermediary/gemini_apps/ to qs/data/stream/gemini/ required
  changing exactly 2 constant lines in 1 file (Paths.py), paired with
  PathMigrator for safe, idempotent on-disk migration and
  TestQsStyleAudit.test_flow_path_dry to prevent literal regressions.
- **Takeaway:** Centralizing storage paths and stream slugs cuts rename
  blast-radius by >18x and is now mandated in sprint_plan.md and
  sprint_project_arch_sweep.md checklists.

**Alternatives Considered:**

1. **Keep Account-Scoped Fallback for Host Streams:** Store per-host bash and
   emacs timelines under qs/data/stream/{stream}/{gmail_account}/. Rejected
   because local host telemetry belongs to a physical machine (peridot, spark1,
   amethyst2), not an email address, and mixing hosts under a fake account
   caused spurious Gmail directory dependencies.
2. **Duplicate Store and CLI Logic Per Stream:** Copy watermark, ledger, and
   TextTable CLI code into each new stream package. Rejected because 18 target
   streams would multiply maintenance cost and drift across identical lifecycle
   plumbing.
3. **Monolithic fit Stream Combining Fitbit and Pixel Watch:** Merge historical
   Fitbit exports and modern Pixel Watch / Google Health telemetry into one
   fit stream. Rejected because Fitbit Takeout uses legacy multi-folder CSV and
   JSON schemas whereas Pixel Watch exports Wear OS / Health Connect schemas
   with distinct sensor cadences and sleep staging; keeping fitbit and
   pixel_watch separate preserves clean Tier-1 parsers, independent rebuilds,
   and explicit cross-device overlap provenance.
4. **External Dependency Collectors (jq/Python in Shell Hooks):** Invoke Python
   or jq on every shell prompt or Emacs buffer switch. Rejected because sub-ms
   interactive responsiveness requires zero external runtime dependencies.

**Decision:**

1. **Centralized Paths & Safe Migration:** Standardize Tier-2 under
   qs/data/stream/{stream}/{scope}/ and canonical slug gemini via Paths
   constants (TIER2_DIR='stream', STREAM_GEMINI='gemini', streamDir,
   streamRootDir, rawHostDir) with atomic PathMigrator (make -C qs
   migrate-paths-dry / migrate-paths) and AST enforcement in TestQsStyleAudit.
2. **Host-vs-Account Scope Partitioning:** Add Stream.SCOPE_KIND (account vs.
   host) so account streams partition under qs/data/stream/{stream}/{account}/
   while host streams partition strictly under qs/data/stream/{stream}/{host}/
   with zero Gmail account fallback.
3. **Cross-Sibling OO Base Hierarchy (wmc.qs.streams):** Extract
   BaseTier1Store, BaseTimelineStore, HostStream, and BaseStreamCli alongside
   HostLayout, and refactor wmc.qs.streams.{bash,emacs} onto them.
4. **Standalone Zero-Dependency MetaQS v2 Collectors:** Track
   qs/lib/bash/metaqs.sh (bash builtin EPOCHREALTIME, DEBUG preexec +
   PROMPT_COMMAND dur_ms, cwd, inside_emacs, ssh, monthly YYYY-MM.jsonl
   rotation) and qs/lib/emacs/metaqs.el (focus_out/focus_in blur, idle_start/
   idle_end, edit_ticks, org_heading, tramp metadata, monthly YYYY-MM.jsonl
   rotation) while retaining dual v1+v2 ingestion in HostLayout and parsers.
5. **Separate fitbit and pixel_watch Streams:** Register fitbit and pixel_watch
   as distinct account-scoped streams in the 18-stream qs/docs/STREAMS.md
   roadmap.

**Justification:**

Single-source-of-truth path constants and AST audits eliminate future rename
churn, host-scoped partitioning matches physical data ownership cleanly, OO
base classes cut sibling stream boilerplate in half ahead of scaling to 18
streams, zero-dependency v2 JSONL collectors capture high-precision telemetry
without adding prompt latency, and separating fitbit from pixel_watch prevents
schema entanglement across hardware generations.

## ADR 17: Seven-Command Noun/Verb CLI, Dynamic Stream Discovery, Takeout Catalog, & Privacy Overlay

**Context:**

As qs scaled across Gemini, Gmail, Google Chat, Bash, Emacs, Chrome, and
concurrently developed streams such as VLC, four architectural tensions
emerged: (1) the flat 707-line qs/bin/qs_takeout.py CLI accumulated 34+
top-level commands, obscuring discoverability and creating merge contention;
(2) hardcoded stream router imports coupled independent stream sprints;
(3) acquiring and unpacking Google Takeout exports across 60 services lacked a
programmatic catalog, concise/detailed acquisition guides, and generalized
Downloads extraction; and (4) rendering cross-stream daily HTML timelines
required strict NSFW and confidentiality gating without mutating verbatim
Tier-1/Tier-2 archives or committing personal sensitivity rules into Git.

**Alternatives Considered:**

1. **Extend the 34-Command Flat qs_takeout.py CLI:** Add new top-level verbs
   directly onto qs_takeout.py. Rejected because top-level --help had become
   unreadable, the file sat at 707/750 lines near the OO ceiling, and every new
   stream required editing a shared monolith.
2. **Hardcoded Stream Registry Importing Sibling Streams Directly:** Maintain a
   static dictionary of Stream classes in qs/lib/. Rejected because concurrent
   stream sprints (such as QS-VLC-STREAM) would collide on registry edits and
   any broken WIP plugin import could break unrelated healthy streams.
3. **In-Place Privacy Redaction or Tracked Privacy Rules in Git:** Strip or
   rewrite sensitive Tier-1/Tier-2 records during ingestion or commit personal
   NSFW/domain blocklists inside qs/config/. Rejected because Tier-1 and Tier-2
   must remain immutable, lossless provenance ledgers, and personal domain or
   directory blocklists must never enter Git history.
4. **Expand ArchiveImporter.py for All 60 Takeout Services:** Add service
   catalogs, guides, and multi-service extraction directly into
   ArchiveImporter.py (675/750 lines). Rejected because it would breach the
   750-line class ceiling and conflate low-level traversal-safe archive helpers
   with the 60-service catalog and acquisition guide domain.

**Decision:**

1. **Clean 7-Command Noun/Verb CLI & Hidden Legacy Dispatch (wmc.qs.cli):**
   Introduce QsCli fronted by zero-CWD qs/bin/qs.py exposing strictly 7
   top-level commands in help (get, stream, daily, chat, memory, quota, maint)
   delegated across StreamCmd, ChatCmd, MemoryQuotaCmd, and MaintCmd. Slim
   qs/bin/qs_takeout.py to a thin wrapper delegating to QsCli while preserving
   hidden compatibility dispatch (including takeout get -> get takeout, legacy
   memory/quota flags, list, inspect-chat, pb, and dynamic stream CLIs) so zero
   existing workflows or callers break.
2. **Dynamic Fault-Isolated Stream Discovery (StreamRegistry):** Scan
   wmc.qs.streams.* and wmc.qs.takeout.* via pkgutil.iter_modules and
   importlib.import_module to register concrete wmc.qs.Stream subclasses and
   companion CLIs with zero hardcoded stream lists and fault-isolated import
   error capture so concurrent plugins slot in automatically.
3. **60-Service Takeout Catalog, Guides, & Extractor (wmc.qs.takeout):** Encode
   all 60 Google Takeout services and WMH priority tiers A..F in TakeoutCatalog
   (mapping data-id fitbit -> Google Health to stream fit alongside distinct
   device stream fitbit), render concise and detailed (-V) checklists via
   AcquisitionGuide, and unpack ~/Downloads/takeout-*.{tgz,tar.gz,zip} via
   TakeoutExtractor (preserving Google Chat {Groups,Users} metadata and
   CAS-deduplicated File-* attachments with <= 80-column per-service summaries).
4. **Git-Isolated Read-Time Privacy Overlay (wmc.qs.privacy):** Implement
   SensitivityClassifier assigning ordered tiers PUBLIC < PERSONAL <
   CONFIDENTIAL < SENSITIVE strictly at read time from built-in scope defaults
   merged with optional user rules at ~/.config/wmc/qs/privacy.json (outside
   Git, resolved via Paths.privacyConfigPath), paired with PrivacyAuditor
   (qs maint audit-privacy) to surface unclassified scopes, media dirs, and
   domains without leaking sensitive text.
5. **Safe-by-Default Zero-CDN Daily HTML Timelines (wmc.qs.daily):** Implement
   DayTimelineLoader, DailyHtmlRenderer, and DailyTimelineCli powering qs daily
   with a safe --max-tier personal default, reading all streams dynamically
   under qs/data/stream/ and writing atomic YYYY-MM-DD.html plus index.html
   pages into gitignored qs/data/daily/ (/data/daily/ in qs/.gitignore).

**Justification:**

The 7-command noun/verb taxonomy restores clean CLI ergonomics without breaking
legacy scripts or tests, dynamic StreamRegistry discovery eliminates cross-
sprint merge contention, separating TakeoutCatalog/AcquisitionGuide/
TakeoutExtractor preserves OO headroom on ArchiveImporter, read-time
git-isolated privacy rules keep Tier-1/Tier-2 archives immutable and personal
blocklists out of Git, and safe-by-default zero-CDN daily timelines unify all
present and future QS streams automatically.
