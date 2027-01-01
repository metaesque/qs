# Quantified Self (qs): Project Design

## Overview

The Quantified Self (qs) project is the unified ingestion, archival, parsing,
and canonicalization engine for all historical and real-time personal data
streams of Wade Holst. It provides the foundational memory infrastructure for a
high-fidelity digital twin, bridging raw external exports (such as Google
Takeout archives, wearable telemetry, and Org-mode logs) and the structured
databases queried by OpenClaw advisor, coaching, and reflection agents.

## Core Objectives

1. **Stream Unification:** Provide an extensible abstract base class
   (mxy.qs.Stream) standardizing acquisition, intermediary normalization, and
   database canonicalization across disparate personal data sources.
2. **Data Provenance and Immutability:** Preserve source fidelity across a
   three-tier representation strategy so intermediary and canonical stores can
   always be rebuilt from scratch without data loss, even when upstream services
   purge aging records.
3. **Zero-Redundancy Storage:** Eliminate multi-gigabyte duplication across
   recurring Takeout snapshots via a global SHA-256 Content-Addressable Storage
   (CAS) archive (mxy.core.archive) and record-level stream manifests.
4. **Human-AI Introspection and Meta-Analysis:** Produce high-signal chat
   rollups (prompts_only and prompts plus compressed or prose responses) to
   surface unpursued ideas, reconstruct project timelines, and showcase the
   interplay between human prompting and frontier AI execution.
5. **Privacy and Redaction:** Enforce multi-dimensional privacy tiering (PII,
   NSFW, corporate OPSEC, and sharing scopes) before exposing canonical records
   to downstream agents or external audiences.

## Multi-Tier Data Representation

To balance permanent historical provenance with disk efficiency across monthly
snapshots and per-host logs, qs separates data into three strictly decoupled
tiers (with Tier-0 raw inputs under qs/data/account/ and qs/data/raw/host/):

1. **Tier 1 -- Close-to-Original (The Immutable Ledger):** Preserves
   per-snapshot extracted directories under
   qs/data/account/{account}/{snapshot_id}/ and seekable UTC-Month/UTC-Day
   pack shards under qs/data/stream_cas/{stream}/.
   * *Binary and Attachment Deduplication:* Referenced attachment and media
     files are hashed with SHA-256, stored read-only (0444) inside
     EXTERNAL_DRIVE_PATH/cas_archive/{sha_prefix}/{sha}.{ext} alongside an
     append-only .{sha}.{ext}.jsonl provenance ledger, and replaced in the
     snapshot folder with relative POSIX symlinks routed through
     qs/data/archive.
   * *Monolithic Stream Compaction:* Large cumulative export files (such as
     100 MB+ MyActivity.html logs and multi-gigabyte .mbox files) are
     decomposed into content-addressed pack shards plus a per-snapshot gzipped
     manifest (MyActivity.manifest.json.gz), reducing recurring monthly
     snapshots to novel delta records while preserving 100% semantic replay.
2. **Tier 2 -- Unified Stream Format:** Clean, structured, human-auditable JSON
   entities and .pbl.gz/.jsonl daily ledgers under
   qs/data/stream/{stream}/{scope}/ (where scope is {account} for Takeout and
   account streams such as gemini, gmail, and gchat, or {host} for local host
   streams such as bash and emacs). Legacy qs/data/intermediary/ and
   gemini_apps/ trees migrate atomically via qs.PathMigrator (make -C qs
   migrate-paths-dry / migrate-paths).
   * *Monotonic Union Merging:* Because upstream services age out or delete
     records, a Day-37 Takeout is not guaranteed to be a superset of Day-1. Tier
     2 performs idempotent union merges across snapshots, retaining historical
     records while appending newly observed turns and stamping snapshot_ids.
   * *Dual Entity and Per-Day Indexing:* Conversational streams persist both
     path-stable entity files (chats/{shard}/{chat_id}.json) and chronological
     per-day event ledgers (days/{YYYY}/{YYYY-MM-DD}.{pbl.gz,jsonl}).
3. **Tier 3 -- Canonical Format:** Query-optimized database projections:
   * Numerical and wearable time-series shipped to VictoriaMetrics.
   * Verbatim conversational logs (chats, emails, calls) shipped to
     VictoriaLogs.
   * Semantic embeddings and entity graphs shipped to PostgreSQL (pgvector).

### Execution Modes

* **Incremental Mode:** Compares snapshot and record digests and processes only
  new or updated records into Tier 2 and Tier 3.
* **From-Scratch (Green-Field) Mode:** Rebuilds Tier 2 and/or Tier 3 cleanly
  from Tier 1 close-to-original snapshots and CAS blobs after schema upgrades.

## Stream Interface (mxy.qs.Stream) & OO Base Hierarchy (mxy.qs.streams)

Every concrete data source implements the mxy.qs.Stream lifecycle (getRaw,
splitRaw, cleanRaw) with explicit SCOPE_KIND (account vs. host) and centralized
path resolution via mxy.qs.Paths (TIER2_DIR='stream', STREAM_GEMINI='gemini',
streamDir, streamRootDir, rawHostDir) plus qs.PathMigrator:

* **getRaw():** Acquires, scrubs, or deduplicates raw upstream exports into
  Tier 1.
* **splitRaw():** Parses Tier 1 inputs into Tier 2 stream entity and per-day
  representations under qs/data/stream/{stream}/{scope}/ with idempotent union
  merging.
* **cleanRaw():** Audits Tier-1/Tier-2 readiness and transforms Tier 2 records
  into Tier 3 canonical payloads with privacy-tier annotations.
* **Shared OO Stream Base Classes (mxy.qs.streams):** HostLayout (symlink-safe
  v1/v2 discovery and timestamp parsing), BaseTier1Store (UTC-Month pack-shard
  and watermark cursor lifecycle), BaseTimelineStore (host/account-scoped
  DayLedgerAdapter and atomic index.json management), HostStream (per-host
  Tier-2 partitioning and multi-host stats aggregation), and BaseStreamCli
  (shared <= 80-column TextTable rendering, JSON emission, and host CLI flags).

Target 18 canonical streams (see qs/docs/STREAMS.md): amazon, bash, books,
chrome, emacs, fitbit, gactivity, gchat, gemini, gmail, hostmon, location,
netflix, org, phone, pixel_watch, vlc, and youtube.

## Modularity: The Google Takeout Ingestion Engine

Google Takeout spans 60+ distinct services with heterogeneous formats (.html
MDL activity grids, .json activity arrays, .mbox, .ics, .vcf, .csv). Rather than
spawning siloed sub-projects under PROJECTS_ROOT, Takeout lives inside the
mxy.qs.takeout package hierarchy partitioned into cohesive 5-to-10-file
subpackages:

- **mxy.core.archive:** Cross-project SHA-256 CAS store and provenance
  sidecars.
- **mxy.qs (Root):** Zero-CWD workspace and CAS path resolver (Paths with
  WorkspacePaths shim), canonical 1-token lowercase LLM provider contract
  (ProviderSpec), and abstract three-tier Stream lifecycle contract.
- **mxy.qs.memory:** Layer-A RECORDS_JSONL renderer (MemoryRenderer), durable
  MEM and STORY store (MemoryStore), fault-tolerant corpus harvester
  (MemoryHarvester with CorpusMemoryHarvester shim), and privacy-tiered Digital
  Twin compiler (TwinCompiler with StoryWeaverCompiler shim).
- **mxy.qs.takeout:** O(1)-RAM streaming MyActivity.json brace-framed reader
  (JsonReader), MyActivity.html outer-cell reader and dual-format cell-CAS
  compactor (HtmlReader), bounded progress telemetry (ProgressReporter),
  structured dual-format cell model (ActivityCell), HTML-to-Markdown converter
  (HtmlConverter), 16-hex attachment resolver (Attachment), traversal-safe
  Downloads unpacker (ArchiveImporter), and 7-line legacy shims.
