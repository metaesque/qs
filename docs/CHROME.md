# Quantified Self (qs): Multi-Profile Chrome Form-Feed History Stream

- Updated: 2026-12-20
- Owner: Wade Holst, PhD
- Sprints: QS-CHROME-LOCAL, QS-CHROME-CHATHTML
- Package: mxy.qs.streams.chrome
- CLI Entrypoints: qs/bin/qs.py (stream/get), qs/bin/qs_chrome.py

## 1. Overview and Package Architecture

The Chrome history stream ingests WMH's real multi-profile qchrome form-feed
history dumps across all 27 symlinked profile subdirectories under
qs/data/raw/chrome/<profile>/log-<YYYYMMDD>T<HHMMSS>Z.txt, deduplicating
overlapping 90-day exports, scrubbing Google auth/session parameters,
collapsing sub-second OAuth redirect chains, and materializing per-profile
Tier-2 daily ledgers under qs/data/stream/chrome/<profile>/.

The subpackage uses PEP 549 and PEP 562 leaf package exports in
qs/lib/python/mxy/qs/streams/chrome/__init__.py and is decomposed into seven
single-mandate classes mirrored 1:1 by unit tests under
qs/tests/python/mxy/qs/streams/chrome/:

- **UrlScrubber:** Pre-hash privacy gate that strips URL userinfo credentials,
  Google auth/session query parameters, and OAuth hash fragments while
  preserving scheme, normalized domain, path, and search queries, plus
  isAuthRedirect detection for accounts.google.com auth steps.
- **HistoryReader:** Symlink-safe multi-profile log-*.txt discovery and 3-field
  ASCII form-feed (0x0c) streaming parser with explicit UTC millisecond
  timestamps and canonical (profile, utc_ms, scrubbed_url) deduplication keys.
- **DwellStitcher:** Deduplicates overlapping dumps by (profile, utc_ms,
  scrubbed_url), collapses sub-second (<= 1000ms) Google OAuth redirect chains
  into one clean event, computes capped dwell, extracts chrome_search rows, and
  stitches 30-minute chrome_session intervals.
- **Tier1Store:** Wraps mxy.qs.takeout.tier1.SeekablePackShard under
  qs/data/stream_cas/chrome/ with UTC-month archives, atomic immutable-file
  watermarks by (rel_path, size_bytes, mtime_ns, sha256), and ProgressReporter
  stderr telemetry.
- **TimelineStore:** Writes canonical 17-field QsEvent daily ledgers (.pbl.gz
  and .jsonl) plus atomic index.json rollups under
  qs/data/stream/chrome/<profile>/ with zero residual payload_json.
- **ChromeStream:** Concrete host-scoped mxy.qs.Stream subclass (STREAM_NAME
  chrome, SCOPE_KIND host) dynamically discovered by StreamRegistry.
- **ChromeCli:** Zero-CWD command-line interface powering qs/bin/qs_chrome.py
  and qs chrome with <= 80-column TextTable summaries across all profiles.

## 2. Raw Directory Layout and Wire Format

HistoryReader.discoverProfiles and HistoryReader.discoverLogs scan
qs/data/raw/chrome/ (following symlinks on the root, profile subdirectories,
and log files) while ignoring top-level README files, dot-directories, and
0-byte dumps:

- **Directory Pattern:** qs/data/raw/chrome/<profile>/log-<YYYYMMDD>T<HHMMSS>Z.txt
- **Exact Wire Format:** Three fields per line delimited by ASCII form-feed
  (0x0c): <YYYYMMDDTHHMMSS.mmmZ><0x0c><url><0x0c><page_title>.
- **UTC Millisecond Timestamps:** Timestamps are already explicit UTC with
  millisecond precision and convert deterministically into integer utc_ms,
  timestamp_utc, and date_ymd without local-timezone guessing.
- **Acquisition Command:** Run qchrome history all directly or invoke
  qs get chrome --run when qchrome is available on PATH.

## 3. UrlScrubber Rules and Google OAuth Redirect Collapsing

Every URL passes through UrlScrubber.scrubUrl before SHA-256 content hashing
or persistence:

- **Google Auth & Session Parameter Stripping:** Case-insensitively strips
  rapt, rart, TL, sidt, osidt, dsh, token, access_token, id_token, code, state,
  sig, refresh_token, oauth_token, auth_token, auth, session, session_id,
  sessionid, sid, signature, X-Goog-Signature, X-Amz-Signature, api_key, key,
  password, secret, client_secret, jwt, and csrf tokens from queries and OAuth
  hash fragments, plus netloc userinfo credentials.
