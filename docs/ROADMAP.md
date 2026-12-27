# `qs` Roadmap

## Phase 1: CAS Archive & Google Takeout `Gemini Apps` Engine (Completed)

* [x] **Scaffold & Governance (`v0.1.0`):** Establish `qs/Makefile`, formal
  5-directory layout, and `qs/docs/{DESIGN,AGENTS,DECISIONS,IMPLEMENTATION}.md`.
* [x] **Batch 1A (`mxy.core.archive`):** Implement `CasProvenanceEntry` and
  `CasArchiveStore` (`SHA-256` + `MD5` sidecar, magic/text extension sniffer,
  read-only `0444` blobs, and single-gateway relative symlinks) with unit tests.
* [x] **Batch 2A (`mxy.qs` & `mxy.qs.takeout` Core):** Implement
  `WorkspacePaths`, abstract `Stream`, `TakeoutAttachment` (4-step resolver),
  `MyActivityCell`, streaming `MyActivityHtmlReader` (+ `.manifest.json.gz`
  compaction), and `HtmlMarkdownConverter` with unit tests.
* [x] **Batch 2B (`mxy.qs.takeout.gemini` Models & Parser):** Implement
  `Prompt`, `Response`, `Turn`, `Chat`, and `GeminiActivityParser` (stitching
  chats, linking generated media, and capturing Canvas documents) with tests.
* [x] **Batch 2C (Tier-2 Store, Digest Bundler, & CLI — `v0.2.0`):** Implement
  `GeminiIntermediaryStore`, `GeminiStream`, `ChatDigestBundler`
  (`prompts_only`, `compressed`, `full`), and `qs/bin/qs_takeout.py` CLI.

## Phase 2: Sibling Gemini & Activity Takeout Streams

* [ ] Add parsers for `Takeout/My Activity/AI Mode/MyActivity.html`,
  `Takeout/Gemini in Workspace/Conversation History/conversation_*.txt`, and
  `Takeout/Gemini/gemini_{gems,scheduled_actions}_data.html`.
* [ ] Generalize `MyActivityHtmlReader` profiles across YouTube, Search, Maps,
  and Chrome `MyActivity.html` exports.
* [ ] Register `qs` presets and aliases inside `compactorx/data/chat_presets.json`
  and `config/probe/allowlist.json` as interactive workflows mature.

## Phase 3: High-Volume Takeout Streams & Tier-3 Canonical Loaders

* [ ] Message-level CAS manifest compaction and parser for Gmail `.mbox` exports.
* [ ] Stream implementations for Calendar (`.ics`), Contacts (`.vcf`), Drive,
  Google Photos, Google Health / Fitbit, and Voice.
* [ ] Tier-3 `clean_raw_data()` loaders for VictoriaMetrics, VictoriaLogs, and
  PostgreSQL (`pgvector`) with privacy/OPSEC redaction filters.
