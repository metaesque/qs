PROJECT_DESC := Quantified Self (QS) multi-tier ingestion, Takeout & digital-twin engine
PROJECT_BUILD_TARGETS := story-weaver web-stage

include ../.Makefile.inherit

.PHONY: daily daily-all diary diary-web stream-list stream-build stream-stats takeout-catalog takeout-accounts audit-privacy \
	list chat-sources sync-audit clean-shims clean-shims-dry pb-verify pb-residuals index-chats quota quota-verbose quota-7d \
	quota-30d quota-chats quota-graphs calibrate-quota last-turn audit-titles \
	audit-titles-apply inspect-latest sprint-pack sprint-pack-last4 \
	sprint-pack-unreviewed sprint-pareto sprint-audit memory \
	harvest-memories story-weaver web-serve web-local web-stage web \
	takeout-import migrate-tier1-dry migrate-tier1 migrate-paths-dry migrate-paths reconstruct-takeout \
	gmail-ingest gmail-status gmail-reconstruct \
	gchat-ingest gchat-status gchat-reconstruct \
	contacts-ingest contacts-stats contacts-reconstruct \
	myactivity-ingest myactivity-stats myactivity-products myactivity-reconstruct \
	bash-ingest bash-stats \
	emacs-ingest emacs-stats \
	vlc-ingest vlc-stats \
	chrome-ingest chrome-stats \
	tko-chrome-ingest tko-chrome-stats tko-chrome-bookmarks tko-chrome-reconstruct \
	food-ingest food-stats \
	journal-ingest journal-stats \
	hostmon-ingest hostmon-stats \
	dmarc-ingest dmarc-audit dmarc-stats \
	pilot-chat pilot-chat-preflight synthesize chats-queue \
	chats-queue-summaries chats-queue-details classify-chats export-hcip-chats \
	gemini-ingest gemini-stats gemini-list gemini-bundle gemini-audit \
	gemini-config-ingest gemini-config-stats \
	transcript gemini-transcript gemini-debloat chats-index gemini-quota

daily: ## Build privacy-gated (max-tier personal) per-day cross-stream HTML timelines
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" daily

daily-all: ## Build full unredacted (--max-tier all) per-day cross-stream HTML timelines
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" daily --max-tier all

diary: ## Start LAN-only local-farm private diary companion REPL (persists SENSITIVE)
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs_diary.py" chat

diary-web: ## Start loopback-only zero-CDN local-farm diary companion UI on 127.0.0.1:7714
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs_diary.py" web

stream-list: ## List dynamically discovered QS Stream plugins and companion CLIs
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream list

stream-build: ## Build Tier-2 ledgers across all dynamically registered QS streams
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream build

stream-stats: ## Print Tier-2 day, event, and scope stats across all QS streams
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream stats

takeout-catalog: ## Print the 60-service Google Takeout catalog and WMH priority tiers
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" get catalog

takeout-accounts: ## List Chrome profiles, display names, and /u/N Google Takeout slots
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" takeout accounts

audit-privacy: ## Audit unclassified scopes, media dirs, and domains across Tier-2 streams
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint audit-privacy

list: ## List archived chats newest-first in compact <=80-column layout
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" chat list

list-%: ## List archived chats filtered by LLM provider (e.g. list-claude, list-chatgpt)
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" chat list --provider "$*"

chat-sources: ## Inspect full-catalog 3-source Takeout, Harvest, and Live chat provenance
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" chat list --sources

sync-audit: ## Audit cross-source conflicts between Takeout and GemX mirror stores
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint sync-audit

clean-shims-dry: ## Preview unreferenced internal shims, shim tests, and *.bak files to purge
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint clean-shims --dry-run

clean-shims: ## Idempotently purge unreferenced internal shims, shim tests, and qs/**/*.bak files
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint clean-shims --apply

pb-verify: ## Verify all Tier-2 .pbl and .pbl.gz Protobuf ledgers under qs/data/stream/
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint pb verify

pb-residuals: ## Audit unmodeled payload_json catch-all keys across Tier-2 .pbl/.pbl.gz ledgers
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint pb residuals

inspect-latest: ## Inspect newest archived chat across Takeout, Live, Harvest, and Merged
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" chat inspect latest

last-turn: ## Print raw CommonMark response Markdown from newest turn of latest chat
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" chat turn latest last

index-chats: ## Compile root WORKSPACE_CHATS.md and monthly qs/docs/CHATS_TURNS_YYYY_MM.md shards
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" chat index

quota: ## Analyze 14-day cumulative multi-provider API cost, KV-cache, and AI Pro/Ultra ROI
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" quota status

