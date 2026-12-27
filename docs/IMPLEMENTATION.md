# `qs` Technical Architecture (`v0.2.0`)

## 1. Package & Directory Layout

```text
core/lib/python/mxy/core/archive/
  __init__.py
  CasProvenanceEntry.py    <-- Immutable provenance record for .jsonl sidecar
  CasArchiveStore.py       <-- SHA-256 CAS, magic/text ext sniffer, & symlinker

qs/
  Makefile                 <-- Inherits ../.Makefile.inherit + gemini-* shortcuts
  requirements.txt         <-- Phase 1 uses 100% Python stdlib
  bin/
    qs_takeout.py          <-- CLI: archive | parse | ingest | stats | bundle
  data/
    archive                <-- Symlink -> ${EXTERNAL_DRIVE_PATH}/cas_archive
    account/<acct>/<snap>/ <-- Tier 1: Close-to-Original Takeout snapshots
    stream_cas/            <-- Tier 1: Deduplicated cell/record .jsonl.gz stores
    intermediary/          <-- Tier 2: chats/, days/, events/, & index.json
    bundles/               <-- Generated Markdown meta-analysis digest bundles
  lib/python/mxy/qs/
    __init__.py
    WorkspacePaths.py      <-- Zero-CWD path resolver subclassing BaseWorkspacePaths
    Stream.py              <-- Abstract Stream(get_raw_data, split_raw_data, ...)
    takeout/
      __init__.py
      TakeoutAttachment.py <-- 4-step href-to-disk resolver & 16-hex token parser
      MyActivityCell.py    <-- Generic 4-child MDL outer-cell data model
      MyActivityHtmlReader.py <-- O(1)-RAM streaming HTML & manifest reader
      HtmlMarkdownConverter.py <-- Stdlib HTMLParser -> clean Markdown compiler
      gemini/
        __init__.py
        Prompt.py          <-- Verbatim prompt Markdown + prompt attachments
        Response.py        <-- Response Markdown + generated media + code stats
        Turn.py            <-- Deterministic turn_id, timestamps, gear, & hashes
        Chat.py            <-- Chronological Turn stitching & chat telemetry
        GeminiActivityParser.py <-- Splits Gemini cells & resolves media
        GeminiIntermediaryStore.py <-- Idempotent union merge (chats/ + days/)
        GeminiStream.py    <-- Concrete Stream implementation for Gemini Apps
        ChatDigestBundler.py <-- prompts_only | compressed | full bundler
```

## 2. Empirical `Gemini Apps/MyActivity.html` Grammar

Across all 4,432 outer cells in the baseline `107.78 MB` export:

1. **Outer Cell Envelope:** Every record opens with `div.outer-cell` containing
   four `div.mdl-cell` children:
   * Child 1 (`header-cell`): Service title (`Gemini Apps`).
   * Child 2 (`content-cell`, 6-col left): Merged action verb, user prompt,
     optional generated-media notice, optional attachment list, one timestamp
     (`Nov 21, 2026, 9:43:29\u202fAM MST`), and rendered response HTML.
   * Child 3 (`content-cell`, 6-col right): Empty or `img.image-preview`
     (`about:invalid#zSoyz` or local image filename).
   * Child 4 (`mdl-typography--caption`, 12-col): `Products`, optional `Details`
     URL (`https://gemini.google.com/app/<chat_id>`), and `Why is this here?`.
2. **Action Verb Taxonomy:**
   * `Prompted\u00a0` (`3,836` cells; 100% carry `Details` `/app/<chat_id>`):
     User prompt text is HTML-escaped plain text/Markdown with literal `\n`
     newlines and zero embedded `br` tags, terminated by optional
     `N generated image(s).`, optional `Attached N file(s).` (`- \u00a0` anchor
     list where link text holds the true filename and `href` holds the Takeout
     reference), and the single timestamp line, followed immediately by
     rendered response HTML.
   * `Created Gemini Canvas titled\u00a0` (`156` cells): Title + full Canvas
     document text + timestamp (persisted in `events/canvas_and_feedback.jsonl`
     and `days/<YYYY>/<YYYY-MM-DD>.jsonl`).
   * `Cleared previous feedback`, `Selected preferred draft`, `Gave feedback`,
     and `Used`: Metadata events recorded in `events/canvas_and_feedback.jsonl`.

## 3. Deterministic 4-Step Takeout Attachment Resolution

Google Takeout appends a 16-hex turn grouping token (`-<16hex>[_<dup>]`) to
exported files while altering names in three ways: percent-encoding `href` URLs,
mapping `:` to `_` on macOS extraction, and rewriting or stripping extensions
(`.md`/`.py` -> `.txt` or none; `.dot` -> `.doc`). `TakeoutAttachment` resolves
every `href` deterministically:

1. Exact match against snapshot directory filenames.
2. `urllib.parse.unquote(href)` match.
3. Colon-normalized `unquote(href).replace(":", "_")` match.
4. Extension-agnostic `(normalized_stem, token_16hex, dup_index)` match against
   indexed Takeout-tokenized files in the directory.

Unlinked generated response files (`watermarked_img_*`, `<digits>-<16hex>.png`,
`video-<16hex>.mp4`) sharing a turn's `16hex` token attach directly to
`Response.media_attachments`; remaining tokenized files archive cleanly into CAS
under snapshot-level provenance while non-tokenized scratch files (`a.html`,
`*.html~`, `*-snippet.html`) are left untouched.

## 4. Tier-2 Schemas & `ChatDigestBundler` Compression Rules

* **Deterministic `turn_id`:** First 24 hex chars of `SHA-256` over
  `f"{chat_id}|{timestamp_utc}|{prompt_sha256[:16]}"`.
* **`chats/<chat_id[:2]>/<chat_id>.json`:** Stores `schema_version`, `chat_id`,
  `account`, `url`, `title`, `first_turn_at`, `last_turn_at`, `turn_count`,
  `snapshot_ids`, `summary_stats` (total prompt/response chars, attachment
  names, `[FILE:...]` paths emitted, and peak context tokens), and
  chronologically sorted `turns` (oldest-first `1..N`).
* **`ChatDigestBundler` (`compressed` mode):** Retains 100% of user prompts
  (collapsing pasted `[PROBE]` terminal stdout blocks while preserving human
  addendum notes by default) and compresses each response to Markdown headings,
  key synthesis bullets, header telemetry badges, and 1-line
  `[Capture Block Elided: ...]` / `[Code Block Elided: ...]` /
  `[Table Elided: ...]` receipts.