- **mxy.qs.takeout.gemini.model (6 classes):** Prompt, Response, Turn,
  TurnMergePolicy, ChatMerger, and Chat conversation models.
- **mxy.qs.takeout.gemini.store (7 classes):** ProvenanceStore,
  JsonTurnBuilder, IntermediaryStore, ChatSyncAuditor, ChatMirrorStore,
  GeminiStream, and ActivityParser.
- **mxy.qs.takeout.gemini.catalog (7 classes):** ArchetypeClassifier,
  RawHeaderExtractor, HeaderCache, ChatCatalog, ChatSearcher, IndexCompiler,
  and TitleAuditor.
- **mxy.qs.takeout.gemini.digest (5 classes):** ProseStubber, DigestBundler,
  TranscriptExporter, FailureDigestor, and ForensicPacker.
- **mxy.qs.takeout.gemini.corpus (5 classes):** EpochArchiver,
  ManifestBuilder, MegaChatSplitter, SprintPacker, and WavePreflight.
- **mxy.qs.takeout.gemini.quota (5 classes):** CostCalibrator, QuotaFormatter,
  QuotaReporter, TurnExtractor, and ChatInspector.
- **mxy.qs.takeout.gemini (Root Compatibility Namespace):** PackageExports
  loader plus 40 lightweight subclass and re-export shim modules preserving
  100% backward compatibility for legacy mxy.qs.takeout.gemini callers.
- **mxy.qs.web:** DataService, OverviewBuilder, ActionRunner, WebCli,
  WebServer, legacy Qs* shims, and zero-CDN Port 7704 SPA assets in qs/web/.

## Dual-Format MyActivity.json Ingestion and Streaming Progress Telemetry

Google Takeout lets operators export My Activity in either legacy Material
Design Lite HTML (MyActivity.html, 1-second local timestamps) or structured
JSON (MyActivity.json, millisecond ISO-8601 UTC timestamps):

* **O(1)-RAM Structured JSON Streaming:** MyActivityJsonReader streams 250 MB+
  MyActivity.json arrays in fixed UTF-8 chunks using quote- and escape-aware
  brace framing paired with json.JSONDecoder.raw_decode. MyActivityCell stores
  structured JSON fields directly without escaping text into synthetic HTML line
  breaks, while preserving legacy HTML canonical SHA-256 digests unchanged.
* **Cross-Format 1.5-Second Deduplication:** TurnMergePolicy matches overlapping
  HTML and JSON snapshot turns within 1.5 seconds plus normalized prompt
  matching, upgrading timestamp_epoch in place to millisecond UTC float
  precision without duplicating turns or mutating turn_id.
* **Attachment-Citation Redaction Guard:** Google Takeout omits grounded
  sentences citing user attachments inside safeHtmlItem fragments, leaving
  standalone-dot list items or paragraphs. TurnMergePolicy detects these
  redaction placeholders and prevents redacted Takeout responses from
  overwriting richer GemX live/harvest DOM Markdown or unredacted prose.
* **One-Command Downloads Import:** TakeoutArchiveImporter (invoked via
  qs_takeout.py import-downloads or make -C qs takeout-import) scans Downloads
  for single and multi-part takeout-YYYYMMDDTHHMMSSZ-*.tgz, .tar.gz, and .zip
  archives, validates every member against path traversal and link escapes,
  extracts into qs/data/account/{account}/{YYYYMMDD-HHMMSS}/, and runs CAS
  attachment symlinking, stream-CAS compaction, and Tier-2 union merging.
* **Bounded Streaming Import Progress:** TakeoutProgressReporter emits flushed
  stderr updates every N entries (default 500) or >= 2.0 seconds of elapsed
  wall-clock time across 259+ MB MyActivity.json and MyActivity.html scans,
  reporting scanned entries, novel versus deduplicated cells, rate, and elapsed
  seconds while defaulting silent inside unit tests and JSON CLI runs.

## Tier-1 Seekable Pack-Shards, Mutation Detection, and Auto Monolith Cleanup

To eliminate recurring multi-hundred-MB MyActivity monolith duplication while
preserving O(1) random access and full historical provenance across Takeout
exports, mxy.qs.takeout.tier1 provides six reusable Tier-1 storage collaborators
under qs/lib/python/mxy/qs/takeout/tier1/ (exposed via PEP 549 PackageExports):

* **SeekablePackShard:** Stores novel JSON records as standalone RFC 1952 gzip
  members partitioned by UTC-Month under
  qs/data/stream_cas/{stream}/packs/{YYYY}/{YYYY-MM}_p{NNN}.jsonl.gz with
  configurable byte rollover (default 64 MiB) and automatic or explicit UTC-Day
  promotion ({YYYY}/{YYYY-MM}/{YYYY-MM-DD}_p{NNN}.jsonl.gz) for high-volume
  streams. An append-only index.jsonl maps content_sha256 to exact
  (shard_rel, offset, length, utc_ts, logical_id) spans for O(1) seek+decompress
  reads while keeping every shard natively readable by standard gzip tools.
* **AtomicUnitStore:** Unifies pack_shard mode (delegating to SeekablePackShard)
  and 1-file-per-unit unit_file mode (atomic units/{sha[:2]}/{sha}.json.gz)
  behind putUnit, putBatch, hasUnit, getUnit, and iterUnits, with transparent
  read-through fallback to legacy cells.jsonl.gz during incremental migration.
* **SnapshotManifestStore:** Persists atomic v2 MyActivity.manifest.json.gz
  manifests retaining v1 ordered_cell_sha256s alongside storage_mode,
  ordered_logical_ids, novel/dedup/mutation counts, and deleted_raw_monolith
  receipts. verifyParity replays every ordered digest through AtomicUnitStore
  and recomputes ActivityCell SHA-256 hashes before authorizing raw monolith
  deletion, while computeDelta isolates strictly novel or mutated SHAs between
  chronological snapshots.
* **MutationDetector:** Separates logical identity (stream + chat_id + 1.5s
  cross-format UTC timestamp bucket with +/-1 adjacent-bucket matching + 16-hex
  normalized prompt prefix hash) from payload content_sha256 inside atomic
  logical_index.json. Semantically equivalent cross-format HTML-to-JSON upgrades
  deduplicate cleanly, while retroactive Google prose edits or standalone-dot
  attachment-citation redactions append non-destructive structured diff records
  to qs/data/stream_cas/{stream}/upstream_mutations.jsonl without overwriting
  historical SHA-256 blobs.
* **TakeoutReconstructor:** Streams approximate MyActivity.json or MDL
  MyActivity.html documents from any v1 or v2 snapshot manifest in O(1) RAM via
  AtomicUnitStore seeks, verifying count parity and supporting --verify-only via
  qs_takeout.py reconstruct-takeout and make -C qs reconstruct-takeout.
* **Tier1Migrator, Incremental Deltas, & Automatic Raw Deletion:**
  Tier1Migrator (qs_takeout.py migrate-tier1 and make -C qs migrate-tier1-dry /
  migrate-tier1) migrates legacy cells.jsonl.gz and historical snapshots in
  chronological order. HtmlReader.compactToCas, ArchiveImporter.importDownloads,
  and GeminiStream.ingest default to parity-gated deletion of raw
  MyActivity.{json,html} monoliths when compacting (overridable via
  --no-remove-original-activity or --keep-raw), and GeminiStream feeds strictly
  novel/mutated manifest deltas into ActivityParser and IntermediaryStore on
  incremental runs.
