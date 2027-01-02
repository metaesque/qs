# qs CLI & Make Target Reference

Auto-generated Zero-CWD CLI and Make target index for qs.

## 1. Make Targets

- **make -C qs daily** - Build privacy-gated (max-tier personal) per-day cross-stream HTML timelines
- **make -C qs daily-all** - Build full unredacted (--max-tier all) per-day cross-stream HTML timelines
- **make -C qs diary** - Start LAN-only local-farm private diary companion REPL (persists SENSITIVE)
- **make -C qs diary-web** - Start loopback-only zero-CDN local-farm diary companion UI on 127.0.0.1:7714
- **make -C qs stream-list** - List dynamically discovered QS Stream plugins and companion CLIs
- **make -C qs stream-build** - Build Tier-2 ledgers across all dynamically registered QS streams
- **make -C qs stream-stats** - Print Tier-2 day, event, and scope stats across all QS streams
- **make -C qs takeout-catalog** - Print the 60-service Google Takeout catalog and WMH priority tiers
- **make -C qs takeout-accounts** - List Chrome profiles, display names, and /u/N Google Takeout slots
- **make -C qs audit-privacy** - Audit unclassified scopes, media dirs, and domains across Tier-2 streams
- **make -C qs list** - List archived chats newest-first in compact =80-column layout
- **make -C qs list-%** (pattern) - List archived chats filtered by LLM provider (e.g. list-claude, list-chatgpt)
- **make -C qs chat-sources** - Inspect full-catalog 3-source Takeout, Harvest, and Live chat provenance
- **make -C qs sync-audit** - Audit cross-source conflicts between Takeout and GemX mirror stores
- **make -C qs clean-shims-dry** - Preview unreferenced internal shims, shim tests, and *.bak files to purge
- **make -C qs clean-shims** - Idempotently purge unreferenced internal shims, shim tests, and qs/**/*.bak files
- **make -C qs pb-verify** - Verify all Tier-2 .pbl and .pbl.gz Protobuf ledgers under qs/data/stream/
- **make -C qs pb-residuals** - Audit unmodeled payload_json catch-all keys across Tier-2 .pbl/.pbl.gz ledgers
- **make -C qs inspect-latest** - Inspect newest archived chat across Takeout, Live, Harvest, and Merged
- **make -C qs last-turn** - Print raw CommonMark response Markdown from newest turn of latest chat
- **make -C qs index-chats** - Compile root WORKSPACE_CHATS.md and monthly qs/docs/CHATS_TURNS_YYYY_MM.md shards
- **make -C qs quota** - Analyze 14-day cumulative multi-provider API cost, KV-cache, and AI Pro/Ultra ROI
- **make -C qs quota-chats** - Rank top-20 archived chats by 14-day AI Studio KV-cached and Stateless USD
- **make -C qs quota-graphs** - Render 14-day interactive SVG token, AI Studio cost, and top-chats HTML
- **make -C qs quota-verbose** - Analyze 14-day quota and ROI with full column legend
- **make -C qs quota-7d** - Analyze 7-day cumulative API cost, KV-cache, and AI Pro/Ultra ROI
- **make -C qs quota-30d** - Analyze 30-day cumulative API cost, KV-cache, and AI Pro/Ultra ROI
- **make -C qs quota-%** (pattern) - Analyze 14-day quota filtered by LLM provider (e.g. quota-gemini, quota-claude)
- **make -C qs calibrate-quota** - Calibrate per-tier 5-hour quota burn and write qs/data/quota_calibration.json
- **make -C qs audit-titles** - Audit archived chat titles against =48-char scope: outcome invariants
- **make -C qs audit-titles-apply** - Apply deterministic =48-char scope: outcome chat titles in-place
- **make -C qs sprint-pack** - Bundle unreviewed completed sprint digests and velocity scorecard
- **make -C qs sprint-pack-last4** - Bundle the 4 most recent completed sprints with velocity scorecard
- **make -C qs sprint-pack-unreviewed** - Bundle all unreviewed completed sprints into qs/data/bundles/sprint_pack.txt
- **make -C qs sprint-pareto** - Upsert Layer-0 sprint_episodes.jsonl and print =80-col Era Pareto tables
- **make -C qs sprint-audit** - Export Layer-1 audit waves, Thrash Pareto, and =120 KB Layer-2 delta pack
- **make -C qs memory** - Compile MEMORY.md and STORIES_INDEX.md from Layer-A corpus and memories.jsonl
- **make -C qs harvest-memories** - Harvest deduplicated MEM and STORY records from Layer-A summary.md trees
- **make -C qs story-weaver** - Compile privacy-tiered Story Weaver Digital Twin Markdown and persona packs
- **make -C qs web-stage** - Compile and stage role-scoped QS portal artifacts into qs/data/portal_bundle
- **make -C qs web-serve** - Start local QS Borg Web Portal on 127.0.0.1:7704 with root session URL
- **make -C qs web-local** - Start loopback-only local-root QS Web Portal on 127.0.0.1:7704
- **make -C qs web** - Backward-compatible alias for web-serve on 127.0.0.1:7704
- **make -C qs takeout-import** - Unpack ~/Downloads Takeout archives across all 60 services and merge Tier-1/2
- **make -C qs migrate-tier1-dry** - Preview Tier-1 pack-shard migration and reclaimable monolith bytes
- **make -C qs migrate-tier1** - Migrate existing Takeout snapshots to Tier-1 pack shards and clean raw monoliths
- **make -C qs migrate-paths-dry** - Preview safe qs/data intermediary-stream and gemini_apps-gemini migration
- **make -C qs migrate-paths** - Atomically migrate qs/data/intermediary to stream and gemini_apps to gemini
- **make -C qs reconstruct-takeout** - Verify O(1)-RAM approximate Takeout reconstruction for latest manifest
- **make -C qs gmail-ingest** - Compact Takeout/Mail/*.mbox into Tier-1 shards and Tier-2 Gmail threads/days
- **make -C qs gmail-status** - Print Gmail Tier-1 pack-shard, 4-tier significance, and exchange pair status
- **make -C qs gmail-reconstruct** - Verify O(1)-RAM approximate .mbox reconstruction from latest Gmail manifest
- **make -C qs gchat-ingest** - Compact Takeout/Google Chat/Groups/* into adaptive Tier-1 slices and Tier-2 days
- **make -C qs gchat-status** - Print Google Chat Tier-1 adaptive slice, mutation, and Tier-2 thread status
- **make -C qs gchat-reconstruct** - Verify O(1)-RAM approximate messages.json rebuild from latest gchat manifest
- **make -C qs contacts-ingest** - Compact Takeout/Contacts/*.vcf into Tier-1 shards and Tier-2 PersonDirectory
- **make -C qs contacts-stats** - Print Contacts Tier-1 pack-shard, photo CAS, and Tier-2 PersonDirectory stats
- **make -C qs contacts-search-%** (pattern) - Case-insensitive regex search across Contacts PersonDirectory (e.g. contacts-search-ada)
- **make -C qs contacts-reconstruct** - Verify O(1)-RAM approximate .vcf reconstruction from latest Contacts manifest
- **make -C qs myactivity-ingest** - Compact non-Gemini My Activity sub-streams into Tier-1 shards and Tier-2 days
- **make -C qs myactivity-stats** - Print My Activity Tier-1 pack-shard, sidecar, and Tier-2 twin-dedup stats
- **make -C qs myactivity-products** - List ingested non-Gemini My Activity product counts and date spans
- **make -C qs myactivity-search-%** (pattern) - Case-insensitive regex search across My Activity timelines (e.g. myactivity-search-solar)
- **make -C qs myactivity-reconstruct** - Verify O(1)-RAM approximate MyActivity rebuild from latest compacted snapshot
- **make -C qs bash-ingest** - Redact and ingest per-host MetaQS Bash logs from qs/data/raw/host/
- **make -C qs bash-ingest-%** (pattern) - Redact and ingest one host's MetaQS Bash logs (e.g. bash-ingest-peridot)
- **make -C qs bash-stats** - Print per-host Bash Tier-1 pack-shard, watermark, verb, and shell stats
- **make -C qs bash-search-%** (pattern) - Case-insensitive regex search across Bash timelines (e.g. bash-search-git)
- **make -C qs emacs-ingest** - Scrub and ingest per-host MetaQS Emacs logs from qs/data/raw/host/
- **make -C qs emacs-ingest-%** (pattern) - Scrub and ingest one host's MetaQS Emacs log (e.g. emacs-ingest-peridot)
- **make -C qs emacs-stats** - Print per-host Emacs Tier-1 pack-shard, dwell hours, project, and mode stats
- **make -C qs emacs-search-%** (pattern) - Case-insensitive regex search across Emacs focus timelines (e.g. emacs-search-org)
- **make -C qs vlc-ingest** - Ingest vlc.log[.gz] into Tier-1 shards and Tier-2 VLC watch timelines
- **make -C qs vlc-stats** - Print VLC Tier-1 pack-shard, watch-hour, and top-media stats
- **make -C qs vlc-search-%** (pattern) - Case-insensitive regex search across VLC timelines (e.g. vlc-search-castle)
- **make -C qs chrome-ingest** - Ingest multi-profile qchrome form-feed logs into Tier-1 and Tier-2
- **make -C qs chrome-stats** - Print Chrome Tier-1 shard, profile, dwell, and OAuth-collapse stats
- **make -C qs chrome-search-%** (pattern) - Case-insensitive regex search across Chrome timelines (e.g. chrome-search-sqlite)
- **make -C qs tko-chrome-ingest** - Stream Takeout/Chrome into Tier-1 shards and unified Tier-2 ledgers
- **make -C qs tko-chrome-stats** - Print Takeout Chrome Tier-1 shard, overlap, and bookmark rollup stats
- **make -C qs tko-chrome-search-%** (pattern) - Case-insensitive regex search across Takeout Chrome timelines (e.g. tko-chrome-search-sqlite)
- **make -C qs tko-chrome-bookmarks** - List Takeout Chrome bookmarks from structured bookmarks.json
- **make -C qs tko-chrome-reconstruct** - Verify O(1)-RAM Takeout Chrome shard parity for latest manifest
- **make -C qs food-ingest** - Ingest MetaFood JSONL exports into Tier-1 shards and Tier-2 food timelines
- **make -C qs food-stats** - Print MetaFood Tier-1 pack-shard and Tier-2 per-scope nutrition stats
- **make -C qs food-search-%** (pattern) - Case-insensitive regex search across food timelines (e.g. food-search-salmon)
- **make -C qs journal-ingest** - Ingest daily-*.org journal files into Tier-1 shards and Tier-2 timelines
- **make -C qs journal-stats** - Print Org journal Tier-1 pack-shard and Tier-2 per-account stats
- **make -C qs journal-search-%** (pattern) - Case-insensitive regex search across Org journal timelines (e.g. journal-search-hike)
- **make -C qs hostmon-ingest** - Ingest hostmon episode JSONL files into Tier-1 shards and Tier-2 ledgers
- **make -C qs hostmon-ingest-%** (pattern) - Ingest one host's hostmon episodes (e.g. hostmon-ingest-peridot)
- **make -C qs hostmon-stats** - Print hostmon Tier-1 pack-shard, episode-kind, and top-app stats
- **make -C qs hostmon-search-%** (pattern) - Case-insensitive regex search across hostmon timelines (e.g. hostmon-search-emacs)
- **make -C qs dmarc-ingest** - Archive DMARC rua reports into CAS, Tier-1 shards, and Tier-2 ledgers
- **make -C qs dmarc-audit** - Audit DMARC alignment, spoof alerts, and Squarespace DNS readiness
- **make -C qs dmarc-stats** - Print DMARC Tier-1 shard and Tier-2 ledger telemetry
- **make -C qs pilot-chat** - Export 1-item newest eligible chat Layer-A/Layer-B pilot queue and SPRINT wave
- **make -C qs pilot-chat-preflight** - Dry-run 1-item pilot induced-KB preflight table without writing files
- **make -C qs synthesize** - Export 5-file Layer-A and Layer-B chat synthesis waves
- **make -C qs chats-queue** - Export 2-turn Carbon High meta-chat queue manifest JSON
- **make -C qs chats-queue-summaries** - Export Layer-A summaries-only meta-chat queue and SPRINT waves
- **make -C qs chats-queue-details** - Export Layer-B details-only meta-chat queue and SPRINT waves
- **make -C qs classify-chats** - Audit 4-bucket chat classification across hcip, metaxy, personal, sensitive
- **make -C qs export-hcip-chats** - Export tagged HCIP strategy chats into normalized 5-file transcript folders
- **make -C qs gemini-ingest** - Archive Takeout Gemini Apps media into CAS and build Tier-2 chats/days
- **make -C qs gemini-stats** - Print warm cached chat, provider, turn, and canvas, and CAS statistics
- **make -C qs gemini-config-ingest** - Compact Takeout/Gemini Gems, Skills, and Schedules into Tier-1/Tier-2
- **make -C qs gemini-config-stats** - Print Takeout/Gemini config Tier-1 pack-shard and Tier-2 revision stats
- **make -C qs gemini-list** - Backward-compatible alias for list
- **make -C qs gemini-bundle** - Emit compressed Markdown chat meta-analysis bundle
- **make -C qs gemini-audit** - Backward-compatible alias for sync-audit
- **make -C qs transcript** - Export lossless qs/data/analysis/{chat_id}/transcript.md files with disk receipts
- **make -C qs gemini-transcript** - Alias for transcript export across archived chats
- **make -C qs gemini-debloat** - Backward-compatible alias delegating to transcript export
- **make -C qs search-%** (pattern) - Case-insensitive regex search across transcripts and mirrors (e.g. search-busbar)
- **make -C qs chats-index** - Backward-compatible alias for index-chats
- **make -C qs gemini-quota** - Backward-compatible alias for rolling quota window report
- **Inherited (.Makefile.inherit):** help, test, index, bundle, bundle-dl, bundle-tests, scan, build, version-check, release-preflight, clean-temp, clean

## 2. CLI Entrypoints (bin/)

### qs/bin/qs.py

- **Summary:** Zero-CWD canonical qs CLI and interactive shell entrypoint for mxy.qs.
- **Invoke:** python3 qs/bin/qs.py

### qs/bin/qs_chrome.py

- **Summary:** Zero-CWD CLI entrypoint for the mxy.qs.streams.chrome pipeline.
- **Invoke:** python3 qs/bin/qs_chrome.py

### qs/bin/qs_diary.py

- **Summary:** Zero-CWD CLI and loopback web entrypoint for the local-farm QS diary.
- **Invoke:** python3 qs/bin/qs_diary.py

### qs/bin/qs_food.py

- **Summary:** Zero-CWD CLI entrypoint for the decoupled QS MetaFood stream.
- **Invoke:** python3 qs/bin/qs_food.py

### qs/bin/qs_hostmon.py

- **Summary:** Zero-CWD standalone CLI entrypoint for mxy.qs.streams.hostmon episodes.
- **Invoke:** python3 qs/bin/qs_hostmon.py

### qs/bin/qs_journal.py

- **Summary:** Zero-CWD CLI wrapper for mxy.qs.streams.journal.JournalCli.
- **Invoke:** python3 qs/bin/qs_journal.py

### qs/bin/qs_takeout.py

- **Summary:** Zero-CWD CLI entrypoint for mxy.qs Takeout, de-bloating, chat indexing, and batch queues.
- **Invoke:** python3 qs/bin/qs_takeout.py

### qs/bin/qs_vlc.py

- **Summary:** Zero-CWD standalone CLI entrypoint for mxy.qs.streams.vlc playback logs.
- **Invoke:** python3 qs/bin/qs_vlc.py

### qs/bin/qs_web.py

- **Summary:** Zero-CWD CLI entrypoint for the MetaClaw QS Story Weaver and Borg Portal.
- **Invoke:** python3 qs/bin/qs_web.py
