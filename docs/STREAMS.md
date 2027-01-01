# Quantified Self (qs): Streams, Takeout Catalog, & Tier-2 Protobuf

- Updated: 2026-12-18
- Owner: Wade Holst, PhD
- Purpose: Authoritative catalog of host timeseries streams, all 60 Google
  Takeout services, sprint priority tiers, and Tier-1 to Tier-3 storage rules
  including Tier-2 varint length-delimited Protobuf framing.

## 1. Multi-Tier Event & Storage Architecture

Every personal data stream normalizes through three decoupled storage tiers:

- **Tier 0 -- Raw Upstream Sources:** Account-scoped Google Takeout exports
  under qs/data/account/{account}/{snapshot_id}/ and host-scoped local logs
  under symlinked qs/data/raw/host/{host}/ (supporting both v1 flat logs and
  v2 monthly YYYY-MM.jsonl[.gz] trees).
- **Tier 1 -- Close-to-Original (Zero-Redundancy Rebuild Ledger):** Decomposes
  cumulative upstream exports into content-addressed atomic units or seekable
  UTC-Month (and high-volume UTC-Day) multi-member gzip pack shards under
  qs/data/stream_cas/{stream}/ paired with v2 snapshot manifests or per-file
  watermarks, SHA-256 CasArchiveStore binary attachment symlinks, upstream
  mutation logging, and parity-gated deletion of raw monoliths.
- **Tier 2 -- Unified Stream Format (Event & Entity Store):** Monotonic
  cross-snapshot union-merged entity files (chats, threads, contacts, notes)
  and chronological daily event ledgers under
  qs/data/stream/{stream}/{scope}/days/{YYYY}/{YYYY-MM-DD}.{pbl.gz,pbl,jsonl},
  where scope is {account} for account-scoped streams and {host} for
  host-scoped streams. Supports instantaneous events (start_epoch_ms ==
  end_epoch_ms) and interval events (end_epoch_ms > start_epoch_ms), plus
  sub-email stimulus-response exchange pairs for Digital Twin training.
- **Tier 3 -- Canonical Format (Analytics & Digital Twin Databases):**
  Numerical and sensor series in VictoriaMetrics, verbatim logs in
  VictoriaLogs, and semantic embeddings plus entity graphs in PostgreSQL
  (pgvector).

## 2. Tier-2 Binary Protobuf Framing & Bidirectional CLI (mxy.qs.proto)

All Tier-2 daily timelines share the canonical 17-field QsEvent proto3 schema
implemented in mxy.qs.proto without requiring a host protoc binary:

- **Canonical QsEvent Fields:** 1 event_id, 2 stream, 3 event_kind, 4 account,
  5 actor, 6 int64 start_epoch_ms, 7 int64 end_epoch_ms, 8 entity_ref, 9 int32
  significance, 10 privacy_tier, 11 date_ymd, 12 title, 13 text_body,
  14 repeated string tags, 15 map metrics (string to double), 16 map attrs
  (string to string), and 17 payload_json (residual-only catch-all for
  unmodeled stream-specific fields, stripping already-lifted body text via a
  lossless __qs_body restore marker).
- **Varint Framing & Crash-Safe Recovery:** FrameCodec prefixes each serialized
  QsEvent payload with an unsigned LEB128 byte-length varint inside raw .pbl or
  multi-member RFC 1952 gzipped .pbl.gz files. Truncated varints, partial frame
  bodies, or interrupted trailing gzip members are detected deterministically
  and recovered atomically via recoverTail without data loss.
- **Dual-Read Daily Timelines:** DayLedgerAdapter (bound to Stream.dayLedger
  and IntermediaryStore) reads .pbl.gz first, then .pbl, then .jsonl (with
  optional cross-format union merge), counts unique dates across mixed formats,
  and prunes all format variants when a day becomes empty.
- **Bidirectional CLI, Verification, & Residual Audits:**
  - qs_takeout.py pb cat PATH [--format jsonl|textproto] [--limit N]
    [--recover-tail]: Stream binary frames to stdout as JSONL or textproto.
  - qs_takeout.py pb from-jsonl JSONL [-o OUT] [--stream SLUG] [-a ACCOUNT]
    [--raw] [--json]: Compile JSONL into .pbl.gz or .pbl with TextTable
    compression ratio and throughput stats.
  - qs_takeout.py pb verify [PATH] [--recover-tail] [--json] (or make -C qs
    pb-verify): Verify framing and protobuf decoding across one file or all
    .pbl/.pbl.gz ledgers under qs/data/stream/.
  - qs_takeout.py pb residuals [PATH] [--top N] [--json] (or make -C qs
    pb-residuals): Rank unmodeled payload_json catch-all keys by byte footprint
    to guide schema promotion in sweep sprints.

## Gmail Takeout Stream Pipeline (mxy.qs.takeout.gmail)

The Mail Takeout stream (QS-GMAIL-TKO, stream slug gmail) streams multi-GB
RFC 4155 mboxrd archives in O(1) RAM with zero raw monolith duplication:

- **Tier-1 Pack Shards & CAS Attachments:** MboxStreamer skips [Gmail]/Spam and
  [Gmail]/Trash by default; MimeExtractor deduplicates binary attachments
  >= 4 KB into CasArchiveStore with reversible X-WMC-CAS-* pointer headers;
  QuoteStripper strips strictly terminal quoted footers while preserving
  interleaved inline quotes; Tier1Store writes UTC-Month SeekablePackShard
  units under qs/data/stream_cas/gmail/ plus {stem}.manifest.json.gz, auto-
  deletes raw .mbox files after 100% SHA-256 parity verification, and streams
  approximate .mbox reconstruction in O(1) RAM.
