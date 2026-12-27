# Quantified Self (qs): Google Takeout Chrome Streaming Stream

- Updated: 2026-12-24
- Owner: Wade Holst, PhD
- Sprint: QS-TKO-CHROME
- Package: mxy.qs.takeout.chrome
- Stream Slug: chrome_takeout (account-scoped)

## 1. Overview and Package Architecture

The Google Takeout Chrome stream ingests Takeout/Chrome/History.json (or
BrowserHistory.json), Bookmarks.html, Extensions.json, and SyncSettings.json in
O(1) RAM into UTC-Month Tier-1 SeekablePackShard archives and account-scoped
Tier-2 web_visit and bookmark ledgers unified against local Chrome history.

The subpackage uses PEP 549 and PEP 562 leaf package exports in
qs/lib/python/mxy/qs/takeout/chrome/__init__.py and is decomposed into eight
single-mandate classes mirrored 1:1 by unit tests under
qs/tests/python/mxy/qs/takeout/chrome/:

- **ChromeHistoryStreamer:** Streams History.json in 64 KiB UTF-8 chunks using
  quote-aware brace framing and json.JSONDecoder.raw_decode without calling
  json.load, normalizing Unix/WebKit microsecond timestamps and transitions.
- **ChromeMetaParser:** Parses Extensions.json and SyncSettings.json under a
  bounded max-bytes ceiling, scrubbing embedded URLs and redacting secret
  preference keys before SHA-256 hashing.
- **BookmarksHtmlParser:** Streams Netscape Bookmarks.html in 64 KiB chunks via
  stdlib HTMLParser, tracking nested DL/H3 folder stacks and A tag timestamps.
- **VisitUnifier:** Indexes local Chrome visits from
  qs/data/stream/chrome/*/days/ and optional local Chrome SQLite History DBs by
  exact (utc_ms, scrubbed_url) and <= 1000ms tolerance buckets.
- **Tier1Store:** Wraps mxy.qs.takeout.tier1.SeekablePackShard (granularity
  month) under qs/data/stream_cas/chrome_takeout/ with SnapshotManifestStore
  read-back verification, fail-closed monolith pruning, and reconstruction.
- **TimelineStore:** Writes canonical 17-field QsEvent daily ledgers (.pbl.gz
  and .jsonl, zero residual payload_json) under
  qs/data/stream/chrome_takeout/<account>/days/ plus atomic bookmarks.json,
  extensions.json, sync_settings.json, and index.json rollups.
- **ChromeTakeoutStream:** Concrete account-scoped mxy.qs.Stream subclass
  discovered dynamically by StreamRegistry alongside host-scoped ChromeStream.
- **ChromeTakeoutCli:** Zero-CWD CLI providing ingest, stats, search,
  bookmarks, and reconstruct commands with <= 80-column tables and --json.

## 2. O(1)-RAM Streaming and Pre-Hash OAuth Scrubbing

Every URL in History.json, Bookmarks.html, Extensions.json, and
SyncSettings.json passes through mxy.qs.streams.chrome.UrlScrubber.scrubUrl
before SHA-256 content hashing or shard persistence:

- **OAuth and Credential Stripping:** Strips URL userinfo, Google auth/session
  parameters (rapt, rart, TL, sidt, osidt, dsh, token, access_token, id_token,
  code, state, sig, api_key, password, secret, jwt, csrf), and OAuth fragments
  while preserving search query terms (q, query, p, search_query).
- **Sensitive Preference Redaction:** ChromeMetaParser replaces values for
  keys containing token, secret, password, cookie, credential, oauth, auth,
  session, jwt, csrf, api_key, bearer, or signature with [REDACTED] pre-hash.

## 3. Tier-1 UTC-Month Shards and Verified Monolith Pruning

Tier1Store streams all four Chrome Takeout files in 256-record batches into
UTC-Month SeekablePackShard archives under qs/data/stream_cas/chrome_takeout/
and writes an atomic chrome.manifest.json.gz beside the snapshot directory:

- **Fail-Closed Verification:** Tier1Store.verifyManifest reads back every
  ordered SHA-256 frame from the gzip pack shards and recomputes its canonical
  digest before allowing any raw file deletion.
- **Verified Pruning and Dry-Run:** Passing prune_raw=True unlinks raw
  monoliths strictly after 100% parity succeeds and records pruned_files in the
  manifest. Passing dry_run=True reports reclaimable_bytes with zero writes.

## 4. Local Chrome Unification and Tier-2 Ledgers

VisitUnifier loads local Chrome visits from qs/data/stream/chrome/*/days/ and
optional local Chrome SQLite History databases (copied with -wal/-shm sidecars
into a TemporaryDirectory using PRAGMA query_only = ON). Overlapping visits
within 1000ms are annotated with local_overlap, local_match_kind, local_source,
and local_delta_ms (or omitted with --drop-duplicates), preserving historical
Takeout visits older than Chrome's 90-day SQLite retention window.

TimelineStore writes zero-residual 17-field web_visit and bookmark QsEvents
plus nested folder trees in bookmarks.json, extensions.json, sync_settings.json,
and index.json under qs/data/stream/chrome_takeout/<account>/.

## 5. CLI Usage and Make Targets

```bash
python3 qs/bin/qs.py stream build chrome_takeout
python3 qs/bin/qs.py stream search sqlite chrome_takeout
make -C qs tko-chrome-ingest
make -C qs tko-chrome-stats
make -C qs tko-chrome-search-sqlite
make -C qs tko-chrome-bookmarks
make -C qs tko-chrome-reconstruct
```

## 6. Tracked vs. Gitignored Files

- **Tracked in Git:** qs/lib/python/mxy/qs/takeout/chrome/*.py,
  qs/tests/python/mxy/qs/takeout/chrome/Test*.py,
  qs/lib/python/mxy/qs/takeout/StreamRouter.py, qs/Makefile, qs/.gitignore,
  qs/docs/TKO_CHROME.md, and qs/docs/AGENTS.md.
- **Gitignored Under qs/.gitignore:** /data/account/ raw Takeout/Chrome files,
  /data/stream_cas/chrome_takeout/ pack shards and index.jsonl, and
  /data/stream/chrome_takeout/ daily ledgers and metadata rollups.

## 7. Evaluated Options and Why Superseded or Rejected

- **Reusing Host-Scoped Slug chrome (Rejected):** Local multi-profile qchrome
  logs already own host-scoped slug chrome under qs/data/stream/chrome/.
  Splitting Takeout Chrome into account-scoped chrome_takeout eliminates
  StreamRegistry collisions while unifying visits via VisitUnifier.
- **Full-File json.load on History.json (Rejected):** Multi-year Chrome Takeout
  History.json files can exceed hundreds of megabytes; 64 KiB chunked streaming
  with quote-aware brace framing bounds memory to O(1) RAM.
- **Unverified Raw Deletion (Rejected):** Deleting raw Takeout monoliths before
  shard read-back verification risks silent data loss on truncated writes;
  fail-closed digest parity verification gates every unlink.