quota-chats: ## Rank top-20 archived chats by 14-day AI Studio KV-cached and Stateless USD
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" quota status --by-chat

quota-graphs: ## Render 14-day interactive SVG token, AI Studio cost, and top-chats HTML
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" quota status --by-chat --graph-html

quota-verbose: ## Analyze 14-day quota and ROI with full column legend
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" quota status --verbose

quota-7d: ## Analyze 7-day cumulative API cost, KV-cache, and AI Pro/Ultra ROI
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" quota status --days 7

quota-30d: ## Analyze 30-day cumulative API cost, KV-cache, and AI Pro/Ultra ROI
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" quota status --days 30

quota-%: ## Analyze 14-day quota filtered by LLM provider (e.g. quota-gemini, quota-claude)
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" quota status --provider "$*"

calibrate-quota: ## Calibrate per-tier 5-hour quota burn and write qs/data/quota_calibration.json
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" quota calibrate

audit-titles: ## Audit archived chat titles against <=48-char scope: outcome invariants
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" chat audit-titles

audit-titles-apply: ## Apply deterministic <=48-char scope: outcome chat titles in-place
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" chat audit-titles --apply

sprint-pack: sprint-pack-unreviewed ## Bundle unreviewed completed sprint digests and velocity scorecard

sprint-pack-last4: ## Bundle the 4 most recent completed sprints with velocity scorecard
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint sprint-pack --last 4

sprint-pack-unreviewed: ## Bundle all unreviewed completed sprints into qs/data/bundles/sprint_pack.txt
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint sprint-pack --unreviewed

sprint-pareto: ## Upsert Layer-0 sprint_episodes.jsonl and print <=80-col Era Pareto tables
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint sprint-pack --era-pareto

sprint-audit: ## Export Layer-1 audit waves, Thrash Pareto, and <=120 KB Layer-2 delta pack
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint sprint-audit

memory: ## Compile MEMORY.md and STORIES_INDEX.md from Layer-A corpus and memories.jsonl
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" memory compile

harvest-memories: ## Harvest deduplicated MEM and STORY records from Layer-A summary.md trees
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" memory harvest

story-weaver: ## Compile privacy-tiered Story Weaver Digital Twin Markdown and persona packs
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" memory story-weaver

web-stage: ## Compile and stage role-scoped QS portal artifacts into qs/data/portal_bundle
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs_web.py" stage-bundle

web-serve: ## Start local QS Borg Web Portal on 127.0.0.1:7704 with root session URL
	@PORT=7704 $(PYTHON) "$(PROJECT_DIR)/bin/qs_web.py" serve --print-root-token

web-local: ## Start loopback-only local-root QS Web Portal on 127.0.0.1:7704
	@PORT=7704 $(PYTHON) "$(PROJECT_DIR)/bin/qs_web.py" serve --host 127.0.0.1 --local-root

web: web-serve ## Backward-compatible alias for web-serve on 127.0.0.1:7704

takeout-import: ## Unpack ~/Downloads Takeout archives across all 60 services and merge Tier-1/2
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" get takeout

migrate-tier1-dry: ## Preview Tier-1 pack-shard migration and reclaimable monolith bytes
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint migrate-tier1 --dry-run

migrate-tier1: ## Migrate existing Takeout snapshots to Tier-1 pack shards and clean raw monoliths
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint migrate-tier1

migrate-paths-dry: ## Preview safe qs/data intermediary->stream and gemini_apps->gemini migration
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint migrate-paths --dry-run

migrate-paths: ## Atomically migrate qs/data/intermediary to stream and gemini_apps to gemini
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint migrate-paths

reconstruct-takeout: ## Verify O(1)-RAM approximate Takeout reconstruction for latest manifest
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint reconstruct-takeout --snapshot latest --format auto --verify-only

gmail-ingest: ## Compact Takeout/Mail/*.mbox into Tier-1 shards and Tier-2 Gmail threads/days
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream build gmail

gmail-status: ## Print Gmail Tier-1 pack-shard, 4-tier significance, and exchange pair status
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" gmail status

gmail-reconstruct: ## Verify O(1)-RAM approximate .mbox reconstruction from latest Gmail manifest
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" gmail reconstruct --snapshot latest --verify-only

gchat-ingest: ## Compact Takeout/Google Chat/Groups/* into adaptive Tier-1 slices and Tier-2 days
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream build gchat

gchat-status: ## Print Google Chat Tier-1 adaptive slice, mutation, and Tier-2 thread status
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" gchat status