* **Tracked vs. Gitignored Hygiene:** All mxy.qs.takeout.tier1 library modules,
  1:1 Test*.py mirrors, CLI subcommands, and Makefile targets are Tracked in
  Git, while qs/data/stream_cas/{stream}/{packs,units,index.jsonl,
  logical_index.json,upstream_mutations.jsonl} and per-snapshot manifests under
  qs/data/account/ remain Gitignored under existing qs/.gitignore rules.

## Tier-2 Varint Length-Delimited Protobuf Event Store (mxy.qs.proto)

To give all 60 Google Takeout services and 5 local host timeseries streams a
compact, strongly typed, append-only daily ledger format without sacrificing
1-command human auditability, mxy.qs.proto provides five collaborators under
qs/lib/python/mxy/qs/proto/ (exposed via PEP 549 leaf PackageExports):

* **EventSchema:** Defines the canonical 17-field Tier-2 QsEvent proto3 schema
  (event_id, stream, event_kind, account, actor, start_epoch_ms, end_epoch_ms,
  entity_ref, significance, privacy_tier, date_ymd, title, text_body, tags,
  metrics map, attrs map, and residual-only payload_json). Compiles dynamic
  proto3 descriptors via google.protobuf.descriptor_pb2, DescriptorPool, and
  message_factory with zero host protoc dependency, paired with a 100%
  wire-compatible pure-Python proto3 codec and textproto renderer/parser.
  Strips lifted body text (prompt.markdown, content_markdown, text_body) from
  payload_json with a lossless __qs_body restore marker, falls back to
  account_email for account, and exposes residualKeys for sweep audits.
* **FrameCodec:** Frames serialized QsEvent payloads with unsigned LEB128
  length varints inside raw .pbl or multi-member RFC 1952 gzipped .pbl.gz
  files, detecting truncated varints, incomplete bodies, or interrupted trailing
  gzip members and recovering valid prefixes atomically via recoverTail.
* **EventFrameStore:** Provides atomic writeEvents, append-only appendEvents,
  streaming iterEvents and readEvents, decode-checked verifyFile, and
  bidirectional convertJsonl / exportJsonl with byte-size, compression-ratio,
  and throughput metrics.
* **DayLedgerAdapter:** Bridges Tier-2 daily timelines across .pbl.gz, .pbl,
  and .jsonl files (preferring .pbl.gz then .pbl then .jsonl, with optional
  cross-format union deduplication), unique-day counting, and multi-format
  empty-day pruning. Wired into IntermediaryStore and exposed universally via
  Stream.dayLedger.
* **ProtoCli:** Registers qs_takeout.py pb cat (JSONL or textproto stdout), pb
  from-jsonl (with <= 80-column mxy.core.log.TextTable conversion metrics),
  pb verify (single file or full qs/data/intermediary/ scan, wired to
  zero-variable make -C qs pb-verify), and pb residuals (ranking unmodeled
  payload_json catch-all keys by byte footprint, wired to make -C qs
  pb-residuals).
* **Tracked vs. Gitignored Hygiene:** All mxy.qs.proto modules, 1:1 Test*.py
  mirrors, qs_takeout.py pb hooks, qs/Makefile pb-verify and pb-residuals
  targets, and qs/docs/STREAMS.md are Tracked in Git, while all runtime .pbl
  and .pbl.gz daily ledgers under qs/data/intermediary/ remain Gitignored under
  /data/ in qs/.gitignore.

## Gmail Takeout Pipeline & Sub-Email Digital Twin Pairs (mxy.qs.takeout.gmail)

To ingest multi-gigabyte Gmail Takeout .mbox monoliths without RAM exhaustion
or attachment bloat while extracting clean stimulus-response training pairs,
mxy.qs.takeout.gmail provides eight collaborators under
qs/lib/python/mxy/qs/takeout/gmail/ (exposed via PEP 549 leaf PackageExports):

* **O(1)-RAM mboxrd Streaming (MboxStreamer):** Splits multi-GB RFC 4155 mboxrd
  files line-by-line in binary mode, unescapes and re-escapes >+From lines
  losslessly, decodes RFC 2047 headers, parses X-GM-THRID and quoted CSV
  X-GM-LABELS, normalizes RFC 2822 Date headers to UTC epoch ms and date_ymd,
  and skips [Gmail]/Spam and [Gmail]/Trash (plus configurable ignored_labels)
  before decoding bodies.
* **MIME-to-CAS Deduplication & Reversible Stubs (MimeExtractor):** Extracts
  binary attachments >= 4,096 bytes into mxy.core.archive.CasArchiveStore via
  storeBytes, replacing payloads with lightweight reversible stubs carrying
  X-WMC-CAS-SHA256, X-WMC-CAS-Size, X-WMC-CAS-Ext, X-WMC-CAS-Filename, and
  X-WMC-CAS-Orig-CT headers, converting HTML-only bodies via
  takeout.HtmlConverter, and rehydrating blobs via restoreMessage.
* **Strictly Terminal Footer Stripping (QuoteStripper):** Strips ONLY trailing
  quoted thread footers (On ... wrote:, Original Message, Outlook From/Sent
  blocks, > quote runs, and trailing mobile signatures after the author's final
  paragraph) while preserving 100% of interleaved inline quotes, and splits
  inline (quote_text, reply_text) pairs alongside fresh_body.
* **Four-Tier Significance & Sub-Email Pairs (EmailClassifier):** Classifies
  messages into Tier S (authored_human, 100), Tier A (direct_human_inbound,
  80), Tier B (transactional_record, 50), and Tier C (bulk_or_automated via
  List-Id, List-Unsubscribe, Precedence, Auto-Submitted, or Feedback-ID, 20),
  and emits exchange_units pairing every interleaved inline quote/reply block
  plus non-inlined parent replies via In-Reply-To or prior X-GM-THRID message.
* **Tier-1 Pack Shards, Parity Gate, & Reconstruction (Tier1Store):** Stores
  immutable per-email JSON units in UTC-Month tier1.AtomicUnitStore pack shards
  under qs/data/stream_cas/gmail/ paired with v2 snapshot manifests, verifies
  100% unit count and recomputed RFC 822 SHA-256 parity before unlinking raw
  .mbox monoliths, and streams approximate mboxrd reconstruction in O(1) RAM.