- **Search Query Preservation:** Preserves q, query, p, and search_query so
  chrome_search events remain intact even when auth parameters are stripped.
- **Sub-Second Auth Chain Collapsing:** UrlScrubber.isAuthRedirect matches
  accounts.google.com auth steps (/ServiceLogin, /InteractiveLogin,
  /signin/challenge, /SetOSID, /SetSID, /v3/signin, /AccountChooser,
  /CheckCookie). DwellStitcher.collapseAuthChains folds identical-timestamp or
  sub-second (<= 1000ms) chains (plus an immediate sub-second destination visit)
  into one clean event recording auth_hops_collapsed and auth_chain_collapsed.

## 4. Overlap Deduplication and Tier-1 File Watermarks

Because consecutive 90-day qchrome dumps overlap heavily across runs, Tier1Store
enforces two layers of idempotent deduplication under
qs/data/stream_cas/chrome/:

- **Immutable File Watermarks:** watermarks.json records (rel_path, size_bytes,
  mtime_ns, sha256) per ingested log-*.txt file. Unchanged dumps skip in O(1)
  stat time, and re-touched copies with identical sha256 skip without re-reading
  or duplicating shard records.
- **Visit-Level Deduplication:** Overlapping visits across distinct dumps
  deduplicate by (profile, utc_ms, scrubbed_url) and content_sha256, keeping
  UTC-month SeekablePackShard storage minimal.

## 5. Tier-2 Timelines and 27-Profile Privacy Defaults

TimelineStore materializes zero-residual 17-field QsEvents (chrome_visit,
chrome_search, chrome_session) under qs/data/stream/chrome/<profile>/days/ with
auth_hops_collapsed lifted into metrics/attrs and source_file in attrs.

SensitivityClassifier gates all 27 Chrome profiles strictly at read time:

- **PERSONAL:** primary, blockpower, and all remaining historical Chrome
  profiles (via DEFAULT_STREAM_TIERS['chrome']).
- **CONFIDENTIAL:** ccs, anastasia, sunlife, vanguard.
- **SENSITIVE:** ryder, adult_sub, xweb, xweb2.

## 6. CLI Usage and Make Targets

```bash
python3 qs/bin/qs.py get chrome
python3 qs/bin/qs.py get chrome --run
python3 qs/bin/qs.py stream build chrome
python3 qs/bin/qs.py stream stats chrome
python3 qs/bin/qs.py stream search sqlite chrome
make -C qs chrome-ingest
make -C qs chrome-stats
make -C qs chrome-search-sqlite
```

## 7. Tracked vs. Gitignored Files

- **Tracked in Git:** qs/lib/python/mxy/qs/streams/chrome/*.py,
  qs/tests/python/mxy/qs/streams/chrome/Test*.py, qs/bin/qs_chrome.py, and
  qs/docs/CHROME.md.
- **Gitignored Under qs/.gitignore (/data/):** qs/data/raw/chrome/<profile>/
  symlinks and log-*.txt dumps, qs/data/stream_cas/chrome/ packs, index.jsonl,
  and watermarks.json, and qs/data/stream/chrome/<profile>/ daily ledgers and
  index.json.

## 8. Evaluated Options and Why Superseded or Rejected

- **Live SQLite History Temp-Snapshot Ingestion (Superseded by QS-CHROME-CHATHTML):**
  QS-CHROME-LOCAL originally copied live Chromium History SQLite databases
  (plus -wal and -shm sidecars) into a TemporaryDirectory with PRAGMA
  query_only = ON and converted WebKit microsecond epochs. This design was
  superseded because WMH's real multi-year archive is produced by qchrome
  history all as immutable 90-day form-feed text dumps across 27 profiles under
  qs/data/raw/chrome/<profile>/log-*.txt, where SQLite History files only hold
  the trailing 90 days. Transitional SQLite dispatch remains in HistoryReader
  for explicit History DB overrides, while form-feed log ingestion is now the
  primary path.
- **Single-Profile primary-Only Default (Superseded by QS-CHROME-CHATHTML):**
  Originally defaulted strictly to primary to avoid mixing privacy boundaries.
  Superseded now that SensitivityClassifier enforces read-time privacy tiering
  across all 27 profiles without mutating Tier-1 or Tier-2 stores, allowing
  multi-profile ingestion by default while keeping --profile filtering intact.
- **In-Place Read-Only SQLite URI (Rejected):** Rejected during QS-CHROME-LOCAL
  because immutable=1 skips uncommitted WAL frames while plain mode=ro contends
  with live browser write locks.