gchat-reconstruct: ## Verify O(1)-RAM approximate messages.json rebuild from latest gchat manifest
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" gchat reconstruct --snapshot latest --verify-only

contacts-ingest: ## Compact Takeout/Contacts/*.vcf into Tier-1 shards and Tier-2 PersonDirectory
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" contacts ingest

contacts-stats: ## Print Contacts Tier-1 pack-shard, photo CAS, and Tier-2 PersonDirectory stats
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" contacts stats

contacts-search-%: ## Case-insensitive regex search across Contacts PersonDirectory (e.g. contacts-search-ada)
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" contacts search "$*"

contacts-reconstruct: ## Verify O(1)-RAM approximate .vcf reconstruction from latest Contacts manifest
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" contacts reconstruct --snapshot latest --verify-only

myactivity-ingest: ## Compact non-Gemini My Activity sub-streams into Tier-1 shards and Tier-2 days
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" gactivity ingest

myactivity-stats: ## Print My Activity Tier-1 pack-shard, sidecar, and Tier-2 twin-dedup stats
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" gactivity stats

myactivity-products: ## List ingested non-Gemini My Activity product counts and date spans
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" gactivity products

myactivity-search-%: ## Case-insensitive regex search across My Activity timelines (e.g. myactivity-search-solar)
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" gactivity search "$*"

myactivity-reconstruct: ## Verify O(1)-RAM approximate MyActivity rebuild from latest compacted snapshot
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" gactivity reconstruct --snapshot latest --verify-only

bash-ingest: ## Redact and ingest per-host MetaQS Bash logs from qs/data/raw/host/
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream build bash

bash-ingest-%: ## Redact and ingest one host's MetaQS Bash logs (e.g. bash-ingest-peridot)
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream build bash --host "$*"

bash-stats: ## Print per-host Bash Tier-1 pack-shard, watermark, verb, and shell stats
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" bash stats

bash-search-%: ## Case-insensitive regex search across Bash timelines (e.g. bash-search-git)
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream search "$*" bash

emacs-ingest: ## Scrub and ingest per-host MetaQS Emacs logs from qs/data/raw/host/
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream build emacs

emacs-ingest-%: ## Scrub and ingest one host's MetaQS Emacs log (e.g. emacs-ingest-peridot)
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream build emacs --host "$*"

emacs-stats: ## Print per-host Emacs Tier-1 pack-shard, dwell hours, project, and mode stats
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" emacs stats

emacs-search-%: ## Case-insensitive regex search across Emacs focus timelines (e.g. emacs-search-org)
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream search "$*" emacs

vlc-ingest: ## Ingest vlc.log[.gz] into Tier-1 shards and Tier-2 VLC watch timelines
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream build vlc

vlc-stats: ## Print VLC Tier-1 pack-shard, watch-hour, and top-media stats
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" vlc stats

vlc-search-%: ## Case-insensitive regex search across VLC timelines (e.g. vlc-search-castle)
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream search "$*" vlc

chrome-ingest: ## Ingest multi-profile qchrome form-feed logs into Tier-1 and Tier-2
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream build chrome

chrome-stats: ## Print Chrome Tier-1 shard, profile, dwell, and OAuth-collapse stats
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" chrome stats

chrome-search-%: ## Case-insensitive regex search across Chrome timelines (e.g. chrome-search-sqlite)
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream search "$*" chrome

tko-chrome-ingest: ## Stream Takeout/Chrome into Tier-1 shards and unified Tier-2 ledgers
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream build chrome_takeout

tko-chrome-stats: ## Print Takeout Chrome Tier-1 shard, overlap, and bookmark rollup stats
	@PYTHONPATH="$(PROJECT_DIR)/lib/python:$(PROJECTS_ROOT)/core/lib/python" $(PYTHON) -c 'from mxy.qs.takeout import chrome; raise SystemExit(chrome.ChromeTakeoutCli.main(["chrome_takeout", "stats"]))'

tko-chrome-search-%: ## Case-insensitive regex search across Takeout Chrome timelines (e.g. tko-chrome-search-sqlite)
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream search "$*" chrome_takeout

tko-chrome-bookmarks: ## List Takeout Chrome bookmarks from structured bookmarks.json
	@PYTHONPATH="$(PROJECT_DIR)/lib/python:$(PROJECTS_ROOT)/core/lib/python" $(PYTHON) -c 'from mxy.qs.takeout import chrome; raise SystemExit(chrome.ChromeTakeoutCli.main(["chrome_takeout", "bookmarks"]))'