* **Tier-2 Threads, Protobuf Days, & Auto-Detection (ThreadStore, GmailStream,
  GmailCli):** Persists union-merged thread JSON under
  qs/data/intermediary/gmail/{account}/threads/{shard}/{thread_id}.json,
  index.json, and canonical 17-field QsEvent .pbl.gz daily ledgers via
  Stream.dayLedger. Wired into ArchiveImporter.importDownloads for automatic
  Takeout/Mail/*.mbox ingestion, qs_takeout.py gmail
  {ingest,status,reconstruct,inspect-thread}, and zero-variable make -C qs
  gmail-ingest, gmail-status, and gmail-reconstruct targets.
* **Tracked vs. Gitignored Hygiene:** Track all nine modules under
  qs/lib/python/mxy/qs/takeout/gmail/, eight 1:1 Test*.py mirrors under
  qs/tests/python/mxy/qs/takeout/gmail/, CLI/importer hooks, Makefile targets,
  and docs in Git; keep qs/data/stream_cas/gmail/, qs/data/intermediary/gmail/,
  and per-snapshot Takeout/Mail/*.manifest.json.gz gitignored under /data/.

## Google Chat Takeout Pipeline & 90-Min DM Threader (mxy.qs.takeout.gchat)

To ingest Google Chat Takeout exports without loading multi-hundred-MB
messages.json monoliths into RAM while scaling cleanly from quiet DMs to
high-volume Spaces, mxy.qs.takeout.gchat provides seven collaborators under
qs/lib/python/mxy/qs/takeout/gchat/ (exposed via PEP 549 leaf PackageExports)
paired with mxy.qs.takeout.StreamRouter:

* **O(1)-RAM Streaming & CAS Attachment Symlinks (ChatStreamer,
  AttachmentArchiver):** ChatStreamer streams
  Takeout/Google Chat/Groups/{group_id}/{group_info.json,messages.json} in
  fixed UTF-8 chunks using quote- and escape-aware brace framing, parsing both
  localized Google Chat timestamps and ISO-8601 UTC dates into epoch ms and
  date_ymd. AttachmentArchiver delegates to CasArchiveStore.archiveAndLinkFile
  with link_gateway qs/data/archive to deduplicate exported media into 0444
  3-hex CAS blobs replaced on disk by relative POSIX symlinks.
* **Adaptive Per-Group UTC-Month / UTC-Day Slices & Mutation Ledger
  (Tier1Store):** Each group writes immutable compressed UTC-Month pack shards
  under qs/data/stream_cas/gchat/groups/{group_slug}/ via tier1.AtomicUnitStore
  and automatically promotes heavy contacts or Spaces exceeding configurable
  monthly (default 1,000) or daily-burst (default 100) counts into immutable
  UTC-Day shards. logical_index.json and append-only upstream_mutations.jsonl
  log cross-Takeout edits and deletions non-destructively; verifyParity gates
  raw messages.json deletion on 100% count and recomputed SHA-256 parity; and
  reconstructMessages streams approximate messages.json in O(1) RAM.
* **Native Topic & 90-Minute Heuristic DM Threader (ThreadStitcher,
  ThreadStore):** ThreadStitcher groups Space messages by native topic_id
  (stitch_mode native_topic) and stitches 1-to-1 or flat unthreaded DMs using a
  configurable 90-minute inactivity-gap heuristic (stitch_mode gap_heuristic).
  ThreadStore persists union-merged groups/, sharded
  threads/{shard}/{thread_id}.json, index.json, and instantaneous duration-0
  QsEvent records (stream gchat, event_kind gchat_message, entity_ref
  thread_id) onto .pbl.gz or .jsonl daily timelines via Stream.dayLedger.
* **StreamRouter Auto-Detection, TextTable CLI, & Make Targets (GchatStream,
  GchatCli, StreamRouter):** StreamRouter encapsulates secondary Takeout
  auto-detection for Takeout/Mail and Takeout/Google Chat inside
  ArchiveImporter.importDownloads. GchatCli exposes qs_takeout.py gchat
  {ingest,status,reconstruct,inspect-thread,mutations} with <= 80-column
  mxy.core.log.TextTable summaries and workspace-relative Output receipts,
  paired with zero-variable make -C qs gchat-ingest, gchat-status, and
  gchat-reconstruct targets.
* **Tracked vs. Gitignored Hygiene:** Track all eight modules under
  qs/lib/python/mxy/qs/takeout/gchat/, qs/lib/python/mxy/qs/takeout/
  StreamRouter.py, their 1:1 Test*.py mirrors under qs/tests/, CLI/importer
  hooks, Makefile targets, and docs in Git; keep qs/data/stream_cas/gchat/,
  qs/data/intermediary/gchat/, and per-snapshot messages.manifest.json.gz
  gitignored under /data/.

## Contacts Takeout Pipeline & Tier-2 PersonDirectory (mxy.qs.takeout.contacts)

The Contacts Takeout subpackage (mxy.qs.takeout.contacts) provides canonical
identity resolution across real multi-label Google Takeout vCard 3.0 and 4.0
trees without duplicating raw photo binaries across labels or snapshots:

- **Eight-Class Cohesive Subpackage:** Partitioned cleanly into VcardParser,
  SidecarArchiver, TreeStore, Tier1Store, ContactMerger, PersonDirectory,
  ContactsStream, and ContactsCli with a PEP 549/562 leaf package loader and
  1:1 offline single-SUT unit tests. TreeStore isolates multi-label tree
  discovery, compaction, and O(1)-RAM reconstruction so Tier1Store stays well
  within OO line and method ceilings while preserving single-.vcf compatibility.
- **Real-Takeout vCard Edge-Case Hardening (VcardParser):** Handles 0-byte and
  whitespace-only .vcf exports cleanly, preserves trailing 8th ADR components
  in structured address extra lists, ignores empty grouped X-ABLabel values
  without overwriting fallback TYPE metadata, separates escaped remote PHOTO
  URIs (such as https\://lh3.googleusercontent.com/...) into photo_urls without
  attempting base64 decode, and applies deterministic UTC fallback_rev
  timestamps derived from Takeout snapshot folder stamps (YYYYMMDD-HHMMSS) when
  cards lack an explicit REV.
- **Loose Per-Label Sidecar CAS Symlinks & Stem Linking (SidecarArchiver):**
  Following gchat.AttachmentArchiver conventions, SidecarArchiver archives
  loose per-label .jpg/.jpeg sidecars into mxy.core.archive.CasArchiveStore,
  verifies the stored 0444 3-hex blob digest before atomic replacement with a
  relative POSIX symlink through qs/data/archive, skips already-valid symlinks
  idempotently, and matches sidecars to parsed contacts by normalized email,
  normalized FN, structured N, and Takeout (N) duplicate suffixes while
  preserving unmatched orphan sidecars in the manifest inventory.
- **Multi-Label Tree Compaction & Lossless Reconstruct (TreeStore,
  Tier1Store):** Compacts Takeout/Contacts/{Label}/ directories into UTC-Month
  SeekablePackShard archives under qs/data/stream_cas/contacts/ with
  contacts.manifest.json.gz recording per-label relative paths, 0-byte .vcf
  entries, and linked plus orphan sidecar SHA-256 refs. Reconstruct restores
  every label subdirectory, .vcf file (including 0-byte files), and CAS sidecar
  image in O(1) RAM with --verify-only unit and CAS digest parity checks.
- **Canonical PersonDirectory & Multi-Label Merging (ContactMerger,
  PersonDirectory):** ContactMerger deduplicates identical sidecar SHA-256 refs
  across labels, unions remote photo_urls, multi-label memberships, and 8-field
  ADR records, and prefers explicit vcard REV over fallback snapshot timestamps.
  PersonDirectory persists atomic persons.json, reverse directory_index.json
  (emails, E.164 phones, UIDs, names, and labels), summary stats
  (sidecar_photo_count, photo_url_count, label_count, labels), and private
  .pbl.gz QsEvent day ledgers under qs/data/stream/contacts/{account}/.
- **Dynamic Plugin, Router, & Tracked vs. Gitignored Hygiene:** ContactsStream
  registers via cli.StreamRegistry and StreamRouter automatically. Track all
  mxy.qs.takeout.contacts modules, 1:1 Test*.py mirrors, and anonymized
  synthetic prototype fixtures under qs/tests/fixtures/takeout/contacts/
  (materialized into isolated TemporaryDirectory roots during tests). Keep all
  personal Takeout Contacts trees, CAS blob stores, relative POSIX symlinks in
  raw snapshots, qs/data/stream_cas/contacts/, and qs/data/stream/contacts/
  gitignored under qs/data/.

## My Activity Multi-Product Pipeline (mxy.qs.takeout.myactivity)

To ingest every Google Takeout My Activity product sub-stream (Search, YouTube,
Maps, Chrome, Android, Discover, Assistant, and localized folders) in O(1) RAM
without duplicating Gemini Apps or multi-hundred-MB raw monoliths,
mxy.qs.takeout.myactivity provides seven cohesive collaborators under
qs/lib/python/mxy/qs/takeout/myactivity/ (exposed via PEP 549/562 leaf
PackageExports):

- **Seven-Class Cohesive Subpackage:** Partitioned cleanly into
  ProductSubdirScanner, ActivityNormalizer, SidecarArchiver, Tier1Store,
  TimelineStore, MyActivityStream, and MyActivityCli with 1:1 single-SUT unit
  tests honoring qs <= 65-line method and <= 645-line class caps.
- **Gemini Apps Exclusion & Format Preference (ProductSubdirScanner):**
  Explicitly excludes Takeout/My Activity/Gemini Apps so Gemini conversations
  remain exclusively owned by GeminiStream. Generates deterministic ASCII
  product slugs (with SHA-256 fallback for non-ASCII names), designates
  MyActivity.json primary over MyActivity.html when both exist, and isolates
  non-core sidecar files for CAS archival.
- **O(1)-RAM Compaction, Sidecar CAS, & Parity Pruning (SidecarArchiver,
  Tier1Store):** Streams MyActivity.json through takeout.JsonReader and
  MyActivity.html through takeout.HtmlReader in O(1) RAM into per-product
  tier1.SeekablePackShard stores under qs/data/stream_cas/gactivity/<slug>/
  paired with tier1.MutationDetector and v2 tier1.SnapshotManifestStore
  manifests. SidecarArchiver replaces loose media files with relative POSIX
  symlinks through qs/data/archive. Raw monoliths (including secondary HTML
  twins) are unlinked only after SnapshotManifestStore.verifyParity passes 100%
  count and recomputed SHA-256 checks, and TakeoutReconstructor supports
  O(1)-RAM --verify-only and approximate JSON/HTML rebuilds.
- **1.5-Second HTML/JSON Twin Collapse & Tier-2 Ledgers (ActivityNormalizer,
  TimelineStore):** ActivityNormalizer computes deterministic twin_key digests
  on (product_slug, verb, subject_or_url) and collapses HTML/JSON twins within
  1.5 seconds across formats and snapshots, upgrading 1-second HTML timestamps
  to JSON millisecond precision while union-merging URLs, subtitles, products,
  snapshots, and sidecar refs. TimelineStore (subclassing BaseTimelineStore)
  writes zero-residual 25-field QsEvent .pbl.gz/.jsonl daily ledgers under
  qs/data/stream/gactivity/<account>/days/ via DayLedgerAdapter with atomic
  index.json rollups and regex/product/verb/domain/date search.
- **Dynamic Discovery, Auto-Routing, & Tracked vs. Gitignored Hygiene:**
  MyActivityStream (STREAM_NAME='gactivity', SCOPE_KIND='account') registers
  automatically with cli.StreamRegistry and is auto-routed by StreamRouter
  during Takeout downloads import. Track all mxy.qs.takeout.myactivity modules,
  1:1 Test*.py mirrors, StreamRouter wiring, qs/Makefile myactivity-* targets,
  qs/.gitignore rules, and qs/docs/ updates in Git; keep raw Takeout product
  monoliths, CAS symlinks, qs/data/stream_cas/gactivity/, and
  qs/data/stream/gactivity/ gitignored under qs/data/.

## Per-Host MetaQS Bash History Stream (mxy.qs.streams.bash)

To capture per-host, per-shell Bash command history without leaking inline
credentials or duplicating historical logs across recurring imports,
mxy.qs.streams.bash pairs tracked standalone collector qs/lib/bash/metaqs.sh
with shared mxy.qs.streams base classes and seven collaborators under
qs/lib/python/mxy/qs/streams/bash/ (exposed via PEP 549 leaf PackageExports):

* **Standalone v2 Collector & Dual v1/v2 Discovery (metaqs.sh, HostLayout):**
  Tracked qs/lib/bash/metaqs.sh uses zero external dependencies (Bash
  EPOCHREALTIME, DEBUG preexec trap, PROMPT_COMMAND) to append monthly
  <host>/bash/<shell>/YYYY-MM.jsonl records with dur_ms, cwd, inside_emacs,
  and ssh. HostLayout discovers both v1 <shell>.log[.gz] and v2 monthly
  JSONL files symlink-safely under qs/data/raw/host/ without creating empty
  raw/bash directories.
* **Dual v1/v2 Framing, Pre-Hash Redaction, & Watermarks (HistoryParser,
  SecretRedactor, CommandClassifier, Tier1Store):** HistoryParser streams v1
  0x0c records (with '# HOST: ...' headers and multiline stitching) and v2
  JSONL records with EOF-safe binary cursors. SecretRedactor scrubs inline
  secrets pre-hash. Tier1Store subclasses BaseTier1Store with per-file
  watermarks and ProgressReporter stderr telemetry.
* **Host-Scoped Tier-2 Timelines & CLI (TimelineStore, BashStream, BashCli):**
  TimelineStore (BaseTimelineStore), BashStream (HostStream), and BashCli
  (BaseStreamCli) partition bash_command and per-(host, shell) bash_session
  QsEvents strictly per host under qs/data/stream/bash/<host>/ (zero Gmail
  account fallback, zero residual payload_json), lifting dur_ms, cwd,
  inside_emacs, ssh, and format_kind into QsEvent.attrs.
* **Tracked vs. Gitignored Hygiene:** Track qs/lib/bash/metaqs.sh,
  mxy.qs.streams base classes, all mxy.qs.streams.bash modules, 1:1 Test*.py
  mirrors, CLI hooks, Makefile targets, and docs in Git; keep
  qs/data/raw/host, qs/data/stream_cas/bash/, and qs/data/stream/bash/
  gitignored under /data/.

## Per-Host MetaQS Emacs Buffer-Switch Stream (mxy.qs.streams.emacs)

To capture per-host Emacs buffer-switch telemetry, focus-blur dwell intervals,
and edit activity without leaking credential paths or bridging sessions across
hosts, mxy.qs.streams.emacs pairs tracked standalone collector
qs/lib/emacs/metaqs.el with shared mxy.qs.streams base classes and seven
collaborators under qs/lib/python/mxy/qs/streams/emacs/:

* **Standalone v2 Collector & Dual v1/v2 Parsing (metaqs.el, EmacsLogReader,
  BufferScrubber):** Tracked qs/lib/emacs/metaqs.el uses zero external
  dependencies to append monthly <host>/emacs/YYYY-MM.jsonl records capturing
  buffer_switch, focus_out, focus_in, idle_start, idle_end, edit_ticks,
  org_heading, and TRAMP metadata. EmacsLogReader streams both v1 0x0c and v2
  JSONL logs with EOF-safe binary cursors while BufferScrubber scrubs
  sensitive buffers, paths, cwds, and TRAMP passwords pre-hash.
* **Host-Scoped Dwell Synthesis & OO Stores (DwellSynthesizer, Tier1Store,
  TimelineStore, EmacsStream, EmacsCli):** DwellSynthesizer scopes focus
  intervals strictly per host, closing active dwell on focus_out and
  idle_start, resuming on focus_in and idle_end, and folding edit_ticks.
  Tier1Store (BaseTier1Store), TimelineStore (BaseTimelineStore), EmacsStream
  (HostStream), and EmacsCli (BaseStreamCli) partition emacs_focus QsEvents
  under qs/data/stream/emacs/<host>/ with zero Gmail account fallback and zero
  residual payload_json.
* **Tracked vs. Gitignored Hygiene:** Track qs/lib/emacs/metaqs.el,
  mxy.qs.streams base classes, all mxy.qs.streams.emacs modules, 1:1 Test*.py
  mirrors, CLI hooks, Makefile targets, and docs in Git; keep
  qs/data/raw/host, qs/data/stream_cas/emacs/, and qs/data/stream/emacs/
  gitignored under /data/.

## Multi-Profile Chrome Form-Feed Stream & Chat HTML Viewer

To ingest multi-year browser history across all 27 Chrome profiles without
SQLite 90-day truncation or OAuth redirect noise, mxy.qs.streams.chrome pairs
qchrome form-feed dumps with pre-hash scrubbing, file watermarks, and
StreamRegistry discovery, while mxy.qs.takeout.gemini.digest.ChatHtmlRenderer
adds an offline zero-CDN chat.json HTML viewer:

- **Form-Feed Wire Format & Discovery (HistoryReader):** Scans symlinked
  profile subdirectories under qs/data/raw/chrome/<profile>/log-*.txt, ignoring
  top-level README files and 0-byte dumps, and parses 3-field ASCII form-feed
  (0x0c) lines (<YYYYMMDDTHHMMSS.mmmZ><0x0c><url><0x0c><page_title>) directly
  into explicit UTC millisecond timestamps with canonical
  (profile, utc_ms, scrubbed_url) deduplication keys.
- **Auth Scrubbing & OAuth Chain Collapsing (UrlScrubber, DwellStitcher):**
  UrlScrubber strips Google auth/session parameters (rapt, rart, TL, sidt,
  osidt, dsh, token, access_token, id_token, code, state, sig) while preserving
  search queries (q, query, p, search_query). DwellStitcher deduplicates
  overlapping 90-day dumps by (profile, utc_ms, scrubbed_url) and collapses
  sub-second (<= 1000ms) accounts.google.com auth redirect chains
  (ServiceLogin -> InteractiveLogin -> signin/challenge -> SetOSID -> SetSID)
  into one clean event carrying auth_hops_collapsed telemetry.
- **Immutable File Watermarks & Multi-Profile CLI (Tier1Store, ChromeStream,
  ChromeCli):** Tier1Store watermarks immutable log-*.txt files by
  (rel_path, size_bytes, mtime_ns, sha256) under qs/data/stream_cas/chrome/ for
  O(1) repeat skips. ChromeStream (SCOPE_KIND host) and ChromeCli integrate
  with StreamRegistry, qs stream {build,stats,search} chrome, qs get chrome
  [--run] (invoking qchrome history all when on PATH), and zero-variable
  chrome-* Make targets.
- **Zero-CDN Collapsible Chat HTML Viewer (ChatHtmlRenderer):** Wired into
  ChatCmd as qs chat html <chat_id_or_json_path> [-o OUT.html] [--open],
  rendering any chat.json mirror or selector into a self-contained HTML page
  under qs/data/bundles/chat_html/ with recursive <details data-depth="N"> JSON
  disclosure nodes (Collapse All, Expand All, Depth 1/2/3), turn headers with
  model, 4-phase stopwatch, and receipt badges, collapsible thinking traces,
  and per-turn plus global Raw Markdown vs WYSIWYG toggles with strict HTML
  escaping.
- **Nutrition Stream & MetaNutri Bridge Roadmap:** Planned account-scoped
  nutrition stream (color #84cc16) bridging metanutri food logs against USDA
  FoodData Central gram-weighted macro/micro-nutrient tables and National
  Academies min/max DRI bounds (EAR, RDA/AI, and UL) rendered as zero-CDN SVG
  band charts linked from qs daily timelines.
- **Tracked vs. Gitignored Hygiene:** Track all mxy.qs.streams.chrome modules,
  ChatHtmlRenderer.py, 1:1 Test*.py mirrors, Makefile targets, and docs in Git;
  keep qs/data/raw/chrome/, qs/data/stream_cas/chrome/, qs/data/stream/chrome/,
  and qs/data/bundles/chat_html/ gitignored under /data/.

## DMARC Aggregate XML Archiver, Spoof Alerting, & Readiness CLI

To monitor post-activation SPF, 2048-bit DKIM, and DMARC alignment across
holst[.]ca and parameterized sibling domains (such as metaxy[.]org) without
duplicating binary attachments or dropping legitimate mail during policy
tightening, mxy.qs.streams.dmarc provides five cohesive collaborators under
qs/lib/python/mxy/qs/streams/dmarc/ (exposed via PEP 549/562 PackageExports):

- **Bounded Defused XML Parser (DmarcXmlParser):** Parses RFC 7489 .xml,
  .xml.gz/.gz, and .zip payloads using stdlib ElementTree guarded by a 10 MiB
  streaming decompression ceiling and pre-parse DOCTYPE/ENTITY rejection,
  normalizing metadata, published policy, per-IP SPF/DKIM alignment rows, and
  canonical (org_name, report_id, domain) dedup keys.
- **CAS & Tier-1 Shard Archiver (DmarcReportArchiver):** Subclasses
  BaseTier1Store and composes mxy.core.archive.CasArchiveStore.storeBytes so
  raw .xml/.xml.gz/.zip attachments deduplicate across repeated local, .eml,
  .mbox, and injected read-only mxy.core.mail IMAP syncs while parsed reports
  persist in UTC-Month SeekablePackShards under qs/data/stream_cas/dmarc/.
- **Tier-2 Spoof Events & Policy Readiness Scorer (DmarcStream,
  DmarcAlignmentAuditor):** DmarcStream (SCOPE_KIND account, auto-discovered by
  StreamRegistry) writes dmarc_report and dmarc_spoof_alert QsEvents into
  .pbl.gz daily ledgers via DayLedgerAdapter. DmarcAlignmentAuditor evaluates
  7-to-14-day alignment pass rates, flags spoofed source IPs and unauthorized
  header_from local-parts (billing@, admin@), and computes deterministic
  verdicts (HOLD_COLLECT, HOLD_FIX_ALIGNMENT, READY_QUARANTINE, READY_REJECT,
  ENFORCED_REJECT).
- **Human-Gated Squarespace DNS & Subdomain Isolation Runbook (DmarcCli):**
  Renders <= 80-column zero-backtick TextTable audit tables and human-gated DNS
  checklists guiding Squarespace transitions (p=none -> p=quarantine; pct=100
  for 1-2 weeks -> p=reject), auditing legacy GoDaddy imap/mail/pop/smtp
  secureserver[.]net CNAME pruning, and documenting dedicated notify.holst[.]ca
  subdomain isolation for future Cloud Run transactional mail.
- **Tracked vs. Gitignored Hygiene:** Track all mxy.qs.streams.dmarc modules,
  1:1 Test*.py mirrors, qs/Makefile dmarc-* targets, qs/.gitignore rules, and
  docs updates in Git; keep qs/data/raw/dmarc/, qs/data/stream_cas/dmarc/, and
  qs/data/stream/dmarc/ gitignored under qs/data/.

## Multi-LLM Provider Schema (Pre-Work for Cross-Provider Ingestion)

To unify Gemini conversations with Claude, ChatGPT, and Grok transcripts under
one conversational memory and quota architecture, mxy.qs stamps a validated
1-token lowercase provider attribute across Tier-2 and catalog layers:

* **Backward-Compatible Defaulting:** ProviderSpec validates gemini (default),
  claude, chatgpt, and grok. Legacy persisted Turn, Chat, and warm header-cache
  records lacking an explicit provider key hydrate cleanly as gemini, while
  ChatCatalogHeaderCache refreshes pre-provider cache entries automatically.
* **Catalog and Quota Filtering:** GeminiChatCatalog and QuotaWindowReporter
  support --provider filtering across list, bundle, and quota workflows, and
  QuotaReportFormatter renders a <= 80-column Provider Breakdown table.

## Epoch-Stamped Regenerable Layer-A Summaries and Pilot Waves

As Layer-A corpus extraction prompts evolve, summary.md sidecars carry explicit
provenance headers managed by LayerAEpochArchiver:

* **Epoch and Prompt Digest Headers:** CorpusBatchManifestBuilder and
  CorpusSprintPacker stamp integer layer_a_epoch (default 1) and 12-hex
  prompt_sha12 directives into generated meta-chat manifests and SPRINT batch
  prompts.
* **Non-Destructive Rename Archival:** Passing --reanalyze-below-epoch N
  inspects existing summary.md headers (treating headerless legacy summaries as
  epoch 0) and moves superseded files via collision-safe Path.rename into
  qs/data/analysis/{chat_id}/_legacy_archive/ before re-queuing, never calling
  shutil.rmtree.
* **Single-Chat Pilot Verification:** Passing --pilot (or running make -C qs
  pilot-chat) selects the single newest eligible chat in solo mode for fast
  end-to-end Layer-A and Layer-B verification with explicit workspace-relative
  stdout Output path receipts.

## Cumulative Multi-Turn Cost and Thinking Calibration

Evaluating AI Studio and OpenClaw API economics against flat-rate consumer and
professional subscriptions requires replaying full conversation state rather
than summing isolated turn deltas:

* **Chronological Prefix Replay:** CostCalibrator (with ApiThinkingCalibrator
  backward-compatible subclass shim) replays each deduplicated Chat oldest-first
  from Turn 1 before applying date filters, accumulating prior user prompts,
  prompt attachments, and visible assistant responses into cached_prefix_tokens
  plus current delta_input_tokens (clamped at the 1,048,576-token ceiling).
* **Tiered 200k Gemini API Pricing:** Per-turn input and output rates split at
  cumulative_input_tokens <= 200,000 (1.0x base rates: 2.00 USD/1M input, 12.00
  USD/1M output) versus cumulative_input_tokens > 200,000 (2.0x long-context
  rates: 4.00 USD/1M input, 24.00 USD/1M output).
* **Stateless vs Optimal KV-Cached OpenClaw Cost:** Stateless Uncached mode
  bills 100% of cumulative_input_tokens at the active tier rate. OpenClaw
  KV-Cached mode bills cached_prefix_tokens at a 75% discount (0.25x input rate)
  plus 4.50 USD per 1M token-hour cache storage across inter-turn idle gaps,
  automatically evicting the cache when storage exceeds re-send savings so
  KV-cached cost never exceeds uncached cost.
* **Stopwatch Hidden Reasoning Calibration:** Using 4-phase stopwatch marks
  (streamMs, ttftMs, and thought_duration_sec), CostCalibrator fits median
  output decode throughput (clamped to 35..140 tok/sec, 75 tok/sec fallback)
  and estimates hidden reasoning tokens alongside visible thinking_markdown,
  reporting Verified Visible-Token and Calibrated Thinking-Adjusted totals
  against 20 USD AI Pro and 99 / 199 USD AI Ultra tiers in QuotaReporter and
  DataService.
* **Ranked Per-Chat and Single-Chat Turn Cost Tables:** QuotaReporter (with
  QuotaWindowReporter shim) and QuotaReportFormatter extend qs_takeout.py quota
  with --by-chat and --top-chats N (default 20, wired to make -C qs quota-chats)
  rendering a <= 80-column, zero-backtick ranked per-chat AI Studio cost table
  (YYYY-MM-DD, 8-char chat_id, turns, peak context tokens, Optimal KV-Cached
  USD, Stateless Uncached USD, and compact title), plus --chat {selector}
  (supporting prefix match, @chat:id, comma-separated IDs, or latest while
  bypassing the default date cutoff) rendering Turn 1..N cumulative context,
  >200k tier markers, visible output plus calibrated thinking tokens, KV-Cached
  and Stateless USD, chat totals, and equivalent percentages of 20 USD AI Pro
  and 100 / 200 USD AI Ultra monthly plans.

## Compact Scope-Outcome Chat Title Auditing

ChatTitleAuditor enforces scannable, deterministic <= 48-character
'{scope}: {outcome}' titles across archived Gemini conversations:

* **Read-Only Multi-Signal Scope Resolution:** Cross-references read-only
  tasks/data/sprints JSON ledgers, workspace file paths emitted or inspected in
  turns, Layer-A analysis/{chat_id}/summary.md files, and Turn-1 prompts to
  assign lowercase workspace project slugs (such as gemx, todo, qs, hcip_sim,
  hcip) or TitleCase domain scopes (such as Tax, Legal, Ceramics, Travel).
* **Anomaly Detection and Provenance:** Flags verbose Code/{proj}: prefixes,
  mislabeled HCIP: Sprint titles, missing scopes, generic titles, and > 48-char
  strings. Running qs_takeout.py audit-titles --apply updates mirror chat.json,
  sharded intermediary chats/, days/ JSONL ledgers, index.json, and
  ChatCatalogHeaderCache atomically while appending previous_title provenance to
  Chat.title_history.

## Three-Source Turn Provenance, Four-Way Inspector, and Port 7704 Drilldown

Because Google Takeout, the GemX live-epoch per-turn serializer (gemx_live),
and GemX full-DOM harvest (gemx_harvest) observe distinct slices of a single
conversation turn, qs persists non-destructive per-source telemetry alongside
the union-merged canonical record and raw Markdown turn extractor:

* **Zero-Blob 3-Source Provenance Ledger:** ProvenanceStore (with
  TurnProvenanceStore shim) records per-turn snapshots across google_takeout,
  gemx_live, and gemx_harvest inside gitignored
  mirrors/{chat_id}/provenance/turns.json without duplicating multi-megabyte
  Markdown payloads. Each source slot stores timestamps, subsecond flags,
  prompt/thinking/response byte and token counts, 64-hex SHA-256 digests,
  thought_duration_sec, 4-phase stopwatch marks, attachment summaries, Takeout
  cell_sha256, bounded prior_revisions, and cleanliness flags.
* **Single-Chat 4-Way and Per-Turn Cost Inspector:** ChatInspector (with
  ChatFourWayInspector shim, invoked via qs_takeout.py inspect-chat
  {chat_id_or_latest} or make -C qs inspect-latest) aligns Turn 1..N across
  Google Takeout, GemX Live, GemX Harvest, and the Merged Canonical Record
  while attaching CostCalibrator per-turn KV-Cached and Stateless USD, >200k
  tier flags, chat cost_summary, and 20 / 100 / 200 USD subscription_shares
  within a <= 80-column zero-backtick report and JSON payload.
* **One-Command Raw Turn Markdown Stdout Extractor:** TurnExtractor (wired to
  qs_takeout.py turn {chat_id_or_latest} [turn_or_last] and make -C qs
  last-turn) resolves chats across all discovered accounts from UTF-8 mirror
  turns/{NNN}/{response,prompt,thinking}.md files first with hydrated Chat JSON
  fallback, printing raw CommonMark response Markdown to stdout and supporting
  --prompt, --thinking, --all-parts, --fence (wrapping output in a safe N+1
  backtick markdown fence), and -o/--output workspace-relative path receipts.
* **Port 7704 Overview, Per-Chat Costs, and Fail-Closed Loopback Root:**
  QsChatOverviewBuilder, QsPortalActionRunner, DataService, and WebServer
  expose root-gated /api/chats/overview, /api/quota/chats, and
  /api/chats/{chat_id}/inspect endpoints powering the HTML Chat Database
  Summary, Ranked Per-Chat AI Studio Cost tables, and 4-Way Per-Turn Drilldown
  in qs/web/chat_inspector.js. Running make -C qs web-local passes --local-root
  on 127.0.0.1:7704 while failing closed on non-loopback binds, Cloud Run
  variables, forwarded headers, or non-loopback Host headers.

## Out-of-Order Backfilling

Both Tier 2 (sharded chats/ plus days/ ledgers) and Tier 3 (VictoriaMetrics,
VictoriaLogs, PostgreSQL) are invariant to ingestion order. Ingesting a 2026
snapshot today and backfilling a 2024 archive tomorrow converges to the exact
same deterministic state.

## Clean 7-Command Noun/Verb CLI, 60-Service Takeout, Privacy Overlay, & Daily Timelines

To replace the growing 34-command flat CLI surface without breaking existing
callers or coupling concurrent stream development, qs introduces three cohesive
subpackages (mxy.qs.cli, mxy.qs.privacy, and mxy.qs.daily) plus generalized
Takeout catalog and unpacker modules under mxy.qs.takeout:

* **Clean 7-Command Noun/Verb Router (mxy.qs.cli):** QsCli (fronted by zero-CWD
  qs/bin/qs.py with qs/bin/qs_takeout.py reduced to a thin compatibility
  wrapper) exposes strictly 7 top-level commands in help: get, stream, daily,
  chat, memory, quota, and maint, delegated across StreamCmd, ChatCmd,
  MemoryQuotaCmd, and MaintCmd. Hidden legacy dispatch preserves backward
  compatibility for deprecated flat commands (including takeout get -> get
  takeout, legacy memory and quota flags, list, inspect-chat, pb, and dynamic
  host stream CLIs).
* **Dynamic Fault-Isolated Stream Discovery (StreamRegistry):** Scans
  mxy.qs.streams.* and mxy.qs.takeout.* via pkgutil.iter_modules and
  importlib.import_module to register concrete mxy.qs.Stream subclasses and
  companion CLIs (including bash, chrome, emacs, gchat, gemini, gmail, and vlc)
  with zero hardcoded stream lists and fault-isolated import error capture,
  allowing independently built stream plugins to slot in automatically.
* **60-Service Takeout Catalog, Guides, & Downloads Extractor:** TakeoutCatalog
  encodes all 60 Google Takeout services (including exact data-ids such as
  hangouts_chat -> Google Chat, gmail -> Mail, fitbit -> Google Health mapped
  canonically to stream health alongside distinct direct Fitbit device stream
  fitbit, my_activity -> My Activity, location_history -> Timeline, corto ->
  Gemini in Workspace, and gemini -> Gemini) across WMH priority tiers A..F.
  AcquisitionGuide renders concise or detailed (-V) checklists for qs get
  (including qs get chrome --run and qs get vlc), while TakeoutExtractor scans
  ~/Downloads/takeout-*.{tgz,tar.gz,zip} safely, preserves Google Chat
  {Groups,Users} metadata with CAS-deduplicated File-* attachments, deposits
  near-original Tier-1 manifests across recognized services, and prints <= 80-
  column per-service summaries.
* **Git-Isolated Read-Time Privacy Overlay:** SensitivityClassifier and
  PrivacyAuditor assign ordered tiers PUBLIC < PERSONAL < CONFIDENTIAL <
  SENSITIVE strictly at read time without mutating verbatim Tier-1 or Tier-2
  ledgers. Merges built-in scope defaults across all 27 Chrome profiles and
  accounts (sensitive@example.com, ryder, adult_sub, xweb, xweb2 -> SENSITIVE;
  anastasia, ccs, sunlife, vanguard -> CONFIDENTIAL; wade@hq.example.com,
  operator@example.com, primary, blockpower, peridot, and remaining historical
  Chrome profiles via DEFAULT_STREAM_TIERS['chrome'] -> PERSONAL) with optional
  user rules loaded from ~/.config/wmc/qs/privacy.json (outside Git, via
  Paths.privacyConfigPath). PrivacyAuditor powers qs maint audit-privacy to
  report unclassified scopes, media directories, and URL domains without
  leaking sensitive content.
* **Zero-CDN Per-Day Cross-Stream HTML Timelines:** DayTimelineLoader,
  DailyHtmlRenderer, and DailyTimelineCli dynamically read all streams under
  qs/data/stream/<stream>/<scope>/days/ via DayLedgerAdapter, gate events
  through SensitivityClassifier (defaulting safely to --max-tier personal), and
  atomically write standalone YYYY-MM-DD.html pages plus index.html under
  gitignored qs/data/daily/ with deterministic per-stream colors (including
  explicit colors for vlc #f97316, health #10b981, and nutrition #84cc16, plus
  HSL fallback for dynamic plugins), interactive filter toggles, dwell/duration
  badges, redacted-count banners, and Prev/Index/Next navigation.
* **Evaluated Options and Why Superseded (34-Command Flat CLI):** The earlier
  707-line flat qs_takeout.py subparser layout grew past 34 top-level commands
  as new streams and forensic tools were added, burying discoverability and
  creating merge contention on a single file. Replacing it with 7 noun/verb
  command families backed by dynamic StreamRegistry discovery eliminates
  top-level clutter and per-stream router edits while keeping legacy callers
  functional via QsCli.buildLegacyParser and QsCli.runLegacy.

## Orwellian Option 1B and Module-Only Subpackage Architecture

To keep deep modules concise, scannable, and free of circular import hazards
while sibling projects evolve independently, mxy.qs enforces PEP 549 and PEP
562 dynamic package exports paired with Orwellian Option 1B naming and
automated OrwStyleVerifier checks:

- **PEP 549 Submodule-Unwrapping Package Loaders:** Every leaf package (mxy.qs,
  mxy.qs.memory, mxy.qs.web, mxy.qs.takeout, mxy.qs.takeout.gemini, and the six
  gemini/* subpackages) binds workspace.PackageExports so package-level class
  attributes unwrap leaf class submodules cleanly while keeping child
  subpackages bound as module namespaces.
- **Five-to-Ten-File Subpackage Decomposition (CLEAN-QS):** Rather than keeping
  35+ Gemini classes in a single flat directory, mxy.qs.takeout.gemini is
  partitioned into six cohesive 5-to-7-class subpackages (model, store,
  catalog, digest, corpus, and quota). Same-package siblings import each other
  via relative imports (such as from .CostCalibrator import CostCalibrator),
  while cross-package references use strictly module-qualified imports.
- **Backward-Compatible Shims and Dual-Case Wrappers:** All 40 legacy root
  modules under mxy.qs.takeout.gemini (alongside shims in root, memory, web,
  and takeout) delegate to their canonical subpackage classes as lightweight
  subclass or alias shims, and every migrated class binds descriptor-preserving
  snake_case aliases alongside <= 18-char camelCase public methods.
- **CLI Cutover, project.json Opt-In, and Full AST Audit:** Both
  qs/bin/qs_web.py and qs/bin/qs_takeout.py use strictly module-only wmc
  imports and camelCase calls with all top-level functions <= 65 lines.
  qs/project.json enables style.module_imports and style.option_1b on port
  7704, backed by TestQsStyleAudit verifying subpackage file counts, PEP 549
  exports, relative versus module-only imports, Option 1B identifiers, 1:1
  Test*.py mirrors, PEP 420 namespace hygiene, and zero shutil.rmtree usage.
- **Tracked vs. Gitignored File Classification:** qs/project.json,
  qs/.gitignore, qs/Makefile, qs/requirements.txt, all canonical subpackage
  classes and compatibility shims under qs/lib/, qs/bin/{qs_web,qs_takeout}.py,
  qs/web/ assets, 1:1 Test*.py mirrors under qs/tests/, and qs/docs/
  specifications are Tracked in Git, whereas all personal Takeout archives, CAS
  gateways, Tier-2 stores, mirrors, provenance ledgers, memory stores, CLI
  output bundles, staged portal bundles under qs/data/, and Python bytecode
  caches remain Gitignored.
