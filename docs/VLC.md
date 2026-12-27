# VLC Media Playback Stream (mxy.qs.streams.vlc)

- Updated: 2026-12-19
- Owner: Wade Holst, PhD
- Package: mxy.qs.streams.vlc (6 classes, 1:1 Test*.py parity)
- CLI: qs/bin/qs_vlc.py (standalone zero-CWD entrypoint)

## 1. Overview & Concurrency Isolation

The VLC stream ingests timestamped playback logs emitted by Wade Holst's
Python VLC wrapper from qs/data/raw/vlc/vlc.log (following symlinks without
mutating the raw log) into deduplicated Tier-1 UTC-Month pack shards under
qs/data/stream_cas/vlc/ and Tier-2 canonical QsEvent daily ledgers under
qs/data/stream/vlc/default/days/.

All library modules, tests, CLI wiring, and documentation live strictly under
mxy.qs.streams.vlc, qs/tests/python/mxy/qs/streams/vlc/, qs/bin/qs_vlc.py, and
qs/docs/VLC.md, subclassing mxy.qs.streams.{BaseTier1Store,BaseTimelineStore,
HostStream,BaseStreamCli}.

## 2. Exact vlc.log Wire Format & Dual Timestamp Epoch

VlcLogReader strips only trailing CR/LF characters before matching each line
against the exact envelope regex so significant internal whitespace is never
collapsed:

```text
<YYYYMMDD.HHMMSS[Z]> pid=<int> <action>
```

### Dual Timestamp Epoch Handling

Raw vlc.log is treated as immutable Tier-0 input and never rewritten in place:

- **Post-Cutoff Explicit UTC (2023-04-02T14:00:00Z onward):** Lines carrying a
  trailing Z (YYYYMMDD.HHMMSSZ) parse directly as UTC with tz_assumed set to
  UTC and is_utc_explicit set to true.
- **Pre-Cutoff Local Timestamps (~443 legacy lines):** Lines lacking a trailing
  Z (YYYYMMDD.HHMMSS) convert to UTC using configurable --legacy-tz (default
  Asia/Makassar, matching 10:00 PM Bali time at the cutoff) plus optional
  per-day --tz-override YYYY-MM-DD=TZ mappings validated via
  HostLayout.resolveZone. Both local_ts and tz_assumed are recorded on every
  Tier-1 record and Tier-2 QsEvent.

### Five Wrapper Action Templates

VlcLogReader.parseAction parses all five templates emitted by the wrapper:

1. **Session launch (COMMAND):** Matches COMMAND: <cli_args> using shlex with
   whitespace fallback, extracting --rate N or --rate=N playback speeds and
   initial non-flag media paths for the owning pid.
2. **Media start (started watching):** Matches started watching <url> with
   duration <int>. Handles unavailable VLC metadata (url '?' and duration -1),
   stores verbatim media_url, percent-decodes file:/// URIs into media_path,
   and extracts media_name and parent media_dir for downstream directory-based
   SensitivityClassifier filtering at view time.
3. **Percentage seek (percentCommand):** Matches jump from <int>s to <int>s,
   recording from_sec, to_sec, and signed jump_delta_sec.
4. **Single-character simple command (simple):** Matches strictly via regex
   r'^simple (?P<key>.) (?P<cmd>.+)$' rather than whitespace splitting because
   spacebar pause logs 'simple   pause' (a literal space character for key,
   producing two spaces before pause). Also parses quit, play, fullscreen,
   repeat, snapshot, zoom, crop, rate, faster, slower, and normal.
5. **Special wrapper command (special):** Matches special <SPECIAL_CMD>,
   parsing signed relative jumps (jump -3, jump -15, jump 3, jump 15) into
   jump_delta_sec while preserving INFO, NOTE, SHOW_NOTES, NEXT_SCENE,
   PREV_SCENE, NEXT_NOTE, PREV_NOTE, EDIT, DOWNLOAD, RATING, URL, SYMLINK, and
   ADD_TAG verbatim.

## 3. Playhead State Machine (PlaybackSynthesizer)

PlaybackSynthesizer maintains an independent state machine per (host, pid)
tracking playing versus paused state, playhead_sec, playback rate (default 1.0,
clamped to 0.25..8.0), active media metadata, and duration_sec:

- **Playing and paused accounting:** Advances playhead_sec by wall_dt * rate
  while playing (clamped to duration_sec when positive) and appends watched
  [start, end] spans while accumulating wall-clock dwell_sec. Spacebar pause
  toggles playing state and increments pause_count; paused intervals accumulate
  into paused_sec without advancing the playhead.
- **Seek and coverage math:** Percent jumps and special relative jumps update
  playhead_sec, increment seek_count, and accumulate positive deltas into
  skipped_sec and negative deltas into rewound_sec. Overlapping watched spans
  are merged via sorted interval union (mergeIntervals) to compute exact
  unique_coverage_sec and completion_ratio = min(1.0, unique_coverage_sec /
  duration_sec) when duration_sec > 0 (0.0 when duration_sec <= 0).