- **Tier-2 Threads, 4-Tier Significance, & .pbl.gz QsEvents:** EmailClassifier
  scores messages across Tier S (authored_human, 100), Tier A
  (direct_human_inbound, 80), Tier B (transactional_record, 50), and Tier C
  (bulk_or_automated, 20) and builds sub-email exchange_units pairing inline
  quotes and parent replies via In-Reply-To / X-GM-THRID. ThreadStore persists
  union-merged thread JSON under qs/data/intermediary/gmail/{account}/threads/
  and canonical .pbl.gz QsEvent daily ledgers under days/.
- **Auto-Detection, CLI, & Make Targets:** ArchiveImporter auto-detects
  Takeout/Mail/*.mbox during import-downloads; operate directly via
  qs_takeout.py gmail {ingest,status,reconstruct,inspect-thread} or
  zero-variable make -C qs gmail-ingest, gmail-status, and gmail-reconstruct.

## Google Chat Takeout Stream Pipeline (mxy.qs.takeout.gchat)

The Google Chat Takeout stream (QS-GCHAT-TKO, stream slug gchat) streams
Takeout/Google Chat/Groups/{group_id}/{group_info.json,messages.json} in O(1)
RAM with adaptive per-contact Tier-1 slicing and heuristic DM stitching:

- **Adaptive UTC-Month & UTC-Day Tier-1 Slices:** ChatStreamer frames wrapped
  messages.json arrays in fixed UTF-8 chunks without json.load;
  AttachmentArchiver deduplicates exported media into CasArchiveStore relative
  symlinks routed through qs/data/archive; Tier1Store isolates each group under
  qs/data/stream_cas/gchat/groups/{group_slug}/ using immutable compressed
  UTC-Month pack shards by default and automatically promoting high-volume
  contacts or Spaces exceeding monthly (default 1,000) or daily (default 100)
  thresholds into immutable UTC-Day slices.
- **Cross-Takeout Mutation Ledger & Parity Cleanup:** Tier1Store tracks logical
  identities in logical_index.json and appends edits, explicit DELETED states,
  and snapshot-absent deletions non-destructively to upstream_mutations.jsonl,
  auto-deletes raw messages.json after 100% SHA-256 parity verification, and
  streams approximate messages.json reconstruction in O(1) RAM.
- **Duration-0 QsEvents & 90-Min DM Threader:** ThreadStitcher groups Space
  messages by native topic_id and stitches 1-to-1 or flat unthreaded DMs using
  a configurable 90-minute inactivity-gap heuristic. ThreadStore persists
  union-merged groups/, sharded threads/, index.json, and instantaneous
  per-message QsEvent records (start_epoch_ms == end_epoch_ms) onto .pbl.gz or
  .jsonl daily ledgers via Stream.dayLedger.
- **Auto-Detection, CLI, & Make Targets:** StreamRouter wires both Takeout/Mail
  and Takeout/Google Chat/ auto-detection into ArchiveImporter.importDownloads;
  operate directly via qs_takeout.py gchat
  {ingest,status,reconstruct,inspect-thread,mutations} or zero-variable make -C
  qs gchat-ingest, gchat-status, and gchat-reconstruct.

## Contacts Takeout Stream Pipeline (mxy.qs.takeout.contacts)

The Contacts Takeout stream (QS-TKO-CONTACTS and QS-CONTACTS-CAS, stream slug
contacts) streams multi-label Google Takeout Contacts vCard 3.0 and 4.0 trees
in O(1) RAM with CAS sidecar symlinks and a Tier-2 canonical PersonDirectory:

- **Hardened vCard 3.0/4.0 Parser (VcardParser):** Unfolds RFC 2426/6350 folded
  lines and quoted-printable soft breaks, decodes QUOTED-PRINTABLE (honoring
  CHARSET with UTF-8 fallback) and BASE64/B fields, treats 0-byte and blank
  .vcf files as valid empty streams, preserves 8-field semicolon-delimited ADR
  extras losslessly, tolerates empty grouped X-ABLabel lines without dropping
  fallback TYPE tokens, separates remote PHOTO URLs (http/https or VALUE=URI)
  into photo_urls without base64 decoding, and applies deterministic UTC
  snapshot fallback REV timestamps via snapshotRev when cards omit REV.
- **Per-Label Sidecar CAS Symlinks & Stem Linking (SidecarArchiver):**
  Discovers loose per-label .jpg/.jpeg/.png/.gif/.webp/.bmp sidecars, archives
  bytes into CasArchiveStore, verifies stored 0444 3-hex CAS blobs before
  atomically replacing raw files with relative POSIX symlinks routed through
  qs/data/archive (idempotent on already-linked symlinks), links SHA-256 refs
  to parsed contacts by normalized email, normalized FN, structured N, and
  Takeout (N) duplicate suffixes, and records orphan sidecars for lossless tree
  reconstruction.
- **Multi-Label Tier-1 Compaction & Tree Reconstruct (Tier1Store, TreeStore):**
  Compacts full Takeout/Contacts/{Label}/ trees (including space-containing
  labels and 0-byte .vcf files) into UTC-Month SeekablePackShard archives under
  qs/data/stream_cas/contacts/ with contacts.manifest.json.gz manifests
  recording per-label paths, 0-byte entries, and linked plus orphan sidecar
  SHA-256 refs, and restores full label directories, .vcf files, and CAS
  sidecars in O(1) RAM with --verify-only parity verification.
- **E.164 Merger & Tier-2 PersonDirectory (ContactMerger, PersonDirectory):**
  Normalizes emails and E.164 phones, merges sidecar SHA-256 photo refs (with
  deduplicated multi-label provenance), remote photo_urls, 8-field ADR records,
  multi-label memberships, and REV timestamps (preferring explicit vcard REV
  over fallback), and persists atomic persons.json, directory_index.json
  (emails, E.164 phones, UIDs, names, and labels), index.json (with
  sidecar_photo_count, photo_url_count, and label_count), and dated .pbl.gz
  QsEvent milestones under qs/data/stream/contacts/{account}/.
- **Auto-Detection, CLI, Make Targets, & Fixtures:** StreamRouter auto-detects
  Takeout/Contacts trees alongside Gmail and Google Chat; operate via
  qs contacts {ingest,stats,lookup,search,reconstruct [--output-dir DIR]
  [--verify-only]} or zero-variable make -C qs contacts-ingest, contacts-stats,
  contacts-search-%, and contacts-reconstruct. Tracked anonymized prototype
  fixtures under qs/tests/fixtures/takeout/contacts/ exercise real multi-label
  trees inside isolated TemporaryDirectory test roots without mutating tracked
  files.

## My Activity Multi-Product Stream Pipeline (mxy.qs.takeout.myactivity)

The My Activity Takeout stream (QS-TKO-MYACT, stream slug gactivity, scope kind
account, ACTIVE) streams all non-Gemini Google Takeout My Activity product
subdirectories under Takeout/My Activity/<Product>/ in O(1) RAM with per-product
Tier-1 pack shards, CAS sidecar symlinks, and 1.5-second HTML/JSON twin
deduplication:

- **Product Discovery & Gemini Exclusion (ProductSubdirScanner):** Scans
  Takeout/My Activity/<Product>/ folders across account snapshots, explicitly
  excluding Gemini Apps (owned exclusively by mxy.qs.takeout.gemini.store.
  GeminiStream). Normalizes arbitrary and localized folder names into
  deterministic ASCII slugs via slugFor, prefers MyActivity.json over
  MyActivity.html when both coexist (retaining secondary_path for parity-gated
  cleanup), and filters non-hidden loose media sidecars.
- **Timestamp Parsing & 1.5s Twin Engine (ActivityNormalizer):** Parses
  ISO-8601 UTC millisecond JSON timestamps and localized Takeout HTML
  timestamps into canonical UTC epoch fields, splits leading Takeout action
  verbs from subjects, extracts primary URLs and domains, and collapses
  HTML/JSON twins within 1.5 seconds (upgrading HTML 1-second timestamps to
  JSON millisecond precision while union-merging URLs, subtitles, products,
  snapshots, and sidecar references).
- **Loose Sidecar CAS Symlinks (SidecarArchiver):** Archives loose non-core
  media files inside My Activity/<Product>/ into CasArchiveStore as verified
  0444 3-hex blobs replaced on disk by relative POSIX symlinks routed through
  qs/data/archive (honoring dry_run and skipping already-linked symlinks).
- **Per-Product Tier-1 Pack Shards & Parity Pruning (Tier1Store):** Streams
  MyActivity.json via takeout.JsonReader.iterFile and MyActivity.html via
  takeout.HtmlReader.iterHtmlFile in bounded 256-cell batches into per-product
  tier1.AtomicUnitStore (SeekablePackShard) stores under
  qs/data/stream_cas/gactivity/<product_slug>/ with tier1.MutationDetector and
  v2 tier1.SnapshotManifestStore manifests. Enforces 100% count and SHA-256
  parity before pruning verified raw monoliths (and secondary HTML twins) and
  delegates O(1)-RAM verification and rebuilds to tier1.TakeoutReconstructor.
- **Tier-2 QsEvent Ledgers & CLI (TimelineStore, MyActivityStream,
  MyActivityCli):** Projects deduplicated records into zero-residual 25-field
  QsEvent .pbl.gz (or .jsonl) daily ledgers under
  qs/data/stream/gactivity/<account>/days/ via proto.DayLedgerAdapter plus
  atomic index.json rollups (products, top_verbs, top_domains, twin_stats).
  Auto-discovered by StreamRegistry and auto-routed by StreamRouter during
  qs get takeout; operate via qs gactivity
  {ingest,stats,products,search,reconstruct} or zero-variable make -C qs
  myactivity-ingest, myactivity-stats, myactivity-products,
  myactivity-search-%, and myactivity-reconstruct.

## Named-Terminal Bash History Stream (mxy.qs.streams.bash)

The Per-Host MetaQS Bash History stream (stream slug bash, scope kind host)
ingests both legacy v1 metaqs.sh logs (<host>/bash/<shell>.log[.gz]) and
MetaQS v2 monthly JSONL logs (<host>/bash/<shell>/YYYY-MM.jsonl[.gz]) under
qs/data/raw/host/ into host-scoped Tier-2 ledgers under
qs/data/stream/bash/<host>/:

- **Standalone Zero-Dependency v2 Collector (qs/lib/bash/metaqs.sh):** Uses
  native Bash EPOCHREALTIME, DEBUG preexec trap, and PROMPT_COMMAND with zero
  external subprocesses to emit monthly JSONL lines carrying v=2, ts, iso
  (local numeric UTC offset), host, shell, user, pid, rc, dur_ms, pwd, cmd,
  inside_emacs, and ssh, plus session_start/session_end records and optional
  prior-month gzip compression (METAQS_GZIP_PRIOR_MONTHS).
- **Dual v1/v2 Parsing, Redaction, & OO Base Classes:** HistoryParser streams
  both v1 0x0c records (with '# HOST: ...' headers and multiline stitching) and
  v2 JSONL records in O(1) RAM with pre-hash SecretRedactor scrubbing and
  EOF-safe binary cursors. Tier1Store (BaseTier1Store), TimelineStore
  (BaseTimelineStore), BashStream (HostStream), and BashCli (BaseStreamCli)
  partition Tier-2 .pbl.gz/.jsonl ledgers strictly per host with zero Gmail
  account fallback, lifting dur_ms, cwd, inside_emacs, ssh, session_pid, and
  format_kind into QsEvent.attrs (zero residual payload_json).
- **CLI & Make Targets:** Operate via qs_takeout.py bash {ingest,stats,search}
  with --host, --shell, and --tz (default America/Edmonton) or zero-variable
  make -C qs bash-ingest, bash-ingest-%, bash-stats, and bash-search-%.

## Emacs Buffer-Switch and Command Dwell Stream (mxy.qs.streams.emacs)

The Per-Host MetaQS Emacs Buffer-Switch stream (stream slug emacs, scope kind
host) ingests both legacy v1 metaqs.el logs (<host>/emacs.log[.gz]) and MetaQS
v2 monthly JSONL logs (<host>/emacs/YYYY-MM.jsonl[.gz]) under qs/data/raw/host/
into host-scoped Tier-2 ledgers under qs/data/stream/emacs/<host>/:

- **Standalone Zero-Dependency v2 Collector (qs/lib/emacs/metaqs.el):** Hooks
  window-buffer-change-functions, after-focus-change-function (focus_out and
  focus_in blur), idle timers (idle_start and idle_end), buffer-chars-modified-
  tick deltas (edit_ticks), org-heading-components, and TRAMP file parsing to
  append monthly YYYY-MM.jsonl records with zero external dependencies.
- **Dual v1/v2 Parsing, Focus-Blur Dwell, & OO Base Classes:** EmacsLogReader
  and BufferScrubber scrub sensitive buffers, paths, cwds, and TRAMP passwords
  pre-hash. DwellSynthesizer closes active focus intervals cleanly on focus_out
  and idle_start, resumes on focus_in and idle_end, folds edit_ticks, and
  preserves org_heading and tramp_* metadata strictly per host. Tier1Store
  (BaseTier1Store), TimelineStore (BaseTimelineStore), EmacsStream (HostStream),
  and EmacsCli (BaseStreamCli) partition Tier-2 .pbl.gz ledgers under
  qs/data/stream/emacs/<host>/ with zero Gmail account fallback and zero
  residual payload_json.
- **CLI & Make Targets:** Operate via qs_takeout.py emacs {ingest,stats,search}
  with --host, --tz, --idle-cap, --day-format, and --json or zero-variable
  make -C qs emacs-ingest, emacs-ingest-%, emacs-stats, and emacs-search-%.

## Multi-Profile Chrome Form-Feed History Stream (mxy.qs.streams.chrome)

The Multi-Profile Chrome History stream (stream slug chrome, scope kind host,
ACTIVE) ingests WMH qchrome form-feed history dumps across all 27 symlinked
profile subdirectories under qs/data/raw/chrome/<profile>/ into per-profile
Tier-2 daily ledgers under qs/data/stream/chrome/<profile>/:

- **Wire Format & Discovery (HistoryReader):** Follows symlinks across all
  profile subdirectories under qs/data/raw/chrome/, ignoring top-level README
  files and 0-byte dumps. Parses 3-field ASCII form-feed (0x0c) lines
  (<YYYYMMDDTHHMMSS.mmmZ><0x0c><url><0x0c><page_title>) directly into explicit
  UTC millisecond timestamps.
- **Scrubbing, Overlap Dedup, & OAuth Collapsing (UrlScrubber, DwellStitcher):**
  UrlScrubber strips Google auth/session parameters (rapt, rart, TL, sidt,
  osidt, dsh, token, access_token, id_token, code, state, sig) case-
  insensitively while preserving search queries (q, query, p, search_query).
  Consecutive overlapping 90-day dumps deduplicate idempotently by
  (profile, utc_ms, scrubbed_url), and sub-second (<= 1000ms) accounts.google.com
  auth redirect chains (ServiceLogin -> InteractiveLogin -> signin/challenge ->
  SetOSID -> SetSID) collapse into one clean navigation event recording
  auth_hops_collapsed.
- **Tier-1 File Watermarks, Privacy, & CLI (Tier1Store, ChromeStream,
  ChromeCli):** Immutable log-*.txt files are watermarked by
  (rel_path, size_bytes, mtime_ns, sha256) in
  qs/data/stream_cas/chrome/watermarks.json. SensitivityClassifier defaults
  classify primary, blockpower, and remaining historical Chrome profiles as
  PERSONAL, {ccs, anastasia, sunlife, vanguard} as CONFIDENTIAL, and
  {ryder, adult_sub, xweb, xweb2} as SENSITIVE. Operate via qs get chrome
  [--run], qs stream {build,stats,search} chrome, or make -C qs
  chrome-{ingest,stats,search-%}. See qs/docs/CHROME.md for full details.

## Local VLC Media Playback Stream (mxy.qs.streams.vlc)

The Local VLC Playback stream (stream slug vlc, scope kind host, ACTIVE)
ingests WMH Python VLC wrapper logs (vlc.log and vlc.log.gz) from
qs/data/raw/vlc/ (following symlinks) into Tier-1 pack shards under
qs/data/stream_cas/vlc/ and Tier-2 daily ledgers under
qs/data/stream/vlc/<host>/:

- **Dual-Era Parsing & Session Synthesis (VlcLogReader, PlaybackSynthesizer):**
  Streams vlc.log envelopes with explicit UTC (Z) and pre-cutoff local
  timestamp conversion, decodes file:/// URLs, synthesizes vlc_watch_session
  intervals and vlc_action point events per PID, and persists zero-residual
  QsEvents via TimelineStore.
- **StreamRegistry, Daily Timeline, & CLI Wiring:** Dynamically discovered by
  StreamRegistry with explicit color #f97316 in DailyHtmlRenderer. Operate via
  qs get vlc, qs stream {build,stats,search} vlc, qs/bin/qs_vlc.py, or
  zero-variable make -C qs vlc-ingest, vlc-stats, and vlc-search-%. See
  qs/docs/VLC.md for full details.

## Host Telemetry Episode Stream (mxy.qs.streams.hostmon)

The Host Telemetry Episode stream (stream slug hostmon, scope kind host,
ACTIVE) ingests distilled hostmon episode JSONL files with zero cross-project
imports of mxy.node into Tier-1 pack shards under
qs/data/stream_cas/hostmon/ and per-host Tier-2 daily ledgers under
qs/data/stream/hostmon/<host>/:

- **Decoupled Source Discovery & Parsing (EpisodeReader):** Resolves explicit
  paths, WMC_HOSTMON_EPISODES_DIR, qs/data/raw/hostmon/, or sibling
  node/data/episodes/<host>/<YYYY-MM>/episodes.jsonl[.gz] symlink-safely
  without creating directories. Parses all five episode kinds (app_focus,
  hid_idle, net_context, compute_burst, and security_listener_change) with
  byte-offset resume, host inference, SHA-256 content digests, and
  HostLayout.resolveZone timestamps.
- **Tier-1 Shards & Zero-Residual Tier-2 Ledgers (Tier1Store, TimelineStore):**
  Tier1Store (BaseTier1Store) stores deduplicated episodes in UTC-Month
  SeekablePackShards with host-isolated watermarks and prefix-hash rotation
  detection. TimelineStore (BaseTimelineStore) projects episodes into canonical
  17-field QsEvents (.pbl.gz and .jsonl via FMT_BOTH) with zero residual
  payload_json keys, searchable text_body summaries, and atomic index.json
  rollups (by_kind, top_apps, security_events, total_duration_sec).
- **StreamRegistry, Daily Timeline, & CLI Wiring (HostmonStream, HostmonCli):**
  Dynamically discovered by StreamRegistry as a host-scoped HostStream plugin
  with distinct color #0369a1 in DailyHtmlRenderer. Operate via qs stream
  {list,build,stats,search} hostmon, qs/bin/qs_hostmon.py, or zero-variable
  make -C qs hostmon-ingest, hostmon-ingest-%, hostmon-stats, and
  hostmon-search-%.

## DMARC Aggregate Report Stream (mxy.qs.streams.dmarc)

The DMARC Aggregate Report stream (QS-DMARC-AUDIT, stream slug dmarc, scope
kind account, ACTIVE) ingests RFC 7489 rua aggregate digests arriving for
holst[.]ca and sibling domains (such as metaxy[.]org) into CasArchiveStore,
Tier-1 pack shards under qs/data/stream_cas/dmarc/, and Tier-2 daily ledgers
under qs/data/stream/dmarc/<account>/:

- **Bounded RFC 7489 Parser (DmarcXmlParser):** Unpacks .xml, .xml.gz/.gz, and
  .zip containers under a hard 10 MiB decompression cap (blocking gzip and zip
  bombs) and rejects DOCTYPE/ENTITY declarations pre-parse (blocking XXE).
  Extracts report_metadata, policy_published, and per-IP SPF/DKIM/disposition
  rows with canonical (org_name, report_id, domain) deduplication keys.
- **CAS Attachment Dedup & Tier-1 Shards (DmarcReportArchiver):** Archives raw
  attachments into CasArchiveStore via storeBytes with zero duplicate blobs,
  extracts attachments from local .xml/.xml.gz/.zip/.eml/.mbox sources or an
  injected read-only IMAP seam, filters by parameterized domains, and persists
  deduplicated reports in UTC-Month SeekablePackShards with atomic watermarks.
- **Tier-2 Events & Readiness Auditor (DmarcStream, DmarcAlignmentAuditor):**
  DmarcStream emits dmarc_report and dmarc_spoof_alert QsEvents into .pbl.gz
  daily ledgers plus index.json. DmarcAlignmentAuditor flags unaligned IPs and
  unauthorized header_from addresses (such as billing@ or admin@) over 7-to-14
  day windows and scores staged verdicts (HOLD_COLLECT, HOLD_FIX_ALIGNMENT,
  READY_QUARANTINE, READY_REJECT, ENFORCED_REJECT).
- **Human-Gated DNS Enforcement Runbook & CLI (DmarcCli):** Operate via qs
  dmarc {ingest,audit,stats} or zero-variable make -C qs dmarc-audit,
  dmarc-ingest, and dmarc-stats. Advance Squarespace DNS strictly after clean
  audits: p=none (>= 7d) -> p=quarantine; pct=100 (1-2 weeks) -> p=reject;
  prune legacy GoDaddy imap/mail/pop/smtp secureserver[.]net CNAMEs; and
  isolate future Cloud Run transactional mail under notify.holst[.]ca.

## Nutrition Stream & MetaNutri Bridge Roadmap (Planned)

The planned Nutrition stream (stream slug nutrition, scope kind account,
PLANNED, daily timeline color #84cc16) bridges personal food intake logs and
recipes from metanutri into QS Tier-2 daily ledgers under
qs/data/stream/nutrition/{account}/days/ and Tier-3 analytics:

- **USDA FoodData Central Gram-Weighted Decomposition:** Maps every logged food
  item and recipe ingredient by exact gram weight against USDA FoodData Central
  (Foundation Foods, SR Legacy, and Branded Foods) tables to compute per-meal
  and daily totals across macro-nutrients (energy kcal, protein, carbohydrates,
  dietary fiber, total fat, saturated/monounsaturated/polyunsaturated and
  omega-3/omega-6 fatty acids) and micro-nutrients (vitamins A, B1..B12, C, D,
  E, K, choline, and minerals calcium, iron, magnesium, phosphorus, potassium,
  sodium, zinc, copper, manganese, selenium).
- **Min/Max DRI Bounds Graphing (EAR, RDA/AI, & UL):** Evaluates daily and
  rolling 7-day/30-day nutrient totals against age- and sex-calibrated National
  Academies Dietary Reference Intakes (DRI), plotting each nutrient on a
  normalized band chart with lower sufficiency bounds (EAR Estimated Average
  Requirement and RDA Recommended Dietary Allowance or AI Adequate Intake) and
  upper safety ceilings (UL Tolerable Upper Intake Level) to highlight chronic
  deficiencies and upper-limit excursions.
- **Tier-2 QsEvent & Tier-3 Projection Plan:** Meal entries emit nutrition_meal
  QsEvents storing meal label, gram mass, and USDA FDC IDs in attrs plus key
  macro/micro metrics in metrics (zero residual payload_json), while daily
  nutrient rollups project into VictoriaMetrics time-series and standalone
  zero-CDN SVG DRI bounds charts linked from qs daily timelines.

## 3. Canonical Stream Roadmap (Scope, Tier-0/1/2 Paths, & Collectors)

All canonical QS streams follow unified paths via mxy.qs.Paths: Tier-1
content-addressed shards at qs/data/stream_cas/{stream}/ and Tier-2 daily
ledgers at qs/data/stream/{stream}/{scope}/days/{YYYY}/{YYYY-MM-DD}.pbl.gz
(where scope is {account} for account streams and {host} or {profile} for local
host/browser streams):

- **amazon (account):** Amazon order/digital CSV/JSON takeout exports
  (Tier-0: qs/data/account/{account}/amazon/; Tier-2:
  qs/data/stream/amazon/{account}/).
- **bash (host, ACTIVE):** Per-host named-terminal Bash history via tracked
  qs/lib/bash/metaqs.sh v2 JSONL collector and v1 0x0c logs (Tier-0:
  qs/data/raw/host/{host}/bash/; Tier-2: qs/data/stream/bash/{host}/).
- **books (account):** Reading history, Kindle/Audible/Goodreads exports
  (Tier-0: qs/data/account/{account}/books/; Tier-2:
  qs/data/stream/books/{account}/).
- **chrome (host, ACTIVE):** Multi-profile qchrome form-feed history logs
  across 27 symlinked profiles with OAuth collapsing (Tier-0:
  qs/data/raw/chrome/{profile}/log-*.txt; Tier-2:
  qs/data/stream/chrome/{profile}/).
- **emacs (host, ACTIVE):** Per-host Emacs buffer-switch, focus-blur dwell,
  and edit-tick telemetry via tracked qs/lib/emacs/metaqs.el v2 JSONL
  collector and v1 0x0c logs (Tier-0: qs/data/raw/host/{host}/emacs*; Tier-2:
  qs/data/stream/emacs/{host}/).
- **fitbit (account):** Direct legacy Fitbit device archives (CSV/JSON sleep,
  heart-rate, and step exports; Tier-0:
  qs/data/account/{account}/{snap}/Takeout/Fitbit/; Tier-2:
  qs/data/stream/fitbit/{account}/). Kept distinct from Google Takeout health.
- **gactivity (account):** Cross-product Google Takeout My Activity logs
  outside Gemini (Search, Android, Maps, Discover; Tier-0:
  Takeout/My Activity/; Tier-2: qs/data/stream/gactivity/{account}/).
- **gchat (account, ACTIVE):** Google Chat Spaces and 90-minute heuristic DM
  threads (Tier-0: Takeout/Google Chat/; Tier-2:
  qs/data/stream/gchat/{account}/).
- **gemini (account, ACTIVE):** Canonical slug gemini (migrated from legacy
  gemini_apps) for Gemini, Claude, ChatGPT, and Grok chats, mirrors, and
  quotas (Tier-0: Takeout/My Activity/Gemini Apps/; Tier-2:
  qs/data/stream/gemini/{account}/).
- **gmail (account, ACTIVE):** O(1)-RAM Gmail .mbox threads, CAS attachments,
  and sub-email Digital Twin pairs (Tier-0: Takeout/Mail/; Tier-2:
  qs/data/stream/gmail/{account}/).
- **health (account):** Google Takeout Google Health service (data-id=fitbit;
  activity, exercise, sleep, and heart rate; Tier-0:
  qs/data/account/{account}/{snap}/Takeout/Google Health/; Tier-2:
  qs/data/stream/health/{account}/). Kept distinct from direct fitbit exports.
- **hostmon (host, ACTIVE):** Distilled hostmon episode JSONL telemetry
  covering app_focus, hid_idle, net_context, compute_burst, and
  security_listener_change (Tier-0: qs/data/raw/hostmon/ or sibling
  node/data/episodes/{host}/{YYYY-MM}/episodes.jsonl; Tier-1:
  qs/data/stream_cas/hostmon/; Tier-2: qs/data/stream/hostmon/{host}/).
- **location (account):** Google Timeline semantic visits, routes, and raw
  GPS records (Tier-0: Takeout/Location History/; Tier-2:
  qs/data/stream/location/{account}/).
- **netflix (account):** Netflix viewing history CSV exports (Tier-0:
  qs/data/account/{account}/netflix/; Tier-2:
  qs/data/stream/netflix/{account}/).
- **nutrition (account, PLANNED):** USDA gram-weighted macro/micro-nutrient
  logs and min/max DRI bounds graphing via the metanutri bridge (Tier-2:
  qs/data/stream/nutrition/{account}/).
- **org (host):** Daily per-topic Emacs Org-mode journals, clock tables, and
  task state transitions (Tier-0: qs/data/raw/host/{host}/org/; Tier-2:
  qs/data/stream/org/{host}/).
- **phone (account):** Call logs, SMS/MMS, and Google Fi / Voice metadata
  (Tier-0: Takeout/Voice/ and Android exports; Tier-2:
  qs/data/stream/phone/{account}/).
- **pixel_watch (account):** Direct Pixel Watch / Wear OS sensor telemetry
  paired alongside Takeout health (Tier-2:
  qs/data/stream/pixel_watch/{account}/).
- **vlc (host, ACTIVE):** Timestamped VLC media playback sessions and actions
  via vlc.log[.gz] (Tier-0: qs/data/raw/vlc/; Tier-2:
  qs/data/stream/vlc/{host}/).
- **youtube (account):** YouTube and YouTube Music watch and search history
  (Tier-0: Takeout/YouTube and YouTube Music/; Tier-2:
  qs/data/stream/youtube/{account}/).

### Google Health vs. Direct Fitbit Separation Rationale

Google Takeout exports Google Health under checkbox data-id=fitbit, which maps
canonically to stream health across TakeoutCatalog, AcquisitionGuide,
TakeoutExtractor, and DailyHtmlRenderer (with legacy lookup alias fit retained
in TakeoutCatalog._STREAM_ALIASES). Direct Fitbit device archives remain under
stream fitbit, and direct Wear OS exports remain under pixel_watch, keeping
Tier-1 parsers decoupled across export schemas while letting Tier-3 analytics
reconcile overlapping transition days explicitly.

## Takeout Catalog, Privacy Overlay, & Daily HTML Timelines

- **Programmatic 60-Service Catalog & Acquisition Guides:** mxy.qs.takeout
  encodes all 60 Google Takeout services and priority tiers A..F in
  TakeoutCatalog (with data-id=fitbit -> Google Health mapped canonically to
  stream health alongside distinct legacy device stream fitbit). Operators
  print concise or detailed (-V) export checklists via qs get <stream>... [-V],
  optionally invoke qchrome history all via qs get chrome --run, view the
  catalog via qs get catalog, and unpack ~/Downloads/takeout-*.{tgz,tar.gz,zip}
  across all recognized services via qs get takeout (TakeoutExtractor).
- **Dynamic Stream Plugin Discovery:** mxy.qs.cli.StreamRegistry discovers
  concrete mxy.qs.Stream subclasses dynamically across mxy.qs.streams.* and
  mxy.qs.takeout.* (including bash, chrome, emacs, food, gchat, gemini, gmail,
  hostmon, and vlc) so qs stream {build,stats,search,list} automatically picks
  up stream plugins without hardcoded registration edits.
- **Read-Time Privacy Overlay & Daily Timelines:** mxy.qs.privacy
  (SensitivityClassifier, PrivacyAuditor) gates events across PUBLIC < PERSONAL
  < CONFIDENTIAL < SENSITIVE using built-in scope defaults (including all 27
  Chrome profiles: primary, blockpower, and remaining historical profiles as
  PERSONAL; ccs, anastasia, sunlife, vanguard as CONFIDENTIAL; ryder, adult_sub,
  xweb, xweb2 as SENSITIVE) plus optional git-isolated rules at
  ~/.config/wmc/qs/privacy.json without mutating Tier-1 or Tier-2 data.
  mxy.qs.daily (qs daily) compiles chronological, color-coded HTML timelines
  (with explicit palette colors for vlc, health, nutrition, and hostmon #0369a1)
  under gitignored qs/data/daily/YYYY-MM-DD.html and index.html defaulting
  safely to --max-tier personal.

## 4. Complete Google Takeout Service Catalog (60 Services)

- **Access Log Activity:** Collection of account activity logs.
- **Alerts:** User Google Alerts subscriptions.
- **Android Device Configuration Service:** Android device attributes,
  performance data, software versions, and account identifiers.
- **Android Studio:** General usage data about interactions with Android Studio
  services and integrated tools.
- **Arts & Culture:** Favorites and galleries created on Google Arts & Culture.
- **Blogger:** Blogger blogs, including posts, pages, comments, videos,
  settings, and Blogger profile.
- **Calendar:** Calendar data in iCalendar format.
- **Chrome:** Bookmarks, history, and other settings from Chrome.
- **Classroom:** Classroom classes, posts, submissions, and rosters.
- **Contacts:** Contacts and contact photos added directly or saved from
  interactions across Google products like Gmail.
- **Discover:** Follows, likes, and not-interested settings saved by Discover.
- **Drive:** Owned files stored in My Drive and Computers.
- **Flow:** Images and videos from Google Flow.
- **Gemini:** Gemini data including Gems, Skills, and Scheduled Actions.
- **Gemini in Workspace:** Content stored in Gemini in Workspace.
- **Google Account:** Data about registration and account activity.
- **Google Business Profile:** Data related to business profiles.
- **Google Chat:** Users, groups, conversation history, and attachments from
  Google Chat.
- **Google Cloud Search:** Content metadata ingested in Cloud Search indexing
  flows and user search activity data.
- **Google Developers:** Developer Profile records and associated activity.
- **Google Earth:** Projects, folders, features, and media in Earth Projects.
- **Google Feedback:** Feedback reports submitted across Google products.
- **Google Fi Wireless:** Google Fi phone number, call logs, and voicemails.
- **Google Finance:** Stock portfolios, watchlists, and Finance threads.
- **Google Health:** Google Health data including activity, exercise, sleep,
  and heart rate.
- **Google Help Communities:** Ask and reply contributions to Google Help
  Communities including text and images posted.
- **Google Meet:** Conference data stored in Google Meet.
- **Google Pay:** Data from using Google Pay.
- **Google Photos:** Photos and videos from Google Photos plus JSON metadata.
- **Google Play Games Services:** Achievements, scores, followed players, and
  game activity.
- **Google Play Movies & TV:** Preferences, services, watchlist, and ratings.
- **Google Play Store:** App installs, ratings, and orders.
- **Google Product Surveys:** Responses to in-product surveys.
- **Google Shopping:** Google Shopping reviews.
- **Google Store:** Google Store purchases, subscriptions, and product reviews.
- **Google Wallet:** Event tickets, boarding passes, transit cards, and wallet
  transactions and receipts.
- **Google Workspace Marketplace:** Metadata describing published Workspace
  Marketplace applications.
- **Groups:** Usage data for Google Groups and owned Google Groups.
- **Home App:** Device, room, home, and history data from the Home App.
- **Keep:** Notes and media attachments stored in Google Keep.
- **Mail:** Gmail messages and attachments in MBOX format plus JSON settings.
- **Maps:** Preferences and personal places in Maps.
- **My Activity:** Cross-product activity records with image and audio files.
- **My Maps:** Maps, layers, features, and media stored in My Maps.
- **Nest:** Nest device and service data including Nestcam video history.
- **News:** Magazines, categories, and sources of interest.
- **NotebookLM:** Notebooks, sources, and generated content from NotebookLM.
- **Phone Audio:** Phone audio recordings and transcriptions.
- **Pixel:** Usage and diagnostic data from eligible Pixel portfolio devices.
- **Profile:** Settings and images from Google profile.
- **Purchases & Reservations:** Purchases and reservations extracted across
  Search, Maps, and Assistant.
- **Saved:** Saved link, image, place, and web-page collections from Search
  and Maps.
- **Search Contributions:** Ratings, reviews, comments, and Search edits.
- **Search Notifications:** Notification configurations and topic follows.
- **Street View:** Images and videos uploaded to Google Street View.
- **Tasks:** Open and completed tasks data.
- **Tenor:** Profile, packs, and uploads from Tenor.
- **Timeline:** Location Timeline settings, semantic visits, and routes.
- **Voice:** Google Voice call history, SMS/MMS messages, voicemails, and
  linked numbers.
- **YouTube and YouTube Music:** Watch and search history, videos, comments,
  and created content across YouTube and YouTube Music.

## 5. Usage Categorization & Sprint Registration Matrix

### A. Metadata -- Always Useful (7 Active Stream Sprints)

- Access Log Activity (QS-TKO-ACCESS)
- Android Device Configuration Service (QS-TKO-ANDROID)
- Android Studio (QS-TKO-ASTUDIO)
- Google Account (QS-TKO-ACCOUNT)
- My Activity (QS-T1-ATOMIC and QS-TKO-MYACT)
- Pixel (QS-TKO-PIXEL)
- Timeline (QS-TKO-TIMELINE)

### B. Use Daily (15 Active Stream Sprints)

- Chrome (QS-TKO-CHROME)
- Drive (QS-TKO-DRIVE)
- Gemini -- Gems, Skills, and Scheduled Actions (QS-TKO-GEMINI)
- Gemini in Workspace (QS-TKO-GEMWKSP)
- Google Chat (QS-GCHAT-TKO)
- Google Fi Wireless (QS-TKO-FI)
- Google Health (QS-TKO-HEALTH)
- Google Meet (QS-TKO-MEET)
- Google Photos (QS-TKO-PHOTOS)
- Groups (QS-TKO-GROUPS)
- Keep (QS-TKO-KEEP)
- Mail (QS-GMAIL-TKO)
- Maps (QS-TKO-MAPS)
- Voice (QS-TKO-VOICE)
- YouTube and YouTube Music (QS-TKO-YOUTUBE)

### C. Use Enough to Be Useful (4 Active Stream Sprints)

- Contacts (QS-TKO-CONTACTS)
- Google Finance (QS-TKO-FINANCE)
- Google Play Movies & TV (QS-TKO-MOVIES)
- Saved (QS-TKO-SAVED)

### D. Use Sparingly (Deferred -- No Active Sprint Yet)

- Alerts (low-volume subscription metadata)
- Calendar
- Google Earth
- Google Play Store
- Google Store

### E. Need to Start Using (Future Adoption Watchlist)

- Flow
- Google Business Profile
- Google Developers
- Google Pay
- Google Wallet
- Home App
- My Maps
- Nest
- News
- NotebookLM
- Phone Audio
- Tasks

### F. Do Not Use (Excluded From Ingestion)

- Arts & Culture
- Blogger
- Classroom
- Discover
- Google Cloud Search
- Google Feedback
- Google Help Communities
- Google Play Games Services
- Google Product Surveys
- Google Shopping
- Google Workspace Marketplace
- Profile
- Purchases & Reservations
- Search Contributions
- Search Notifications
- Street View
- Tenor