tko-chrome-reconstruct: ## Verify O(1)-RAM Takeout Chrome shard parity for latest manifest
	@PYTHONPATH="$(PROJECT_DIR)/lib/python:$(PROJECTS_ROOT)/core/lib/python" $(PYTHON) -c 'from mxy.qs.takeout import chrome; raise SystemExit(chrome.ChromeTakeoutCli.main(["chrome_takeout", "reconstruct", "--verify-only"]))'

food-ingest: ## Ingest MetaFood JSONL exports into Tier-1 shards and Tier-2 food timelines
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs_food.py" ingest

food-stats: ## Print MetaFood Tier-1 pack-shard and Tier-2 per-scope nutrition stats
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs_food.py" stats

food-search-%: ## Case-insensitive regex search across food timelines (e.g. food-search-salmon)
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs_food.py" search "$*"

journal-ingest: ## Ingest daily-*.org journal files into Tier-1 shards and Tier-2 timelines
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs_journal.py" ingest

journal-stats: ## Print Org journal Tier-1 pack-shard and Tier-2 per-account stats
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs_journal.py" stats

journal-search-%: ## Case-insensitive regex search across Org journal timelines (e.g. journal-search-hike)
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs_journal.py" search "$*"

hostmon-ingest: ## Ingest hostmon episode JSONL files into Tier-1 shards and Tier-2 ledgers
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream build hostmon

hostmon-ingest-%: ## Ingest one host's hostmon episodes (e.g. hostmon-ingest-peridot)
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream build hostmon --host "$*"

hostmon-stats: ## Print hostmon Tier-1 pack-shard, episode-kind, and top-app stats
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" hostmon stats

hostmon-search-%: ## Case-insensitive regex search across hostmon timelines (e.g. hostmon-search-emacs)
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream search "$*" hostmon

dmarc-ingest: ## Archive DMARC rua reports into CAS, Tier-1 shards, and Tier-2 ledgers
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" dmarc ingest

dmarc-audit: ## Audit DMARC alignment, spoof alerts, and Squarespace DNS readiness
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" dmarc audit

dmarc-stats: ## Print DMARC Tier-1 shard and Tier-2 ledger telemetry
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" dmarc stats

pilot-chat: ## Export 1-item newest eligible chat Layer-A/Layer-B pilot queue and SPRINT wave
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint export-queue --pilot --export-sprints

pilot-chat-preflight: ## Dry-run 1-item pilot induced-KB preflight table without writing files
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint export-queue --pilot --preflight

synthesize: ## Export 5-file Layer-A and Layer-B chat synthesis waves
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint export-queue --export-sprints

chats-queue: ## Export 2-turn Carbon High meta-chat queue manifest JSON
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint export-queue

chats-queue-summaries: ## Export Layer-A summaries-only meta-chat queue and SPRINT waves
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint export-queue --summaries-only

chats-queue-details: ## Export Layer-B details-only meta-chat queue and SPRINT waves
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" maint export-queue --details-only

classify-chats: ## Audit 4-bucket chat classification across hcip, metaxy, personal, sensitive
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" chat classify

export-hcip-chats: ## Export tagged HCIP strategy chats into normalized 5-file transcript folders
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" chat export-hcip

gemini-ingest: ## Archive Takeout Gemini Apps media into CAS and build Tier-2 chats/days
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream build gemini

gemini-stats: ## Print warm cached chat, provider, turn, and canvas, and CAS statistics
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" chat stats

gemini-config-ingest: ## Compact Takeout/Gemini Gems, Skills, and Schedules into Tier-1/Tier-2
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream build gemini_config

gemini-config-stats: ## Print Takeout/Gemini config Tier-1 pack-shard and Tier-2 revision stats
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" stream stats gemini_config

gemini-list: list ## Backward-compatible alias for list

gemini-bundle: ## Emit compressed Markdown chat meta-analysis bundle
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" chat bundle --mode compressed

gemini-audit: sync-audit ## Backward-compatible alias for sync-audit

transcript: ## Export lossless qs/data/analysis/{chat_id}/transcript.md files with disk receipts
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" chat transcript

gemini-transcript: transcript ## Alias for transcript export across archived chats

gemini-debloat: transcript ## Backward-compatible alias delegating to transcript export

search-%: ## Case-insensitive regex search across transcripts and mirrors (e.g. search-busbar)
	@$(PYTHON) "$(PROJECT_DIR)/bin/qs.py" chat search -i "$*"

chats-index: index-chats ## Backward-compatible alias for index-chats

gemini-quota: quota ## Backward-compatible alias for rolling quota window report