- **Session closure and idle cap:** Active sessions close cleanly on simple
  quit/shutdown/stop, next COMMAND on the same pid, next started watching on
  the same pid, idle gaps exceeding idle_cap_sec (default 1800s, marking
  was_capped true), or EOF flush.
- **Dual event emission:** Emits both interval vlc_watch_session records and
  point vlc_action records (inheriting active media_url, media_path, and
  media_dir so view-time directory filters cover both sessions and actions).

## 4. Tier-1 & Tier-2 Storage Architecture

- **Tier-1 Pack Shards (Tier1Store):** Subclasses streams.BaseTier1Store with
  STREAM_NAME set to vlc. Follows symlinks under qs/data/raw/vlc/ (supporting
  vlc.log and vlc.log.gz), streams in binary mode without advancing past an
  incomplete trailing line lacking a newline, writes UTC-Month SeekablePackShard
  files under qs/data/stream_cas/vlc/packs/, and persists atomic byte-offset
  cursors and prefix hashes in qs/data/stream_cas/vlc/watermarks.json.
- **Tier-2 Daily Ledgers (TimelineStore):** Subclasses streams.BaseTimelineStore
  with default scope set to default and DEFAULT_DAY_FORMAT set to both, writing
  .pbl.gz, .jsonl, and index.json under qs/data/stream/vlc/default/days/.
- **Zero-Residual QsEvent Schema:** Lifts host, pid, local_ts, tz_assumed,
  media_url, media_path, media_dir, media_name, action_kind, close_reason,
  was_capped, raw_action, session_id, key, vlc_cmd, special_cmd, and
  source_file into QsEvent.attrs and dwell_sec, unique_coverage_sec,
  skipped_sec, rewound_sec, seek_count, completion_ratio, duration_sec,
  paused_sec, rate, pause_count, action_count, final_playhead_sec,
  jump_delta_sec, and playhead_sec into QsEvent.metrics with payload_json kept
  empty (zero residual keys).
- **Cross-Chunk Session Continuity (VlcStream):** On incremental ingest runs
  with novel Tier-1 records, VlcStream re-synthesizes from Tier-1 records and
  TimelineStore updates extended vlc_watch_session events in place by stable
  event_id so sessions spanning log appends close accurately without duplicates.

## 5. Standalone CLI Usage (qs/bin/qs_vlc.py)

All commands are zero-CWD and emit <= 80-column zero-backtick TextTables or
structured JSON via --json:

```bash
python3 qs/bin/qs_vlc.py ingest
python3 qs/bin/qs_vlc.py ingest --legacy-tz Asia/Makassar --tz-override 2023-03-20=America/New_York
python3 qs/bin/qs_vlc.py ingest --idle-cap 1800 --day-format both --dry-run
python3 qs/bin/qs_vlc.py stats
python3 qs/bin/qs_vlc.py stats --json
python3 qs/bin/qs_vlc.py search --media "The Unit" --min-dwell 120 --kind session
python3 qs/bin/qs_vlc.py search "jump -15" --kind action --since 2023-04-01 --json
```

## 6. Tracked vs. Gitignored File Classification

- **Tracked in Git:** qs/lib/python/mxy/qs/streams/vlc/{__init__,VlcLogReader,
  PlaybackSynthesizer,Tier1Store,TimelineStore,VlcStream,VlcCli}.py,
  qs/tests/python/mxy/qs/streams/vlc/Test{VlcLogReader,PlaybackSynthesizer,
  Tier1Store,TimelineStore,VlcStream,VlcCli}.py, qs/bin/qs_vlc.py, and
  qs/docs/VLC.md.
- **Gitignored (under existing qs/.gitignore /data/ rule):** Symlinked raw log
  qs/data/raw/vlc/vlc.log, Tier-1 pack shards and watermarks under
  qs/data/stream_cas/vlc/, and Tier-2 daily ledgers and index.json under
  qs/data/stream/vlc/.

## 7. Evaluated Options and Why Rejected

- **Rewriting pre-cutoff timestamps in raw vlc.log:** Rejected to preserve
  Tier-0 immutability and provenance; instead, non-Z timestamps convert at
  parse time via --legacy-tz and --tz-override while recording local_ts and
  tz_assumed verbatim.
- **Whitespace splitting on simple commands:** Rejected because spacebar pause
  emits 'simple   pause' where the key token is a literal space; splitting on
  whitespace collapses the key and misparses the command. The fixed regex
  r'^simple (?P<key>.) (?P<cmd>.+)$' preserves single-character keys exactly.
- **Incremental delta-only session synthesis:** Rejected because a watch
  session opened in chunk 1 and closed by quit or pause in chunk 2 would split
  into an orphaned EOF session and an unattached action. Re-synthesizing from
  Tier-1 records on novel appends and updating vlc_watch_session in place by
  stable event_id keeps cross-chunk sessions exact.
- **Hardcoded directory redaction at Tier-1 ingest time:** Rejected because
  privacy boundaries belong at view time in SensitivityClassifier; preserving
  verbatim media_url, decoded media_path, and media_dir in Tier-2 attrs lets
  downstream views filter sensitive directories non-destructively.
